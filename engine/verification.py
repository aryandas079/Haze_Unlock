"""One biometric attempt: frames in, a DecisionEngine verdict out. Camera-agnostic.

Windows sign-in (service/face_service.py), the desktop Test face screen (Desktop/camera.py)
and the command-line test (engine/test_live.py) all run attempts through this class, so the
same evidence rules apply everywhere.
"""
from __future__ import annotations

import secrets
import time

from engine import model_registry
from engine.decision_engine import Decision, DecisionEngine
from engine.face_pipeline import FramePipeline
from engine.identity_engine import IdentityEngine


class VerificationRun:
    def __init__(self, engine, profile: dict | None, *, identity_required: bool = True,
                 session_id: str | None = None, challenges: bool | None = None, clock=time.monotonic):
        self.engine = engine
        self.config = engine.config
        self.clock = clock
        self.session_id = session_id or secrets.token_hex(16)
        self.decision_engine = DecisionEngine(self.config, self.session_id, identity_required=identity_required,
                                              challenges=challenges, clock=clock)
        self.setup_error = None
        identity = None
        if identity_required:
            embeddings = (profile or {}).get("embeddings")
            if not embeddings:
                self.setup_error = "no_enrolled_profile"
            else:
                try:
                    identity = IdentityEngine(embeddings, self.config.identity)
                except ValueError:
                    self.setup_error = "invalid_profile"
        passive = None
        try:
            passive = engine.passive_pad()
        except model_registry.ModelIntegrityError:
            self.setup_error = self.setup_error or "anti_spoofing_models_unavailable"
        if not engine.landmarker_available:
            self.setup_error = self.setup_error or "landmarker_unavailable"
        self.pipeline = FramePipeline(engine, self.config, passive, identity)
        self.frames = 0
        self.last_observation = None
        self.stage_ms: dict[str, list[float]] = {}

    @property
    def decision(self) -> Decision:
        return self.decision_engine.decision

    def start(self) -> Decision:
        self.decision_engine.start()
        if self.setup_error:
            return self.decision_engine.fail(self.setup_error)
        return self.decision

    def camera_ready(self, trust) -> Decision:
        return self.decision_engine.camera_ready(trust)

    def fail(self, reason: str) -> Decision:
        return self.decision_engine.fail(reason)

    def tick(self) -> Decision:
        return self.decision_engine.tick()

    def abandon_if_no_face(self) -> Decision:
        return self.decision_engine.abandon_if_no_face()

    def feed(self, image, seq: int, captured_at: float) -> Decision:
        if self.decision.terminal:
            return self.decision
        observation = self.pipeline.analyze(image, seq, captured_at, need_identity=True, need_passive=True,
                                            now=self.clock())
        self.frames += 1
        for stage, value in self.pipeline.timings.items():
            self.stage_ms.setdefault(stage, []).append(value)
        self.last_observation = observation
        return self.decision_engine.observe(observation)

    def timing_summary(self) -> dict:
        import numpy as np
        return {stage: {"median_ms": round(float(np.median(v)), 1), "p95_ms": round(float(np.percentile(v, 95)), 1),
                        "n": len(v)} for stage, v in self.stage_ms.items() if v}
