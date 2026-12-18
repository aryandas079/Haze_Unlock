import json
import os

CONFIG_FILE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "presence_config.json",
)
CHECK_INTERVAL = 3.0
PRESETS = (
    ("30s", 30),
    ("1m", 60),
    ("2m", 120),
    ("5m", 300),
    ("10m", 600),
    ("30m", 1800),
    ("1hr", 3600),
    ("Never", None),
)


def camera_index():
    try:
        with open(CONFIG_FILE, encoding="utf-8") as handle:
            index = json.load(handle).get("camera_index")
        return index if type(index) is int and 0 <= index <= 15 else 0
    except (OSError, ValueError, AttributeError):
        return 0


def desktop_camera_active():
    # Kernel releases the handle even if WinUI closes during a capture.
    import ctypes
    kernel = ctypes.windll.kernel32
    handle = kernel.OpenMutexW(0x00100000, False, "Global\\HazeUnlockCamera")
    if handle:
        kernel.CloseHandle(handle)
        return True
    return kernel.GetLastError() == 5


def load_timeout():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
            value = json.load(handle).get("timeout_seconds", 30)
        return None if value is None else max(1, int(value))
    except (OSError, ValueError, TypeError, AttributeError):
        return 30


def save_timeout(seconds):
    # Keep the other settings in the same file (for example the unlock sound).
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    data = {}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, TypeError, AttributeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data["timeout_seconds"] = seconds
    with open(CONFIG_FILE, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)


def check_interval():
    """Seconds between the guard's face checks, from the Settings picker. Clamped to 1..10."""
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
            value = float(json.load(handle).get("check_interval_seconds", CHECK_INTERVAL))
    except (OSError, ValueError, TypeError, AttributeError):
        value = CHECK_INTERVAL
    return min(10.0, max(1.0, value))


def auto_brighten_enabled():
    """Lock-screen brightening in low light; off unless the user turns it on."""
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
            return bool(json.load(handle).get("auto_brighten", False))
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def max_missed_checks(seconds):
    return 0 if seconds is None else max(1, int(round(seconds / CHECK_INTERVAL)))


def label(seconds):
    if seconds is None:
        return "Never"
    for name, value in PRESETS:
        if value == seconds:
            return name
    return f"{seconds}s"


def prompt_timeout():
    print("\nAuto-lock when no face is detected:")
    for index, (name, _) in enumerate(PRESETS, 1):
        print(f"  {index}. {name}")
    while True:
        choice = input("Select timeout [1-8] (default: 30s): ").strip() or "1"
        if choice.isdigit() and 1 <= int(choice) <= len(PRESETS):
            return PRESETS[int(choice) - 1][1]
        print("Invalid choice. Select a number from 1 to 8.")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--interactive", action="store_true")
    args = parser.parse_args()
    if args.interactive:
        selected = prompt_timeout()
        save_timeout(selected)
        print(f"Auto-lock timeout saved: {label(selected)}")
