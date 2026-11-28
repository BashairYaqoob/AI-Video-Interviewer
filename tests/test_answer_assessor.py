"""The deterministic answer assessor behind the follow-up / difficulty / bluff edges."""

from src.agents.answer_assessor import assess_answer, code_anchors
from tests.conftest import make_plan

CODE_Q = make_plan()[4]  # rag-notes/src/ingest.py, chunk_size=500


def test_nervous_but_correct_scores_like_calm_and_correct():
    calm = ("In ingest.py I split documents with a RecursiveCharacterTextSplitter, chunk_size 500 and overlap 50, "
            "because bigger chunks diluted retrieval; I measured recall on 20 questions.")
    nervous = ("Um, sorry, let me start again. So, uh, in ingest.py I split documents with a "
               "RecursiveCharacterTextSplitter, um, chunk_size 500 and overlap 50, because bigger chunks, sorry, "
               "diluted retrieval; I measured recall on 20 questions.")
    a, b = assess_answer(calm, CODE_Q), assess_answer(nervous, CODE_Q)
    assert a.quality == b.quality == "strong"
    assert abs(a.specificity - b.specificity) < 0.5


def test_fluent_answer_that_ignores_the_cited_code_is_a_bluff():
    text = ("Basically RAG is about embeddings and vector databases with LangChain, you retrieve context for the "
            "LLM and it reduces hallucination, which is the industry standard approach for production systems.")
    result = assess_answer(text, CODE_Q)
    assert result.quality == "bluff"
    assert "code" in result.missing


def test_shallow_answer_lists_what_to_probe():
    result = assess_answer("I just used the default settings.", CODE_Q)
    assert result.quality == "shallow"
    assert {"example", "numbers", "tradeoff"} <= set(result.missing)


def test_special_turns():
    assert assess_answer("", CODE_Q, event_kind="silence").quality == "silence"
    assert assess_answer("Sorry, could you repeat the question?", CODE_Q).quality == "repeat_request"
    assert assess_answer("No, that's all, thanks!", phase="candidate_qs").quality == "no_more_questions"
    assert assess_answer("How big is the team?", phase="candidate_qs").quality == "has_question"
    assert assess_answer("I watched cricket with my cousins at home all weekend long, it was lovely weather.",
                         CODE_Q).quality == "off_topic"


def test_honest_gap_admission_is_not_punished_as_shallow():
    text = ("I haven't used rerankers in production, honestly. I know BM25 plus embeddings is a common hybrid, "
            "because keyword matching catches exact terms, but I have not measured it myself.")
    assert assess_answer(text, make_plan()[2]).quality in ("adequate", "strong")


def test_code_anchors_come_from_path_and_snippet():
    anchors = code_anchors(CODE_Q)
    assert "ingest" in anchors and "chunk_size" in anchors
