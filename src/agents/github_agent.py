"""GitHub agent: pulls real evidence about the candidate through the REST API.

For each selected repository it collects languages, a README excerpt, up to
three real source files (verbatim excerpts), the latest commits and a commit
cadence summary. Repositories the resume links to are fetched first, since
those are the projects the candidate is claiming.

Deterministic (no LLM). Responses are cached on disk so repeated prep runs do
not burn the unauthenticated 60 req/hr limit.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Optional

import requests

from src import config
from src.schemas import CodeFile, CommitCadence, CommitInfo, GitHubEvidence, RepoEvidence

logger = logging.getLogger(__name__)

API = "https://api.github.com"
MAX_REPOS = 5
MAX_FILES_PER_REPO = 3
MAX_FILE_CHARS = 2500
MAX_FILE_BYTES = 100_000
COMMITS_PER_REPO = 30

_RESERVED = {"apps", "orgs", "settings", "features", "topics", "collections", "marketplace", "sponsors"}
_URL = re.compile(r"github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))(?:/([A-Za-z0-9_.-]+))?", re.I)

SOURCE_EXTENSIONS = {
    ".py", ".ipynb", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".java", ".go", ".rb",
    ".cpp", ".cc", ".c", ".h", ".cs", ".rs", ".php", ".swift", ".kt",
}
EXCLUDED_PARTS = {
    "node_modules", "venv", ".venv", "env", "__pycache__", ".git", "dist", "build",
    "vendor", "migrations", "test", "tests", "__tests__", "fixtures", "static",
    "assets", "public", ".next", "coverage", "site-packages",
}
INTERESTING_NAMES = (
    "main", "app", "agent", "graph", "server", "index", "bot", "rag", "chain",
    "retriev", "embed", "pipeline", "model", "api", "route", "service", "scrap",
    "llm", "prompt", "handler", "controller",
)


def extract_github_refs(text: str) -> tuple[Optional[str], list[str]]:
    """Returns (username, [repo names linked in the text])."""
    username, repos = None, []
    for match in _URL.finditer(text or ""):
        user, repo = match.group(1), match.group(2)
        if user.lower() in _RESERVED:
            continue
        username = username or user
        if repo and user.lower() == username.lower():
            repo = re.sub(r"\.git$", "", repo).rstrip(".")
            if repo and repo not in repos:
                repos.append(repo)
    return username, repos


class GitHubClient:
    """Small cached GitHub REST client. ``session`` is injectable for tests."""

    def __init__(self, session=None, token: str | None = None, cache_dir: Path | None = None):
        self.session = session or requests.Session()
        self.token = config.GITHUB_TOKEN if token is None else token
        self.cache_dir = cache_dir
        self.warnings: list[str] = []
        self.rate_limited = False

    def _headers(self) -> dict:
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def get(self, path: str):
        url = path if path.startswith("http") else f"{API}{path}"
        cache_file = None
        if self.cache_dir is not None:
            cache_file = self.cache_dir / (hashlib.sha1(url.encode()).hexdigest() + ".json")
            if cache_file.exists():
                return json.loads(cache_file.read_text(encoding="utf-8"))
        if self.rate_limited:
            return None
        try:
            response = self.session.get(url, headers=self._headers(), timeout=15)
        except requests.RequestException as exc:
            self.warnings.append(f"network error on {url}: {exc}")
            return None
        if response.status_code in (403, 429) and "rate limit" in str(getattr(response, "text", "")).lower():
            self.rate_limited = True
            self.warnings.append("GitHub rate limit hit; evidence is partial. Set GITHUB_TOKEN.")
            return None
        if response.status_code != 200:
            if response.status_code != 404:
                self.warnings.append(f"HTTP {response.status_code} on {url}")
            return None
        data = response.json()
        if cache_file is not None:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(data), encoding="utf-8")
        return data


def _decode(content_b64: str) -> str:
    try:
        return base64.b64decode(content_b64).decode("utf-8", errors="ignore")
    except Exception:
        return ""


def _is_source_file(path: str, size: int) -> bool:
    parts = [p.lower() for p in PurePosixPath(path).parts]
    if any(p in EXCLUDED_PARTS for p in parts[:-1]):
        return False
    name = parts[-1]
    if name.endswith((".min.js", ".d.ts", ".config.js", ".config.ts")) or name.startswith(("test_", "setup.")):
        return False
    return PurePosixPath(path).suffix.lower() in SOURCE_EXTENSIONS and 0 < size <= MAX_FILE_BYTES


def rank_source_files(tree: list[dict]) -> list[str]:
    """Picks the files most likely to show the candidate's own logic."""
    candidates = [
        item["path"] for item in tree
        if item.get("type") == "blob" and _is_source_file(item.get("path", ""), item.get("size", 1))
    ]

    def score(path: str) -> tuple:
        stem = PurePosixPath(path).stem.lower()
        interesting = any(key in stem for key in INTERESTING_NAMES)
        return (not interesting, path.count("/"), len(path))

    return sorted(candidates, key=score)


