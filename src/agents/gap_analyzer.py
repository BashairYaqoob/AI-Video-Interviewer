"""Gap analysis: resume claim vs JD need vs GitHub evidence.

Deterministic keyword matching with a small synonym table: simple, cheap and
explainable line by line in a viva. Each JD requirement is classified as

- verified      claimed on the resume AND visible in GitHub code/metadata
- claimed_only  on the resume, no GitHub evidence  -> probe in the interview
- github_only   in the code but never claimed       -> ask them to own it
- missing       nowhere                             -> gap question
"""

from __future__ import annotations

import re

from src.schemas import GapAnalysis, GapEntry, GitHubEvidence, JobDescription, Resume

SYNONYMS: dict[str, list[str]] = {
    "python": ["python", ".py", "pandas", "fastapi", "flask", "django"],
    "rag": ["rag", "retrieval", "retriever", "vector store", "vectorstore", "embedding",
            "chroma", "faiss", "pinecone", "similarity_search", "chunk"],
    "retrieval-augmented generation": ["rag", "retrieval", "retriever", "embedding", "vector"],
    "embeddings": ["embedding", "embeddings", "vector"],
    "chunking": ["chunk", "text_splitter", "textsplitter", "splitter"],
    "langchain": ["langchain"],
    "langgraph": ["langgraph", "stategraph"],
    "llm framework": ["langchain", "langgraph", "llamaindex", "llama_index", "haystack"],
    "git": ["git", "commit"],
    "rest api": ["rest", "api", "fastapi", "flask", "express", "endpoint", "requests.", "axios", "fetch("],
    "rest apis": ["rest", "api", "fastapi", "flask", "express", "endpoint", "requests.", "axios", "fetch("],
    "javascript": ["javascript", ".js", "node"],
    "typescript": ["typescript", ".ts", ".tsx"],
    "react": ["react", "jsx", "usestate"],
    "sql": ["sql", "postgres", "mysql", "sqlite", "select "],
    "docker": ["docker", "dockerfile", "container"],
}

_STOP = {"and", "or", "of", "the", "a", "an", "with", "at", "least", "one", "such", "as",
         "strong", "familiarity", "understanding", "including", "fundamentals", "basic", "basics"}


def _terms(requirement: str) -> list[str]:
    req = requirement.lower().strip()
    terms = list(SYNONYMS.get(req, []))
    for key, values in SYNONYMS.items():
        if re.search(rf"\b{re.escape(key)}\b", req):
            terms.extend(values)
    words = [w for w in re.findall(r"[a-z][a-z0-9+#.\-]{1,}", req) if w not in _STOP]
    terms.extend(words)
    return list(dict.fromkeys(t for t in terms if t))


def _find(terms: list[str], corpus: list[tuple[str, str]], limit: int = 2) -> list[str]:
    hits = []
    for label, text in corpus:
        low = text.lower()
        if any(_contains(low, t) for t in terms):
            hits.append(label)
            if len(hits) >= limit:
                break
    return hits


def _contains(text: str, term: str) -> bool:
    if len(term) <= 3 and term.isalpha():  # short words like "rag", "git", "api": whole word
        return re.search(rf"\b{re.escape(term)}\b", text) is not None
    return term in text


def resume_corpus(resume: Resume) -> list[tuple[str, str]]:
    corpus = [(f"resume skill: {s}", s) for s in resume.skills]
    corpus += [(f"resume project: {p.name}", f"{p.name} {p.description} {' '.join(p.technologies)}")
               for p in resume.projects]
    corpus += [(f"resume claim: {c.claim}", c.claim) for c in resume.claims]
    corpus += [(f"resume role: {e.role}", f"{e.role} {e.description}") for e in resume.experience]
    return corpus


def github_corpus(github: GitHubEvidence) -> list[tuple[str, str]]:
    corpus = []
    for repo in github.repositories:
        corpus.append((f"{repo.name} (languages)", " ".join(repo.languages)))
        for f in repo.files:
            corpus.append((f"{repo.name}/{f.path}", f"{f.path}\n{f.content}"))
        corpus.append((f"{repo.name} (README)", f"{repo.description}\n{repo.readme_excerpt}"))
        if repo.commits:
            corpus.append((f"{repo.name} ({len(repo.commits)} commits)",
                           "git commit " + " ".join(c.message for c in repo.commits)))
    return corpus


def analyze_gap(jd: JobDescription, resume: Resume, github: GitHubEvidence) -> GapAnalysis:
    r_corpus, g_corpus = resume_corpus(resume), github_corpus(github)
    entries = []
    for requirement in list(dict.fromkeys(jd.must_have_skills + jd.nice_to_have_skills)):
        terms = _terms(requirement)
        r_hits, g_hits = _find(terms, r_corpus), _find(terms, g_corpus)
        if r_hits and g_hits:
            status = "verified"
        elif r_hits:
            status = "claimed_only"
        elif g_hits:
            status = "github_only"
        else:
            status = "missing"
        entries.append(GapEntry(requirement=requirement, status=status,
                                resume_evidence=r_hits, github_evidence=g_hits))
    return GapAnalysis(entries=entries)
