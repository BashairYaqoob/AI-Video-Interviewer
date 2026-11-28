"""JD parser: job description text -> structured JobDescription (Gemini)."""

from __future__ import annotations

from src.llm import StructuredLLM, default_llm
from src.schemas import JobDescription

PROMPT = "jd_extraction_v1"


def parse_jd(jd_text: str, llm: StructuredLLM | None = None) -> JobDescription:
    llm = llm or default_llm()
    jd = llm.generate(PROMPT, f"JOB DESCRIPTION TEXT:\n{jd_text}", JobDescription)
    if not jd.competencies:
        jd.competencies = ["Technical depth", "Problem decomposition", "Communication"]
    return jd
