"""Builds and runs the C++ checks for the credential provider's protocol code (SecureIpc.cpp).

Needs a C++17 compiler (g++ or clang++); skipped where none is available. The Win32 calls are
replaced by tests/native/shim, so this tests the parsing and validation logic, not LogonUI.
"""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / "tests" / "native"


@pytest.mark.skipif(sys.platform == "win32", reason="the Linux shim stands in for Win32")
def test_secure_ipc_native(tmp_path):
    compiler = shutil.which("g++") or shutil.which("clang++")
    if not compiler:
        pytest.skip("no C++ compiler")
    exe = tmp_path / "test_secure_ipc"
    build = subprocess.run([compiler, "-std=c++17", "-Wall", "-Wno-unknown-pragmas", f"-I{NATIVE / 'shim'}",
                            f"-I{ROOT / 'credential_provider'}", str(ROOT / "credential_provider" / "SecureIpc.cpp"),
                            str(NATIVE / "test_secure_ipc.cpp"), "-o", str(exe)], capture_output=True, text=True)
    assert build.returncode == 0, build.stderr
    run = subprocess.run([str(exe)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "all native SecureIpc checks passed" in run.stdout
