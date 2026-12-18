import service.brightness as brightness


def test_hold_window_is_longer_than_scan_gap():
    # Back-to-back lock-screen scans must not let the panel drop back between them.
    assert brightness.HOLD_SECONDS >= 3.0
