"""LiveKit agent worker: the AI interviewer that joins the call.

    python -m src.realtime.agent dev        # from the repo root, with .env filled in

Pipeline (cascade):

  candidate mic -> LiveKit -> Silero VAD (turns + barge-in) -> Deepgram nova-3 STT
      -> InterviewDriver -> LangGraph interview graph -> Directive.say
      -> Deepgram Aura-2 TTS -> LiveKit -> browser (TalkingHead + HeadAudio lip-sync)

The agent SPEAKS EXACTLY ``Directive.say``: text written by a graph node and checked by
the banned-question guardrail before it is spoken. No model can improvise a question.
The only LLM call during the call (Gemini text) answers the candidate's own questions
about the role, grounded in the JD.

Why not Gemini Live: in manual-turn mode LiveKit sends ``activity_end`` when the
candidate stops, Gemini answers that by itself, and ``StopResponse`` cannot cancel it.
The first two real test calls had two voices competing (graph directives plus Gemini's
own improvised questions), 1-2 minute waits and 0 GitHub questions asked.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re

from livekit import agents, rtc
from livekit.agents import Agent, AgentServer, AgentSession, inference
from livekit.agents.llm import StopResponse
from livekit.plugins import deepgram, google, silero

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


def keyterms_for(state: InterviewState) -> list[str]:
    """Names the STT would otherwise mishear ("MindHaven" -> "in 9", "Supabase" -> "super base")."""
    terms = [state.candidate_name, *(p.name for p in state.resume.projects), *state.resume.skills,
             *(r.name for r in state.github.repositories), "LangChain", "LangGraph", "RAG", "Supabase"]
    candidates = []
    for term in terms:
        candidates.append(" ".join(re.split(r"[-_\s]+", term)).strip())
        # distinctive single words: CamelCase or capitalised parts of a name ("MindHaven", "Baileys")
        candidates += [w for w in re.split(r"[-_\s]+", term) if len(w) > 3 and any(c.isupper() for c in w[1:] or w[:1])]
    clean = []
    for term in candidates:
        if 2 < len(term) <= 40 and term.lower() not in {t.lower() for t in clean}:
            clean.append(term)
    return clean[:50]


def build_stt(state: InterviewState):
    language = config.INTERVIEW_LANGUAGE
    if config.DEEPGRAM_API_KEY:
        return deepgram.STT(model=config.STT_MODEL, language=language, api_key=config.DEEPGRAM_API_KEY,
                            smart_format=True, keyterm=keyterms_for(state))
    return inference.STT(model=f"deepgram/{config.STT_MODEL}", language=language.split("-")[0])


def build_tts():
    if config.DEEPGRAM_API_KEY:
        return deepgram.TTS(model=config.TTS_VOICE, api_key=config.DEEPGRAM_API_KEY)
    # LiveKit Inference voice names are the bare Aura-2 name ("thalia").
    return inference.TTS(model="deepgram/aura-2", voice=config.TTS_VOICE.split("-")[2])


class Interviewer(Agent):
    def __init__(self, instructions: str):
        super().__init__(instructions=instructions)
        self.driver: InterviewDriver | None = None

    async def on_user_turn_completed(self, turn_ctx, new_message) -> None:
        text = (new_message.text_content or "").strip()
        if text and self.driver is not None:
            asyncio.create_task(self.driver.handle_candidate_turn(text))
        raise StopResponse()  # the graph, not a model, decides what is said next


server = AgentServer()


@server.rtc_session(agent_name=config.AGENT_NAME)
async def entrypoint(ctx: agents.JobContext) -> None:
    store = InterviewStore()
    interview_id = interview_id_from(ctx)
    initial = load_interview(store, interview_id)
    logger.info("interview %s: %s for %s", interview_id, initial.candidate_name, initial.role)

    system = load_prompt(INTERVIEWER_PROMPT).format(
        role=initial.role, company=initial.jd.company or "the company", candidate_name=initial.candidate_name)
    session = AgentSession(
        stt=build_stt(initial),
        llm=google.LLM(model=config.GEMINI_TEXT_MODEL, api_key=config.GEMINI_API_KEY, temperature=0.3),
        tts=build_tts(),
        vad=silero.VAD.load(),
        turn_handling={
            "turn_detection": "vad",
            "endpointing": {"min_delay": config.ENDPOINTING_MIN_DELAY_S, "max_delay": 3.0},
            # resume_false_interruption makes LiveKit ask the LLM for a reply with NO directive after a
            # cough/noise (first real call: "Sorry, I interrupted. Please go ahead."). Off.
            # Test call 3: 3 barge-ins in the first minute, one 3.8 s into the greeting. 0.4 s of any sound
            # (cough, keyboard, speaker bleed) interrupted the agent. Now the candidate must actually say words.
            "interruption": {"enabled": True, "mode": "vad", "min_duration": config.INTERRUPT_MIN_DURATION_S,
                             "min_words": config.INTERRUPT_MIN_WORDS, "resume_false_interruption": False},
            "preemptive_generation": {"enabled": False},
        },
        user_away_timeout=config.SILENCE_TIMEOUT_S,
    )
    interviewer = Interviewer(system)
    tracker = TurnTracker()
    recorder = TranscriptRecorder(store, interview_id, initial.candidate_name, initial.role)
    cues = AvatarCues(ctx.room)
    done = asyncio.Event()
    last_user_metrics: dict = {}

    async with async_sqlite_saver() as saver:
        graph = build_interview_graph(saver)

        async def speak(instructions: str, directive) -> None:
            interruptible = directive.kind != "wrap_up"
            if directive.say:
                session.say(directive.say, allow_interruptions=interruptible)  # exact, guardrail-checked words
            else:  # answer_candidate: grounded in the JD by the instructions
                session.generate_reply(instructions=instructions, allow_interruptions=interruptible)

        async def on_complete() -> None:
            store.update_meta(interview_id, status="completed", latency=tracker.latency_summary())
            await asyncio.sleep(8)  # let the goodbye play out
            done.set()

        async def publish_progress(payload: dict) -> None:
            # Section, question text and cited code for the candidate page (topic "interview").
            await ctx.room.local_participant.publish_data(json.dumps(payload).encode(), reliable=True,
                                                          topic="interview")

        driver = InterviewDriver(graph, f"interview-{interview_id}", tracker, recorder, speak, cues.send, on_complete,
                                 progress=publish_progress)
        interviewer.driver = driver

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
                last_user_metrics.clear()
                last_user_metrics.update({k: round(metrics[k], 3) for k in ("end_of_turn_delay", "transcription_delay",
                                                                            "on_user_turn_completed_delay") if k in metrics})
            elif role == "assistant":
                tracker.on_agent_message(item.interrupted)
                breakdown = {**last_user_metrics, **{k: round(metrics[k], 3) for k in ("tts_node_ttfb", "playback_latency")
                                                     if k in metrics}}
                last_user_metrics.clear()
                turn = recorder.add("agent", text, tracker.ms(metrics.get("started_speaking_at")), node, qid,
                                    interrupted=item.interrupted, latency_ms=tracker.take_latency())
                if turn is not None and breakdown:
                    turn.metrics = breakdown
                    recorder.flush()
                    logger.info("turn timing %s latency=%sms", breakdown, turn.latency_ms)

        @ctx.room.on("data_received")
        def _on_data(packet: rtc.DataPacket):
            # A HIDDEN participant (the monitoring recruiter) is not in the room's participant list, so
            # packet.participant is None for them. Accept topic "recruiter" from anyone who is not a candidate.
            sender = packet.participant.identity if packet.participant else "(hidden recruiter)"
            if packet.topic == "candidate" and sender.startswith("candidate-"):
                # The candidate's "Repeat" and "I need a moment" buttons. Neither advances the graph.
                try:
                    kind = json.loads(packet.data.decode()).get("type")
                except ValueError:
                    return
                if kind == "repeat":
                    asyncio.create_task(driver.repeat())
                elif kind == "moment":
                    asyncio.create_task(driver.hold())
                return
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
