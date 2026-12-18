"""
Haze Unlock - Face Engine (model holder)
----------------------------------------
Loads and owns the vision models once per process, after checking each file against
models/model_manifest.json:
  * OpenCV YuNet: face detection with 5 keypoints
  * OpenCV SFace: 128-d identity embedding (cosine similarity)
  * MediaPipe Face Landmarker: 478 landmarks and 52 blendshapes
  * HazePAD passive models (MiniFASNet V2 and V1-SE), loaded lazily

Liveness decisions are made by engine.decision_engine on many frames, never here. The
legacy check_liveness() API is kept for older callers and now runs the same multi-frame
decision engine, so it cannot approve a single frame.

Made by Aryan Das | GitHub: @aryandas079 | LinkedIn: @iam-aryandas
"""

import os
import threading
import time

import cv2
import numpy as np

from engine import model_registry
from engine.hazepad_config import load_config

# MediaPipe FaceLandmarker (478 landmarks + 52 blendshapes)
try:
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision as mp_vision
    _MEDIAPIPE_AVAILABLE = True
except ImportError:
    _MEDIAPIPE_AVAILABLE = False

# Landmark color-coding for visualization (index ranges -> BGR color)
_EYE_INDICES = set(range(33, 134)) | set(range(362, 264))
_IRIS_INDICES = set(range(468, 478))
_BROW_INDICES = set(range(46, 56)) | set(range(276, 286))
_LIP_INDICES = set(range(61, 147)) | set(range(78, 309))
_NOSE_INDICES = {1, 2, 4, 5, 6, 19, 94, 97, 98, 99, 125, 126, 127, 128, 129, 209}
_JAW_INDICES = set(range(0, 18)) | set(range(199, 209))


# 14 barycentric weights per mesh triangle (visualisation only).
_BARY_WEIGHTS = np.array([
    [0.70, 0.15, 0.15], [0.15, 0.70, 0.15], [0.15, 0.15, 0.70],
    [0.50, 0.50, 0.00], [0.50, 0.00, 0.50], [0.00, 0.50, 0.50],
    [0.34, 0.33, 0.33], [0.45, 0.45, 0.10], [0.10, 0.45, 0.45],
    [0.45, 0.10, 0.45], [0.60, 0.20, 0.20], [0.20, 0.60, 0.20],
    [0.25, 0.25, 0.50], [0.50, 0.25, 0.25]], dtype=np.float32)


class LandmarkerUnavailable(RuntimeError):
    """MediaPipe or its model is missing: liveness evidence cannot be collected."""




