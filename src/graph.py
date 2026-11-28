"""The two LangGraph graphs: state, nodes and edges in one place.

PHASE 1  build_prep_graph()       offline; pauses at recruiter_review (HITL)
PHASE 2  build_interview_graph()  live; pauses at listen for every candidate turn

Every conditional edge is a small pure function of the typed state, defined
below and unit-tested in tests/test_interview_graph.py. Both graphs take a
checkpointer; the CLI, web server and realtime agent pass SQLite savers so a
crashed process or a dropped call resumes at the last completed node.

Render the diagram:  python scripts/export_graph.py  (writes docs/graph.md)
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from src import config
from src.checkpointing import memory_saver
from src.nodes.interview._common import available_questions
from src.nodes.interview.advance import advance_node
from src.nodes.interview.assess import assess_node
from src.nodes.interview.candidate_questions import candidate_questions_node
from src.nodes.interview.follow_up import follow_up_node
from src.nodes.interview.github_deepdive import github_deepdive_node
from src.nodes.interview.intro import intro_node
from src.nodes.interview.jd_fit import jd_fit_node
from src.nodes.interview.listen import listen_node
from src.nodes.interview.raise_difficulty import raise_difficulty_node
from src.nodes.interview.recovery import recovery_node
from src.nodes.interview.recruiter_question import recruiter_question_node
from src.nodes.interview.resume_probe import resume_probe_node
from src.nodes.interview.scenario import scenario_node
from src.nodes.interview.verify_claim import verify_claim_node
from src.nodes.interview.wrap_up import wrap_up_node
from src.nodes.prep.finalize_plan import end_rejected_node, finalize_plan_node
from src.nodes.prep.gap_analysis import gap_analysis_node
from src.nodes.prep.github_agent import github_agent_node
from src.nodes.prep.parse_jd import parse_jd_node
from src.nodes.prep.parse_resume import parse_resume_node
from src.nodes.prep.question_planner import question_planner_node
from src.nodes.prep.recruiter_review import recruiter_review_node, route_after_review
from src.nodes.prep.validate_plan import route_after_validation, validate_plan_node
from src.state import InterviewState, PrepState

# ==========================================================================
# PHASE 1: prep graph
# ==========================================================================


def build_prep_graph(checkpointer=None):
    g = StateGraph(PrepState)
    g.add_node("parse_jd", parse_jd_node)
    g.add_node("parse_resume", parse_resume_node)
    g.add_node("github_agent", github_agent_node)
    g.add_node("gap_analysis", gap_analysis_node)
    g.add_node("question_planner", question_planner_node)
    g.add_node("validate_plan", validate_plan_node)
    g.add_node("recruiter_review", recruiter_review_node)
    g.add_node("finalize_plan", finalize_plan_node)
    g.add_node("end_rejected", end_rejected_node)

    g.add_edge(START, "parse_jd")  # JD and resume are parsed in parallel
    g.add_edge(START, "parse_resume")
    g.add_edge("parse_resume", "github_agent")
    g.add_edge(["parse_jd", "github_agent"], "gap_analysis")  # join
    g.add_edge("gap_analysis", "question_planner")
    g.add_edge("question_planner", "validate_plan")
    g.add_conditional_edges("validate_plan", route_after_validation,
                            ["question_planner", "recruiter_review"])
    g.add_conditional_edges("recruiter_review", route_after_review,
                            ["finalize_plan", "question_planner", "recruiter_review", "end_rejected"])
    g.add_edge("finalize_plan", END)
    g.add_edge("end_rejected", END)
    return g.compile(checkpointer=checkpointer or memory_saver())


# ==========================================================================
# PHASE 2: live interview graph - conditional edges
# ==========================================================================


def route_after_assess(state: InterviewState) -> str:
    """CONDITIONAL EDGE 1: what kind of turn comes next, given the last answer.

    shallow  -> follow_up        (max MAX_FOLLOW_UPS per topic, then move on)
    strong   -> raise_difficulty
    bluff    -> verify_claim     ("walk me through that file/commit"; once per topic)
    silence / off-topic / "repeat that" -> recovery (max MAX_RECOVERIES per topic)
    time spent or end requested -> wrap_up
    """
    a = state.last_assessment.quality if state.last_assessment else "adequate"
    topic = state.current_question.id if state.current_question else ""

    if a == "end_request":
        return "wrap_up"
    if state.phase == "candidate_qs":
        if (a == "has_question" and state.candidate_questions_answered < config.MAX_CANDIDATE_QUESTIONS
                and state.elapsed_s < state.time_budget_s + 60):
            return "candidate_questions"
        return "wrap_up"
    if state.elapsed_s >= state.time_budget_s:
        return "wrap_up"
    if a in ("silence", "repeat_request", "off_topic"):
        return "recovery" if state.recovery_count < config.MAX_RECOVERIES else "advance"
    if state.phase == "intro":
        return "advance"
    if a == "bluff" and state.follow_up_count < config.MAX_FOLLOW_UPS:
        return "verify_claim" if topic not in state.verified_topics else "follow_up"
    if a in ("shallow", "bluff") and state.follow_up_count < config.MAX_FOLLOW_UPS:
        return "follow_up"
    if a == "strong":
        return "raise_difficulty"
    return "advance"


def route_next(state: InterviewState) -> str:
    """CONDITIONAL EDGE 2: which interview phase to go to after a topic closes."""
    if state.injected_queue:
        return "recruiter_question"
    if state.elapsed_s >= state.time_budget_s:
        return "wrap_up"
    if state.elapsed_s >= state.time_budget_s - config.CANDIDATE_QS_RESERVE_S:
        return "candidate_questions"

    order = config.PHASE_ORDER
    start = order.index(state.phase) if state.phase in order else 0
    for phase in order[start:]:
        if state.elapsed_s >= config.PHASE_DEADLINES[phase] * state.time_budget_s:
            continue  # this phase's time window has passed
        if state.phase_counts.get(phase, 0) < config.PHASE_QUOTAS[phase] and available_questions(state, phase):
            return phase
    # Quotas met but the interview is still short of the 8-minute minimum: keep going.
    if state.elapsed_s < config.MIN_INTERVIEW_S:
        for phase in order:
            if available_questions(state, phase):
                return phase
    return "candidate_questions"


def route_after_ask(state: InterviewState) -> str:
    """CONDITIONAL EDGE 3: a question blocked by the guardrail is never spoken; move on instead."""
    return "listen" if state.directive is not None and not state.is_complete else "advance"


# ==========================================================================
# PHASE 2: live interview graph
# ==========================================================================

ASK_NODES = ["resume_probe", "jd_fit", "github_deepdive", "scenario"]


def build_interview_graph(checkpointer=None):
    g = StateGraph(InterviewState)
    g.add_node("intro", intro_node)
    g.add_node("listen", listen_node)
    g.add_node("assess", assess_node)
    g.add_node("resume_probe", resume_probe_node)
    g.add_node("jd_fit", jd_fit_node)
    g.add_node("github_deepdive", github_deepdive_node)
    g.add_node("scenario", scenario_node)
    g.add_node("follow_up", follow_up_node)
    g.add_node("verify_claim", verify_claim_node)
    g.add_node("recovery", recovery_node)
    g.add_node("raise_difficulty", raise_difficulty_node)
    g.add_node("advance", advance_node)
    g.add_node("recruiter_question", recruiter_question_node)
    g.add_node("candidate_questions", candidate_questions_node)
    g.add_node("wrap_up", wrap_up_node)

    g.add_edge(START, "intro")
    g.add_edge("intro", "listen")
    g.add_edge("listen", "assess")
    g.add_conditional_edges("assess", route_after_assess, [
        "follow_up", "verify_claim", "recovery", "raise_difficulty", "advance",
        "candidate_questions", "wrap_up"])
    g.add_edge("raise_difficulty", "advance")
    g.add_conditional_edges("advance", route_next, ASK_NODES + [
        "candidate_questions", "recruiter_question", "wrap_up"])
    for node in ASK_NODES + ["follow_up", "verify_claim", "recovery"]:
        g.add_conditional_edges(node, route_after_ask, ["listen", "advance"])
    g.add_edge("recruiter_question", "listen")
    g.add_edge("candidate_questions", "listen")
    g.add_edge("wrap_up", END)
    return g.compile(checkpointer=checkpointer or memory_saver())


def interview_snapshot(graph, cfg) -> tuple[InterviewState | None, tuple]:
    """Current interview state as a typed object plus the pending node names."""
    snap = graph.get_state(cfg)
    return (InterviewState.model_validate(snap.values) if snap.values else None), snap.next


async def ainterview_snapshot(graph, cfg) -> tuple[InterviewState | None, tuple]:
    snap = await graph.aget_state(cfg)
    return (InterviewState.model_validate(snap.values) if snap.values else None), snap.next
