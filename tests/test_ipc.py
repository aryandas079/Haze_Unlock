"""Protocol v2 and the face service's request handling, without Windows or a camera."""
import json
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.antispoof.camera_integrity import CameraTrust  # noqa: E402
from engine.decision_engine import Decision, State  # noqa: E402
from engine.hazepad_config import HazePadConfig  # noqa: E402
from service import face_service, secure_ipc  # noqa: E402
from service.camera_manager import CameraBusy, Frame  # noqa: E402

USER = "S-1-5-21-111-222-333-1001"
OTHER = "S-1-5-21-111-222-333-1002"
NONCE = "0123456789abcdef0123456789abcdef"


def verify_request(nonce=NONCE, sid=USER, scenario="unlock", **extra):
    message = {"v": 2, "type": "verify", "nonce": nonce, "sid": sid, "scenario": scenario}
    message.update(extra)
    return json.dumps(message).encode()


# --- parsing ---------------------------------------------------------------------------

def test_parse_valid_v2_and_legacy():
    assert secure_ipc.parse_request(verify_request())["kind"] == "v2"
    assert secure_ipc.parse_request(b"STATUS\n")["command"] == "STATUS"
    assert secure_ipc.parse_request(b"DIAGNOSTICS")["command"] == "DIAGNOSTICS"
    assert secure_ipc.parse_request(b"SET_TIMEOUT 60") == {"kind": "legacy", "command": "SET_TIMEOUT",
                                                             "argument": "60"}


@pytest.mark.parametrize("raw", [
    b"", b"x" * 5000, b"\xff\xfe", b"{not json", b"[]", json.dumps({"v": 1, "type": "verify"}).encode(),
    verify_request(nonce="short"), verify_request(nonce="g" * 32), verify_request(sid="S-1-x"),
    verify_request(sid="administrator"), verify_request(scenario="change_password"),
    json.dumps({"v": 2, "type": "unlock_now"}).encode(), b"VERIFY please", b"rm -rf",
])
def test_parse_rejects_malformed(raw):
    with pytest.raises(secure_ipc.ProtocolError):
        secure_ipc.parse_request(raw)


def _result(**changes):
    reply = {"v": 2, "type": "result", "status": "verified", "nonce": NONCE, "sid": USER,
             "issued_tick": 1000, "ttl_ms": 2000}
    reply.update(changes)
    return reply


def test_validate_result_accepts_only_bound_fresh_verified_replies():
    assert secure_ipc.validate_result(_result(), NONCE, USER, 1500)
    assert not secure_ipc.validate_result(_result(nonce="f" * 32), NONCE, USER, 1500)
    assert not secure_ipc.validate_result(_result(sid=OTHER), NONCE, USER, 1500)
    assert not secure_ipc.validate_result(_result(status="failed"), NONCE, USER, 1500)
    assert not secure_ipc.validate_result(_result(), NONCE, USER, 3001)        # expired
    assert not secure_ipc.validate_result(_result(), NONCE, USER, 999)         # from the future
    assert not secure_ipc.validate_result(_result(ttl_ms=60000), NONCE, USER, 1500)
    assert not secure_ipc.validate_result(_result(issued_tick="1000"), NONCE, USER, 1500)
    assert not secure_ipc.validate_result(_result(type="progress"), NONCE, USER, 1500)


def test_encode_is_compact_ascii_and_bounded():
    data = secure_ipc.encode({"v": 2, "status_text": "Face verified \u2713"})
    assert data == b'{"v":2,"status_text":"Face verified \\u2713"}'
    data.decode("ascii")
    with pytest.raises(secure_ipc.ProtocolError):
        secure_ipc.encode({"x": "y" * 5000})


# --- the daemon ------------------------------------------------------------------------

PROFILE = {"schema": 2, "username": "aryan", "sid": USER, "embeddings": [np.ones(128, np.float32) / np.sqrt(128)] * 5,
           "count": 5, "created": 0, "model_current": True}


class FakeEngine:
    landmarker_available = True
    _passive = None


class FakeSession:
    def __init__(self):
        self.seq = 0

    def stabilize(self, max_ms=500.0):
        return None

    def next_frame(self, after_seq, timeout=0.5):
        self.seq += 1
        return Frame(self.seq, time.monotonic(), np.full((48, 64, 3), 120, np.uint8))


