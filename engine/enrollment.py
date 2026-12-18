"""Guided, liveness-gated face enrolment shared by the desktop app and the command line.

An enrolment collects quality-checked SFace templates across seven verified actions
(straight, left, right, up, down, smile, neutral). Each action is checked from the head
pose or the expression blendshapes before a sample counts, and the whole session must
pass HazePAD liveness:

* passive anti-spoofing on every usable frame (two spoof frames abort the enrolment);
* screen and print cues (two strong frames abort);
* temporal evidence: the head turns must show 3-D parallax (a photo or screen turned in
  front of the camera stays planar), and a natural cue must be seen;
* track continuity: if a different face appears, all samples are discarded.

Samples must agree with each other (outlier and duplicate rejection) before anything is
saved. Nothing is written until the very end, and the old profile stays in place if the
enrolment is cancelled or fails (storage.save_profile replaces the file atomically).
Raw images are never stored.
"""
from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field

import numpy as np

from engine import model_registry
from engine.antispoof.passive_pad import PassiveAggregator
from engine.antispoof.temporal_pad import TemporalLiveness
from engine.face_pipeline import FramePipeline
from engine.identity_engine import TemplateSample, curate_templates

SMILE_MIN = 0.35
NEUTRAL_SMILE_MAX = 0.20
STRAIGHT_MAX_DEG = 12.0
TURN_MIN_DEG = 10.0
TILT_MIN_DEG = 8.0
PASSIVE_MAX_DEG = 15.0
MIN_KEPT_TEMPLATES = 18
SAMPLE_INTERVAL_S = 0.35
STEP_PAUSE_S = 0.45
WITHIN_STEP_DUPLICATE = 0.992


def _smile(obs) -> float | None:
    shapes = obs.blendshapes
    if not shapes or "mouthSmileLeft" not in shapes:
        return None
    return (shapes.get("mouthSmileLeft", 0.0) + shapes.get("mouthSmileRight", 0.0)) / 2.0


def _straight(pose) -> bool:
    return abs(pose.yaw) <= STRAIGHT_MAX_DEG and abs(pose.pitch) <= STRAIGHT_MAX_DEG


def _check_straight(obs):
    return (True, "") if _straight(obs.pose) else (False, "Look straight at the camera")


def _check_left(obs):
    # HeadPose.yaw is positive when the subject turns to their own left.
    return (True, "") if obs.pose.yaw >= TURN_MIN_DEG else (False, "Turn your head a little more to your left")


def _check_right(obs):
    return (True, "") if obs.pose.yaw <= -TURN_MIN_DEG else (False, "Turn your head a little more to your right")


def _check_up(obs):
    return (True, "") if obs.pose.pitch >= TILT_MIN_DEG else (False, "Tilt your head up a little more")


def _check_down(obs):
    return (True, "") if obs.pose.pitch <= -TILT_MIN_DEG else (False, "Tilt your head down a little more")


def _check_smile(obs):
    smile = _smile(obs)
    if smile is None:
        return False, "Expression tracking unavailable"
    if abs(obs.pose.yaw) > 20 or abs(obs.pose.pitch) > 20:
        return False, "Face the camera and smile"
    return (True, "") if smile >= SMILE_MIN else (False, "Smile naturally")


def _check_neutral(obs):
    smile = _smile(obs)
    if smile is None:
        return False, "Expression tracking unavailable"
    if not _straight(obs.pose):
        return False, "Look straight at the camera"
    return (True, "") if smile <= NEUTRAL_SMILE_MAX else (False, "Relax your face")


@dataclass(frozen=True)
class EnrollStep:
    key: str
    name: str
    instruction: str
    short: str
    target: int
    check: object = field(compare=False, repr=False)


ENROLL_STEPS = (
    EnrollStep("straight", "LOOK STRAIGHT", "Look directly at the camera", "Look straight ahead", 7, _check_straight),
    EnrollStep("left", "TURN SLIGHTLY LEFT", "Turn your head slightly to your LEFT", "Turn slightly left", 4, _check_left),
    EnrollStep("right", "TURN SLIGHTLY RIGHT", "Turn your head slightly to your RIGHT", "Turn slightly right", 4,
               _check_right),
    EnrollStep("up", "TILT HEAD UP", "Tilt your head slightly UP", "Tilt up", 3, _check_up),
    EnrollStep("down", "TILT HEAD DOWN", "Tilt your head slightly DOWN", "Tilt down", 3, _check_down),
    EnrollStep("smile", "SMILE NATURALLY", "Smile naturally", "Smile", 3, _check_smile),
    EnrollStep("neutral", "NEUTRAL EXPRESSION", "Return to neutral face expression", "Relax your face", 2,
               _check_neutral),
)
TOTAL_SAMPLES = sum(step.target for step in ENROLL_STEPS)


