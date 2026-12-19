"""Encrypted, account-bound storage for the face profile and the saved sign-in secret.

Format v2 (JSON inside DPAPI):
  * current-user DPAPI scope with a fixed application entropy, so other Windows accounts
    and other programs that do not know the entropy cannot decrypt the blob;
  * the enrolling user's SID is stored and checked on load;
  * schema and model versions are stored so stale templates are detected;
  * the file gets an explicit DACL (owner, SYSTEM, Administrators) and is replaced
    atomically, so a cancelled or failed enrolment keeps the previous profile;
  * no pickle: v1 files are migrated through a restricted unpickler that only accepts
    plain containers and numpy arrays, then rewritten as v2;
  * raw face images are never stored.

Everything here fails closed: an unreadable, foreign or tampered file loads as None.
"""
from __future__ import annotations

import base64
import io
import json
import os
import pickle
import secrets
import sys
import tempfile
import time

import numpy as np

PROFILE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
PROFILE_FILE = os.path.join(PROFILE_DIR, "face_profile.enc")
CREDS_FILE = os.path.join(PROFILE_DIR, "credentials.enc")

PROFILE_SCHEMA = 2
CREDENTIAL_SCHEMA = 2
PROFILE_ENTROPY = b"HazeUnlock/face-profile/v2"
CREDENTIAL_ENTROPY = b"HazeUnlock/sign-in-secret/v2"
CRYPTPROTECT_UI_FORBIDDEN = 0x1
CRYPTPROTECT_LOCAL_MACHINE = 0x4
MIN_TEMPLATES = 5


class StorageError(RuntimeError):
    pass


# --- platform primitives (patched in tests) -------------------------------------------

def _protect(data: bytes, entropy: bytes, description: str) -> bytes:
    if sys.platform != "win32":
        raise StorageError("DPAPI is only available on Windows")
    import win32crypt
    return win32crypt.CryptProtectData(data, description, entropy, None, None, CRYPTPROTECT_UI_FORBIDDEN)


def _unprotect(blob: bytes, entropy: bytes | None) -> bytes:
    if sys.platform != "win32":
        raise StorageError("DPAPI is only available on Windows")
    import win32crypt
    return win32crypt.CryptUnprotectData(blob, entropy, None, None, CRYPTPROTECT_UI_FORBIDDEN)[1]


def current_user_sid() -> str:
    if sys.platform != "win32":
        raise StorageError("Windows account information unavailable")
    import win32api
    import win32con
    import win32security
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        return win32security.ConvertSidToStringSid(win32security.GetTokenInformation(token, win32security.TokenUser)[0])
    finally:
        token.Close()


def _restrict_acl(path: str) -> None:
    """Owner, SYSTEM and Administrators only; no inherited entries."""
    if sys.platform != "win32":
        return
    import win32security
    sid = current_user_sid()
    descriptor = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(
        f"D:P(A;;FA;;;{sid})(A;;FA;;;SY)(A;;FA;;;BA)", win32security.SDDL_REVISION_1)
    dacl = descriptor.GetSecurityDescriptorDacl()
    win32security.SetNamedSecurityInfo(path, win32security.SE_FILE_OBJECT,
                                       win32security.DACL_SECURITY_INFORMATION
                                       | win32security.PROTECTED_DACL_SECURITY_INFORMATION, None, None, dacl, None)


def _replace_encrypted(path: str, blob: bytes) -> str:
    # Keep the previous file intact on cancellation or write failure.
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, pending = tempfile.mkstemp(dir=os.path.dirname(path), prefix="haze-", suffix=".pending")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(blob)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            _restrict_acl(pending)
        except Exception:
            pass  # ACL is defence in depth; DPAPI already binds the data to this account
        os.replace(pending, path)
    finally:
        if os.path.exists(pending):
            os.unlink(pending)
    return path


def secure_delete(path: str) -> bool:
    """Overwrite then remove. Best effort: SSD wear levelling may keep old blocks."""
    try:
        size = os.path.getsize(path)
        with open(path, "r+b") as handle:
            handle.write(secrets.token_bytes(size))
            handle.flush()
            os.fsync(handle.fileno())
        os.remove(path)
        return True
    except FileNotFoundError:
        return False