class FakeCamera:
    def __init__(self, busy=False):
        self.busy = busy
        self.leases = 0

    @contextmanager
    def lease(self, owner, wait=2.0):
        if self.busy:
            raise CameraBusy("busy")
        self.leases += 1
        yield FakeSession()

    def status(self):
        return {"in_use_by": None}


class ScriptedRun:
    """Stands in for VerificationRun: ends in a chosen state after a few frames."""
    final_state = State.VERIFIED
    frames_needed = 6

    def __init__(self, engine, profile, session_id=None, **kw):
        self.frames = 0
        self.last_observation = None
        self.state = State.IDLE

    def _decision(self, state, reason=""):
        self.state = state
        return Decision(state, reason, state.value, None, {"usable_frames": self.frames, "identity_median": 0.61, "passive_median": 0.97})

    def start(self):
        return self._decision(State.CAMERA_INITIALIZING)

    def camera_ready(self, trust):
        return self._decision(State.FACE_SEARCHING)

    def tick(self):
        return self._decision(self.state)

    def abandon_if_no_face(self):
        return self._decision(self.state)

    def fail(self, reason):
        return self._decision(State.ERROR, reason)

    def feed(self, image, seq, captured_at):
        self.frames += 1
        if self.frames >= self.frames_needed:
            return self._decision(self.final_state, "scripted")
        return self._decision(State.LIVENESS_VERIFYING)

    def timing_summary(self):
        return {}


@pytest.fixture()
def daemon():
    creds = {"pin": "482916", "password": "", "domain": "", "username": "aryan", "sid": USER}
    with mock.patch.object(face_service, "load_profile", return_value=dict(PROFILE)), \
            mock.patch.object(face_service, "load_credentials", return_value=creds), \
            mock.patch.object(face_service, "load_timeout", return_value=None), \
            mock.patch.object(face_service, "load_config", side_effect=HazePadConfig), \
            mock.patch.object(face_service, "VerificationRun", ScriptedRun):
        d = face_service.FaceDaemon(0, engine=FakeEngine(), start_threads=False, sid=USER,
                                    locked_check=lambda: True)
        d.camera = FakeCamera()
        d.integrity = mock.Mock(check=mock.Mock(return_value=CameraTrust("trusted", "cam", "hardware_device")),
                                last=None)
        d._failure_sound = mock.Mock()
        d._unlock_sound = mock.Mock()
        ScriptedRun.final_state = State.VERIFIED
        yield d


def test_verify_requires_system_client(daemon):
    reply = daemon.handle_request(verify_request(), client_is_system=False)
    assert reply["status"] == "error" and reply["reason"] == "access_denied"
    assert "pin" not in reply


def test_verified_reply_is_bound_and_carries_secret_only_then(daemon):
    reply = daemon.handle_request(verify_request(), client_is_system=True)
    assert reply["status"] == "verified" and reply["pin"] == "482916"
    assert secure_ipc.validate_result(reply, NONCE, USER, reply["issued_tick"] + 10)
    assert "confidence" not in reply


@pytest.mark.parametrize("state,status", [(State.REJECTED, "failed"), (State.INCONCLUSIVE, "failed"),
                                          (State.TIMEOUT, "no_face"), (State.ERROR, "error")])
def test_non_verified_outcomes_never_carry_a_secret(daemon, state, status):
    ScriptedRun.final_state = state
    reply = daemon.handle_request(verify_request(), client_is_system=True)
    assert reply["status"] == status
    assert not {"pin", "password", "domain"} & set(reply)


def test_counted_failures_play_sound_and_lock_out(daemon):
    ScriptedRun.final_state = State.REJECTED
    for _ in range(daemon.config.session.max_failures):
        daemon.handle_request(verify_request(), client_is_system=True)
    assert daemon._failure_sound.call_count == daemon.config.session.max_failures
    reply = daemon.handle_request(verify_request(), client_is_system=True)
    assert reply["status"] == "locked_out" and reply["retry_after_s"] > 0
    assert daemon.camera.leases == daemon.config.session.max_failures  # camera not even opened


