"""Node parse_resume: resume PDF -> roles, claims, skills, links (output/prep/resume.json)."""

from src.agents.resume_parser import parse_resume
from src.documents import parse_document
from src.nodes.prep._deps import get_llm, get_store
from src.state import PrepState


def parse_resume_node(state: PrepState, config) -> dict:
    document = parse_document(state.resume_path, doc_type="resume")  # phones / IDs redacted here
    resume = parse_resume(document.text, llm=get_llm(config))
    store = get_store(config)
    store.save_model(state.interview_id, "resume.json", resume)
    store.update_meta(state.interview_id, candidate_name=resume.candidate_name)
    return {"resume": resume, "resume_text": document.text}
