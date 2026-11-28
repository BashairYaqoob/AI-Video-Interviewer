"""FirstRound MCP server (stdio): lets a recruiter query interviews from Claude Desktop.

Tools
  list_interviews      all interviews, newest first (optionally filtered by status)
  get_candidate        parsed resume, GitHub evidence summary and gap analysis
  get_question_plan    the approved plan: questions, sources, grounding checks, recruiter edits
  get_transcript       the interview transcript (optionally one speaker only)
  get_scorecard        per-competency scores with evidence quotes, recommendation
  save_score           record a recruiter's score for one competency; rejected unless the
                       quote is verbatim from the candidate's transcript (same guardrail as the AI)
  score_interview      (re)run the scorer on a finished interview
  compare_candidates   leaderboard of scored candidates for the same role

An unknown interview_id raises a ToolError (MCP isError=true) that lists the
ids that do exist, so the model in Claude Desktop can recover by itself.

Run:  python mcp_server/server.py    (Claude Desktop config: see README "MCP server")
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Literal, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastmcp import FastMCP  # noqa: E402
from fastmcp.exceptions import ToolError  # noqa: E402

from src.agents.finalize_interview import score_interview as run_scoring  # noqa: E402
from src.agents.report import build_report  # noqa: E402
from src.agents.scorer import finalize  # noqa: E402
from src.guardrails.evidence_check import quote_in_transcript  # noqa: E402
from src.schemas import (  # noqa: E402
    CompetencyScore, GapAnalysis, GitHubEvidence, QuestionPlan, Resume, Scorecard, Transcript,
)
from src.storage import InterviewStore  # noqa: E402

mcp = FastMCP(
    "firstround",
    instructions=(
        "FirstRound AI interviewer data. Start with list_interviews to find an interview_id. "
        "Scores always come with a verbatim evidence quote from the candidate; never present a score without it."
    ),
)


def _store() -> InterviewStore:
    return InterviewStore(os.environ.get("FIRSTROUND_OUTPUT_DIR") or None)


def _require(interview_id: str) -> InterviewStore:
    store = _store()
    if not store.exists(interview_id):
        known = [i["interview_id"] for i in store.list_interviews()]
        raise ToolError(
            f"Unknown interview_id {interview_id!r}. "
            + (f"Known interview ids: {', '.join(known)}." if known else "No interviews exist yet.")
            + " Call list_interviews to see them."
        )
    return store


def _load(store: InterviewStore, interview_id: str, name: str, schema):
    model = store.load_model(interview_id, name, schema)
    if model is None:
        raise ToolError(f"Interview {interview_id!r} has no {name} yet (status: {store.meta(interview_id).get('status')}).")
    return model


@mcp.tool
def list_interviews(status: Optional[Literal["prepping", "awaiting_review", "approved", "rejected",
                                             "in_progress", "completed", "scored"]] = None) -> list[dict]:
    """List all interviews, newest first, with candidate, role, status and recommendation if scored."""
    items = _store().list_interviews()
    if status:
        items = [i for i in items if i.get("status") == status]
    keys = ("interview_id", "candidate_name", "role", "status", "created_at", "recommendation", "overall_score",
            "has_transcript", "has_scorecard")
    return [{k: i.get(k) for k in keys} for i in items]


@mcp.tool
def get_candidate(interview_id: str) -> dict:
    """Candidate profile: resume (skills, projects, claims), GitHub evidence summary and JD gap analysis."""
    store = _require(interview_id)
    resume = _load(store, interview_id, "resume.json", Resume)
    github = store.load_model(interview_id, "github.json", GitHubEvidence)
    gap = store.load_model(interview_id, "gap_analysis.json", GapAnalysis)
    return {
        "interview_id": interview_id,
        "candidate_name": resume.candidate_name,
        "skills": resume.skills,
        "projects": [p.model_dump() for p in resume.projects],
        "claims": [c.claim for c in resume.claims],
        "github": None if github is None else {
            "profile": github.profile_url,
            "repositories": [{"name": r.name, "languages": r.languages, "linked_on_resume": r.mentioned_in_resume,
                              "files_reviewed": [f.path for f in r.files],
                              "recent_commits": r.cadence.commits_sampled,
                              "active_weeks": r.cadence.active_weeks,
                              "last_commit": r.cadence.last_commit} for r in github.repositories],
            "warnings": github.warnings,
        },
        "gap_analysis": None if gap is None else [e.model_dump() for e in gap.entries],
    }


@mcp.tool
def get_question_plan(interview_id: str) -> dict:
    """The question plan: 12 questions with competency, source (jd/resume/github/scenario), source_reference,
    difficulty, grounding checks, whether a human approved it and what they edited."""
    store = _require(interview_id)
    return _load(store, interview_id, "question_plan.json", QuestionPlan).model_dump()


@mcp.tool
def get_transcript(interview_id: str, speaker: Optional[Literal["agent", "candidate"]] = None) -> dict:
    """The interview transcript. Each turn has speaker, text, timestamp_ms, graph node and whether it was interrupted."""
    store = _require(interview_id)
    transcript = _load(store, interview_id, "transcript.json", Transcript)
    turns = [t.model_dump() for t in transcript.turns if speaker is None or t.speaker == speaker]
    return {"interview_id": interview_id, "turn_count": len(turns), "turns": turns,
            "guardrail_flags": transcript.guardrail_flags}


@mcp.tool
def get_scorecard(interview_id: str) -> dict:
    """Scorecard: per-competency 1-5 score, confidence and verbatim evidence quote; overall score;
    hire / no_hire / borderline with reasoning; strengths, concerns and guardrail flags."""
    store = _require(interview_id)
    return _load(store, interview_id, "scorecard.json", Scorecard).model_dump()


@mcp.tool
def save_score(interview_id: str, competency: str, score: int, evidence_quote: str, reasoning: str,
               confidence: float = 0.8, reviewer: str = "recruiter") -> dict:
    """Save a human score for one competency (adds it or replaces the AI's score).

    evidence_quote must be copied verbatim from something the CANDIDATE said in the transcript;
    otherwise the score is rejected, exactly like AI scores. Overall score and recommendation are
    recomputed and report.pdf is regenerated.
    """
    if not 1 <= score <= 5:
        raise ToolError("score must be an integer from 1 to 5")
    if not 0.0 <= confidence <= 1.0:
        raise ToolError("confidence must be between 0.0 and 1.0")
    store = _require(interview_id)
    transcript = _load(store, interview_id, "transcript.json", Transcript)
    if not quote_in_transcript(evidence_quote, transcript):
        raise ToolError("Rejected by the evidence guardrail: evidence_quote was not found verbatim in any candidate "
                        "turn (min. 4 words). Use get_transcript(speaker='candidate') and copy a sentence exactly.")
    card = store.load_model(interview_id, "scorecard.json", Scorecard)
    plan = store.load_model(interview_id, "question_plan.json", QuestionPlan)
    existing = [c for c in (card.competencies if card else []) if c.name.lower() != competency.lower()]
    new = CompetencyScore(name=competency, score=score, confidence=confidence, evidence_quote=evidence_quote,
                          reasoning=f"[{reviewer}] {reasoning}")
    updated = finalize(
        existing + [new], transcript, plan.questions if plan else [],
        candidate_name=card.candidate_name if card else transcript.candidate_name,
        role=card.role if card else transcript.role,
        strengths=card.strengths if card else [], concerns=card.concerns if card else [],
        reasoning=(card.recommendation_reasoning.split(" Confidence-weighted")[0] if card else ""),
        flags=[f for f in (card.guardrail_flags if card else []) if f not in transcript.guardrail_flags]
              + [f"manual score by {reviewer}: {competency}={score}"],
        scorer=(card.scorer if card else "manual") + "+manual",
        interview_date=card.interview_date if card else None,
    )
    store.save_model(interview_id, "scorecard.json", updated)
    store.save_bytes(interview_id, "report.pdf", build_report(updated, transcript))
    store.update_meta(interview_id, status="scored", recommendation=updated.recommendation,
                      overall_score=updated.overall_score)
    return {"saved": new.model_dump(), "overall_score": updated.overall_score,
            "recommendation": updated.recommendation}


@mcp.tool
def score_interview(interview_id: str, scorer: Literal["llm", "baseline"] = "llm") -> dict:
    """(Re)score a finished interview from its transcript. 'baseline' is the offline deterministic scorer."""
    store = _require(interview_id)
    try:
        card = run_scoring(interview_id, store, scorer=scorer)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    return {"recommendation": card.recommendation, "overall_score": card.overall_score,
            "competencies": [{"name": c.name, "score": c.score} for c in card.competencies]}


@mcp.tool
def compare_candidates(role: Optional[str] = None) -> list[dict]:
    """Leaderboard of scored candidates (optionally for one role), best first, with each one's top evidence."""
    store = _store()
    rows = []
    for item in store.list_interviews():
        if not item["has_scorecard"] or (role and role.lower() not in (item.get("role") or "").lower()):
            continue
        card = store.load_model(item["interview_id"], "scorecard.json", Scorecard)
        best = max(card.competencies, key=lambda c: c.score * c.confidence, default=None)
        rows.append({"interview_id": item["interview_id"], "candidate_name": card.candidate_name, "role": card.role,
                     "overall_score": card.overall_score, "recommendation": card.recommendation,
                     "confidence": card.confidence,
                     "best_evidence": f"{best.name} {best.score}/5: \"{best.evidence_quote}\"" if best else ""})
    return sorted(rows, key=lambda r: r["overall_score"], reverse=True)


if __name__ == "__main__":
    mcp.run()  # stdio transport (what Claude Desktop uses)
