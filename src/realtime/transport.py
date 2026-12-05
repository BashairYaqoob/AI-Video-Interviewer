"""Web server: LiveKit tokens, recruiter API and the two web pages.

    uvicorn src.realtime.transport:app --port 8000

Pages
  /                         landing page (web/index.html); /?interview=<id> redirects to the room
  /interview/<id>           candidate lobby -> call -> end screen (web/interview.html)
  /recruiter[/...]          recruiter app (web/recruiter.html): overview, new interview, plan
                            review (approve / edit / reject), candidate profile, silent live
                            monitor, scorecard with clickable evidence, transcript, comparison

LiveKit secrets never leave this server. Candidate tokens are only issued for
interviews whose plan a human approved; each token dispatches the
``ai-interviewer`` agent into a fresh room ``fr-<interview_id>--<suffix>``.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from langgraph.types import Command
from pydantic import BaseModel

from src import config
from src.agents.finalize_interview import score_interview
from src.checkpointing import sqlite_saver
from src.compare import compare_candidates
from src.documents import SUPPORTED_EXTENSIONS
from src.graph import build_interview_graph, build_prep_graph, interview_snapshot
from src.realtime.avatar import avatar_config
from src.realtime.driver import SECTIONS
from src.state import PrepState
from src.storage import InterviewStore

logger = logging.getLogger(__name__)

WEB_DIR = config.ROOT_DIR / "web"
ARTIFACTS = {"jd.json", "resume.json", "github.json", "gap_analysis.json", "question_plan.json",
             "transcript.json", "scorecard.json", "report.pdf"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024

VOICE_SAMPLE_TEXT = ("Hi, I'm Alex, your interviewer today. If you can hear me clearly, "
                     "you're all set. You can interrupt me at any time.")

app = FastAPI(title="FirstRound")
store = InterviewStore(os.environ.get("FIRSTROUND_OUTPUT_DIR") or None)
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
            "gemini_configured": bool(config.GEMINI_API_KEY), "deepgram_configured": bool(config.DEEPGRAM_API_KEY),
            "time_budget_s": config.TIME_BUDGET_S, "demo_video_url": os.environ.get("DEMO_VIDEO_URL", "").strip(),
            "sections": [label for _, label in SECTIONS]}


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


@app.get("/api/compare")
def compare(role: str = "") -> list[dict]:
    """Scored candidates side by side (same logic as the MCP tool compare_candidates)."""
    return compare_candidates(store, role or None)


@app.get("/api/interviews/{interview_id}/live")
def live_state(interview_id: str) -> dict:
    """RECRUITER ONLY: where the live interview is in the graph, read from its checkpoint.
    Routing decisions and guardrail flags never go to the candidate page."""
    _require(interview_id)
    try:
        with sqlite_saver() as saver:
            state, pending = interview_snapshot(build_interview_graph(saver), {"configurable": {"thread_id": f"interview-{interview_id}"}})
    except Exception as exc:  # checkpoint busy or missing: the monitor just retries
        logger.warning("live state for %s unavailable: %s", interview_id, exc)
        return {"available": False}
    if state is None:
        return {"available": False}
    q = state.current_question
    return {"available": True, "phase": state.phase, "pending": list(pending), "asked_ids": state.asked_ids,
            "current_question": {"id": q.id, "text": q.text, "source": q.source, "competency": q.competency} if q else None,
            "follow_up_count": state.follow_up_count, "target_difficulty": state.target_difficulty,
            "decisions": state.decisions, "guardrail_flags": state.guardrail_flags, "is_complete": state.is_complete}


class Feedback(BaseModel):
    rating: int
    comment: str = ""


@app.post("/api/interviews/{interview_id}/feedback")
def feedback(interview_id: str, body: Feedback) -> dict:
    """Candidate's optional 1-5 rating of the interview experience, stored in meta.json."""
    _require(interview_id)
    if not 1 <= body.rating <= 5:
        raise HTTPException(400, "rating must be 1-5")
    store.update_meta(interview_id, candidate_feedback={"rating": body.rating, "comment": body.comment.strip()[:500]})
    return {"ok": True}


@app.get("/api/voice-sample")
def voice_sample():
    """A short clip in the interviewer's voice for the lobby's speaker test. Cached after the first call."""
    if not config.DEEPGRAM_API_KEY:
        raise HTTPException(503, "No DEEPGRAM_API_KEY: the lobby plays a test tone instead")
    cache = config.CACHE_DIR / f"voice-sample-{config.TTS_VOICE}.mp3"
    if not cache.exists():
        import httpx

        res = httpx.post("https://api.deepgram.com/v1/speak", params={"model": config.TTS_VOICE, "encoding": "mp3"},
                         headers={"Authorization": f"Token {config.DEEPGRAM_API_KEY}"},
                         json={"text": VOICE_SAMPLE_TEXT}, timeout=20)
        if res.status_code != 200:
            raise HTTPException(502, f"Deepgram TTS failed ({res.status_code})")
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(res.content)
    return FileResponse(cache, media_type="audio/mpeg")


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
def landing_page(interview: str = ""):
    if interview and store.exists(interview):  # links sent before the redesign: /?interview=<id>
        return RedirectResponse(f"/interview/{interview}", status_code=307)
    return FileResponse(WEB_DIR / "index.html")


@app.get("/interview/{interview_id}")
def candidate_page(interview_id: str):
    return FileResponse(WEB_DIR / "interview.html")


@app.get("/recruiter")
@app.get("/recruiter/{path:path}")
def recruiter_page(path: str = ""):
    return FileResponse(WEB_DIR / "recruiter.html")


@app.get("/favicon.ico")
@app.get("/favicon.svg")
def favicon():
    return FileResponse(WEB_DIR / "favicon.svg", media_type="image/svg+xml")


app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
