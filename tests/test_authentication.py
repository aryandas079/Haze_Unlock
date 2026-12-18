"""Decision engine: every error, missing component or doubt must end without VERIFIED."""
import sys
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine import model_registry  # noqa: E402
from engine.antispoof.camera_integrity import CameraTrust  # noqa: E402
from engine.antispoof.challenge import ChallengeVerifier  # noqa: E402
from engine.decision_engine import COUNTED_FAILURES, DecisionEngine, State  # noqa: E402
from engine.hazepad_config import HazePadConfig  # noqa: E402
from engine.verification import VerificationRun  # noqa: E402
from hazepad_fakes import Stream, face_model  # noqa: E402
from service.authentication_session import AuthenticationSession, RetryLimiter  # noqa: E402

CFG = HazePadConfig()
TRUSTED = CameraTrust("trusted", "Integrated Camera", "hardware_device")


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


class FixedRng:
    def __init__(self, kind):
        self.kind = kind

    def choice(self, options):
        assert self.kind in options
        return self.kind


def engine(clock=None, identity=True, challenges=None, kind="turn_left", trust=TRUSTED):
    clock = clock or Clock()
    eng = DecisionEngine(CFG, "session-1", identity_required=identity, challenges=challenges, clock=clock,
                         verifier=ChallengeVerifier(CFG.challenge, rng=FixedRng(kind)))
    eng.start()
    eng.camera_ready(trust)
    return eng


def feed(eng, observations, clock=None):
    decision = eng.decision
    for obs in observations:
        if clock is not None:
            clock.t = obs.analyzed_at
        decision = eng.observe(obs)
        if decision.terminal:
            break
    return decision


def natural(stream, n=12, **kw):
    out = []
    for i in range(n):
        out.append(stream.obs(yaw=6 * np.sin(i * 0.9), pitch=3 * np.sin(i * 0.6),
                              eye_open=0.2 if i == 6 else 1.0, **kw))
    return out


def run_live(eng, clock, stream, **kw):
    return feed(eng, natural(stream, **kw), clock)


def challenged(eng, decision):
    return eng.challenge is not None and decision.state in (State.CHALLENGE_REQUIRED, State.CHALLENGE_VERIFYING)


# --- the happy path needs several kinds of evidence over several frames -------------------

def test_live_matching_face_verifies_only_after_enough_evidence():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    first = feed(eng, [s.obs()], clock)
    assert first.state is not State.VERIFIED, "a single frame must never verify"
    decision = run_live(eng, clock, s)
    assert decision.state is State.VERIFIED
    assert decision.metrics["usable_frames"] >= CFG.temporal.min_frames
    assert decision.reason == "passive_and_temporal"


def test_evidence_does_not_survive_a_long_face_absence():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    feed(eng, natural(s, n=4), clock)        # identity and passive evidence start to build
    assert len(eng.identity.scores) == 4 and eng.track_epoch == 0
    for _ in range(8):                        # frames keep arriving, but no face for 800 ms
        feed(eng, [s.obs(face_present=False)], clock)
    assert eng.track_epoch == 0               # no camera gap: only the missing face
    decision = feed(eng, [s.obs()], clock)
    assert decision.state is not State.VERIFIED
    assert eng.track_epoch == 1 and len(eng.identity.scores) == 1 and eng.passive.frames == 1


def test_verified_is_terminal_and_sticky():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    assert run_live(eng, clock, s).state is State.VERIFIED
    after = eng.observe(s.obs(identity_score=0.0, p_real=(0.0, 0.0)))
    assert after.state is State.VERIFIED


# --- fail-closed matrix --------------------------------------------------------------------

def test_no_face_times_out_without_counting():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    feed(eng, [s.obs(face_present=False) for _ in range(5)], clock)
    clock.t += 10
    decision = eng.tick()
    assert decision.state is State.TIMEOUT and decision.state not in COUNTED_FAILURES


def test_no_face_early_abandon():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    feed(eng, [s.obs(face_present=False) for _ in range(3)], clock)
    assert eng.abandon_if_no_face().state is State.TIMEOUT


def test_abandon_never_ends_an_attempt_with_a_face():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    feed(eng, [s.obs()], clock)
    assert eng.abandon_if_no_face().state is not State.TIMEOUT


def test_virtual_camera_rejected():
    eng = engine(trust=CameraTrust("virtual", "OBS Virtual Camera", "known_virtual_camera"))
    assert eng.decision.state is State.REJECTED
    assert eng.decision.status == "Presentation attack suspected"


def test_unverified_camera_requires_challenge():
    clock, s = Clock(), Stream()
    eng = engine(clock, trust=CameraTrust("unverified", reason="camera_source_changed"))
    decision = run_live(eng, clock, s)
    assert challenged(eng, decision)


