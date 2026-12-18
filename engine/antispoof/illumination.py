"""Layer 6 (experimental research module): active display illumination.

Idea: the screen gently changes its tint while the camera records. Skin is a diffuse,
curved reflector, so facial regions brighten and shift colour in step with the emitted
pattern, by amounts that vary with their orientation toward the screen. A phone or
monitor showing a face emits its own light and responds weakly; a flat print responds
almost uniformly across regions.

Status: DISABLED for authentication. It is not referenced by the decision engine. Use it
only to collect research measurements with explicit consent (config
"illumination_research": true), and validate it on independent data before any use.

Safety: patterns change at most once per 400 ms (well under 3 flashes per second), use
small colour shifts at moderate brightness, never full-white flashes, and the user can
opt out at any time.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass

import numpy as np

# Gentle tints (B, G, R) around a neutral grey; max channel step 40 of 255.
TINTS = ((150, 150, 150), (175, 150, 135), (135, 150, 175), (150, 170, 150))
MIN_STEP_MS = 400.0
REGIONS = {"forehead": (10, 151, 9), "left_cheek": (50, 205, 187), "right_cheek": (280, 425, 411),
           "nose": (1, 4, 5), "chin": (152, 175, 199)}


@dataclass(frozen=True)
class IlluminationPattern:
    tints: tuple
    step_ms: float

    def color_at(self, elapsed_ms: float):
        return self.tints[int(elapsed_ms // self.step_ms) % len(self.tints)]


def random_pattern(steps: int = 8, step_ms: float = 500.0) -> IlluminationPattern:
    step_ms = max(MIN_STEP_MS, step_ms)
    rng = secrets.SystemRandom()
    sequence, previous = [], None
    for _ in range(steps):
        choice = rng.choice([t for t in TINTS if t != previous])
        sequence.append(choice)
        previous = choice
    return IlluminationPattern(tuple(sequence), step_ms)


def region_means(frame: np.ndarray, landmarks: np.ndarray, radius: int = 6) -> dict:
    height, width = frame.shape[:2]
    means = {}
    for name, indices in REGIONS.items():
        values = []
        for index in indices:
            x, y = int(landmarks[index][0]), int(landmarks[index][1])
            patch = frame[max(0, y - radius):min(height, y + radius), max(0, x - radius):min(width, x + radius)]
            if patch.size:
                values.append(patch.reshape(-1, 3).mean(axis=0))
        if values:
            means[name] = np.mean(values, axis=0)
    return means


def analyze_response(emitted: np.ndarray, regions: dict[str, np.ndarray]) -> dict:
    """Correlate each region's chroma with the emitted chroma.

    emitted: (T, 3) BGR tint per frame. regions: name -> (T, 3) mean BGR per frame.
    Returns per-region correlation and the spread between regions (curvature proxy).
    """
    def chroma(series):
        series = np.asarray(series, dtype=np.float64)
        total = series.sum(axis=1, keepdims=True) + 1e-6
        return (series[:, 2] - series[:, 0]) / total[:, 0]  # red-blue balance

    reference = chroma(emitted)
    reference = reference - reference.mean()
    result = {}
    for name, series in regions.items():
        signal = chroma(series)
        signal = signal - signal.mean()
        denominator = np.linalg.norm(signal) * np.linalg.norm(reference)
        result[name] = float(np.dot(signal, reference) / denominator) if denominator > 1e-9 else 0.0
    values = list(result.values())
    return {"correlation": result, "mean": float(np.mean(values)) if values else 0.0,
            "spread": float(np.std(values)) if values else 0.0, "experimental": True}
