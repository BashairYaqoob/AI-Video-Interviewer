"""Node recovery: silence, "can you repeat that?", or off-topic answer (max 2 per topic)."""

from src.nodes.interview._common import agent_turn, guarded_directive
from src.state import Directive, InterviewState


def recovery_node(state: InterviewState) -> dict:
    quality = state.last_assessment.quality if state.last_assessment else "silence"
    last_question = state.directive.question_text if state.directive else ""
    if quality == "repeat_request":
        text = last_question
        say = f"Sure. {last_question}"
        instruction = ("They asked you to repeat. Say 'Sure' and repeat the question more slowly and a bit more "
                       f"simply, keeping its meaning and any names: \"{last_question}\"")
    elif quality == "off_topic":
        text = last_question
        say = f"Let me bring us back to the question. {last_question}"
        instruction = ("Their answer drifted off topic. Briefly and kindly acknowledge it, then steer back to the "
                       f"question in simpler words: \"{last_question}\"")
    else:  # silence
        text = "Take your time. Would it help if I rephrase the question?"
        say = f"Take your time, there's no rush. Here's the question again. {last_question}"
        instruction = ("The candidate has been silent for a while. Gently check in: say there's no rush, and offer "
                       f"to rephrase. Then rephrase this question more simply: \"{last_question}\"")
    directive, flags = guarded_directive(state, Directive(
        node="recovery", kind="recovery", question_text=text, say=say, instruction=instruction,
        question_id=state.directive.question_id if state.directive else ""))
    update = {
        "recovery_count": state.recovery_count + 1,
        "guardrail_flags": state.guardrail_flags + flags,
        "decisions": state.decisions + [f"recovery ({quality}) {state.recovery_count + 1}/2"],
    }
    if directive is not None:
        # Keep the original question id/text on the directive so a second "repeat" repeats the real question.
        directive.question_text = last_question or text
        update["directive"] = directive
        update["turns"] = state.turns + [agent_turn(state, "recovery", text, directive.question_id)]
    return update
