"""Node verify_claim: possible bluff -> "walk me through that commit/file". Once per topic.

Triggered when the answer is fluent but never touches the cited code, or the
candidate claims a project that is in neither their resume nor their GitHub.
Shares the follow-up cap, so a topic can never loop.
"""

from src.nodes.interview._common import agent_turn, guarded_directive
from src.state import Directive, InterviewState


def verify_claim_node(state: InterviewState) -> dict:
    question = state.current_question
    signals = state.last_assessment.signals if state.last_assessment else []
    unknown = next((s for s in signals if s.startswith("claims project")), "")
    if unknown:
        name = unknown.split("'")[1]
        probe = (f"You mentioned {name}. I couldn't find that on your resume or public GitHub. "
                 "Where does that code live, and which part did you write?")
    elif question is not None and question.source == "github":
        ref = question.source_reference
        snippet = question.cited_snippet.strip().splitlines()[0][:80] if question.cited_snippet else ""
        probe = (f"Let's get concrete. In {ref}, walk me through this line: {snippet}. What does it do and why did you write it that way?"
                 if snippet else f"Let's get concrete. Walk me through {ref} line by line: what does it do?")
    else:
        probe = "Let's get concrete. Walk me through exactly how you implemented that, step by step."
    instruction = (
        "The answer sounded confident but did not reference anything verifiable. Stay neutral and polite "
        "(never accuse). Ask them to walk you through the specific code. Keep every name exactly as written. "
        f"Wording: \"{probe}\""
    )
    directive, flags = guarded_directive(state, Directive(
        node="verify_claim", kind="verify", question_text=probe, say=probe, instruction=instruction,
        question_id=question.id if question else ""))
    topic = question.id if question else "?"
    update = {
        "follow_up_count": state.follow_up_count + 1,
        "verified_topics": state.verified_topics + [topic],
        "guardrail_flags": state.guardrail_flags + flags,
        "directive": directive,
        "decisions": state.decisions + [f"verify_claim on {topic}: {unknown or 'no code reference'}"],
    }
    if directive is not None:
        update["turns"] = state.turns + [agent_turn(state, "verify_claim", probe, topic)]
    return update
