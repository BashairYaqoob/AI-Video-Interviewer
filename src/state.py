"""Typed LangGraph state for the two graphs.

Everything a node needs to make its decision lives in state, so a crash or a
dropped call can resume from the SQLite checkpoint with nothing held in
process memory. Fields are grouped by who writes them.
"""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from src.schemas import (
    GapAnalysis,
    GitHubEvidence,
    JobDescription,
    PlannerQuestionDraft,
    PlanQuestion,
    QuestionPlan,
    Resume,
    Turn,
)

# --------------------------------------------------------------------------
# Phase 1: prep graph
# --------------------------------------------------------------------------


class PrepState(BaseModel):
    interview_id: str
    jd_path: str = ""
    resume_path: str = ""

    jd: Optional[JobDescription] = None
    resume: Optional[Resume] = None
    resume_text: str = ""
    github: Optional[GitHubEvidence] = None
    gap: Optional[GapAnalysis] = None

    drafts: List[PlannerQuestionDraft] = Field(default_factory=list)
    plan: Optional[QuestionPlan] = None
    plan_attempts: int = 0  # planner calls since the last recruiter decision
    regenerations: int = 0  # recruiter rejections so far
    planner_feedback: List[str] = Field(default_factory=list)
    validation_passed: bool = False

    review_action: str = ""  # approve | edit | reject | edit_invalid
    review_error: str = ""
    status: Literal["prepping", "awaiting_review", "approved", "rejected"] = "prepping"


# --------------------------------------------------------------------------
# Phase 2: live interview graph
# --------------------------------------------------------------------------

AnswerQuality = Literal[
    "silence", "repeat_request", "off_topic", "shallow", "adequate", "strong", "bluff",
    "has_question", "no_more_questions", "end_request",
]


class AnswerAssessment(BaseModel):
    quality: AnswerQuality
    word_count: int = 0
    specificity: float = 0.0
    signals: List[str] = Field(default_factory=list)  # human-readable reasons
    missing: List[str] = Field(default_factory=list)  # what a follow-up should push for


class Directive(BaseModel):
    """What the realtime layer must say next. Produced by graph nodes only."""

    node: str
    kind: Literal["greet", "question", "follow_up", "verify", "recovery", "answer_candidate",
                  "invite_questions", "wrap_up", "recruiter_question"]
    question_text: str = ""  # the question being asked (guardrail-checked)
    say: str = ""  # the EXACT words the agent speaks (TTS); empty only for answer_candidate (LLM-generated)
    instruction: str = ""  # guidance for the LLM, used only when `say` is empty
    question_id: str = ""


class CandidateEvent(BaseModel):
    """Resume payload for the ``listen`` interrupt."""

    kind: Literal["answer", "silence", "end"] = "answer"
    text: str = ""
    timestamp_ms: int = 0
    interrupted_agent: bool = False
    injected_questions: List[str] = Field(default_factory=list)  # recruiter live-join


class InterviewState(BaseModel):
    # identity / context (set once)
    interview_id: str
    candidate_name: str
    role: str
    jd: JobDescription
    resume: Resume
    github: GitHubEvidence
    plan: List[PlanQuestion]
    time_budget_s: int = 720

    # progress
    phase: str = "intro"
    asked_ids: List[str] = Field(default_factory=list)
    phase_counts: dict = Field(default_factory=dict)
    current_question: Optional[PlanQuestion] = None
    follow_up_count: int = 0  # per topic, capped at config.MAX_FOLLOW_UPS
    recovery_count: int = 0  # per topic, capped at config.MAX_RECOVERIES
    verified_topics: List[str] = Field(default_factory=list)  # bluff check done once per topic
    target_difficulty: str = "easy"
    candidate_questions_answered: int = 0
    github_grounded_asked: int = 0

    # turn I/O
    directive: Optional[Directive] = None
    last_answer: str = ""
    last_event_kind: str = "answer"
    last_assessment: Optional[AnswerAssessment] = None
    injected_queue: List[str] = Field(default_factory=list)
    turns: List[Turn] = Field(default_factory=list)  # logical Q/A log (realtime layer writes the verbatim transcript)
    guardrail_flags: List[str] = Field(default_factory=list)
    decisions: List[str] = Field(default_factory=list)  # routing audit trail: "assess:q3 shallow -> follow_up"

    # clock (driven by event timestamps so replay is deterministic)
    started_at_ms: int = 0
    now_ms: int = 0
    is_complete: bool = False

    @property
    def elapsed_s(self) -> float:
        if not self.started_at_ms:
            return 0.0
        return max(0.0, (self.now_ms - self.started_at_ms) / 1000)
