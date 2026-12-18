"""HazePAD layers on real models and reference images (skipped when models are absent).

These checks show that conversion, cropping and class mapping match the reference project
and that the cue extractors behave sensibly. They are not evidence of physical spoof
resistance, which needs the measured attack sessions described in docs/BENCHMARKS.md.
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
from engine.antispoof.camera_integrity import (CameraDevice, CameraIntegrityMonitor, classify)  # noqa: E402
from engine.antispoof.passive_pad import PassiveAggregator, crop_box, crop_input  # noqa: E402
from engine.antispoof.screen_analysis import ScreenAnalyzer  # noqa: E402
from engine.hazepad_config import HazePadConfig  # noqa: E402
from engine.observation import PassiveResult  # noqa: E402

CFG = HazePadConfig()


def _models_available(*keys):
    try:
        for key in keys:
            model_registry.verify(key)
        return True
    except model_registry.ModelIntegrityError:
        return False


needs_pad = pytest.mark.skipif(not _models_available("pad_minifasnet_v2", "pad_minifasnet_v1se", "face_detector"),
                               reason="MiniFASNet or YuNet model files not present")


@pytest.fixture(scope="module")
def faces():
    detector_path = model_registry.verify("face_detector").path
    out = {}
    for name in ("F1", "F2", "T1"):
        image = cv2.imread(str(FIXTURES / f"image_{name}.jpg"))
        h, w = image.shape[:2]
        detector = cv2.FaceDetectorYN.create(detector_path, "", (w, h), 0.6, 0.3, 5000)
        _, found = detector.detect(image)
        assert found is not None and len(found)
        out[name] = (image, found[np.argmax(found[:, 2] * found[:, 3])])
    return out


@pytest.fixture(scope="module")
def pad():
    from engine.antispoof.passive_pad import PassivePAD
    model = PassivePAD(CFG.passive)
    model.warm_up()
    return model


# --- preprocessing matches the reference project ------------------------------------------

@pytest.mark.parametrize("args,expected", [
    ((640, 480, (200, 120, 180, 220), 2.7), (94, 0, 485, 479)),
    ((640, 480, (200, 120, 180, 220), 4.0), (94, 0, 485, 479)),
    ((640, 480, (10, 10, 300, 400), 2.7), (0, 0, 359, 479)),
    ((1280, 720, (900, 300, 120, 150), 4.0), (720, 75, 1200, 675)),
])
def test_crop_box_matches_reference(args, expected):
    # Expected values computed with CropImage._get_new_box from Silent-Face-Anti-Spoofing (b6d5f04).
    assert tuple(crop_box(*args)) == expected


def test_crop_input_layout():
    frame = np.random.default_rng(0).integers(0, 255, (480, 640, 3), dtype=np.uint8)
    tensor = crop_input(frame, (200, 120, 180, 220), 2.7)
    assert tensor.shape == (1, 3, 80, 80) and tensor.dtype == np.float32
    assert tensor.max() > 1.0, "MiniFASNet expects 0..255 inputs, not /255"


# --- converted models on the reference images ---------------------------------------------

@needs_pad
def test_manifest_hashes_and_conversion_report():
    import json
    report = json.loads((ROOT / "models" / "minifasnet_conversion_report.json").read_text())
    manifest = model_registry.load_manifest()
    for key in ("pad_minifasnet_v2", "pad_minifasnet_v1se"):
        entry = manifest["models"][key]
        assert model_registry.verify(key).sha256 == entry["sha256"]
        result = report["models"][entry["file"]]
        assert result["passed"] and result["onnx_sha256"] == entry["sha256"]
        assert result["onnxruntime_logit"] < report["tolerances"]["logit"]


@needs_pad
def test_reference_images_classified_like_the_original_project(faces, pad):
    real = pad.probabilities(*faces["T1"])
    assert pad.frame_verdict(real) == "live"
    for name in ("F1", "F2"):
        result = pad.probabilities(*faces[name])
        assert pad.frame_verdict(result) != "live", name
        assert result.p_real_min < CFG.passive.frame_live


@needs_pad
def test_onnxruntime_and_opencv_agree(faces):
    ort = pytest.importorskip("onnxruntime")
    del ort
    from engine.antispoof.passive_pad import _Runner
    for key, scale in (("pad_minifasnet_v2", 2.7), ("pad_minifasnet_v1se", 4.0)):
        path = model_registry.verify(key).path
        a, b = _Runner(path, prefer_onnxruntime=True), _Runner(path, prefer_onnxruntime=False)
        assert a.backend == "onnxruntime" and b.backend == "opencv-dnn"
        for image, face in faces.values():
            tensor = crop_input(image, face, scale)
            assert np.max(np.abs(np.asarray(a(tensor)) - np.asarray(b(tensor)))) < 1e-3


@needs_pad
def test_invalid_inputs_raise_instead_of_passing(pad, faces):
    image, face = faces["T1"]
    with pytest.raises(ValueError):
        pad.probabilities(image[:, :, 0], face)
    with pytest.raises(ValueError):
        pad.probabilities(image, None)


# --- aggregation is conservative ---------------------------------------------------------

def _agg(results):
    agg = PassiveAggregator(CFG.passive)
    for r in results:
        if r is None:
            agg.add(None, None)
            continue
        verdict = ("uncertain" if r.disagreement > CFG.passive.max_disagreement else
                   "live" if r.p_real_min >= CFG.passive.frame_live else
                   "spoof" if max(r.p_real_v2, r.p_real_v1se) < CFG.passive.frame_spoof else "uncertain")
        agg.add(r, verdict)
    return agg.verdict()


def test_aggregation_rules():
    live = PassiveResult(0.97, 0.95)
    assert _agg([live] * 5) == "live"
    assert _agg([live] * 2) == "insufficient"
    assert _agg([live] * 5 + [PassiveResult(0.05, 0.1)] * 2) == "spoof"
    assert _agg([PassiveResult(0.99, 0.30)] * 6) != "live"          # disagreement is never averaged away
    assert _agg([live] * 4 + [None] * 3) != "live"                   # missing results add doubt
    assert _agg([PassiveResult(0.75, 0.72)] * 6) != "live"           # median below the session bar


# --- classical cues are bounded supporting evidence ---------------------------------------

@needs_pad
def test_screen_analysis_bounded_and_real_face_not_rejected(faces):
    analyzer = ScreenAnalyzer()
    image, face = faces["T1"]
    real = analyzer.analyze(image, face, None)
    assert 0.0 <= real.suspicion <= 1.0
    assert real.suspicion < CFG.screen.suspicion_reject
    for name in ("F1", "F2"):
        result = analyzer.analyze(*faces[name], None)
        assert 0.0 <= result.suspicion <= 1.0 and all(0.0 <= v <= 1.0 for v in result.cues.values())


def test_screen_analysis_reacts_to_a_moire_pattern():
    analyzer = ScreenAnalyzer()
    yy, xx = np.mgrid[0:480, 0:640]
    smooth = np.full((480, 640, 3), 150, np.uint8)
    smooth[..., 2] = 175
    stripes = smooth.copy()
    pattern = (40 * np.sin(xx * 1.9) * np.sin(yy * 1.7)).astype(np.int16)
    stripes = np.clip(stripes.astype(np.int16) + pattern[..., None], 0, 255).astype(np.uint8)
    face = (220, 120, 200, 240)
    assert analyzer.analyze(stripes, face, None).suspicion > analyzer.analyze(smooth, face, None).suspicion


# --- camera integrity --------------------------------------------------------------------

@pytest.mark.parametrize("name,path,status", [
    ("Integrated Camera", r"\\?\usb#vid_04f2&pid_b6d9&mi_00#6&1", "trusted"),
    ("OBS Virtual Camera", "", "virtual"),
    ("Camo", r"\\?\root#camo#0000", "virtual"),
    ("NDI Webcam Input", r"\\?\swd#ndi", "virtual"),
    ("ManyCam Virtual Webcam", r"\\?\root#image#0001", "virtual"),
    ("Microscope Observer HD", r"\\?\usb#vid_1234&pid_5678#1", "trusted"),  # "obs" only as a whole word
    ("HD Webcam", "", "virtual"),                                          # no device path
    ("Surface Camera Front", r"\\?\swd#mmdevapi#x", "unverified"),
])
def test_camera_classification(name, path, status):
    assert classify(CameraDevice(0, name, path)).status == status


def test_camera_source_change_is_reported():
    devices = [[CameraDevice(0, "Integrated Camera", r"\\?\usb#vid_1&pid_1#a")],
               [CameraDevice(0, "Integrated Camera", r"\\?\usb#vid_2&pid_2#b")]]
    monitor = CameraIntegrityMonitor(enumerate_fn=lambda: devices.pop(0))
    assert monitor.check(0).status == "trusted"
    changed = monitor.check(0)
    assert changed.status == "unverified" and changed.reason == "camera_source_changed"


def test_camera_enumeration_failure_is_unverified():
    monitor = CameraIntegrityMonitor(enumerate_fn=lambda: None)
    assert monitor.check(0).status == "unverified"
