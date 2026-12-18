"""Layer 5: randomised challenge-response for attempts whose liveness is uncertain.

A challenge is drawn with the operating system's CSPRNG only after the session has begun,
so it cannot be predicted or pre-recorded. It is bound to the session id and the current
face-track epoch, expires after a short validity period, and passes only on measured
evidence of the requested action held for several frames. Head movements must also show
non-rigid (parallax) landmark motion, so tilting a flat photo does not count. Performing
the opposite action fails the challenge immediately. Users can restrict the action list
for accessibility; Windows PIN entry always remains available.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field

import numpy as np

from engine.hazepad_config import ChallengeConfig
from engine.observation import FrameObservation

PROMPTS = {
    "turn_left": "Turn your head slightly to your left",
    "turn_right": "Turn your head slightly to your right",
    "look_up": "Tilt your head slightly up",
    "look_down": "Tilt your head slightly down",
    "smile": "Smile",
    "open_mouth": "Open your mouth slightly",
    "blink": "Blink twice",
}
HEAD_MOVES = {"turn_left", "turn_right", "look_up", "look_down"}


def _smile(obs: FrameObservation) -> float:
    shapes = obs.blendshapes or {}
    return (shapes.get("mouthSmileLeft", 0.0) + shapes.get("mouthSmileRight", 0.0)) / 2.0


def _jaw(obs: FrameObservation) -> float:
    return (obs.blendshapes or {}).get("jawOpen", 0.0)


@dataclass
class Challenge:
    kind: str
    session_id: str
    track_epoch: int
    issued_at: float
    expires_at: float
    nonce: str
    baseline: dict
    prompt: str
    held: int = 0
    blinks_at_issue: int = 0
    nonrigid_at_issue: int = 0
    result: str = "pending"
    progress: float = 0.0
    history: list = field(default_factory=list)


class ChallengeVerifier:
    def __init__(self, config: ChallengeConfig, rng: secrets.SystemRandom | None = None):
        self.config = config
        self.rng = rng or secrets.SystemRandom()

    def issue(self, session_id: str, track_epoch: int, recent: list[FrameObservation], now: float,
              blinks: int, nonrigid_pairs: int, previous: str | None = None) -> Challenge:
        choices = [kind for kind in self.config.allowed if kind in PROMPTS and kind != previous]
        if not choices:
            choices = [kind for kind in self.config.allowed if kind in PROMPTS] or ["blink"]
        kind = self.rng.choice(choices)
        usable = [o for o in recent if o.pose is not None][-5:]
        baseline = {
            "yaw": float(np.median([o.pose.yaw for o in usable])) if usable else 0.0,
            "pitch": float(np.median([o.pose.pitch for o in usable])) if usable else 0.0,
            "smile": float(np.median([_smile(o) for o in usable])) if usable else 0.0,
            "jaw": float(np.median([_jaw(o) for o in usable])) if usable else 0.0,
        }
        return Challenge(kind, session_id, track_epoch, now, now + self.config.validity_ms / 1000.0,
                         secrets.token_hex(8), baseline, PROMPTS[kind], blinks_at_issue=blinks,
                         nonrigid_at_issue=nonrigid_pairs)

    def update(self, challenge: Challenge, obs: FrameObservation, session_id: str, track_epoch: int,
               blinks: int, nonrigid_pairs: int, now: float) -> str:
        """Advance the challenge with one observation: pending, passed, failed or expired."""
        cfg = self.config
        if challenge.result != "pending":
            return challenge.result
        if session_id != challenge.session_id or track_epoch != challenge.track_epoch:
            challenge.result = "failed"  # a new face track or session cannot answer an old challenge
            return challenge.result
        if now > challenge.expires_at:
            challenge.result = "expired"
            return challenge.result
        if not obs.usable or obs.pose is None:
            challenge.held = 0
            return "pending"

        base, kind = challenge.baseline, challenge.kind
        achieved = opposite = False
        if kind in HEAD_MOVES:
            if kind in ("turn_left", "turn_right"):
                delta = obs.pose.yaw - base["yaw"]
                sign = 1.0 if kind == "turn_left" else -1.0
                need = cfg.yaw_delta_deg
            else:
                delta = obs.pose.pitch - base["pitch"]
                sign = 1.0 if kind == "look_up" else -1.0
                need = cfg.pitch_delta_deg
            achieved = sign * delta >= need
            opposite = -sign * delta >= need
            challenge.progress = float(np.clip(sign * delta / need, 0.0, 1.0))
            # Parallax must appear while the head moves; a rotated photo stays planar.
            achieved = achieved and nonrigid_pairs > challenge.nonrigid_at_issue
        elif kind == "smile":
            rise = _smile(obs) - base["smile"]
            achieved = rise >= cfg.expression_delta
            challenge.progress = float(np.clip(rise / cfg.expression_delta, 0.0, 1.0))
        elif kind == "open_mouth":
            rise = _jaw(obs) - base["jaw"]
            achieved = rise >= cfg.expression_delta
            challenge.progress = float(np.clip(rise / cfg.expression_delta, 0.0, 1.0))
        elif kind == "blink":
            count = blinks - challenge.blinks_at_issue
            challenge.progress = min(1.0, count / 2.0)
            if count >= 2:
                challenge.result = "passed"
                return challenge.result
            return "pending"

        if opposite:
            challenge.result = "failed"
            return challenge.result
        challenge.held = challenge.held + 1 if achieved else 0
        if challenge.held >= cfg.hold_frames:
            challenge.result = "passed"
        return challenge.result
