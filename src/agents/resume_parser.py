"""Resume parser: resume text -> structured Resume (Gemini + deterministic checks).

The LLM does the structuring; code then repairs what LLMs get wrong on messy
PDFs: the GitHub link is recovered with a regex if the model missed it, and
every claim must point at a line that really exists in the resume (claims
whose ``source_line`` cannot be found are dropped, so the interviewer never
probes a claim the candidate did not make).
"""

from __future__ import annotations

import re

from src.agents.github_agent import extract_github_refs
from src.llm import StructuredLLM, default_llm
from src.schemas import Resume

PROMPT = "resume_extraction_v2"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", text.lower())).strip()


def parse_resume(resume_text: str, llm: StructuredLLM | None = None) -> Resume:
    llm = llm or default_llm()
    resume = llm.generate(PROMPT, f"RESUME TEXT:\n{resume_text}", Resume)
    return repair_resume(resume, resume_text)


def repair_resume(resume: Resume, resume_text: str) -> Resume:
    username, _ = extract_github_refs(resume_text)
    if username and username.lower() not in resume.github_url.lower():
        resume.github_url = f"https://github.com/{username}"

    for url in re.findall(r"https?://[^\s)>\]]+", resume_text):
        if url not in resume.links:
            resume.links.append(url)

    if not resume.candidate_name.strip():
        first_line = resume_text.strip().splitlines()[0] if resume_text.strip() else "Candidate"
        resume.candidate_name = first_line.title()[:60]

    haystack = _norm(resume_text)
    resume.claims = [c for c in resume.claims if c.source_line and _norm(c.source_line) in haystack]
    return resume