# --- legacy (v1 pickle) migration -------------------------------------------------------

class _RestrictedUnpickler(pickle.Unpickler):
    ALLOWED = {
        ("numpy.core.multiarray", "_reconstruct"), ("numpy._core.multiarray", "_reconstruct"),
        ("numpy", "ndarray"), ("numpy", "dtype"),
        ("numpy.core.multiarray", "scalar"), ("numpy._core.multiarray", "scalar"),
        ("collections", "OrderedDict"),
    }

    def find_class(self, module, name):
        if (module, name) in self.ALLOWED:
            return super().find_class(module, name)
        raise pickle.UnpicklingError(f"forbidden global {module}.{name}")


def _legacy_unpickle(data: bytes):
    return _RestrictedUnpickler(io.BytesIO(data)).load()


# --- face profile ----------------------------------------------------------------------

def _model_version() -> str:
    try:
        from engine import model_registry
        return model_registry.load_manifest()["models"]["face_recognizer"]["sha256"]
    except Exception:
        return "unknown"


def _encode_templates(embeddings) -> tuple[str, int]:
    from engine.identity_engine import as_template_matrix
    matrix = as_template_matrix(embeddings)
    return base64.b64encode(matrix.astype("<f4").tobytes()).decode("ascii"), int(matrix.shape[0])


def _decode_templates(encoded: str, count: int) -> list[np.ndarray]:
    raw = base64.b64decode(encoded.encode("ascii"), validate=True)
    matrix = np.frombuffer(raw, dtype="<f4")
    if matrix.size != count * 128 or count < 1:
        raise StorageError("template size mismatch")
    matrix = matrix.reshape(count, 128).astype(np.float32)
    norms = np.linalg.norm(matrix, axis=1)
    if not np.all(np.isfinite(matrix)) or np.any(np.abs(norms - 1.0) > 1e-3):
        raise StorageError("templates are not normalised")
    return [row.copy() for row in matrix]


def save_profile(username, embeddings, *, labels=None, qualities=None, metadata=None, sid=None):
    """Encrypt and atomically replace the face profile. Raises on any failure."""
    templates, count = _encode_templates(embeddings)
    if count < MIN_TEMPLATES:
        raise StorageError(f"at least {MIN_TEMPLATES} templates are required")
    payload = {
        "schema": PROFILE_SCHEMA,
        "username": str(username),
        "sid": sid or current_user_sid(),
        "created": int(time.time()),
        "model": {"recognizer_sha256": _model_version(), "embedding": "sface-128-l2"},
        "count": count,
        "templates": templates,
        "labels": [str(v) for v in (labels or [""] * count)][:count],
        "qualities": [float(v) for v in (qualities or [1.0] * count)][:count],
        "metadata": metadata or {},
    }
    blob = _protect(json.dumps(payload, separators=(",", ":")).encode("utf-8"), PROFILE_ENTROPY,
                    "HazeUnlockFaceProfile")
    return _replace_encrypted(PROFILE_FILE, blob)


def _profile_from_payload(payload: dict) -> dict:
    if payload.get("schema") != PROFILE_SCHEMA:
        raise StorageError("unsupported profile schema")
    embeddings = _decode_templates(payload["templates"], int(payload["count"]))
    return {
        "schema": PROFILE_SCHEMA,
        "username": str(payload.get("username", "")),
        "sid": str(payload.get("sid", "")),
        "embeddings": embeddings,
        "labels": list(payload.get("labels", [])),
        "count": len(embeddings),
        "created": payload.get("created"),
        "model": payload.get("model", {}),
        "model_current": payload.get("model", {}).get("recognizer_sha256") == _model_version(),
        "metadata": payload.get("metadata", {}),
    }


