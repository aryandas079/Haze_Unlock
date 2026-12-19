# Privacy and local data

Face recognition and liveness checks run locally. Building and preparing components can contact package repositories. External links open third-party sites.

## What Haze Unlock handles

| Data | Why | Where it lives | Protection |
|---|---|---|---|
| Camera frames | Detect, recognise and check liveness of your face | Memory only, newest frame only; the camera is released when an attempt ends | Never written to disk or sent over a network |
| Face templates (up to 40 numeric 128-value vectors, plus quality labels and your SID) | Recognise you | `data\face_profile.enc` | Windows DPAPI (current user, with entropy), restrictive ACL, JSON (no pickle) |
| Saved Windows PIN or password | Typed on the lock screen after a verified face match | `data\credentials.enc` | Same as above. It is still a reusable sign-in secret: see "Limits" |
| Settings (auto-lock time, sounds, accent colour, optional thresholds) | Preferences | `data\` | Plain files; contain no biometric data |
| Diagnostic log | Troubleshooting | `C:\Users\Public\HazeUnlock.log` | **Readable by every local user.** Contains events only: no PINs, scores, similarity values or face data |
| Recent results in Settings | Show what happened | Memory in the face service | Outcomes only, no scores or thresholds |

Face templates are numbers derived from your face. They cannot be turned back into a photo by this software, but treat them as biometric data anyway.

## Control and removal

**Deregister** removes the Windows provider registration. The service, startup preferences and saved data can remain.

**Uninstall** in Settings removes active setup data after confirmation. It targets known files directly inside `data\`. Separate backups, including nested copies of `face_profile.enc` and `credentials.enc`, can survive. Treat those copies as sensitive. See the [removal checklist](README.md#removal).

**Set up from the beginning** clears active enrollment and returns to setup. It keeps the Python environment and can retain HazePAD configuration. Your Windows PIN stays unchanged.

## Limits

A face template is biometric data. A saved PIN is a reusable secret. Windows account encryption cannot protect either from every process running under that account. Restrict access to backups and redact logs before sharing. Review the [threat model](docs/THREAT_MODEL.md) before enabling sign-in.
