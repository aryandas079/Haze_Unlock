"""Small, non-interactive setup operations. Never pass credentials on the command line."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.storage import load_credentials, load_profile, save_desktop_pin


def main(action):
    if action == "pin":
        pin = sys.stdin.buffer.read(64).decode("ascii")
        save_desktop_pin(pin)
        if (load_credentials() or {}).get("pin") != pin:
            return 3
    elif action == "check":
        import cv2
        import win32pipe
        if not (load_profile() or {}).get("embeddings"):
            return 2
        if not (load_credentials() or {}).get("pin"):
            return 3
    else:
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1]))
    except Exception:
        sys.exit(1)
