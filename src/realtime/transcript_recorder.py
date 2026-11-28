"""Writes output/transcript.json incrementally during the live call.

The graph's own ``turns`` list holds what the controller *asked* for; this
recorder holds what was actually *said* (the realtime model's spoken words
and the candidate's transcribed speech), tagged with the graph node that
was active. It is flushed to disk after every turn, so a crash or dropped
call never loses the transcript, and a reconnect appends to it.

Guardrail (a), second line: every agent utterance is re-checked after the
fact; a banned topic slipping through the voice model's phrasing is
recorded in ``guardrail_flags``.
"""

from __future__ import annotations

from datetime import datetime, timezone

from src.guardrails.banned_questions import check_question
from src.schemas import Transcript, Turn
from src.storage import InterviewStore


class TranscriptRecorder:
    def __init__(self, store: InterviewStore, interview_id: str, candidate_name: str, role: str):
        self.store = store
        self.interview_id = interview_id
        existing = store.load_model(interview_id, "transcript.json", Transcript)
        self.transcript = existing or Transcript(
            interview_id=interview_id, candidate_name=candidate_name, role=role,
            started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        self.offset_ms = self.transcript.turns[-1].timestamp_ms + 1000 if self.transcript.turns else 0

    def add(self, speaker: str, text: str, timestamp_ms: int, node: str, question_id: str = "",
            interrupted: bool = False, latency_ms: int | None = None) -> Turn | None:
        text = (text or "").strip()
        if not text:
            return None
        turn = Turn(speaker=speaker, text=text, timestamp_ms=self.offset_ms + timestamp_ms, node=node,
                    interrupted=interrupted, question_id=question_id, latency_ms=latency_ms)
        self.transcript.turns.append(turn)
        if speaker == "agent":
            verdict = check_question(text)
            if not verdict.allowed:
                self.transcript.guardrail_flags.append(
                    f"banned_questions: agent speech at {node} touched {verdict.reason}")
        self.flush()
        return turn

    def add_flags(self, flags: list[str]) -> None:
        new = [f for f in flags if f not in self.transcript.guardrail_flags]
        if new:
            self.transcript.guardrail_flags.extend(new)
            self.flush()

    def flush(self) -> None:
        self.store.save_model(self.interview_id, "transcript.json", self.transcript)
