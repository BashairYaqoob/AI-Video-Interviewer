"""InterviewDriver: connects realtime events to the LangGraph interview graph.

LiveKit-agnostic on purpose (the agent passes in ``speak``/``cue`` callbacks),
so the whole turn loop is unit-tested without a call (tests/test_realtime_driver.py).

Turn loop
  candidate finishes speaking ─► handle_candidate_turn(text)
      graph.ainvoke(Command(resume=CandidateEvent))   # listen -> assess -> route -> next node -> listen (pauses)
      read directive from the checkpointed state
      speak(directive)                               # the voice model phrases it
  15 s of silence ─► handle_silence()                # same path, kind="silence" -> recovery node
  recruiter (live-join) ─► inject(question) / end()

Everything goes through one asyncio.Lock so a late transcript, a silence
timer and a recruiter command can never advance the graph twice.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Awaitable, Callable, Optional

from langgraph.types import Command

from src.graph import ainterview_snapshot
from src.realtime.barge_in import TurnTracker
from src.realtime.transcript_recorder import TranscriptRecorder
from src.state import Directive, InterviewState

logger = logging.getLogger(__name__)

SpeakFn = Callable[[str, Directive], Awaitable[None]]
CueFn = Callable[[str], Awaitable[None]]
DUPLICATE_WINDOW_MS = 4000


_NOISE_TAG = re.compile(r"<[^>]{1,20}>")


def clean_transcript(text: str) -> str:
    """Drops speech-to-text artefacts ('<noise>', '.', 'う う') that must never count as an answer."""
    text = _NOISE_TAG.sub(" ", text or "")
    text = " ".join(text.split())
    # at least one real word (2+ letters); stray syllables like "う う う" or "." are not an answer
    return text if any(sum(ch.isalpha() for ch in w) >= 2 for w in text.split()) else ""


def render_instructions(directive: Directive, reconnect: bool = False) -> str:
    prefix = ("The call dropped and the candidate has just reconnected. Briefly welcome them back and say it's "
              "no problem, then continue: ") if reconnect else ""
    line = f'\nThe line to deliver: "{directive.question_text}"' if directive.kind not in ("answer_candidate",) else ""
    return f"{prefix}{directive.instruction}{line}\nSay it now in under 60 words, then stop and listen."


class InterviewDriver:
    def __init__(self, graph, thread_id: str, tracker: TurnTracker, recorder: TranscriptRecorder,
                 speak: SpeakFn, cue: Optional[CueFn] = None,
                 on_complete: Optional[Callable[[], Awaitable[None]]] = None):
        self.graph = graph
        self.cfg = {"configurable": {"thread_id": thread_id}}
        self.tracker = tracker
        self.recorder = recorder
        self._speak = speak
        self._cue = cue
        self._on_complete = on_complete
        self.lock = asyncio.Lock()
        self.injected: list[str] = []
        self.paused = False
        self.complete = False
        self._flag_count = 0
        self._last_answer: tuple[str, int] = ("", -DUPLICATE_WINDOW_MS)
        self.current: Directive | None = None

    async def state(self) -> tuple[InterviewState | None, tuple]:
        return await ainterview_snapshot(self.graph, self.cfg)

    async def start(self, initial: InterviewState) -> str:
        """Fresh interview -> intro. Existing checkpoint -> resume at the last node. Returns 'fresh'|'resumed'|'done'."""
        async with self.lock:
            existing, pending = await self.state()
            if existing is None:
                initial = initial.model_copy(update={"started_at_ms": self.tracker.ms(), "now_ms": self.tracker.ms()})
                await self.graph.ainvoke(initial.model_dump(), self.cfg)
                mode = "fresh"
            elif not pending:
                mode = "done"
            else:
                mode = "resumed"
            state, _ = await self.state()
        if mode == "done":
            await self._say(state.directive, reconnect=False, closing_only=True)
            return mode
        await self._say(state.directive, reconnect=(mode == "resumed"))
        return mode

    async def handle_candidate_turn(self, text: str) -> None:
        text = clean_transcript(text)
        if not text:
            logger.info("ignoring noise-only transcript")
            return
        # The same final transcript can be delivered twice (turn-completed hook + transcription
        # event); never let it answer two questions.
        key = " ".join(text.lower().split())
        if key and key == self._last_answer[0] and self.tracker.ms() - self._last_answer[1] < DUPLICATE_WINDOW_MS:
            logger.info("dropping duplicate transcript %r", text[:60])
            return
        self._last_answer = (key, self.tracker.ms())
        await self._advance({"kind": "answer", "text": text})

    async def handle_silence(self) -> None:
        if self.tracker.should_fire_silence():
            await self._advance({"kind": "silence"})

    async def inject(self, question: str) -> None:
        self.injected.append(question)

    async def end(self) -> None:
        await self._advance({"kind": "end"})

    async def _advance(self, event: dict) -> None:
        if self.complete or self.paused:
            return
        async with self.lock:
            if event["kind"] in ("answer", "silence") and not self.tracker.awaiting_answer:
                logger.info("ignoring %s event: no question is waiting for an answer", event["kind"])
                return
            _, pending = await self.state()
            if pending != ("listen",):
                logger.info("ignoring %s event; graph is at %s", event["kind"], pending)
                return
            self.tracker.awaiting_answer = False
            if event["kind"] == "answer":
                answered = self.current
                self.recorder.add("candidate", event["text"], self.tracker.ms(),
                                  answered.node if answered else "intro", answered.question_id if answered else "")
            event.update(timestamp_ms=self.tracker.ms(), interrupted_agent=self.tracker.take_interrupt_flag(),
                         injected_questions=self.injected)
            self.injected = []
            await self.graph.ainvoke(Command(resume=event), self.cfg)
            state, pending = await self.state()
            new_flags = state.guardrail_flags[self._flag_count:]
            self._flag_count = len(state.guardrail_flags)
        if new_flags:
            self.recorder.add_flags(new_flags)
        if self._cue and event["kind"] == "answer":
            await self._cue("acknowledge")
        await self._say(state.directive)
        if not pending:
            self.complete = True
            if self._on_complete:
                await self._on_complete()

    async def _say(self, directive: Directive | None, reconnect: bool = False, closing_only: bool = False) -> None:
        if directive is None:
            return
        if self._cue:
            await self._cue(directive.kind)
        if closing_only:
            directive = Directive(node="wrap_up", kind="wrap_up", question_text="This interview has already finished.",
                                  instruction="Tell the candidate politely that this interview has already been "
                                              "completed and the hiring team will be in touch. Say goodbye.")
        self.current = directive
        await self._speak(render_instructions(directive, reconnect), directive)
        self.tracker.awaiting_answer = directive.kind != "wrap_up"
