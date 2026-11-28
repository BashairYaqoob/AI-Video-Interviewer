"""Answer assessor: classifies one candidate answer in well under a millisecond.

It runs on the realtime critical path (between "candidate stopped talking"
and "agent starts talking"), so it is deliberately NOT an LLM call: a Gemini
round-trip here would blow the 1.2 s latency target on its own. It is a
transparent feature count instead, which also makes every routing decision
explainable in the transcript ("signals").

Features
- specificity: numbers, technical terms, code identifiers, reasoning and
  trade-off language, first-person ownership ("I implemented ...")
- hedges ("maybe", "kind of", "stuff like that") reduce specificity
- fillers/restarts ("um", "sorry, let me start again") are stripped first, so
  a nervous but correct answer scores like a calm one (fairness persona)
- bluff: fluent technical vocabulary on a code-grounded question with zero
  reference to the cited file/function, or a claimed project that is in
  neither the resume nor GitHub

The final scorecard is produced by the LLM scorer over the whole transcript;
this module only steers the conversation (and serves as the offline baseline
scorer for evals).
"""

from __future__ import annotations

import re
from typing import Iterable

from src.schemas import GitHubEvidence, PlanQuestion, Resume
from src.state import AnswerAssessment

TECH_VOCAB = {
    "python", "javascript", "typescript", "java", "sql", "api", "rest", "http", "json", "endpoint",
    "fastapi", "flask", "django", "express", "node", "react", "async", "await", "thread", "queue",
    "cache", "redis", "postgres", "sqlite", "mongodb", "index", "schema", "database", "transaction",
    "langchain", "langgraph", "llamaindex", "llm", "gpt", "gemini", "groq", "openai", "prompt",
    "rag", "retrieval", "retriever", "embedding", "embeddings", "vector", "chroma", "chromadb",
    "faiss", "pinecone", "chunk", "chunks", "chunking", "overlap", "token", "tokens", "context",
    "rerank", "reranker", "bm25", "cosine", "similarity", "top-k", "topk", "recall", "precision",
    "latency", "throughput", "agent", "tool", "graph", "node", "state", "checkpoint", "memory",
    "git", "commit", "branch", "merge", "rebase", "pull request", "ci", "docker", "test", "tests",
    "pytest", "unit test", "debug", "debugger", "stack trace", "log", "logs", "exception", "retry",
    "timeout", "rate limit", "webhook", "websocket", "playwright", "selenium", "scraper", "pandas",
    "excel", "baileys", "whatsapp", "session", "auth", "oauth", "jwt", "deploy", "deployment",
    "vercel", "render", "aws", "lambda", "streamlit", "huggingface", "transformer", "fine-tune",
    "evaluation", "metric", "accuracy", "hallucination", "temperature", "structured output",
    "pydantic", "regex", "parser", "pipeline", "batch", "stream", "streaming",
}
REASONING = [
    r"\bbecause\b", r"\bso that\b", r"\btrade-?offs?\b", r"\binstead of\b", r"\brather than\b",
    r"\bthe reason\b", r"\bwhich meant\b", r"\bhowever\b", r"\bthe problem was\b", r"\bthe issue was\b",
    r"\broot cause\b", r"\bwe measured\b", r"\bi measured\b", r"\bturned out\b", r"\bin hindsight\b",
    r"\bthe downside\b", r"\bcompared\b", r"\bbenchmark", r"\bdecided\b", r"\bchose\b",
    r"\bso i'?d\b", r"\bbottleneck\b", r"\bfirst,? i'?d\b", r"\bthen (i'?d|check|look)\b", r"\bto confirm\b", r"\bwhether\b", r"\bbefore and after\b",
]
OWNERSHIP = re.compile(
    r"\b(i|we) (personally )?(built|wrote|implemented|designed|added|chose|fixed|debugged|refactored|"
    r"tested|measured|switched|replaced|profiled|deployed|split|tuned|traced|logged|noticed|counted|"
    r"checked|compared|reproduced|found|hashed|tried|made|parse|send|added)\b", re.I)
# A concrete first-person plan ("I'd split it into...", "I'd stream tokens") is
# ownership of a design, unlike impersonal "you'd use microservices".
PLAN_ACTIONS = re.compile(
    r"\bi'?d (split|stream|put|load|check|look|re-?run|try|measure|add|cache|queue|hash|compare|log|profile|"
    r"filter|index|batch|limit|retry)\b", re.I)
HEDGES = re.compile(
    r"\b(maybe|probably|i think|i guess|kind of|sort of|basically|stuff|things like that|"
    r"something like that|etc|and so on|generally|usually|i believe|pretty much)\b", re.I)
FILLERS = re.compile(
    r"\b(um+|uh+|erm|hmm+|sorry|let me (start|try) (again|over)|let me restart|i mean|you know|like,)\b[,.]?",
    re.I)
