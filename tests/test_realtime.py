"""Realtime layer without a call: driver turn loop, barge-in flag, silence, latency, transcript, web API."""

from __future__ import annotations

import asyncio
import io
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.checkpointing import memory_saver
from src.graph import build_interview_graph
from src.realtime.barge_in import TurnTracker
from src.realtime.driver import InterviewDriver, render_instructions
from src.realtime.transcript_recorder import TranscriptRecorder
from src.storage import InterviewStore
from tests.fakes import FakeGitHubClient, FakeLLM, grounded_planner_output

FIXTURES = Path(__file__).parent / "fixtures"


def make_driver(interview_state, tmp_path):
    store = InterviewStore(tmp_path)
    store.create(interview_state.interview_id)
    spoken, cues = [], []

    async def speak(instructions, directive):
        spoken.append((directive.kind, directive.question_text, instructions, directive.say))

    async def cue(kind):
        cues.append(kind)

    tracker = TurnTracker()
    recorder = TranscriptRecorder(store, interview_state.interview_id, "Ayesha Khan", "Junior AI Engineer")
    driver = InterviewDriver(build_interview_graph(memory_saver()), "t1", tracker, recorder, speak, cue)
    return driver, spoken, cues, tracker, recorder


def test_driver_runs_turns_and_never_double_advances(interview_state, tmp_path):
    async def go():
        driver, spoken, cues, tracker, _ = make_driver(interview_state, tmp_path)
        assert await driver.start(interview_state) == "fresh"
        assert spoken[0][0] == "greet" and cues[0] == "greet"
        # two transcripts racing for the same turn: exactly one advances the graph
        await asyncio.gather(driver.handle_candidate_turn("Yes, ready."), driver.handle_candidate_turn("Yes, ready."))
        state, _ = await driver.state()
        assert len([t for t in state.turns if t.speaker == "candidate"]) == 1
        assert spoken[-1][0] == "question" and "acknowledge" in cues
    asyncio.run(go())


def test_silence_only_fires_when_waiting_and_nobody_talks(interview_state, tmp_path):
    async def go():
        driver, spoken, _, tracker, _ = make_driver(interview_state, tmp_path)
        await driver.start(interview_state)
        await driver.handle_candidate_turn("Yes")
        tracker.agent_speaking = True
        await driver.handle_silence()
        assert spoken[-1][0] == "question"  # ignored: the agent was still talking
        tracker.agent_speaking = False
        await driver.handle_silence()
        assert spoken[-1][0] == "recovery"
    asyncio.run(go())


def test_barge_in_flag_reaches_the_graph(interview_state, tmp_path):
    async def go():
        driver, _, _, tracker, _ = make_driver(interview_state, tmp_path)
        await driver.start(interview_state)
        tracker.on_agent_message(interrupted=True)
        await driver.handle_candidate_turn("Sorry to cut in, yes I'm ready")
        state, _ = await driver.state()
        assert state.turns[0].interrupted is True
        assert tracker.pending_interrupt is False
    asyncio.run(go())


def test_reconnect_resumes_with_welcome_back(interview_state, tmp_path):
    async def go():
        driver, spoken, _, _, _ = make_driver(interview_state, tmp_path)
        await driver.start(interview_state)
        await driver.handle_candidate_turn("Yes")
        graph = driver.graph
        spoken2 = []

        async def speak(instructions, directive):
            spoken2.append(instructions)

        again = InterviewDriver(graph, "t1", TurnTracker(), driver.recorder, speak)
        assert await again.start(interview_state) == "resumed"
        assert "reconnected" in spoken2[0] and driver.current.question_text in spoken2[0]
    asyncio.run(go())


def test_recruiter_injection_and_end(interview_state, tmp_path):
    async def go():
        driver, spoken, _, _, _ = make_driver(interview_state, tmp_path)
        await driver.start(interview_state)
        await driver.inject("How do you test prompts?")
        await driver.handle_candidate_turn("Yes")
        assert spoken[-1][:2] == ("recruiter_question", "How do you test prompts?")
        await driver.end()
        assert spoken[-1][0] == "wrap_up" and driver.complete
    asyncio.run(go())


def test_latency_is_measured_from_candidate_stop_to_agent_start():
    t0 = time.time()
    tracker = TurnTracker(started_at=t0)
    tracker.on_user_state("speaking", t0 + 1)
    tracker.on_user_state("listening", t0 + 5)
    tracker.on_user_message_metrics(t0 + 4.6)  # VAD-backdated true end of speech wins
    assert tracker.on_agent_state("speaking", t0 + 5.5) == 900
    summary = tracker.latency_summary()
    assert summary["p50_ms"] == 900 and summary["under_1200ms_pct"] == 100.0


