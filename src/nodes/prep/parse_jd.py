"""Node parse_jd: JD file -> competencies, must-haves, seniority (output/prep/jd.json)."""

from src.agents.jd_parser import parse_jd
from src.documents import parse_document
from src.nodes.prep._deps import get_llm, get_store
from src.state import PrepState


def parse_jd_node(state: PrepState, config) -> dict:
    document = parse_document(state.jd_path, doc_type="job_description")
    jd = parse_jd(document.text, llm=get_llm(config))
    store = get_store(config)
    store.save_model(state.interview_id, "jd.json", jd)
    store.update_meta(state.interview_id, role=jd.title)  # so the plan under review shows its role
    return {"jd": jd}
