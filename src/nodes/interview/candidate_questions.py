"""Node candidate_questions: invite the candidate's questions, then answer them from the JD only.

The agent must never invent facts about the company (brief §10). It answers
only from the job description; anything else is deferred to the hiring team.
"""

from src.nodes.interview._common import agent_turn
from src.state import Directive, InterviewState


def _jd_facts(state: InterviewState) -> str:
    jd = state.jd
    return (f"Role: {jd.title}. Company: {jd.company or 'not stated'}. Location: {jd.location or 'not stated'}. "
            f"Seniority: {jd.seniority}. Must-haves: {', '.join(jd.must_have_skills)}. "
            f"Responsibilities: {'; '.join(jd.responsibilities)}.")


def candidate_questions_node(state: InterviewState) -> dict:
    if state.phase != "candidate_qs":
        text = "We're nearly at time. What questions do you have for me about the role?"
        directive = Directive(node="candidate_questions", kind="invite_questions", question_text=text,
                              say=f"Thanks for your answers. {text}",
                              instruction="Thank them briefly for their answers so far, then invite their questions about the role or the team.")
        return {"phase": "candidate_qs", "directive": directive, "current_question": None,
                "follow_up_count": 0, "recovery_count": 0,
                "turns": state.turns + [agent_turn(state, "candidate_questions", text)],
                "decisions": state.decisions + ["invite candidate questions"]}

    text = "[answer to the candidate's question, grounded in the job description]"
    directive = Directive(
        node="candidate_questions", kind="answer_candidate", question_text="Anything else you'd like to ask?",
        instruction=(
            f"The candidate asked: \"{state.last_answer[:300]}\". Answer in two or three sentences using ONLY these facts: "
            f"{_jd_facts(state)} If the answer is not in these facts (salary, team size, timelines, benefits...), say honestly "
            "that you don't have that detail and the hiring team will follow up. Never invent facts. Then ask if they have anything else."
        ),
    )
    return {"directive": directive,
            "candidate_questions_answered": state.candidate_questions_answered + 1,
            "turns": state.turns + [agent_turn(state, "candidate_questions", text)],
            "decisions": state.decisions + [f"answer candidate question {state.candidate_questions_answered + 1}"]}
