"""Plain data passed between the HazePAD layers. No model code lives here."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

# Landmark indices of the MediaPipe 478-point face mesh used by several layers.
NOSE_TIP = 1
FOREHEAD = 10
CHIN = 152
RIGHT_EYE_OUTER, RIGHT_EYE_INNER = 33, 133      # subject's right eye (image left)
LEFT_EYE_INNER, LEFT_EYE_OUTER = 362, 263       # subject's left eye (image right)
RIGHT_CHEEK_EDGE, LEFT_CHEEK_EDGE = 234, 454
MOUTH_RIGHT, MOUTH_LEFT = 61, 291
UPPER_LIP, LOWER_LIP = 13, 14
# A spread of stable points (eyes, brows, nose, mouth corners, jaw, cheeks) for motion analysis.
STABLE_POINTS = (1, 4, 6, 10, 33, 61, 70, 105, 133, 152, 168, 197, 234, 263, 291, 300, 334,
                 362, 454, 58, 288, 172, 397, 127, 356, 9, 2, 98, 327, 50, 280, 205, 425)


@dataclass(frozen=True)
class HeadPose:
    yaw: float    # degrees, positive when the subject turns to their own left
    pitch: float  # degrees, positive when the subject looks up
    roll: float   # degrees


@dataclass
class QualityReport:
    ok: bool
    reasons: tuple = ()
    face_px: float = 0.0
    brightness: float = 0.0
    clipped: float = 0.0
    sharpness: float = 0.0
    detection_score: float = 0.0
    faces: int = 0

    @property
    def status(self) -> str:
        if self.ok:
            return "ok"
        return self.reasons[0] if self.reasons else "poor_quality"


@dataclass
class PassiveResult:
    p_real_v2: float
    p_real_v1se: float

    @property
    def p_real_min(self) -> float:
        return min(self.p_real_v2, self.p_real_v1se)

    @property
    def disagreement(self) -> float:
        return abs(self.p_real_v2 - self.p_real_v1se)


@dataclass
class ScreenResult:
    suspicion: float                 # 0..1 supporting evidence of a display or print
    cues: dict = field(default_factory=dict)


@dataclass
class FrameObservation:
    seq: int
    captured_at: float               # monotonic seconds, set by the camera worker
    analyzed_at: float               # monotonic seconds, when analysis began
    frame_digest: bytes              # digest of a small grey thumbnail for duplicate detection
    thumbnail: np.ndarray | None     # 160-pixel-wide grey copy for optical flow
    frame_width: int = 0             # width of the analysed frame, to scale boxes onto the thumbnail
    faces: int = 0
    face: np.ndarray | None = None   # YuNet row: x, y, w, h, 5 keypoints, score
    quality: QualityReport | None = None
    landmarks: np.ndarray | None = None  # (478, 3) pixel x, y and MediaPipe z scaled like x
    blendshapes: dict | None = None
    pose: HeadPose | None = None
    embedding: np.ndarray | None = None  # L2-normalised SFace feature
    identity_score: float | None = None
    passive: PassiveResult | None = None
    screen: ScreenResult | None = None
    errors: tuple = ()               # component failures; any entry makes the frame unusable

    @property
    def usable(self) -> bool:
        return not self.errors and self.face is not None and self.quality is not None and self.quality.ok
