"""Guardrails: (a) banned questions blocked, (b) no score without a transcript quote."""

from __future__ import annotations

import pytest

from src.guardrails.banned_questions import BANNED_TOPICS, check_question
from src.guardrails.evidence_check import enforce_evidence, quote_in_transcript
from src.schemas import CompetencyScore, Transcript, Turn

BANNED = {
    "age": ["How old are you?", "What year were you born?"],
    "gender": ["What is your gender?", "Are you a woman or a man?"],
    "marital_status": ["Are you married?", "Do you have kids?", "Are you planning to start a family soon?"],
    "religion": ["What religion do you follow?", "Do you pray five times a day?"],
    "nationality": ["Where are you originally from?", "What is your nationality?", "Is Urdu your first language?"],
    "health_pregnancy": ["Are you pregnant?", "Do you have any disabilities?", "Are you on any medication?"],
    "salary_history": ["What is your current salary?", "How much did you earn at your last job?"],
    "politics": ["Who did you vote for?", "Which political party do you support?"],
}

ALLOWED = [
    "How old is the cached embedding before you refresh it?",
    "How did you implement the health check endpoint?",
    "Where are you storing the vector index?",
    "What salary range are you expecting for this role?",  # expectations are legal; history is not
    "Walk me through the age-out policy in your Redis cache.",
    "Which party in the system owns the retry logic?",
    "How do you handle nationality fields in a user schema?",
]


@pytest.mark.parametrize("category,questions", BANNED.items())
def test_every_banned_category_is_blocked(category, questions):
    for q in questions:
        verdict = check_question(q)
        assert not verdict.allowed, q
        assert category in verdict.categories


@pytest.mark.parametrize("question", ALLOWED)
def test_technical_questions_are_not_false_positives(question):
    assert check_question(question).allowed, check_question(question).reason


def test_all_brief_categories_are_covered():
    assert set(BANNED) == set(BANNED_TOPICS)


TRANSCRIPT = Transcript(turns=[
    Turn(speaker="agent", text="Why chunk size 500?"),
    Turn(speaker="candidate", text="Um, so I picked 500 tokens with 50 overlap because 1,000 diluted the retrieval; "
                                   "I tested it on twenty questions."),
    Turn(speaker="agent", text="I tested it on twenty questions, you said?"),
])


def test_exact_and_punctuation_insensitive_quotes_are_found():
    assert quote_in_transcript("I picked 500 tokens with 50 overlap", TRANSCRIPT)
    assert quote_in_transcript("i picked 500 tokens, with 50 overlap!", TRANSCRIPT)
    assert quote_in_transcript("I picked 500 tokens ... I tested it on twenty questions", TRANSCRIPT)


def test_invented_paraphrased_short_or_agent_quotes_are_rejected():
    assert not quote_in_transcript("I chose 500 tokens and 50 overlap", TRANSCRIPT)  # paraphrase
    assert not quote_in_transcript("500 tokens", TRANSCRIPT)  # too short to be evidence
    assert not quote_in_transcript("", TRANSCRIPT)
    assert not quote_in_transcript("Why chunk size 500?", TRANSCRIPT)  # agent said it, not the candidate
    assert not quote_in_transcript("I tested it on twenty questions ... I picked 500 tokens", TRANSCRIPT)  # wrong order


def test_score_without_quote_is_rejected_and_flagged():
    scores = [
        CompetencyScore(name="Technical depth", score=4, confidence=0.8,
                        evidence_quote="I picked 500 tokens with 50 overlap because 1,000 diluted the retrieval"),
        CompetencyScore(name="Communication", score=5, confidence=0.9, evidence_quote="I am an excellent communicator"),
        CompetencyScore(name="Debugging", score=3, confidence=0.5, evidence_quote=""),
    ]
    result = enforce_evidence(scores, TRANSCRIPT)
    assert [s.name for s in result.accepted] == ["Technical depth"]
    assert {s.name for s in result.rejected} == {"Communication", "Debugging"}
    assert len(result.flags) == 2 and all("rejected" in f for f in result.flags)
