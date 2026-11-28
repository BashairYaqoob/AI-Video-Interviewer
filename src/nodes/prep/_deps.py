"""Dependency lookup for prep nodes.

LLM client, GitHub client and artifact store are passed through LangGraph's
``config["configurable"]`` (never stored in state, so they are not
checkpointed). Tests pass fakes the same way.
"""

from __future__ import annotations

from src.agents.github_agent import GitHubClient
from src.llm import StructuredLLM, default_llm
from src.storage import InterviewStore


def configurable(config) -> dict:
    return (config or {}).get("configurable", {})


def get_llm(config) -> StructuredLLM:
    return configurable(config).get("llm") or default_llm()


def get_store(config) -> InterviewStore:
    return configurable(config).get("store") or InterviewStore()


def get_github_client(config) -> GitHubClient | None:
    return configurable(config).get("github_client")