GAP_ADMISSION = re.compile(r"\b(i don'?t know|i haven'?t (used|worked|done)|not sure about|never used|i'm not familiar)\b", re.I)
REPEAT = re.compile(
    r"\b(repeat|say (that|it) again|come again|pardon|didn'?t (catch|hear|get|understand)|"
    r"rephrase|what was the question|can you clarify the question)\b", re.I)
END_REQUEST = re.compile(r"\b(end|stop|finish) (the|this) (interview|call)\b|\bi (need|have) to (go|leave)\b", re.I)
NO_MORE_QUESTIONS = re.compile(
    r"^\W*(no|nope|nothing|not really|none|i'?m good|that'?s all|that'?s it|no questions?|"
    r"i don'?t have (any )?(more )?questions?|no,? thank you|all good)\b", re.I)
QUESTION_START = re.compile(
    r"^\W*(what|how|why|when|where|who|which|is|are|can|could|do|does|did|will|would|should)\b", re.I)
PROJECT_CLAIM = re.compile(r"\bmy ([A-Za-z0-9_\- ]{2,40}?) (repo|repository|project)\b", re.I)
IDENTIFIER = re.compile(r"\b[a-z]+_[a-z0-9_]+\b|\b[a-z]+[A-Z][A-Za-z0-9]+\b|\b\w+\.(py|js|ts|tsx|json|md)\b|\b\w+\(\)")
NUMBER = re.compile(r"\b\d+(\.\d+)?\s?(%|ms|s|seconds|k|mb|gb|tokens|x)?\b")
WORDS_AS_NUMBERS = re.compile(
    r"\b(two|three|four|five|six|seven|eight|nine|ten|twenty|thirty|fifty|hundred|thousand|million|half)\b", re.I)


_STOPWORDS = {
    "with", "that", "this", "what", "when", "where", "which", "your", "you", "have", "from", "they", "them",
    "then", "than", "there", "their", "were", "been", "being", "about", "would", "could", "should", "into",
    "some", "just", "like", "also", "very", "really", "much", "more", "most", "will", "does", "did", "done",
    "those", "these", "here", "how", "why", "walk", "through", "tell", "about", "used", "uses",
}


def _content_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in _STOPWORDS}


def clean(text: str) -> str:
    text = FILLERS.sub(" ", text or "")
    return re.sub(r"\s+", " ", text).strip()


def _count(patterns: Iterable[str], text: str) -> int:
    return sum(1 for p in patterns if re.search(p, text, re.I))


def _evidence_terms(resume: Resume | None, github: GitHubEvidence | None) -> set[str]:
    terms = set()
    if resume:
        terms |= {s.lower() for s in resume.skills if len(s) > 1}
    if github:
        for repo in github.repositories:
            terms.add(repo.name.lower())
            terms |= {lang.lower() for lang in repo.languages}
    return terms


_GENERIC_CODE_WORDS = {
    "self", "return", "import", "from", "const", "async", "await", "function", "def", "class", "none", "true",
    "false", "size", "text", "data", "type", "media", "main", "index", "utils", "file", "value", "result",
    "chunk", "chunks", "overlap", "stream", "question", "answer", "store", "docs", "documents",
}


def code_anchors(question: PlanQuestion | None) -> set[str]:
    """Specific names from the cited file/snippet the candidate would say if they really know the code.

    Generic words ("chunk", "size", "stream") are excluded: saying "chunking" is
    not evidence of knowing ``chunk_size=800`` in ingest.py.
    """
    if question is None or question.source != "github":
        return set()
    anchors = set()
    path = question.source_reference.split("@")[0]
    for part in re.split(r"[/\\]", path)[1:]:
        stem = part.rsplit(".", 1)[0].lower()
        if len(stem) > 2 and stem not in _GENERIC_CODE_WORDS:
            anchors.add(stem)
    for ident in re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", question.cited_snippet):
        low = ident.lower()
        if low not in _GENERIC_CODE_WORDS and low not in TECH_VOCAB:
            anchors.add(low)
    anchors |= set(re.findall(r"\b\d{2,}\b", question.cited_snippet))  # literal values: 800, 120
    return anchors


def _known_projects(resume: Resume | None, github: GitHubEvidence | None) -> set[str]:
    names = set()
    if resume:
        names |= {p.name.lower() for p in resume.projects}
    if github:
        names |= {r.name.lower() for r in github.repositories}
    return names


def _mentions_known(claim: str, known: set[str]) -> bool:
    claim_tokens = set(re.findall(r"[a-z0-9]+", claim.lower())) - {"the", "a", "my", "an"}
    for name in known:
        name_tokens = set(re.findall(r"[a-z0-9]+", name))
        if claim_tokens & name_tokens:
            return True
    return False


