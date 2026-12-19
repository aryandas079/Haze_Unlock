"""Check the public entry points without installing or removing anything."""

from pathlib import Path
from unittest.mock import patch

import pytest

import manage


@pytest.mark.parametrize("choice,page", [("6", "--settings"), ("7", "--settings"),
                                         ("8", "--setup"), ("9", "--settings")])
def test_manager_delegates_to_desktop(choice, page):
    with patch("builtins.input", return_value=choice), patch.object(
        manage.subprocess, "call", return_value=7
    ) as launch:
        assert manage.main() == 7
    launch.assert_called_once_with(
        ["cmd.exe", "/d", "/c", "call", "Open Haze Unlock.bat", page], cwd=manage.ROOT
    )


def test_launchers_never_manage_processes_or_registration_directly():
    root = Path(__file__).resolve().parents[1]
    for name in ("install", "uninstall", "first_time_setup", "Open Haze Unlock"):
        script = (root / f"{name}.bat").read_text().lower()
        for command in ("taskkill", "regsvr32", "schtasks", "reg delete", "reg add"):
            assert command not in script, name
    assert "--setup" in (root / "install.bat").read_text()
    assert "--settings" in (root / "uninstall.bat").read_text()
