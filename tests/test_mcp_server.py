"""MCP server: real MCP protocol round-trips through an in-memory fastmcp Client."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from src.agents.scorer import BaselineScorer
from src.schemas import QuestionPlan, Resume, Transcript
from src.storage import InterviewStore

PERSONAS = Path(__file__).resolve().parent.parent / "evals" / "personas"


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("FIRSTROUND_OUTPUT_DIR", str(tmp_path))
    store = InterviewStore(tmp_path)
    plan = QuestionPlan.model_validate_json((PERSONAS / "question_plan.json").read_text())
    profile = json.loads((PERSONAS / "candidate.json").read_text())
    for name in ("strong", "weak"):
        iid = f"sam-{name}"
        transcript = Transcript.model_validate(json.loads((PERSONAS / f"{name}.json").read_text())["transcript"])
        store.create(iid, candidate_name=f"Sam ({name})", role="Junior AI Engineer")
        store.save_model(iid, "resume.json", Resume.model_validate(profile["resume"]))
        store.save_model(iid, "question_plan.json", plan.model_copy(update={"approved_by_human": True}))
        store.save_model(iid, "transcript.json", transcript)
        store.save_model(iid, "scorecard.json", BaselineScorer().score(transcript, plan.questions))
        store.update_meta(iid, status="scored")
    from mcp_server.server import mcp
    return mcp


def call(server, tool, **args):
    async def go():
        async with Client(server) as client:
            result = await client.call_tool(tool, args)
            return result.data if result.data is not None else json.loads(result.content[0].text)
    return asyncio.run(go())


def test_exposes_required_tools(server):
    async def go():
        async with Client(server) as client:
            return {t.name: t for t in await client.list_tools()}
    tools = asyncio.run(go())
    assert {"get_candidate", "get_question_plan", "save_score", "get_scorecard", "list_interviews"} <= set(tools)
    assert len(tools) >= 5
    assert tools["save_score"].inputSchema["required"] == ["interview_id", "competency", "score", "evidence_quote", "reasoning"]


def test_list_get_and_compare(server):
    interviews = call(server, "list_interviews")
    assert {i["interview_id"] for i in interviews} == {"sam-strong", "sam-weak"}
    assert call(server, "get_candidate", interview_id="sam-strong")["skills"]
    assert len(call(server, "get_question_plan", interview_id="sam-strong")["questions"]) == 8
    card = call(server, "get_scorecard", interview_id="sam-strong")
    assert card["competencies"][0]["evidence_quote"]
    board = call(server, "compare_candidates")
    assert [r["interview_id"] for r in board] == ["sam-strong", "sam-weak"]
    assert call(server, "get_transcript", interview_id="sam-weak", speaker="candidate")["turn_count"] > 5


def test_unknown_interview_id_is_a_helpful_error(server):
    with pytest.raises(ToolError) as err:
        call(server, "get_scorecard", interview_id="does-not-exist")
    assert "Unknown interview_id" in str(err.value) and "sam-strong" in str(err.value)


def test_save_score_requires_a_real_quote_and_recomputes(server):
    with pytest.raises(ToolError, match="evidence guardrail"):
        call(server, "save_score", interview_id="sam-weak", competency="Debugging", score=5,
             evidence_quote="I am great at debugging everything", reasoning="trust me")
    result = call(server, "save_score", interview_id="sam-weak", competency="Debugging", score=2,
                  evidence_quote="It was giving duplicates, I deleted the database.", reasoning="symptom only, no root cause")
    assert result["saved"]["score"] == 2
    card = call(server, "get_scorecard", interview_id="sam-weak")
    assert any("manual score" in f for f in card["guardrail_flags"])
    assert [c for c in card["competencies"] if c["name"] == "Debugging"][0]["reasoning"].startswith("[recruiter]")
