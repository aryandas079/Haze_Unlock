"""Encrypted, account-bound storage with a fake DPAPI (the real one is exercised on Windows)."""
import pickle
import sys
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine import storage  # noqa: E402
from hazepad_fakes import embedding, near  # noqa: E402

USER = "S-1-5-21-1000-2000-3000-1001"
OTHER = "S-1-5-21-1000-2000-3000-1002"


class FakeDpapi:
    """Reversible stand-in: data only decrypts with the same entropy and the same account."""

    def __init__(self):
        self.account = USER

    def protect(self, data, entropy, description):
        tag = (entropy or b"").hex().encode()
        return b"FAKEDPAPI|" + self.account.encode() + b"|" + tag + b"|" + bytes(b ^ 0x5A for b in data)

    def unprotect(self, blob, entropy):
        head, account, tag, body = blob.split(b"|", 3)
        if head != b"FAKEDPAPI" or account.decode() != self.account or tag != (entropy or b"").hex().encode():
            raise OSError("decryption failed")
        return bytes(b ^ 0x5A for b in body)


@pytest.fixture()
def store(tmp_path):
    dpapi = FakeDpapi()
    with mock.patch.multiple(storage, PROFILE_DIR=str(tmp_path), PROFILE_FILE=str(tmp_path / "face_profile.enc"),
                             CREDS_FILE=str(tmp_path / "credentials.enc"), _protect=dpapi.protect,
                             _unprotect=dpapi.unprotect, current_user_sid=lambda: dpapi.account,
                             # The fake account SID does not exist on a real Windows machine, so the
                             # file ACL (tested on Windows with the real account) is left out here.
                             _restrict_acl=lambda path: None):
        yield dpapi, tmp_path


def templates(n=8):
    base = embedding(4)
    return [near(base, 0.85, seed=i) for i in range(n)]


def test_profile_roundtrip_is_encrypted_and_bound(store):
    dpapi, root = store
    storage.save_profile("aryan", templates(), labels=["straight"] * 8)
    raw = (root / "face_profile.enc").read_bytes()
    assert b"templates" not in raw and b"aryan" not in raw
    profile = storage.load_profile()
    assert profile["sid"] == USER and profile["count"] == 8 and profile["schema"] == 2
    assert all(abs(np.linalg.norm(e) - 1) < 1e-4 for e in profile["embeddings"])
    assert storage.load_profile(expected_sid=OTHER) is None


def test_profile_from_another_account_is_refused(store):
    dpapi, _ = store
    storage.save_profile("aryan", templates())
    dpapi.account = OTHER
    assert storage.load_profile() is None


def test_too_few_templates_refused_and_old_profile_kept(store):
    storage.save_profile("aryan", templates())
    with pytest.raises(storage.StorageError):
        storage.save_profile("aryan", templates(3))
    assert storage.load_profile()["count"] == 8


def test_failed_replace_keeps_previous_profile(store):
    _, root = store
    storage.save_profile("aryan", templates())
    with mock.patch("os.replace", side_effect=PermissionError):
        with pytest.raises(PermissionError):
            storage.save_profile("aryan", templates(10))
    assert storage.load_profile()["count"] == 8
    assert not list(root.glob("*.pending"))


def test_corrupt_profile_is_none(store):
    _, root = store
    (root / "face_profile.enc").write_bytes(b"garbage")
    assert storage.load_profile() is None


def test_unnormalised_templates_rejected(store):
    dpapi, root = store
    storage.save_profile("aryan", templates())
    blob = (root / "face_profile.enc").read_bytes()
    import base64
    import json
    payload = json.loads(dpapi.unprotect(blob, storage.PROFILE_ENTROPY))
    matrix = np.frombuffer(base64.b64decode(payload["templates"]), dtype="<f4").copy() * 3
    payload["templates"] = base64.b64encode(matrix.tobytes()).decode()
    (root / "face_profile.enc").write_bytes(dpapi.protect(json.dumps(payload).encode(), storage.PROFILE_ENTROPY, ""))
    assert storage.load_profile() is None


def test_v1_pickle_profile_migrates(store):
    dpapi, root = store
    legacy = {"username": "aryan", "embeddings": [e.reshape(1, 128) for e in templates(6)]}
    (root / "face_profile.enc").write_bytes(dpapi.protect(pickle.dumps(legacy), None, ""))
    profile = storage.load_profile()
    assert profile and profile["count"] == 6 and profile["metadata"]["migrated_from"] == 1
    assert profile["sid"] == USER


def test_restricted_unpickler_blocks_code_execution():
    class Exploit:
        def __reduce__(self):
            import os
            return (os.system, ("echo pwned",))
    with pytest.raises(pickle.UnpicklingError):
        storage._legacy_unpickle(pickle.dumps(Exploit()))


def test_malicious_v1_profile_is_not_loaded(store):
    dpapi, root = store

    class Exploit:
        def __reduce__(self):
            import os
            return (os.system, ("echo pwned",))
    (root / "face_profile.enc").write_bytes(dpapi.protect(pickle.dumps(Exploit()), None, ""))
    with mock.patch("os.system") as system:
        assert storage.load_profile() is None
        system.assert_not_called()


def test_credentials_roundtrip_and_binding(store):
    dpapi, root = store
    storage.save_desktop_pin("482916")
    assert b"482916" not in (root / "credentials.enc").read_bytes()
    creds = storage.load_credentials(expected_sid=USER)
    assert creds["pin"] == "482916" and creds["sid"] == USER
    assert storage.load_credentials(expected_sid=OTHER) is None


@pytest.mark.parametrize("pin", ["", "12", "12 34", "1" * 64, "12\n34"])
def test_invalid_pins_rejected(store, pin):
    with pytest.raises(ValueError):
        storage.save_desktop_pin(pin)


def test_secure_delete(store):
    _, root = store
    storage.save_profile("aryan", templates())
    assert storage.delete_profile()
    assert not (root / "face_profile.enc").exists()
    assert not storage.delete_profile()
