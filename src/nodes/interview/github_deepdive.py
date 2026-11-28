"""Node github_deepdive: Ask about the candidate's real code: a specific repo, file or commit."""

from src.nodes.interview._common import ask_plan_question
from src.state import InterviewState


def github_deepdive_node(state: InterviewState) -> dict:
    return ask_plan_question(state, "github_deepdive")
