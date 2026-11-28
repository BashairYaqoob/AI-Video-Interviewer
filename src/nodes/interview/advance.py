"""Node advance: close the current topic, reset per-topic counters.

If the topic ended still shallow after the follow-up cap, the target difficulty
steps down one level so the next question gives the candidate a fair chance.
The next node is chosen by the conditional edge ``route_next`` in src/graph.py.
"""

from src import config
from src.state import InterviewState


def advance_node(state: InterviewState) -> dict:
    target = state.target_difficulty
    quality = state.last_assessment.quality if state.last_assessment else ""
    note = "advance"
    if quality in ("shallow", "bluff", "off_topic", "silence") and state.follow_up_count >= config.MAX_FOLLOW_UPS:
        levels = config.DIFFICULTIES
        target = levels[max(levels.index(target) - 1, 0)]
        note = f"advance after {config.MAX_FOLLOW_UPS} probes; difficulty -> {target}"
    return {"follow_up_count": 0, "recovery_count": 0, "target_difficulty": target,
            "decisions": state.decisions + [note]}
