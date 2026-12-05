"""Node follow_up: the answer was shallow -> one deeper probe on the same topic (max 2 per topic)."""

from src import config
from src.nodes.interview._common import ack, agent_turn, guarded_directive
from src.state import Directive, InterviewState

PROBES = {
    "code": "Can you walk me through what {file} actually does, step by step, in your own code?",
    "example": "Can you give me one specific example of that from something you built?",
    "numbers": "Did you measure anything there? Sizes, latency, accuracy, anything concrete?",
    "tradeoff": "What alternatives did you consider, and why did you go with that approach?",
    "own_role": "Which part of that did you personally build or decide?",
}


def build_probe(state: InterviewState) -> tuple[str, str]:
    question = state.current_question
    missing = state.last_assessment.missing if state.last_assessment else []
    # Prefer the most informative missing piece, skipping one we already probed on this topic.
    already = {t.text for t in state.turns[-6:] if t.speaker == "agent"}
    file = question.source_reference.split("/", 1)[-1] if question and question.source == "github" else "that part"
    for key in ("code", "example", "numbers", "tradeoff", "own_role"):
        if key in missing:
            probe = PROBES[key].format(file=file)
            if probe not in already:
                return key, probe
    return "example", PROBES["example"]


def follow_up_node(state: InterviewState) -> dict:
    key, probe = build_probe(state)
    question = state.current_question
    triggers = ", ".join(question.follow_up_triggers) if question and question.follow_up_triggers else ""
    instruction = (
        "Their answer was thin. Acknowledge one thing they said in a few words (no praise inflation), "
        f"then ask exactly ONE follow-up that pushes for {key.replace('_', ' ')}. Base it on what they "
        f"just said: \"{state.last_answer[:240]}\". "
        + (f"Planned follow-up angles for this topic: {triggers}. " if triggers else "")
        + f"Suggested wording: \"{probe}\""
    )
    directive, flags = guarded_directive(state, Directive(
        node="follow_up", kind="follow_up", question_text=probe, say=f"{ack(state)} {probe}", instruction=instruction,
        question_id=question.id if question else ""))
    if directive is None:
        return {"guardrail_flags": state.guardrail_flags + flags, "directive": None,
                "follow_up_count": state.follow_up_count + 1}
    return {
        "directive": directive,
        "follow_up_count": state.follow_up_count + 1,
        "turns": state.turns + [agent_turn(state, "follow_up", probe, directive.question_id)],
        "decisions": state.decisions + [f"follow_up {state.follow_up_count + 1}/{config.MAX_FOLLOW_UPS} on {directive.question_id}: {key}"],
    }
