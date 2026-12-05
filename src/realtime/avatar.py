"""Avatar: server side of the TalkingHead 3D face.

The face is rendered in the candidate's browser (web/js/avatar.js) with
TalkingHead (three.js, MIT) and lip-synced by HeadAudio, an audio worklet
that turns the agent's WebRTC audio track into Oculus visemes in real time.
No avatar vendor, no credits, no GPU, and no extra network hop between the
voice and the face, so lip-sync stays aligned with the audio the candidate
hears, and when barge-in cuts the audio the mouth stops in the same frame.

This module only sends small non-verbal cues on the LiveKit data channel
(topic ``avatar``) so the face reacts like a person: a wave when greeting,
a nod when the candidate finishes, eye contact when asking a question.
Cues never reveal how an answer was judged.
"""

from __future__ import annotations

import json
import logging

from src import config

logger = logging.getLogger(__name__)

TOPIC = "avatar"

# directive kind / event -> what the face does (interpreted in web/js/avatar.js)
CUES = {
    "greet": {"gesture": "handup", "mood": "happy"},
    "question": {"look": "camera", "mood": "neutral"},
    "follow_up": {"look": "camera", "mood": "neutral"},
    "verify": {"look": "camera", "mood": "neutral"},
    "recovery": {"mood": "happy", "look": "camera"},
    "recruiter_question": {"look": "camera"},
    "invite_questions": {"mood": "happy", "gesture": "index"},
    "answer_candidate": {"look": "camera"},
    "wrap_up": {"gesture": "handup", "mood": "happy"},
    "acknowledge": {"nod": True},
}


def avatar_config() -> dict:
    """Served to the browser by GET /api/config."""
    cfg = {"url": config.AVATAR_URL, "body": config.AVATAR_BODY, "lipsyncLang": "en", "mood": "neutral"}
    if "avaturn" in config.AVATAR_URL.lower():
        # Avaturn models look slightly down with heavy lids by default (TalkingHead README's suggested baseline).
        cfg["baseline"] = {"headRotateX": -0.05, "eyeBlinkLeft": 0.15, "eyeBlinkRight": 0.15}
    return cfg


class AvatarCues:
    def __init__(self, room):
        self.room = room

    async def send(self, kind: str) -> None:
        cue = CUES.get(kind)
        if not cue or self.room is None:
            return
        try:
            await self.room.local_participant.publish_data(
                json.dumps({"type": "cue", "kind": kind, **cue}).encode(), reliable=True, topic=TOPIC)
        except Exception:  # cosmetic only: never break the interview over a gesture
            logger.debug("avatar cue %s not sent", kind, exc_info=True)
