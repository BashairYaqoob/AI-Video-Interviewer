"""Node listen: the graph PAUSES here (interrupt) until the candidate's turn arrives.

Resumed by the realtime layer with a CandidateEvent:
  answer   - final transcript of the candidate's turn
  silence  - SILENCE_TIMEOUT_S passed with no speech (recovery path)
  end      - recruiter ended the call (live-join)
Also carries ``interrupted_agent`` (barge-in happened during the previous agent
turn) and any questions a live-joined recruiter injected.
"""

from langgraph.types import interrupt

from src.guardrails.banned_questions import check_question
from src.schemas import Turn
from src.state import CandidateEvent, InterviewState


def listen_node(state: InterviewState) -> dict:
    payload = interrupt({
        "awaiting": "candidate_turn",
        "node": state.directive.node if state.directive else state.phase,
        "question_id": state.directive.question_id if state.directive else "",
    })
    event = CandidateEvent.model_validate(payload if isinstance(payload, dict) else {"text": str(payload)})

    turns = list(state.turns)
    if event.interrupted_agent:
        for i in range(len(turns) - 1, -1, -1):
            if turns[i].speaker == "agent":
                turns[i] = turns[i].model_copy(update={"interrupted": True})
                break
    if event.kind == "answer" and event.text.strip():
        turns.append(Turn(speaker="candidate", text=event.text.strip(), timestamp_ms=event.timestamp_ms,
                          node=state.directive.node if state.directive else state.phase,
                          question_id=state.directive.question_id if state.directive else ""))

    queue, flags = list(state.injected_queue), list(state.guardrail_flags)
    for question in event.injected_questions:
        verdict = check_question(question)
        if verdict.allowed:
            queue.append(question.strip())
        else:
            flags.append(f"banned_questions: blocked recruiter-injected question: {verdict.reason}")

    return {
        "turns": turns,
        "last_answer": event.text.strip() if event.kind == "answer" else f"[{event.kind}]",
        "now_ms": max(state.now_ms, event.timestamp_ms),
        "injected_queue": queue,
        "guardrail_flags": flags,
        "last_assessment": None,
        "last_event_kind": event.kind,
    }
