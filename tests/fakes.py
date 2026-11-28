"""Test doubles: a scripted LLM and an offline GitHub client."""

from __future__ import annotations

import base64

from src.agents.github_agent import GitHubClient
from src.schemas import (
    JobDescription, PlannerOutput, PlannerQuestionDraft, ProjectEntry, Resume, ResumeClaim, ScorerOutput,
)


class FakeLLM:
    """Returns canned objects by schema; records every call for assertions."""

    def __init__(self, planner_outputs: list[PlannerOutput] | None = None, scorer_output: ScorerOutput | None = None):
        self.planner_outputs = list(planner_outputs or [])
        self.scorer_output = scorer_output
        self.calls: list[tuple[str, str]] = []

    def generate(self, prompt_name, context, schema):
        self.calls.append((prompt_name, context))
        if schema is JobDescription:
            return JobDescription(title="Junior AI Engineer", company="Northwind Labs", seniority="0-2 years",
                                  must_have_skills=["Python", "LangChain", "RAG", "Git", "REST APIs"],
                                  competencies=["Technical depth", "Debugging", "Communication"])
        if schema is Resume:
            return Resume(candidate_name="Jane Candidate", skills=["Python", "LangChain"],
                          projects=[ProjectEntry(name="rag-chatbot", technologies=["LangChain", "ChromaDB"])],
                          claims=[ResumeClaim(claim="RAG chatbot", source_line="Built a RAG chatbot using LangChain, ChromaDB, and Groq."),
                                  ResumeClaim(claim="invented", source_line="Led a team of 40 engineers at Google.")])
        if schema is PlannerOutput:
            return self.planner_outputs.pop(0) if len(self.planner_outputs) > 1 else self.planner_outputs[0]
        if schema is ScorerOutput:
            return self.scorer_output
        raise AssertionError(f"unexpected schema {schema}")


RAG_CODE = (
    "from langchain_chroma import Chroma\n\n"
    "def build_retriever(chunks, embeddings):\n"
    "    store = Chroma.from_documents(chunks, embeddings)\n"
    "    return store.as_retriever(search_kwargs={\"k\": 4})\n"
)


def _b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


class FakeGitHubClient(GitHubClient):
    ROUTES = {
        "/users/example-candidate/repos?per_page=100&sort=pushed&type=owner": [
            {"name": "rag-chatbot", "fork": False, "default_branch": "main", "pushed_at": "2026-03-01T00:00:00Z",
             "html_url": "https://github.com/example-candidate/rag-chatbot", "description": "RAG chatbot"},
            {"name": "forked-thing", "fork": True, "default_branch": "main"},
        ],
        "/repos/example-candidate/rag-chatbot/languages": {"Python": 1200},
        "/repos/example-candidate/rag-chatbot/readme": {"content": _b64("# RAG chatbot\nLangChain + Chroma")},
        "/repos/example-candidate/rag-chatbot/git/trees/main?recursive=1": {"tree": [
            {"path": "app/retriever.py", "type": "blob", "size": 300},
            {"path": "tests/test_retriever.py", "type": "blob", "size": 100},
            {"path": "node_modules/x/index.js", "type": "blob", "size": 100},
        ]},
        "/repos/example-candidate/rag-chatbot/contents/app/retriever.py?ref=main": {"content": _b64(RAG_CODE)},
        "/repos/example-candidate/rag-chatbot/commits?per_page=30": [
            {"sha": "abc1234ffff", "commit": {"message": "Use k=4 retrieval\n\nlonger body", "author": {"date": "2026-02-01T10:00:00Z"}}},
            {"sha": "def5678ffff", "commit": {"message": "Initial commit", "author": {"date": "2026-01-20T10:00:00Z"}}},
        ],
    }

    def __init__(self):
        super().__init__(session=object(), token="", cache_dir=None)
        self.requested: list[str] = []

    def get(self, path):
        self.requested.append(path)
        return self.ROUTES.get(path)


def grounded_planner_output() -> PlannerOutput:
    d = PlannerQuestionDraft
    gh = [d(text=f"In rag-chatbot, app/retriever.py returns store.as_retriever with k=4 (variant {i}). Why k=4?",
            competency="Technical depth", source="github", source_reference="rag-chatbot/app/retriever.py",
            cited_snippet='store.as_retriever(search_kwargs={"k": 4})', difficulty="medium") for i in range(3)]
    gh.append(d(text="Your commit abc1234 in rag-chatbot says 'Use k=4 retrieval'. What did you observe before it?",
                competency="Debugging", source="github", source_reference="rag-chatbot@abc1234", difficulty="hard"))
    others = [d(text=f"Resume question {i}", competency="Shipping ability", source="resume",
                source_reference="Built a RAG chatbot using LangChain, ChromaDB, and Groq.") for i in range(3)]
    others += [d(text=f"JD question {i} about RAG chunking", competency="Technical depth", source="jd",
                 source_reference="RAG including chunking") for i in range(3)]
    others += [d(text=f"Scenario {i}: retrieval quality drops", competency="Debugging", source="scenario",
                 source_reference="retrieval quality", difficulty="hard") for i in range(2)]
    return PlannerOutput(questions=others[:3] + others[3:6] + gh + others[6:])


def ungrounded_planner_output() -> PlannerOutput:
    out = grounded_planner_output()
    for q in out.questions:
        if q.source == "github":
            q.cited_snippet = "this text is not in the file at all"
            q.source_reference = "rag-chatbot/app/retriever.py"
    return out