def assess_answer(
    text: str,
    question: PlanQuestion | None = None,
    *,
    phase: str = "",
    event_kind: str = "answer",
    resume: Resume | None = None,
    github: GitHubEvidence | None = None,
    is_follow_up: bool = False,
) -> AnswerAssessment:
    raw = (text or "").strip()
    if event_kind == "silence" or not raw:
        return AnswerAssessment(quality="silence", signals=["no speech before the silence timeout"])
    if event_kind == "end" or END_REQUEST.search(raw):
        return AnswerAssessment(quality="end_request", signals=["candidate or recruiter asked to end"])

    cleaned = clean(raw)
    low = cleaned.lower()
    words = re.findall(r"[A-Za-z0-9']+", cleaned)
    wc = len(words)

    if REPEAT.search(low) and wc <= 15:
        return AnswerAssessment(quality="repeat_request", word_count=wc, signals=["asked to repeat / rephrase"])

    if phase == "candidate_qs":
        if NO_MORE_QUESTIONS.search(low) and "?" not in raw:
            return AnswerAssessment(quality="no_more_questions", word_count=wc, signals=["no further questions"])
        if "?" in raw or QUESTION_START.search(low) or re.search(r"\b(i wanted to ask|my question|i'd like to know)\b", low):
            return AnswerAssessment(quality="has_question", word_count=wc, signals=["candidate asked a question"])
        return AnswerAssessment(quality="no_more_questions", word_count=wc, signals=["no clear question"])

    vocab = TECH_VOCAB | _evidence_terms(resume, github)
    tech_hits = {t for t in vocab if re.search(rf"(?<![a-z]){re.escape(t)}(?![a-z])", low)}
    numbers = len(NUMBER.findall(cleaned)) + len(WORDS_AS_NUMBERS.findall(cleaned))
    identifiers = len(set(IDENTIFIER.findall(raw)))
    reasoning = _count(REASONING, low)
    ownership = len(OWNERSHIP.findall(low)) + len(PLAN_ACTIONS.findall(low))
    hedges = len(HEDGES.findall(low))
    admits_gap = bool(GAP_ADMISSION.search(low))
    anchors = code_anchors(question)
    anchor_hits = {a for a in anchors if a in low}

    concrete = numbers + identifiers + reasoning + ownership + len(anchor_hits)
    # Vocabulary alone is not evidence: with zero concrete detail, at most 2 terms count.
    tech_counted = min(len(tech_hits), 6) if concrete else min(len(tech_hits), 2)
    specificity = (
        min(numbers, 3) * 1.0
        + tech_counted * 0.7
        + min(identifiers, 3) * 1.0
        + min(reasoning, 4) * 1.0
        + min(ownership, 2) * 0.8
        + min(len(anchor_hits), 3) * 1.0
        - max(0, hedges - 2) * 0.5
    )
    signals = [
        f"words={wc}", f"numbers={numbers}", f"tech_terms={len(tech_hits)}", f"identifiers={identifiers}",
        f"reasoning={reasoning}", f"ownership={ownership}", f"hedges={hedges}",
    ]
    if anchors:
        signals.append(f"code_anchors={len(anchor_hits)}/{len(anchors)}")
    if admits_gap:
        signals.append("admits a gap honestly")

    missing = []
    if wc < 25:
        missing.append("example")
    if numbers == 0:
        missing.append("numbers")
    if reasoning == 0:
        missing.append("tradeoff")
    if ownership == 0:
        missing.append("own_role")
    if anchors and not anchor_hits:
        missing.append("code")

    # --- bluff detection -------------------------------------------------
    known = _known_projects(resume, github)
    if known:
        for match in PROJECT_CLAIM.finditer(cleaned):
            claimed = match.group(1)
            if not _mentions_known(claimed, known):
                signals.append(f"claims project '{claimed}' not found on resume or GitHub")
                return AnswerAssessment(quality="bluff", word_count=wc, specificity=round(specificity, 2),
                                        signals=signals, missing=list(dict.fromkeys(["code"] + missing)))
    if anchors and not anchor_hits and identifiers == 0 and len(tech_hits) >= 4 and wc >= 20 and numbers == 0:
        signals.append("fluent vocabulary but no reference to the cited code")
        return AnswerAssessment(quality="bluff", word_count=wc, specificity=round(specificity, 2),
                                signals=signals, missing=list(dict.fromkeys(["code"] + missing)))

    # --- off topic ---------------------------------------------------------
    if question is not None and wc >= 12 and not tech_hits:
        q_words = _content_words(question.text + " " + question.competency)
        if not q_words & _content_words(low):
            signals.append("no overlap with the question or any technical term")
            return AnswerAssessment(quality="off_topic", word_count=wc, specificity=round(specificity, 2),
                                    signals=signals, missing=missing)

    if specificity >= 6 and wc >= 20:
        quality = "strong"
    elif specificity >= 3 or (wc >= 40 and specificity >= 2) or (admits_gap and specificity >= 1.5):
        quality = "adequate"
    else:
        quality = "shallow"
    return AnswerAssessment(quality=quality, word_count=wc, specificity=round(specificity, 2),
                            signals=signals, missing=missing)