class EnrollmentError(RuntimeError):
    pass


@dataclass
class EnrollmentUpdate:
    message: str
    step: int
    samples: int
    total: int
    done: bool = False
    failed: bool = False
    face: np.ndarray | None = None
    reason: str = ""


class EnrollmentSession:
    """Feed frames with feed(); the session ends with finish() or an EnrollmentError."""

    def __init__(self, engine, *, clock=time.monotonic, sample_interval: float = SAMPLE_INTERVAL_S,
                 step_pause: float = STEP_PAUSE_S):
        self.engine = engine
        self.config = engine.config
        self.clock = clock
        self.sample_interval = sample_interval
        self.step_pause = step_pause
        if not engine.landmarker_available:
            raise EnrollmentError("Face landmark model unavailable; enrolment needs it for liveness checks.")
        try:
            passive = engine.passive_pad()
        except model_registry.ModelIntegrityError as exc:
            raise EnrollmentError(str(exc)) from exc
        self.passive_pad = passive
        self.pipeline = FramePipeline(engine, self.config, passive, identity=None)
        self.session_id = secrets.token_hex(16)
        self._restart()
        self.restarts = 0
        self.stats = {"frames": 0, "usable": 0, "rejected_pose": 0, "rejected_quality": 0,
                      "rejected_inconsistent": 0, "rejected_duplicate": 0}

    def _restart(self):
        self.temporal = TemporalLiveness(self.config.temporal, self.config.identity.track_continuity)
        self.passive = PassiveAggregator(self.config.passive)
        self.samples: list[TemplateSample] = []
        self.index = 0
        self.count = 0
        self.next_sample = 0.0
        self.screen_spoof_frames = 0
        self.natural_cue_seen = False
        self.parallax_seen = False
        self.anchor: np.ndarray | None = None
        self._last_seq = 0

    @property
    def total(self) -> int:
        return TOTAL_SAMPLES

    @property
    def complete(self) -> bool:
        return self.index >= len(ENROLL_STEPS)

    def _update(self, message, face=None, **extra) -> EnrollmentUpdate:
        return EnrollmentUpdate(message, self.index, len(self.samples), TOTAL_SAMPLES, face=face, **extra)

    def feed(self, frame: np.ndarray, seq: int, captured_at: float) -> EnrollmentUpdate:
        """Analyse one camera frame. Raises EnrollmentError when the enrolment must stop."""
        if self.complete:
            return self._update("Face captured. Saving…", done=True)
        now = self.clock()
        obs = self.pipeline.analyze(frame, seq, captured_at, need_identity=True, need_passive=True, now=now)
        self.stats["frames"] += 1

        step = self.temporal.add(obs)
        if step.integrity_failure:
            raise EnrollmentError("The camera feed looks replayed or frozen. Enrolment stopped.")
        if step.reset == "person_changed":
            self.restarts += 1
            self._restart()
            return self._update("A different face appeared. Starting again.", reason="person_changed")
        if step.stale:
            return self._update("Hold still")
        if obs.errors:
            if any(error.endswith(":unavailable") for error in obs.errors):
                raise EnrollmentError("An anti-spoofing component is unavailable. Enrolment stopped.")
            return self._update("Scanning face")
        if obs.face is None:
            return self._update("Center your face in the frame")
        quality = obs.quality
        if quality is None or not quality.ok:
            self.stats["rejected_quality"] += 1
            from engine.decision_engine import QUALITY_STATUS
            reason = quality.status if quality else "face_unclear"
            return self._update(QUALITY_STATUS.get(reason, "Scanning face"), face=obs.face, reason=reason)
        self.stats["usable"] += 1

        # Liveness evidence across the whole enrolment. The passive models are trained on
        # near-frontal faces, so only those frames are scored (turned frames would only add noise).
        if abs(obs.pose.yaw) <= PASSIVE_MAX_DEG and abs(obs.pose.pitch) <= PASSIVE_MAX_DEG:
            verdict = None if obs.passive is None else self.passive_pad.frame_verdict(obs.passive)
            self.passive.add(obs.passive, verdict)
            if self.passive.verdict() == "spoof":
                raise EnrollmentError("Presentation attack suspected. Enrolment stopped.")
        if obs.screen is not None and obs.screen.suspicion >= self.config.screen.suspicion_reject:
            self.screen_spoof_frames += 1
            if self.screen_spoof_frames >= 2:
                raise EnrollmentError("Presentation attack suspected. Enrolment stopped.")
        evidence = self.temporal.evidence()
        self.natural_cue_seen = self.natural_cue_seen or evidence.natural_cue
        # Head turns must show 3-D parallax; a photo or screen turned in front of the camera stays planar.
        self.parallax_seen = self.parallax_seen or evidence.nonrigid

        current = ENROLL_STEPS[self.index]
        ok, hint = current.check(obs)
        if not ok:
            self.stats["rejected_pose"] += 1
            return self._update(hint, face=obs.face)
        if now < self.next_sample:
            return self._update(current.short, face=obs.face)
        embedding = obs.embedding
        if embedding is None:
            return self._update("Scanning face", face=obs.face)
        if self.anchor is not None and float(np.dot(self.anchor, embedding)) < self.config.identity.track_continuity:
            self.stats["rejected_inconsistent"] += 1
            return self._update("Keep your face in view", face=obs.face)
        same_step = [s.embedding for s in self.samples if s.label == current.key]
        if same_step and max(float(np.dot(e, embedding)) for e in same_step) >= WITHIN_STEP_DUPLICATE:
            self.stats["rejected_duplicate"] += 1
            return self._update(current.short, face=obs.face)

        quality_score = float(min(1.0, quality.sharpness / 120.0) * 0.5 + min(1.0, quality.face_px / 200.0) * 0.5)
        self.samples.append(TemplateSample(embedding.copy(), current.key, quality_score))
        if current.key == "straight":
            straight = np.mean([s.embedding for s in self.samples if s.label == "straight"], axis=0)
            self.anchor = straight / max(1e-9, float(np.linalg.norm(straight)))
        self.next_sample = now + self.sample_interval
        self.count += 1
        if self.count >= current.target:
            self.index += 1
            self.count = 0
            self.next_sample += self.step_pause
        if self.complete:
            return self._update("Face captured. Saving…", face=obs.face, done=True)
        return self._update(ENROLL_STEPS[self.index].short, face=obs.face)

    def liveness_summary(self) -> dict:
        return {"passive": self.passive.verdict(), "passive_frames": self.passive.frames,
                "natural_cue": self.natural_cue_seen, "parallax": self.parallax_seen,
                "screen_spoof_frames": self.screen_spoof_frames, "restarts": self.restarts}

    def finish(self) -> tuple[list[TemplateSample], dict]:
        """Curate the samples and confirm liveness. Raises EnrollmentError when not acceptable."""
        if not self.complete:
            raise EnrollmentError("Enrolment is not complete.")
        liveness = self.liveness_summary()
        if liveness["passive"] != "live" or not liveness["natural_cue"] or not liveness["parallax"]:
            raise EnrollmentError("Liveness could not be confirmed. Use even lighting, face the camera "
                                  "directly and try again.")
        kept, report = curate_templates(self.samples, min_consistency=self.config.identity.track_continuity)
        if len(kept) < MIN_KEPT_TEMPLATES:
            raise EnrollmentError("The captured samples were inconsistent. Please try again.")
        report = dict(report, captured=len(self.samples), kept=len(kept), liveness=liveness,
                      stats=dict(self.stats))
        return kept, report


def save_enrollment(username: str, samples: list[TemplateSample], report: dict, sid: str | None = None):
    """Write the curated templates atomically (the previous profile stays on any failure)."""
    from engine.storage import save_profile
    metadata = {"enrollment": {k: report[k] for k in ("captured", "kept", "outliers", "duplicates")
                               if k in report},
                "steps": [step.key for step in ENROLL_STEPS], "created_with": "hazepad-2"}
    return save_profile(username, [s.embedding for s in samples], labels=[s.label for s in samples],
                        qualities=[s.quality for s in samples], metadata=metadata, sid=sid)
