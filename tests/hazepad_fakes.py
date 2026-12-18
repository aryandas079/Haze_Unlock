"""Synthetic observations for HazePAD tests (no camera, no models).

A 3-D point cloud stands in for the 478 MediaPipe landmarks. Rotating it produces real
parallax, which a single homography cannot explain; a flat copy of the same points (z = 0)
behaves like a printed photo or a screen: its motion is an exact homography.
"""
from __future__ import annotations

import hashlib
import itertools

import numpy as np

from engine.observation import (FrameObservation, HeadPose, PassiveResult, QualityReport, ScreenResult)

_counter = itertools.count(1)


def face_model(flat: bool = False, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    x = rng.uniform(-0.95, 0.95, 478)
    y = rng.uniform(-1.2, 1.2, 478)
    inside = 1.0 - x ** 2 - (y / 1.3) ** 2
    z = np.sqrt(np.clip(inside, 0.02, None)) * 0.9
    points = np.column_stack([x, y, z])
    points[234] = (-1.0, 0.0, 0.25)   # subject's right cheek edge (image left)
    points[454] = (1.0, 0.0, 0.25)
    points[10] = (0.0, -1.25, 0.35)   # forehead
    points[152] = (0.0, 1.25, 0.35)   # chin
    points[1] = (0.0, 0.1, 1.05)      # nose tip
    # Eyes: upper (159,160,161 / 386,387,385), lower (145,144,163 / 374,373,380), corners.
    for upper, lower, corners, cx in (((159, 160, 161), (145, 144, 163), (33, 133), -0.4),
                                      ((386, 387, 385), (374, 373, 380), (362, 263), 0.4)):
        points[corners[0]] = (cx - 0.18, -0.35, 0.6)
        points[corners[1]] = (cx + 0.18, -0.35, 0.6)
        for k, (u, d) in enumerate(zip(upper, lower)):
            offset = (k - 1) * 0.08
            points[u] = (cx + offset, -0.42, 0.62)
            points[d] = (cx + offset, -0.28, 0.62)
    if flat:
        points[:, 2] = 0.0
    return points


def project(model: np.ndarray, yaw: float = 0.0, pitch: float = 0.0, scale: float = 110.0,
            center=(320.0, 240.0), eye_open: float = 1.0) -> np.ndarray:
    pts = model.copy()
    if eye_open != 1.0:
        for upper, lower in (((159, 160, 161), (145, 144, 163)), ((386, 387, 385), (374, 373, 380))):
            for u, d in zip(upper, lower):
                mid = (pts[u, 1] + pts[d, 1]) / 2.0
                half = (pts[d, 1] - pts[u, 1]) / 2.0 * eye_open
                pts[u, 1], pts[d, 1] = mid - half, mid + half
    a, b = np.radians(yaw), np.radians(pitch)
    ry = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    rx = np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
    rotated = pts @ (rx @ ry).T
    depth = 6.0 + rotated[:, 2:3]
    xy = rotated[:, :2] * (6.0 / depth) * scale + np.asarray(center)
    out = np.column_stack([xy, rotated[:, 2] * scale])
    return out.astype(np.float32)


def embedding(seed: int = 1) -> np.ndarray:
    vector = np.random.default_rng(seed).normal(size=128).astype(np.float32)
    return vector / np.linalg.norm(vector)


def near(base: np.ndarray, similarity: float, seed: int = 0) -> np.ndarray:
    """A unit vector with roughly the given cosine similarity to base."""
    noise = np.random.default_rng(seed).normal(size=base.shape[0]).astype(np.float32)
    noise -= noise.dot(base) * base
    noise /= np.linalg.norm(noise)
    out = similarity * base + np.sqrt(max(0.0, 1 - similarity ** 2)) * noise
    return (out / np.linalg.norm(out)).astype(np.float32)


class Stream:
    """Generates consecutive observations with fresh, increasing timestamps."""

    def __init__(self, start: float = 100.0, step: float = 0.1, identity: np.ndarray | None = None):
        self.t = start
        self.step = step
        self.seq = 0
        self.identity = identity if identity is not None else embedding(1)

    def obs(self, *, model=None, yaw=0.0, pitch=0.0, eye_open=1.0, p_real=(0.98, 0.97), screen=0.05,
            identity_score=0.8, embedding_vec=None, blendshapes=None, quality_ok=True, errors=(),
            face_present=True, landmarks=True, digest=None, age=0.02, advance=True,
            shift=(0.0, 0.0), faces=1) -> FrameObservation:
        if advance:
            self.seq += 1
            self.t += self.step
        model = face_model() if model is None else model
        center = (320.0 + shift[0], 240.0 + shift[1])
        lm = project(model, yaw, pitch, center=center, eye_open=eye_open) if landmarks else None
        digest = digest if digest is not None else hashlib.blake2b(
            f"{self.seq}-{next(_counter)}".encode(), digest_size=16).digest()
        obs = FrameObservation(self.seq, self.t, self.t + age, digest, None, frame_width=640)
        if not face_present:
            obs.faces = 0
            obs.quality = QualityReport(False, ("face_unclear",))
            return obs
        obs.faces = faces
        obs.face = np.array([center[0] - 110, center[1] - 140, 220, 280, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0.95],
                            dtype=np.float32)
        obs.quality = QualityReport(quality_ok, () if quality_ok else ("hold_still",), face_px=220,
                                    brightness=120, sharpness=80, detection_score=0.95, faces=faces)
        obs.landmarks = lm
        obs.blendshapes = blendshapes if blendshapes is not None else {"mouthSmileLeft": 0.05,
                                                                        "mouthSmileRight": 0.05}
        obs.pose = HeadPose(yaw, pitch, 0.0)
        obs.embedding = embedding_vec if embedding_vec is not None else self.identity
        obs.identity_score = identity_score
        obs.passive = None if p_real is None else PassiveResult(*p_real)
        obs.screen = ScreenResult(screen, {})
        obs.errors = tuple(errors)
        return obs


def live_sequence(stream: Stream, n: int = 12, model=None, amplitude: float = 6.0, **kw):
    """A real-looking face: small natural head motion (parallax) and one blink."""
    out = []
    for i in range(n):
        yaw = amplitude * np.sin(i * 0.9)
        pitch = 0.5 * amplitude * np.sin(i * 0.6)
        eye = 0.25 if i == n // 2 else 1.0
        out.append(stream.obs(model=model, yaw=yaw, pitch=pitch, eye_open=eye, **kw))
    return out