class FaceEngine:
    """Persistent model holder shared by detection, recognition and HazePAD."""

    def __init__(self,
                 detector_path=None,
                 recognizer_path=None,
                 landmarker_path=None,
                 score_threshold=0.40,
                 nms_threshold=0.30,
                 cosine_threshold=None,
                 verify_models=True):
        self.config = load_config()
        self.cosine_threshold = self.config.identity.frame_accept if cosine_threshold is None else cosine_threshold
        self._lock = threading.RLock()
        manifest = model_registry.load_manifest() if verify_models else None

        def resolve(path, key):
            if path is not None:
                return path if os.path.isabs(path) else os.path.join(model_registry.ROOT, path)
            if verify_models:
                return model_registry.verify(key, manifest).path  # raises ModelIntegrityError
            return os.path.join(model_registry.MODELS_DIR, manifest_file(key))

        def manifest_file(key):
            return model_registry.load_manifest()["models"][key]["file"]

        detector_path = resolve(detector_path, "face_detector")
        recognizer_path = resolve(recognizer_path, "face_recognizer")
        try:
            landmarker_path = resolve(landmarker_path, "face_landmarker")
        except model_registry.ModelIntegrityError:
            landmarker_path = None  # presence detection still works; liveness will fail closed

        self.detector = cv2.FaceDetectorYN.create(
            model=detector_path, config="", input_size=(320, 240),
            score_threshold=score_threshold, nms_threshold=nms_threshold, top_k=5)
        self.recognizer = cv2.FaceRecognizerSF.create(model=recognizer_path, config="")

        self._landmarker = None
        self._mp_lock = threading.Lock()
        if _MEDIAPIPE_AVAILABLE and landmarker_path and os.path.exists(landmarker_path):
            try:
                options = mp_vision.FaceLandmarkerOptions(
                    base_options=mp_python.BaseOptions(model_asset_path=landmarker_path),
                    output_face_blendshapes=True,
                    output_facial_transformation_matrixes=False,
                    num_faces=1,
                    min_face_detection_confidence=0.5,
                    min_face_presence_confidence=0.5,
                    min_tracking_confidence=0.5,
                    running_mode=mp_vision.RunningMode.IMAGE)
                self._landmarker = mp_vision.FaceLandmarker.create_from_options(options)
            except Exception:
                self._landmarker = None

        self._passive = None
        self._passive_error = None
        self._legacy = None
        self._canonical_triangles = None
        tri_path = os.path.join(model_registry.MODELS_DIR, "canonical_triangles.npy")
        if os.path.exists(tri_path):
            try:
                self._canonical_triangles = np.load(tri_path, allow_pickle=False)
            except Exception:
                self._canonical_triangles = None
        self.clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))

    # ------------------------------------------------------------------
    # Components
    # ------------------------------------------------------------------

    @property
    def landmarker_available(self):
        return self._landmarker is not None

    def passive_pad(self):
        """MiniFASNet models, loaded once. Raises if they are missing or fail verification."""
        if self._passive is None and self._passive_error is None:
            try:
                from engine.antispoof.passive_pad import PassivePAD
                self._passive = PassivePAD(self.config.passive)
                self._passive.warm_up()
            except Exception as exc:
                self._passive_error = exc
        if self._passive is None:
            raise model_registry.ModelIntegrityError(f"Anti-spoofing models unavailable: {self._passive_error}")
        return self._passive

    def close(self):
        """Release the MediaPipe graph explicitly (avoids noisy teardown at interpreter exit)."""
        with self._lock:
            landmarker, self._landmarker = self._landmarker, None
        if landmarker is not None:
            try:
                landmarker.close()
            except Exception:
                pass

    def warm_up(self):
        """Run every model once so the first real verification is not slowed by lazy init."""
        dummy = np.zeros((480, 640, 3), np.uint8)
        dummy[160:320, 240:400] = 128
        self.detect_faces(dummy)
        box = np.array([240, 160, 160, 160, 280, 220, 360, 220, 320, 260, 290, 290, 350, 290, 0.9], np.float32)
        try:
            self.extract_features(dummy, box)
        except cv2.error:
            pass
        if self._landmarker is not None:
            try:
                self.landmarks_for(dummy, box)
            except Exception:
                pass
        try:
            self.passive_pad()
        except model_registry.ModelIntegrityError:
            pass

    # ------------------------------------------------------------------
    # Low-light preprocessing
    # ------------------------------------------------------------------

    def preprocess_lighting(self, frame):
        """Adaptive gamma + CLAHE (LAB L channel) + equalisation for very dark frames.

        Used for detection fallback and, below a fixed brightness, for identity embeddings.
        Never used for anti-spoofing inputs, which must see the raw camera image.
        """
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        mean_brightness = float(np.mean(gray))
        if mean_brightness < 75.0:
            gamma = 0.40 + 0.45 * (mean_brightness / 75.0)
            lut = np.array([min(255, int((i / 255.0) ** gamma * 255.0)) for i in range(256)], dtype=np.uint8)
            frame = cv2.LUT(frame, lut)
        lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
        l_chan, a_chan, b_chan = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=4.0 if mean_brightness < 45.0 else 2.5, tileGridSize=(8, 8))
        l_enh = clahe.apply(l_chan)
        if mean_brightness < 20.0:
            l_enh = cv2.equalizeHist(l_enh)
        return cv2.cvtColor(cv2.merge((l_enh, a_chan, b_chan)), cv2.COLOR_LAB2BGR)

    # ------------------------------------------------------------------
    # Detection
    # ------------------------------------------------------------------

    def _detect(self, frame, threshold=None):
        h, w = frame.shape[:2]
        with self._lock:
            self.detector.setInputSize((w, h))
            original = self.detector.getScoreThreshold()
            try:
                if threshold is not None:
                    self.detector.setScoreThreshold(threshold)
                _, faces = self.detector.detect(frame)
            finally:
                self.detector.setScoreThreshold(original)
        return faces

    def detect_faces(self, frame):
        """All faces, largest first, with a low-light enhancement retry. None when none found."""
        faces = self._detect(frame)
        if faces is None or len(faces) == 0:
            enhanced = self.preprocess_lighting(frame)
            faces = self._detect(enhanced)
            if (faces is None or len(faces) == 0) and float(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).mean()) < 85.0:
                faces = self._detect(enhanced, 0.28)
        if faces is None or len(faces) == 0:
            return None
        order = np.argsort(-(faces[:, 2] * faces[:, 3]))
        return faces[order]

    def detect_face(self, frame):
        """Primary face (largest) as (face, status_msg) or (None, msg). Kept for presence monitoring."""
        faces = self.detect_faces(frame)
        if faces is None:
            return None, "No face detected"
        return faces[0], "Face detected"

    # ------------------------------------------------------------------
    # Landmarks
    # ------------------------------------------------------------------

    def _run_landmarker(self, image):
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        with self._mp_lock:
            return self._landmarker.detect(mp_image)

    def landmarks_for(self, frame, face):
        """478 landmarks (pixel x, y and z scaled like x) and blendshapes for one face.

        Runs MediaPipe on a padded crop around the detected face, which is faster than the
        full frame and keeps landmarks bound to the tracked face. Returns (None, None) when
        no landmarks are found; raises LandmarkerUnavailable when MediaPipe is missing.
        """
        if self._landmarker is None:
            raise LandmarkerUnavailable("MediaPipe face landmarker unavailable")
        height, width = frame.shape[:2]
        x, y, w, h = (float(v) for v in face[:4])
        pad = 0.45 * max(w, h)
        x1, y1 = int(max(0, x - pad)), int(max(0, y - pad))
        x2, y2 = int(min(width, x + w + pad)), int(min(height, y + h + pad))
        crop = frame[y1:y2, x1:x2]
        if crop.size == 0:
            return None, None
        result = self._run_landmarker(crop)
        if not result.face_landmarks:
            return None, None
        cw, ch = float(x2 - x1), float(y2 - y1)
        points = np.array([[p.x * cw + x1, p.y * ch + y1, p.z * cw] for p in result.face_landmarks[0]],
                          dtype=np.float32)
        center_x, center_y = points[:468, 0].mean(), points[:468, 1].mean()
        if not (x - 0.25 * w <= center_x <= x + 1.25 * w and y - 0.25 * h <= center_y <= y + 1.25 * h):
            return None, None  # landmarks belong to a different face in the crop
        shapes = {}
        if result.face_blendshapes:
            shapes = {b.category_name: float(b.score) for b in result.face_blendshapes[0]}
        return points, shapes

    def get_face_landmarks_478(self, frame):
        """Legacy visualisation helper: (landmarks [478 points], blendshapes, None) or Nones."""
        if self._landmarker is None:
            return None, None, None
        result = self._run_landmarker(frame)
        if not result.face_landmarks:
            return None, None, None
        blendshapes = result.face_blendshapes[0] if result.face_blendshapes else []
        return result.face_landmarks[0], blendshapes, None

    # ------------------------------------------------------------------
    # Embedding extraction and matching
    # ------------------------------------------------------------------

    def extract_features(self, frame, face):
        """Align and extract the 128-d SFace feature (not normalised; see identity_engine)."""
        with self._lock:
            aligned = self.recognizer.alignCrop(frame, face)
            return self.recognizer.feature(aligned)

    def match_face(self, query_feature, enrolled_features):
        """Single-frame cosine match (top-k mean of normalised templates).

        Diagnostic only: a single-frame match never authenticates. Returns
        (is_match, score) where score is a cosine similarity, not a probability.
        """
        from engine.identity_engine import IdentityEngine
        if enrolled_features is None or len(enrolled_features) == 0:
            return False, 0.0
        score = IdentityEngine(enrolled_features, self.config.identity).score(query_feature)
        return score >= self.cosine_threshold, float(score)

    # ------------------------------------------------------------------
    # Legacy liveness API (multi-frame, fail closed)
    # ------------------------------------------------------------------

    def check_liveness(self, frame, face=None, enhanced=None):
        """Feed one frame to a running liveness session; True only once it is VERIFIED.

        Kept for older callers. The session spans calls until reset_blink_history(), so
        approval always needs the full multi-frame evidence. Returns
        (is_live, progress 0..1, status message).
        """
        if self._legacy is None:
            self._legacy = _LegacyLiveness(self)
        return self._legacy.feed(frame)

    def reset_blink_history(self, clear_cooldown=False):
        """Start a new liveness session for check_liveness()."""
        self._legacy = None

    # ------------------------------------------------------------------
    # Visualization only (never part of a security decision)
    # ------------------------------------------------------------------

    def draw_landmarks_478(self, frame, face=None):
        landmarks, _, _ = self.get_face_landmarks_478(frame)
        h, w = frame.shape[:2]
        if landmarks is None:
            if face is not None:
                for i in range(5):
                    cv2.circle(frame, (int(face[4 + i * 2]), int(face[5 + i * 2])), 3, (0, 255, 255), -1)
            return frame
        for idx, lm in enumerate(landmarks):
            if idx in _IRIS_INDICES:
                color = (0, 165, 255)
            elif idx in _EYE_INDICES:
                color = (0, 255, 255)
            elif idx in _BROW_INDICES:
                color = (0, 215, 255)
            elif idx in _LIP_INDICES:
                color = (255, 0, 180)
            elif idx in _NOSE_INDICES:
                color = (0, 255, 80)
            elif idx in _JAW_INDICES:
                color = (220, 220, 220)
            else:
                color = (140, 140, 255)
            cv2.circle(frame, (int(lm.x * w), int(lm.y * h)), 1, color, -1)
        return frame

    def compute_dense_3d_depth(self, landmarks, frame_shape):
        """
        Visualisation only. Interpolates mesh points for the setup/test HUD. MediaPipe z is
        an appearance-based estimate, not measured depth, so nothing computed here is used
        for liveness or authentication any more.

        Returns:
            dict with:
                'points_3d': np.ndarray of shape (N, 3) (X, Y, Z coordinates)
                'tri_coords': np.ndarray of shape (T, 3, 3) (triangle 3D vertices)
                'tri_coords_2d': np.ndarray of shape (T, 3, 2) (triangle 2D pixel vertices)
                'planarity': float (ratio of minimum eigenvalue to sum of eigenvalues)
                'azimuth_std': float (angular dispersion of 3D surface normal vectors in radians)
                'depth_nose': float (nose tip elevation above eye base plane)
                'depth_ears': float (ear depth relative to nose tip)
                'depth_span': float (total 3D face depth span from nose to ears/neck)
                'is_3d_convex': bool (whether surface matches true 3D human anatomy)
        """
        h, w = frame_shape[:2]
        if not hasattr(self, "_bary_weights"):
            self._bary_weights = _BARY_WEIGHTS
        pts3d = np.array([[p.x * w, p.y * h, p.z * w] for p in landmarks[:468]], dtype=np.float32)

        if self._canonical_triangles is None or len(self._canonical_triangles) == 0:
            # Self-healing fallback: construct Delaunay on the fly
            pts2d = pts3d[:, :2]
            min_xy = np.min(pts2d, axis=0) - 20
            max_xy = np.max(pts2d, axis=0) + 20
            subdiv = cv2.Subdiv2D((int(min_xy[0]), int(min_xy[1]), int(max_xy[0] - min_xy[0] + 1), int(max_xy[1] - min_xy[1] + 1)))
            for p in pts2d:
                subdiv.insert((float(p[0]), float(p[1])))
            triangles = subdiv.getTriangleList()
            tri_indices = []
            for t in triangles:
                p1, p2, p3 = t[:2], t[2:4], t[4:6]
                if min(t) < min(min_xy) or max(t[0::2]) > max_xy[0] or max(t[1::2]) > max_xy[1]: continue
                d1 = np.sum((pts2d - p1)**2, axis=1)
                d2 = np.sum((pts2d - p2)**2, axis=1)
                d3 = np.sum((pts2d - p3)**2, axis=1)
                i1, i2, i3 = np.argmin(d1), np.argmin(d2), np.argmin(d3)
                if d1[i1] < 16.0 and d2[i2] < 16.0 and d3[i3] < 16.0 and len({i1, i2, i3}) == 3:
                    tri_indices.append((i1, i2, i3))
            self._canonical_triangles = np.array(tri_indices, dtype=np.int32)

        tri_idx = self._canonical_triangles
        tri_coords = pts3d[tri_idx]  # (T, 3, 3)
        tri_coords_2d = tri_coords[:, :, :2].astype(np.int32)

        # 14 barycentric weights per triangle -> 896 * 14 = 12,544 dense 3D points
        dense_3d = np.einsum('tvd,kv->tkd', tri_coords, self._bary_weights).reshape(-1, 3)

        # Triangle surface normal vectors
        v1 = tri_coords[:, 1] - tri_coords[:, 0]
        v2 = tri_coords[:, 2] - tri_coords[:, 0]
        normals = np.cross(v1, v2)
        norm = np.linalg.norm(normals, axis=1, keepdims=True) + 1e-6
        unit_normals = normals / norm

        # Surface curvature: normal azimuth angle standard deviation
        azimuths = np.arctan2(unit_normals[:, 0], unit_normals[:, 2])
        azimuth_std = float(np.std(azimuths))

        # 3D Covariance and planarity ratio
        centered = dense_3d - np.mean(dense_3d, axis=0)
        cov = np.cov(centered, rowvar=False)
        eigvals = np.linalg.eigvalsh(cov)
        planarity = float(eigvals[0] / (np.sum(eigvals) + 1e-6))

        # Anatomical depth features
        z_nose = landmarks[1].z
        z_eyes = (landmarks[33].z + landmarks[263].z) / 2.0
        z_ears = (landmarks[234].z + landmarks[454].z) / 2.0
        depth_nose = z_eyes - z_nose
        depth_ears = z_ears - z_nose
        depth_span = max(lm.z for lm in landmarks[:468]) - min(lm.z for lm in landmarks[:468])

        is_3d_convex = (
            planarity >= 0.020 and
            azimuth_std >= 0.18 and
            depth_nose >= 0.018 and
            depth_span >= 0.075
        )

        return {
            'points_3d': dense_3d,
            'tri_coords': tri_coords,
            'tri_coords_2d': tri_coords_2d,
            'unit_normals': unit_normals,
            'planarity': planarity,
            'azimuth_std': azimuth_std,
            'depth_nose': depth_nose,
            'depth_ears': depth_ears,
            'depth_span': depth_span,
            'is_3d_convex': is_3d_convex
        }

    def draw_dense_3d_depth_grid(self, frame, landmarks, face=None):
        """
        Projects over 12,000 dense 3D depth dots and wireframe mesh lines across
        the facial manifold with depth-responsive fluorescent gradient styling.
        """
        h, w = frame.shape[:2]
        if landmarks is None or len(landmarks) < 468:
            return self.draw_landmarks_478(frame, face)

        depth_info = self.compute_dense_3d_depth(landmarks, (h, w))
        tri_coords_2d = depth_info['tri_coords_2d']
        dense_3d = depth_info['points_3d']

        # 1. Draw glowing 3D wireframe mesh lines connecting all facial facets
        cv2.polylines(frame, tri_coords_2d, isClosed=True, color=(140, 90, 20), thickness=1, lineType=cv2.LINE_AA)

        # 2. Draw 12,500+ dense 3D depth dots with color grading based on depth Z
        z_vals = dense_3d[:, 2]
        z_min, z_max = np.min(z_vals), np.max(z_vals)
        z_range = max(1e-4, z_max - z_min)
        z_norm = (z_vals - z_min) / z_range

        ix = np.clip(dense_3d[:, 0].astype(np.int32), 0, w - 1)
        iy = np.clip(dense_3d[:, 1].astype(np.int32), 0, h - 1)

        # High elevation (nose tip): Neon green (0, 255, 120)
        # Mid elevation (cheeks, lips, eyes): Electric cyan (0, 230, 255)
        # Deep relief (temples, ears, jaw): Violet/magenta (255, 0, 180)
        mask_high = z_norm < 0.33
        mask_mid  = (z_norm >= 0.33) & (z_norm < 0.66)
        mask_deep = z_norm >= 0.66

        frame[iy[mask_high], ix[mask_high]] = [0, 255, 120]
        frame[iy[mask_mid],  ix[mask_mid]]  = [0, 230, 255]
        frame[iy[mask_deep], ix[mask_deep]] = [255, 0, 180]

        # 3. Draw key anatomical nodes (nose, eyes, lips, jaw) with 3px glowing anchor dots
        for idx in [1, 33, 263, 61, 291, 199, 234, 454]:
            px = int(landmarks[idx].x * w)
            py = int(landmarks[idx].y * h)
            cv2.circle(frame, (px, py), 3, (0, 255, 255), -1)

        return frame


class _LegacyLiveness:
    """Adapter that runs the decision engine (without identity) behind check_liveness()."""

    def __init__(self, engine):
        import secrets
        from engine.decision_engine import DecisionEngine
        from engine.face_pipeline import FramePipeline
        self.engine = engine
        self.error = None
        try:
            passive = engine.passive_pad()
        except model_registry.ModelIntegrityError as exc:
            passive, self.error = None, str(exc)
        self.pipeline = FramePipeline(engine, engine.config, passive)
        self.decision = DecisionEngine(engine.config, secrets.token_hex(8), identity_required=False)
        self.decision.start()
        self.decision.camera_ready(None)
        self.seq = 0

    def feed(self, frame):
        if self.error:
            return False, 0.0, self.error
        now = time.monotonic()
        self.seq += 1
        obs = self.pipeline.analyze(frame, self.seq, now, need_identity=True, need_passive=True, now=now)
        result = self.decision.observe(obs)
        if result.terminal and not result.verified:
            # Start over so a long-running preview keeps working after a failed window.
            self.__init__(self.engine)
        text = result.prompt or result.status
        frames = result.metrics.get("temporal_frames", 0)
        return result.verified, min(1.0, frames / float(self.engine.config.temporal.min_frames)), text
