"""Per-frame analysis shared by enrolment, testing and Windows authentication.

One FramePipeline turns a camera frame into a FrameObservation: detection, landmarks,
head pose, quality, identity embedding, passive PAD and screen cues. Expensive layers run
only on frames that pass the quality gate. Any component failure is recorded in
observation.errors, which makes the frame unusable (fail closed).
"""
from __future__ import annotations

import hashlib
import logging
import time

import cv2
import numpy as np

from engine import quality_assessment
from engine.antispoof.passive_pad import PassivePAD
from engine.antispoof.screen_analysis import ScreenAnalyzer
from engine.hazepad_config import HazePadConfig
from engine.identity_engine import IdentityEngine, normalize
from engine.observation import FrameObservation

log = logging.getLogger("hazepad.pipeline")
THUMB_WIDTH = 160
# Below this mean frame brightness the embedding is taken from the CLAHE-enhanced frame.
# Enrolment and verification use the same rule, so templates and queries stay comparable.
ENHANCE_BELOW = 70.0


def frame_digest(frame: np.ndarray) -> tuple[bytes, np.ndarray]:
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    height, width = gray.shape[:2]
    thumb = cv2.resize(gray, (THUMB_WIDTH, max(1, round(height * THUMB_WIDTH / width))), interpolation=cv2.INTER_AREA)
    return hashlib.blake2b(thumb.tobytes(), digest_size=16).digest(), thumb


class FramePipeline:
    def __init__(self, engine, config: HazePadConfig, passive: PassivePAD | None,
                 identity: IdentityEngine | None = None, screen: ScreenAnalyzer | None = None):
        self.engine = engine            # FaceEngine: detector, recognizer, landmarker
        self.config = config
        self.passive = passive
        self.identity = identity
        self.screen = screen or ScreenAnalyzer()
        self.timings: dict[str, float] = {}

    def _time(self, name: str, start: float):
        self.timings[name] = (time.perf_counter() - start) * 1000.0

    def analyze(self, frame: np.ndarray, seq: int, captured_at: float, *, need_identity: bool = True,
                need_passive: bool = True, now: float | None = None) -> FrameObservation:
        analyzed_at = time.monotonic() if now is None else now
        self.timings = {}
        start = time.perf_counter()
        digest, thumb = frame_digest(frame)
        obs = FrameObservation(seq, captured_at, analyzed_at, digest, thumb, frame_width=frame.shape[1])
        errors = []

        t = time.perf_counter()
        try:
            faces = self.engine.detect_faces(frame)
        except Exception as exc:  # a broken detector must never look like "no spoof"
            obs.errors = (f"detector:{type(exc).__name__}",)
            return obs
        self._time("detect", t)
        obs.faces = 0 if faces is None else len(faces)
        if not obs.faces:
            obs.quality = quality_assessment.assess(frame, None, None, None, None, self.config.quality)
            return obs
        face = faces[0]
        obs.face = face

        t = time.perf_counter()
        try:
            landmarks, blendshapes = self.engine.landmarks_for(frame, face)
        except Exception as exc:
            landmarks, blendshapes = None, None
            errors.append(f"landmarker:{type(exc).__name__}")
        self._time("landmarks", t)
        obs.landmarks, obs.blendshapes = landmarks, blendshapes
        obs.pose = quality_assessment.head_pose(landmarks) if landmarks is not None else None
        obs.quality = quality_assessment.assess(frame, face, faces, landmarks, obs.pose, self.config.quality)
        if not obs.quality.ok or errors:
            obs.errors = tuple(errors)
            return obs

        if need_identity:
            t = time.perf_counter()
            try:
                source = frame
                if float(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).mean()) < ENHANCE_BELOW:
                    source = self.engine.preprocess_lighting(frame)
                obs.embedding = normalize(self.engine.extract_features(source, face))
                if self.identity is not None:
                    obs.identity_score = self.identity.score(obs.embedding)
            except Exception as exc:
                errors.append(f"recognizer:{type(exc).__name__}")
            self._time("identity", t)

        if need_passive:
            t = time.perf_counter()
            if self.passive is None:
                errors.append("passive:unavailable")
            else:
                try:
                    obs.passive = self.passive.probabilities(frame, face)
                except Exception as exc:
                    errors.append(f"passive:{type(exc).__name__}")
            self._time("passive", t)
            t = time.perf_counter()
            try:
                obs.screen = self.screen.analyze(frame, face, landmarks)
            except Exception as exc:
                errors.append(f"screen:{type(exc).__name__}")
            self._time("screen", t)

        obs.errors = tuple(errors)
        self._time("total", start)
        return obs