def test_timeouts_do_not_count(daemon):
    ScriptedRun.final_state = State.TIMEOUT
    for _ in range(daemon.config.session.max_failures + 2):
        assert daemon.handle_request(verify_request(), client_is_system=True)["status"] == "no_face"
    daemon._failure_sound.assert_not_called()


def test_wrong_account_refused(daemon):
    reply = daemon.handle_request(verify_request(sid=OTHER), client_is_system=True)
    assert reply["status"] == "wrong_user" and "pin" not in reply


def test_unlocked_session_never_releases_secret(daemon):
    daemon.locked_check = lambda: False
    reply = daemon.handle_request(verify_request(), client_is_system=True)
    assert reply["reason"] == "session_not_locked"
    assert daemon.handle_request(b"VERIFY", client_is_system=True)["status"] == "failed"
    daemon.locked_check = mock.Mock(side_effect=OSError)
    assert daemon.handle_request(verify_request(), client_is_system=True)["reason"] == "session_not_locked"


def test_credential_dialogs_disabled_by_default(daemon):
    reply = daemon.handle_request(verify_request(scenario="credui"), client_is_system=True)
    assert reply["reason"] == "credential_dialogs_disabled"


def test_camera_busy_is_error_not_pass(daemon):
    daemon.camera = FakeCamera(busy=True)
    reply = daemon.handle_request(verify_request(), client_is_system=True)
    assert reply["status"] == "error" and reply["reason"] == "camera_busy"


def test_missing_models_is_error(daemon):
    daemon.engine = None
    reply = daemon.handle_request(verify_request(), client_is_system=True)
    assert reply["status"] == "error" and reply["reason"] == "models_unavailable"


def test_internal_exception_fails_closed(daemon):
    with mock.patch.object(ScriptedRun, "feed", side_effect=RuntimeError("boom")):
        reply = daemon.handle_request(verify_request(), client_is_system=True)
    assert reply["status"] == "error" and "pin" not in reply


def test_progress_messages_are_bound_to_the_nonce(daemon):
    sent = []
    daemon.handle_request(verify_request(), client_is_system=True, send=lambda m: sent.append(m) or True)
    assert sent and all(m["nonce"] == NONCE and m["type"] == "progress" for m in sent)
    assert all("pin" not in m for m in sent)


def test_client_disconnect_stops_attempt(daemon):
    reply = daemon.handle_request(verify_request(), client_is_system=True, send=lambda m: False)
    assert reply["status"] == "error" and "pin" not in reply


def test_legacy_verify_keeps_old_format_without_confidence(daemon):
    reply = daemon.handle_request(b"VERIFY", client_is_system=True)
    assert reply["status"] == "verified" and reply["pin"] == "482916"
    assert "confidence" not in reply
    assert '"status": "verified"' in json.dumps(reply)  # what the old provider searches for


def test_legacy_verify_can_be_disabled(daemon):
    from dataclasses import replace
    daemon.config = replace(daemon.config, allow_legacy_provider=False)
    reply = daemon.handle_request(b"VERIFY", client_is_system=True)
    assert reply["status"] == "failed" and "pin" not in reply


def test_status_and_diagnostics_reveal_no_secrets_or_scores(daemon):
    daemon.handle_request(verify_request(), client_is_system=True)
    diag = daemon.handle_request(b"DIAGNOSTICS", client_is_system=False)
    text = json.dumps(diag)
    assert "482916" not in text and "embedding" not in text
    assert diag["last_result"]["state"] == "VERIFIED"
    assert "identity_median" not in text and "passive_median" not in text
    assert diag["profile"]["templates"] == 5 and diag["profile"]["migrated"] is False
    daemon.profile = dict(PROFILE, metadata={"migrated_from": 1})
    assert daemon.diagnostics()["profile"]["migrated"] is True
    assert daemon.handle_request(b"STATUS", client_is_system=False)["status"] == "ready"


def test_unknown_or_malformed_requests(daemon):
    assert daemon.handle_request(b"{bad", client_is_system=True)["status"] == "error"
    assert daemon.handle_request(b"HELLO", client_is_system=True)["status"] == "error"


# --- Auto-brighten in low light ------------------------------------------------------------

class DarkSession(FakeSession):
    def next_frame(self, after_seq, timeout=0.5):
        self.seq += 1
        return Frame(self.seq, time.monotonic(), np.full((48, 64, 3), 30, np.uint8))


