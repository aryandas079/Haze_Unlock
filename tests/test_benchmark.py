"""Smoke benchmark: the pipeline runs end to end on reference images within a generous bound.

The bound only catches gross regressions (an accidental model reload per frame, say). It is
not a latency claim; tools/benchmark.py measures and reports real numbers per machine.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import model_registry  # noqa: E402


def _all_models():
    try:
        for key in model_registry.load_manifest()["models"]:
            model_registry.verify(key)
        return True
    except model_registry.ModelIntegrityError:
        return False


@pytest.mark.skipif(not _all_models(), reason="model files not present")
def test_pipeline_benchmark_smoke():
    sys.path.insert(0, str(ROOT / "tools"))
    import benchmark
    results = benchmark.run(30)
    assert results["usable_frames"] == "30/30"
    assert results["per_frame"]["total"]["median_ms"] < 1000
    assert results["cold_start"]["passive_backend"] in ("onnxruntime", "opencv-dnn")
