"""Node assess: classify the candidate's last turn (deterministic, <1 ms; see answer_assessor).

The classification is what the conditional edge ``route_after_assess`` in
src/graph.py branches on.
"""

from src.agents.answer_assessor import assess_answer
from src.state import InterviewState


def assess_node(state: InterviewState) -> dict:
    is_follow_up = bool(state.directive and state.directive.kind in ("follow_up", "verify"))
    assessment = assess_answer(
        state.last_answer if state.last_event_kind == "answer" else "",
        state.current_question,
        phase="candidate_qs" if state.phase == "candidate_qs" else state.phase,
        event_kind=state.last_event_kind,
        resume=state.resume,
        github=state.github,
        is_follow_up=is_follow_up,
    )
    return {"last_assessment": assessment}
