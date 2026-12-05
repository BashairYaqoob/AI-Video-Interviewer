"""Barge-in, silence and latency bookkeeping for the live call.

Who does what during an interruption:
1. LiveKit's local Silero VAD hears the candidate while the agent is
   speaking (``turn_handling.interruption``: min 0.4 s of speech).
2. LiveKit cancels the agent's SpeechHandle and stops audio playout
   immediately. The interrupted assistant message arrives in
   ``conversation_item_added`` with ``interrupted=True``. On the client,
   HeadAudio sees the audio stop and the avatar's mouth closes.
3. ``TurnTracker.on_agent_message`` records the interruption, and the next
   candidate event sent into the graph carries ``interrupted_agent=True``,
   so the transcript marks that agent turn ``"interrupted": true``.

Latency: "candidate stops speaking -> agent starts speaking". The user's
stop time is taken from LiveKit's per-message metrics (backdated by the VAD
to the real end of speech) when available, otherwise from the
``user_state_changed`` speaking -> listening event.
"""

from __future__ import annotations

import statistics
import time
from dataclasses import dataclass, field


def now_s() -> float:
    return time.time()


@dataclass
class TurnTracker:
    started_at: float = field(default_factory=now_s)
    agent_speaking: bool = False
    user_speaking: bool = False
    awaiting_answer: bool = False
    last_user_stop: float | None = None  # epoch seconds
    pending_interrupt: bool = False  # last agent message was cut off by the candidate
    interruptions: list[int] = field(default_factory=list)  # ms since start
    latencies_ms: list[int] = field(default_factory=list)
    _unclaimed_latency: int | None = None
    hold_until: float = 0.0  # epoch seconds: candidate pressed "I need a moment", no silence recovery until then

    def ms(self, t: float | None = None) -> int:
        return int(((t or now_s()) - self.started_at) * 1000)

    # -- events from AgentSession -----------------------------------------
    def on_user_state(self, new_state: str, t: float | None = None) -> None:
        t = t or now_s()
        if new_state == "speaking":
            self.user_speaking = True
            self.last_user_stop = None  # they paused and carried on: the turn has not ended yet
        elif self.user_speaking and new_state in ("listening", "away"):
            self.user_speaking = False
            self.last_user_stop = t

    def on_agent_state(self, new_state: str, t: float | None = None) -> int | None:
        """Returns the measured latency in ms when the agent starts speaking after the candidate."""
        t = t or now_s()
        was = self.agent_speaking
        self.agent_speaking = new_state == "speaking"
        if self.agent_speaking and not was and self.last_user_stop is not None:
            latency = int((t - self.last_user_stop) * 1000)
            self.last_user_stop = None
            if 0 <= latency < 30_000:
                self.latencies_ms.append(latency)
                self._unclaimed_latency = latency
                return latency
        return None

    def on_user_message_metrics(self, stopped_speaking_at: float | None) -> None:
        # Only refine a stop we are still waiting on: transcripts can arrive after the agent has
        # already started replying, and a stale value would poison the NEXT measurement.
        if stopped_speaking_at and self.last_user_stop is not None:
            self.last_user_stop = min(self.last_user_stop, stopped_speaking_at)

    def on_agent_message(self, interrupted: bool, t: float | None = None) -> None:
        if interrupted:
            self.pending_interrupt = True
            self.interruptions.append(self.ms(t))

    def take_latency(self) -> int | None:
        """The latency measured for the agent turn being recorded now (each value is used once)."""
        value, self._unclaimed_latency = self._unclaimed_latency, None
        return value

    def take_interrupt_flag(self) -> bool:
        flag, self.pending_interrupt = self.pending_interrupt, False
        return flag

    def should_fire_silence(self) -> bool:
        """Silence recovery only when we are waiting for an answer and nobody is talking."""
        return (self.awaiting_answer and not self.agent_speaking and not self.user_speaking
                and now_s() >= self.hold_until)

    def hold(self, seconds: float) -> None:
        """Candidate asked for time to think: suppress silence recovery for ``seconds``."""
        self.hold_until = now_s() + seconds

    # -- reporting ----------------------------------------------------------
    def latency_summary(self) -> dict:
        values = sorted(self.latencies_ms)
        if not values:
            return {"turns_measured": 0}
        return {
            "turns_measured": len(values),
            "p50_ms": int(statistics.median(values)),
            "p90_ms": values[min(len(values) - 1, int(round(0.9 * (len(values) - 1))))],
            "max_ms": values[-1],
            "under_1200ms_pct": round(100 * sum(v < 1200 for v in values) / len(values), 1),
            "interruptions": len(self.interruptions),
        }
