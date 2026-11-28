"""GitHub agent: link extraction, file ranking, commits/cadence, offline fake API."""

from src.agents.github_agent import build_github_evidence, extract_github_refs, rank_source_files, summarize_cadence
from src.schemas import CommitInfo
from tests.fakes import FakeGitHubClient


def test_extracts_username_and_linked_repos():
    text = ("GitHub: https://github.com/BashairYaqoob\nhttps://github.com/BashairYaqoob/Whatsapp-Langchain-Bot\n"
            "see github.com/apps/claude and https://github.com/BashairYaqoob/AI.git")
    user, repos = extract_github_refs(text)
    assert user == "BashairYaqoob"
    assert repos == ["Whatsapp-Langchain-Bot", "AI"]


def test_rank_prefers_entry_points_and_skips_tests_and_vendored_code():
    tree = [{"path": p, "type": "blob", "size": 500} for p in
            ["utils/helpers.py", "tests/test_app.py", "node_modules/x/index.js", "app.py", "src/graph.py", "dist/app.min.js"]]
    ranked = rank_source_files(tree)
    assert ranked[:2] == ["app.py", "src/graph.py"]
    assert "tests/test_app.py" not in ranked and "node_modules/x/index.js" not in ranked


def test_commit_cadence():
    commits = [CommitInfo(sha=f"{i}", message="m", date=d) for i, d in enumerate(
        ["2026-03-02T10:00:00Z", "2026-03-03T10:00:00Z", "2026-03-20T10:00:00Z"])]
    cadence = summarize_cadence(commits)
    assert cadence.active_weeks == 2 and cadence.commits_per_active_week == 1.5
    assert cadence.first_commit == "2026-03-02" and cadence.last_commit == "2026-03-20"


def test_build_evidence_with_fake_api():
    client = FakeGitHubClient()
    evidence = build_github_evidence("GitHub: https://github.com/example-candidate", client=client)
    assert [r.name for r in evidence.repositories] == ["rag-chatbot"]  # fork excluded
    repo = evidence.repositories[0]
    assert repo.languages == ["Python"]
    assert [f.path for f in repo.files] == ["app/retriever.py"]
    assert 'search_kwargs={"k": 4}' in repo.files[0].content
    assert repo.commits[0].sha == "abc1234" and repo.commits[0].message == "Use k=4 retrieval"
    assert repo.cadence.commits_sampled == 2


def test_no_github_link_is_reported_not_crashed():
    evidence = build_github_evidence("A resume with no links", client=FakeGitHubClient())
    assert evidence.repositories == [] and evidence.warnings
