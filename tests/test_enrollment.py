"""Guided enrolment: verified actions, liveness gate, consistency checks, atomic save."""
import sys
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.enrollment import (ENROLL_STEPS, TOTAL_SAMPLES, EnrollmentError, EnrollmentSession,  # noqa: E402
                               save_enrollment)
from engine.hazepad_config import HazePadConfig  # noqa: E402
from engine.windows_auth import confirm_reenrollment, verify_windows_user  # noqa: E402
from hazepad_fakes import Stream, embedding, face_model, near  # noqa: E402

CFG = HazePadConfig()
POSES = {"straight": (0, 0, 0.05), "left": (18, 0, 0.05), "right": (-18, 0, 0.05), "up": (0, 14, 0.05),
         "down": (0, -14, 0.05), "smile": (0, 0, 0.6), "neutral": (0, 0, 0.05)}


class FakePad:
    def frame_verdict(self, result):
        if result.p_real_min >= CFG.passive.frame_live:
            return "live"
        if max(result.p_real_v2, result.p_real_v1se) < CFG.passive.frame_spoof:
            return "spoof"
        return "uncertain"


class FakeEngine:
    config = CFG
    landmarker_available = True

    def passive_pad(self):
        return FakePad()


class ScriptedPipeline:
    def __init__(self):
        self.next = None

    def analyze(self, frame, seq, captured_at, **kw):
        return self.next


class Harness:
    def __init__(self, flat=False, p_real=(0.97, 0.96), blendshapes=True):
        self.stream = Stream()
        self.session = EnrollmentSession(FakeEngine(), clock=lambda: self.stream.t, sample_interval=0.0,
                                         step_pause=0.0)
        self.pipeline = ScriptedPipeline()
        self.session.pipeline = self.pipeline
        self.model = face_model(flat=flat)
        self.p_real = p_real
        self.blendshapes = blendshapes
        self.base = embedding(11)
        self.i = 0

    def frame(self, key, **kw):
        yaw, pitch, smile = POSES[key]
        self.i += 1
        jitter = 2.5 * np.sin(self.i * 1.3)
        shapes = {"mouthSmileLeft": smile, "mouthSmileRight": smile} if self.blendshapes else {}
        obs = self.stream.obs(model=self.model, yaw=yaw + jitter, pitch=pitch + 0.5 * jitter, p_real=self.p_real,
                              blendshapes=shapes, embedding_vec=kw.pop("embedding_vec", near(self.base, 0.9, seed=self.i)),
                              **kw)
        self.pipeline.next = obs
        return self.session.feed(None, obs.seq, obs.captured_at)

    def run_all(self, frames_per_step=12):
        update = None
        for step in ENROLL_STEPS:
            for _ in range(frames_per_step):
                update = self.frame(step.key)
                if self.session.index > ENROLL_STEPS.index(step) or update.done:
                    break
        return update


def test_full_enrolment_collects_verified_samples_and_saves():
    h = Harness()
    update = h.run_all()
    assert update.done and h.session.complete
    kept, report = h.session.finish()
    assert report["captured"] == TOTAL_SAMPLES and len(kept) >= 18
    assert {s.label for s in kept} == {step.key for step in ENROLL_STEPS}
    assert report["liveness"]["passive"] == "live" and report["liveness"]["parallax"]
    with mock.patch("engine.storage.save_profile") as save:
        save_enrollment("aryan", kept, report, sid="S-1-5-21-1-2-3-1001")
    args, kwargs = save.call_args
    assert len(args[1]) == len(kept) and kwargs["sid"] == "S-1-5-21-1-2-3-1001"
    assert "image" not in str(kwargs["metadata"]).lower()


def test_wrong_pose_does_not_count():
    h = Harness()
    for _ in range(h.session.total):
        h.frame("straight")
        if h.session.index == 1:
            break
    for _ in range(10):
        update = h.frame("right")  # asked to turn left
    assert h.session.index == 1 and h.session.count == 0
    assert "left" in update.message.lower()


