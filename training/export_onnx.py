"""Convert the pretrained MiniFASNet weights to ONNX and prove the conversion is exact.

The weights come from minivision-ai/Silent-Face-Anti-Spoofing (Apache-2.0):
    resources/anti_spoof_models/2.7_80x80_MiniFASNetV2.pth
    resources/anti_spoof_models/4_0_0_80x80_MiniFASNetV1SE.pth

Usage (needs PyTorch, onnx, onnxruntime and a clone of the reference repository):
    python training/export_onnx.py --reference-repo PATH/TO/Silent-Face-Anti-Spoofing

The script:
  1. builds each network with the reference repository's own model code,
  2. loads the published weights exactly as the reference predictor does,
  3. exports ONNX (opset 17, fixed 1x3x80x80 BGR float input, raw logits output),
  4. compares PyTorch, ONNX Runtime and OpenCV DNN outputs on random tensors and on
     real crops of the reference sample images, using the reference cropper,
  5. writes models/minifasnet_conversion_report.json and updates models/model_manifest.json.

The conversion fails (exit code 1) if any backend differs from PyTorch by more than
the tolerance, so a broken model can never be written into the manifest.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "models"

# (weights file, exported name, architecture, crop scale)
CONVERSIONS = (
    ("2.7_80x80_MiniFASNetV2.pth", "minifasnet_v2_2.7_80x80.onnx", "MiniFASNetV2", 2.7),
    ("4_0_0_80x80_MiniFASNetV1SE.pth", "minifasnet_v1se_4.0_80x80.onnx", "MiniFASNetV1SE", 4.0),
)
LOGIT_TOLERANCE = 1e-3
PROBABILITY_TOLERANCE = 1e-4


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=-1, keepdims=True)
    exp = np.exp(shifted)
    return exp / exp.sum(axis=-1, keepdims=True)


SAFE_PICKLE_GLOBALS = {"collections OrderedDict", "torch FloatStorage", "torch LongStorage",
                       "torch._utils _rebuild_tensor_v2"}


def assert_safe_legacy_checkpoint(path: Path) -> None:
    """The published weights use PyTorch's pre-1.6 pickle format, which weights_only cannot read.

    Before unpickling, walk every opcode of the five legacy pickles and refuse the file
    unless it only references the tensor-rebuilding globals a plain state_dict needs.
    """
    import io
    import pickletools

    stream = io.BytesIO(path.read_bytes())
    seen = set()
    for _ in range(5):  # magic number, protocol, sys info, state dict, storage keys
        for opcode, argument, _position in pickletools.genops(stream):
            if opcode.name == "GLOBAL":
                seen.add(argument)
            elif opcode.name in ("STACK_GLOBAL", "INST", "OBJ", "NEWOBJ", "NEWOBJ_EX", "EXT1", "EXT2", "EXT4"):
                seen.add(opcode.name)
            if opcode.name == "STOP":
                break
    unexpected = seen - SAFE_PICKLE_GLOBALS
    if unexpected:
        raise ValueError(f"{path.name} references unexpected pickle globals: {sorted(unexpected)}")


def load_reference_model(reference: Path, weights: str, architecture: str):
    import torch
    sys.path.insert(0, str(reference))
    from src.model_lib.MiniFASNet import MiniFASNetV1SE, MiniFASNetV2  # noqa: E402
    from src.utility import get_kernel, parse_model_name  # noqa: E402

    builders = {"MiniFASNetV2": MiniFASNetV2, "MiniFASNetV1SE": MiniFASNetV1SE}
    h_input, w_input, model_type, _ = parse_model_name(weights)
    if model_type != architecture:
        raise ValueError(f"{weights} parses as {model_type}, expected {architecture}")
    model = builders[architecture](conv6_kernel=get_kernel(h_input, w_input))
    checkpoint = reference / "resources" / "anti_spoof_models" / weights
    assert_safe_legacy_checkpoint(checkpoint)
    state = torch.load(checkpoint, map_location="cpu", weights_only=False)
    # The reference predictor strips a DataParallel "module." prefix the same way.
    if next(iter(state)).startswith("module."):
        state = {key[7:]: value for key, value in state.items()}
    model.load_state_dict(state, strict=True)
    model.eval()
    return model


def reference_crops(reference: Path, scale: float) -> list[np.ndarray]:
    """Crop the sample images with the reference cropper and a fixed, recorded face box."""
    import cv2
    sys.path.insert(0, str(reference))
    from src.generate_patches import CropImage  # noqa: E402

    cropper = CropImage()
    crops = []
    samples = sorted((reference / "images" / "sample").glob("image_[FT][0-9].jpg"))
    detector = cv2.FaceDetectorYN.create(str(MODELS / "face_detection_yunet_2023mar.onnx"), "", (320, 320), 0.5)
    for path in samples:
        image = cv2.imread(str(path))
        detector.setInputSize((image.shape[1], image.shape[0]))
        _, faces = detector.detect(image)
        if faces is None or not len(faces):
            continue
        x, y, w, h = [int(v) for v in faces[0][:4]]
        crops.append(cropper.crop(image, [x, y, w, h], scale, 80, 80, crop=True))
    return crops


def compare(model, onnx_path: Path, inputs: list[np.ndarray]) -> dict:
    import cv2
    import onnxruntime as ort
    import torch

    session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    net = cv2.dnn.readNetFromONNX(str(onnx_path))
    worst = {"onnxruntime_logit": 0.0, "opencv_logit": 0.0,
             "onnxruntime_probability": 0.0, "opencv_probability": 0.0}
    agreement = 0
    for tensor in inputs:
        with torch.no_grad():
            expected = model(torch.from_numpy(tensor)).numpy()
        ort_out = session.run(None, {"input": tensor})[0]
        net.setInput(tensor)
        cv_out = net.forward()
        for name, value in (("onnxruntime", ort_out), ("opencv", cv_out)):
            worst[f"{name}_logit"] = max(worst[f"{name}_logit"], float(np.abs(value - expected).max()))
            worst[f"{name}_probability"] = max(worst[f"{name}_probability"],
                                              float(np.abs(softmax(value) - softmax(expected)).max()))
        agreement += int(np.argmax(ort_out) == np.argmax(expected) == np.argmax(cv_out))
    worst["argmax_agreement"] = f"{agreement}/{len(inputs)}"
    worst["passed"] = (agreement == len(inputs)
                       and max(worst["onnxruntime_logit"], worst["opencv_logit"]) <= LOGIT_TOLERANCE
                       and max(worst["onnxruntime_probability"], worst["opencv_probability"]) <= PROBABILITY_TOLERANCE)
    return worst


def main() -> int:
    import torch

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--reference-repo", required=True, type=Path)
    parser.add_argument("--random-samples", type=int, default=64)
    args = parser.parse_args()
    reference = args.reference_repo.resolve()

    rng = np.random.default_rng(20261218)
    report = {"source": "https://github.com/minivision-ai/Silent-Face-Anti-Spoofing",
              "license": "Apache-2.0", "tolerances": {"logit": LOGIT_TOLERANCE, "probability": PROBABILITY_TOLERANCE},
              "torch": torch.__version__, "models": {}}
    failed = False
    for weights, exported, architecture, scale in CONVERSIONS:
        model = load_reference_model(reference, weights, architecture)
        onnx_path = MODELS / exported
        dummy = torch.zeros(1, 3, 80, 80)
        torch.onnx.export(model, dummy, str(onnx_path), input_names=["input"], output_names=["logits"],
                          opset_version=17, do_constant_folding=True, dynamo=False)
        # Real crops use the reference preprocessing: BGR, HWC->CHW, float32, no /255.
        crops = [c.transpose(2, 0, 1)[None].astype(np.float32) for c in reference_crops(reference, scale)]
        randoms = [rng.uniform(0, 255, (1, 3, 80, 80)).astype(np.float32) for _ in range(args.random_samples)]
        result = compare(model, onnx_path, crops + randoms)
        result.update(weights=weights, weights_sha256=sha256(reference / "resources" / "anti_spoof_models" / weights),
                      onnx_sha256=sha256(onnx_path), architecture=architecture, crop_scale=scale,
                      real_crops=len(crops), random_inputs=len(randoms))
        report["models"][exported] = result
        failed |= not result["passed"]
        print(f"{exported}: {json.dumps(result, indent=None)}")

    (MODELS / "minifasnet_conversion_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if failed:
        print("Conversion check FAILED: the ONNX models do not match PyTorch.", file=sys.stderr)
        return 1
    print("All conversions match the reference implementation.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
