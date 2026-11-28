"""Phase 2 live interview graph: conditional edges, caps, barge-in, resume after a dropped call."""

from __future__ import annotations

import asyncio

import pytest
from langgraph.types import Command

from src import config
from src.checkpointing import async_sqlite_saver
from src.graph import (
    ainterview_snapshot, build_interview_graph, interview_snapshot, route_after_assess, route_next,
)
from src.state import AnswerAssessment

SHALLOW = "It was fine, I used some stuff."
STRONG = ("I wrote the handler in bot.js myself. Messages arrive through Baileys, I load per-user memory from "
          "a JSON file keyed by remoteJid, then call the LangChain RAG chain with k=4 because k=8 added noise; "
          "I measured about 2 seconds per reply on 30 test messages, and the trade-off was memory size.")


class Driver:
    """Drives the graph like the realtime agent does, with a fake clock."""

    def __init__(self, state, step_ms=30_000):
        self.graph = build_interview_graph()
        self.cfg = {"configurable": {"thread_id": "t"}}
        self.clock = state.started_at_ms
        self.step_ms = step_ms
        self.graph.invoke(state.model_dump(), self.cfg)

    @property
    def state(self):
        return interview_snapshot(self.graph, self.cfg)[0]

    @property
    def done(self):
        return not interview_snapshot(self.graph, self.cfg)[1]

    def say(self, text="", kind="answer", **extra):
        self.clock += self.step_ms
        self.graph.invoke(Command(resume={"kind": kind, "text": text, "timestamp_ms": self.clock, **extra}), self.cfg)
        return self.state


def test_intro_greets_by_name_and_discloses_ai(interview_state):
    d = Driver(interview_state)
    directive = d.state.directive
    assert directive.kind == "greet"
    assert "Ayesha" in directive.question_text and "AI interviewer" in directive.question_text
    assert "recorded" in directive.question_text


def test_flow_follows_the_brief_phase_order(interview_state):
    d = Driver(interview_state, step_ms=20_000)
    phases = []
    d.say("Yes, I'm ready.")
    while not d.done:
        if d.state.phase not in phases:
            phases.append(d.state.phase)
        d.say(STRONG if d.state.phase != "candidate_qs" else "No, that's all, thank you.")
    phases.append(d.state.phase)
    assert phases == ["resume_probe", "jd_fit", "github_deepdive", "scenario", "candidate_qs", "wrap_up"]


def test_shallow_answer_gets_max_two_probes_then_moves_on(interview_state):
    d = Driver(interview_state)
    d.say("Yes")
    first = d.state.current_question.id
    kinds = []
    for _ in range(3):
        d.say(SHALLOW)
        kinds.append(d.state.directive.kind)
    assert kinds == ["follow_up", "follow_up", "question"]
    assert d.state.current_question.id != first  # moved on: no infinite loop
    assert sum("follow_up" in x for x in d.state.decisions) == config.MAX_FOLLOW_UPS


def test_follow_up_cap_is_configurable(interview_state, monkeypatch):
    monkeypatch.setattr(config, "MAX_FOLLOW_UPS", 1)
    d = Driver(interview_state)
    d.say("Yes")
    d.say(SHALLOW)
    assert d.state.directive.kind == "follow_up"
    d.say(SHALLOW)
    assert d.state.directive.kind == "question"


def test_strong_answer_raises_difficulty(interview_state):
    d = Driver(interview_state)
    d.say("Yes")
    assert d.state.target_difficulty == "easy"
    d.say(STRONG)
    assert d.state.target_difficulty == "medium"
    assert d.state.directive.kind == "question"


def test_bluff_on_code_question_triggers_verification(interview_state):
    state = interview_state.model_copy(update={"phase": "github_deepdive"})
    d = Driver(state)
    d.say("Yes")
    while d.state.current_question is None or d.state.current_question.source != "github":
        d.say(STRONG)
    bluff = ("Basically it uses RAG with embeddings and a vector database and LangChain and an LLM, it is a "
             "very scalable retrieval architecture with context windows and tokens, the industry standard approach.")
    d.say(bluff)
    assert d.state.last_assessment.quality == "bluff"
    assert d.state.directive.kind == "verify"
    assert d.state.current_question.source_reference.split("@")[0].split("/")[0] in d.state.directive.question_text


def test_claiming_unknown_project_is_verified(interview_state):
    d = Driver(interview_state)
    d.say("Yes")
    d.say("I did the same thing in my QuantumTrader project, which handled ten thousand users with Kafka.")
    assert d.state.directive.kind == "verify"
    assert "QuantumTrader" in d.state.directive.question_text


def test_silence_triggers_recovery_then_moves_on(interview_state):
    d = Driver(interview_state)
    d.say("Yes")
    q = d.state.current_question.id
    d.say(kind="silence")
    assert d.state.directive.kind == "recovery"
    d.say(kind="silence")
    assert d.state.directive.kind == "recovery"
    d.say(kind="silence")
    assert d.state.current_question.id != q


def test_repeat_request_repeats_the_same_question(interview_state):
    d = Driver(interview_state)
    d.say("Yes")
    asked = d.state.directive.question_text
    d.say("Sorry, can you repeat that?")
    assert d.state.directive.kind == "recovery"
    assert d.state.directive.question_text == asked


def test_time_budget_jumps_to_wrap_up(interview_state):
    d = Driver(interview_state.model_copy(update={"time_budget_s": 120}), step_ms=70_000)
    d.say("Yes")
    d.say(SHALLOW)  # 140 s > budget
    assert d.state.phase == "wrap_up" and d.state.is_complete and d.done


