"""Thin wrapper around Gemini structured output.

Every LLM call in the project goes through ``StructuredLLM.generate`` so
that (a) prompts are always loaded from ``prompts/`` files, (b) transient
429/503 errors are retried with backoff, and (c) tests can inject a fake
implementation without touching the network.
"""

from __future__ import annotations

import logging
import time
from typing import Protocol, Type, TypeVar

import httpx
from pydantic import BaseModel

from src import config

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

RETRYABLE_STATUS = {429, 500, 503, 504}


def load_prompt(name: str) -> str:
    """Loads ``prompts/<name>.txt``. Names include the version, e.g. ``scorer_v2``."""
    path = config.PROMPTS_DIR / f"{name}.txt"
    return path.read_text(encoding="utf-8").strip()


class StructuredLLM(Protocol):
    def generate(self, prompt_name: str, context: str, schema: Type[T]) -> T: ...


class LLMUnavailable(RuntimeError):
    """Raised when the model cannot be reached after retries."""


class GeminiLLM:
    def __init__(self, model: str | None = None, max_attempts: int = 4, backoff_s: float = 3.0):
        if not config.GEMINI_API_KEY:
            raise LLMUnavailable("GEMINI_API_KEY (or GOOGLE_API_KEY) is not set in .env")
        from google import genai

        self._client = genai.Client(api_key=config.GEMINI_API_KEY)
        self.model = model or config.GEMINI_TEXT_MODEL
        self.max_attempts = max_attempts
        self.backoff_s = backoff_s

    def generate(self, prompt_name: str, context: str, schema: Type[T]) -> T:
        from google.genai import errors as genai_errors

        instructions = load_prompt(prompt_name)
        contents = f"{instructions}\n\n---\n{context}"
        last_exc: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                response = self._client.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config={
                        "response_mime_type": "application/json",
                        "response_schema": schema,
                        "temperature": 0.2,
                    },
                )
                if response.parsed is not None:
                    return response.parsed
                return schema.model_validate_json(response.text)
            except genai_errors.APIError as exc:
                last_exc = exc
                if getattr(exc, "code", None) not in RETRYABLE_STATUS:
                    raise LLMUnavailable(str(exc)) from exc
            except (TimeoutError, ValueError, ConnectionError, OSError, httpx.TransportError) as exc:
                # ValueError: bad JSON. TransportError: connection dropped / reset / timed out
                # before Google answered ("Server disconnected without sending a response").
                last_exc = exc
            wait = self.backoff_s * attempt
            logger.warning("%s attempt %d/%d failed (%s); retrying in %.1fs",
                           prompt_name, attempt, self.max_attempts, last_exc, wait)
            time.sleep(wait)
        raise LLMUnavailable(f"{prompt_name} failed after {self.max_attempts} attempts") from last_exc


def default_llm() -> StructuredLLM:
    return GeminiLLM()
