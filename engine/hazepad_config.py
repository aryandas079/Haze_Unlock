"""HazePAD configuration: every security threshold in one place, with hard safety bounds.

Defaults are conservative engineering values, not calibrated measurements. Run
training/calibrate.py on your own genuine and attack recordings to tune them.

Overrides are read from data/hazepad_config.json. Because that folder is writable by the
signed-in user, an override may only move a threshold inside its [floor, ceiling] range:
values that would loosen security past the floor are ignored. This keeps a tampered
config from silently disabling anti-spoofing.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field, fields, replace
from typing import Any

log = logging.getLogger("hazepad.config")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_FILE = os.path.join(ROOT, "data", "hazepad_config.json")


def bounded(default, floor, ceiling, doc=""):
    """A numeric setting with the range an override may choose from."""
    return field(default=default, metadata={"floor": floor, "ceiling": ceiling, "doc": doc})


@dataclass(frozen=True)
class QualityConfig:
    min_face_px: int = bounded(80, 64, 400, "Smallest face box side accepted for verification.")
    min_brightness: float = bounded(45.0, 30.0, 120.0, "Mean face luminance below this is too dark.")
    max_brightness: float = bounded(225.0, 180.0, 245.0, "Mean face luminance above this is overexposed.")
    max_clipped_fraction: float = bounded(0.20, 0.02, 0.30, "Share of saturated face pixels allowed.")
    min_sharpness: float = bounded(18.0, 8.0, 200.0, "Laplacian variance of the normalised face crop.")
    min_detection_score: float = bounded(0.80, 0.70, 0.99, "YuNet confidence required for the tracked face.")
    max_abs_yaw_deg: float = bounded(35.0, 15.0, 35.0, "Head yaw allowed for identity frames.")
    max_abs_pitch_deg: float = bounded(30.0, 15.0, 30.0, "Head pitch allowed for identity frames.")
    max_abs_roll_deg: float = bounded(30.0, 10.0, 30.0, "Head roll allowed for identity frames.")
    min_second_face_ratio: float = bounded(0.35, 0.20, 0.60,
                                           "A second face larger than this share of the main face aborts.")


@dataclass(frozen=True)
class IdentityConfig:
    frame_accept: float = bounded(0.45, 0.42, 0.80, "SFace top-k cosine needed for a frame to count as a match.")
    session_accept: float = bounded(0.50, 0.45, 0.85, "Median frame score needed across the session.")
    hard_reject: float = bounded(0.25, 0.15, 0.40, "Below this the face is treated as a different person.")
    top_k: int = bounded(3, 1, 5, "Templates averaged per frame.")
    min_frames: int = bounded(3, 3, 12, "Matching frames required per decision.")
    track_continuity: float = bounded(0.40, 0.35, 0.80,
                                      "Cosine between consecutive frames' embeddings of one face track.")


@dataclass(frozen=True)
class PassiveConfig:
    frame_live: float = bounded(0.70, 0.60, 0.99, "Both MiniFASNet models must exceed this real-face probability.")
    frame_spoof: float = bounded(0.20, 0.05, 0.40, "Below this on both models the frame is spoof evidence.")
    session_live_median: float = bounded(0.80, 0.70, 0.99, "Median of the per-frame minimum across models.")
    max_disagreement: float = bounded(0.45, 0.20, 0.45, "Larger gaps between the two models mean uncertain.")
    min_frames: int = bounded(3, 3, 12, "Distinct frames with passive evidence per decision.")
    spoof_frames_to_reject: int = bounded(2, 1, 4, "Spoof-evidence frames that end the attempt as REJECTED.")


@dataclass(frozen=True)
class TemporalConfig:
    min_frames: int = bounded(4, 4, 30, "Fresh frames required before any decision.")
    min_window_ms: float = bounded(300.0, 300.0, 3000.0, "Shortest evidence window.")
    max_frame_gap_ms: float = bounded(400.0, 150.0, 600.0, "A longer gap between frames resets the track.")
    max_frame_age_ms: float = bounded(250.0, 100.0, 400.0, "Frames older than this when analysed are stale.")
    max_face_gap_ms: float = bounded(600.0, 300.0, 1000.0,
                                     "Longer than this without a usable face resets the track and all evidence.")
    duplicate_frames_to_reject: int = bounded(3, 1, 5, "Identical consecutive frames tolerated before integrity failure.")
    min_nonrigid_residual: float = bounded(0.010, 0.006, 0.05,
                                           "Landmark residual after the best planar homography, in face widths.")
    min_motion: float = bounded(0.004, 0.002, 0.03, "Median landmark motion needed to prove the scene is not frozen.")
    max_motion: float = bounded(0.25, 0.10, 0.25, "Faster motion than this per frame is treated as unusable.")
    max_coupled_background_ratio: float = bounded(0.80, 0.30, 0.90,
                                                  "Background moving with the face at this ratio suggests a handheld display.")
    natural_cue_wait_ms: float = bounded(1500.0, 500.0, 3000.0,
                                         "How long to wait for a natural cue before asking for a challenge.")


@dataclass(frozen=True)
class ChallengeConfig:
    enabled: bool = True
    validity_ms: float = bounded(4500.0, 2500.0, 6000.0, "Time allowed to perform a challenge.")
    yaw_delta_deg: float = bounded(12.0, 8.0, 25.0, "Head turn required for left/right challenges.")
    pitch_delta_deg: float = bounded(9.0, 6.0, 20.0, "Head tilt required for up/down challenges.")
    expression_delta: float = bounded(0.35, 0.25, 0.80, "Blendshape rise required for expression challenges.")
    hold_frames: int = bounded(2, 2, 6, "Consecutive frames the action must be held.")
    max_per_session: int = bounded(2, 1, 3, "Challenges issued before the attempt ends.")
    # Accessibility: users can drop movements they cannot perform. At least one must remain.
    allowed: tuple = ("turn_left", "turn_right", "look_up", "smile", "blink")


@dataclass(frozen=True)
class SessionConfig:
    timeout_ms: float = bounded(3500.0, 1500.0, 8000.0, "Biometric attempt duration before TIMEOUT.")
    challenge_extension_ms: float = bounded(5000.0, 0.0, 8000.0, "Extra time granted while a challenge runs.")
    result_ttl_ms: float = bounded(2000.0, 500.0, 3000.0, "How long a VERIFIED response may be used.")
    max_failures: int = bounded(5, 1, 5, "Failed face attempts before face unlock locks out.")
    lockout_base_s: float = bounded(30.0, 30.0, 3600.0, "First lockout; doubles with each further failure.")
    lockout_max_s: float = bounded(900.0, 300.0, 86400.0, "Longest single lockout.")


@dataclass(frozen=True)
class ScreenConfig:
    suspicion_reject: float = bounded(0.85, 0.70, 0.95, "Screen-cue score that counts as spoof evidence.")
    suspicion_uncertain: float = bounded(0.55, 0.40, 0.70, "Screen-cue score that requires a challenge.")


@dataclass(frozen=True)
class HazePadConfig:
    quality: QualityConfig = field(default_factory=QualityConfig)
    identity: IdentityConfig = field(default_factory=IdentityConfig)
    passive: PassiveConfig = field(default_factory=PassiveConfig)
    temporal: TemporalConfig = field(default_factory=TemporalConfig)
    challenge: ChallengeConfig = field(default_factory=ChallengeConfig)
    session: SessionConfig = field(default_factory=SessionConfig)
    screen: ScreenConfig = field(default_factory=ScreenConfig)
    # Experimental research module: never part of the authentication decision.
    illumination_research: bool = False
    # Accept the unauthenticated pre-2.0 "VERIFY" pipe command from an older provider DLL.
    allow_legacy_provider: bool = True
    # Face verification inside Windows credential dialogs (UAC, network prompts). Off by default.
    allow_credential_dialogs: bool = False


CHALLENGE_TYPES = ("turn_left", "turn_right", "look_up", "look_down", "smile", "open_mouth", "blink")
def _apply_section(section, overrides: dict, path: str):
    changes = {}
    for item in fields(section):
        if item.name not in overrides:
            continue
        value = overrides[item.name]
        meta = item.metadata
        current = getattr(section, item.name)
        if item.name == "allowed":
            chosen = tuple(v for v in value if v in CHALLENGE_TYPES) if isinstance(value, list) else ()
            if chosen:
                changes[item.name] = chosen
            else:
                log.warning("%s.allowed must list at least one known challenge; keeping defaults", path)
            continue
        if isinstance(current, bool):
            if isinstance(value, bool):
                changes[item.name] = value
            continue
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            log.warning("%s.%s ignored: not a number", path, item.name)
            continue
        floor, ceiling = meta.get("floor"), meta.get("ceiling")
        if floor is not None and not (floor <= value <= ceiling):
            log.warning("%s.%s=%r ignored: outside the safe range [%s, %s]", path, item.name, value, floor, ceiling)
            continue
        changes[item.name] = type(current)(value)
    return replace(section, **changes) if changes else section


def load_config(path: str | None = None) -> HazePadConfig:
    """Load overrides; any problem leaves the conservative defaults in place."""
    config = HazePadConfig()
    path = path or CONFIG_FILE
    try:
        with open(path, encoding="utf-8") as handle:
            data: Any = json.load(handle)
    except FileNotFoundError:
        return config
    except (OSError, ValueError) as exc:
        log.warning("HazePAD config unreadable (%s); using defaults", exc)
        return config
    if not isinstance(data, dict):
        return config
    changes = {}
    for item in fields(config):
        value = data.get(item.name)
        if value is None:
            continue
        current = getattr(config, item.name)
        if isinstance(current, bool):
            if isinstance(value, bool):
                changes[item.name] = value
        elif isinstance(value, dict):
            changes[item.name] = _apply_section(current, value, item.name)
    if not config.challenge.allowed:
        changes["challenge"] = replace(config.challenge, allowed=ChallengeConfig.allowed)
    return replace(config, **changes) if changes else config


def describe(config: HazePadConfig) -> dict:
    """Non-sensitive summary for diagnostics (no thresholds, which stay internal)."""
    return {
        "challenge_enabled": config.challenge.enabled,
        "challenge_types": list(config.challenge.allowed),
        "illumination_research": config.illumination_research,
        "legacy_provider_allowed": config.allow_legacy_provider,
        "credential_dialogs_allowed": config.allow_credential_dialogs,
        "max_failures": config.session.max_failures,
    }
