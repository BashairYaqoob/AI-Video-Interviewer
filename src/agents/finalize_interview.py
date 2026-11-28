"""Phase 3 pipeline: transcript -> scorecard.json + report.pdf for one interview.

Called automatically by the realtime agent when a call ends, by the web
server's "re-score" button, by ``scripts/score_interview.py`` and by the MCP
server. Falls back to the deterministic baseline scorer if Gemini is
unavailable, and says so in the scorecard (``scorer`` field + a concern).
"""

from __future__ import annotations

import logging

from src.agents.report import build_report
from src.agents.scorer import BaselineScorer, LLMScorer
from src.llm import LLMUnavailable, StructuredLLM
from src.schemas import GitHubEvidence, JobDescription, QuestionPlan, Resume, Scorecard, Transcript
from src.storage import InterviewStore

logger = logging.getLogger(__name__)


def score_interview(interview_id: str, store: InterviewStore | None = None, scorer: str = "llm",
                    llm: StructuredLLM | None = None) -> Scorecard:
    store = store or InterviewStore()
    transcript = store.load_model(interview_id, "transcript.json", Transcript)
    if transcript is None or not any(t.speaker == "candidate" for t in transcript.turns):
        raise ValueError(f"interview {interview_id} has no candidate turns to score")
    plan = store.load_model(interview_id, "question_plan.json", QuestionPlan)
    questions = plan.questions if plan else []
    jd = store.load_model(interview_id, "jd.json", JobDescription)
    resume = store.load_model(interview_id, "resume.json", Resume)
    github = store.load_model(interview_id, "github.json", GitHubEvidence)
    meta = store.meta(interview_id)
    interview_date = (meta.get("interview_started_at") or meta.get("created_at", ""))[:10] or None

    if scorer == "baseline":
        card = BaselineScorer().score(transcript, questions, jd, resume, github, interview_date)
    else:
        try:
            card = LLMScorer(llm).score(transcript, questions, jd, resume, github, interview_date)
        except LLMUnavailable as exc:
            logger.warning("LLM scorer unavailable (%s); using the deterministic baseline", exc)
            card = BaselineScorer().score(transcript, questions, jd, resume, github, interview_date)
            card.concerns.append(f"Scored by the offline baseline because the LLM scorer failed: {exc}")

    store.save_model(interview_id, "scorecard.json", card)
    store.save_bytes(interview_id, "report.pdf", build_report(card, transcript))
    store.update_meta(interview_id, status="scored", recommendation=card.recommendation,
                      overall_score=card.overall_score)
    return card
