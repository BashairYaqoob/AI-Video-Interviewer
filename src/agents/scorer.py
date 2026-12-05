"""Scorer: transcript -> per-competency 1-5 score + evidence quote + confidence -> scorecard.

Two interchangeable scorers produce the same ``Scorecard``:

- ``LLMScorer``      Gemini reads the whole transcript (prompts/scorer_v1.txt).
- ``BaselineScorer`` deterministic, built on the answer assessor's features.
                     Runs offline (no key) and is the control in evals/.

Both go through the same post-processing, which is where the guardrail
lives: every score's ``evidence_quote`` must be found in a candidate turn
(``guardrails.evidence_check``). The LLM gets ONE retry with the rejected
competencies named; anything still unquoted is dropped and recorded in
``guardrail_flags``. Overall score and recommendation are computed in code,
not by the model, so the thresholds are explicit and auditable.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from src import config
from src.agents.answer_assessor import assess_answer
from src.guardrails.evidence_check import enforce_evidence
from src.llm import StructuredLLM, default_llm
from src.schemas import (
    CompetencyScore, GitHubEvidence, JobDescription, PlanQuestion, Resume, Scorecard, ScorerOutput, Transcript,
)

PROMPT = "scorer_v2"
MIN_CONFIDENCE = 0.3  # below this a score is "not assessed", not evidence
MIN_EVIDENCE_WORDS = 120  # fewer candidate words in answers than this: too little to recommend anything


# --------------------------------------------------------------------------
# shared helpers
# --------------------------------------------------------------------------


def competencies_for(jd: JobDescription | None, plan: list[PlanQuestion]) -> list[str]:
    """Competencies that were actually asked about, in plan order (falls back to the JD list)."""
    names = list(dict.fromkeys(q.competency for q in plan if q.competency and q.competency != "Recruiter question"))
    return names or (list(jd.competencies) if jd else [])


def duration_seconds(transcript: Transcript) -> int:
    stamps = [t.timestamp_ms for t in transcript.turns if t.timestamp_ms]
    return int((max(stamps) - min(stamps)) / 1000) if len(stamps) > 1 else 0


def github_questions_asked(transcript: Transcript, plan: list[PlanQuestion]) -> int:
    github_ids = {q.id for q in plan if q.source == "github"}
    return len({t.question_id for t in transcript.turns
                if t.speaker == "agent" and t.question_id in github_ids and t.node == "github_deepdive"})


def recommend(overall: float) -> str:
    if overall >= config.HIRE_THRESHOLD:
        return "hire"
    if overall < config.NO_HIRE_THRESHOLD:
        return "no_hire"
    return "borderline"


def answer_words(transcript: Transcript) -> int:
    """Words the candidate spoke in reply to actual questions (greeting / small talk excluded)."""
    return sum(len(t.text.split()) for t in transcript.turns if t.speaker == "candidate" and t.question_id)


def finalize(scores: list[CompetencyScore], transcript: Transcript, plan: list[PlanQuestion], *,
             candidate_name: str, role: str, strengths: list[str], concerns: list[str], reasoning: str,
             flags: list[str], scorer: str, interview_date: str | None = None) -> Scorecard:
    not_assessed = [s.name for s in scores if s.confidence < MIN_CONFIDENCE]
    scores = [s for s in scores if s.confidence >= MIN_CONFIDENCE]
    if not_assessed:
        concerns = concerns + [f"Not assessed (too little evidence): {', '.join(not_assessed)}"]
    words = answer_words(transcript)
    if words < MIN_EVIDENCE_WORDS:
        flags = flags + [f"insufficient_evidence: only {words} words of answers to interview questions"]
        concerns = concerns + ["Interview too short to support a hiring recommendation; re-interview."]
    weight = sum(s.confidence for s in scores)
    overall = round(sum(s.score * s.confidence for s in scores) / weight, 2) if weight else 0.0
    confidence = round(sum(s.confidence for s in scores) / len(scores), 2) if scores else 0.0
    rec = recommend(overall) if scores and words >= MIN_EVIDENCE_WORDS else "borderline"
    if not scores:
        concerns = concerns + ["No competency could be scored with a verifiable transcript quote."]
    auto_reason = (f"Confidence-weighted overall {overall:.2f}/5 across {len(scores)} evidenced competencies "
                   f"(hire >= {config.HIRE_THRESHOLD}, no_hire < {config.NO_HIRE_THRESHOLD}).")
    if words < MIN_EVIDENCE_WORDS:
        auto_reason += f" Recommendation withheld (borderline): only {words} words of answers."
    return Scorecard(
        candidate_name=candidate_name, role=role,
        interview_date=interview_date or date.today().isoformat(),
        duration_seconds=duration_seconds(transcript),
        competencies=scores, overall_score=overall, recommendation=rec,
        recommendation_reasoning=f"{reasoning.strip()} {auto_reason}".strip(),
        strengths=strengths, concerns=concerns,
        guardrail_flags=list(transcript.guardrail_flags) + flags,
        github_grounded_questions_asked=github_questions_asked(transcript, plan),
        confidence=confidence, scorer=scorer,
    )


def format_transcript(transcript: Transcript, plan: list[PlanQuestion]) -> str:
    by_id = {q.id: q for q in plan}
    lines = []
    for i, t in enumerate(transcript.turns, 1):
        tag = ""
        if t.speaker == "agent" and t.question_id in by_id:
            q = by_id[t.question_id]
            tag = f" [{t.node}; competency={q.competency}; source={q.source} {q.source_reference}]"
        elif t.speaker == "agent":
            tag = f" [{t.node}]"
        cut = " (interrupted)" if t.interrupted else ""
        lines.append(f"{i:03d} {t.speaker.upper()}{tag}{cut}: {t.text}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# LLM scorer
# --------------------------------------------------------------------------


class LLMScorer:
    name = "llm:" + PROMPT

    def __init__(self, llm: StructuredLLM | None = None):
        self.llm = llm or default_llm()

    def _context(self, transcript, plan, jd, resume, github, competencies, feedback=""):
        repos = ", ".join(r.name for r in github.repositories) if github else "unknown"
        projects = ", ".join(p.name for p in resume.projects) if resume else "unknown"
        context = (
            f"ROLE: {jd.title if jd else transcript.role}\n"
            f"COMPETENCIES TO SCORE (use these exact names): {competencies}\n"
            f"CANDIDATE'S RESUME PROJECTS: {projects}\n"
            f"CANDIDATE'S PUBLIC GITHUB REPOS: {repos}\n\n"
            f"TRANSCRIPT\n{format_transcript(transcript, plan)}\n"
        )
        if feedback:
            context += f"\nFEEDBACK ON YOUR PREVIOUS ANSWER:\n{feedback}\n"
        return context

    def score(self, transcript: Transcript, plan: list[PlanQuestion], jd: JobDescription | None = None,
              resume: Resume | None = None, github: GitHubEvidence | None = None,
              interview_date: str | None = None) -> Scorecard:
        competencies = competencies_for(jd, plan)
        output = self.llm.generate(PROMPT, self._context(transcript, plan, jd, resume, github, competencies), ScorerOutput)
        scores = [_clamp(c) for c in output.competencies]
        check = enforce_evidence(scores, transcript)
        flags = list(check.flags)
        accepted = list(check.accepted)

        if check.rejected:  # one retry, naming exactly what failed
            feedback = ("These scores were REJECTED because their evidence_quote is not an exact substring of a "
                        "CANDIDATE turn: " + ", ".join(s.name for s in check.rejected) +
                        ". Re-score ONLY these competencies, copying quotes character for character from candidate "
                        "turns. If no candidate sentence is real evidence for a competency, OMIT that competency.")
            retry = self.llm.generate(PROMPT, self._context(transcript, plan, jd, resume, github,
                                                             [s.name for s in check.rejected], feedback), ScorerOutput)
            wanted = {s.name for s in check.rejected}
            second = enforce_evidence([_clamp(c) for c in retry.competencies if c.name in wanted], transcript)
            accepted += second.accepted
            flags.append(f"evidence_check: retry recovered {len(second.accepted)}/{len(wanted)} rejected scores")
            flags += second.flags

        return finalize(accepted, transcript, plan,
                        candidate_name=transcript.candidate_name or (resume.candidate_name if resume else ""),
                        role=transcript.role or (jd.title if jd else ""),
                        strengths=output.strengths, concerns=output.concerns,
                        reasoning=output.recommendation_reasoning, flags=flags, scorer=self.name,
                        interview_date=interview_date)


def _clamp(draft) -> CompetencyScore:
    return CompetencyScore(name=draft.name, score=max(1, min(5, int(round(draft.score)))),
                           confidence=max(0.0, min(1.0, float(draft.confidence))),
                           evidence_quote=draft.evidence_quote.strip(), reasoning=draft.reasoning.strip())


# --------------------------------------------------------------------------
# Deterministic baseline scorer
# --------------------------------------------------------------------------


def _band(specificity: float) -> int:
    for limit, score in ((1.5, 1), (3.0, 2), (6.0, 3), (10.0, 4)):
        if specificity < limit:
            return score
    return 5


def _best_sentence(text: str) -> str:
    """Longest verbatim clause from the answer that still counts as evidence."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if len(s.split()) >= 4]
    if not sentences:
        return text.strip()
    scored = sorted(sentences, key=lambda s: assess_answer(s).specificity, reverse=True)
    return scored[0][:300]


