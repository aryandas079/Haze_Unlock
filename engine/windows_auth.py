"""Ask Windows to confirm the signed-in user before a sensitive change (re-enrolment).

Uses Windows.Security.Credentials.UI.UserConsentVerifier, the documented WinRT API that
shows the standard Windows Security prompt (Windows Hello PIN, fingerprint or face). The
result comes from Windows, not from Haze Unlock. Every failure path returns False: if the
API is unavailable (no Windows Hello PIN set up), the change is refused.
"""
from __future__ import annotations

import os
import subprocess

_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Await($op, [Type]$type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
  $task.Wait(-1) | Out-Null
  $task.Result
}
$null = [Windows.Security.Credentials.UI.UserConsentVerifier, Windows.Security.Credentials.UI, ContentType=WindowsRuntime]
$availability = Await ([Windows.Security.Credentials.UI.UserConsentVerifier]::CheckAvailabilityAsync()) `
  ([Windows.Security.Credentials.UI.UserConsentVerifierAvailability])
if ($availability -ne 'Available') { Write-Output "unavailable:$availability"; exit 3 }
$result = Await ([Windows.Security.Credentials.UI.UserConsentVerifier]::RequestVerificationAsync($env:HAZE_CONSENT_MESSAGE)) `
  ([Windows.Security.Credentials.UI.UserConsentVerificationResult])
Write-Output "result:$result"
if ($result -eq 'Verified') { exit 0 } else { exit 1 }
"""


def verify_windows_user(message: str, timeout_s: float = 120.0, runner=subprocess.run) -> tuple[bool, str]:
    """(verified, detail). Only an explicit 'Verified' from Windows returns True."""
    if os.name != "nt" and runner is subprocess.run:
        return False, "unsupported_platform"
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    powershell = os.path.join(system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    env = dict(os.environ, HAZE_CONSENT_MESSAGE=str(message)[:200])
    try:
        completed = runner([powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-Command", _SCRIPT], capture_output=True, text=True, timeout=timeout_s, env=env,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"error:{type(exc).__name__}"
    output = (completed.stdout or "").strip().splitlines()
    detail = output[-1] if output else f"exit:{completed.returncode}"
    return completed.returncode == 0 and detail == "result:Verified", detail


def reenrollment_requires_verification() -> bool:
    """A Windows check is needed whenever face unlock would grant access to something:
    an existing face profile or stored sign-in credentials for this account."""
    from engine.storage import CREDS_FILE, PROFILE_FILE
    return os.path.exists(PROFILE_FILE) or os.path.exists(CREDS_FILE)


def confirm_reenrollment(runner=subprocess.run) -> tuple[bool, str]:
    if not reenrollment_requires_verification():
        return True, "first_enrollment"
    return verify_windows_user("Confirm it's you to replace your Haze Unlock face profile.", runner=runner)
