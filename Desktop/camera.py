"""Camera engine for the WinUI parent.

Modes:
  preview  general-purpose live camera; writes a photo when data\\capture.request appears
  test     live face check against the enrolled profile
  enroll   seven-step face capture; only a completed run writes a profile
"""
import base64
import contextlib
import getpass
import json
from datetime import datetime
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
output = sys.stdout
with contextlib.redirect_stdout(sys.stderr):
    import cv2

CAPTURE_REQUEST = ROOT / "data" / "capture.request"
PHOTO_DIR = Path.home() / "Pictures" / "Haze Unlock"


def send(message, frame=None, progress=0, done=False, **extra):
    data = dict(message=message, progress=progress, done=done, **extra)
    if frame is not None:
        ok, image = cv2.imencode(".jpg", cv2.flip(frame, 1), [cv2.IMWRITE_JPEG_QUALITY, 83])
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
    camera = cv2.VideoCapture(index, cv2.CAP_DSHOW)
    if not camera.isOpened():
        camera.release()
        camera = cv2.VideoCapture(index, cv2.CAP_MSMF)
    if not camera.isOpened():
        camera.release()
        raise RuntimeError("Camera unavailable. Check camera permissions or try another device.")
    if high:
        # Preview only: ask for 720p so the picture is sharper. Face matching keeps the default size.
        camera.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        camera.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    for _ in range(15):  # let auto-exposure settle so the first frames are not black
        camera.read()
    print(f"camera mode {int(camera.get(cv2.CAP_PROP_FRAME_WIDTH))}x{int(camera.get(cv2.CAP_PROP_FRAME_HEIGHT))}",
          file=sys.stderr, flush=True)
    return camera


def display_frame(frame):
    # Enlarge small previews to 1440 wide so they fill the window. Only the shown copy is resized.
    height, width = frame.shape[:2]
    if width >= 1440:
        return frame
    return cv2.resize(frame, (1440, int(height * 1440 / width)), interpolation=cv2.INTER_CUBIC)


def run(mode, index):
    if mode != "preview":
        from setup_face import STEPS
        from engine.face_engine import FaceEngine
        from engine.storage import load_profile, save_profile
    profile = load_profile() if mode == "test" else None
    if mode == "test" and not profile:
        raise ValueError("Set up your face first.")
    engine = None if mode == "preview" else FaceEngine()
    camera = open_camera(index, high=(mode == "preview"))
    samples = []
    target = sum(step["target"] for step in STEPS) if mode != "preview" else 0
    step_index = step_count = 0
    next_sample = 0
    last_read = time.monotonic()
    CAPTURE_REQUEST.unlink(missing_ok=True)
    try:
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
                    try:
                        path = take_photo(frame)
                        send(f"Saved {path.name}", frame, saved=str(path))
                    except Exception as error:
                        send(str(error), frame)
                else:
                    send(f"Live  ·  {frame.shape[1]} × {frame.shape[0]}", display_frame(frame))
                time.sleep(.04)
                continue
            enhanced = engine.preprocess_lighting(frame)
            face, _ = engine.detect_face(enhanced)
            message = "Center your face in the frame"
            if face is not None:
                live, _, reason = engine.check_liveness(frame, face, enhanced=enhanced)
                message = reason
                if live and profile:
                    matched, score = engine.match_face(engine.extract_features(enhanced, face), profile["embeddings"])
                    message = "Face matched" if matched else "Face did not match"
                elif live:
                    step = STEPS[step_index]
                    message = step["instruction"]
                    if now >= next_sample:
                        samples.append(engine.extract_features(enhanced, face).copy())
                        next_sample = now + .35
                        step_count += 1
                        if step_count >= step["target"]:
                            step_index += 1
                            step_count = 0
                            next_sample += .45
                x, y, w, h = map(int, face[:4])
                cv2.rectangle(frame, (x, y), (x + w, y + h), (255, 210, 90), 2)
            if len(samples) == target:
                save_profile(getpass.getuser(), samples)
                send("Face profile saved.", progress=100, done=True, step=len(STEPS))
                return
            send(message, frame, 100 * len(samples) / target, step=step_index)
    finally:
        camera.release()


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
