"""Real models end to end: a moved photo of the enrolled face must not verify on its own.

Warping a still image shifts and rotates a flat picture, which is exactly what a printed
photo or a phone held in front of the camera does. Skipped when model files are absent.
"""
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
FIXTURES = ROOT / "tests" / "fixtures" / "sfas"

from engine import model_registry  # noqa: E402
from engine.antispoof.camera_integrity import CameraTrust  # noqa: E402
from engine.decision_engine import State  # noqa: E402


def _all_models():
    try:
        for key in model_registry.load_manifest()["models"]:
            model_registry.verify(key)
        return True
    except model_registry.ModelIntegrityError:
        return False


pytestmark = pytest.mark.skipif(not _all_models(), reason="model files not present")


@pytest.fixture(scope="module")
def engine():
    from engine.face_engine import FaceEngine
    eng = FaceEngine()
    eng.warm_up()
    yield eng
    eng.close()


def moved(image, n, seed=0):
    rng = np.random.default_rng(seed)
    h, w = image.shape[:2]
    for i in range(n):
        matrix = cv2.getRotationMatrix2D((w / 2, h / 2), 4 * np.sin(i * 0.7), 1.0 + 0.03 * np.sin(i * 0.5))
        matrix[:, 2] += (12 * np.sin(i * 0.8), 8 * np.cos(i * 0.6))
        frame = cv2.warpAffine(image, matrix, (w, h), borderMode=cv2.BORDER_REFLECT)
        noise = rng.normal(0, 1.5, frame.shape)
        yield np.clip(frame + noise, 0, 255).astype(np.uint8)


def profile_from(engine, image):
    faces = engine.detect_faces(image)
    embeddings = [engine.extract_features(image, faces[0]).reshape(-1)] * 6
    return {"embeddings": [e / np.linalg.norm(e) for e in embeddings]}


def attempt(engine, image, profile, frames=40):
    from engine.verification import VerificationRun
    clock = {"t": 100.0}
    run = VerificationRun(engine, profile, clock=lambda: clock["t"])
    run.start()
    run.camera_ready(CameraTrust("trusted", "test", "hardware_device"))
    decision = run.decision
    for seq, frame in enumerate(moved(image, frames), start=1):
        clock["t"] += 0.1
        decision = run.feed(frame, seq, clock["t"] - 0.01)
        if decision.terminal:
            break
    return run, decision


def test_moved_photo_of_enrolled_user_is_not_verified(engine):
    image = cv2.resize(cv2.imread(str(FIXTURES / "image_T1.jpg")), (640, 480))
    run, decision = attempt(engine, image, profile_from(engine, image))
    assert decision.state is not State.VERIFIED
    # The passive models see a genuine capture here (the picture is fed digitally), so the
    # temporal layer is what notices the flat, rigid motion and demands a challenge.
    assert "planar_motion" in decision.metrics["needs_challenge"]
    assert run.decision_engine.challenge is not None


@pytest.mark.parametrize("name", ["image_F1.jpg", "image_F2.jpg"])
def test_reference_attacks_are_rejected(engine, name):
    image = cv2.resize(cv2.imread(str(FIXTURES / name)), (640, 480))
    run, decision = attempt(engine, image, profile_from(engine, image))
    assert decision.state is State.REJECTED and decision.reason == "presentation_attack:passive"
