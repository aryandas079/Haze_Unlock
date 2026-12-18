"""Camera engine for the WinUI parent.

Modes:
  preview  general-purpose live camera; writes a photo when data\\capture.request appears
  test     live HazePAD verification against the enrolled profile (diagnostic only)
  enroll   seven-step, liveness-gated face capture; only a completed run writes a profile
"""
import base64
import contextlib
import getpass
import os
import math
import numpy as np
from concurrent.futures import ThreadPoolExecutor
import json
from datetime import datetime
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["OPENCV_VIDEOIO_PRIORITY_OBSENSOR"] = "0"
os.environ["OPENCV_LOG_LEVEL"] = "ERROR"
output = sys.stdout
with contextlib.redirect_stdout(sys.stderr):
    import cv2

CAPTURE_REQUEST = ROOT / "data" / "capture.request"
PHOTO_DIR = Path.home() / "Pictures" / "Haze Unlock"


def send(message, frame=None, progress=0, done=False, *, guide=None, **extra):
    data = dict(message=message, progress=progress, done=done, **extra)
    if frame is not None:
        preview = cv2.flip(frame, 1)
        if guide is not None:
            guide.draw(preview)
        ok, image = cv2.imencode(".jpg", preview, [cv2.IMWRITE_JPEG_QUALITY, 83])
        if ok:
            data["image"] = base64.b64encode(image).decode("ascii")
    print(json.dumps(data), file=output, flush=True)


def take_photo(frame):
    PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    path = PHOTO_DIR / f"photo_{datetime.now():%Y%m%d_%H%M%S}.jpg"
    if not cv2.imwrite(str(path), frame):
        raise RuntimeError("Could not save the photo.")
    return path


def open_camera(index, high=False):
    for backend in (cv2.CAP_DSHOW, cv2.CAP_DSHOW, cv2.CAP_MSMF):
        camera = cv2.VideoCapture(index, backend)
        if camera.isOpened():
            break
        camera.release()
        time.sleep(.25)
    else:
        raise RuntimeError("Camera unavailable. Check permissions or choose another camera.")
    camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    if high:
        # Preview only: ask for 720p so the picture is sharper. Face matching keeps the default size.
        camera.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        camera.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    return camera


def display_frame(frame):
    height, width = frame.shape[:2]
    # Send the full 720p picture (1280 wide) so the preview shows 1280x720 rather than a shrunken copy.
    if width <= 1280:
        return frame
    return cv2.resize(frame, (1280, round(height * 1280 / width)), interpolation=cv2.INTER_AREA)


class FaceGuide:
    """Track the mirrored face in the square crop shown by WinUI. Never mark the analysis frame."""

    def __init__(self):
        self.step = 0
        self.pose = None
        self.since = 0

    def update(self, step, face, shape, now):
        if self.step != step:
            self.step, self.since = step, now
        if face is None:
            self.pose = None
            return
        h, w = shape[:2]
        x, y, width, height, ax, ay, bx, by = map(float, face[:8])
        if ax > bx:
            ax, ay, bx, by = bx, by, ax, ay
        # Mirroring reverses roll. Limit offsets to keep cues inside the circular mask.
        side = min(w, h)
        pose = np.array([(w/2 - x - width/2) / side, (y + height/2 - h/2) / side,
                         height / side, math.atan2(ay - by, bx - ax)])
        if not np.isfinite(pose).all():
            self.pose = None
            return
        pose = np.clip(pose, [-.08, -.08, .38, -.65], [.08, .08, .67, .65])
        self.pose = pose if self.pose is None else self.pose * .48 + pose * .52

    def curves(self, now):
        if self.pose is None or self.step not in range(1, 6):
            return []
        x, y, height, roll = self.pose
        c, s = math.cos(roll), math.sin(roll)
        rotation = np.array([[c, s], [-s, c]])
        travel = .025 * math.sin((now - self.since) * math.tau / .95)
        t = np.linspace(0, 1, 28)
        curves = []
        for sign in ((-1, 1) if self.step == 5 else (1,)):
            if self.step == 5:
                # Two short upward curls beside the smile.
                u = sign * (.085 + .135*t)
                v = .26*height + .035 - .09*t*t - travel*.45
            else:
                direction = -1 if self.step in (1, 3) else 1
                along = direction * (.35*t - .175 + travel)
                across = .25 + .10*height - .075*(2*t-1)**2
                if self.step <= 2:
                    u, v = along, across
                else:
                    u, v = across, along
            points = np.column_stack((u,v)) @ rotation + [x,y]
            # Translate the whole curve inward near the circular edge.
            radius = np.linalg.norm(points, axis=1).max()
            if radius > .43:
                points *= .43 / radius
            curves.append(points)
        return curves

    def draw(self, preview):
        h, w = preview.shape[:2]
        size = min(h, w)
        for curve in self.curves(time.monotonic()):
            points = curve * size + [w/2, h/2]
            delta = points[-1] - points[-4]
            forward = delta / np.linalg.norm(delta)
            normal = np.array([-forward[1], forward[0]])
            length = size * (.036 if self.step == 5 else .047)
            base = points[-1] - forward * length
            wing = normal * length * .82
            head = np.array([base + wing, points[-1], base - wing])
            paths = [np.rint(p).astype(np.int32) for p in (points, head)]
            width = max(2, round(size * .012))
            for stroke, color in ((width + 3, (45, 40, 30)), (width, (248, 255, 241))):
                cv2.polylines(preview, paths, False, color, stroke, cv2.LINE_AA)