def test_passive_spoof_aborts():
    h = Harness(p_real=(0.03, 0.05))
    with pytest.raises(EnrollmentError, match="Presentation attack"):
        for _ in range(10):
            h.frame("straight")


def test_strong_screen_cues_abort():
    h = Harness()
    with pytest.raises(EnrollmentError, match="Presentation attack"):
        for _ in range(10):
            h.frame("straight", screen=0.95)


def test_person_change_restarts_from_scratch():
    h = Harness()
    for _ in range(5):
        h.frame("straight")
    assert len(h.session.samples) > 0
    update = h.frame("straight", embedding_vec=embedding(500))
    assert update.reason == "person_changed"
    assert len(h.session.samples) == 0 and h.session.index == 0


def test_flat_photo_cannot_finish():
    h = Harness(flat=True)
    h.run_all()
    if h.session.complete:
        with pytest.raises(EnrollmentError, match="Liveness"):
            h.session.finish()
    else:
        with pytest.raises(EnrollmentError):
            h.session.finish()


def test_smile_step_needs_expression_tracking():
    h = Harness(blendshapes=False)
    h.run_all()
    assert not h.session.complete
    assert ENROLL_STEPS[h.session.index].key == "smile"


def test_replayed_frames_stop_enrolment():
    h = Harness()
    with pytest.raises(EnrollmentError, match="replayed or frozen"):
        for _ in range(6):
            h.frame("straight", digest=b"same")


def test_inconsistent_sample_rejected():
    h = Harness()
    for _ in range(3):
        h.frame("straight")
    before = len(h.session.samples)
    h.session.anchor = embedding(321)  # samples must agree with the straight-ahead anchor
    h.session.next_sample = 0.0
    h.frame("straight")
    assert len(h.session.samples) == before
    assert h.session.stats["rejected_inconsistent"] == 1


def test_incomplete_enrolment_cannot_finish():
    h = Harness()
    h.frame("straight")
    with pytest.raises(EnrollmentError):
        h.session.finish()


def test_missing_models_refuse_to_start():
    from engine import model_registry

    class NoPad(FakeEngine):
        def passive_pad(self):
            raise model_registry.ModelIntegrityError("missing")
    with pytest.raises(EnrollmentError):
        EnrollmentSession(NoPad())
    eng = FakeEngine()
    eng.landmarker_available = False
    with pytest.raises(EnrollmentError):
        EnrollmentSession(eng)


# --- Windows confirmation before replacing a profile ----------------------------------------

def _runner(returncode, stdout):
    def run(*args, **kwargs):
        return mock.Mock(returncode=returncode, stdout=stdout)
    return run


def test_windows_verification_only_accepts_verified():
    assert verify_windows_user("x", runner=_runner(0, "result:Verified\n")) == (True, "result:Verified")
    assert not verify_windows_user("x", runner=_runner(1, "result:Canceled\n"))[0]
    assert not verify_windows_user("x", runner=_runner(3, "unavailable:NotConfiguredForUser\n"))[0]
    assert not verify_windows_user("x", runner=_runner(0, "something else\n"))[0]

    def boom(*a, **k):
        raise OSError("no powershell")
    assert not verify_windows_user("x", runner=boom)[0]


def test_reenrolment_gate(tmp_path):
    from engine import storage
    with mock.patch.multiple(storage, PROFILE_FILE=str(tmp_path / "p.enc"), CREDS_FILE=str(tmp_path / "c.enc")):
        assert confirm_reenrollment(runner=_runner(1, "result:Canceled")) == (True, "first_enrollment")
        (tmp_path / "c.enc").write_bytes(b"x")  # a stored sign-in secret also needs the check
        assert not confirm_reenrollment(runner=_runner(1, "result:Canceled"))[0]
        assert confirm_reenrollment(runner=_runner(0, "result:Verified"))[0]
