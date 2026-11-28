"""Node jd_fit: Test the JD's must-haves (Python, LLM frameworks, RAG, Git/REST)."""

from src.nodes.interview._common import ask_plan_question
from src.state import InterviewState


def jd_fit_node(state: InterviewState) -> dict:
    return ask_plan_question(state, "jd_fit")
