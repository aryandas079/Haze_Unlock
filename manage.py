import subprocess
import sys
from pathlib import Path

from service.presence_config import label, prompt_timeout, save_timeout

ROOT = Path(__file__).resolve().parent
SCRIPTS = {
    "1": ("Enroll a face", "setup_face.py"),
    "2": ("Save a Windows PIN for Haze", "save_pin.py"),
    "3": ("Test live recognition", "engine/test_live.py"),
    "4": ("Run the face service", "service/face_service.py"),
    "5": ("Run the presence guard", "service/session_guard.py"),
    "10": ("Preview the animation", "ui/show_hello.py"),
}


def main():
    print("Haze Unlock")
    for key, (title, _) in SCRIPTS.items():
        if key == "10":
            continue
        print(f"{key:>2}. {title}")
    print(" 6. Register / 7. Deregister (Settings > Advanced)")
    print(" 8. Open Face setup")
    print(" 9. Uninstall (Settings > Advanced)")
    print("10.", SCRIPTS["10"][0])
    print("11. Set auto-lock timeout\n 0. Exit")
    choice = input("Select an option: ").strip()
    if choice in SCRIPTS:
        python = ROOT / ".venv" / "Scripts" / "python.exe"
        if not python.is_file():
            print("Prepare components in Face setup first.")
            return 1
        return subprocess.call([str(python), SCRIPTS[choice][1]], cwd=ROOT)
    if choice in {"6", "7", "8", "9"}:
        page = "--setup" if choice == "8" else "--settings"
        return subprocess.call(["cmd.exe", "/d", "/c", "call", "Open Haze Unlock.bat", page], cwd=ROOT)
    if choice == "11":
        selected = prompt_timeout()
        save_timeout(selected)
        print(f"Auto-lock timeout saved: {label(selected)}")
    elif choice != "0":
        print("Invalid choice.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
