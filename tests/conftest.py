"""Shared fixtures: a small but realistic candidate, JD, GitHub evidence and plan."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.schemas import (  # noqa: E402
    CodeFile, CommitInfo, GitHubEvidence, JobDescription, PlanQuestion, ProjectEntry, RepoEvidence,
    Resume, ResumeClaim,
)
from src.state import InterviewState  # noqa: E402

INGEST_CODE = '''from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_chroma import Chroma

def build_index(docs, embeddings):
    splitter = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50)
    chunks = splitter.split_documents(docs)
    return Chroma.from_documents(chunks, embeddings, persist_directory="db")
'''

BOT_CODE = '''async function handleMessage(sock, msg) {
  const userId = msg.key.remoteJid;
  const memory = await loadUserMemory(userId);
  const answer = await ragChain.invoke({ question: msg.text, history: memory });
  await sock.sendMessage(userId, { text: answer });
}
'''


@pytest.fixture
def jd() -> JobDescription:
    return JobDescription(
        title="Junior AI Engineer", company="Northwind Labs", location="Karachi", seniority="0-2 years",
        must_have_skills=["Python", "LangChain or LangGraph", "RAG", "Git", "REST APIs"],
        responsibilities=["Prototype AI-powered applications"],
        competencies=["Technical depth", "Problem decomposition", "Shipping ability", "Debugging", "Communication"],
    )


@pytest.fixture
def resume() -> Resume:
    return Resume(
        candidate_name="Ayesha Khan",
        skills=["Python", "LangChain", "JavaScript", "Git"],
        projects=[ProjectEntry(name="Whatsapp-Langchain-Bot", description="WhatsApp RAG bot",
                               technologies=["LangChain", "Baileys"])],
        github_url="https://github.com/ayesha-dev",
        claims=[ResumeClaim(claim="Built a WhatsApp RAG bot", source_line="Built a functional WhatsApp bot integrating Baileys and LangChain.")],
    )


@pytest.fixture
def github() -> GitHubEvidence:
    return GitHubEvidence(
        username="ayesha-dev", profile_url="https://github.com/ayesha-dev",
        repositories=[
            RepoEvidence(name="rag-notes", languages=["Python"], mentioned_in_resume=False,
                         files=[CodeFile(path="src/ingest.py", content=INGEST_CODE, language="py")],
                         commits=[CommitInfo(sha="a1b2c3d", message="Switch to recursive splitter, 500/50", date="2026-03-02T10:00:00Z")]),
            RepoEvidence(name="Whatsapp-Langchain-Bot", languages=["JavaScript"], mentioned_in_resume=True,
                         files=[CodeFile(path="bot.js", content=BOT_CODE, language="js")],
                         commits=[CommitInfo(sha="9f8e7d6", message="Persist per-user memory", date="2026-02-10T10:00:00Z")]),
        ],
    )


def make_plan() -> list[PlanQuestion]:
    q = PlanQuestion
    return [
        q(id="q1", text="Walk me through your WhatsApp bot end to end.", competency="Shipping ability", source="resume",
          source_reference="Built a functional WhatsApp bot integrating Baileys and LangChain.", difficulty="easy"),
        q(id="q2", text="What was the hardest bug in the WhatsApp bot and how did you find it?", competency="Debugging",
          source="resume", source_reference="Whatsapp-Langchain-Bot", difficulty="medium"),
        q(id="q3", text="How do you choose a chunk size for RAG?", competency="Technical depth", source="jd",
          source_reference="RAG including chunking", difficulty="medium"),
        q(id="q4", text="How would you expose a RAG pipeline as a REST API?", competency="Problem decomposition",
          source="jd", source_reference="REST APIs", difficulty="hard"),
        q(id="q5", text="In rag-notes, src/ingest.py uses chunk_size=500 with chunk_overlap=50. Why those values?",
          competency="Technical depth", source="github", source_reference="rag-notes/src/ingest.py",
          cited_snippet="RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50)", difficulty="medium"),
        q(id="q6", text="In Whatsapp-Langchain-Bot, bot.js loads per-user memory before calling ragChain. How is that memory stored?",
          competency="Technical depth", source="github", source_reference="Whatsapp-Langchain-Bot/bot.js",
          cited_snippet="const memory = await loadUserMemory(userId);", difficulty="hard"),
        q(id="q7", text="Your commit a1b2c3d in rag-notes switched to a recursive splitter. What problem did that fix?",
          competency="Debugging", source="github", source_reference="rag-notes@a1b2c3d", difficulty="medium"),
        q(id="q8", text="Retrieval quality drops after you add 10,000 new documents. How do you investigate?",
          competency="Debugging", source="scenario", source_reference="RAG retrieval quality", difficulty="hard"),
    ]


@pytest.fixture
def interview_state(jd, resume, github) -> InterviewState:
    return InterviewState(interview_id="ayesha-test", candidate_name=resume.candidate_name, role=jd.title,
                          jd=jd, resume=resume, github=github, plan=make_plan(), time_budget_s=720,
                          started_at_ms=1_000, now_ms=1_000)
