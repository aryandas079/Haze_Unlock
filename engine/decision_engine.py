"""The single authentication decision engine used by enrolment, testing and Windows sign-in.

The engine is a state machine fed one FrameObservation at a time. It never approves on a
single frame, and every missing, failed or uncertain piece of evidence leads away from
VERIFIED, never toward it.

VERIFIED requires, for one continuous face track inside one unexpired session:
  * enough fresh frames over a minimum time window (temporal layer),
  * a multi-frame identity match against the enrolled user (unless enrolling),
  * passive PAD evidence that is LIVE, or UNCERTAIN resolved by a passed challenge,
  * a natural liveness cue (blink, expression or non-rigid motion) or a passed challenge,
  * no critical integrity failure and no spoof evidence from any layer.

A VERIFIED decision only says the biometric check passed. It is not a Windows credential
and never bypasses Windows authentication on its own.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum

import numpy as np

from engine.antispoof.camera_integrity import CameraTrust
from engine.antispoof.challenge import Challenge, ChallengeVerifier
from engine.antispoof.passive_pad import PassiveAggregator
from engine.antispoof.temporal_pad import TemporalLiveness
from engine.hazepad_config import HazePadConfig
from engine.identity_engine import IdentityAccumulator
from engine.observation import FrameObservation


class State(str, Enum):
    IDLE = "IDLE"
    CAMERA_INITIALIZING = "CAMERA_INITIALIZING"
    FACE_SEARCHING = "FACE_SEARCHING"
    QUALITY_CHECK = "QUALITY_CHECK"
    IDENTITY_VERIFYING = "IDENTITY_VERIFYING"
    LIVENESS_VERIFYING = "LIVENESS_VERIFYING"
    CHALLENGE_REQUIRED = "CHALLENGE_REQUIRED"
    CHALLENGE_VERIFYING = "CHALLENGE_VERIFYING"
    VERIFIED = "VERIFIED"
    INCONCLUSIVE = "INCONCLUSIVE"
    REJECTED = "REJECTED"
    TIMEOUT = "TIMEOUT"
    ERROR = "ERROR"


TERMINAL = frozenset({State.VERIFIED, State.INCONCLUSIVE, State.REJECTED, State.TIMEOUT, State.ERROR})

QUALITY_STATUS = {
    "insufficient_lighting": "Insufficient lighting",
    "overexposed": "Too much light on your face",
    "move_closer": "Move a little closer",
    "multiple_faces": "Only one face should be visible",
    "face_partly_outside": "Center your face",
    "face_the_camera": "Look at the camera",
    "hold_still": "Hold still",
    "face_unclear": "Scanning face",
    "landmarks_unavailable": "Scanning face",
}
STATUS = {
    State.IDLE: "Ready",
    State.CAMERA_INITIALIZING: "Starting camera",
    State.FACE_SEARCHING: "Scanning face",
    State.QUALITY_CHECK: "Scanning face",
    State.IDENTITY_VERIFYING: "Verifying identity",
    State.LIVENESS_VERIFYING: "Checking liveness",
    State.CHALLENGE_REQUIRED: "Additional verification required",
    State.CHALLENGE_VERIFYING: "Additional verification required",
    State.VERIFIED: "Face verified",
    State.INCONCLUSIVE: "Verification unsuccessful",
    State.REJECTED: "Verification unsuccessful",
    State.TIMEOUT: "Verification unsuccessful",
    State.ERROR: "Verification unsuccessful",
}
# Outcomes that count toward the retry limit (a face was present and was not accepted).
COUNTED_FAILURES = frozenset({State.REJECTED, State.INCONCLUSIVE})


@dataclass
class Decision:
    state: State
    reason: str = ""
    status: str = ""
    prompt: str | None = None
    metrics: dict = field(default_factory=dict)

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL

    @property
    def verified(self) -> bool:
        return self.state is State.VERIFIED


class DecisionEngine:
    def __init__(self, config: HazePadConfig, session_id: str, *, identity_required: bool = True,
                 challenges: bool | None = None, verifier: ChallengeVerifier | None = None, clock=time.monotonic):
        self.config = config
        self.session_id = session_id
        self.identity_required = identity_required
        self.challenges_enabled = config.challenge.enabled if challenges is None else challenges
        self.clock = clock
        self.verifier = verifier or ChallengeVerifier(config.challenge)
        self.temporal = TemporalLiveness(config.temporal, config.identity.track_continuity)
        self.identity = IdentityAccumulator(config.identity)
        self.passive = PassiveAggregator(config.passive)
        self.state = State.IDLE
        self.decision = Decision(State.IDLE, status=STATUS[State.IDLE])
        self.started_at = None
        self.deadline = None
        self.camera_trust: CameraTrust | None = None
        self.track_epoch = 0
        self.challenge: Challenge | None = None
        self.challenges_issued = 0
        self.challenge_passed = False
        self.needs_challenge: set[str] = set()
        self.screen_spoof_frames = 0
        self.face_seen = False
        self.usable_frames = 0
        self.component_errors = 0
        self.last_quality = ""
        self.recent: list[FrameObservation] = []

    # --- lifecycle --------------------------------------------------------------------
    def start(self) -> Decision:
        now = self.clock()
        self.started_at = now
        self.deadline = now + self.config.session.timeout_ms / 1000.0
        return self._set(State.CAMERA_INITIALIZING)

    def camera_ready(self, trust: CameraTrust | None) -> Decision:
        if self.state is not State.CAMERA_INITIALIZING:
            return self.decision
        self.camera_trust = trust
        if trust is None:
            self.needs_challenge.add("camera_unverified")
        elif trust.status == "virtual":
            return self._finish(State.REJECTED, f"virtual_camera:{trust.reason}")
        elif trust.status != "trusted":
            self.needs_challenge.add(f"camera_{trust.reason}")
        return self._set(State.FACE_SEARCHING)

    def fail(self, reason: str) -> Decision:
        """Camera errors, missing models, invalid responses: always ERROR, never a pass."""
        if self.decision.terminal:
            return self.decision
        return self._finish(State.ERROR, reason)

    def abandon_if_no_face(self) -> Decision:
        """End early (TIMEOUT, not counted) when no face has appeared at all, e.g. an empty room
        while the lock screen polls. Never ends an attempt that has seen a face or issued a challenge."""
        if self.decision.terminal or self.face_seen or self.challenge is not None:
            return self.decision
        return self._finish(State.TIMEOUT, "no_face")

    def tick(self) -> Decision:
        if not self.decision.terminal and self.deadline is not None and self.clock() > self.deadline:
            return self._timeout()
        return self.decision

    # --- evidence ---------------------------------------------------------------------
    def observe(self, obs: FrameObservation) -> Decision:
        if self.decision.terminal:
            return self.decision
        if self.state in (State.IDLE, State.CAMERA_INITIALIZING):
            return self.fail("frame_before_camera_ready")
        if self.clock() > self.deadline:
            return self._timeout()

        step = self.temporal.add(obs)
        if step.integrity_failure:
            return self._finish(State.REJECTED, f"camera_integrity:{step.integrity_failure}")
        if step.reset:
            self._reset_track(step.reset)
        if step.stale:
            return self.decision

        if obs.errors:
            if any(error.endswith(":unavailable") for error in obs.errors):
                return self.fail("security_component_unavailable")
            self.component_errors += 1
            if self.component_errors >= 3:
                return self.fail("component_failure:" + obs.errors[0])
            return self.decision
        self.component_errors = 0

        if obs.face is None:
            return self._set(State.FACE_SEARCHING)
        self.face_seen = True
        quality = obs.quality
        if quality is None or not quality.ok:
            reason = quality.status if quality else "poor_quality"
            self.last_quality = reason
            if reason == "multiple_faces":
                self._reset_track("multiple_faces")
            return self._set(State.QUALITY_CHECK, reason, QUALITY_STATUS.get(reason, "Scanning face"))
        self.usable_frames += 1
        self.recent = (self.recent + [obs])[-8:]

        if self.identity_required:
            if obs.identity_score is None:
                return self.fail("identity_unavailable")
            self.identity.add(obs.identity_score)
            if self.identity.verdict() == "different":
                return self._finish(State.REJECTED, "identity_mismatch")

        if obs.passive is None:
            self.passive.add(None, None)
        else:
            self.passive.add(obs.passive, self._passive_verdict(obs))
        passive = self.passive.verdict()
        if passive == "spoof":
            return self._finish(State.REJECTED, "presentation_attack:passive")

        screen_cfg = self.config.screen
        if obs.screen is not None:
            if obs.screen.suspicion >= screen_cfg.suspicion_reject:
                self.screen_spoof_frames += 1
                if self.screen_spoof_frames >= 2:
                    return self._finish(State.REJECTED, "presentation_attack:screen")
            elif obs.screen.suspicion >= screen_cfg.suspicion_uncertain:
                self.needs_challenge.add("screen_cues")

        evidence = self.temporal.evidence()
        if evidence.planar_spoof and passive != "live":
            # Flat, rigid motion with no natural cue, and the passive models are not convinced.
            return self._finish(State.REJECTED, "presentation_attack:planar_motion")
        if evidence.planar_suspected or evidence.planar_spoof:
            # A real head sliding sideways can look planar for a moment; a head-turn challenge
            # needs parallax, which a photo or screen cannot produce.
            self.needs_challenge.add("planar_motion")
        if evidence.handheld_suspected:
            self.needs_challenge.add("handheld_motion")

        if self.challenge is not None and self.challenge.result == "pending":
            result = self.verifier.update(self.challenge, obs, self.session_id, self.track_epoch,
                                          self.temporal.blinks, self.temporal.nonrigid_pairs, self.clock())
            if result == "passed":
                self.challenge_passed = True
            elif result == "failed":
                return self._finish(State.REJECTED, "challenge_failed")
            elif result == "expired":
                if self.challenges_issued >= self.config.challenge.max_per_session:
                    return self._finish(State.INCONCLUSIVE, "challenge_expired")
                return self._issue_challenge(previous=self.challenge.kind)
            else:
                return self._set(State.CHALLENGE_VERIFYING, "challenge", STATUS[State.CHALLENGE_VERIFYING],
                                 prompt=self.challenge.prompt)

        identity = self.identity.verdict() if self.identity_required else "match"
        if not self.temporal.sufficient() or identity == "insufficient" or passive == "insufficient":
            state = State.IDENTITY_VERIFYING if identity == "insufficient" else State.LIVENESS_VERIFYING
            return self._set(state)
        if identity != "match":
            return self._set(State.IDENTITY_VERIFYING, "identity_uncertain")

        if self.challenge_passed:
            return self._finish(State.VERIFIED, "challenge_passed")
        if passive == "live" and evidence.natural_cue and not self.needs_challenge:
            return self._finish(State.VERIFIED, "passive_and_temporal")
        if not self.challenges_enabled:
            return self._set(State.LIVENESS_VERIFYING, "liveness_uncertain")
        if self.challenge is None:
            # Explicit doubt (screen cues, planar motion, camera) asks at once; otherwise give a
            # natural cue (blink, micro-motion) a moment to appear, so challenges stay the exception.
            waited_ms = (self.clock() - self.started_at) * 1000.0
            if self.needs_challenge or waited_ms >= self.config.temporal.natural_cue_wait_ms:
                return self._issue_challenge()
            return self._set(State.LIVENESS_VERIFYING, "awaiting_natural_cue")
        return self._set(State.LIVENESS_VERIFYING, "liveness_uncertain")

    # --- helpers ----------------------------------------------------------------------
    def _passive_verdict(self, obs: FrameObservation) -> str:
        cfg = self.config.passive
        result = obs.passive
        if result.disagreement > cfg.max_disagreement:
            return "uncertain"
        if result.p_real_min >= cfg.frame_live:
            return "live"
        if max(result.p_real_v2, result.p_real_v1se) < cfg.frame_spoof:
            return "spoof"
        return "uncertain"

    def _issue_challenge(self, previous: str | None = None) -> Decision:
        now = self.clock()
        self.challenge = self.verifier.issue(self.session_id, self.track_epoch, self.recent, now,
                                             self.temporal.blinks, self.temporal.nonrigid_pairs, previous)
        self.challenges_issued += 1
        self.deadline = max(self.deadline, now + self.config.session.challenge_extension_ms / 1000.0)
        return self._set(State.CHALLENGE_REQUIRED, "challenge", STATUS[State.CHALLENGE_REQUIRED],
                         prompt=self.challenge.prompt)

    def _reset_track(self, reason: str):
        self.track_epoch += 1
        self.identity.reset()
        self.passive.reset()
        self.screen_spoof_frames = 0
        self.recent = []
        if reason != "multiple_faces":
            self.temporal.clear()
        if self.challenge is not None and self.challenge.result == "pending":
            self.challenge.result = "failed"
        self.challenge_passed = False

    def _timeout(self) -> Decision:
        if not self.face_seen or not self.usable_frames:
            return self._finish(State.TIMEOUT, "no_usable_face" if self.face_seen else "no_face")
        if self.identity_required and self.identity.verdict() != "match":
            return self._finish(State.INCONCLUSIVE, "identity_not_confirmed")
        return self._finish(State.INCONCLUSIVE, "liveness_not_confirmed")

    def _set(self, state: State, reason: str = "", status: str | None = None, prompt: str | None = None) -> Decision:
        self.state = state
        self.decision = Decision(state, reason, status or STATUS.get(state, ""), prompt, self.metrics())
        return self.decision

    def _finish(self, state: State, reason: str) -> Decision:
        status = STATUS[state]
        if state is State.REJECTED and reason.startswith(("presentation_attack", "virtual_camera", "camera_integrity")):
            status = "Presentation attack suspected"
        return self._set(state, reason, status)

    def metrics(self) -> dict:
        evidence = self.temporal.evidence()
        elapsed = (self.clock() - self.started_at) * 1000.0 if self.started_at is not None else 0.0
        return {
            "elapsed_ms": round(elapsed, 1),
            "usable_frames": self.usable_frames,
            "temporal_frames": evidence.frames,
            "window_ms": round(evidence.window_ms, 1),
            "identity_median": None if self.identity.median is None else round(self.identity.median, 3),
            "identity_frames": len(self.identity.scores),
            "passive_frames": self.passive.frames,
            "passive_median": round(float(np.median(self.passive.live_scores)), 3) if self.passive.live_scores else None,
            "natural_cue": evidence.natural_cue,
            "blink": evidence.blink,
            "nonrigid": evidence.nonrigid,
            "challenge": None if self.challenge is None else {"kind": self.challenge.kind,
                                                              "result": self.challenge.result},
            "needs_challenge": sorted(self.needs_challenge),
            "track_resets": self.temporal.resets,
            "stale_frames": self.temporal.stale_frames,
            "camera": None if self.camera_trust is None else self.camera_trust.status,
        }
