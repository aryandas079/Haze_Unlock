"""Check Haze dependencies locally. Only attempt installation when a check fails."""
from importlib import import_module, metadata
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MODULES = {
    "opencv-python": ("cv2",),
    "numpy": ("numpy",),
    "mediapipe": ("mediapipe", "mediapipe.tasks.python.vision"),
    "pywin32": ("win32api", "win32crypt", "win32pipe", "win32security"),
    "pywebview": ("webview",),
    "onnxruntime": ("onnxruntime",),
}


def check():
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        package, minimum = line.split(">=")
        try:
            version = metadata.version(package)
            if tuple(map(int, version.split(".")[:3])) < tuple(map(int, minimum.split("."))):
                return f"{package} needs version {minimum} or later."
            for module in MODULES[package]:
                import_module(module)
        except metadata.PackageNotFoundError:
            return f"{package} is missing."
        except Exception as exc:
            return f"{package} could not load. {exc}"
    return None


def run(*args):
    return subprocess.run([sys.executable, "-I", *args], cwd=ROOT, capture_output=True,
                          text=True, errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)


def repair():
    # A partially deleted pip can print its version but fail to import its install command.
    pip = ["-m", "pip"]
    if run(*pip, "install", "--help").returncode:
        # The standard library includes a complete, local pip wheel on Windows.
        pip = ["-c", "import ensurepip,pathlib,runpy,sys;"
               "sys.path.insert(0,str(next((pathlib.Path(ensurepip.__file__).parent/"
               "'_bundled').glob('pip-*.whl'))));runpy.run_module('pip',run_name='__main__')"]
    result = run(*pip, "install", "--no-input", "--disable-pip-version-check",
                 "--retries", "2", "-r", str(ROOT / "requirements.txt"))
    if result.returncode:
        errors = [line.strip() for line in result.stderr.splitlines() if line.strip()]
        detail = next((line for line in errors if line.startswith("ERROR:")), errors[-1] if errors else "")
        return re.sub(r"https?://\S+", "[package source]", detail)[:300] or "The installer stopped unexpectedly."
    return None


def prepare():
    if not (ROOT / ".venv" / "Scripts" / "pythonw.exe").is_file():
        return "Python's background launcher is missing. Repair the local Python environment."
    for name in ("face_detection_yunet_2023mar.onnx", "face_recognition_sface_2021dec.onnx", "face_landmarker.task"):
        model = ROOT / "models" / name
        if not model.is_file() or model.stat().st_size < 1024:
            return f"Restore the missing face model {name} in the models folder."
    issue = check()
    if issue is None:
        return None
    failure = repair()
    if failure:
        return f"{issue} {failure}"
    # Use a clean process to verify newly installed packages.
    result = run(str(Path(__file__).resolve()), "--verify")
    if result.returncode:
        return result.stdout.strip()[:300] or "Camera components could not load after installation."
    return None


if __name__ == "__main__":
    try:
        error = check() if sys.argv[1:] == ["--verify"] else prepare()
    except Exception as exc:
        error = f"Component check failed. {exc}"
    if error:
        print(error, flush=True)
        sys.exit(1)
