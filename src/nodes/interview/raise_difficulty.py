"""Node raise_difficulty: a strong answer moves the target difficulty up one level."""

from src import config
from src.state import InterviewState


def raise_difficulty_node(state: InterviewState) -> dict:
    levels = config.DIFFICULTIES
    new = levels[min(levels.index(state.target_difficulty) + 1, len(levels) - 1)]
    return {"target_difficulty": new,
            "decisions": state.decisions + [f"strong answer -> difficulty {state.target_difficulty} -> {new}"]}
