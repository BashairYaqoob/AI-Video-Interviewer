"""Node question_planner: 12 questions {competency, source, difficulty}, >=3 citing real code."""

from src.agents.question_planner import plan_questions
from src.nodes.prep._deps import get_llm
from src.state import PrepState


def question_planner_node(state: PrepState, config) -> dict:
    output = plan_questions(state.jd, state.resume, state.github, state.gap,
                            feedback=state.planner_feedback, llm=get_llm(config))
    return {"drafts": output.questions, "plan_attempts": state.plan_attempts + 1}
