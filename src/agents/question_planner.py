"""Question planner: JD + resume + GitHub + gaps -> 12 grounded questions (Gemini).

The planner sees the real file excerpts and commit SHAs. Its output is then
checked deterministically by ``plan_validator``; when grounding fails, the
prep graph loops back here with the validator's exact failure reasons as
feedback (see ``route_after_validation`` in src/graph.py).
"""

from __future__ import annotations

from src import config
from src.llm import StructuredLLM, default_llm
from src.schemas import GapAnalysis, GitHubEvidence, JobDescription, PlannerOutput, Resume

PROMPT = "question_planner_v3"


def format_github(github: GitHubEvidence) -> str:
    if not github.repositories:
        return "(no GitHub repositories could be fetched)"
    blocks = []
    for repo in github.repositories:
        lines = [
            f"REPO: {repo.name}  (languages: {', '.join(repo.languages) or 'n/a'}; "
            f"linked on resume: {'yes' if repo.mentioned_in_resume else 'no'}; "
            f"{repo.cadence.commits_sampled} recent commits over {repo.cadence.active_weeks} active weeks)",
            f"  description: {repo.description or '-'}",
            f"  readme: {repo.readme_excerpt[:400]!r}",
        ]
        for c in repo.commits[:8]:
            lines.append(f"  COMMIT {repo.name}@{c.sha}: {c.message}")
        for f in repo.files:
            lines.append(f"  FILE {repo.name}/{f.path}\n  ```\n{f.content}\n  ```")
        if not repo.files:
            lines.append("  (no source files fetched)")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def build_context(jd: JobDescription, resume: Resume, github: GitHubEvidence, gap: GapAnalysis,
                  feedback: list[str] | None = None) -> str:
    gaps = "\n".join(f"- {e.requirement}: {e.status} (resume: {e.resume_evidence}; github: {e.github_evidence})"
                     for e in gap.entries)
    projects = "\n".join(f"- {p.name}: {p.description} [{', '.join(p.technologies)}]" for p in resume.projects)
    claims = "\n".join(f"- {c.source_line}" for c in resume.claims)
    context = (
        f"REQUIRED QUESTION COUNT: {config.PLAN_QUESTION_COUNT}\n"
        f"MINIMUM CODE-GROUNDED GITHUB QUESTIONS: {config.MIN_GITHUB_GROUNDED_QUESTIONS + 1}\n\n"
        f"JOB DESCRIPTION\nTitle: {jd.title} ({jd.seniority})\nMust-haves: {jd.must_have_skills}\n"
        f"Nice-to-haves: {jd.nice_to_have_skills}\nResponsibilities: {jd.responsibilities}\n"
        f"Competencies to assess: {jd.competencies}\n\n"
        f"RESUME\nCandidate: {resume.candidate_name}\nSkills: {resume.skills}\nProjects:\n{projects}\n"
        f"Resume lines (verbatim):\n{claims}\n\n"
        f"GAP ANALYSIS\n{gaps}\n\n"
        f"GITHUB EVIDENCE\n{format_github(github)}\n"
    )
    if feedback:
        context += "\nFEEDBACK ON YOUR PREVIOUS PLAN (fix every point):\n" + "\n".join(f"- {f}" for f in feedback)
    return context


def plan_questions(jd: JobDescription, resume: Resume, github: GitHubEvidence, gap: GapAnalysis,
                   feedback: list[str] | None = None, llm: StructuredLLM | None = None) -> PlannerOutput:
    llm = llm or default_llm()
    return llm.generate(PROMPT, build_context(jd, resume, github, gap, feedback), PlannerOutput)
