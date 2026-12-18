from unittest import mock

import pytest

from service import presence_service
from service.absence import AbsenceTracker


def run_checks(tracker, checks, timeout=120, step=1.6):
    """Feed (face, active) checks every `step` seconds; return the states."""
    states = []
    for i, (face, active) in enumerate(checks):
        states.append(tracker.check(i * step, face, active, timeout)[0])
    return states


def test_locks_once_nobody_is_there_for_the_set_time():
    tracker = AbsenceTracker()
    states = run_checks(tracker, [(False, False)] * 80)
    assert states.index("lock") == 75  # 75 x 1.6 s = 120 s after the first empty check
    assert states.count("lock") == 1 and states[76] == "absent"  # then a new count starts from zero
    assert tracker.started == 76 * 1.6


def test_a_lone_face_does_not_restart_the_count():
    # The 18 Dec log: 42 s into an absence one detection restarted the 2-minute count, so it never locked.
    tracker = AbsenceTracker()
    checks = [(False, False)] * 27 + [(True, False)] + [(False, False)] * 60
    states = run_checks(tracker, checks)
    assert states[27] == "lone_face"
    assert states.index("lock") == 75


def test_a_face_seen_again_restarts_the_count():
    tracker = AbsenceTracker()
    states = run_checks(tracker, [(False, False)] * 10 + [(True, False), (False, False), (True, False)])
    assert states[-3:] == ["lone_face", "absent", "present"]
    assert not tracker.counting


def test_someone_at_the_screen_with_a_flickering_detection_is_never_locked():
    tracker = AbsenceTracker()
    states = run_checks(tracker, [(True, False), (False, False)] * 200)
    assert "lock" not in states


def test_keyboard_or_mouse_restarts_the_count():
    tracker = AbsenceTracker()
    states = run_checks(tracker, [(False, False)] * 50 + [(False, True)] + [(False, False)] * 50)
    assert states[50] == "active" and "lock" not in states


def test_never_and_stop():
    tracker = AbsenceTracker()
    assert "lock" not in run_checks(tracker, [(False, False)] * 200, timeout=None)
    tracker.stop()
    assert not tracker.counting and tracker.recent == []


@pytest.fixture
def logged():
    with mock.patch.object(presence_service, "log_service") as log:
        yield log


def test_watcher_locks_and_says_why(logged):
    tracker = AbsenceTracker()
    assert not presence_service.record_check(tracker, 0.0, False, False, 30)
    assert presence_service.record_check(tracker, 30.0, False, False, 30)
    lines = [call.args[0] for call in logged.call_args_list]
    assert "absence duration: 30.0s / 30s" in lines[-2]
    assert "Locking device immediately" in lines[-1]


def test_watcher_logs_a_lone_face_and_keeps_counting(logged):
    tracker = AbsenceTracker()
    presence_service.record_check(tracker, 0.0, False, False, 120)
    assert not presence_service.record_check(tracker, 1.6, True, False, 120)
    assert "Face seen once" in logged.call_args.args[0] and "absence duration: 1.6s" in logged.call_args.args[0]
    assert tracker.counting


@pytest.mark.parametrize("desktop,session", [(True, False), (False, True), (True, True)])
def test_watcher_rests_whenever_windows_is_locked(desktop, session):
    # 19 Dec log: after a walk-away lock the desktop name still read "Default", so the watcher kept
    # using the camera on the lock screen and locked again every 2 minutes. The session state catches it.
    with mock.patch.object(presence_service, "is_locked", return_value=desktop), \
            mock.patch.object(presence_service, "session_locked", return_value=session):
        assert presence_service.screen_locked()


def test_watcher_runs_while_unlocked():
    with mock.patch.object(presence_service, "is_locked", return_value=False), \
            mock.patch.object(presence_service, "session_locked", return_value=False):
        assert not presence_service.screen_locked()
