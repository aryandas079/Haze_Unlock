import json
import os
import pickle
import tempfile
import win32crypt

PROFILE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
PROFILE_FILE = os.path.join(PROFILE_DIR, "face_profile.enc")
CREDS_FILE = os.path.join(PROFILE_DIR, "credentials.enc")

CRYPTPROTECT_LOCAL_MACHINE = 0x4

def save_profile(username, embeddings):
    """
    Encrypts and saves the enrolled biometric embeddings using Windows DPAPI.
    Uses CRYPTPROTECT_LOCAL_MACHINE (0x4) so both the user and system-level
    lock-screen components (LogonUI / reboot startup) can decrypt on this PC.
    """
    os.makedirs(PROFILE_DIR, exist_ok=True)
    payload = {
        "username": username,
        "embeddings": embeddings,
        "count": len(embeddings)
    }
    raw_data = pickle.dumps(payload)
    encrypted_blob = win32crypt.CryptProtectData(
        raw_data,
        "HazeUnlockBiometrics",
        None,
        None,
        None,
        CRYPTPROTECT_LOCAL_MACHINE
    )
    return _replace_encrypted(PROFILE_FILE, encrypted_blob)


def _replace_encrypted(path, blob):
    # Keep the previous enrollment intact on cancellation or write failure.
    fd, pending = tempfile.mkstemp(dir=PROFILE_DIR, prefix="haze-", suffix=".pending")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(blob)
        os.replace(pending, path)
    finally:
        if os.path.exists(pending):
            os.unlink(pending)
    return path


def save_desktop_pin(pin):
    """The desktop daemon runs as the signed-in user. Never persist a plaintext PIN."""
    import win32api
    if not (4 <= len(pin) <= 63 and all("!" <= ch <= "~" for ch in pin)):
        raise ValueError("Enter a PIN of 4 to 63 printable ASCII characters without spaces.")
    os.makedirs(PROFILE_DIR, exist_ok=True)
    raw = json.dumps({"username": win32api.GetUserName(), "pin": pin}).encode()
    blob = win32crypt.CryptProtectData(raw, "HazeUnlockDesktop", None, None, None, 1)
    return _replace_encrypted(CREDS_FILE, blob)


def load_profile():
    """
    Decrypts and loads the enrolled biometric embeddings using Windows DPAPI.
    Returns: dict with 'username', 'embeddings', 'count' or None if not found.
    """
    if not os.path.exists(PROFILE_FILE):
        return None

    try:
        with open(PROFILE_FILE, "rb") as f:
            encrypted_blob = f.read()
        _, decrypted_data = win32crypt.CryptUnprotectData(
            encrypted_blob,
            None,
            None,
            None,
            0
        )
        return pickle.loads(decrypted_data)
    except Exception as e:
        print(f"Error loading face profile: {e}")
        return None

def save_credentials(username, password=None, domain=None, pin=None):
    """
    Encrypts user logon credentials (PIN or Password) using Windows DPAPI.
    Uses CRYPTPROTECT_LOCAL_MACHINE (0x4) so both the user and system-level
    lock-screen components (LogonUI / reboot startup) can decrypt on this PC.
    Retains existing credentials when only updating PIN or password.
    """
    os.makedirs(PROFILE_DIR, exist_ok=True)
    existing = load_credentials() or {}

    payload = {
        "username": username or existing.get("username", ""),
        "password": password if password is not None else existing.get("password", ""),
        "domain": domain if domain is not None else existing.get("domain", ""),
        "pin": pin if pin is not None else existing.get("pin", "")
    }
    raw_data = pickle.dumps(payload)
    encrypted_blob = win32crypt.CryptProtectData(
        raw_data,
        "HazeUnlockCredentials",
        None,
        None,
        None,
        CRYPTPROTECT_LOCAL_MACHINE
    )
    return _replace_encrypted(CREDS_FILE, encrypted_blob)


def load_credentials():
    """Decrypts stored credentials using Windows DPAPI."""
    if not os.path.exists(CREDS_FILE):
        return None

    try:
        with open(CREDS_FILE, "rb") as f:
            encrypted_blob = f.read()
        _, decrypted_data = win32crypt.CryptUnprotectData(
            encrypted_blob,
            None,
            None,
            None,
            0
        )
        if decrypted_data.startswith(b"{"):
            return json.loads(decrypted_data)
        return pickle.loads(decrypted_data)
    except Exception as e:
        print(f"Error loading credentials: {e}")
        return None

def profile_exists():
    return os.path.exists(PROFILE_FILE)
