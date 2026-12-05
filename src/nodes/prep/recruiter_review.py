"""Node recruiter_review: HITL INTERRUPT. The graph genuinely pauses here.

``interrupt()`` checkpoints the graph to SQLite and returns control to the
caller (CLI or web UI). Nothing downstream - and no interview - can run until
someone resumes it with ``Command(resume={...})``:

    {"action": "approve", "reviewer": "...", "note": "..."}
    {"action": "edit",    "questions": [ {...PlanQuestion...}, ... ], "note": "..."}
    {"action": "reject",  "note": "why"}   -> planner regenerates using the note

Edited questions pass the banned-question guardrail; a blocked edit is refused
and the recruiter is asked again.
"""

from langgraph.types import interrupt

from src import config as settings
from src.agents.plan_validator import check_grounding
from src.guardrails.banned_questions import check_question
from src.nodes.prep._deps import get_store
from src.schemas import PlanQuestion
from src.state import PrepState


def _apply_edits(state: PrepState, edited: list[dict]) -> tuple[list[PlanQuestion], list[str], str]:
    original = {q.id: q for q in state.plan.questions}
    next_id = max([int(q.id[1:]) for q in state.plan.questions if q.id[1:].isdigit()] + [0]) + 1
    questions, edits = [], []
    for raw in edited:
        text = (raw.get("text") or "").strip()
        if not text:
            continue
        verdict = check_question(text)
        if not verdict.allowed:
            return [], [], f"Edited question blocked by guardrail: {verdict.reason}: {text!r}"
        base = original.get(raw.get("id", ""))
        if base is None:
            data = {"id": f"q{next_id}", "competency": "General", "source": "jd",
                    "source_reference": "added by recruiter", "difficulty": "medium"}
            next_id += 1
            data.update({k: v for k, v in raw.items() if k != "id" and v not in (None, "")})
            question = PlanQuestion(**data)
            edits.append(f"{question.id} added: {text[:80]}")
        else:
            question = base.model_copy(update={k: v for k, v in raw.items() if k in PlanQuestion.model_fields and k != "id"})
            changed = [k for k in ("text", "difficulty", "competency", "source", "source_reference")
                       if getattr(question, k) != getattr(base, k)]
            if changed:
                edits.append(f"{base.id} edited ({', '.join(changed)})")
        questions.append(question)
    removed = set(original) - {q.id for q in questions}
    edits += [f"{qid} removed" for qid in sorted(removed, key=lambda i: int(i[1:]) if i[1:].isdigit() else 0)]
    if [q.id for q in questions if q.id in original] != [qid for qid in original if qid not in removed]:
        edits.append("questions reordered")
    if not questions:
        return [], [], "An edited plan must keep at least one question."
    return questions, edits, ""


def recruiter_review_node(state: PrepState, config) -> dict:
    store = get_store(config)
    store.update_meta(state.interview_id, status="awaiting_review")
    decision = interrupt({
        "type": "plan_review",
        "interview_id": state.interview_id,
        "questions": [q.model_dump() for q in state.plan.questions],
        "github_grounded_count": state.plan.github_grounded_count,
        "grounding_checks": [c.model_dump() for c in state.plan.grounding_checks],
        "issues": state.planner_feedback,
        "error": state.review_error,
    }) or {}

    action = (decision.get("action") or "").lower()
    note = decision.get("note", "")
    plan = state.plan.model_copy(deep=True)
    plan.review_note = note

    if action == "approve":
        return {"plan": plan, "review_action": "approve", "review_error": ""}

    if action == "edit":
        questions, edits, error = _apply_edits(state, decision.get("questions") or [])
        if error:
            return {"review_action": "edit_invalid", "review_error": error}
        checks = [check_grounding(q, state.github) for q in questions if q.source == "github"]
        plan.questions = questions
        plan.grounding_checks = checks
        plan.github_grounded_count = sum(c.grounded for c in checks)
        plan.edits_made = plan.edits_made + edits
        return {"plan": plan, "review_action": "edit", "review_error": ""}

    if action == "reject":
        plan.review_status = "rejected"
        store.save_model(state.interview_id, "question_plan.json", plan)
        feedback = [f"The recruiter REJECTED the previous plan. Their note: {note or '(no note)'}"]
        return {"plan": plan, "review_action": "reject", "review_error": "",
                "regenerations": state.regenerations + 1, "plan_attempts": 0,
                "planner_feedback": feedback}

    return {"review_action": "edit_invalid", "review_error": f"Unknown action {action!r}; use approve, edit or reject."}


def route_after_review(state: PrepState) -> str:
    """CONDITIONAL EDGE: approve/edit -> finalize; reject -> regenerate (or stop); invalid -> ask again."""
    if state.review_action in ("approve", "edit"):
        return "finalize_plan"
    if state.review_action == "reject":
        return "question_planner" if state.regenerations <= settings.MAX_PLAN_ATTEMPTS else "end_rejected"
    return "recruiter_review"
