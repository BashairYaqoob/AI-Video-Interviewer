"""Node wrap_up: thank the candidate, explain next steps, end the interview."""

from src.nodes.interview._common import agent_turn
from src.state import Directive, InterviewState


def wrap_up_node(state: InterviewState) -> dict:
    first_name = state.candidate_name.split()[0] if state.candidate_name else ""
    text = (f"That's all from me. Thank you {first_name}, I really appreciated the conversation. "
            "The hiring team will review it and get back to you with next steps. Goodbye!")
    directive = Directive(node="wrap_up", kind="wrap_up", question_text=text, say=text,
                          instruction="Close warmly in two sentences: thank them by name, say the hiring team will review "
                                      "the interview and follow up with next steps, and say goodbye. Do not give any verdict.")
    return {"phase": "wrap_up", "directive": directive, "is_complete": True,
            "turns": state.turns + [agent_turn(state, "wrap_up", text)],
            "decisions": state.decisions + [f"wrap_up at {state.elapsed_s:.0f}s"]}
