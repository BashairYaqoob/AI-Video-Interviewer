"""
github_grounding.py

Phase 6 — deterministic verification that GitHub-grounded questions in
an InterviewPlan are traceable to real evidence in github.json, rather
than trusted from the LLM's question text/citation at face value.

Brief requirement: >=3 questions must cite specific repo/file/code.
"""

from dataclasses import dataclass, field
from typing import List

from src.ingestion.schemas import GitHubEvidence
from src.interview.schemas import InterviewPlan, QuestionRecord

MIN_GROUNDED_QUESTIONS = 3
MIN_SNIPPET_CHARS = 20  # cited_snippet must be long enough to be a real check


@dataclass
class GroundingCheck:
    question_id: str
    grounded: bool
    reason: str


@dataclass
class GroundingResult:
    checks: List[GroundingCheck] = field(default_factory=list)
    grounded_count: int = 0

    @property
    def passed(self) -> bool:
        return self.grounded_count >= MIN_GROUNDED_QUESTIONS


def _repo_by_name(github_evidence: GitHubEvidence, name: str):
    return next((r for r in github_evidence.repositories if r.name == name), None)


def _check_question(q: QuestionRecord, github_evidence: GitHubEvidence) -> GroundingCheck:
    citation = q.github_citation
    if citation is None:
        return GroundingCheck(q.question_id, False, "no github_citation present")

    repo = _repo_by_name(github_evidence, citation.repo_name)
    if repo is None:
        return GroundingCheck(q.question_id, False, f"repo {citation.repo_name!r} not in github.json")

    if not citation.file_path:
        return GroundingCheck(q.question_id, False, "citation missing file_path")

    matching_file = next((s for s in repo.code_snippets if s.path == citation.file_path), None)
    if matching_file is None:
        return GroundingCheck(q.question_id, False, f"file {citation.file_path!r} not among fetched files")

    snippet = (citation.cited_snippet or "").strip()
    if len(snippet) < MIN_SNIPPET_CHARS:
        return GroundingCheck(q.question_id, False, "cited_snippet too short to verify")

    if snippet not in matching_file.content:
        return GroundingCheck(q.question_id, False, "cited_snippet not found verbatim in fetched file")

    return GroundingCheck(q.question_id, True, "verified against fetched code_snippets")


def validate_github_grounding(plan: InterviewPlan, github_evidence: GitHubEvidence) -> GroundingResult:
    checks = [_check_question(q, github_evidence) for q in plan.questions if q.question_type == "github"]
    return GroundingResult(checks=checks, grounded_count=sum(1 for c in checks if c.grounded))