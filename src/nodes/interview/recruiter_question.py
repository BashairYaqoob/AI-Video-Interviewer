"""Node recruiter_question: ask a question injected live by a silently-joined recruiter.

Injected questions were already checked by the banned-question guardrail in
``listen`` before being queued.
"""

from src.nodes.interview._common import agent_turn
from src.schemas import PlanQuestion
from src.state import Directive, InterviewState


def recruiter_question_node(state: InterviewState) -> dict:
    text, rest = state.injected_queue[0], state.injected_queue[1:]
    qid = f"r{sum(1 for t in state.turns if t.node == 'recruiter_question') + 1}"
    question = PlanQuestion(id=qid, text=text, competency="Recruiter question", source="jd",
                            source_reference="injected live by recruiter")
    directive = Directive(node="recruiter_question", kind="recruiter_question", question_text=text,
                          say=f"One more question, from the hiring team. {text}",
                          question_id=qid,
                          instruction=f"Ask this question from the hiring team, in natural words: \"{text}\"")
    return {"injected_queue": rest, "current_question": question, "directive": directive,
            "follow_up_count": 0, "recovery_count": 0,
            "turns": state.turns + [agent_turn(state, "recruiter_question", text, qid)],
            "decisions": state.decisions + [f"recruiter_question {qid}"]}
