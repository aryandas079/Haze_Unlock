"""Layer 1: camera and image quality. Poor frames are inconclusive, never a pass."""
from __future__ import annotations

import math

import cv2
import numpy as np

from engine.hazepad_config import QualityConfig
from engine.observation import (CHIN, FOREHEAD, LEFT_CHEEK_EDGE, LEFT_EYE_OUTER, RIGHT_CHEEK_EDGE,
                                RIGHT_EYE_OUTER, HeadPose, QualityReport)

# User-facing reasons, in priority order.
TOO_DARK = "insufficient_lighting"
TOO_BRIGHT = "overexposed"
TOO_SMALL = "move_closer"
BLURRY = "hold_still"
LOW_CONFIDENCE = "face_unclear"
MULTIPLE = "multiple_faces"
POSE = "face_the_camera"
NO_LANDMARKS = "landmarks_unavailable"
PARTIAL = "face_partly_outside"


def head_pose(landmarks: np.ndarray) -> HeadPose | None:
    """Estimate yaw, pitch and roll from MediaPipe landmarks in pixel space.

    MediaPipe's z is an estimate inferred from appearance, not measured depth, so these
    angles are only used for coarse gating and challenge direction. They are never
    treated as proof of a three-dimensional face.
    """
    if landmarks is None or len(landmarks) < 468:
        return None
    r, l = landmarks[RIGHT_CHEEK_EDGE], landmarks[LEFT_CHEEK_EDGE]
    yaw = math.degrees(math.atan2(l[2] - r[2], l[0] - r[0]))
    top, bottom = landmarks[FOREHEAD], landmarks[CHIN]
    pitch = math.degrees(math.atan2(top[2] - bottom[2], bottom[1] - top[1]))
    re, le = landmarks[RIGHT_EYE_OUTER], landmarks[LEFT_EYE_OUTER]
    roll = math.degrees(math.atan2(le[1] - re[1], le[0] - re[0]))
    if not all(map(math.isfinite, (yaw, pitch, roll))):
        return None
    return HeadPose(yaw, pitch, roll)


def assess(frame: np.ndarray, face: np.ndarray | None, faces: np.ndarray | None,
           landmarks: np.ndarray | None, pose: HeadPose | None, config: QualityConfig) -> QualityReport:
    if face is None:
        return QualityReport(False, ("no_face",), faces=0)
    height, width = frame.shape[:2]
    x, y, w, h = (float(v) for v in face[:4])
    score = float(face[14]) if len(face) > 14 else 0.0
    reasons = []

    count = 1
    if faces is not None and len(faces) > 1:
        main_area = w * h
        count = sum(1 for other in faces if float(other[2]) * float(other[3]) >= config.min_second_face_ratio * main_area)
        if count > 1:
            reasons.append(MULTIPLE)

    if x < -0.05 * w or y < -0.05 * h or x + w > width * 1.0 + 0.05 * w or y + h > height + 0.05 * h:
        reasons.append(PARTIAL)
    if min(w, h) < config.min_face_px:
        reasons.append(TOO_SMALL)
    if score < config.min_detection_score:
        reasons.append(LOW_CONFIDENCE)

    x1, y1 = max(0, int(x)), max(0, int(y))
    x2, y2 = min(width, int(x + w)), min(height, int(y + h))
    crop = frame[y1:y2, x1:x2]
    brightness = clipped = sharpness = 0.0
    if crop.size:
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
        brightness = float(gray.mean())
        clipped = float(np.count_nonzero((gray <= 4) | (gray >= 251))) / gray.size
        # Sharpness on a size-normalised crop so distance does not change the scale.
        norm = cv2.resize(gray, (112, 112), interpolation=cv2.INTER_AREA)
        sharpness = float(cv2.Laplacian(norm, cv2.CV_64F).var())
        if brightness < config.min_brightness:
            reasons.append(TOO_DARK)
        elif brightness > config.max_brightness:
            reasons.append(TOO_BRIGHT)
        if clipped > config.max_clipped_fraction and TOO_DARK not in reasons:
            reasons.append(TOO_BRIGHT if brightness > 128 else TOO_DARK)
        if sharpness < config.min_sharpness:
            reasons.append(BLURRY)
    else:
        reasons.append(PARTIAL)

    if landmarks is None or pose is None:
        # Missing landmarks is missing evidence: inconclusive, never a pass.
        reasons.append(NO_LANDMARKS)
    elif (abs(pose.yaw) > config.max_abs_yaw_deg or abs(pose.pitch) > config.max_abs_pitch_deg
          or abs(pose.roll) > config.max_abs_roll_deg):
        reasons.append(POSE)

    order = (MULTIPLE, TOO_DARK, TOO_BRIGHT, TOO_SMALL, PARTIAL, NO_LANDMARKS, POSE, BLURRY, LOW_CONFIDENCE)
    reasons = tuple(sorted(set(reasons), key=order.index))
    return QualityReport(not reasons, reasons, min(w, h), brightness, clipped, sharpness, score, count)
