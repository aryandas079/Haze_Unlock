import os
import sys

# CRITICAL: Disable OpenCV OBSENSOR (Orbbec 3D) probe before cv2 import!
# Probing obsensor introduces a 5.7-second hang enumerating non-existent 3D depth channels.
os.environ["OPENCV_VIDEOIO_ENABLE_OBSENSOR"] = "0"
os.environ["OPENCV_VIDEOIO_PRIORITY_OBSENSOR"] = "0"
os.environ["OPENCV_VIDEOIO_PRIORITY_MSMF"] = "0"
os.environ["OPENCV_LOG_LEVEL"] = "ERROR"

import ctypes
import json
import queue
import subprocess
import threading
import time
from collections import deque

import cv2
import numpy as np

# Ensure root dir is in path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from engine import model_registry
from engine.antispoof.camera_integrity import CameraIntegrityMonitor
from engine.decision_engine import COUNTED_FAILURES, State
from engine.face_engine import FaceEngine
from engine.hazepad_config import describe, load_config
from engine.storage import current_user_sid, load_credentials, load_profile
from engine.verification import VerificationRun
from service import secure_ipc
from service.absence import AbsenceTracker
from service.authentication_session import AuthenticationSession, RetryLimiter
from service.camera_manager import CameraBusy, CameraDisconnected, CameraManager, CameraUnavailable
from service.presence_config import (CHECK_INTERVAL, CONFIG_FILE, auto_brighten_enabled, camera_index,
                                     desktop_camera_active, label, load_timeout, max_missed_checks)

PIPE_NAME = r"\\.\pipe\HazeUnlockPipe"
LOG_FILE = r"C:\Users\Public\HazeUnlock.log"
SYSTEM_SID = "S-1-5-18"
# Gamma 0.5 lift used for dark lock-screen frames when Auto-brighten is on.
_LIFT_LUT = np.array([min(255, int(round(255 * ((i / 255.0) ** 0.5)))) for i in range(256)], dtype=np.uint8)
# A frame, or the face in it, darker than this (mean luminance, 0-255) is low light.
LOW_LIGHT_LUMA = 85.0
# Auto-brighten keeps the lock screen lit this long after the last dark frame or sighting of a
# face, so the light stays steady through back-to-back face checks instead of pulsing.
ILLUMINATE_HOLD_S = 15.0
# Lock-screen polling with nobody in front of the camera ends quickly (LED off) without a decision.
NO_FACE_GIVE_UP_S = 0.6

_log_queue: "queue.Queue[str]" = queue.Queue(maxsize=2000)


def _log_writer():
    while True:
        line = _log_queue.get()
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as handle:
                handle.write(line)
        except Exception:
            pass


if os.name == "nt":
    threading.Thread(target=_log_writer, name="haze-log", daemon=True).start()


def log_service(msg):
    """Asynchronous diagnostic log. Never pass secrets, embeddings or images here."""
    line = f"{time.strftime('[%H:%M:%S]')} [SERVICE] {msg}\n"
    print(line.strip(), flush=True)
    if os.name != "nt":
        return
    try:
        _log_queue.put_nowait(line)
    except queue.Full:
        pass


def get_pipe_security_attributes():
    import win32api
    import win32con
    import win32security
    # Only the daemon owner and Windows sign-in need this local pipe.
    sa = win32security.SECURITY_ATTRIBUTES()
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        owner = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
    finally:
        token.Close()
    sid = win32security.ConvertSidToStringSid(owner)
    sa.SECURITY_DESCRIPTOR = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(
        f"D:P(A;;GA;;;SY)(A;;GA;;;{sid})", win32security.SDDL_REVISION_1)
    return sa


def system_client(pipe):
    """True only when the connected client runs as LocalSystem (LogonUI's credential provider)."""
    import pywintypes
    import win32api
    import win32con
    import win32security
    try:
        win32security.ImpersonateNamedPipeClient(pipe)
        try:
            token = win32security.OpenThreadToken(win32api.GetCurrentThread(), win32con.TOKEN_QUERY, True)
            try:
                sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
                return win32security.ConvertSidToStringSid(sid) == SYSTEM_SID
            finally:
                token.Close()
        finally:
            win32security.RevertToSelf()
    except pywintypes.error:
        return False


