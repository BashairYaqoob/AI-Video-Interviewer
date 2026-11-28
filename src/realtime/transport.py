"""Web server: LiveKit tokens, recruiter API and the two web pages.

    uvicorn src.realtime.transport:app --port 8000

Pages
  /            candidate call page (web/index.html)  ?interview=<id>
  /recruiter   recruiter console (web/recruiter.html): upload JD + resume, review the
               plan (approve / edit / reject), monitor a live call silently, read scorecards

LiveKit secrets never leave this server. Candidate tokens are only issued for
interviews whose plan a human approved; each token dispatches the
``ai-interviewer`` agent into a fresh room ``fr-<interview_id>--<suffix>``.
"""

from __future__ import annotations

import json
import logging
import secrets
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from langgraph.types import Command
from pydantic import BaseModel

from src import config
from src.agents.finalize_interview import score_interview
from src.checkpointing import sqlite_saver
from src.documents import SUPPORTED_EXTENSIONS
from src.graph import build_prep_graph
from src.realtime.avatar import avatar_config
from src.state import PrepState
from src.storage import InterviewStore

logger = logging.getLogger(__name__)

WEB_DIR = config.ROOT_DIR / "web"
ARTIFACTS = {"jd.json", "resume.json", "github.json", "gap_analysis.json", "question_plan.json",
             "transcript.json", "scorecard.json", "report.pdf"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024

app = FastAPI(title="FirstRound")
store = InterviewStore()
_executor = ThreadPoolExecutor(max_workers=2)
_graph_lock = threading.Lock()  # one SQLite writer for the prep graph
PREP_DEPS: dict = {}  # extra configurable deps (tests inject a fake LLM / GitHub client here)


# --------------------------------------------------------------------------
# prep graph helpers
# --------------------------------------------------------------------------


def _prep_cfg(interview_id: str) -> dict:
    return {"configurable": {"thread_id": f"prep-{interview_id}", "store": store, **PREP_DEPS}}


def _run_prep(interview_id: str, payload) -> None:
    try:
        with _graph_lock, sqlite_saver() as saver:
            build_prep_graph(saver).invoke(payload, _prep_cfg(interview_id))
    except Exception as exc:  # surfaced in the recruiter UI
        logger.exception("prep failed for %s", interview_id)
        store.update_meta(interview_id, status="failed", error=f"{type(exc).__name__}: {exc}")


def _review_payload(interview_id: str) -> Optional[dict]:
    with _graph_lock, sqlite_saver() as saver:
        snapshot = build_prep_graph(saver).get_state(_prep_cfg(interview_id))
    if snapshot.next == ("recruiter_review",) and snapshot.tasks and snapshot.tasks[0].interrupts:
        return snapshot.tasks[0].interrupts[0].value
    return None


def _require(interview_id: str) -> dict:
    if not store.exists(interview_id):
        raise HTTPException(404, f"unknown interview {interview_id!r}")
    return store.meta(interview_id)


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------


@app.get("/api/config")
def get_config() -> dict:
    return {"avatar": avatar_config(), "livekit_configured": bool(config.LIVEKIT_URL and config.LIVEKIT_API_KEY),
            "gemini_configured": bool(config.GEMINI_API_KEY), "time_budget_s": config.TIME_BUDGET_S}


@app.get("/api/interviews")
def list_interviews() -> list[dict]:
    return store.list_interviews()


async def _save_upload(upload: UploadFile, folder: Path, stem: str) -> Path:
    ext = Path(upload.filename or "").suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise HTTPException(400, f"{upload.filename}: use one of {', '.join(SUPPORTED_EXTENSIONS)}")
    data = await upload.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"{upload.filename} is larger than 10 MB")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{stem}{ext}"
    path.write_bytes(data)
    return path


@app.post("/api/interviews")
async def create_interview(resume: UploadFile = File(...), jd: Optional[UploadFile] = File(None),
                           jd_text: str = Form("")) -> dict:
    interview_id = store.new_interview_id(Path(resume.filename or "candidate").stem)
    inputs = store.interview_dir(interview_id) / "inputs"
    resume_path = await _save_upload(resume, inputs, "resume")
    if jd is not None and jd.filename:
        jd_path = await _save_upload(jd, inputs, "jd")
    elif jd_text.strip():
        inputs.mkdir(parents=True, exist_ok=True)
        jd_path = inputs / "jd.txt"
        jd_path.write_text(jd_text, encoding="utf-8")
    else:
        default = next((config.INPUTS_DIR / f"jd{e}" for e in SUPPORTED_EXTENSIONS if (config.INPUTS_DIR / f"jd{e}").exists()), None)
        if default is None:
            raise HTTPException(400, "Provide a JD file or JD text")
        jd_path = inputs / f"jd{default.suffix}"
        shutil.copy(default, jd_path)
    store.create(interview_id, jd_file=jd_path.name, resume_file=resume.filename)
    state = PrepState(interview_id=interview_id, jd_path=str(jd_path), resume_path=str(resume_path))
    _executor.submit(_run_prep, interview_id, state.model_dump())
    return {"interview_id": interview_id}


