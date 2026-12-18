"""Layer 3: classical screen and photograph cues, kept as supporting evidence only.

These are the useful parts of the original liveness checks (FFT raster energy, Moire
peaks, cheek-skin texture and chrominance, specular glare, LBP uniformity, bezel edges)
turned into graded scores instead of hard pass/fail thresholds. The combined suspicion
can make an attempt uncertain (forcing a challenge) or, when very high on several frames,
count as spoof evidence. It can never approve an attempt: a low suspicion means only
"no screen cue seen", because bezels and raster grids are often invisible on webcams.
"""
from __future__ import annotations

import cv2
import numpy as np

from engine.observation import ScreenResult

LEFT_CHEEK, RIGHT_CHEEK = 50, 280


def ramp(value: float, normal: float, suspicious: float) -> float:
    """0 at the normal value, 1 at the suspicious value, linear in between."""
    if suspicious == normal:
        return float(value >= suspicious)
    t = (value - normal) / (suspicious - normal)
    return float(min(1.0, max(0.0, t)))


def lbp_histogram(gray: np.ndarray, points: int = 8, radius: int = 1) -> np.ndarray:
    h, w = gray.shape
    if h < 10 or w < 10:
        return np.zeros(256, dtype=np.float32)
    lbp = np.zeros_like(gray, dtype=np.uint8)
    for i in range(points):
        angle = 2.0 * np.pi * i / points
        xi, yi = int(round(radius * np.cos(angle))), int(round(-radius * np.sin(angle)))
        x1, x2, y1, y2 = max(0, xi), min(w, w + xi), max(0, yi), min(h, h + yi)
        nx1, nx2, ny1, ny2 = max(0, -xi), min(w, w - xi), max(0, -yi), min(h, h - yi)
        if x2 > x1 and y2 > y1 and nx2 > nx1 and ny2 > ny1:
            lbp[ny1:ny2, nx1:nx2] |= ((gray[y1:y2, x1:x2] >= gray[ny1:ny2, nx1:nx2]).astype(np.uint8) << i)
    hist, _ = np.histogram(lbp.ravel(), bins=256, range=(0, 256))
    return hist.astype(np.float32) / (hist.sum() + 1e-6)


