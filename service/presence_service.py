import os
import sys
import time
import ctypes
import subprocess
import cv2
import numpy as np

os.environ["OPENCV_VIDEOIO_ENABLE_OBSENSOR"] = "0"
os.environ["OPENCV_VIDEOIO_PRIORITY_OBSENSOR"] = "0"
os.environ["OPENCV_VIDEOIO_PRIORITY_MSMF"] = "0"
os.environ["OPENCV_LOG_LEVEL"] = "ERROR"

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from engine.face_engine import FaceEngine
from service.absence import AbsenceTracker
from service.face_service import session_locked
from service.presence_config import camera_index, desktop_camera_active, check_interval, label, load_timeout

LOG_FILE = r"C:\Users\Public\HazeUnlock.log"
MUTEX_NAME = "Global\\HazeUnlockPresence"


def log_service(message):
    line = f"[{time.strftime('%H:%M:%S')}] [PRESENCE] {message}\n"
    print(line.strip(), flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as handle:
            handle.write(line)
    except Exception:
        pass


def acquire_single_instance():
    kernel32 = ctypes.windll.kernel32
    mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not mutex:
        log_service(f"Unable to create single-instance mutex (error {kernel32.GetLastError()}).")
        return None
    if kernel32.GetLastError() == 183:
        kernel32.CloseHandle(mutex)
        log_service("Another presence watcher is already running; exiting duplicate instance.")
        return None
    return mutex


def is_user_active(idle_threshold_sec=3.0):
    """Return True if user has interacted with keyboard or mouse recently."""
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
        tick = ctypes.windll.kernel32.GetTickCount()
        idle_sec = (tick - lii.dwTime) / 1000.0
        return idle_sec < idle_threshold_sec
    return False


def is_locked():
    """Return True when workstation is locked (Winlogon desktop is active)."""
    user32 = ctypes.windll.user32
    desktop = user32.OpenInputDesktop(0, False, 0x0001)
    if not desktop:
        err = ctypes.GetLastError()
        # When desktop switched to Winlogon, standard user tokens get ERROR_ACCESS_DENIED (5)
        return (err == 5)
    try:
        name = ctypes.create_unicode_buffer(64)
        needed = ctypes.c_ulong()
        ok = user32.GetUserObjectInformationW(
            desktop, 2, name, ctypes.sizeof(name), ctypes.byref(needed)
        )
        return bool(ok and name.value.lower() == "winlogon")
    finally:
        user32.CloseDesktop(desktop)


def screen_locked():
    """True while Windows is locked. The input desktop's name often still reads "Default" on the lock
    screen, so the session state is asked too. Without it the watcher kept opening the camera every
    second on the lock screen, where the sign-in face check needs it, and locked again every 2 minutes."""
    return is_locked() or session_locked()


def lock_workstation():
    """Immediately lock Windows session."""
    try:
        ctypes.windll.user32.LockWorkStation()
    except Exception:
        pass
    try:
        subprocess.run(["rundll32.exe", "user32.dll,LockWorkStation"], check=False)
    except Exception:
        pass


def is_valid_face_presence(frame, face):
    """
    Validate whether a detected face bounding box is a genuine human face.
    Rejects phantom false-positive detections caused by webcam sensor noise
    or background objects in empty rooms.
    """
    if face is None:
        return False
    x, y, w, h = [int(v) for v in face[:4]]
    if w < 40 or h < 40:
        return False
    conf = float(face[-1]) if len(face) > 14 else 1.0
    if conf < 0.55:
        return False
    H, W = frame.shape[:2]
    x1, y1 = max(0, x), max(0, y)
    x2, y2 = min(W, x + w), min(H, y + h)
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return False
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    mean_lum = float(np.mean(gray))
    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    if mean_lum < 5.0 or lap_var < 0.6:
        return False
    return True


def open_camera(index):
    camera = cv2.VideoCapture(index, cv2.CAP_DSHOW)
    if not camera.isOpened():
        camera.release()
        camera = cv2.VideoCapture(index, cv2.CAP_MSMF)
    if camera.isOpened():
        camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return camera
    camera.release()
    return None


def record_check(tracker, now, present, active, timeout):
    """Log one check and return True when the walk-away lock is due."""
    was_counting = tracker.counting
    state, elapsed = tracker.check(now, present, active, timeout)
    if state == "active":
        if was_counting:
            log_service("User activity detected (typing/mouse); resetting absence timer.")
        return False
    if state == "present":
        if was_counting:
            log_service("Face detected in front of screen; user presence confirmed.")
        return False
    if state == "lone_face":
        log_service(f"Face seen once; not counted until seen again; absence duration: {elapsed:.1f}s / {timeout}s.")
        return False
    log_service(f"No face detected (double-take); absence duration: {elapsed:.1f}s / {timeout}s.")
    if state != "lock":
        return False
    log_service(
        f"User absent for {elapsed:.1f}s (configured timeout: {label(timeout)} reached). "
        "Locking device immediately!"
    )
    return True


def run():
    mutex = acquire_single_instance()
    if mutex is None:
        return

    engine = FaceEngine()
    next_check = time.monotonic()
    tracker = AbsenceTracker()
    camera = None
    log_service(f"Standalone presence watcher active: camera pulses every {check_interval():g}s.")

    try:
        while True:
            timeout = load_timeout()
            interval = check_interval()  # re-read every cycle, so the Settings picker takes effect without a restart
            next_check += interval
            delay = next_check - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                next_check = time.monotonic()

            try:
                if timeout is None or desktop_camera_active():
                    tracker.stop()
                    continue
                if screen_locked():
                    tracker.stop()
                    continue

                if camera is None or not camera.isOpened():
                    camera = open_camera(camera_index())
                if camera is None:
                    log_service("Camera unavailable; presence check skipped.")
                    continue

                # Instant detection on frame 1; double-take frame 2 if frame 1 missed
                present = False
                sample_ok = False
                ok1, frame1 = camera.read()
                if ok1:
                    sample_ok = True
                    face1, _ = engine.detect_face(frame1)
                    if is_valid_face_presence(frame1, face1):
                        present = True

                if not present:
                    time.sleep(0.08)
                    ok2, frame2 = camera.read()
                    if ok2:
                        sample_ok = True
                        face2, _ = engine.detect_face(frame2)
                        if is_valid_face_presence(frame2, face2):
                            present = True
                        elif face2 is None:
                            enh2 = engine.preprocess_lighting(frame2)
                            face2_enh, _ = engine.detect_face(enh2)
                            if is_valid_face_presence(enh2, face2_enh):
                                present = True

                camera.release()
                camera = None

                if not sample_ok:
                    log_service("Camera read failed; presence check skipped.")
                    continue

                if record_check(tracker, time.monotonic(), present, is_user_active(interval), timeout):
                    lock_workstation()
                    time.sleep(4.0)
                    next_check = time.monotonic()

            except Exception as exc:
                tracker.stop()
                log_service(f"Presence sample skipped: {exc}")
    finally:
        if camera is not None:
            camera.release()
        ctypes.windll.kernel32.CloseHandle(mutex)


if __name__ == "__main__":
    run()