class DarkCamera(FakeCamera):
    @contextmanager
    def lease(self, owner, wait=2.0):
        self.leases += 1
        yield DarkSession()


def _verify_with_auto_brighten(daemon, enabled, scenario="unlock"):
    daemon.brightness = mock.Mock()
    sent = []
    with mock.patch.object(face_service, "auto_brighten_enabled", return_value=enabled):
        reply = daemon.handle_request(verify_request(scenario=scenario), client_is_system=True,
                                      send=lambda m: sent.append(m) or True)
    return reply, sent


def test_auto_brighten_lights_a_dark_lock_screen_and_keeps_it_lit(daemon):
    daemon.camera = DarkCamera()
    reply, sent = _verify_with_auto_brighten(daemon, True)
    assert reply["low_light"] and reply["fill_light"]
    assert any(m.get("fill_light") for m in sent)
    daemon.brightness.boost.assert_called_with(face_service.ILLUMINATE_HOLD_S)
    daemon.brightness.restore.assert_not_called()  # steady between checks, no pulsing
    assert daemon._illuminating()


def test_auto_brighten_off_never_touches_the_screen(daemon):
    daemon.camera = DarkCamera()
    reply, sent = _verify_with_auto_brighten(daemon, False)
    assert reply["low_light"] and not reply["fill_light"]
    assert not any(m.get("fill_light") for m in sent)
    daemon.brightness.boost.assert_not_called()


def test_a_dark_face_in_a_bright_room_is_low_light(daemon):
    from types import SimpleNamespace
    original_feed = ScriptedRun.feed

    def feed(run, image, seq, captured_at):
        run.last_observation = SimpleNamespace(faces=1, quality=SimpleNamespace(brightness=40.0))
        return original_feed(run, image, seq, captured_at)

    with mock.patch.object(ScriptedRun, "feed", feed):
        reply, _ = _verify_with_auto_brighten(daemon, True)  # frames are bright (120)
    assert reply["low_light"] and reply["fill_light"]


def test_bright_lock_screen_is_left_alone(daemon):
    reply, _ = _verify_with_auto_brighten(daemon, True)
    assert not reply["low_light"] and not reply["fill_light"]
    daemon.brightness.boost.assert_not_called()


def test_unlock_puts_the_brightness_back_at_once(daemon):
    daemon.brightness = mock.Mock()
    daemon._illuminate()
    assert daemon._illuminating()
    daemon._end_illumination()
    assert not daemon._illuminating()
    daemon.brightness.restore.assert_called_once()


def test_the_service_plays_the_unlock_sound_not_the_provider(daemon):
    # LogonUI closes as Windows unlocks and cut the provider's sound off, so the service plays it.
    reply = daemon.handle_request(verify_request(), client_is_system=True)
    assert reply["status"] == "verified" and reply["sound"] == "none"
    daemon._unlock_sound.assert_called_once()
    ScriptedRun.final_state = State.REJECTED
    daemon.handle_request(verify_request(), client_is_system=True)
    daemon._unlock_sound.assert_called_once()


def _fake_sound_config(load, load_failure=None):
    import types
    module = types.ModuleType("service.sound_config")
    module.load_sound = lambda: load
    module.load_failure_sound = lambda: load_failure
    module.play_preview = mock.Mock()
    return module


def test_unlock_sound_plays_the_chosen_sound():
    module = _fake_sound_config(r"C:\Windows\Media\Glow.wav")
    with mock.patch.dict(sys.modules, {"service.sound_config": module}), \
            mock.patch.object(face_service, "log_service"):
        face_service.FaceDaemon._unlock_sound(face_service.FaceDaemon)
    module.play_preview.assert_called_once_with(r"C:\Windows\Media\Glow.wav")


def test_failure_sound_plays_the_chosen_sound_and_silent_plays_nothing():
    for choice in (r"C:\Windows\Media\Ding.wav", "none"):
        module = _fake_sound_config(None, choice)
        with mock.patch.dict(sys.modules, {"service.sound_config": module}), \
                mock.patch.object(face_service, "log_service"):
            face_service.FaceDaemon._failure_sound(face_service.FaceDaemon)
        module.play_preview.assert_called_once_with(choice)