def _desktop_name():
    user32 = ctypes.windll.user32
    handle = user32.OpenInputDesktop(0, False, 0x0001)
    if not handle:
        return "Winlogon" if ctypes.GetLastError() == 5 else None
    try:
        buf = ctypes.create_unicode_buffer(64)
        needed = ctypes.c_ulong()
        if user32.GetUserObjectInformationW(handle, 2, buf, ctypes.sizeof(buf), ctypes.byref(needed)):
            return buf.value
        return None
    finally:
        user32.CloseDesktop(handle)


def session_locked() -> bool:
    """True only when Windows reports this process's session as locked (or disconnected,
    as during a user switch). Unknown states count as unlocked, so nothing is released."""
    from ctypes import wintypes

    class WTSINFOEX_LEVEL1_W(ctypes.Structure):
        _fields_ = [("SessionId", wintypes.ULONG), ("SessionState", ctypes.c_int), ("SessionFlags", wintypes.LONG),
                    ("WinStationName", wintypes.WCHAR * 33), ("UserName", wintypes.WCHAR * 21),
                    ("DomainName", wintypes.WCHAR * 18), ("LogonTime", ctypes.c_longlong),
                    ("ConnectTime", ctypes.c_longlong), ("DisconnectTime", ctypes.c_longlong),
                    ("LastInputTime", ctypes.c_longlong), ("CurrentTime", ctypes.c_longlong),
                    ("IncomingBytes", wintypes.DWORD), ("OutgoingBytes", wintypes.DWORD),
                    ("IncomingFrames", wintypes.DWORD), ("OutgoingFrames", wintypes.DWORD),
                    ("IncomingCompressedBytes", wintypes.DWORD), ("OutgoingCompressedBytes", wintypes.DWORD)]

    class WTSINFOEXW(ctypes.Structure):
        _fields_ = [("Level", wintypes.DWORD), ("Data", WTSINFOEX_LEVEL1_W)]

    wtsapi = ctypes.windll.wtsapi32
    kernel32 = ctypes.windll.kernel32
    session = wintypes.DWORD()
    if not kernel32.ProcessIdToSessionId(kernel32.GetCurrentProcessId(), ctypes.byref(session)):
        return False
    buffer = ctypes.c_void_p()
    size = wintypes.DWORD()
    WTSSessionInfoEx = 25
    if not wtsapi.WTSQuerySessionInformationW(None, session.value, WTSSessionInfoEx, ctypes.byref(buffer),
                                              ctypes.byref(size)):
        return False
    try:
        if size.value < ctypes.sizeof(WTSINFOEXW):
            return False
        info = ctypes.cast(buffer, ctypes.POINTER(WTSINFOEXW)).contents
        WTS_SESSIONSTATE_LOCK, WTSDisconnected = 0, 4
        return info.Level == 1 and (info.Data.SessionFlags == WTS_SESSIONSTATE_LOCK or
                                    info.Data.SessionState == WTSDisconnected)
    finally:
        wtsapi.WTSFreeMemory(buffer)


def _face_luma(observation):
    """Mean luminance of the face the last frame found, or None when it found no face."""
    if observation is None or not getattr(observation, "faces", 0):
        return None
    quality = getattr(observation, "quality", None)
    luma = float(getattr(quality, "brightness", 0.0) or 0.0)
    return luma if luma > 0.0 else None


