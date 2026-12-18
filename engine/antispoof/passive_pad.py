"""Layer 2: passive AI anti-spoofing with two pretrained MiniFASNet models.

Both networks come from minivision-ai/Silent-Face-Anti-Spoofing (Apache-2.0) and were
converted by training/export_onnx.py, which checks the ONNX output against PyTorch.
Preprocessing mirrors the reference predictor exactly: a square box around the detected
face, expanded by the model's scale (2.7 for V2, 4.0 for V1-SE), resized to 80x80,
BGR channel order, float32 0-255 with no normalisation, NCHW. Class 1 means "real".

Each frame yields one real-face probability per model. The session aggregator in the
decision engine combines them conservatively (see PassiveAggregator).
"""
from __future__ import annotations

import logging
import threading

import cv2
import numpy as np

from engine import model_registry
from engine.hazepad_config import PassiveConfig
from engine.observation import PassiveResult

log = logging.getLogger("hazepad.passive")

MODELS = (("pad_minifasnet_v2", 2.7), ("pad_minifasnet_v1se", 4.0))
REAL_CLASS = 1
INPUT_SIZE = 80


def crop_box(src_w: int, src_h: int, bbox, scale: float):
    """Port of CropImage._get_new_box from the reference repository."""
    x, y, box_w, box_h = (float(v) for v in bbox[:4])
    scale = min((src_h - 1) / box_h, min((src_w - 1) / box_w, scale))
    new_w, new_h = box_w * scale, box_h * scale
    center_x, center_y = box_w / 2 + x, box_h / 2 + y
    left, top = center_x - new_w / 2, center_y - new_h / 2
    right, bottom = center_x + new_w / 2, center_y + new_h / 2
    if left < 0:
        right -= left
        left = 0
    if top < 0:
        bottom -= top
        top = 0
    if right > src_w - 1:
        left -= right - src_w + 1
        right = src_w - 1
    if bottom > src_h - 1:
        top -= bottom - src_h + 1
        bottom = src_h - 1
    return int(left), int(top), int(right), int(bottom)


def crop_input(frame: np.ndarray, bbox, scale: float) -> np.ndarray:
    height, width = frame.shape[:2]
    left, top, right, bottom = crop_box(width, height, bbox, scale)
    patch = frame[top:bottom + 1, left:right + 1]
    patch = cv2.resize(patch, (INPUT_SIZE, INPUT_SIZE))
    return np.ascontiguousarray(patch.transpose(2, 0, 1)[None], dtype=np.float32)


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=-1, keepdims=True)
    exp = np.exp(shifted)
    return exp / exp.sum(axis=-1, keepdims=True)


class _Runner:
    """ONNX Runtime when installed (preferred), otherwise OpenCV DNN. Both are verified equal."""

    def __init__(self, path: str, prefer_onnxruntime: bool = True):
        self.backend = "opencv-dnn"
        self._session = None
        self._net = None
        if prefer_onnxruntime:
            try:
                import onnxruntime as ort
                options = ort.SessionOptions()
                options.intra_op_num_threads = 1
                options.inter_op_num_threads = 1
                options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                self._session = ort.InferenceSession(path, options, providers=["CPUExecutionProvider"])
                self.backend = "onnxruntime"
            except ImportError:
                self._session = None
        if self._session is None:
            self._net = cv2.dnn.readNetFromONNX(path)

    def __call__(self, tensor: np.ndarray) -> np.ndarray:
        if self._session is not None:
            return self._session.run(None, {"input": tensor})[0]
        self._net.setInput(tensor)
        return self._net.forward()


class PassivePAD:
    def __init__(self, config: PassiveConfig | None = None, prefer_onnxruntime: bool = True):
        self.config = config or PassiveConfig()
        self._lock = threading.Lock()
        self._runners = []
        self.versions = {}
        manifest = model_registry.load_manifest()
        for key, scale in MODELS:
            verified = model_registry.verify(key, manifest)  # raises ModelIntegrityError
            self._runners.append((_Runner(verified.path, prefer_onnxruntime), scale))
            self.versions[key] = verified.version
        self.backend = self._runners[0][0].backend

    def warm_up(self):
        dummy = np.zeros((1, 3, INPUT_SIZE, INPUT_SIZE), np.float32)
        for runner, _ in self._runners:
            runner(dummy)

    def probabilities(self, frame: np.ndarray, bbox) -> PassiveResult:
        """Real-face probability from each model for one raw (unenhanced) BGR frame."""
        if frame is None or frame.ndim != 3 or bbox is None or float(bbox[2]) <= 1 or float(bbox[3]) <= 1:
            raise ValueError("passive PAD needs a colour frame and a face box")
        values = []
        with self._lock:
            for runner, scale in self._runners:
                logits = runner(crop_input(frame, bbox, scale))
                probs = _softmax(np.asarray(logits, dtype=np.float64).reshape(1, -1))[0]
                if probs.shape[0] != 3 or not np.all(np.isfinite(probs)):
                    raise ValueError("passive PAD produced an invalid output")
                values.append(float(probs[REAL_CLASS]))
        return PassiveResult(values[0], values[1])

    def frame_verdict(self, result: PassiveResult) -> str:
        """'live', 'spoof' or 'uncertain' for a single frame. Never a final decision."""
        cfg = self.config
        if result.disagreement > cfg.max_disagreement:
            return "uncertain"
        if result.p_real_min >= cfg.frame_live:
            return "live"
        if max(result.p_real_v2, result.p_real_v1se) < cfg.frame_spoof:
            return "spoof"
        return "uncertain"


class PassiveAggregator:
    """Combine per-frame results across a session without plain averaging.

    LIVE needs enough frames, every counted frame live on both models, and a high median of
    the weaker model. Spoof frames are counted separately and end the attempt. Disagreement
    and missing inference results only ever add uncertainty.
    """

    def __init__(self, config: PassiveConfig):
        self.config = config
        self.live_scores: list[float] = []
        self.spoof_frames = 0
        self.uncertain_frames = 0
        self.missing_frames = 0

    def reset(self):
        self.__init__(self.config)

    def add(self, result: PassiveResult | None, verdict: str | None):
        if result is None or verdict is None:
            self.missing_frames += 1
            return
        if verdict == "spoof":
            self.spoof_frames += 1
        elif verdict == "uncertain":
            self.uncertain_frames += 1
        self.live_scores.append(result.p_real_min)

    @property
    def frames(self) -> int:
        return len(self.live_scores)

    def verdict(self) -> str:
        cfg = self.config
        if self.spoof_frames >= cfg.spoof_frames_to_reject:
            return "spoof"
        if self.frames < cfg.min_frames:
            return "insufficient"
        median = float(np.median(self.live_scores))
        # At most one in five frames may be uncertain (motion blur, a blink) for a LIVE verdict.
        if (self.spoof_frames == 0 and self.uncertain_frames * 5 <= self.frames
                and self.missing_frames * 5 <= self.frames and median >= cfg.session_live_median):
            return "live"
        if self.spoof_frames == 0 and median >= cfg.frame_spoof:
            return "uncertain"
        return "spoof" if median < cfg.frame_spoof else "uncertain"