def test_frame_before_camera_ready_is_error():
    eng = DecisionEngine(CFG, "s", clock=Clock())
    eng.start()
    assert eng.observe(Stream().obs()).state is State.ERROR


def test_missing_passive_component_is_error():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    decision = feed(eng, [s.obs(errors=("passive:unavailable",))], clock)
    assert decision.state is State.ERROR


def test_repeated_component_failures_are_error():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    decision = feed(eng, [s.obs(errors=("landmarker:RuntimeError",)) for _ in range(3)], clock)
    assert decision.state is State.ERROR


def test_missing_landmarks_never_verify():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    frames = [s.obs(landmarks=False, quality_ok=False) for _ in range(20)]
    decision = feed(eng, frames, clock)
    assert decision.state is not State.VERIFIED
    clock.t += 10
    assert eng.tick().state is State.TIMEOUT  # no usable frame was ever seen


def test_missing_identity_score_is_error():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    assert feed(eng, [s.obs(identity_score=None)], clock).state is State.ERROR


def test_different_person_rejected():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    decision = run_live(eng, clock, s, identity_score=0.1)
    assert decision.state is State.REJECTED and decision.reason == "identity_mismatch"


def test_borderline_identity_never_verifies():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    decision = run_live(eng, clock, s, identity_score=0.40)
    assert decision.state is not State.VERIFIED
    clock.t += 20
    assert eng.tick().state is State.INCONCLUSIVE


def test_passive_spoof_rejected():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    decision = run_live(eng, clock, s, p_real=(0.02, 0.05))
    assert decision.state is State.REJECTED and decision.reason == "presentation_attack:passive"


def test_model_disagreement_is_not_averaged_into_a_pass():
    clock, s = Clock(), Stream()
    eng = engine(clock, challenges=False)
    decision = run_live(eng, clock, s, p_real=(0.99, 0.35))
    assert decision.state is not State.VERIFIED


def test_missing_passive_result_never_verifies():
    clock, s = Clock(), Stream()
    eng = engine(clock, challenges=False)
    decision = run_live(eng, clock, s, p_real=None)
    assert decision.state is not State.VERIFIED


def test_screen_cues_reject_when_strong():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    decision = run_live(eng, clock, s, screen=0.95)
    assert decision.state is State.REJECTED and decision.reason == "presentation_attack:screen"


def test_moderate_screen_cues_require_challenge():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    decision = run_live(eng, clock, s, screen=0.6)
    assert challenged(eng, decision)


def test_moving_photo_rejected_when_passive_not_convinced():
    clock, s = Clock(), Stream()
    eng = engine(clock, challenges=False)
    flat = face_model(flat=True)
    frames = [s.obs(model=flat, yaw=6 * np.sin(i), shift=(18 * np.sin(i * 0.8), 10 * np.cos(i * 0.7)),
                    p_real=(0.6, 0.5)) for i in range(14)]
    decision = feed(eng, frames, clock)
    assert decision.state is State.REJECTED and decision.reason == "presentation_attack:planar_motion"


def test_static_live_looking_face_waits_for_cue_then_needs_challenge():
    clock, s = Clock(), Stream()
    eng = engine(clock)
    decision = feed(eng, [s.obs() for _ in range(10)], clock)
    assert decision.state is State.LIVENESS_VERIFYING and decision.reason == "awaiting_natural_cue"
    decision = feed(eng, [s.obs() for _ in range(10)], clock)
    assert challenged(eng, decision)


def test_uncertain_without_challenges_ends_inconclusive():
    clock, s = Clock(), Stream()
    eng = engine(clock, challenges=False)
    feed(eng, [s.obs() for _ in range(20)], clock)
    clock.t += 20
    assert eng.tick().state is State.INCONCLUSIVE


# --- challenge flow ------------------------------------------------------------------------

def _challenge_engine(kind, model=None):
    clock, s = Clock(), Stream()
    eng = engine(clock, kind=kind)
    decision = eng.decision
    for _ in range(40):
        decision = feed(eng, [s.obs(model=model)], clock)
        if decision.state is State.CHALLENGE_REQUIRED:
            break
    assert decision.state is State.CHALLENGE_REQUIRED
    assert decision.prompt
    return eng, clock, s


def test_head_turn_challenge_passes_with_parallax():
    eng, clock, s = _challenge_engine("turn_left")
    frames = [s.obs(yaw=y) for y in (2, 5, 9, 13, 15, 16, 16)]
    assert feed(eng, frames, clock).state is State.VERIFIED


