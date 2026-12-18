"""Authentication sessions, result binding and retry limits.

Every Windows sign-in attempt gets a session that is bound to:
  * the provider's random nonce (echoed back, so a stored reply cannot be replayed),
  * the intended Windows user SID (the enrolled profile must belong to that SID),
  * a fresh server session id and an expiry on the shared GetTickCount64 clock.

The retry limiter counts attempts where a face was present and was not accepted. After
max_failures it locks face unlock out for an exponentially growing period; after three
lockouts face unlock stays off until Windows confirms a normal sign-in.
"""
from __future__ import annotations

import re
import secrets
import sys
import threading
import time
from dataclasses import dataclass, field

from engine.hazepad_config import SessionConfig

NONCE_RE = re.compile(r"^[0-9a-f]{32,64}$")
SID_RE = re.compile(r"^S-1-[0-9]+(-[0-9]+){1,14}$")
HARD_LOCK_AFTER = 3


def tick_ms() -> int:
    """Milliseconds since boot on the clock LogonUI also reads (GetTickCount64)."""
    if sys.platform == "win32":
        import ctypes
        function = ctypes.windll.kernel32.GetTickCount64
        function.restype = ctypes.c_ulonglong
        return int(function())
    return int(time.monotonic() * 1000)


def valid_nonce(value) -> bool:
    return isinstance(value, str) and bool(NONCE_RE.match(value))


def valid_sid(value) -> bool:
    return isinstance(value, str) and bool(SID_RE.match(value))


@dataclass
class AuthenticationSession:
    nonce: str
    user_sid: str
    scenario: str
    config: SessionConfig
    session_id: str = field(default_factory=lambda: secrets.token_hex(16))
    created: float = field(default_factory=time.monotonic)

    def bound_result(self, status: str, state: str, reason: str, clock=tick_ms) -> dict:
        """Fields every final reply carries so the provider can check binding and freshness."""
        return {
            "v": 2, "type": "result", "status": status, "state": state, "reason": reason,
            "nonce": self.nonce, "sid": self.user_sid, "session": self.session_id,
            "issued_tick": clock(), "ttl_ms": int(self.config.result_ttl_ms),
        }


class RetryLimiter:
    def __init__(self, config: SessionConfig, clock=time.monotonic):
        self.config = config
        self.clock = clock
        self._lock = threading.Lock()
        self.failures = 0
        self.lockouts = 0
        self.locked_until = 0.0
        self.history: list[dict] = []

    def check(self) -> tuple[bool, float, str]:
        """(allowed, seconds until retry, reason)."""
        with self._lock:
            if self.lockouts >= HARD_LOCK_AFTER:
                return False, float("inf"), "windows_signin_required"
            remaining = self.locked_until - self.clock()
            if remaining > 0:
                return False, remaining, "temporarily_locked"
            return True, 0.0, ""

    def record_failure(self):
        with self._lock:
            self.failures += 1
            if self.failures >= self.config.max_failures:
                duration = min(self.config.lockout_max_s, self.config.lockout_base_s * (2 ** self.lockouts))
                self.locked_until = self.clock() + duration
                self.lockouts += 1
                self.failures = 0

    def record_success(self):
        with self._lock:
            self.failures = 0

    def windows_signin_confirmed(self):
        """Windows accepted a sign-in (any method): clear all counters."""
        with self._lock:
            self.failures = 0
            self.lockouts = 0
            self.locked_until = 0.0

    def status(self) -> dict:
        allowed, remaining, reason = self.check()
        return {"allowed": allowed, "failures": self.failures, "lockouts": self.lockouts,
                "retry_after_s": None if allowed or remaining == float("inf") else round(remaining, 1),
                "reason": reason}