class FaceDaemon:
    def __init__(self, camera_index=0, *, engine=None, start_threads=True, sid=None, locked_check=None):
        self.camera_index = camera_index
        self.config = load_config()
        self.presence_interval = CHECK_INTERVAL
        self.presence_missed_checks = 0
        self.presence_timeout = load_timeout()
        self.presence_max_missed_checks = max_missed_checks(self.presence_timeout)
        self.engine_error = None
        self._engine_ready = threading.Event()
        log_service("Initializing FaceDaemon engine...")
        self.engine = engine
        if self.engine is not None:
            self._engine_ready.set()
        elif start_threads:
            threading.Thread(target=self._init_engine, name="haze-engine-init", daemon=True).start()
        else:
            self._init_engine()
        self.sid = sid or self._own_sid()
        self.locked_check = locked_check or session_locked
        self.profile = load_profile()
        self.camera = CameraManager(lambda: self.camera_index, busy_check=desktop_camera_active, release_async=True)
        self.integrity = CameraIntegrityMonitor()
        self.limiter = RetryLimiter(self.config.session)
        self.events = deque(maxlen=50)
        self.last_result = None
        self.last_face_verified_at = 0.0
        self.legacy_provider_seen = False
        self.brightness = None
        self._lit_until = 0.0  # Auto-brighten: the lock screen stays lit until this monotonic time
        if start_threads:
            from service.brightness import BrightnessController
            self.brightness = BrightnessController(
                log_service, state_file=os.path.join(os.path.dirname(CONFIG_FILE), "brightness_restore.json"))
        if self.profile:
            log_service(f"Loaded face profile ({self.profile['count']} templates, schema {self.profile['schema']}).")
            if not self.profile.get("model_current", True):
                log_service("Warning: profile was enrolled with a different recognition model; re-enrol.")
        else:
            log_service("Warning: no enrolled profile for this account.")
        if start_threads:
            threading.Thread(target=self._run_wake_monitor, daemon=True).start()
            threading.Thread(target=self._run_presence_monitor, daemon=True).start()

    def _init_engine(self):
        try:
            eng = FaceEngine()
            start = time.perf_counter()
            eng.warm_up()
            self.engine = eng
            log_service(f"Models verified and warmed up in {(time.perf_counter() - start) * 1000:.0f} ms.")
        except model_registry.ModelIntegrityError as exc:
            self.engine_error = str(exc)
            log_service(f"ERROR: face models unavailable, face unlock disabled: {exc}")
        except Exception as exc:
            self.engine_error = str(exc)
            log_service(f"ERROR: face engine initialization failed: {exc}")
        finally:
            self._engine_ready.set()

    @staticmethod
    def _own_sid():
        try:
            return current_user_sid()
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Lock-screen wake and sign-in confirmation
    # ------------------------------------------------------------------

    def _run_wake_monitor(self):
        """Notice locks, and when Windows confirms a sign-in.

        The service runs as the user and cannot send keys to the secure lock screen, so the
        credential provider (inside LogonUI) moves the clock page to the PIN page instead.
        """
        last_desktop = None
        log_service("Lock & Wake monitor thread active.")
        while True:
            try:
                time.sleep(0.04)
                current = _desktop_name()
                if current is None:
                    continue
                if current == "Winlogon" and last_desktop not in (None, "Winlogon"):
                    log_service("Workstation locked.")
                elif last_desktop == "Winlogon" and current != "Winlogon":
                    if session_locked():
                        # The clock page can show on another desktop while the PC stays locked:
                        # that is not a sign-in. Keep watching for the real unlock.
                        time.sleep(0.2)
                        continue
                    self._end_illumination()
                    # Windows accepted a sign-in (face-assisted or manual): clear retry counters.
                    via_face = time.monotonic() - self.last_face_verified_at < 15.0
                    self.limiter.windows_signin_confirmed()
                    self._event("windows_unlocked", "face" if via_face else "other_method")
                last_desktop = current
            except Exception:
                time.sleep(0.5)

    def _is_user_active(self, idle_threshold_sec=5.0):
        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            idle_sec = (ctypes.windll.kernel32.GetTickCount() - lii.dwTime) / 1000.0
            return idle_sec < idle_threshold_sec
        return False

    def _is_locked(self):
        return _desktop_name() == "Winlogon"

    def _is_presence_service_running(self):
        kernel32 = ctypes.windll.kernel32
        h_mutex = kernel32.OpenMutexW(0x00100000, False, "Global\\HazeUnlockPresence")
        if h_mutex:
            kernel32.CloseHandle(h_mutex)
            return True
        return False

    def _is_valid_face_presence(self, frame, face):
        """Presence only (walk-away lock): a plausible face, not an authentication decision."""
        if face is None:
            return False
        w, h = int(face[2]), int(face[3])
        if w < 40 or h < 40:
            return False
        if (float(face[14]) if len(face) > 14 else 1.0) < 0.55:
            return False
        H, W = frame.shape[:2]
        x1, y1 = max(0, int(face[0])), max(0, int(face[1]))
        crop = frame[y1:min(H, y1 + h), x1:min(W, x1 + w)]
        if crop.size == 0:
            return False
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        return float(np.mean(gray)) >= 5.0 and float(cv2.Laplacian(gray, cv2.CV_64F).var()) >= 0.6

    def _run_presence_monitor(self):
        """Lock after the configured face-absence timeout (walk-away auto-lock)."""
        log_service("Presence monitor active: every %.1fs; auto-lock after %s."
                    % (self.presence_interval, label(self.presence_timeout)))
        next_check = time.monotonic()
        tracker = AbsenceTracker()
        while True:
            self.presence_timeout = load_timeout()
            next_check += self.presence_interval
            delay = next_check - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                next_check = time.monotonic()
            try:
                if self.engine is None or self._is_presence_service_running():
                    tracker.stop()
                    continue
                # While locked the camera belongs to the sign-in face check. The desktop name alone
                # can briefly read "Default" during a lock, so ask Windows for the session state too.
                if (self.presence_timeout is None or desktop_camera_active() or self._is_locked()
                        or session_locked()):
                    tracker.stop()
                    continue
                present = sample_ok = False
                try:
                    with self.camera.lease("presence", wait=0) as camera:
                        seq = 0
                        for attempt in range(2):
                            frame = camera.next_frame(seq, timeout=0.8)
                            seq = frame.seq
                            sample_ok = True
                            face, _ = self.engine.detect_face(frame.image)
                            if self._is_valid_face_presence(frame.image, face):
                                present = True
                                break
                except (CameraBusy, CameraUnavailable, CameraDisconnected, TimeoutError):
                    continue
                if not sample_ok:
                    continue
                # A lone face no longer restarts the count (see AbsenceTracker); keyboard or mouse use does.
                state, elapsed = tracker.check(time.monotonic(), present,
                                               self._is_user_active(self.presence_interval), self.presence_timeout)
                if state in ("active", "present"):
                    continue
                note = "Face seen once; not counted until seen again" if state == "lone_face" else "No face detected"
                log_service(f"{note}; absence duration: {elapsed:.1f}s / {self.presence_timeout}s.")
                if state == "lock":
                    log_service(f"Configured timeout ({label(self.presence_timeout)}) reached. Locking workstation.")
                    ctypes.windll.user32.LockWorkStation()
                    try:
                        subprocess.run(["rundll32.exe", "user32.dll,LockWorkStation"], check=False)
                    except Exception:
                        pass
                    time.sleep(4.0)
                    next_check = time.monotonic()
            except Exception as exc:
                tracker.stop()
                log_service("Presence monitor sample skipped: %s" % exc)

    # ------------------------------------------------------------------
    # Verification
    # ------------------------------------------------------------------

    def _event(self, kind, detail, latency_ms=None):
        self.events.append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "event": kind, "detail": detail,
                            "latency_ms": None if latency_ms is None else round(latency_ms)})

    def verify(self, session: AuthenticationSession, send_progress=None, is_lock_screen=True):
        """Run one bound biometric attempt. Returns the final reply dict (never raises)."""
        def finish(status, state, reason, **extra):
            reply = session.bound_result(status, state, reason)
            reply.update(extra)
            return reply

        if not self._engine_ready.is_set():
            self._engine_ready.wait(timeout=25.0)
        if self.engine is None:
            return finish("error", State.ERROR.value, "models_unavailable")
        allowed, retry_after, why = self.limiter.check()
        if not allowed:
            log_service(f"Face unlock locked out ({why}).")
            return finish("locked_out", State.REJECTED.value, why,
                          retry_after_s=None if retry_after == float("inf") else round(retry_after))
        if not self.profile:
            self.profile = load_profile()
        if not self.profile:
            return finish("error", State.ERROR.value, "no_enrolled_profile")
        if self.profile["sid"] != session.user_sid:
            log_service("Verification requested for a different Windows account; refused.")
            return finish("wrong_user", State.REJECTED.value, "profile_belongs_to_another_account")

        run = VerificationRun(self.engine, self.profile, session_id=session.session_id)
        decision = run.start()
        low_light = False
        # Auto-brighten in low light: lock screen only, never a credential dialog over the desktop.
        brighten = bool(is_lock_screen and auto_brighten_enabled())
        started = time.perf_counter()
        last_sent = None
        try:
            if decision.terminal:
                return self._final(session, run, decision, started, low_light, brighten and self._illuminating())
            if brighten and self._illuminating():
                # Still lit from the last check: keep the light on while the camera settles.
                self._illuminate()
            trust = self.integrity.check(self.camera_index)
            try:
                with self.camera.lease("verification", wait=1.5) as camera:
                    camera.stabilize(max_ms=150.0)
                    decision = run.camera_ready(trust)
                    analysis_started = time.perf_counter()
                    seq = 0
                    while not decision.terminal:
                        decision = run.tick()
                        if decision.terminal:
                            break
                        try:
                            frame = camera.next_frame(seq, timeout=0.6)
                        except TimeoutError:
                            continue
                        seq = frame.seq
                        image = frame.image
                        mean = float(image[::4, ::4].mean())
                        if brighten and mean < 60.0:
                            image = cv2.LUT(image, _LIFT_LUT)
                        decision = run.feed(image, frame.seq, frame.captured_at)
                        # A bright room behind a dark face is low light too: judge the face itself.
                        face_luma = _face_luma(run.last_observation)
                        dark = mean < LOW_LIGHT_LUMA or (face_luma is not None and face_luma < LOW_LIGHT_LUMA)
                        low_light = low_light or dark
                        if brighten and (dark or (face_luma is not None and self._illuminating())):
                            # Light the face, and keep it lit while someone is in front of the screen.
                            self._illuminate()
                        if not decision.terminal and run.frames >= 3 and \
                                time.perf_counter() - analysis_started > NO_FACE_GIVE_UP_S:
                            # Nobody in front of the camera: end quickly so the LED goes off.
                            decision = run.abandon_if_no_face()
                        if send_progress and not decision.terminal:
                            lit = brighten and self._illuminating()
                            key = (decision.state, decision.status, decision.prompt, low_light, lit)
                            if key != last_sent:
                                last_sent = key
                                if not send_progress(secure_ipc.progress(session.nonce, decision.state.value,
                                                                         decision.status, decision.prompt,
                                                                         low_light=low_light, fill_light=lit)):
                                    decision = run.fail("client_disconnected")
            except CameraBusy:
                decision = run.fail("camera_busy")
            except (CameraUnavailable, CameraDisconnected) as exc:
                decision = run.fail("camera_unavailable")
                log_service(f"Camera error: {exc}")
            return self._final(session, run, decision, started, low_light, brighten and self._illuminating())
        except Exception as exc:  # anything unexpected fails closed
            log_service(f"Verification error: {type(exc).__name__}")
            self.last_result = {"state": State.ERROR.value, "reason": "internal_error",
                                "time": time.strftime("%Y-%m-%d %H:%M:%S")}
            return session.bound_result("error", State.ERROR.value, "internal_error")

    # ------------------------------------------------------------------
    # Auto-brighten in low light
    # ------------------------------------------------------------------

    def _illuminating(self) -> bool:
        return time.monotonic() < self._lit_until

    def _illuminate(self):
        """Light the lock screen (or keep it lit) for ILLUMINATE_HOLD_S more seconds."""
        if not self._illuminating():
            log_service("Auto-brighten: low light on the lock screen; lighting the screen.")
        self._lit_until = time.monotonic() + ILLUMINATE_HOLD_S
        if self.brightness:
            self.brightness.boost(ILLUMINATE_HOLD_S)

    def _end_illumination(self):
        """Windows unlocked: give the screen its own brightness back at once."""
        self._lit_until = 0.0
        if self.brightness:
            self.brightness.restore()

    def _final(self, session, run, decision, started, low_light, fill_light=False):
        latency = (time.perf_counter() - started) * 1000.0
        state = decision.state
        metrics = dict(decision.metrics, timings=run.timing_summary())
        self.last_result = {"state": state.value, "reason": decision.reason, "latency_ms": round(latency),
                            "metrics": metrics, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        if state is State.VERIFIED:
            self.limiter.record_success()
            self.last_face_verified_at = time.monotonic()
            status = "verified"
        elif state in COUNTED_FAILURES:
            self.limiter.record_failure()
            status = "failed"
        elif state is State.TIMEOUT:
            status = "no_face"
        else:
            status = "error"
        if state is not State.TIMEOUT:
            self._event("verification", f"{state.value}:{decision.reason}", latency)
        log_service(f"Verification {state.value} ({decision.reason}) in {latency:.0f} ms, "
                    f"{metrics.get('usable_frames')} usable frames.")
        reply = session.bound_result(status, state.value, decision.reason)
        reply.update({"status_text": decision.status, "low_light": low_light, "fill_light": bool(fill_light),
                      "latency_ms": round(latency)})
        if status == "verified":
            # The unlock sound plays here, in this long-running process. The sign-in provider used to
            # play it, but LogonUI closes as soon as Windows unlocks (often under a second after this
            # reply), which cut the sound off. "none" tells the provider not to play a second copy.
            self._unlock_sound()
            reply["sound"] = "none"
            # Only a VERIFIED decision, bound to this nonce and account, ever carries the secret.
            reply["username"] = self.profile.get("username", "")
            creds = load_credentials(expected_sid=session.user_sid)
            if creds:
                for key in ("pin", "password", "domain"):
                    if creds.get(key):
                        reply[key] = creds[key]
        elif status == "failed":
            self._failure_sound()
        return reply

    def _unlock_sound(self):
        try:
            from service.sound_config import load_sound, play_preview
            self._play("Unlock", load_sound(), play_preview)
        except Exception as exc:
            log_service(f"Unlock sound could not play: {exc}")

    def _failure_sound(self):
        try:
            from service.sound_config import load_failure_sound, play_preview
            self._play("Failure", load_failure_sound(), play_preview)
        except Exception as exc:
            log_service(f"Failure sound could not play: {exc}")

    @staticmethod
    def _play(kind, choice, play):
        # Played by this service, which keeps running in the signed-in session after Windows unlocks.
        if choice and choice != "none":
            log_service(f"{kind} sound: {os.path.basename(choice)}")
        play(choice)

    # ------------------------------------------------------------------
    # Requests
    # ------------------------------------------------------------------

    def _safe_locked(self):
        try:
            return bool(self.locked_check())
        except Exception:
            return False

    # Raw scores stay inside the service: any process of the user can ask for diagnostics, and a score
    # oracle would let an attacker tune a presentation attack frame by frame.
    PRIVATE_METRICS = ("identity_median", "passive_median")

    def _public_result(self):
        if not self.last_result:
            return self.last_result
        result = dict(self.last_result)
        if isinstance(result.get("metrics"), dict):
            result["metrics"] = {k: v for k, v in result["metrics"].items() if k not in self.PRIVATE_METRICS}
        return result

    def diagnostics(self):
        return {
            "status": "ok",
            "service": "ready" if self.engine is not None and self.profile else "unconfigured",
            "models": model_registry.status(),
            "engine_error": self.engine_error,
            "passive_backend": getattr(getattr(self.engine, "_passive", None), "backend", None),
            "landmarker": bool(self.engine and self.engine.landmarker_available),
            "profile": None if not self.profile else {
                "templates": self.profile["count"], "schema": self.profile["schema"],
                "model_current": self.profile.get("model_current", True), "created": self.profile.get("created"),
                # Converted from a 1.x profile, whose samples were never liveness-checked.
                "migrated": bool((self.profile.get("metadata") or {}).get("migrated_from"))},
            "camera": dict(self.camera.status(), integrity=None if self.integrity.last is None else {
                "status": self.integrity.last.status, "name": self.integrity.last.name,
                "reason": self.integrity.last.reason}),
            "retry": self.limiter.status(),
            "last_result": self._public_result(),
            "events": list(self.events),
            "settings": describe(self.config),
            "legacy_provider_seen": self.legacy_provider_seen,
        }

    def handle_request(self, raw: bytes, client_is_system: bool, send=None):
        """Pure request handling (transport-independent). Returns the reply dict."""
        try:
            request = secure_ipc.parse_request(raw)
        except secure_ipc.ProtocolError as exc:
            return secure_ipc.error_result(f"bad_request:{exc}")

        if request["kind"] == "v2":
            kind = request["type"]
            if kind == "ping":
                return {"v": 2, "type": "pong"}
            if kind == "status":
                return {"v": 2, "type": "status", "status": "ready" if self.profile else "unconfigured"}
            if kind == "diagnostics":
                return self.diagnostics()
            if not client_is_system:
                return secure_ipc.error_result("access_denied", request.get("nonce"))
            if request["scenario"] == "credui":
                if not self.config.allow_credential_dialogs:
                    return secure_ipc.error_result("credential_dialogs_disabled", request["nonce"])
            elif not self._safe_locked():
                # A sign-in secret is only ever released to unlock a locked (or switched-away) session.
                return secure_ipc.error_result("session_not_locked", request["nonce"])
            session = AuthenticationSession(request["nonce"], request["sid"], request["scenario"], self.config.session)
            log_service(f"Sign-in verification requested ({request['scenario']}).")
            return self.verify(session, send_progress=send, is_lock_screen=request["scenario"] != "credui")

        command = request["command"]
        if command == "PING":
            return {"status": "ok", "message": "PONG"}
        if command == "DIAGNOSTICS":
            return self.diagnostics()
        if command == "STATUS":
            has_profile = self.profile is not None
            return {"status": "ready" if has_profile else "unconfigured", "guard": True,
                    "user": self.profile["username"] if has_profile else None}
        if command in ("VERIFY", "VERIFY_LOCKSCREEN"):
            if not client_is_system:
                return {"status": "access_denied"}
            if not self.config.allow_legacy_provider or not self.profile:
                return {"status": "failed", "message": "Legacy provider protocol disabled"}
            if not self._safe_locked():
                # The old provider also typed into any "Windows Security" dialog (UAC, network
                # prompts). Its requests are honoured only while the session is locked.
                return {"status": "failed", "message": "Credential dialogs disabled"}
            self.legacy_provider_seen = True
            session = AuthenticationSession("0" * 32, self.profile["sid"], "unlock", self.config.session)
            reply = self.verify(session, is_lock_screen=True)
            legacy = {"status": reply["status"] if reply["status"] == "verified" else "failed",
                      "message": reply.get("status_text", ""), "low_light": reply.get("low_light", False)}
            for key in ("username", "sound", "pin", "password", "domain"):
                if key in reply:
                    legacy[key] = reply[key]
            return legacy
        if command == "SET_TIMEOUT":
            argument = request.get("argument", "").lower()
            seconds = None
            if argument and argument not in ("never", "null"):
                try:
                    seconds = int(argument)
                except ValueError:
                    seconds = None
            from service.presence_config import save_timeout
            save_timeout(seconds)
            self.presence_timeout = seconds
            self.presence_max_missed_checks = max_missed_checks(seconds)
            return {"status": "ok", "timeout": label(seconds), "seconds": seconds}
        if command == "GET_TIMEOUT":
            return {"status": "ok", "timeout": label(self.presence_timeout), "seconds": self.presence_timeout}
        if command in ("STOP", "EXIT", "RESTART"):
            return {"status": "ok", "message": "Stopping daemon", "_exit": True}
        return {"status": "unknown_command"}

    def handle_client(self, h_pipe):
        import win32file
        import win32pipe
        import pywintypes

        def write(message, legacy=False):
            # Legacy clients (old provider, desktop app) read one newline-terminated line, and the
            # old provider expects json.dumps' default separators.
            data = (json.dumps(message) + "\n").encode("utf-8") if legacy else secure_ipc.encode(message)
            win32file.WriteFile(h_pipe, data)

        def send_progress(message):
            try:
                write(message)
                return True
            except pywintypes.error:
                return False

        try:
            try:
                _, raw = win32file.ReadFile(h_pipe, secure_ipc.MAX_MESSAGE)
            except pywintypes.error as exc:
                if exc.winerror == 234:  # ERROR_MORE_DATA: oversized request
                    write(secure_ipc.error_result("bad_request:bad_length"))
                return
            is_system = system_client(h_pipe)
            reply = self.handle_request(raw, is_system, send_progress)
            legacy = not raw.lstrip().startswith(b"{") or "v" not in reply
            should_exit = reply.pop("_exit", False)
            write(reply, legacy=legacy)
            win32file.FlushFileBuffers(h_pipe)
            if should_exit:
                log_service("Received STOP/RESTART command. Terminating daemon process.")
                os._exit(0)
        except Exception as exc:
            log_service(f"Error handling pipe client: {type(exc).__name__}")
        finally:
            try:
                win32pipe.DisconnectNamedPipe(h_pipe)
            except Exception:
                pass
            try:
                win32file.CloseHandle(h_pipe)
            except Exception:
                pass

    def run_server(self):
        import pywintypes
        import win32pipe
        log_service(f"Haze Unlock Service active on {PIPE_NAME}")
        sa = get_pipe_security_attributes()
        first = True
        while True:
            try:
                # FILE_FLAG_FIRST_PIPE_INSTANCE on the first instance: fail if someone else owns the name.
                open_mode = win32pipe.PIPE_ACCESS_DUPLEX | (0x00080000 if first else 0)
                h_pipe = win32pipe.CreateNamedPipe(
                    PIPE_NAME, open_mode,
                    win32pipe.PIPE_TYPE_MESSAGE | win32pipe.PIPE_READMODE_MESSAGE | win32pipe.PIPE_WAIT | 0x8,
                    win32pipe.PIPE_UNLIMITED_INSTANCES, 65536, 65536, 0, sa)
                first = False
                try:
                    win32pipe.ConnectNamedPipe(h_pipe, None)
                except pywintypes.error as e:
                    if e.winerror != 535:  # ERROR_PIPE_CONNECTED
                        raise
                threading.Thread(target=self.handle_client, args=(h_pipe,), daemon=True).start()
            except pywintypes.error as exc:
                if first and exc.winerror == 5:
                    log_service("Another process already owns the Haze pipe name; refusing to start.")
                    os._exit(1)
                log_service(f"Server loop exception: {exc}")
                time.sleep(0.05)
            except Exception as exc:
                log_service(f"Server loop exception: {exc}")
                time.sleep(0.05)


def acquire_daemon_instance():
    """Ensure only one FaceDaemon process runs at a time."""
    kernel32 = ctypes.windll.kernel32
    mutex = kernel32.CreateMutexW(None, False, "Global\\HazeUnlockDaemon")
    if not mutex:
        return None
    if kernel32.GetLastError() == 183:
        kernel32.CloseHandle(mutex)
        log_service("Another FaceDaemon instance is already running; exiting duplicate.")
        return None
    return mutex


if __name__ == "__main__":
    print("=" * 68)
    print("        HAZE UNLOCK - BACKGROUND BIOMETRIC SERVICE")
    print("                        Made by Aryan Das")
    print("          GitHub:   https://github.com/aryandas079 (@aryandas079)")
    print("          LinkedIn: https://linkedin.com/in/iam-aryandas (@iam-aryandas)")
    print("=" * 68)
    _daemon_mutex = acquire_daemon_instance()
    if _daemon_mutex is None:
        sys.exit(0)
    idx = int(sys.argv[1]) if len(sys.argv) > 1 else camera_index()
    daemon = FaceDaemon(idx)
    daemon.run_server()
