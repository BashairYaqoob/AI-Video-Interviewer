"""Node intro: greet by name, disclose AI, confirm consent to record, explain the format."""

from src.nodes.interview._common import agent_turn
from src.state import Directive, InterviewState


def intro_node(state: InterviewState) -> dict:
    first_name = state.candidate_name.split()[0] if state.candidate_name else "there"
    text = (f"Hi {first_name}, thanks for joining. I'm Alex, an AI interviewer, and I'll be running your first-round "
            f"interview for the {state.role} role. We'll spend about ten minutes on your projects, a few role "
            "fundamentals, some of your GitHub code, and your questions for us. You can interrupt me any time. "
            "This call is recorded for the hiring team. Is that okay, and are you ready to start?")
    directive = Directive(
        node="intro", kind="greet", question_text=text, say=text,
        instruction=(
            f"Greet {first_name} warmly by name. Clearly say you are an AI interviewer, not a human, "
            f"conducting a first-round interview for the {state.role} role. Say the call is being recorded "
            "for the hiring team and takes about ten minutes: their projects, some role fundamentals, a look "
            "at their GitHub code, and time for their questions. Ask if that's okay and if they're ready."
        ),
    )
    return {
        "phase": "intro",
        "directive": directive,
        "started_at_ms": state.started_at_ms or state.now_ms,
        "turns": state.turns + [agent_turn(state, "intro", text)],
    }
