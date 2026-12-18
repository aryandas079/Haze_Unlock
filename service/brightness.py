"""Lock-screen panel illumination for Auto-brighten in low light.

The built-in display goes to full brightness while the lock screen needs light on your face,
stays there while the face check keeps asking for it, and returns to your own level when the
hold runs out or Windows unlocks. WMI runs on its own COM-initialized thread, so callers
never wait on it.
"""
import json
import os
import queue
import threading
import time

# Put the panel back only while it is still near full brightness: a change you made wins.
STILL_BOOSTED = 90
# How long one boost keeps the panel lit; the face check extends it while the room stays dark.
HOLD_SECONDS = 15.0
# A PC with no WMI-controllable panel (a desktop monitor) is asked again only this often.
RETRY_UNSUPPORTED_S = 300.0


class BrightnessController:
    def __init__(self, log=lambda message: None, state_file=None):
        self.log = log
        self.state_file = state_file  # remembers your level across a service restart
        self.commands = queue.Queue()
        self.is_boosted = False
        self._lock = threading.Lock()
        self._hold_until = 0.0
        self._requested = False  # a boost is queued or holding; further calls only extend it
        threading.Thread(target=self._worker, daemon=True).start()

    def boost(self, hold_s=HOLD_SECONDS):
        """Keep the panel at full brightness for at least hold_s more seconds. Never blocks."""
        with self._lock:
            self._hold_until = max(self._hold_until, time.monotonic() + hold_s)
            if self._requested:
                return
            self._requested = True
        self.commands.put(("boost", None))

    def restore(self, wait=False):
        """End the hold now and put your brightness back."""
        with self._lock:
            self._hold_until = 0.0
            self._requested = False
        done = threading.Event() if wait else None
        self.commands.put(("restore", done))
        if done:
            done.wait(1.5)

    def _worker(self):
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        saved = []  # (instance, your level, boosted level)
        wmi = None
        unsupported_until = 0.0

        def connect():
            nonlocal wmi
            if wmi is None:
                wmi = win32com.client.GetObject(r"winmgmts:\\.\root\wmi")
            return wmi

        def levels():
            return {item.InstanceName: (int(item.CurrentBrightness), list(item.Level or ()))
                    for item in connect().ExecQuery("SELECT * FROM WmiMonitorBrightness WHERE Active=TRUE")}

        def set_brightness(instance, value):
            for method in connect().ExecQuery("SELECT * FROM WmiMonitorBrightnessMethods WHERE Active=TRUE"):
                if method.InstanceName == instance:
                    params = method.Methods_("WmiSetBrightness").InParameters.SpawnInstance_()
                    params.Timeout = 0
                    params.Brightness = max(0, min(100, int(value)))
                    method.ExecMethod_("WmiSetBrightness", params)
                    return

        def remember():
            if not self.state_file:
                return
            try:
                if saved:
                    with open(self.state_file, "w", encoding="utf-8") as handle:
                        json.dump({name: original for name, original, _ in saved}, handle)
                elif os.path.exists(self.state_file):
                    os.remove(self.state_file)
            except OSError:
                pass

        def put_back():
            nonlocal saved, wmi
            pending, saved = saved, []
            self.is_boosted = False
            remember()
            if not pending:
                return
            try:
                now = levels()
            except Exception as exc:
                self.log(f"Brightness restore failed: {exc}")
                wmi = None
                return
            for name, original, boosted in pending:
                level = now.get(name, (None, None))[0]
                if level is not None and level < STILL_BOOSTED:
                    self.log(f"Panel brightness was changed to {level}% meanwhile; leaving it.")
                    continue
                try:
                    set_brightness(name, original)
                    self.log(f"Restored panel brightness: {boosted}% -> {original}%")
                except Exception as exc:
                    self.log(f"Brightness restore failed: {exc}")

        def brighten():
            nonlocal wmi, unsupported_until
            if saved or time.monotonic() < unsupported_until:
                return
            try:
                found = levels()
                if not found:
                    unsupported_until = time.monotonic() + RETRY_UNSUPPORTED_S
                    self.log("Auto-brighten: this display's brightness can't be set by Windows; "
                             "only the lock-screen light is used.")
                    return
                for name, (original, supported) in found.items():
                    target = 100 if not supported or 100 in supported else max(supported)
                    if original >= target:
                        self.log(f"Panel brightness already at maximum ({original}%).")
                        continue
                    saved.append((name, original, target))
                    remember()  # before setting, so even a crash part-way can be put back
                    set_brightness(name, target)
                    self.log(f"Low-light panel illumination: {original}% -> {target}%")
                self.is_boosted = bool(saved)
            except Exception as exc:
                self.log(f"Panel brightness unavailable: {exc}")
                put_back()
                wmi = None

        # A boost left behind by a service that stopped without restoring.
        if self.state_file and os.path.exists(self.state_file):
            try:
                with open(self.state_file, "r", encoding="utf-8") as handle:
                    left = json.load(handle)
                saved = [(str(name), max(0, min(100, int(level))), 100) for name, level in dict(left).items()]
            except (OSError, ValueError, TypeError):
                saved = []
            try:
                put_back()
            except Exception:
                saved = []
                remember()

        try:
            while True:
                with self._lock:
                    waiting = self._requested
                    remaining = self._hold_until - time.monotonic()
                try:
                    command, done = self.commands.get(timeout=max(0.05, remaining) if waiting else None)
                except queue.Empty:
                    with self._lock:
                        expired = self._hold_until <= time.monotonic()
                        if expired:
                            self._requested = False
                    if expired:
                        put_back()
                    continue
                if command == "restore":
                    put_back()
                elif command == "boost":
                    brighten()
                if done:
                    done.set()
        finally:
            put_back()
            pythoncom.CoUninitialize()
