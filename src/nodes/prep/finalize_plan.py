"""Node finalize_plan: persist the human-approved plan. Only now may an interview start."""

from src.nodes.prep._deps import get_store
from src.state import PrepState


def finalize_plan_node(state: PrepState, config) -> dict:
    plan = state.plan.model_copy(update={"approved_by_human": True, "review_status": "approved"})
    store = get_store(config)
    store.save_model(state.interview_id, "question_plan.json", plan)
    store.update_meta(state.interview_id, status="approved", role=state.jd.title,
                      candidate_name=state.resume.candidate_name)
    return {"plan": plan, "status": "approved"}


def end_rejected_node(state: PrepState, config) -> dict:
    get_store(config).update_meta(state.interview_id, status="rejected")
    return {"status": "rejected"}