def test_candidate_questions_are_answered_then_wrap_up(interview_state):
    d = Driver(interview_state.model_copy(update={"time_budget_s": 200}), step_ms=40_000)
    d.say("Yes")
    while d.state.phase != "candidate_qs":
        d.say(STRONG)
    d.say("What does a typical week look like for this team?")
    assert d.state.directive.kind == "answer_candidate"
    assert "Never invent facts" in d.state.directive.instruction
    d.say("No, that's all.")
    assert d.state.phase == "wrap_up" and d.done


def test_at_least_three_github_questions_asked_even_with_slow_answers(interview_state):
    d = Driver(interview_state, step_ms=45_000)
    d.say("Yes")
    while not d.done:
        d.say(SHALLOW if d.state.phase != "candidate_qs" else "No.")
    assert d.state.github_grounded_asked >= 3


def test_barge_in_marks_previous_agent_turn_interrupted(interview_state):
    d = Driver(interview_state)
    d.say("Sorry to cut in, yes I'm ready.", interrupted_agent=True)
    agent_turns = [t for t in d.state.turns if t.speaker == "agent"]
    assert agent_turns[0].interrupted is True
    assert agent_turns[-1].interrupted is False


def test_recruiter_injected_question_is_asked_next_and_banned_one_blocked(interview_state):
    d = Driver(interview_state)
    d.say("Yes", injected_questions=["How old are you?", "How do you write tests for an LLM app?"])
    assert d.state.directive.kind == "recruiter_question"
    assert d.state.directive.question_text == "How do you write tests for an LLM app?"
    assert any("age" in f for f in d.state.guardrail_flags)
    assert all("How old" not in t.text for t in d.state.turns)


def test_banned_plan_question_is_never_spoken(interview_state):
    plan = list(interview_state.plan)
    plan[0] = plan[0].model_copy(update={"text": "Are you married? Walk me through your WhatsApp bot."})
    d = Driver(interview_state.model_copy(update={"plan": plan}))
    d.say("Yes")
    assert d.state.current_question.id != "q1"
    assert all("married" not in t.text for t in d.state.turns)
    assert any("marital_status" in f for f in d.state.guardrail_flags)


@pytest.mark.parametrize("quality,expected", [
    ("shallow", "follow_up"), ("strong", "raise_difficulty"), ("bluff", "verify_claim"),
    ("silence", "recovery"), ("off_topic", "recovery"), ("repeat_request", "recovery"),
    ("adequate", "advance"), ("end_request", "wrap_up"),
])
def test_route_after_assess_table(interview_state, quality, expected):
    state = interview_state.model_copy(update={
        "phase": "jd_fit", "current_question": interview_state.plan[2],
        "last_assessment": AnswerAssessment(quality=quality)})
    assert route_after_assess(state) == expected


def test_route_next_skips_phase_whose_window_passed(interview_state):
    state = interview_state.model_copy(update={"phase": "resume_probe", "now_ms": 1_000 + 200_000})
    assert route_next(state) == "jd_fit"  # 200 s > 25% of 720 s
    late = interview_state.model_copy(update={"phase": "resume_probe", "now_ms": 1_000 + 320_000})
    assert route_next(late) == "github_deepdive"


def test_dropped_call_resumes_at_last_node_from_sqlite(interview_state, tmp_path):
    async def scenario():
        db = tmp_path / "live.sqlite"
        cfg = {"configurable": {"thread_id": "interview-ayesha"}}
        async with async_sqlite_saver(db) as saver:
            graph = build_interview_graph(saver)
            await graph.ainvoke(interview_state.model_dump(), cfg)
            await graph.ainvoke(Command(resume={"text": "Yes", "timestamp_ms": 5_000}), cfg)
            await graph.ainvoke(Command(resume={"text": SHALLOW, "timestamp_ms": 9_000}), cfg)
            before, _ = await ainterview_snapshot(graph, cfg)
        # process dies; a new agent process reconnects with the same thread id
        async with async_sqlite_saver(db) as saver:
            graph = build_interview_graph(saver)
            after, nxt = await ainterview_snapshot(graph, cfg)
            assert nxt == ("listen",)
            assert after.directive == before.directive and after.directive.kind == "follow_up"
            assert after.follow_up_count == 1 and len(after.turns) == len(before.turns)
            await graph.ainvoke(Command(resume={"text": STRONG, "timestamp_ms": 12_000}), cfg)
            resumed, _ = await ainterview_snapshot(graph, cfg)
            assert resumed.target_difficulty == "medium"

    asyncio.run(scenario())


def test_every_spoken_line_is_exact_and_guardrail_checked(interview_state):
    """Cascade voice: the agent speaks Directive.say verbatim, so every directive must carry it."""
    from src.guardrails.banned_questions import check_question
    d = Driver(interview_state, step_ms=25_000)
    seen = set()
    answers = ["Yes", SHALLOW, "Sorry, can you repeat that?", STRONG, "", STRONG, STRONG, SHALLOW, STRONG]
    i = 0
    while not d.done:
        directive = d.state.directive
        seen.add(directive.kind)
        assert directive.say.strip(), f"{directive.kind} has no spoken text"
        assert check_question(directive.say).allowed
        if d.state.phase == "candidate_qs":
            d.say("No, that's all.")
        else:
            text = answers[i % len(answers)]
            d.say(text, kind="silence" if text == "" else "answer")
            i += 1
    seen.add(d.state.directive.kind)
    assert d.state.directive.say and {"greet", "question", "follow_up", "recovery", "wrap_up"} <= seen
