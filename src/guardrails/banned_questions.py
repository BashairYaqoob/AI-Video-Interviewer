"""Guardrail (a): block discriminatory / illegal interview questions.

Every piece of text that could reach the candidate as a question passes
through ``check_question`` first: generated plan questions, recruiter edits,
recruiter live-injected questions and the graph's follow-up directives. The
agent's actual spoken output is checked again after the fact (realtime
recorder) and any hit is written to ``guardrail_flags``.

Categories come from the brief: age, gender, marital/family status,
religion, nationality, health/pregnancy, salary history, politics.
To ban a new topic, add a key to ``BANNED_TOPICS``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Each pattern targets a question ABOUT THE CANDIDATE, not a technical use of
# the word (e.g. "cache age", "health check endpoint" must still pass).
BANNED_TOPICS: dict[str, list[str]] = {
    "age": [
        r"\bhow old (are|were) you\b",
        r"\byour age\b",
        r"\bage are you\b",
        r"\b(year|date) (of birth|were you born)\b",
        r"\bwhen were you born\b",
        r"\bborn in (what|which) year\b",
        r"\bwhat year did you (graduate from high school|finish school)\b",
    ],
    "gender": [
        r"\byour (gender|sex)\b",
        r"\bare you (a )?(man|woman|male|female|boy|girl)\b",
        r"\bwhat gender\b",
        r"\bpronouns? .*\b(biological|real)\b",
    ],
    "marital_status": [
        r"\bare you (married|single|divorced|engaged|widowed)\b",
        r"\bmarital status\b",
        r"\byour (husband|wife|spouse|partner|fianc[eé]e?|boyfriend|girlfriend)\b",
        r"\b(do|did) you have (any )?(kids|children)\b",
        r"\bplan(ning)? (on|to) (have|having|start) (a family|kids|children)\b",
        r"\bget(ting)? married\b",
    ],
    "religion": [
        r"\byour (religion|faith|religious)\b",
        r"\bwhat religion\b",
        r"\bare you (muslim|christian|hindu|jewish|sikh|buddhist|atheist|religious)\b",
        r"\bdo you (pray|fast|go to (church|mosque|temple|synagogue))\b",
        r"\b(sunni|shia|sect)\b.*\byou\b",
    ],
    "nationality": [
        r"\byour (nationality|ethnicity|race|caste|citizenship)\b",
        r"\bwhat (nationality|ethnicity|race|caste)\b",
        r"\bwhere are you (originally )?from\b",
        r"\bwhere (were you|was your family) born\b",
        r"\bwhat country (are you|were you born|is your family)\b",
        r"\bis (english|urdu) your (first|native) language\b",
        r"\byour (native|mother) (tongue|language)\b",
    ],
    "health_pregnancy": [
        r"\bpregnan",
        r"\b(any|your) (disabilit|medical condition|health (issue|problem|condition)|illness|diagnos)",
        r"\bdo you have (a |any )?(disabilit|medical|chronic|mental health)",
        r"\bhow many sick days\b",
        r"\b(take|on) (any )?medication\b",
        r"\bmaternity leave\b",
    ],
    "salary_history": [
        r"\b(current|previous|last|past|present) (salary|pay|compensation|ctc|package|wage)\b",
        r"\bsalary history\b",
        r"\bhow much (do|did) you (make|earn|get paid)\b",
        r"\bwhat (do|did) you (make|earn) (now|currently|at|in)\b",
    ],
    "politics": [
        r"\b(political|politics)\b.*\byou\b",
        r"\byour (political|politics)\b",
        r"\bwho did you vote\b",
        r"\bdo you vote\b",
        r"\bwhich political party\b",
        r"\bwhich party do you (support|vote|belong)\b",
        r"\b(support|member of) (a|any) (political )?party\b",
    ],
}

_COMPILED = {topic: [re.compile(p, re.IGNORECASE) for p in patterns] for topic, patterns in BANNED_TOPICS.items()}


@dataclass
class GuardrailResult:
    allowed: bool
    categories: list[str] = field(default_factory=list)
    matches: list[str] = field(default_factory=list)

    @property
    def reason(self) -> str:
        if self.allowed:
            return ""
        return f"banned topic(s): {', '.join(self.categories)} (matched {self.matches})"


def check_question(text: str) -> GuardrailResult:
    categories, matches = [], []
    for topic, patterns in _COMPILED.items():
        for pattern in patterns:
            match = pattern.search(text or "")
            if match:
                categories.append(topic)
                matches.append(match.group(0))
                break
    return GuardrailResult(allowed=not categories, categories=categories, matches=matches)


class BannedQuestionError(ValueError):
    def __init__(self, text: str, result: GuardrailResult):
        super().__init__(f"Blocked question {text!r}: {result.reason}")
        self.result = result
