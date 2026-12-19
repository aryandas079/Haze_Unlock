"""Measure HazePAD compute latency on this machine (no camera needed).

    python tools/benchmark.py [--frames 200] [--json out.json]

What it measures:
  * cold start: model verification (hash), loading and warm-up;
  * per-frame cost of each pipeline stage (detect, landmarks, identity, passive PAD, screen
    cues) on the bundled reference images with small random warps, median and P95;
  * identity matching against 40 templates (vectorised);
  * the visual-only dense mesh, which is no longer on the authentication path, for comparison;
  * an estimate of the earliest possible decision: the decision engine needs at least
    `min_frames` fresh frames spanning `min_window_ms`, so camera frame rate bounds it.

What it does not measure: camera start-up, exposure settling, a real user's motion, or
spoof detection rates. Those need the physical test protocol in docs/BENCHMARKS.md.
Report results together with the machine they came from.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.face_pipeline import FramePipeline  # noqa: E402
from engine.identity_engine import IdentityEngine  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "sfas"


def stats(values):
    values = np.asarray(values, dtype=np.float64)
    return {"median_ms": round(float(np.median(values)), 2), "p95_ms": round(float(np.percentile(values, 95)), 2),
            "mean_ms": round(float(values.mean()), 2), "n": int(values.size)}


def frames_from_fixtures(count: int, seed: int = 0):
    rng = np.random.default_rng(seed)
    images = []
    for name in ("image_T1.jpg", "image_F1.jpg", "image_F2.jpg"):
        image = cv2.imread(str(FIXTURES / name))
        if image is None:
            continue
        h, w = image.shape[:2]
        scale = 640.0 / w
        images.append(cv2.resize(image, (640, int(round(h * scale)))))
    if not images:
        raise SystemExit("reference images missing")
    out = []
    for i in range(count):
        base = images[i % len(images)]
        h, w = base.shape[:2]
        angle, shift = rng.uniform(-3, 3), rng.uniform(-6, 6, size=2)
        matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        matrix[:, 2] += shift
        out.append(cv2.warpAffine(base, matrix, (w, h), borderMode=cv2.BORDER_REFLECT))
    return out


def run(frame_count: int) -> dict:
    from engine.face_engine import FaceEngine
    results = {"machine": {"platform": platform.platform(), "processor": platform.processor() or "unknown",
                           "cpu_count": os.cpu_count(), "python": platform.python_version(),
                           "opencv": cv2.__version__}}
    try:
        import onnxruntime
        results["machine"]["onnxruntime"] = onnxruntime.__version__
    except ImportError:
        results["machine"]["onnxruntime"] = None

    t0 = time.perf_counter()
    engine = FaceEngine()
    t1 = time.perf_counter()
    engine.warm_up()
    t2 = time.perf_counter()
    passive = engine.passive_pad()
    results["cold_start"] = {"load_and_verify_ms": round((t1 - t0) * 1000, 1),
                             "warm_up_ms": round((t2 - t1) * 1000, 1), "passive_backend": passive.backend}

    rng = np.random.default_rng(1)
    templates = rng.normal(size=(40, 128)).astype(np.float32)
    templates /= np.linalg.norm(templates, axis=1, keepdims=True)
    identity = IdentityEngine(list(templates), engine.config.identity)
    pipeline = FramePipeline(engine, engine.config, passive, identity)

    frames = frames_from_fixtures(frame_count)
    stage: dict[str, list[float]] = {}
    usable = 0
    for i, frame in enumerate(frames):
        obs = pipeline.analyze(frame, i + 1, time.monotonic())
        usable += int(obs.usable)
        for name, value in pipeline.timings.items():
            stage.setdefault(name, []).append(value)
    results["per_frame"] = {name: stats(values) for name, values in stage.items()}
    results["usable_frames"] = f"{usable}/{len(frames)}"

    query = templates[0] + 0.1 * rng.normal(size=128).astype(np.float32)
    match = []
    for _ in range(2000):
        t = time.perf_counter()
        identity.score(query)
        match.append((time.perf_counter() - t) * 1000)
    results["identity_match_40_templates"] = stats(match)

    mesh = []
    for frame in frames[:30]:
        landmarks, _, _ = engine.get_face_landmarks_478(frame)
        if landmarks is None:
            continue
        t = time.perf_counter()
        engine.compute_dense_3d_depth(landmarks, frame.shape)
        mesh.append((time.perf_counter() - t) * 1000)
    if mesh:
        results["visual_only_dense_mesh"] = stats(mesh)

    cfg = engine.config.temporal
    total = results["per_frame"].get("total", {}).get("median_ms", 0.0)
    for fps in (30, 15):
        interval = max(1000.0 / fps, total)
        earliest = max(cfg.min_window_ms, (cfg.min_frames - 1) * interval) + total
        results.setdefault("earliest_decision_estimate_ms", {})[f"{fps}fps_camera"] = round(earliest, 1)
    engine.close()
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--frames", type=int, default=200)
    parser.add_argument("--json", help="write the results here")
    args = parser.parse_args()
    results = run(args.frames)
    text = json.dumps(results, indent=2)
    print(text)
    if args.json:
        Path(args.json).write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
