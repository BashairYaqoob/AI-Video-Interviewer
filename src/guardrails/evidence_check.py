"""Guardrail (b): no score without a quote from the transcript.

A competency score is only accepted if its ``evidence_quote`` appears in
something the CANDIDATE actually said. Matching ignores case, punctuation
and whitespace (speech-to-text punctuation is unreliable) and accepts a
quote stitched from fragments joined by "..." as long as every fragment is
found in one candidate turn, in order. Quotes shorter than
``MIN_QUOTE_WORDS`` words are rejected: "yes" is not evidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.schemas import CompetencyScore, Transcript

MIN_QUOTE_WORDS = 4


def _norm(text: str) -> str:
    text = text.lower().replace("’", "'")
    text = re.sub(r"[^a-z0-9'\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def quote_in_transcript(quote: str, transcript: Transcript) -> bool:
    fragments = [_norm(f) for f in re.split(r"\.\.\.|…", quote or "") if _norm(f)]
    if not fragments or sum(len(f.split()) for f in fragments) < MIN_QUOTE_WORDS:
        return False
    for turn in transcript.turns:
        if turn.speaker != "candidate":
            continue
        said = f" {_norm(turn.text)} "
        position = 0
        for fragment in fragments:
            found = said.find(f" {fragment} ", position)
            if found < 0:
                break
            position = found + len(fragment)
        else:
            return True
    return False


@dataclass
class EvidenceCheckResult:
    accepted: list[CompetencyScore]
    rejected: list[CompetencyScore]
    flags: list[str]


def enforce_evidence(scores: list[CompetencyScore], transcript: Transcript) -> EvidenceCheckResult:
    accepted, rejected, flags = [], [], []
    for score in scores:
        if quote_in_transcript(score.evidence_quote, transcript):
            accepted.append(score)
        else:
            rejected.append(score)
            flags.append(
                f"evidence_check: rejected score {score.score} for '{score.name}': "
                f"quote not found in candidate turns ({score.evidence_quote[:80]!r})"
            )
    return EvidenceCheckResult(accepted, rejected, flags)
