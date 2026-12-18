"""Temporal liveness on synthetic landmark sequences (no camera, no models)."""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.antispoof.temporal_pad import TemporalLiveness, eye_aspect_ratio, planar_fit  # noqa: E402
from engine.hazepad_config import HazePadConfig  # noqa: E402
from hazepad_fakes import Stream, embedding, face_model, near, project  # noqa: E402

CFG = HazePadConfig()


def liveness():
    return TemporalLiveness(CFG.temporal, CFG.identity.track_continuity)


def test_rotating_3d_face_shows_parallax_flat_copy_does_not():
    real, flat = face_model(), face_model(flat=True)
    a, b = project(real, yaw=0), project(real, yaw=8)
    width = float(np.linalg.norm(a[454, :2] - a[234, :2]))
    _, residual_real = planar_fit(a[:, :2], b[:, :2], width)
    a2, b2 = project(flat, yaw=0), project(flat, yaw=8)
    _, residual_flat = planar_fit(a2[:, :2], b2[:, :2], width)
    assert residual_real > CFG.temporal.min_nonrigid_residual
    assert residual_flat < 1e-4


def test_natural_motion_is_sufficient_and_nonrigid():
    t, s = liveness(), Stream()
    for i in range(12):
        step = t.add(s.obs(yaw=8 * np.sin(i * 0.9), pitch=4 * np.sin(i * 0.6)))
        assert step.integrity_failure is None
    evidence = t.evidence()
    assert t.sufficient()
    assert evidence.nonrigid and evidence.natural_cue
    assert not evidence.planar_suspected


def test_moving_photo_is_planar():
    t, s = liveness(), Stream()
    flat = face_model(flat=True)
    for i in range(14):
        t.add(s.obs(model=flat, yaw=6 * np.sin(i), shift=(18 * np.sin(i * 0.8), 10 * np.cos(i * 0.7))))
    evidence = t.evidence()
    assert not evidence.nonrigid and not evidence.blink
    assert evidence.planar_pairs >= 4
    assert evidence.planar_spoof


def test_blink_detected_from_eye_landmarks():
    t, s = liveness(), Stream()
    for i in range(10):
        t.add(s.obs(eye_open=0.2 if i == 5 else 1.0))
    assert t.evidence().blink
    assert eye_aspect_ratio(project(face_model(), eye_open=0.2)) < eye_aspect_ratio(project(face_model()))


def test_blink_detected_from_blendshapes():
    t, s = liveness(), Stream()
    for i in range(8):
        level = 0.8 if i == 4 else 0.05
        t.add(s.obs(blendshapes={"eyeBlinkLeft": level, "eyeBlinkRight": level}))
    assert t.blinks >= 1


def test_one_blink_seen_by_both_signals_counts_once():
    t, s = liveness(), Stream()
    closed = {"eyeBlinkLeft": 0.8, "eyeBlinkRight": 0.8}
    opened = {"eyeBlinkLeft": 0.05, "eyeBlinkRight": 0.05}
    for i in range(10):
        shut = i == 5
        t.add(s.obs(eye_open=0.2 if shut else 1.0, blendshapes=closed if shut else opened))
    assert t.blinks == 1


def test_one_blink_reopening_on_adjacent_frames_counts_once():
    t, s = liveness(), Stream()
    frames = [(1.0, 0.05)] * 5 + [(0.2, 0.8), (1.0, 0.45), (1.0, 0.05)] + [(1.0, 0.05)] * 3
    for eye, level in frames:      # landmarks reopen one frame before the blendshape does
        t.add(s.obs(eye_open=eye, blendshapes={"eyeBlinkLeft": level, "eyeBlinkRight": level}))
    assert t.blinks == 1


def test_two_blinks_count_twice():
    t, s = liveness(), Stream()
    for i in range(14):
        shut = i in (5, 9)
        level = 0.8 if shut else 0.05
        t.add(s.obs(eye_open=0.2 if shut else 1.0, blendshapes={"eyeBlinkLeft": level, "eyeBlinkRight": level}))
    assert t.blinks == 2


