"""Identity matching: normalised templates, top-k scoring, multi-frame decisions, curation."""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.hazepad_config import HazePadConfig  # noqa: E402
from engine.identity_engine import (IdentityAccumulator, IdentityEngine, TemplateSample, as_template_matrix,  # noqa: E402
                                    curate_templates, normalize)
from hazepad_fakes import embedding, near  # noqa: E402

CFG = HazePadConfig().identity


def test_normalize_and_reject_bad_vectors():
    v = normalize(np.arange(1, 129, dtype=np.float32))
    assert abs(np.linalg.norm(v) - 1.0) < 1e-5
    with pytest.raises(ValueError):
        normalize(np.zeros(128, np.float32))
    with pytest.raises(ValueError):
        as_template_matrix([np.full(128, np.nan, np.float32)])
    with pytest.raises(ValueError):
        as_template_matrix([np.ones(64, np.float32)])


def test_scores_are_cosine_top_k_and_vectorised():
    base = embedding(3)
    templates = [near(base, 0.9, seed=i) for i in range(10)]
    engine = IdentityEngine(templates, CFG)
    same = engine.score(near(base, 0.95, seed=50))
    other = engine.score(embedding(77))
    assert same > CFG.frame_accept > other
    assert -1.0 <= other <= 1.0


def test_single_good_frame_is_not_a_match():
    acc = IdentityAccumulator(CFG)
    acc.add(0.95)
    assert acc.verdict() == "insufficient"


def test_consistent_frames_match():
    acc = IdentityAccumulator(CFG)
    for score in [0.62, 0.66, 0.6, 0.64]:
        acc.add(score)
    assert acc.verdict() == "match"


def test_two_low_frames_mean_different_person():
    acc = IdentityAccumulator(CFG)
    for score in [0.7, 0.1, 0.68, 0.12]:
        acc.add(score)
    assert acc.verdict() == "different"


def test_borderline_scores_never_match():
    acc = IdentityAccumulator(CFG)
    for _ in range(10):
        acc.add(CFG.frame_accept - 0.01)
    assert acc.verdict() != "match"


def test_reset_clears_history():
    acc = IdentityAccumulator(CFG)
    for score in [0.7] * 5:
        acc.add(score)
    acc.reset()
    assert acc.verdict() == "insufficient"


def test_curation_drops_outliers_and_duplicates():
    base = embedding(5)
    samples = [TemplateSample(near(base, 0.85, seed=i), "straight", 0.5 + i / 100) for i in range(12)]
    samples.append(TemplateSample(samples[0].embedding.copy(), "straight", 0.1))  # duplicate
    samples.append(TemplateSample(embedding(999), "left", 0.9))                   # another person
    kept, report = curate_templates(samples)
    assert report["outliers"] == 1 and report["duplicates"] == 1
    assert len(kept) == 12
    assert all(float(np.dot(k.embedding, base)) > 0.5 for k in kept)
