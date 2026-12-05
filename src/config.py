"""Central configuration: paths, model names and interview tuning knobs.

Everything that a viva "live change" might touch (follow-up cap, silence
timeout, time budget) lives here so it is a one-line edit.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env", override=True)


def _env(name: str, default: str = "") -> str:
    """Like os.getenv, but an empty value (e.g. `AVATAR_URL=` copied from .env.example) means "use the default"."""
    value = os.getenv(name, "").strip()
    return value or default

INPUTS_DIR = ROOT_DIR / "inputs"
PROMPTS_DIR = ROOT_DIR / "prompts"
OUTPUT_DIR = ROOT_DIR / "output"
PREP_DIR = OUTPUT_DIR / "prep"
INTERVIEWS_DIR = OUTPUT_DIR / "interviews"
CACHE_DIR = OUTPUT_DIR / ".cache"
CHECKPOINT_DB = OUTPUT_DIR / "checkpoints.sqlite"

GEMINI_API_KEY = _env("GEMINI_API_KEY") or _env("GOOGLE_API_KEY")
GEMINI_TEXT_MODEL = _env("GEMINI_TEXT_MODEL", "gemini-flash-latest")
INTERVIEW_LANGUAGE = _env("INTERVIEW_LANGUAGE", "en-US")  # BCP-47 language for speech-to-text

# Voice pipeline: Deepgram STT (nova-3) + Deepgram TTS (Aura-2). With DEEPGRAM_API_KEY set the agent calls
# Deepgram directly (free signup credit); without it, the same models run through LiveKit Inference on the
# LiveKit Cloud project's included credits (small on the free plan).
DEEPGRAM_API_KEY = _env("DEEPGRAM_API_KEY")
STT_MODEL = _env("STT_MODEL", "nova-3")
# Silence (s) before the candidate's turn is considered finished. Lower = faster replies but more
# mid-sentence cut-offs; the first real call at 0.5 s split answers into fragments.
ENDPOINTING_MIN_DELAY_S = float(_env("ENDPOINTING_MIN_DELAY_S", "0.8"))
# Barge-in: the candidate must speak this long AND the STT must hear this many words before the agent stops.
INTERRUPT_MIN_DURATION_S = float(_env("INTERRUPT_MIN_DURATION_S", "0.6"))
INTERRUPT_MIN_WORDS = int(_env("INTERRUPT_MIN_WORDS", "2"))
GITHUB_TOKEN = _env("GITHUB_TOKEN", "")

# --- Question plan -------------------------------------------------------
PLAN_QUESTION_COUNT = 12
MIN_GITHUB_GROUNDED_QUESTIONS = 3
MAX_PLAN_ATTEMPTS = 3  # planner retries when grounding validation fails

# --- Live interview ------------------------------------------------------
MAX_FOLLOW_UPS = 2  # per topic; probes + bluff verifications share this cap
MAX_RECOVERIES = 2  # per topic; silence / off-topic / "repeat that"
MAX_CANDIDATE_QUESTIONS = 2
SILENCE_TIMEOUT_S = float(_env("SILENCE_TIMEOUT_S", "15"))
TIME_BUDGET_S = int(_env("INTERVIEW_TIME_BUDGET_S", "720"))  # 12 min hard stop
MIN_INTERVIEW_S = 480  # 8 min: the brief's minimum length
CANDIDATE_QS_RESERVE_S = 90  # time kept back for candidate questions + wrap-up

# How many plan questions to ask per phase before moving on.
PHASE_QUOTAS = {
    "resume_probe": 2,
    "jd_fit": 2,
    "github_deepdive": 3,
    "scenario": 1,
}
PHASE_ORDER = ["resume_probe", "jd_fit", "github_deepdive", "scenario"]
# A phase is skipped once this fraction of the time budget has elapsed, so a
# chatty early phase can never starve the GitHub deep-dive (>=3 code questions).
PHASE_DEADLINES = {
    "resume_probe": 0.25,
    "jd_fit": 0.42,
    "github_deepdive": 0.82,
    "scenario": 0.88,
}
SOURCE_TO_PHASE = {
    "resume": "resume_probe",
    "jd": "jd_fit",
    "github": "github_deepdive",
    "scenario": "scenario",
}
DIFFICULTIES = ["easy", "medium", "hard"]

# --- Scoring ---------------------------------------------------------------
HIRE_THRESHOLD = 3.8
NO_HIRE_THRESHOLD = 2.8

# --- Realtime / web ----------------------------------------------------------
LIVEKIT_URL = _env("LIVEKIT_URL", "")
LIVEKIT_API_KEY = _env("LIVEKIT_API_KEY", "")
LIVEKIT_API_SECRET = _env("LIVEKIT_API_SECRET", "")
AGENT_NAME = "ai-interviewer"
AVATAR_URL = _env(
    "AVATAR_URL",
    # Realistic, business-dressed avatar (Avaturn, non-commercial use) from the TalkingHead repo.
    "https://cdn.jsdelivr.net/gh/met4citizen/TalkingHead@1.8/avatars/avaturn.glb",
)
AVATAR_BODY = _env("AVATAR_BODY", "F")
# The voice must match the face: a female avatar with a male voice breaks the illusion immediately.
TTS_VOICE = _env("TTS_VOICE", "aura-2-thalia-en" if AVATAR_BODY.upper() == "F" else "aura-2-orion-en")