def summarize_cadence(commits: list[CommitInfo]) -> CommitCadence:
    dates = []
    for c in commits:
        try:
            dates.append(datetime.fromisoformat(c.date.replace("Z", "+00:00")))
        except ValueError:
            continue
    if not dates:
        return CommitCadence(commits_sampled=len(commits))
    weeks = Counter(d.isocalendar()[:2] for d in dates)
    return CommitCadence(
        commits_sampled=len(commits),
        first_commit=min(dates).date().isoformat(),
        last_commit=max(dates).date().isoformat(),
        active_weeks=len(weeks),
        commits_per_active_week=round(len(dates) / len(weeks), 2),
    )


def _fetch_repo(client: GitHubClient, owner: str, repo: dict, mentioned: bool) -> RepoEvidence:
    name = repo["name"]
    branch = repo.get("default_branch") or "main"
    languages = client.get(f"/repos/{owner}/{name}/languages") or {}

    readme = client.get(f"/repos/{owner}/{name}/readme") or {}
    readme_text = _decode(readme.get("content", ""))[:1500] if isinstance(readme, dict) else ""

    tree = client.get(f"/repos/{owner}/{name}/git/trees/{branch}?recursive=1") or {}
    files: list[CodeFile] = []
    for path in rank_source_files(tree.get("tree", []) if isinstance(tree, dict) else []):
        if len(files) >= MAX_FILES_PER_REPO:
            break
        blob = client.get(f"/repos/{owner}/{name}/contents/{path}?ref={branch}") or {}
        content = _decode(blob.get("content", "")) if isinstance(blob, dict) else ""
        if path.endswith(".ipynb"):
            content = _notebook_code(content)
        if content.strip():
            files.append(CodeFile(path=path, content=content[:MAX_FILE_CHARS],
                                  language=PurePosixPath(path).suffix.lstrip(".")))

    raw_commits = client.get(f"/repos/{owner}/{name}/commits?per_page={COMMITS_PER_REPO}") or []
    commits = [
        CommitInfo(
            sha=c.get("sha", "")[:7],
            message=(c.get("commit", {}).get("message") or "").splitlines()[0][:160],
            date=(c.get("commit", {}).get("author") or {}).get("date", ""),
        )
        for c in raw_commits if isinstance(c, dict) and c.get("sha")
    ]

    return RepoEvidence(
        name=name,
        description=repo.get("description") or "",
        url=repo.get("html_url") or f"https://github.com/{owner}/{name}",
        languages=list(languages.keys()) if isinstance(languages, dict) else [],
        stars=repo.get("stargazers_count", 0),
        created_at=repo.get("created_at") or "",
        pushed_at=repo.get("pushed_at") or "",
        default_branch=branch,
        mentioned_in_resume=mentioned,
        readme_excerpt=readme_text,
        files=files,
        commits=commits,
        cadence=summarize_cadence(commits),
    )


def _notebook_code(raw: str) -> str:
    try:
        cells = json.loads(raw).get("cells", [])
    except (ValueError, AttributeError):
        return ""
    return "\n\n".join("".join(c.get("source", [])) for c in cells if c.get("cell_type") == "code")


def build_github_evidence(
    resume_text: str,
    github_url: str = "",
    client: GitHubClient | None = None,
    max_repos: int = MAX_REPOS,
) -> GitHubEvidence:
    client = client or GitHubClient(cache_dir=config.CACHE_DIR / "github")
    username, mentioned = extract_github_refs(f"{github_url}\n{resume_text}")
    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if not username:
        return GitHubEvidence(fetched_at=fetched_at, warnings=["No GitHub link found in the resume."])

    listed = client.get(f"/users/{username}/repos?per_page=100&sort=pushed&type=owner") or []
    repos = [r for r in listed if isinstance(r, dict) and not r.get("fork")]
    by_name = {r["name"].lower(): r for r in repos}

    selected: list[tuple[dict, bool]] = []
    for name in mentioned:
        repo = by_name.get(name.lower()) or client.get(f"/repos/{username}/{name}")
        if isinstance(repo, dict) and repo.get("name") and all(s[0]["name"] != repo["name"] for s in selected):
            selected.append((repo, True))
    for repo in sorted(repos, key=lambda r: r.get("pushed_at") or "", reverse=True):
        if len(selected) >= max_repos:
            break
        if all(s[0]["name"] != repo["name"] for s in selected):
            selected.append((repo, False))

    evidence = [_fetch_repo(client, username, repo, mentioned_flag) for repo, mentioned_flag in selected[:max_repos]]
    for name in mentioned:
        if name.lower() not in {r.name.lower() for r in evidence}:
            client.warnings.append(f"Resume links repo {name!r} but it was not found or not fetched.")

    return GitHubEvidence(
        username=username,
        profile_url=f"https://github.com/{username}",
        fetched_at=fetched_at,
        authenticated=bool(client.token),
        warnings=client.warnings,
        repositories=evidence,
    )