def test_long_face_absence_resets_all_evidence():
    t, s = liveness(), Stream()
    for i in range(10):
        t.add(s.obs(yaw=8 * np.sin(i * 0.9), pitch=4 * np.sin(i * 0.6), eye_open=0.2 if i == 5 else 1.0))
    assert t.evidence().natural_cue and t.blinks == 1
    for _ in range(7):             # 700 ms of frames without a usable face
        assert t.add(s.obs(face_present=False)).reset is None
    step = t.add(s.obs())
    assert step.reset == "face_lost"
    evidence = t.evidence()
    assert evidence.frames == 1 and not evidence.natural_cue and t.blinks == 0


def test_short_face_absence_keeps_the_track():
    t, s = liveness(), Stream()
    for i in range(6):
        t.add(s.obs(yaw=8 * np.sin(i * 0.9)))
    for _ in range(3):             # 300 ms, e.g. a hand passing in front of the camera
        t.add(s.obs(face_present=False))
    assert t.add(s.obs()).reset is None
    assert t.evidence().frames == 7


def test_static_face_has_no_natural_cue():
    t, s = liveness(), Stream()
    for _ in range(10):
        t.add(s.obs())
    evidence = t.evidence()
    assert not evidence.natural_cue
    assert evidence.frozen


def test_out_of_order_frames_fail_integrity():
    t, s = liveness(), Stream()
    t.add(s.obs())
    s.seq -= 2
    assert t.add(s.obs()).integrity_failure == "frame_order"


def test_non_increasing_timestamp_fails_integrity():
    t, s = liveness(), Stream()
    t.add(s.obs())
    s.t -= 0.2
    assert t.add(s.obs()).integrity_failure == "frame_order"


def test_repeated_frames_fail_integrity():
    t, s = liveness(), Stream()
    digest = b"same-frame-digest"
    results = [t.add(s.obs(digest=digest)) for _ in range(1 + CFG.temporal.duplicate_frames_to_reject)]
    assert results[1].stale
    assert results[-1].integrity_failure == "repeated_frames"


def test_stale_frames_are_ignored():
    t, s = liveness(), Stream()
    step = t.add(s.obs(age=(CFG.temporal.max_frame_age_ms + 50) / 1000.0))
    assert step.stale and t.stale_frames == 1
    assert t.evidence().frames == 0


def test_camera_gap_resets_evidence():
    t, s = liveness(), Stream()
    for i in range(6):
        t.add(s.obs(yaw=8 * np.sin(i)))
    s.t += (CFG.temporal.max_frame_gap_ms + 100) / 1000.0
    step = t.add(s.obs())
    assert step.reset == "camera_gap"
    assert t.evidence().frames == 1


def test_person_change_resets_evidence():
    t, s = liveness(), Stream()
    for i in range(6):
        t.add(s.obs(yaw=6 * np.sin(i)))
    stranger = embedding(99)
    step = t.add(s.obs(embedding_vec=stranger))
    assert step.reset == "person_changed"
    assert t.resets == 1


def test_same_person_small_variation_keeps_track():
    t, s = liveness(), Stream()
    base = s.identity
    for i in range(6):
        step = t.add(s.obs(embedding_vec=near(base, 0.85, seed=i)))
        assert step.reset is None


def test_track_jump_resets():
    t, s = liveness(), Stream()
    t.add(s.obs())
    step = t.add(s.obs(shift=(200, 0)))
    assert step.reset == "track_lost"


@pytest.mark.parametrize("n", [1, 2, 3])
def test_too_few_frames_never_sufficient(n):
    t, s = liveness(), Stream()
    for i in range(n):
        t.add(s.obs(yaw=8 * np.sin(i)))
    assert not t.sufficient()
