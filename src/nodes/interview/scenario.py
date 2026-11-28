"""Node scenario: A hypothetical scenario built from the JD (e.g. retrieval quality dropped in production)."""

from src.nodes.interview._common import ask_plan_question
from src.state import InterviewState


def scenario_node(state: InterviewState) -> dict:
    return ask_plan_question(state, "scenario")
