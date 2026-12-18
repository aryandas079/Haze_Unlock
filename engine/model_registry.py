"""Verify model files against models/model_manifest.json before anything loads them.

A missing, truncated, replaced or Git-LFS-pointer model raises ModelIntegrityError. Callers
treat that as "security component unavailable", which always fails closed.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from dataclasses import dataclass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS_DIR = os.environ.get("HAZE_MODELS_DIR") or os.path.join(ROOT, "models")
MANIFEST = os.path.join(MODELS_DIR, "model_manifest.json")


class ModelIntegrityError(RuntimeError):
    """A model is missing or does not match the manifest."""


@dataclass(frozen=True)
class VerifiedModel:
    key: str
    path: str
    sha256: str
    version: str


_cache: dict[tuple[str, int, int], str] = {}
_cache_lock = threading.Lock()


def _digest(path: str) -> str:
    stat = os.stat(path)
    cache_key = (path, stat.st_size, stat.st_mtime_ns)
    with _cache_lock:
        if cache_key in _cache:
            return _cache[cache_key]
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    value = digest.hexdigest()
    with _cache_lock:
        _cache[cache_key] = value
    return value


def load_manifest(manifest_path: str | None = None) -> dict:
    path = manifest_path or MANIFEST
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ModelIntegrityError(f"Model manifest unreadable: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("models"), dict):
        raise ModelIntegrityError("Model manifest is malformed")
    return data


def verify(key: str, manifest: dict | None = None, models_dir: str | None = None) -> VerifiedModel:
    manifest = manifest or load_manifest()
    entry = manifest["models"].get(key)
    if not isinstance(entry, dict):
        raise ModelIntegrityError(f"{key} is not listed in the model manifest")
    directory = models_dir or MODELS_DIR
    name = os.path.basename(str(entry.get("file", "")))
    path = os.path.join(directory, name)
    if not name or not os.path.isfile(path):
        raise ModelIntegrityError(f"{key}: {name or 'file'} is missing")
    size = os.path.getsize(path)
    if size != entry.get("size"):
        hint = " (looks like a Git LFS pointer; run 'git lfs pull')" if size < 1024 else ""
        raise ModelIntegrityError(f"{key}: {name} has unexpected size {size}{hint}")
    actual = _digest(path)
    if actual != entry.get("sha256"):
        raise ModelIntegrityError(f"{key}: {name} failed its SHA-256 check")
    return VerifiedModel(key, path, actual, str(entry.get("version", "")))


def status(models_dir: str | None = None) -> dict:
    """Per-model availability for diagnostics. Never raises."""
    try:
        manifest = load_manifest(os.path.join(models_dir, "model_manifest.json") if models_dir else None)
    except ModelIntegrityError as exc:
        return {"manifest": str(exc)}
    report = {}
    for key, entry in manifest["models"].items():
        try:
            model = verify(key, manifest, models_dir)
            report[key] = {"ok": True, "version": model.version}
        except ModelIntegrityError as exc:
            report[key] = {"ok": False, "version": entry.get("version", ""), "error": str(exc)}
    return report