def test_recorder_flushes_every_turn_and_flags_banned_agent_speech(tmp_path):
    store = InterviewStore(tmp_path)
    store.create("x")
    rec = TranscriptRecorder(store, "x", "A", "R")
    rec.add("agent", "So, are you married?", 100, "jd_fit")
    rec.add("candidate", "Pass.", 900, "jd_fit")
    saved = json.loads((tmp_path / "transcript.json").read_text())
    assert [t["speaker"] for t in saved["turns"]] == ["agent", "candidate"]
    assert any("marital_status" in f for f in saved["guardrail_flags"])
    assert RecorderReloads(store)


def RecorderReloads(store):
    again = TranscriptRecorder(store, "x", "A", "R")  # reconnect appends after the last turn
    again.add("agent", "Welcome back.", 0, "jd_fit")
    turns = again.transcript.turns
    return len(turns) == 3 and turns[-1].timestamp_ms > turns[-2].timestamp_ms


def test_render_instructions_keeps_exact_question():
    from src.state import Directive
    d = Directive(node="github_deepdive", kind="question", question_text="Why chunk_size=500 in ingest.py?",
                  instruction="Ask this.")
    text = render_instructions(d)
    assert '"Why chunk_size=500 in ingest.py?"' in text and "stop and listen" in text


def test_web_api_prep_review_and_token_gate(tmp_path, monkeypatch):
    from src.realtime import transport
    monkeypatch.setattr(transport, "store", InterviewStore(tmp_path))
    monkeypatch.setattr(transport.config, "CHECKPOINT_DB", tmp_path / "ck.sqlite")
    monkeypatch.setattr("src.checkpointing.config.CHECKPOINT_DB", tmp_path / "ck.sqlite")
    monkeypatch.setattr(transport, "PREP_DEPS", {"llm": FakeLLM([grounded_planner_output()]),
                                                 "github_client": FakeGitHubClient()})
    import src.checkpointing as ck
    original = ck.sqlite_saver
    monkeypatch.setattr(transport, "sqlite_saver", lambda: original(tmp_path / "ck.sqlite"))
    client = TestClient(transport.app)

    files = {"resume": ("cv.pdf", (FIXTURES / "sample_resume.pdf").read_bytes(), "application/pdf"),
             "jd": ("jd.txt", (FIXTURES / "sample_jd.txt").read_bytes(), "text/plain")}
    iid = client.post("/api/interviews", files=files).json()["interview_id"]
    for _ in range(50):
        body = client.get(f"/api/interviews/{iid}").json()
        if body["review"]:
            break
        time.sleep(0.1)
    assert body["meta"]["status"] == "awaiting_review", body["meta"]
    assert len(body["review"]["questions"]) == 12
    assert client.get(f"/api/token?interview_id={iid}").status_code == 403  # not approved yet
    approved = client.post(f"/api/interviews/{iid}/review", json={"action": "approve"}).json()
    assert approved["meta"]["status"] == "approved" and approved["plan"]["approved_by_human"]
    assert client.get(f"/api/interviews/{iid}/artifacts/question_plan.json").status_code == 200
    assert client.get(f"/api/interviews/{iid}/artifacts/../../.env").status_code == 404
    assert client.get("/api/interviews/nope").status_code == 404
    assert client.get("/").status_code == 200 and client.get("/recruiter").status_code == 200


# ---- regressions from the first real test call (2026-11-28) ----------------------------

def test_noise_and_punctuation_transcripts_never_answer_a_question(interview_state, tmp_path):
    from src.realtime.driver import clean_transcript
    assert clean_transcript("<noise>") == "" and clean_transcript(".") == "" and clean_transcript("う う う 。") == ""
    assert clean_transcript("<noise> Yes, I'm ready.") == "Yes, I'm ready."

    async def go():
        driver, spoken, _, _, _ = make_driver(interview_state, tmp_path)
        await driver.start(interview_state)
        await driver.handle_candidate_turn("<noise>")
        await driver.handle_candidate_turn(".")
        assert spoken[-1][0] == "greet"  # still waiting for a real answer
    asyncio.run(go())


def test_candidate_turn_is_recorded_against_the_question_it_answers(interview_state, tmp_path):
    async def go():
        driver, _, _, _, recorder = make_driver(interview_state, tmp_path)
        await driver.start(interview_state)
        await driver.handle_candidate_turn("Yes, ready.")
        first_q = driver.current.question_id
        await driver.handle_candidate_turn("I wrote the Baileys handler and the RAG chain myself.")
        cand = [t for t in recorder.transcript.turns if t.speaker == "candidate"]
        assert (cand[0].node, cand[0].question_id) == ("intro", "")
        assert cand[1].question_id == first_q  # not the NEXT question's id
    asyncio.run(go())


