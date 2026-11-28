"""LiveKit agent worker: the AI interviewer that joins the call.

    python -m src.realtime.agent dev        # from the repo root, with .env filled in

Pipeline: candidate mic -> LiveKit -> Silero VAD (turns + barge-in) ->
Gemini Live native audio (speech in/out) -> LiveKit -> candidate's browser,
where TalkingHead + HeadAudio animate the face from that same audio.

Gemini never decides what to ask. Its automatic turn-taking is disabled;
every reply is triggered by ``InterviewDriver`` with an instruction produced
by the LangGraph interview graph (src/graph.py). ``on_user_turn_completed``
hands the candidate's words to the graph and raises ``StopResponse`` so the
model cannot free-run.
"""

from __future__ import annotations

import asyncio
import json
import logging

from google.genai import types
from livekit import agents, rtc
from livekit.agents import Agent, AgentServer, AgentSession
from livekit.agents.llm import StopResponse
from livekit.plugins import google, silero

from src import config
from src.agents.finalize_interview import score_interview
from src.checkpointing import async_sqlite_saver
from src.graph import build_interview_graph
from src.llm import load_prompt
from src.realtime.avatar import AvatarCues
from src.realtime.barge_in import TurnTracker
from src.realtime.driver import InterviewDriver
from src.realtime.transcript_recorder import TranscriptRecorder
from src.schemas import GitHubEvidence, JobDescription, QuestionPlan, Resume
from src.state import InterviewState
from src.storage import InterviewStore

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("firstround.agent")

INTERVIEWER_PROMPT = "interviewer_system_v2"
TRANSCRIPT_WAIT_S = 1.0  # max wait for Gemini's input transcription after VAD end-of-turn


def interview_id_from(ctx: agents.JobContext) -> str:
    try:
        meta = json.loads(ctx.job.metadata or "{}")
    except ValueError:
        meta = {}
    if meta.get("interview_id"):
        return meta["interview_id"]
    # room names are "fr-<interview_id>--<suffix>" (see transport.py)
    name = ctx.room.name or ""
    if name.startswith("fr-") and "--" in name:
        return name[3:].split("--")[0]
    raise RuntimeError(f"cannot tell which interview room {name!r} belongs to")


def load_interview(store: InterviewStore, interview_id: str) -> InterviewState:
    plan = store.load_model(interview_id, "question_plan.json", QuestionPlan)
    if plan is None or not plan.approved_by_human:
        raise PermissionError(f"interview {interview_id}: question plan is not approved by a recruiter")
    jd = store.load_model(interview_id, "jd.json", JobDescription)
    resume = store.load_model(interview_id, "resume.json", Resume)
    github = store.load_model(interview_id, "github.json", GitHubEvidence) or GitHubEvidence()
    name = resume.candidate_name.title() if resume.candidate_name.isupper() else resume.candidate_name
    return InterviewState(interview_id=interview_id, candidate_name=name, role=jd.title,
                          jd=jd, resume=resume, github=github, plan=plan.questions,
                          time_budget_s=config.TIME_BUDGET_S)


class Interviewer(Agent):
    def __init__(self, instructions: str):
        super().__init__(instructions=instructions)
        self.driver: InterviewDriver | None = None
        self.latest_final_transcript = ""
        self.transcript_ready = asyncio.Event()

    async def on_user_turn_completed(self, turn_ctx, new_message) -> None:
        text = (new_message.text_content or "").strip()
        if not text:  # Gemini's input transcription can land a beat after VAD end-of-turn
            try:
                await asyncio.wait_for(self.transcript_ready.wait(), TRANSCRIPT_WAIT_S)
            except asyncio.TimeoutError:
                pass
            text = self.latest_final_transcript
        self.transcript_ready.clear()
        self.latest_final_transcript = ""
        if text and self.driver is not None:
            asyncio.create_task(self.driver.handle_candidate_turn(text))
        raise StopResponse()  # the graph, not the model, decides the reply


server = AgentServer()


