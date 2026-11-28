"""Helpers shared by the live-interview nodes."""

from __future__ import annotations

from src import config
from src.guardrails.banned_questions import check_question
from src.schemas import PlanQuestion, Turn
from src.state import Directive, InterviewState

# Spoken verbatim by TTS when the interview enters a phase.
TRANSITION_LINES = {
    "resume_probe": "Let's start with your projects.",
    "jd_fit": "Thanks. Now a few things this role uses day to day.",
    "github_deepdive": "Before this call I went through your public GitHub, so I have a few questions about your actual code.",
    "scenario": "Let's finish with a short hypothetical.",
}
# Neutral acknowledgements (never praise: the agent must not signal how an answer was judged).
ACKS = ["Got it.", "Okay, thanks.", "Thanks.", "Understood.", "Okay."]


def ack(state: InterviewState) -> str:
    return ACKS[len(state.turns) % len(ACKS)]  # deterministic, so a replayed checkpoint says the same thing


PHASE_TRANSITIONS = {
    "resume_probe": "Move into the conversation naturally, starting with their resume.",
    "jd_fit": "Transition briefly: say you'd like to cover a few things the role needs day to day.",
    "github_deepdive": "Transition briefly: say you looked through their public GitHub before the call and have a few questions about their actual code.",
    "scenario": "Transition briefly: say you'd like to try a short hypothetical scenario.",
}


def agent_turn(state: InterviewState, node: str, text: str, question_id: str = "") -> Turn:
    return Turn(speaker="agent", text=text, timestamp_ms=state.now_ms, node=node, question_id=question_id)


def guarded_directive(state: InterviewState, directive: Directive) -> tuple[Directive | None, list[str]]:
    """Guardrail (a): nothing reaches the candidate without passing the banned-question check."""
    for text in (directive.question_text, directive.say, directive.instruction):
        verdict = check_question(text)
        if not verdict.allowed:
            return None, [f"banned_questions: blocked {directive.kind} at {directive.node}: {verdict.reason}"]
    return directive, []


def available_questions(state: InterviewState, phase: str) -> list[PlanQuestion]:
    return [q for q in state.plan
            if config.SOURCE_TO_PHASE.get(q.source) == phase and q.id not in state.asked_ids]


def pick_question(state: InterviewState, phase: str) -> PlanQuestion | None:
    """Unasked question for this phase whose difficulty is closest to the current target."""
    candidates = available_questions(state, phase)
    if not candidates:
        return None
    target = config.DIFFICULTIES.index(state.target_difficulty)
    order = {q.id: i for i, q in enumerate(state.plan)}
    return min(candidates, key=lambda q: (abs(config.DIFFICULTIES.index(q.difficulty) - target), order[q.id]))


def ask_plan_question(state: InterviewState, phase: str) -> dict:
    """Body of the four phase nodes (resume_probe, jd_fit, github_deepdive, scenario)."""
    flags: list[str] = []
    asked = list(state.asked_ids)
    while True:
        question = pick_question(state.model_copy(update={"asked_ids": asked}), phase)
        if question is None:
            break
        entering = state.phase != phase
        instruction = (
            (PHASE_TRANSITIONS.get(phase, "") + " " if entering else "")
            + "Then ask this question in your own natural words, keeping every specific name "
              "(repo, file, function, commit) exactly as written. Ask only this one question."
        )
        lead = TRANSITION_LINES.get(phase, "") if entering else ack(state)
        directive, blocked = guarded_directive(state, Directive(
            node=phase, kind="question", question_text=question.text, say=f"{lead} {question.text}".strip(),
            instruction=instruction, question_id=question.id))
        if directive is not None:
            counts = dict(state.phase_counts)
            counts[phase] = counts.get(phase, 0) + 1
            return {
                "phase": phase,
                "current_question": question,
                "asked_ids": asked + [question.id],
                "phase_counts": counts,
                "follow_up_count": 0,
                "recovery_count": 0,
                "directive": directive,
                "github_grounded_asked": state.github_grounded_asked + (question.source == "github"),
                "turns": state.turns + [agent_turn(state, phase, question.text, question.id)],
                "guardrail_flags": state.guardrail_flags + flags,
                "decisions": state.decisions + [f"{phase}: ask {question.id} ({question.difficulty}, target {state.target_difficulty})"],
            }
        flags += blocked
        asked.append(question.id)  # never retry a blocked question
    return {"phase": phase, "asked_ids": asked, "directive": None,
            "guardrail_flags": state.guardrail_flags + flags,
            "decisions": state.decisions + [f"{phase}: no askable question left"]}
