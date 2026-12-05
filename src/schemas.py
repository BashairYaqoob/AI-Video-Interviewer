"""Pydantic schemas for every JSON artifact the system reads or writes.

The §6 output schemas (question_plan.json, transcript.json, scorecard.json)
are reproduced field-for-field; extra fields are allowed by the brief and
are added where they help explain a decision.

LLM structured-output schemas (``*Draft`` / ``*Output``) are kept separate
from the stored artifacts so bookkeeping fields (ids, approval state) never
leak into what the model is asked to produce.
"""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

# --------------------------------------------------------------------------
# Prep: job description + resume
# --------------------------------------------------------------------------


class JobDescription(BaseModel):
    title: str
    company: str = ""
    location: str = ""
    seniority: str = ""
    must_have_skills: List[str] = Field(default_factory=list)
    nice_to_have_skills: List[str] = Field(default_factory=list)
    responsibilities: List[str] = Field(default_factory=list)
    competencies: List[str] = Field(default_factory=list)


class ExperienceEntry(BaseModel):
    role: str
    organization: str = ""
    period: str = ""
    description: str = ""


class ProjectEntry(BaseModel):
    name: str
    description: str = ""
    technologies: List[str] = Field(default_factory=list)
    url: str = ""


class ResumeClaim(BaseModel):
    claim: str
    source_line: str = ""  # verbatim resume line the claim came from


class Resume(BaseModel):
    candidate_name: str
    headline: str = ""
    education: List[str] = Field(default_factory=list)
    experience: List[ExperienceEntry] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    projects: List[ProjectEntry] = Field(default_factory=list)
    links: List[str] = Field(default_factory=list)
    github_url: str = ""
    claims: List[ResumeClaim] = Field(default_factory=list)


# --------------------------------------------------------------------------
# Prep: GitHub evidence
# --------------------------------------------------------------------------


class CodeFile(BaseModel):
    path: str
    content: str = ""  # truncated excerpt, verbatim from the repo
    language: str = ""


class CommitInfo(BaseModel):
    sha: str
    message: str
    date: str = ""


class CommitCadence(BaseModel):
    commits_sampled: int = 0
    first_commit: str = ""
    last_commit: str = ""
    active_weeks: int = 0
    commits_per_active_week: float = 0.0


class RepoEvidence(BaseModel):
    name: str
    description: str = ""
    url: str = ""
    languages: List[str] = Field(default_factory=list)
    stars: int = 0
    created_at: str = ""
    pushed_at: str = ""
    default_branch: str = "main"
    mentioned_in_resume: bool = False
    readme_excerpt: str = ""
    files: List[CodeFile] = Field(default_factory=list)
    commits: List[CommitInfo] = Field(default_factory=list)
    cadence: CommitCadence = Field(default_factory=CommitCadence)


class GitHubEvidence(BaseModel):
    username: str = ""
    profile_url: str = ""
    fetched_at: str = ""
    authenticated: bool = False
    warnings: List[str] = Field(default_factory=list)
    repositories: List[RepoEvidence] = Field(default_factory=list)


# --------------------------------------------------------------------------
# Prep: gap analysis
# --------------------------------------------------------------------------

GapStatus = Literal["verified", "claimed_only", "github_only", "missing"]


class GapEntry(BaseModel):
    requirement: str
    status: GapStatus
    resume_evidence: List[str] = Field(default_factory=list)
    github_evidence: List[str] = Field(default_factory=list)


class GapAnalysis(BaseModel):
    entries: List[GapEntry] = Field(default_factory=list)

    def by_status(self, status: str) -> List[GapEntry]:
        return [e for e in self.entries if e.status == status]


# --------------------------------------------------------------------------
# Prep: question plan (§6 output/prep/question_plan.json)
# --------------------------------------------------------------------------

Source = Literal["jd", "resume", "github", "scenario"]
Difficulty = Literal["easy", "medium", "hard"]


class PlanQuestion(BaseModel):
    id: str
    text: str
    competency: str
    source: Source
    source_reference: str  # "repo/file", "repo@sha", resume line, JD line
    difficulty: Difficulty = "medium"
    follow_up_triggers: List[str] = Field(default_factory=list)
    # extras (allowed by §6)
    cited_snippet: str = ""  # verbatim code excerpt for github questions
    evidence_sought: str = ""


class GroundingCheck(BaseModel):
    question_id: str
    grounded: bool
    reason: str


class QuestionPlan(BaseModel):
    questions: List[PlanQuestion] = Field(default_factory=list)
    approved_by_human: bool = False
    edits_made: List[str] = Field(default_factory=list)
    # extras
    interview_id: str = ""
    candidate_name: str = ""
    role: str = ""
    review_status: Literal["pending", "approved", "rejected"] = "pending"
    review_note: str = ""
    grounding_checks: List[GroundingCheck] = Field(default_factory=list)
    github_grounded_count: int = 0


class PlannerQuestionDraft(BaseModel):
    """What the LLM produces for one question (ids are assigned later)."""

    text: str
    competency: str
    source: str
    source_reference: str
    cited_snippet: str = ""
    difficulty: str = "medium"
    follow_up_triggers: List[str] = Field(default_factory=list)
    evidence_sought: str = ""


class PlannerOutput(BaseModel):
    questions: List[PlannerQuestionDraft]


# --------------------------------------------------------------------------
# Live interview: transcript (§6 output/transcript.json)
# --------------------------------------------------------------------------


class Turn(BaseModel):
    speaker: Literal["agent", "candidate"]
    text: str
    timestamp_ms: int = 0
    node: str = ""
    interrupted: bool = False
    # extras
    question_id: str = ""
    latency_ms: Optional[int] = None  # agent turns: candidate-stop -> agent-start
    metrics: dict = Field(default_factory=dict)  # LiveKit per-turn timings (s): end_of_turn_delay, transcription_delay, tts_node_ttfb


class Transcript(BaseModel):
    turns: List[Turn] = Field(default_factory=list)
    # extras
    interview_id: str = ""
    candidate_name: str = ""
    role: str = ""
    started_at: str = ""
    guardrail_flags: List[str] = Field(default_factory=list)


# --------------------------------------------------------------------------
# Scoring (§6 output/scorecard.json)
# --------------------------------------------------------------------------

Recommendation = Literal["hire", "no_hire", "borderline"]


class CompetencyScore(BaseModel):
    name: str
    score: int = Field(ge=1, le=5)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_quote: str
    reasoning: str = ""


class Scorecard(BaseModel):
    candidate_name: str
    role: str
    interview_date: str
    duration_seconds: int = 0
    competencies: List[CompetencyScore] = Field(default_factory=list)
    overall_score: float = 0.0
    recommendation: Recommendation = "borderline"
    recommendation_reasoning: str = ""
    strengths: List[str] = Field(default_factory=list)
    concerns: List[str] = Field(default_factory=list)
    guardrail_flags: List[str] = Field(default_factory=list)
    github_grounded_questions_asked: int = 0
    # extras
    confidence: float = 0.0
    scorer: str = ""


class CompetencyScoreDraft(BaseModel):
    name: str
    score: int
    confidence: float
    evidence_quote: str
    reasoning: str


class ScorerOutput(BaseModel):
    competencies: List[CompetencyScoreDraft]
    strengths: List[str] = Field(default_factory=list)
    concerns: List[str] = Field(default_factory=list)
    recommendation_reasoning: str = ""
