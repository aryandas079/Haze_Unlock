# Privacy Policy

_Last updated: 2026-12-18 · Applies to Haze Unlock 2.0 (HazePAD) and the desktop app._

Haze Unlock is a local, offline sign-in helper. This document says exactly what it handles, where that data lives and what leaves your PC (nothing).

## The short version

- **Nothing is sent anywhere.** There is no account, no cloud service, no telemetry, no analytics and no crash reporting. Recognition and anti-spoofing run on your PC.
- **No photos or video are stored.** Sign-in, enrolment and *Test face* keep only numeric templates in memory and on disk, never images.
- **Your data is yours.** It is encrypted for your Windows account and removed by the uninstaller if you ask.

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

## What leaves your PC

Nothing at run time. All models ship with the project and are verified by SHA-256 before use. Network access is used only when **you** run setup scripts that download Python packages or prerequisites (for example `first_time_setup.bat`, or **Prepare components** in the app), and when you click links to GitHub, LinkedIn or the Microsoft Store.

## Camera use

The camera is opened for a face verification, **Test face**, setup, and (if enabled) the walk-away guard, which samples briefly and releases the camera between checks so the camera light normally goes off. Known virtual cameras are refused. Windows' camera privacy settings still apply.

## Your controls

- **Replace or delete your face profile:** Setup → *Replace face* or *Start over*.
- **Delete the saved PIN:** Setup → *Update PIN* (replace) or run the uninstaller and choose to delete saved data.
- **Stop all processing:** Settings → Advanced → *Deregister* or *Uninstall*, or run `uninstall.bat`.
- **Remove everything:** `uninstall.bat` offers to delete the biometric data, encrypted PIN and HazePAD settings. You can also delete the `data\` folder and `C:\Users\Public\HazeUnlock.log`.

## Limits you should know about

- Code running as **you** can read what you can read, including the saved PIN copy.
- The log file is world-readable by design of its location. Do not paste it publicly without checking it.
- Haze Unlock is a convenience feature, not Windows Hello and not certified biometric hardware. See [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

## Sharing issues and reports

Never post PINs, passwords, face images, embeddings, `data\` files or full logs in issues or pull requests. Redact usernames and paths first. Security problems go through the private route in [SECURITY.md](SECURITY.md).

## Children

Haze Unlock is not directed at children and collects no information from anyone.

## Changes and contact

If data handling changes, this file and [CHANGELOG.md](CHANGELOG.md) will say so. Questions: open an issue (without personal data) at <https://github.com/aryandas079/Haze_Unlock/issues>, or use the contact links on the maintainer's [GitHub profile](https://github.com/aryandas079).