def frequency_ratio(gray: np.ndarray) -> float:
    """High- to low-frequency log-magnitude ratio of a patch (raster and Moire energy)."""
    if gray is None or gray.size == 0:
        return 0.0
    if min(gray.shape) < 32:
        gray = cv2.resize(gray, (48, 48))
    h, w = gray.shape
    magnitude = 20.0 * np.log(np.abs(np.fft.fftshift(np.fft.fft2(gray.astype(np.float32)))) + 1e-6)
    y, x = np.ogrid[:h, :w]
    distance = np.sqrt((x - w // 2) ** 2 + (y - h // 2) ** 2)
    high = distance > min(h, w) // 2 * 0.45
    return float(magnitude[high].mean() / (magnitude[~high].mean() + 1e-6))


def moire_peak_ratio(gray: np.ndarray) -> float:
    """Strength of isolated periodic peaks away from DC (display pixel grids, Moire)."""
    if gray is None or min(gray.shape) < 32:
        return 0.0
    patch = cv2.resize(gray, (64, 64), interpolation=cv2.INTER_AREA).astype(np.float32)
    patch -= patch.mean()
    patch *= np.outer(np.hanning(64), np.hanning(64))
    spectrum = np.abs(np.fft.fftshift(np.fft.fft2(patch)))
    y, x = np.ogrid[:64, :64]
    ring = np.sqrt((x - 32) ** 2 + (y - 32) ** 2)
    band = spectrum[(ring > 10) & (ring < 30)]
    if band.size == 0:
        return 0.0
    return float(band.max() / (np.median(band) + 1e-6))


def bezel_score(frame: np.ndarray, face) -> float:
    """Long straight vertical edges flanking the face at a phone-like spacing (0..1)."""
    height, width = frame.shape[:2]
    fx, fy, fw, fh = (int(v) for v in face[:4])
    if fw < 30 or fh < 30:
        return 0.0
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    top, bottom = max(0, fy - int(fh * 0.35)), min(height, fy + int(fh * 1.55))
    span = max(1, bottom - top)
    left_a, left_b = max(0, fx - int(fw * 1.25)), max(0, fx - int(fw * 0.08))
    right_a, right_b = min(width, fx + int(fw * 1.08)), min(width, fx + int(fw * 2.25))
    if left_b <= left_a or right_b <= right_a:
        return 0.0
    sobel = np.abs(cv2.Sobel(gray[top:bottom], cv2.CV_32F, 1, 0, ksize=3))
    left = (sobel[:, left_a:left_b] > 60.0).sum(axis=0) / float(span)
    right = (sobel[:, right_a:right_b] > 60.0).sum(axis=0) / float(span)
    li, ri = int(np.argmax(left)), int(np.argmax(right))
    aspect = ((right_a + ri) - (left_a + li)) / float(fw)
    if not 1.15 <= aspect <= 3.8:
        return 0.0
    both = min(left[li], right[ri])
    single = max(left[li], right[ri])
    return max(ramp(both, 0.25, 0.55), ramp(single, 0.55, 0.90))


class ScreenAnalyzer:
    # Noisy-OR weights: how much a fully suspicious cue raises overall suspicion.
    WEIGHTS = {"raster_texture": 0.45, "chroma_gamut": 0.40, "frequency": 0.45, "moire": 0.45,
               "glare": 0.35, "spectral": 0.35, "flat_texture": 0.30, "bezel": 0.60}

    def analyze(self, frame: np.ndarray, face, landmarks: np.ndarray | None) -> ScreenResult:
        height, width = frame.shape[:2]
        x, y, w, h = (int(v) for v in face[:4])
        x1, y1, x2, y2 = max(0, x), max(0, y), min(width, x + w), min(height, y + h)
        roi = frame[y1:y2, x1:x2]
        if roi.size == 0 or min(roi.shape[:2]) < 32:
            return ScreenResult(0.0, {"unavailable": 1.0})
        gray_roi = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)

        # Cheek skin patches from the landmarks avoid hair, glasses and beards.
        patches = []
        if landmarks is not None and len(landmarks) > RIGHT_CHEEK:
            radius = max(6, min(14, int(w * 0.06)))
            for index in (LEFT_CHEEK, RIGHT_CHEEK):
                cx, cy = int(landmarks[index][0]), int(landmarks[index][1])
                patch = frame[max(0, cy - radius):cy + radius, max(0, cx - radius):cx + radius]
                if patch.size and min(patch.shape[:2]) >= 8:
                    patches.append(patch)
        if not patches:
            hh, ww = roi.shape[:2]
            patches = [roi[int(hh * .45):int(hh * .65), int(ww * .35):int(ww * .65)]]

        cues = {}
        laps = [float(cv2.Laplacian(cv2.cvtColor(p, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()) for p in patches]
        cb = [float(np.std(cv2.cvtColor(p, cv2.COLOR_BGR2YCrCb)[:, :, 2])) for p in patches]
        skin_lap, skin_cb = float(np.mean(laps)), float(np.mean(cb))
        cues["raster_texture"] = ramp(skin_lap, 700.0, 1500.0)
        cues["chroma_gamut"] = ramp(skin_cb, 10.0, 16.0)
        cheek_gray = cv2.cvtColor(patches[0], cv2.COLOR_BGR2GRAY)
        cues["frequency"] = max(ramp(frequency_ratio(cheek_gray), 0.72, 0.80),
                                ramp(frequency_ratio(gray_roi), 0.74, 0.82))
        cues["moire"] = ramp(moire_peak_ratio(gray_roi), 18.0, 40.0)
        specular = float(np.count_nonzero(gray_roi > 248)) / gray_roi.size
        cues["glare"] = ramp(specular, 0.06, 0.16)
        patch = patches[0]
        br = float(patch[:, :, 0].mean()) / (float(patch[:, :, 2].mean()) + 1e-5)
        cues["spectral"] = ramp(br, 0.85, 1.05) * ramp(skin_lap, 250.0, 500.0)
        hist = lbp_histogram(gray_roi)
        entropy = -float(np.sum(hist * np.log2(hist + 1e-10)))
        cues["flat_texture"] = ramp(-entropy, -4.8, -4.0)
        cues["bezel"] = bezel_score(frame, face)

        remaining = 1.0
        for name, value in cues.items():
            remaining *= 1.0 - self.WEIGHTS[name] * value
        return ScreenResult(float(1.0 - remaining), {k: round(v, 3) for k, v in cues.items()})
