"""Node validate_plan: deterministic grounding + guardrail checks on the planner output.

Builds output/prep/question_plan.json (approved_by_human=false until the
recruiter decides). Failures become feedback for the next planner attempt.
"""

from src import config as settings
from src.agents.plan_validator import validate_plan
from src.nodes.prep._deps import get_store
from src.schemas import QuestionPlan
from src.state import PrepState


def validate_plan_node(state: PrepState, config) -> dict:
    result = validate_plan(state.drafts, state.github)
    plan = QuestionPlan(
        questions=result.questions,
        approved_by_human=False,
        interview_id=state.interview_id,
        candidate_name=state.resume.candidate_name,
        role=state.jd.title,
        review_status="pending",
        grounding_checks=result.checks,
        github_grounded_count=result.grounded_count,
        edits_made=[],
    )
    get_store(config).save_model(state.interview_id, "question_plan.json", plan)
    feedback = result.issues + result.blocked
    return {
        "plan": plan,
        "validation_passed": result.passed,
        "planner_feedback": feedback,
    }


def route_after_validation(state: PrepState) -> str:
    """CONDITIONAL EDGE: retry the planner with feedback, or hand the plan to the recruiter."""
    if state.validation_passed or state.plan_attempts >= settings.MAX_PLAN_ATTEMPTS:
        return "recruiter_review"
    return "question_planner"