@server.rtc_session(agent_name=config.AGENT_NAME)
async def entrypoint(ctx: agents.JobContext) -> None:
    store = InterviewStore()
    interview_id = interview_id_from(ctx)
    initial = load_interview(store, interview_id)
    logger.info("interview %s: %s for %s", interview_id, initial.candidate_name, initial.role)

    system = load_prompt(INTERVIEWER_PROMPT).format(
        role=initial.role, company=initial.jd.company or "the company", candidate_name=initial.candidate_name)
    realtime_kwargs = dict(
        voice=config.GEMINI_VOICE,
        temperature=0.6,
        # Without a language, Gemini auto-detects per utterance and transcribed Pakistani-English
        # speech in Devanagari/Gujarati script in the first real test call.
        language=config.INTERVIEW_LANGUAGE,
        input_audio_transcription=types.AudioTranscriptionConfig(language_codes=[config.INTERVIEW_LANGUAGE]),
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(disabled=True)),
    )
    if config.GEMINI_REALTIME_MODEL:
        realtime_kwargs["model"] = config.GEMINI_REALTIME_MODEL

    session = AgentSession(
        llm=google.realtime.RealtimeModel(**realtime_kwargs),
        vad=silero.VAD.load(),
        turn_handling={
            "turn_detection": "vad",
            "endpointing": {"min_delay": config.ENDPOINTING_MIN_DELAY_S, "max_delay": 3.0},
            # resume_false_interruption makes LiveKit ask the model for a reply with NO directive after a
            # cough/noise; in the first real call Gemini then improvised ("Sorry, I interrupted. Please go
            # ahead."). Every utterance must come from the graph, so it is off.
            "interruption": {"enabled": True, "mode": "vad", "min_duration": 0.4,
                             "resume_false_interruption": False},
            "preemptive_generation": {"enabled": False},
        },
        user_away_timeout=config.SILENCE_TIMEOUT_S,
    )
    interviewer = Interviewer(system)
    tracker = TurnTracker()
    recorder = TranscriptRecorder(store, interview_id, initial.candidate_name, initial.role)
    cues = AvatarCues(ctx.room)
    done = asyncio.Event()

    async with async_sqlite_saver() as saver:
        graph = build_interview_graph(saver)

        async def speak(instructions: str, directive) -> None:
            session.generate_reply(instructions=instructions, allow_interruptions=directive.kind != "wrap_up")

        async def on_complete() -> None:
            store.update_meta(interview_id, status="completed", latency=tracker.latency_summary())
            await asyncio.sleep(8)  # let the goodbye play out
            done.set()

        driver = InterviewDriver(graph, f"interview-{interview_id}", tracker, recorder, speak, cues.send, on_complete)
        interviewer.driver = driver

        @session.on("user_input_transcribed")
        def _on_transcribed(ev):
            if ev.is_final and ev.transcript.strip():
                interviewer.latest_final_transcript = (interviewer.latest_final_transcript + " " + ev.transcript).strip()
                interviewer.transcript_ready.set()

        @session.on("user_state_changed")
        def _on_user_state(ev):
            tracker.on_user_state(ev.new_state)
            if ev.new_state == "away":  # SILENCE_TIMEOUT_S with nobody speaking
                asyncio.create_task(driver.handle_silence())

        @session.on("agent_state_changed")
        def _on_agent_state(ev):
            latency = tracker.on_agent_state(ev.new_state)
            if latency is not None:
                logger.info("latency candidate-stop -> agent-start: %d ms", latency)

        @session.on("conversation_item_added")
        def _on_item(ev):
            item = ev.item
            role = getattr(item, "role", None)
            text = getattr(item, "text_content", None) or ""
            metrics = getattr(item, "metrics", {}) or {}
            directive = getattr(driver, "current", None)
            node = directive.node if directive else "intro"
            qid = directive.question_id if directive else ""
            if role == "user":
                # Candidate turns are recorded by the driver, tagged with the question they answer.
                tracker.on_user_message_metrics(metrics.get("stopped_speaking_at"))
            elif role == "assistant":
                tracker.on_agent_message(item.interrupted)
                recorder.add("agent", text, tracker.ms(metrics.get("started_speaking_at")), node, qid,
                             interrupted=item.interrupted, latency_ms=tracker.take_latency())

        @ctx.room.on("data_received")
        def _on_data(packet: rtc.DataPacket):
            # A HIDDEN participant (the monitoring recruiter) is not in the room's participant list, so
            # packet.participant is None for them. Accept topic "recruiter" from anyone who is not a candidate.
            sender = packet.participant.identity if packet.participant else "(hidden recruiter)"
            if packet.topic != "recruiter" or sender.startswith("candidate-"):
                return
            logger.info("recruiter message from %s: %s", sender, packet.data[:200])
            try:
                msg = json.loads(packet.data.decode())
            except ValueError:
                return
            if msg.get("type") == "inject" and msg.get("question"):
                asyncio.create_task(driver.inject(msg["question"]))
            elif msg.get("type") == "end":
                asyncio.create_task(driver.end())
            elif msg.get("type") in ("pause", "resume"):
                driver.paused = msg["type"] == "pause"
                if driver.paused:
                    session.generate_reply(instructions="Tell the candidate the hiring team asked for a short pause "
                                                        "and you'll continue in a moment.")

        @ctx.room.on("participant_disconnected")
        def _on_left(participant: rtc.RemoteParticipant):
            if not participant.identity.startswith("recruiter-"):
                done.set()  # candidate left; state is checkpointed, a rejoin resumes it

        await session.start(agent=interviewer, room=ctx.room)
        store.update_meta(interview_id, status="in_progress", interview_started_at=recorder.transcript.started_at)
        mode = await driver.start(initial)
        logger.info("interview %s started (%s)", interview_id, mode)

        await done.wait()
        recorder.flush()
        store.update_meta(interview_id, latency=tracker.latency_summary())
        if driver.complete:
            try:
                card = await asyncio.to_thread(score_interview, interview_id, store)
                logger.info("scored %s: %s %.2f", interview_id, card.recommendation, card.overall_score)
            except Exception:
                logger.exception("scoring failed; run scripts/score_interview.py --id %s", interview_id)
    ctx.shutdown("interview finished")


if __name__ == "__main__":
    agents.cli.run_app(server)