class Analysis:
    """One worker owns the models. The preview never queues work behind inference.

    test    repeated HazePAD verification attempts (the same VerificationRun the lock screen
            uses); each result stays on screen briefly, then a new attempt starts.
    enroll  guided, liveness-gated enrolment (engine/enrollment.py); only a completed,
            consistent and live run replaces the profile, atomically.
    """

    RESULT_HOLD_S = 2.0

    def __init__(self, mode, index=0):
        from engine.enrollment import ENROLL_STEPS, EnrollmentSession
        from engine.face_engine import FaceEngine
        from engine.storage import load_profile
        self.mode = mode
        self.camera_index = index
        self.steps = ENROLL_STEPS
        self.target = sum(step.target for step in ENROLL_STEPS)
        self.profile = load_profile() if mode == "test" else None
        if mode == "test" and not self.profile:
            raise ValueError("Set up your face first.")
        self.engine = FaceEngine()
        self.engine.warm_up()
        self.index = 0
        self.tracking = None
        self.seq = 0
        self.session = EnrollmentSession(self.engine) if mode == "enroll" else None
        self.run = None
        self.result_until = 0.0
        self.result_text = ""

    @property
    def samples(self):
        return self.session.samples if self.session is not None else []

    def _camera_trust(self):
        try:
            from engine.antispoof.camera_integrity import CameraIntegrityMonitor
            return CameraIntegrityMonitor().check(self.camera_index)
        except Exception:
            return None

    def analyze(self, frame, captured_at=None):
        self.seq += 1
        captured_at = time.monotonic() if captured_at is None else captured_at
        if self.session is not None:
            return self._enroll(frame, captured_at)
        return self._test(frame, captured_at)

    def _enroll(self, frame, captured_at):
        update = self.session.feed(frame, self.seq, captured_at)
        self.tracking = update.face
        self.index = min(update.step, len(self.steps) - 1)
        if update.done:
            from engine.enrollment import save_enrollment
            kept, report = self.session.finish()
            save_enrollment(getpass.getuser(), kept, report)
            self.index = len(self.steps)
            return "Face profile saved."
        return update.message

    def _test(self, frame, captured_at):
        from engine.verification import VerificationRun
        now = time.monotonic()
        if self.run is None:
            if now < self.result_until:
                return self.result_text
            self.run = VerificationRun(self.engine, self.profile)
            decision = self.run.start()
            if not decision.terminal:
                decision = self.run.camera_ready(self._camera_trust())
        decision = self.run.tick()
        if not decision.terminal:
            decision = self.run.feed(frame, self.seq, captured_at)
        observation = self.run.last_observation
        self.tracking = None if observation is None else observation.face
        if decision.terminal:
            self.run = None
            self.result_until = now + self.RESULT_HOLD_S
            self.result_text = "Center your face in the frame" if decision.reason == "no_face" else decision.status
            return self.result_text
        return decision.prompt or decision.status


def run(mode, index):
    cv2.setNumThreads(2)
    if mode == "enroll":
        # Replacing a profile (or enrolling where a sign-in secret is stored) needs Windows to confirm the user.
        from engine.windows_auth import confirm_reenrollment, reenrollment_requires_verification
        if reenrollment_requires_verification():
            send("Confirm it's you in the Windows Security window…")
        verified, _detail = confirm_reenrollment()
        if not verified:
            raise RuntimeError("Windows did not confirm your identity, so your face profile was not changed.")
    # Preview and Test face capture 1280x720 so the picture fills the 16:9 preview; enrollment keeps its original size.
    camera = open_camera(index, high=(mode in ("preview", "test")))
    worker = ThreadPoolExecutor(max_workers=1)
    try:
        pending = worker.submit(Analysis, mode, index) if mode != "preview" else None
        analysis = None
        guide = FaceGuide() if mode == "enroll" else None
        progress = step = 0
        message = "Preparing face detection…"
        last_read = time.monotonic()
        next_preview = next_analysis = 0
        if mode == "preview":
            CAPTURE_REQUEST.unlink(missing_ok=True)
        while True:
            ok, frame = camera.read()
            now = time.monotonic()
            if not ok:
                if now - last_read > 4:
                    raise RuntimeError("The camera stopped sending frames.")
                time.sleep(.03)
                continue
            last_read = now
            if mode == "preview":
                if CAPTURE_REQUEST.exists():
                    CAPTURE_REQUEST.unlink(missing_ok=True)
                    path = take_photo(frame)
                    send(f"Saved {path.name}", display_frame(frame), saved=str(path))
                    continue
                message = f"Live  ·  {frame.shape[1]} × {frame.shape[0]}"
            else:
                if pending and pending.done():
                    if analysis is None:
                        analysis = pending.result()
                    else:
                        message = pending.result()
                        step = analysis.index
                        if guide is not None:
                            guide.update(step, analysis.tracking, frame.shape, now)
                        progress = 100 * len(analysis.samples) / analysis.target
                        if step == len(analysis.steps):
                            send(message, progress=100, done=True, step=step)
                            return
                    pending = None
                if pending is None and now >= next_analysis:
                    # Face matching runs on a 640-wide copy so it stays fast; the preview still shows the full 1280x720 picture.
                    source = frame if mode == "enroll" else cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA)
                    pending = worker.submit(analysis.analyze, source, now)
                    next_analysis = now + (.11 if mode == "enroll" else .15)
            if now >= next_preview:
                send(message, display_frame(frame), progress, step=step, guide=guide)
                next_preview = now + .038
    finally:
        camera.release()
        worker.shutdown(wait=False)


if __name__ == "__main__":
    try:
        # Optional third argument: the folder the app opens, so photos land where "Open folder" points.
        if len(sys.argv) > 3:
            PHOTO_DIR = Path(sys.argv[3])
        with contextlib.redirect_stdout(sys.stderr):
            run(sys.argv[1], int(sys.argv[2]))
    except Exception as error:
        send(str(error), done=True)
        sys.exit(1)