def test_latency_ignores_mid_answer_pauses_and_is_used_once():
    t0 = time.time()
    tracker = TurnTracker(started_at=t0)
    tracker.on_user_state("speaking", t0 + 1)
    tracker.on_user_state("listening", t0 + 3)   # short pause...
    tracker.on_user_state("speaking", t0 + 4)    # ...then keeps talking
    tracker.on_user_state("listening", t0 + 20)
    assert tracker.on_agent_state("speaking", t0 + 21) == 1000  # not 18 s
    assert tracker.take_latency() == 1000 and tracker.take_latency() is None
    tracker.on_agent_state("listening", t0 + 25)
    tracker.on_user_message_metrics(t0 + 19.5)  # late transcript after the agent already replied
    assert tracker.on_agent_state("speaking", t0 + 40) is None  # no bogus 20 s sample


# ---- redesign: candidate buttons, progress card, new web routes (2026-12-05) -----------------------


def test_progress_tells_the_candidate_the_section_but_never_the_plan(interview_state, tmp_path):
    async def go():
        driver, _, _, _, _ = make_driver(interview_state, tmp_path)
        sent = []

        async def progress(payload):
            sent.append(payload)
        driver._progress = progress
        await driver.start(interview_state)
        await driver.handle_candidate_turn("Yes, I'm ready.")
        first, second = sent[0], sent[-1]
        assert first["section"] == 1 and first["section_label"] == "Introduction" and first["section_total"] == 6
        assert second["kind"] == "question" and second["question_text"] and second["section"] >= 2
        for payload in sent:  # nothing that would let a candidate see scoring or routing
            assert not {"decisions", "assessment", "plan", "score", "guardrail_flags"} & set(payload)
    asyncio.run(go())


def test_repeat_button_says_the_question_again_without_advancing(interview_state, tmp_path):
    async def go():
        driver, spoken, _, tracker, _ = make_driver(interview_state, tmp_path)
        await driver.start(interview_state)
        await driver.handle_candidate_turn("Yes, ready.")
        before, _ = await driver.state()
        question = driver.current.question_text
        assert await driver.repeat() is True
        assert spoken[-1][1] == question and spoken[-1][3] == f"Of course. {question}"
        after, _ = await driver.state()
        assert after.asked_ids == before.asked_ids and len(after.turns) == len(before.turns)
        tracker.agent_speaking = True  # never talk over itself
        assert await driver.repeat() is False
    asyncio.run(go())


def test_moment_button_holds_the_silence_prompt(interview_state, tmp_path):
    async def go():
        driver, spoken, _, tracker, _ = make_driver(interview_state, tmp_path)
        await driver.start(interview_state)
        assert tracker.should_fire_silence()
        assert await driver.hold(60) is True
        assert "take your time" in spoken[-1][3]
        assert not tracker.should_fire_silence()
        tracker.hold_until = 0
        assert tracker.should_fire_silence()
    asyncio.run(go())


def test_new_pages_compare_feedback_and_voice_sample(tmp_path, monkeypatch):
    from src.agents.scorer import BaselineScorer
    from src.realtime import transport
    from src.schemas import QuestionPlan, Transcript

    personas = Path(__file__).resolve().parent.parent / "evals" / "personas"
    store = InterviewStore(tmp_path)
    plan = QuestionPlan.model_validate_json((personas / "question_plan.json").read_text())
    for name in ("strong", "weak"):
        transcript = Transcript.model_validate(json.loads((personas / f"{name}.json").read_text())["transcript"])
        store.create(f"sam-{name}", candidate_name=f"Sam ({name})", role="Junior AI Engineer")
        store.save_model(f"sam-{name}", "scorecard.json", BaselineScorer().score(transcript, plan.questions))
    monkeypatch.setattr(transport, "store", store)
    monkeypatch.setattr(transport.config, "DEEPGRAM_API_KEY", "")
    client = TestClient(transport.app)

    board = client.get("/api/compare?role=junior").json()
    assert [r["interview_id"] for r in board] == ["sam-strong", "sam-weak"]
    assert board[0]["competencies"] and board[0]["best_quote"]
    assert client.get("/api/compare?role=designer").json() == []

    assert client.post("/api/interviews/sam-strong/feedback", json={"rating": 9}).status_code == 400
    assert client.post("/api/interviews/sam-strong/feedback", json={"rating": 4, "comment": " good "}).json()["ok"]
    assert store.meta("sam-strong")["candidate_feedback"] == {"rating": 4, "comment": "good"}

    assert client.get("/api/voice-sample").status_code == 503  # lobby falls back to a test tone
    old = client.get("/?interview=sam-strong", follow_redirects=False)
    assert old.status_code == 307 and old.headers["location"] == "/interview/sam-strong"
    assert client.get("/?interview=https://evil.example", follow_redirects=False).status_code == 200
    for page in ("/", "/interview/sam-strong", "/recruiter", "/recruiter/interviews/sam-strong", "/recruiter/compare"):
        assert client.get(page).status_code == 200, page
    assert client.get("/favicon.ico").headers["content-type"].startswith("image/svg")
    cfg = client.get("/api/config").json()
    assert cfg["sections"][3] == "Your GitHub code" and "demo_video_url" in cfg
