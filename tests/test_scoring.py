"""Phase 3: scorer guardrail, recommendation logic, report, end-to-end finalize, eval regression."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from src.agents.finalize_interview import score_interview
from src.agents.report import build_report
from src.agents.scorer import BaselineScorer, LLMScorer, recommend
from src.llm import LLMUnavailable
from src.schemas import CompetencyScoreDraft, QuestionPlan, ScorerOutput, Transcript
from src.storage import InterviewStore
from tests.fakes import FakeLLM

ROOT = Path(__file__).resolve().parent.parent
PERSONAS = ROOT / "evals" / "personas"


def persona(name: str) -> Transcript:
    return Transcript.model_validate(json.loads((PERSONAS / f"{name}.json").read_text())["transcript"])


def plan():
    return QuestionPlan.model_validate_json((PERSONAS / "question_plan.json").read_text()).questions


REAL_QUOTE = "I built a small eval set of 40 questions with the page that answers each one and measured recall at 4."


class ScriptedLLM(FakeLLM):
    def __init__(self, outputs):
        super().__init__()
        self.outputs = list(outputs)

    def generate(self, prompt_name, context, schema):
        self.calls.append((prompt_name, context))
        return self.outputs.pop(0)


def test_llm_scores_with_invented_quotes_are_retried_then_dropped():
    first = ScorerOutput(competencies=[
        CompetencyScoreDraft(name="Technical depth", score=5, confidence=0.9, evidence_quote=REAL_QUOTE, reasoning="specific"),
        CompetencyScoreDraft(name="Debugging", score=5, confidence=0.9, evidence_quote="I love debugging hard problems", reasoning="x"),
        CompetencyScoreDraft(name="Communication", score=7, confidence=1.4, evidence_quote="totally made up quote here", reasoning="x"),
    ], strengths=["specific"], concerns=[], recommendation_reasoning="Solid.")
    retry = ScorerOutput(competencies=[
        CompetencyScoreDraft(name="Debugging", score=4, confidence=0.7, reasoning="counted collection size",
                             evidence_quote="then counted the collection size before and after a re-ingest and it doubled"),
        CompetencyScoreDraft(name="Communication", score=4, confidence=0.6, evidence_quote="still not a real quote", reasoning="x"),
    ])
    llm = ScriptedLLM([first, retry])
    card = LLMScorer(llm).score(persona("strong"), plan())
    names = {c.name for c in card.competencies}
    assert names == {"Technical depth", "Debugging"}  # Communication never got a real quote
    assert len(llm.calls) == 2 and "REJECTED" in llm.calls[1][1]
    assert any("rejected" in f and "Communication" in f for f in card.guardrail_flags)
    assert all(1 <= c.score <= 5 and 0 <= c.confidence <= 1 for c in card.competencies)


def test_recommendation_is_computed_in_code_not_by_the_model():
    assert recommend(4.2) == "hire" and recommend(3.0) == "borderline" and recommend(2.1) == "no_hire"


def test_scorecard_matches_section_6_schema():
    card = BaselineScorer().score(persona("strong"), plan())
    data = json.loads(card.model_dump_json())
    for key in ("candidate_name", "role", "interview_date", "duration_seconds", "competencies", "overall_score",
                "recommendation", "recommendation_reasoning", "strengths", "concerns", "guardrail_flags",
                "github_grounded_questions_asked"):
        assert key in data
    assert set(data["competencies"][0]) >= {"name", "score", "confidence", "evidence_quote", "reasoning"}
    assert data["github_grounded_questions_asked"] == 3
    assert data["duration_seconds"] > 300


def test_baseline_ranking_regression():
    """Locks in the eval result documented in evals/results.md."""
    profile = json.loads((PERSONAS / "candidate.json").read_text())
    from src.schemas import GitHubEvidence, JobDescription, Resume
    args = (JobDescription.model_validate(profile["jd"]), Resume.model_validate(profile["resume"]),
            GitHubEvidence.model_validate(profile["github"]))
    s = {p: BaselineScorer().score(persona(p), plan(), *args).overall_score
         for p in ("strong", "nervous", "average", "bluffer", "weak")}
    assert s["strong"] > s["average"] > s["weak"]
    assert s["bluffer"] < s["average"]
    assert abs(s["nervous"] - s["strong"]) <= 0.5


def test_report_pdf_renders_unicode_safely():
    transcript = persona("nervous")
    transcript.turns[1].text += " — “smart quotes” … and Urdu: آپ کیسے ہیں"
    pdf = build_report(BaselineScorer().score(transcript, plan()), transcript)
    assert pdf.startswith(b"%PDF") and len(pdf) > 3000


def test_finalize_writes_scorecard_and_report_and_falls_back_without_llm(tmp_path):
    store = InterviewStore(tmp_path)
    store.create("sam-eval")
    store.save_model("sam-eval", "transcript.json", persona("strong"))
    store.save_model("sam-eval", "question_plan.json", QuestionPlan(questions=plan(), approved_by_human=True))

    class DeadLLM:
        def generate(self, *a):
            raise LLMUnavailable("no key")

    card = score_interview("sam-eval", store, scorer="llm", llm=DeadLLM())
    assert card.scorer.startswith("baseline")
    assert any("baseline" in c for c in card.concerns)
    assert (tmp_path / "scorecard.json").exists() and (tmp_path / "report.pdf").exists()
    assert store.meta("sam-eval")["status"] == "scored"


def test_run_evals_cli(tmp_path):
    result = subprocess.run([sys.executable, str(ROOT / "evals" / "run_evals.py")], capture_output=True, text=True, cwd=ROOT)
    assert result.returncode == 0, result.stderr
    assert "PASS  Bluffer lands below Average" in result.stdout


def test_short_interview_and_filler_quotes_do_not_produce_a_verdict():
    """Test call 3: 'Can I just grab a glass of water' was used as evidence for Technical depth (1/5)."""
    from src.schemas import Turn
    transcript = Transcript(candidate_name="B", role="R", turns=[
        Turn(speaker="agent", text="Hi, ready?", timestamp_ms=0, node="intro"),
        Turn(speaker="candidate", text="Can I just grab a glass of water for this?", timestamp_ms=4000, node="intro"),
        Turn(speaker="agent", text="In MindHaven, how did the frontend talk to the backend?", timestamp_ms=9000,
             node="resume_probe", question_id="q1"),
        Turn(speaker="candidate", text="Yeah. I just recently built my cabin.", timestamp_ms=20000,
             node="resume_probe", question_id="q1")])
    out = ScorerOutput(competencies=[
        CompetencyScoreDraft(name="Technical depth", score=1, confidence=0.2,
                             evidence_quote="Can I just grab a glass of water for this?", reasoning="x"),
        CompetencyScoreDraft(name="Shipping ability", score=1, confidence=0.5,
                             evidence_quote="Yeah. I just recently built my cabin.", reasoning="x")])
    card = LLMScorer(ScriptedLLM([out])).score(transcript, plan())
    assert card.recommendation == "borderline"  # not no_hire: there is nothing to judge
    assert [c.name for c in card.competencies] == ["Shipping ability"]
    assert any("Not assessed" in c and "Technical depth" in c for c in card.concerns)
    assert any(f.startswith("insufficient_evidence") for f in card.guardrail_flags)
