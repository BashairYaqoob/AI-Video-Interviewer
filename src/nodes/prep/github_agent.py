"""Node github_agent: GitHub REST -> repos, languages, commits, cadence, real source (output/prep/github.json)."""

from src.agents.github_agent import build_github_evidence
from src.nodes.prep._deps import get_github_client, get_store
from src.state import PrepState


def github_agent_node(state: PrepState, config) -> dict:
    github = build_github_evidence(state.resume_text, state.resume.github_url,
                                   client=get_github_client(config))
    get_store(config).save_model(state.interview_id, "github.json", github)
    return {"github": github}
