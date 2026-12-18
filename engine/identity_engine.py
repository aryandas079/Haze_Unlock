"""Identity recognition with SFace: normalised templates, vectorised matching, multi-frame votes.

Scores are cosine similarities between L2-normalised 128-d embeddings. They are not
probabilities and must never be displayed as a percentage confidence. Default thresholds
in engine/hazepad_config.py are uncalibrated starting points; training/calibrate.py
measures FMR/FNMR on your own genuine and impostor recordings.

Identity matching is kept separate from anti-spoofing: a perfect match says nothing about
whether the face is live.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from engine.hazepad_config import IdentityConfig

EMBEDDING_SIZE = 128


def normalize(feature) -> np.ndarray:
    vector = np.asarray(feature, dtype=np.float32).reshape(-1)
    if vector.shape[0] != EMBEDDING_SIZE or not np.all(np.isfinite(vector)):
        raise ValueError("invalid face embedding")
    norm = float(np.linalg.norm(vector))
    if norm < 1e-6:
        raise ValueError("zero face embedding")
    return vector / norm


def as_template_matrix(embeddings) -> np.ndarray:
    rows = [normalize(e) for e in embeddings]
    if not rows:
        raise ValueError("no templates")
    return np.ascontiguousarray(np.stack(rows), dtype=np.float32)


class IdentityEngine:
    def __init__(self, templates, config: IdentityConfig | None = None):
        self.config = config or IdentityConfig()
        self.templates = as_template_matrix(templates)

    def similarities(self, embedding: np.ndarray) -> np.ndarray:
        return self.templates @ normalize(embedding)

    def score(self, embedding: np.ndarray) -> float:
        """Mean of the top-k template similarities (less sensitive to one lucky template)."""
        sims = self.similarities(embedding)
        k = min(self.config.top_k, sims.shape[0])
        return float(np.mean(np.partition(sims, -k)[-k:]))

    def frame_verdict(self, score: float) -> str:
        if score >= self.config.frame_accept:
            return "match"
        if score < self.config.hard_reject:
            return "different"
        return "uncertain"


class IdentityAccumulator:
    """Multi-frame identity decision for one face track."""

    def __init__(self, config: IdentityConfig):
        self.config = config
        self.scores: list[float] = []

    def reset(self):
        self.scores = []

    def add(self, score: float):
        self.scores.append(float(score))

    def verdict(self) -> str:
        cfg = self.config
        if sum(1 for s in self.scores[-6:] if s < cfg.hard_reject) >= 2:
            return "different"
        matches = [s for s in self.scores if s >= cfg.frame_accept]
        if len(matches) < cfg.min_frames:
            return "insufficient"
        recent = self.scores[-max(cfg.min_frames, 6):]
        if float(np.median(recent)) >= cfg.session_accept:
            return "match"
        return "uncertain"

    @property
    def median(self) -> float | None:
        return float(np.median(self.scores)) if self.scores else None


@dataclass
class TemplateSample:
    embedding: np.ndarray
    label: str
    quality: float = 1.0


def curate_templates(samples: list[TemplateSample], min_consistency: float = 0.40,
                     duplicate_similarity: float = 0.985, max_templates: int = 40) -> tuple[list[TemplateSample], dict]:
    """Reject outliers and near-duplicates from enrolment samples.

    A sample is an outlier when its median similarity to the other samples is below
    min_consistency (another person, a bad crop, heavy blur). Near-identical samples add no
    information and are dropped, keeping the higher-quality one.
    """
    if len(samples) < 2:
        return list(samples), {"outliers": 0, "duplicates": 0}
    matrix = as_template_matrix([s.embedding for s in samples])
    sims = matrix @ matrix.T
    np.fill_diagonal(sims, np.nan)
    consistency = np.nanmedian(sims, axis=1)
    keep = [i for i in range(len(samples)) if consistency[i] >= min_consistency]
    outliers = len(samples) - len(keep)
    keep.sort(key=lambda i: (-samples[i].quality, i))
    chosen: list[int] = []
    duplicates = 0
    for i in keep:
        if any(sims[i, j] >= duplicate_similarity for j in chosen):
            duplicates += 1
            continue
        chosen.append(i)
        if len(chosen) >= max_templates:
            break
    chosen.sort()
    return [samples[i] for i in chosen], {"outliers": outliers, "duplicates": duplicates,
                                          "consistency_median": float(np.nanmedian(consistency))}