def test_head_turn_challenge_fails_for_a_photo():
    # A photo that fools the passive models still cannot answer a head-turn challenge: turning
    # a flat picture produces no parallax.
    flat = face_model(flat=True)
    eng, clock, s = _challenge_engine("turn_left", model=flat)
    frames = [s.obs(model=flat, yaw=y) for y in (2, 5, 9, 13, 15, 16, 16, 16, 16)]
    decision = feed(eng, frames, clock)
    assert decision.state is not State.VERIFIED
    clock.t += 30
    assert eng.tick().state is State.INCONCLUSIVE


def test_opposite_action_fails_challenge():
    eng, clock, s = _challenge_engine("turn_left")
    frames = [s.obs(yaw=y) for y in (-3, -8, -14, -16)]
    decision = feed(eng, frames, clock)
    assert decision.state is State.REJECTED and decision.reason == "challenge_failed"


def test_smile_challenge():
    eng, clock, s = _challenge_engine("smile")
    smile = {"mouthSmileLeft": 0.7, "mouthSmileRight": 0.7}
    assert feed(eng, [s.obs(blendshapes=smile) for _ in range(3)], clock).state is State.VERIFIED


def test_challenge_expires_then_ends_inconclusive():
    eng, clock, s = _challenge_engine("smile")
    for _ in range(CFG.challenge.max_per_session + 1):
        clock.t += CFG.challenge.validity_ms / 1000.0 + 0.1
        s.t = clock.t
        decision = eng.observe(s.obs())
        if decision.terminal:
            break
    assert eng.decision.state in (State.INCONCLUSIVE, State.TIMEOUT)


def test_new_face_cancels_pending_challenge():
    from hazepad_fakes import embedding
    eng, clock, s = _challenge_engine("smile")
    feed(eng, [s.obs(embedding_vec=embedding(55))], clock)
    smile = {"mouthSmileLeft": 0.7, "mouthSmileRight": 0.7}
    decision = feed(eng, [s.obs(blendshapes=smile, embedding_vec=embedding(55)) for _ in range(3)], clock)
    assert decision.state is not State.VERIFIED


# --- VerificationRun setup failures -------------------------------------------------------

class FakeFaceEngine:
    config = CFG
    landmarker_available = True

    def __init__(self, pad_ok=True):
        self.pad_ok = pad_ok

    def passive_pad(self):
        if not self.pad_ok:
            raise model_registry.ModelIntegrityError("missing")
        return mock.Mock()


@pytest.mark.parametrize("profile,engine_obj,reason", [
    (None, FakeFaceEngine(), "no_enrolled_profile"),
    ({"embeddings": [np.full(128, np.nan, np.float32)]}, FakeFaceEngine(), "invalid_profile"),
    ({"embeddings": [np.ones(128, np.float32)]}, FakeFaceEngine(pad_ok=False), "anti_spoofing_models_unavailable"),
])
def test_verification_run_setup_errors(profile, engine_obj, reason):
    run = VerificationRun(engine_obj, profile)
    decision = run.start()
    assert decision.state is State.ERROR and decision.reason == reason


def test_verification_run_without_landmarker_is_error():
    eng = FakeFaceEngine()
    eng.landmarker_available = False
    run = VerificationRun(eng, {"embeddings": [np.ones(128, np.float32)]})
    assert run.start().state is State.ERROR


# --- sessions and retry limits ------------------------------------------------------------

def test_bound_result_fields():
    session = AuthenticationSession("a" * 32, "S-1-5-21-1-2-3-1001", "unlock", CFG.session)
    reply = session.bound_result("verified", "VERIFIED", "ok", clock=lambda: 5000)
    assert reply["nonce"] == "a" * 32 and reply["sid"] == "S-1-5-21-1-2-3-1001"
    assert reply["issued_tick"] == 5000 and 0 < reply["ttl_ms"] <= 3000
    assert "pin" not in reply and "password" not in reply


def test_retry_limiter_locks_out_and_escalates():
    clock = Clock(0.0)
    limiter = RetryLimiter(CFG.session, clock=clock)
    durations = []
    for _ in range(3):
        for _ in range(CFG.session.max_failures):
            assert limiter.check()[0]
            limiter.record_failure()
        allowed, remaining, reason = limiter.check()
        assert not allowed
        if reason == "temporarily_locked":
            durations.append(remaining)
            clock.t += remaining + 0.1
    assert durations[1] > durations[0]
    allowed, remaining, reason = limiter.check()
    assert not allowed and reason == "windows_signin_required" and remaining == float("inf")
    limiter.windows_signin_confirmed()
    assert limiter.check()[0]


def test_success_resets_failure_count():
    limiter = RetryLimiter(CFG.session, clock=Clock(0.0))
    for _ in range(CFG.session.max_failures - 1):
        limiter.record_failure()
    limiter.record_success()
    limiter.record_failure()
    assert limiter.check()[0]
