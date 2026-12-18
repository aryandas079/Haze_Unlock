"""Centralised camera ownership with a dedicated capture worker.

* One lease at a time (verification, presence check, enrolment preview); a lease must be
  requested by name and the holder is visible for diagnostics.
* A capture thread reads continuously into a single-slot buffer, so analysis always gets
  the newest frame and never a backlog of stale ones. Frames carry a sequence number and
  a monotonic capture timestamp.
* Disconnection (no frames for disconnect_ms) raises CameraDisconnected.
* Exposure stabilisation waits for the auto-exposure to settle before analysis.
* The device is opened only for the lease and released when it ends, so the privacy LED
  is on only while the camera is in use.
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass

import numpy as np

log = logging.getLogger("hazepad.camera")


class CameraBusy(RuntimeError):
    pass


class CameraUnavailable(RuntimeError):
    pass


class CameraDisconnected(RuntimeError):
    pass


@dataclass(frozen=True)
class Frame:
    seq: int
    captured_at: float
    image: np.ndarray


def open_capture(index: int, width: int = 640, height: int = 480):
    """DirectShow first (fast start on most webcams), Media Foundation as fallback."""
    import cv2
    for backend in (cv2.CAP_DSHOW, cv2.CAP_MSMF):
        capture = cv2.VideoCapture(index, backend)
        if capture.isOpened():
            capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
            return capture
        capture.release()
    raise CameraUnavailable(f"camera {index} could not be opened")


class CameraSession:
    """An open device with its capture worker. Use through CameraManager.lease()."""

    def __init__(self, capture, disconnect_ms: float = 1500.0, clock=time.monotonic):
        self._capture = capture
        self._clock = clock
        self._disconnect_s = disconnect_ms / 1000.0
        self._cond = threading.Condition()
        self._latest: Frame | None = None
        self._seq = 0
        self._stop = False
        self._last_ok = clock()
        self._failed = False
        self._thread = threading.Thread(target=self._run, name="haze-capture", daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop:
            try:
                ok, image = self._capture.read()
            except Exception:
                ok, image = False, None
            now = self._clock()
            with self._cond:
                if ok and image is not None and image.size:
                    self._seq += 1
                    self._latest = Frame(self._seq, now, image)
                    self._last_ok = now
                    self._cond.notify_all()
                elif now - self._last_ok > self._disconnect_s:
                    self._failed = True
                    self._cond.notify_all()
                    return
            if not ok:
                time.sleep(0.01)

    def next_frame(self, after_seq: int, timeout: float = 0.5) -> Frame:
        """Newest frame with seq > after_seq; frames in between are dropped on purpose."""
        deadline = self._clock() + timeout
        with self._cond:
            while True:
                if self._failed:
                    raise CameraDisconnected("camera stopped sending frames")
                if self._latest is not None and self._latest.seq > after_seq:
                    return self._latest
                remaining = deadline - self._clock()
                if remaining <= 0:
                    if self._clock() - self._last_ok > self._disconnect_s:
                        raise CameraDisconnected("camera stopped sending frames")
                    raise TimeoutError("no new frame")
                self._cond.wait(remaining)

    def stabilize(self, max_ms: float = 700.0, tolerance: float = 4.0) -> Frame | None:
        """Skip dark start-up frames and wait for brightness to settle (bounded)."""
        end = self._clock() + max_ms / 1000.0
        seq, history, frame = 0, [], None
        while self._clock() < end:
            try:
                frame = self.next_frame(seq, timeout=max(0.05, end - self._clock()))
            except TimeoutError:
                break
            seq = frame.seq
            mean = float(frame.image[::8, ::8].mean())
            if mean < 3.0:
                continue
            history.append(mean)
            if len(history) >= 3 and max(history[-3:]) - min(history[-3:]) < tolerance:
                break
        return frame

    def close(self):
        self._stop = True
        self._thread.join(timeout=1.0)
        try:
            self._capture.release()
        except Exception:
            pass


class CameraManager:
    def __init__(self, index_provider, opener=open_capture, busy_check=None, release_async=False):
        self._index_provider = index_provider
        # release_async: the caller returns at once while the device closes in the background;
        # the lease lock stays held until the device is really released, so the next lease
        # can never race a half-closed camera.
        self._release_async = release_async
        self._opener = opener
        self._busy_check = busy_check or (lambda: False)
        self._lock = threading.Lock()
        self.owner: str | None = None
        self.opened_at: float | None = None
        self.last_open_ms: float | None = None

    @contextmanager
    def lease(self, owner: str, wait: float = 2.0):
        acquired = self._lock.acquire(timeout=wait) if wait > 0 else self._lock.acquire(blocking=False)
        if not acquired:
            raise CameraBusy(f"camera in use by {self.owner}")
        session = None
        try:
            if self._busy_check():
                raise CameraBusy("camera in use by the desktop app")
            self.owner = owner
            start = time.perf_counter()
            session = CameraSession(self._opener(self._index_provider()))
            self.last_open_ms = (time.perf_counter() - start) * 1000.0
            self.opened_at = time.monotonic()
            yield session
        finally:
            if session is not None and self._release_async:
                threading.Thread(target=self._close_and_release, args=(session,), name="haze-camera-release",
                                 daemon=True).start()
            else:
                self._close_and_release(session)

    def _close_and_release(self, session):
        try:
            if session is not None:
                session.close()
        finally:
            self.owner = None
            self.opened_at = None
            self._lock.release()

    def status(self) -> dict:
        return {"in_use_by": self.owner, "last_open_ms": None if self.last_open_ms is None
                else round(self.last_open_ms, 1)}
