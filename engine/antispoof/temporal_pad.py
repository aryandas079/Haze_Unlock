"""Layer 4: session-based temporal liveness over consecutive fresh frames.

What it can establish:
  * frame integrity: strictly increasing monotonic timestamps and sequence numbers, no
    stale frames, no repeated frames, no long gaps (each resets or fails the session);
  * a continuous face track: the box moves plausibly and the identity embedding stays
    consistent between frames, so evidence never carries over to a different person;
  * natural motion cues: blinks (eye aspect ratio and blendshapes), expression changes,
    and non-rigid landmark motion that a single planar homography cannot explain;
  * planar motion: a face that moves a lot but fits a homography almost exactly behaves
    like a flat photo or screen;
  * background coupling: the surroundings of the face moving with it, as with a handheld
    photo or phone.

What it cannot establish alone: a replayed video of the real user shows blinks and
non-rigid motion. Replay attacks are handled by passive PAD, screen cues and the
randomised challenge.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np

from engine.hazepad_config import TemporalConfig
from engine.observation import (LEFT_CHEEK_EDGE, RIGHT_CHEEK_EDGE, STABLE_POINTS, FrameObservation)

# Eye aspect ratio landmark sets (upper, lower, corners) for each eye.
_EYES = (((159, 160, 161), (145, 144, 163), (33, 133)),
         ((386, 387, 385), (374, 373, 380), (362, 263)))
_EXPRESSION_KEYS = ("mouthSmileLeft", "mouthSmileRight", "jawOpen", "browInnerUp", "mouthPucker",
                    "eyeSquintLeft", "eyeSquintRight", "browDownLeft", "browDownRight", "mouthFunnel")


def eye_aspect_ratio(landmarks: np.ndarray) -> float:
    values = []
    for upper, lower, corners in _EYES:
        vertical = np.mean([np.linalg.norm(landmarks[u, :2] - landmarks[d, :2]) for u, d in zip(upper, lower)])
        horizontal = np.linalg.norm(landmarks[corners[0], :2] - landmarks[corners[1], :2])
        values.append(vertical / (horizontal + 1e-6))
    return float(np.mean(values))


def face_width(landmarks: np.ndarray) -> float:
    return float(np.linalg.norm(landmarks[LEFT_CHEEK_EDGE, :2] - landmarks[RIGHT_CHEEK_EDGE, :2]))


def planar_fit(previous: np.ndarray, current: np.ndarray, width: float) -> tuple[float, float]:
    """(median motion, median residual after the best homography), in face widths."""
    motion = float(np.median(np.linalg.norm(current - previous, axis=1))) / width
    homography, _ = cv2.findHomography(previous.astype(np.float64), current.astype(np.float64), 0)
    if homography is None:
        return motion, float("inf")
    projected = cv2.perspectiveTransform(previous.reshape(-1, 1, 2).astype(np.float64), homography).reshape(-1, 2)
    residual = float(np.median(np.linalg.norm(projected - current, axis=1))) / width
    return motion, residual


def flow_coupling(previous: np.ndarray, current: np.ndarray, face, scale: float) -> float | None:
    """How much the face's surroundings (sides and top) move with the face (0 static .. 1 together)."""
    flow = cv2.calcOpticalFlowFarneback(previous, current, None, 0.5, 2, 9, 2, 5, 1.1, 0)
    height, width = current.shape[:2]
    x, y, w, h = (float(v) * scale for v in face[:4])
    x1, y1, x2, y2 = int(max(0, x)), int(max(0, y)), int(min(width, x + w)), int(min(height, y + h))
    if x2 - x1 < 6 or y2 - y1 < 6:
        return None
    face_flow = flow[y1:y2, x1:x2].reshape(-1, 2).mean(axis=0)
    magnitude = float(np.linalg.norm(face_flow))
    if magnitude < 0.8:  # not enough motion to judge
        return None
    mask = np.zeros((height, width), bool)
    mx, my = int(w * 0.8), int(h * 0.6)
    mask[max(0, y1 - my):y2, max(0, x1 - mx):min(width, x2 + mx)] = True  # sides and top, not below
    mask[y1:y2, x1:x2] = False
    if mask.sum() < 30:
        return None
    ring_flow = flow[mask].mean(axis=0)
    return float(np.clip(np.dot(ring_flow, face_flow) / (magnitude ** 2), 0.0, 1.5))