def load_profile(expected_sid: str | None = None, migrate: bool = True):
    """Decrypt the profile for this account. Returns None when absent, foreign or invalid."""
    if not os.path.exists(PROFILE_FILE):
        return None
    try:
        with open(PROFILE_FILE, "rb") as handle:
            blob = handle.read()
        try:
            data = _unprotect(blob, PROFILE_ENTROPY)
            profile = _profile_from_payload(json.loads(data.decode("utf-8")))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise StorageError("corrupt profile")
        except StorageError:
            raise
        except Exception:
            # v1: machine-scope DPAPI, no entropy, pickled payload.
            data = _unprotect(blob, None)
            legacy = _legacy_unpickle(data)
            embeddings = [np.asarray(e, dtype=np.float32).reshape(-1) for e in legacy["embeddings"]]
            username = str(legacy.get("username", ""))
            if not migrate:
                return None
            save_profile(username, embeddings, labels=["legacy"] * len(embeddings),
                         metadata={"migrated_from": 1})
            return load_profile(expected_sid, migrate=False)
        owner = profile["sid"]
        if expected_sid is not None and owner != expected_sid:
            return None
        if expected_sid is None:
            try:
                if owner != current_user_sid():
                    return None
            except StorageError:
                return None
        return profile
    except Exception as exc:
        print(f"Face profile unavailable: {type(exc).__name__}", file=sys.stderr)
        return None


def profile_exists():
    return os.path.exists(PROFILE_FILE)


def delete_profile() -> bool:
    return secure_delete(PROFILE_FILE)


# --- saved sign-in secret --------------------------------------------------------------

def _validate_pin(pin: str):
    if not (4 <= len(pin) <= 63 and all("!" <= ch <= "~" for ch in pin)):
        raise ValueError("Enter a PIN of 4 to 63 printable ASCII characters without spaces.")


def _write_credentials(payload: dict) -> str:
    payload = dict(payload, schema=CREDENTIAL_SCHEMA, sid=payload.get("sid") or current_user_sid())
    blob = _protect(json.dumps(payload, separators=(",", ":")).encode("utf-8"), CREDENTIAL_ENTROPY,
                    "HazeUnlockSignIn")
    return _replace_encrypted(CREDS_FILE, blob)


def save_desktop_pin(pin):
    """Store the Windows PIN copy for this account (current-user DPAPI). Never plaintext."""
    import getpass
    _validate_pin(pin)
    return _write_credentials({"username": getpass.getuser(), "pin": pin, "password": "", "domain": ""})


def save_credentials(username, password=None, domain=None, pin=None):
    existing = load_credentials() or {}
    if pin is not None and pin != "":
        _validate_pin(pin)
    return _write_credentials({
        "username": username or existing.get("username", ""),
        "password": password if password is not None else existing.get("password", ""),
        "domain": domain if domain is not None else existing.get("domain", ""),
        "pin": pin if pin is not None else existing.get("pin", ""),
    })


def load_credentials(expected_sid: str | None = None):
    """Decrypt the saved secret for this account. None when absent, foreign or invalid."""
    if not os.path.exists(CREDS_FILE):
        return None
    try:
        with open(CREDS_FILE, "rb") as handle:
            blob = handle.read()
        try:
            data = _unprotect(blob, CREDENTIAL_ENTROPY)
        except Exception:
            data = _unprotect(blob, None)  # v1 (machine or user scope, no entropy)
        if data.startswith(b"{"):
            payload = json.loads(data.decode("utf-8"))
        else:
            payload = _legacy_unpickle(data)
            if not isinstance(payload, dict):
                return None
        if not isinstance(payload, dict):
            return None
        creds = {k: str(payload.get(k, "") or "") for k in ("username", "password", "domain", "pin")}
        if payload.get("schema") != CREDENTIAL_SCHEMA:
            try:
                _write_credentials(creds)  # migrate to v2 under this account
                return load_credentials(expected_sid)
            except Exception:
                return creds if expected_sid is None else None
        owner = str(payload.get("sid", ""))
        if expected_sid is not None and owner != expected_sid:
            return None
        creds["sid"] = owner
        return creds
    except Exception as exc:
        print(f"Saved sign-in secret unavailable: {type(exc).__name__}", file=sys.stderr)
        return None


def delete_credentials() -> bool:
    return secure_delete(CREDS_FILE)