@app.get("/api/interviews/{interview_id}")
def get_interview(interview_id: str) -> dict:
    meta = _require(interview_id)
    review = _review_payload(interview_id) if meta.get("status") in ("prepping", "awaiting_review") else None
    meta = store.meta(interview_id)  # re-read: _review_payload may have waited for a running prep step
    plan_path = store.artifact_path(interview_id, "question_plan.json")
    plan = json.loads(plan_path.read_text(encoding="utf-8")) if plan_path.exists() else None
    present = [name for name in ARTIFACTS if store.artifact_path(interview_id, name).exists()]
    return {"meta": meta, "review": review, "plan": plan, "artifacts": sorted(present)}


@app.get("/api/interviews/{interview_id}/public")
def public_info(interview_id: str) -> dict:
    """What the CANDIDATE page may see: no plan, no questions, no scores."""
    meta = _require(interview_id)
    plan_path = store.artifact_path(interview_id, "question_plan.json")
    approved = plan_path.exists() and json.loads(plan_path.read_text(encoding="utf-8")).get("approved_by_human")
    return {"candidate_name": meta.get("candidate_name"), "role": meta.get("role"), "ready": bool(approved),
            "finished": meta.get("status") in ("completed", "scored")}


class ReviewDecision(BaseModel):
    action: str
    note: str = ""
    questions: Optional[list[dict]] = None
    reviewer: str = "recruiter"


@app.post("/api/interviews/{interview_id}/review")
def review(interview_id: str, decision: ReviewDecision) -> dict:
    _require(interview_id)
    if _review_payload(interview_id) is None:
        raise HTTPException(409, "this interview is not waiting for review")
    if decision.action not in ("approve", "edit", "reject"):
        raise HTTPException(400, "action must be approve, edit or reject")
    payload = decision.model_dump(exclude_none=True)
    if decision.action == "reject":
        _executor.submit(_run_prep, interview_id, Command(resume=payload))  # regenerating takes a while
    else:
        _run_prep(interview_id, Command(resume=payload))
    return get_interview(interview_id)


@app.get("/api/interviews/{interview_id}/artifacts/{name}")
def artifact(interview_id: str, name: str):
    _require(interview_id)
    if name not in ARTIFACTS:
        raise HTTPException(404, "unknown artifact")
    path = store.artifact_path(interview_id, name)
    if not path.exists():
        raise HTTPException(404, f"{name} does not exist yet")
    if name.endswith(".pdf"):
        return FileResponse(path, media_type="application/pdf", filename=f"{interview_id}-report.pdf")
    return JSONResponse(json.loads(path.read_text(encoding="utf-8")))


@app.post("/api/interviews/{interview_id}/score")
def rescore(interview_id: str, scorer: str = "llm") -> dict:
    _require(interview_id)
    try:
        card = score_interview(interview_id, store, scorer="baseline" if scorer == "baseline" else "llm")
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return card.model_dump()


# --------------------------------------------------------------------------
# LiveKit tokens
# --------------------------------------------------------------------------


def _livekit_token(identity: str, name: str, room: str, *, hidden: bool = False, dispatch: Optional[dict] = None) -> str:
    from livekit import api

    if not (config.LIVEKIT_URL and config.LIVEKIT_API_KEY and config.LIVEKIT_API_SECRET):
        raise HTTPException(503, "LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET missing in .env")
    grants = api.VideoGrants(room_join=True, room=room, hidden=hidden, can_publish=not hidden,
                             can_publish_data=True, can_subscribe=True)
    token = (api.AccessToken(config.LIVEKIT_API_KEY, config.LIVEKIT_API_SECRET)
             .with_identity(identity).with_name(name).with_grants(grants))
    if dispatch is not None:
        token = token.with_room_config(api.RoomConfiguration(agents=[
            api.RoomAgentDispatch(agent_name=config.AGENT_NAME, metadata=json.dumps(dispatch))]))
    return token.to_jwt()


@app.get("/api/token")
def candidate_token(interview_id: str) -> dict:
    meta = _require(interview_id)
    plan_path = store.artifact_path(interview_id, "question_plan.json")
    approved = plan_path.exists() and json.loads(plan_path.read_text(encoding="utf-8")).get("approved_by_human")
    if not approved:
        raise HTTPException(403, "The question plan for this interview has not been approved by a recruiter yet.")
    if meta.get("status") == "scored":
        raise HTTPException(409, "This interview has already been completed.")
    room = f"fr-{interview_id}--{secrets.token_hex(3)}"
    store.update_meta(interview_id, room=room)
    identity = f"candidate-{secrets.token_hex(3)}"
    token = _livekit_token(identity, meta.get("candidate_name") or "Candidate", room,
                           dispatch={"interview_id": interview_id})
    return {"token": token, "url": config.LIVEKIT_URL, "room": room, "identity": identity,
            "candidate_name": meta.get("candidate_name"), "role": meta.get("role")}


@app.get("/api/interviews/{interview_id}/monitor-token")
def monitor_token(interview_id: str) -> dict:
    """Recruiter live-join: a HIDDEN participant who can listen, watch and send data (inject / pause / end)."""
    meta = _require(interview_id)
    if not meta.get("room"):
        raise HTTPException(409, "no live call has started for this interview")
    token = _livekit_token(f"recruiter-{secrets.token_hex(3)}", "Recruiter", meta["room"], hidden=True)
    return {"token": token, "url": config.LIVEKIT_URL, "room": meta["room"]}


# --------------------------------------------------------------------------
# pages
# --------------------------------------------------------------------------


@app.get("/")
def candidate_page():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/recruiter")
def recruiter_page():
    return FileResponse(WEB_DIR / "recruiter.html")


app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
