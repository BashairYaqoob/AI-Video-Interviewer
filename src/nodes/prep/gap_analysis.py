"""Node gap_analysis: resume claim vs JD need vs GitHub evidence (output/prep/gap_analysis.json)."""

from src.agents.gap_analyzer import analyze_gap
from src.nodes.prep._deps import get_store
from src.state import PrepState


def gap_analysis_node(state: PrepState, config) -> dict:
    gap = analyze_gap(state.jd, state.resume, state.github)
    get_store(config).save_model(state.interview_id, "gap_analysis.json", gap)
    return {"gap": gap}