class BaselineScorer:
    name = "baseline:answer_assessor"

    def score(self, transcript: Transcript, plan: list[PlanQuestion], jd: JobDescription | None = None,
              resume: Resume | None = None, github: GitHubEvidence | None = None,
              interview_date: str | None = None) -> Scorecard:
        by_id = {q.id: q for q in plan}
        topics: dict[str, list[tuple[str, object]]] = defaultdict(list)
        for turn in transcript.turns:
            if turn.speaker == "candidate" and turn.question_id in by_id:
                q = by_id[turn.question_id]
                topics[q.id].append((turn.text, assess_answer(turn.text, q, resume=resume, github=github)))

        per_competency: dict[str, list[tuple[int, str, str]]] = defaultdict(list)
        concerns, strengths = [], []
        for qid, answers in topics.items():
            q = by_id[qid]
            best_text, best = max(answers, key=lambda a: a[1].specificity)
            value = _band(best.specificity)
            bluffed = any(a.quality == "bluff" for _, a in answers)
            collapsed = bluffed and any(a.quality in ("shallow", "silence", "off_topic") or a.specificity < 2
                                        for _, a in answers[1:])
            if collapsed:
                value = max(1, value - 2)
                concerns.append(f"{qid}: confident answer collapsed under a specific follow-up ({q.source_reference})")
            elif bluffed:
                value = max(1, value - 1)
                concerns.append(f"{qid}: answer did not reference the cited code ({q.source_reference})")
            if value >= 4:
                strengths.append(f"{qid} ({q.competency}): specific, evidenced answer")
            per_competency[q.competency].append((value, best_text, f"{qid}: {', '.join(best.signals[:6])}"))

        scores = []
        for name in competencies_for(jd, plan):
            items = per_competency.get(name) or []
            if not items:
                continue
            value = round(sum(v for v, _, _ in items) / len(items))
            best_value, best_text, why = max(items, key=lambda i: i[0])
            spread = max(v for v, _, _ in items) - min(v for v, _, _ in items)
            confidence = round(min(0.9, 0.35 + 0.15 * len(items)) * (1 - 0.1 * spread), 2)
            scores.append(CompetencyScore(name=name, score=max(1, min(5, value)), confidence=max(0.1, confidence),
                                          evidence_quote=_best_sentence(best_text),
                                          reasoning=f"Feature-based: {why}"))

        check = enforce_evidence(scores, transcript)
        return finalize(check.accepted, transcript, plan,
                        candidate_name=transcript.candidate_name, role=transcript.role,
                        strengths=strengths[:5], concerns=concerns[:5],
                        reasoning="Deterministic baseline (no LLM).", flags=check.flags, scorer=self.name,
                        interview_date=interview_date)


def get_scorer(kind: str = "llm", llm: StructuredLLM | None = None):
    return BaselineScorer() if kind == "baseline" else LLMScorer(llm)