@dataclass
class TemporalStep:
    accepted: bool
    reset: str | None = None             # evidence was cleared for this reason
    integrity_failure: str | None = None  # critical: the session must not verify
    stale: bool = False


@dataclass
class TemporalEvidence:
    frames: int
    window_ms: float
    blink: bool
    expression: bool
    nonrigid: bool
    frozen: bool
    planar_pairs: int
    coupled_pairs: int
    max_residual: float

    @property
    def natural_cue(self) -> bool:
        return self.blink or self.expression or self.nonrigid

    @property
    def planar_suspected(self) -> bool:
        return self.planar_pairs >= 2 and not self.nonrigid

    @property
    def planar_spoof(self) -> bool:
        return self.planar_pairs >= 4 and not (self.nonrigid or self.blink or self.expression)

    @property
    def handheld_suspected(self) -> bool:
        return self.coupled_pairs >= 2


class TemporalLiveness:
    def __init__(self, config: TemporalConfig, track_continuity: float = 0.40):
        self.config = config
        self.track_continuity = track_continuity
        self._last_seq = -1
        self._last_time = None
        self._last_digest = None
        self._duplicates = 0
        self.stale_frames = 0
        self.resets = 0
        self.clear()

    def clear(self):
        self.frames: deque = deque(maxlen=48)
        self.ear: list[float] = []
        self.blinks = 0
        self._ear_low = False
        self._blink_low = False
        self.blendshape_min: dict[str, float] = {}
        self.blendshape_max: dict[str, float] = {}
        self.planar_pairs = 0
        self.coupled_pairs = 0
        self.max_residual = 0.0
        self.max_motion = 0.0
        self.nonrigid_pairs = 0
        self._prev = None

    def _reset(self, reason: str) -> TemporalStep:
        self.clear()
        self.resets += 1
        return TemporalStep(False, reset=reason)

    def add(self, obs: FrameObservation) -> TemporalStep:
        cfg = self.config
        # Integrity: sequence and capture time must strictly increase; repeats are suspicious.
        if obs.seq <= self._last_seq or (self._last_time is not None and obs.captured_at <= self._last_time):
            return TemporalStep(False, integrity_failure="frame_order")
        gap_ms = None if self._last_time is None else (obs.captured_at - self._last_time) * 1000.0
        self._last_seq, self._last_time = obs.seq, obs.captured_at
        if self._last_digest is not None and obs.frame_digest == self._last_digest:
            self._duplicates += 1
            if self._duplicates >= cfg.duplicate_frames_to_reject:
                return TemporalStep(False, integrity_failure="repeated_frames")
            return TemporalStep(False, stale=True)
        self._duplicates = 0
        self._last_digest = obs.frame_digest
        if (obs.analyzed_at - obs.captured_at) * 1000.0 > cfg.max_frame_age_ms:
            self.stale_frames += 1
            return TemporalStep(False, stale=True)
        if gap_ms is not None and gap_ms > cfg.max_frame_gap_ms:
            step = self._reset("camera_gap")
            self._remember(obs)
            return step
        if not obs.usable or obs.landmarks is None:
            return TemporalStep(False)
        if self._prev is not None and (obs.captured_at - self._prev.captured_at) * 1000.0 > cfg.max_face_gap_ms:
            # The face was gone or unusable for too long while frames kept arriving. Whatever
            # comes back (even at the same place, with a similar face) must earn fresh evidence.
            step = self._reset("face_lost")
            self._remember(obs)
            return step

        if self._prev is not None:
            prev = self._prev
            px, py, pw, ph = (float(v) for v in prev.face[:4])
            x, y, w, h = (float(v) for v in obs.face[:4])
            shift = np.hypot((x + w / 2) - (px + pw / 2), (y + h / 2) - (py + ph / 2)) / max(pw, 1.0)
            size = max(w, pw) / max(1.0, min(w, pw))
            if shift > 0.5 or size > 1.5:
                step = self._reset("track_lost")
                self._remember(obs)
                return step
            if prev.embedding is not None and obs.embedding is not None:
                if float(np.dot(prev.embedding, obs.embedding)) < self.track_continuity:
                    step = self._reset("person_changed")
                    self._remember(obs)
                    return step
        self._remember(obs)
        return TemporalStep(True)

    def _remember(self, obs: FrameObservation):
        if not obs.usable or obs.landmarks is None:
            return
        cfg = self.config
        self.frames.append(obs)
        landmarks = obs.landmarks
        width = face_width(landmarks)

        # Blinks: eye aspect ratio and blendshapes are two views of one event. Either can see the
        # eyes close; the blink counts once, when every signal that saw them close sees them open.
        ear = eye_aspect_ratio(landmarks)
        self.ear.append(ear)
        baseline = float(np.percentile(self.ear, 80)) if len(self.ear) >= 3 else ear
        shapes = obs.blendshapes or {}
        has_shapes = "eyeBlinkLeft" in shapes or "eyeBlinkRight" in shapes
        blink_level = max(shapes.get("eyeBlinkLeft", 0.0), shapes.get("eyeBlinkRight", 0.0))
        if ear < 0.70 * baseline:
            self._ear_low = True
        if has_shapes and blink_level > 0.55:
            self._blink_low = True
        ear_open = ear > 0.85 * baseline
        shapes_open = not has_shapes or blink_level < 0.25
        if (self._ear_low or self._blink_low) and (ear_open or not self._ear_low) \
                and (shapes_open or not self._blink_low):
            self._ear_low = self._blink_low = False
            self.blinks += 1
        for key in _EXPRESSION_KEYS:
            if key in shapes:
                value = float(shapes[key])
                self.blendshape_min[key] = min(self.blendshape_min.get(key, value), value)
                self.blendshape_max[key] = max(self.blendshape_max.get(key, value), value)

        # Compare with the oldest frame still inside ~600 ms to accumulate parallax.
        if len(self.frames) >= 2 and width > 1:
            current = landmarks[list(STABLE_POINTS), :2]
            reference = None
            for old in self.frames:
                if obs.captured_at - old.captured_at <= 0.6:
                    reference = old
                    break
            if reference is not None and reference is not obs:
                motion, residual = planar_fit(reference.landmarks[list(STABLE_POINTS), :2], current, width)
                if motion <= cfg.max_motion:
                    self.max_motion = max(self.max_motion, motion)
                    if np.isfinite(residual):
                        self.max_residual = max(self.max_residual, residual)
                        if residual >= cfg.min_nonrigid_residual and motion >= cfg.min_motion:
                            self.nonrigid_pairs += 1
                        if motion >= 0.06 and residual < 0.4 * cfg.min_nonrigid_residual:
                            self.planar_pairs += 1
            previous = self.frames[-2]
            if previous.thumbnail is not None and obs.thumbnail is not None \
                    and previous.thumbnail.shape == obs.thumbnail.shape:
                if obs.frame_width > 0:
                    scale = obs.thumbnail.shape[1] / float(obs.frame_width)
                    coupling = flow_coupling(previous.thumbnail, obs.thumbnail, obs.face, scale)
                    if coupling is not None and coupling >= cfg.max_coupled_background_ratio:
                        self.coupled_pairs += 1
        self._prev = obs

    def evidence(self) -> TemporalEvidence:
        frames = len(self.frames)
        window = (self.frames[-1].captured_at - self.frames[0].captured_at) * 1000.0 if frames >= 2 else 0.0
        expression = any(self.blendshape_max[k] - self.blendshape_min[k] >= 0.25 for k in self.blendshape_max)
        frozen = frames >= self.config.min_frames and self.max_motion < self.config.min_motion \
            and not self.blinks and not expression
        return TemporalEvidence(frames, window, self.blinks > 0, expression, self.nonrigid_pairs >= 2, frozen,
                                self.planar_pairs, self.coupled_pairs, self.max_residual)

    def sufficient(self) -> bool:
        evidence = self.evidence()
        return evidence.frames >= self.config.min_frames and evidence.window_ms >= self.config.min_window_ms
