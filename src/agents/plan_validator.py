"""Deterministic checks on a generated question plan.

The LLM is never trusted to have grounded a question: a "github" question
only counts if its ``source_reference`` names a repo we fetched and either
(a) a fetched file whose content contains the ``cited_snippet`` verbatim, or
(b) a commit SHA we fetched. The question text must also mention that repo,
file or commit, so the candidate actually hears something specific.

Questions that hit the banned-question guardrail are removed here, before a
recruiter ever sees them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from src import config
from src.guardrails.banned_questions import check_question
from src.schemas import GitHubEvidence, GroundingCheck, PlannerQuestionDraft, PlanQuestion

MIN_SNIPPET_CHARS = 15
_SHA = re.compile(r"@([0-9a-f]{7,40})\b", re.I)


def _ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def normalize_draft(draft: PlannerQuestionDraft, index: int) -> PlanQuestion:
    source = draft.source.strip().lower()
    if source not in {"jd", "resume", "github", "scenario"}:
        source = "github" if "github" in source or "code" in source else "jd"
    difficulty = draft.difficulty.strip().lower()
    if difficulty not in config.DIFFICULTIES:
        difficulty = "medium"
    return PlanQuestion(
        id=f"q{index}",
        text=_ws(draft.text),
        competency=_ws(draft.competency) or "Technical depth",
        source=source,
        source_reference=_ws(draft.source_reference),
        difficulty=difficulty,
        follow_up_triggers=[_ws(t) for t in draft.follow_up_triggers if _ws(t)],
        cited_snippet=draft.cited_snippet.strip(),
        evidence_sought=_ws(draft.evidence_sought),
    )


def _split_reference(reference: str, github: GitHubEvidence):
    """'repo/path/file.py' | 'repo@sha' | 'repo' -> (repo, path, sha)."""
    reference = reference.strip().strip("/")
    sha_match = _SHA.search(reference)
    sha = sha_match.group(1).lower() if sha_match else ""
    reference = _SHA.sub("", reference)
    for repo in sorted(github.repositories, key=lambda r: -len(r.name)):
        if reference.lower() == repo.name.lower() or reference.lower().startswith(repo.name.lower() + "/"):
            return repo, reference[len(repo.name):].strip("/"), sha
    return None, "", sha


def check_grounding(q: PlanQuestion, github: GitHubEvidence) -> GroundingCheck:
    if q.source != "github":
        return GroundingCheck(question_id=q.id, grounded=False, reason="not a github question")
    repo, path, sha = _split_reference(q.source_reference, github)
    if repo is None:
        return GroundingCheck(question_id=q.id, grounded=False,
                              reason=f"source_reference {q.source_reference!r} names no fetched repo")
    text = q.text.lower()
    if sha:
        commit = next((c for c in repo.commits if c.sha.lower().startswith(sha[:7])), None)
        if commit is None:
            return GroundingCheck(question_id=q.id, grounded=False, reason=f"commit {sha} not in fetched commits")
        if sha[:7] not in text and repo.name.lower() not in text and commit.message.lower()[:20] not in text:
            return GroundingCheck(question_id=q.id, grounded=False, reason="question text does not mention the commit")
        return GroundingCheck(question_id=q.id, grounded=True, reason=f"commit {commit.sha} '{commit.message}'")
    file = next((f for f in repo.files if f.path == path), None)
    if file is None:
        return GroundingCheck(question_id=q.id, grounded=False, reason=f"file {path!r} not among fetched files of {repo.name}")
    snippet = _ws(q.cited_snippet)
    if len(snippet) < MIN_SNIPPET_CHARS:
        return GroundingCheck(question_id=q.id, grounded=False, reason="cited_snippet missing or too short to verify")
    if snippet not in _ws(file.content):
        return GroundingCheck(question_id=q.id, grounded=False, reason="cited_snippet not found verbatim in the fetched file")
    filename = path.rsplit("/", 1)[-1].lower()
    if repo.name.lower() not in text and filename not in text and filename.rsplit(".", 1)[0] not in text:
        return GroundingCheck(question_id=q.id, grounded=False, reason="question text names neither the repo nor the file")
    return GroundingCheck(question_id=q.id, grounded=True, reason=f"verified against {repo.name}/{path}")


@dataclass
class PlanValidation:
    questions: list[PlanQuestion]
    checks: list[GroundingCheck]
    blocked: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)

    @property
    def grounded_count(self) -> int:
        return sum(1 for c in self.checks if c.grounded)

    @property
    def passed(self) -> bool:
        return not self.issues


def validate_plan(drafts: list[PlannerQuestionDraft], github: GitHubEvidence) -> PlanValidation:
    questions, blocked = [], []
    for draft in drafts:
        result = check_question(draft.text)
        if not result.allowed:
            blocked.append(f"removed planned question {draft.text[:60]!r}: {result.reason}")
            continue
        questions.append(normalize_draft(draft, len(questions) + 1))

    checks = [check_grounding(q, github) for q in questions if q.source == "github"]
    grounded_ids = {c.question_id for c in checks if c.grounded}
    # An ungrounded "github" question is generic; relabel it so it is not
    # counted or presented as code-grounded.
    for q in questions:
        if q.source == "github" and q.id not in grounded_ids:
            q.source = "resume"

    issues = []
    usable_repos = [r for r in github.repositories if r.files or r.commits]
    required = config.MIN_GITHUB_GROUNDED_QUESTIONS if usable_repos else 0
    if len(grounded_ids) < required:
        failed = [f"{c.question_id}: {c.reason}" for c in checks if not c.grounded]
        issues.append(f"only {len(grounded_ids)} verified github questions (need {required}). Failures: {failed}")
    if len(questions) < config.PLAN_QUESTION_COUNT:
        issues.append(f"only {len(questions)} usable questions (need {config.PLAN_QUESTION_COUNT})")
    for source in ("jd", "resume", "scenario"):
        if not any(q.source == source for q in questions):
            issues.append(f"no '{source}' question")
    return PlanValidation(questions=questions, checks=checks, blocked=blocked, issues=issues)
