"""Phase 1 prep graph: parsing, GitHub grounding, and the HITL gate (approve / edit / reject)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from langgraph.types import Command

from src.checkpointing import sqlite_saver
from src.graph import build_prep_graph
from src.state import PrepState
from src.storage import InterviewStore
from tests.fakes import FakeGitHubClient, FakeLLM, grounded_planner_output, ungrounded_planner_output

FIXTURES = Path(__file__).parent / "fixtures"


def start(tmp_path, llm, checkpointer=None, thread="prep-1"):
    store = InterviewStore(tmp_path)
    store.create("jane-test")
    graph = build_prep_graph(checkpointer)
    cfg = {"configurable": {"thread_id": thread, "llm": llm, "store": store, "github_client": FakeGitHubClient()}}
    state = PrepState(interview_id="jane-test", jd_path=str(FIXTURES / "sample_jd.txt"),
                      resume_path=str(FIXTURES / "sample_resume.pdf"))
    graph.invoke(state.model_dump(), cfg)
    return graph, cfg, store


def plan_json(tmp_path) -> dict:
    return json.loads((tmp_path / "prep" / "question_plan.json").read_text())


def test_graph_pauses_for_recruiter_and_writes_prep_files(tmp_path):
    graph, cfg, store = start(tmp_path, FakeLLM([grounded_planner_output()]))
    snapshot = graph.get_state(cfg)
    assert snapshot.next == ("recruiter_review",)  # genuinely paused, nothing downstream ran
    interrupt_payload = snapshot.tasks[0].interrupts[0].value
    assert interrupt_payload["type"] == "plan_review"
    for name in ("jd.json", "resume.json", "github.json", "question_plan.json"):
        assert (tmp_path / "prep" / name).exists(), name
    plan = plan_json(tmp_path)
    assert plan["approved_by_human"] is False
    assert len(plan["questions"]) == 12
    assert plan["github_grounded_count"] >= 3
    assert {"id", "text", "competency", "source", "source_reference", "difficulty", "follow_up_triggers"} <= set(plan["questions"][0])
    assert store.meta("jane-test")["status"] == "awaiting_review"
    assert store.meta("jane-test")["role"] == "Junior AI Engineer"  # known before approval


def test_resume_claims_not_in_the_pdf_are_dropped(tmp_path):
    start(tmp_path, FakeLLM([grounded_planner_output()]))
    resume = json.loads((tmp_path / "prep" / "resume.json").read_text())
    lines = [c["source_line"] for c in resume["claims"]]
    assert "Led a team of 40 engineers at Google." not in lines
    assert resume["github_url"] == "https://github.com/example-candidate"


def test_approve(tmp_path):
    graph, cfg, store = start(tmp_path, FakeLLM([grounded_planner_output()]))
    graph.invoke(Command(resume={"action": "approve", "note": "looks good"}), cfg)
    assert graph.get_state(cfg).next == ()
    plan = plan_json(tmp_path)
    assert plan["approved_by_human"] is True and plan["review_status"] == "approved"
    assert plan["edits_made"] == []
    assert store.meta("jane-test")["status"] == "approved"


def test_edit_records_every_change(tmp_path):
    graph, cfg, _ = start(tmp_path, FakeLLM([grounded_planner_output()]))
    questions = plan_json(tmp_path)["questions"]
    questions[0]["text"] = "Tell me about the RAG chatbot you built."
    del questions[1]
    questions.append({"text": "How do you review a teammate's pull request?", "competency": "Collaboration",
                      "source": "jd", "source_reference": "Git"})
    graph.invoke(Command(resume={"action": "edit", "questions": questions}), cfg)
    plan = plan_json(tmp_path)
    assert plan["approved_by_human"] is True
    assert plan["questions"][0]["text"] == "Tell me about the RAG chatbot you built."
    assert any("q1 edited" in e for e in plan["edits_made"])
    assert "q2 removed" in plan["edits_made"]
    assert any("added" in e for e in plan["edits_made"])
    assert len(plan["questions"]) == 12


def test_edit_with_banned_question_is_refused_and_graph_asks_again(tmp_path):
    graph, cfg, _ = start(tmp_path, FakeLLM([grounded_planner_output()]))
    questions = plan_json(tmp_path)["questions"]
    questions[0]["text"] = "Are you married, and do you plan to have kids soon?"
    graph.invoke(Command(resume={"action": "edit", "questions": questions}), cfg)
    snapshot = graph.get_state(cfg)
    assert snapshot.next == ("recruiter_review",)
    assert "marital_status" in snapshot.tasks[0].interrupts[0].value["error"]
    assert plan_json(tmp_path)["approved_by_human"] is False
    graph.invoke(Command(resume={"action": "approve"}), cfg)
    assert plan_json(tmp_path)["approved_by_human"] is True


def test_reject_regenerates_with_recruiter_note(tmp_path):
    llm = FakeLLM([grounded_planner_output()])
    graph, cfg, store = start(tmp_path, llm)
    graph.invoke(Command(resume={"action": "reject", "note": "Too easy, add system design"}), cfg)
    assert graph.get_state(cfg).next == ("recruiter_review",)  # a NEW plan awaits review
    planner_calls = [ctx for name, ctx in llm.calls if name.startswith("question_planner")]
    assert len(planner_calls) == 2
    assert "Too easy, add system design" in planner_calls[-1]
    assert plan_json(tmp_path)["approved_by_human"] is False


def test_failed_grounding_retries_planner_with_validator_feedback(tmp_path):
    llm = FakeLLM([ungrounded_planner_output()])
    graph, cfg, _ = start(tmp_path, llm)
    planner_calls = [ctx for name, ctx in llm.calls if name.startswith("question_planner")]
    assert len(planner_calls) == 3  # MAX_PLAN_ATTEMPTS, then the recruiter decides
    assert "cited_snippet not found verbatim" in planner_calls[-1]
    snapshot = graph.get_state(cfg)
    assert snapshot.next == ("recruiter_review",)
    assert snapshot.tasks[0].interrupts[0].value["issues"]
    plan = plan_json(tmp_path)
    assert plan["github_grounded_count"] == 0
    assert all(q["source"] != "github" for q in plan["questions"])  # ungrounded => not presented as code-grounded


def test_paused_review_survives_process_restart(tmp_path):
    db = tmp_path / "ck.sqlite"
    with sqlite_saver(db) as saver:
        start(tmp_path, FakeLLM([grounded_planner_output()]), checkpointer=saver, thread="restart")
    # "new process": fresh saver + fresh graph on the same file
    with sqlite_saver(db) as saver:
        graph = build_prep_graph(saver)
        store = InterviewStore(tmp_path)
        cfg = {"configurable": {"thread_id": "restart", "store": store, "llm": FakeLLM([grounded_planner_output()])}}
        assert graph.get_state(cfg).next == ("recruiter_review",)
        graph.invoke(Command(resume={"action": "approve"}), cfg)
        assert graph.get_state(cfg).next == ()
    assert plan_json(tmp_path)["approved_by_human"] is True
