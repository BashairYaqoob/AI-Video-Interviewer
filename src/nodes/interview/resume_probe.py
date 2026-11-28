"""Node resume_probe: Probe the candidate's resume claims and projects."""

from src.nodes.interview._common import ask_plan_question
from src.state import InterviewState


def resume_probe_node(state: InterviewState) -> dict:
    return ask_plan_question(state, "resume_probe")
