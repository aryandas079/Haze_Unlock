<div align="center">

<img src="Desktop/Assets/HazeUnlock.png" alt="Haze Unlock logo" width="120">

# Haze Unlock

**Face unlock for Windows sign-in on any ordinary camera. Offline, fail-closed, open source.**

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011%20(64--bit)-0078D6?logo=windows)](https://microsoft.com)
[![Language](https://img.shields.io/badge/Language-C%2B%2B17%20%7C%20Python%203.12-00599C?logo=c%2B%2B)](https://python.org)
[![Computer Vision](https://img.shields.io/badge/CV-YuNet%20%7C%20SFace%20%7C%20MiniFASNet-5C3EE8?logo=opencv)](https://opencv.org)
[![Anti-spoofing](https://img.shields.io/badge/Anti--spoofing-HazePAD%202.0-8A2BE2)](docs/HAZEPAD.md)
[![Security](https://img.shields.io/badge/Security-Fails%20closed%20%C2%B7%20DPAPI%20per%20user-success)](docs/THREAT_MODEL.md)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)

[Quick start](#quick-start) · [Screenshots](#screenshots) · [How it works](#how-it-works) · [Privacy](PRIVACY.md) · [Docs](#documentation) · [Contributing](CONTRIBUTING.md)

</div>

> **Sign-in and security.** Haze Unlock is not certified biometric hardware. After a face match it types your saved PIN and Windows decides whether to sign you in. Keep your PIN or password available, and test new builds in a disposable virtual machine first.

**Haze Unlock** adds camera based face verification to Windows sign-in using a standard RGB laptop or USB webcam. Recognition and anti-spoofing run fully offline. Version 2.0 adds **HazePAD**, a layered presentation attack detection engine, and one decision engine that says no whenever evidence is missing or unclear.

It integrates with Windows sign-in through a native 64-bit C++ Credential Provider. The provider draws an animated eye near the top of the screen, shows what the face check is doing ("Scanning face", "Checking liveness", "Face verified"), and enters the saved PIN on the lock screen after a verified, fresh reply from the face service. Overlay visibility on the native clock page varies with Windows' secure desktop; the PIN page is the fallback.

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/home.png" alt="Home: sign-in status checks"><br><sub><b>Home.</b> One glance at profile, credential, service, provider and walk-away guard.</sub></td>
    <td width="50%"><img src="docs/screenshots/setup.png" alt="Face setup"><br><sub><b>Setup.</b> Seven guided steps, saved PIN and provider install.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/settings.png" alt="Settings"><br><sub><b>Settings.</b> Auto-lock, sounds, low-light help and accent colour. Changes save automatically.</sub></td>
    <td><img src="docs/screenshots/security.png" alt="Security and liveness panel"><br><sub><b>Security and liveness.</b> Model checks, profile, attempts and recent results, with no scores shown.</sub></td>
  </tr>
</table>

### The Haze animation

<p align="center"><img src="docs/hello_animation.gif" alt="Haze Unlock face animation: a scanning arc spins into a smiling face that winks and says hello" width="360"></p>

The lock-screen overlay is drawn by the native provider (an animated eye plus status such as "Scanning face" and "Face verified"). Windows may show it on the PIN page instead of the clock page.

---

## Quick start

For the desktop build, use Windows 10 or 11 x64, a webcam, Python 3.12, Git LFS, the .NET 10 SDK and Visual Studio with the x64 C++ tools. Use a disposable Windows VM for the first sign-in test.

```powershell
git clone https://github.com/aryandas079/Haze_Unlock.git
cd Haze_Unlock
git lfs pull
.\install.bat
```

1. Open **Setup** and choose **Prepare components**. Select your webcam under **Camera**.
2. Choose **Start setup**, complete the seven prompts and save your existing Windows PIN.
3. Run **Camera → Test face** before enabling Windows integration. Use **Install** in Setup when ready and approve the administrator prompt.
4. Keep another sign-in method available. See [recovery instructions](docs/MIGRATION.md#recovery) for removal and troubleshooting.

Full steps are in [Set up Haze in the desktop app](#set-up-haze-in-the-desktop-app) below. Upgrading from 1.x? Read [docs/MIGRATION.md](docs/MIGRATION.md) first.

---

## How it works

Face detection, 478 landmarks, identity matching and anti-spoofing all run locally. One decision engine combines the evidence and says no whenever it is missing or unclear. Only after a verified, fresh, nonce-bound reply does the lock-screen provider type your saved PIN. The flow diagram is under [Security & Privacy Architecture](#security--privacy-architecture), with details in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Built With

The project combines low-level Windows operating system internals with modern deep learning and computer vision:

### Core Technologies and Frameworks
| Layer | Technologies Used | Description |
| :--- | :--- | :--- |
| **Biometric AI and Vision** | **OpenCV DNN**, **YuNet (2023mar)**, **SFace (2021dec)**, **MediaPipe Face Landmarker** | Face detection, 478 landmarks with blendshapes, and 128-dimensional identity templates matched over several frames. |
| **Anti-spoofing (HazePAD)** | **MiniFASNetV2 + MiniFASNetV1-SE (ONNX Runtime)**, temporal landmark analysis, randomised challenges | Two passive AI models, classical screen and print cues as supporting evidence, parallax and blink analysis over time, a challenge only when uncertain, and camera integrity checks. See [docs/HAZEPAD.md](docs/HAZEPAD.md). |
| **Lock Screen Integration** | **C++17**, **Windows Credential Provider SDK** (`ICredentialProviderCredential3`) | Native 64-bit DLL loaded directly by `LogonUI.exe` on the secure `Winlogon` desktop. |
| **Visual Animation and HUD** | **Win32 Layered Windows**, **GDI+**, `BITMAPV5HEADER` | Transparent overlay in the lock-screen clock area, featuring gaze tracking, a 900-degree spin, wink, bold Segoe UI status text and challenge prompts, and drop shadows. |
| **Audio Feedback Engine** | **Win32 WaveOut**, **Direct Audio Routing**, `sound_config.py` | Plays selectable feedback chimes (Windows Hello chime, Windows Unlock, Chimes, Ding, Tada, or custom WAV) through system speakers with a silent option. |
| **Biometric and Credential Vault**| **Windows DPAPI** (current user, with entropy) | Templates and the saved PIN are bound to your account and SID, stored as JSON (no pickle) with a restrictive ACL. Not a hardware-backed credential. |
| **Inter-Process Communication** | **Win32 Named Pipes** (`\\.\pipe\HazeUnlockPipe`), protocol v2 | Both ends authenticate each other; every reply is bound to a random nonce, your SID, a session id and a 3-second expiry. |
| **Automated Unlock Engine** | **Win32 `SendInput`** (`KEYEVENTF_UNICODE`) | Attempts to enter the saved Windows sign-in PIN into the active sign-in field after face verification. Windows remains responsible for authenticating it. |
| **Presence & User Activity** | **Win32 `GetLastInputInfo`**, **DirectShow camera polling** | Automatically locks the workstation on prolonged face absence while preventing premature lockouts during active typing and mouse movement. |
| **Tooling and Compilers** | **MSVC x64** (`cl.exe`, `link.exe`), **Python 3.12 Virtual Environment** | Visual Studio 2022/2026 C++ toolchain and Windows SDK (`user32`, `gdiplus`, `credui`, `secur32`, `wtsapi32`, `winmm`). |

---

## Key Features

- **HazePAD anti-spoofing**: seven layers (quality, two passive AI models, screen and print cues, temporal liveness, randomised challenge, experimental illumination that is off, and camera integrity), combined by one decision engine. Missing evidence is never a pass. Details: [docs/HAZEPAD.md](docs/HAZEPAD.md).
- **Multi-frame identity**: at least three matching frames on one continuous face track, with up to 40 curated templates per profile. No similarity is ever shown as a percentage.
- **Challenge only when needed**: a short head turn, smile or double blink is asked for only when the evidence is uncertain. Actions can be limited for accessibility, and your normal Windows sign-in remains available.
- **Liveness-checked enrolment**: seven guided steps with measured pose and expression, passive and temporal liveness, and outlier removal. Replacing a profile asks Windows to confirm you first, and a failed setup keeps the old profile.
- **Retry limits**: after 5 unsuccessful attempts face unlock pauses, with longer pauses each time. After repeated pauses a normal Windows sign-in turns it back on.
- **Lock screen only by default**: the saved PIN is never typed into User Account Control or other Windows Security prompts unless an administrator turns that on.
- **Security and liveness panel**: Settings shows model checks, camera integrity, profile state, attempts and recent results, with no scores or thresholds.
- **Desktop setup**: `install.bat` builds and opens the app. Prepare components in Face setup to create the Python environment and install missing dependencies. Windows integration requires a separate confirmation.
- **Standard RGB Camera Support**: Works on 720p/1080p laptop webcams and USB cameras without infrared. Known virtual cameras are refused.
- **Native Animation**: Animated eye and status feedback near the top of the sign-in screen. Windows may show it on the PIN page instead of the clock page.
- **Low-Light Lock Screen Illumination**: Displays a bold "Low lighting detected" subtitle and temporarily boosts display brightness to 100% *only* on the lock screen when ambient light is low, restoring your original brightness after verification without affecting desktop or video playback.
- **Selectable Unlock Sound**: Choose between the default Windows Hello chime, Windows Unlock, Windows Notify, classic chimes, custom WAV files, or silent mode. Unlock and failure sounds route directly to the built-in device speakers via `winmm` `waveOut` rather than the active default output (e.g., Bluetooth headphones). The failure sound plays only when a face was seen and not accepted.
- **Native Windows Spotlight Preserved**: Leaves Windows Spotlight, lock-screen wallpapers, and widgets untouched.
- **Camera ownership**: the service coordinates camera access, uses recent frames, and releases the camera after an attempt.
- **Immediate Activity-Aware Walk-Away Auto-Lock**: Tracks continuous wall-clock absence time and locks the workstation once the configured timeout elapses. Active typing or mouse input resets the timer to reduce premature locks during activity.
- **Desktop startup** runs the face service as you after Windows sign-in. The first sign-in after a restart uses your PIN.
- **Measurement tools**: `tools/benchmark.py` for speed, `tools/pad_trial.py` to record physical tests, `training/evaluate.py` for error rates with confidence intervals and `training/calibrate.py` to tighten thresholds from your own data.

---

## Set up Haze in the desktop app

Use a writable checkout on Windows 10 or 11 x64, with Git LFS, the .NET 10 SDK and a webcam. Python 3.12 is used by the face service. Building the native provider requires MSVC x64 tools and the Windows SDK. Keep the checkout in place because startup tasks refer to its paths.

1. Open **Face setup** and choose **Prepare components**. The app checks its Python environment and dependencies. It can try installing Python 3.12 through WinGet if necessary. Downloads require an internet connection.
2. Select your camera and choose **Start setup**. Follow the seven prompts for looking straight, turning left and right, tilting up and down, smiling and relaxing your expression. A failed or interrupted enrollment is intended to keep the earlier profile.
3. Choose **Save PIN** and enter your current Windows PIN twice. Haze saves an encrypted copy for sign-in. Matching entries and format checks do not confirm that Windows accepts the PIN. Use Windows settings to change the actual PIN.
4. Choose **Install** and approve the administrator prompt. Haze stages the provider under `%ProgramFiles%\Haze Unlock Sign-in\<hash>`, registers it and starts the face service. Check the camera through **Camera -> Test face**, then test the lock screen with a working PIN available.

After a restart, sign in to Windows first. The face service runs in the user's session and supports subsequent lock-screen attempts.

### Starting again

**Face setup -> Set up from the beginning** prepares missing components, removes the previous Windows integration and clears the active face profile and saved credential after confirmation. It then returns to guided setup. Your Windows PIN and separate backups remain. Review [Privacy](PRIVACY.md) for data locations.

### Provider and startup controls

**Settings -> Advanced** offers **Register** and **Deregister** for the provider. Deregister keeps the saved profile, PIN copy and services. **Install** also configures startup. **Start service on sign-in** runs only the background face service at sign-in without opening the app window in the taskbar (with automatic restart-on-failure). If Task Scheduler is unavailable, the app can fall back to a per-user Run entry for the service.

---

## Installation and testing

Clone the repository, retrieve its Git LFS files and open the setup page from a regular PowerShell session.

```powershell
git clone https://github.com/aryandas079/Haze_Unlock.git
cd Haze_Unlock
git lfs pull
.\install.bat
```

`first_time_setup.bat` opens the same setup workflow. The launchers build the desktop app and require the .NET SDK. Neither script performs unattended setup. For changes to the provider source, follow the [provider build instructions](docs/MIGRATION.md#build-the-provider) before installing it.

Press <kbd>Win</kbd> + <kbd>L</kbd> to test a locked session. Camera testing and successful enrollment alone do not prove that Windows sign-in works. Test provider changes on a disposable Windows system first.

---

## Removal

Run `uninstall.bat` to open Settings, then select **Advanced -> Installation -> Uninstall** and confirm. The app attempts to remove the provider registration and staged files, startup entries, the active profile and saved credential, settings, project Python environment and diagnostic log. Windows may require a restart if a provider file is still in use.

The desktop executable, source checkout, system Python and separate backups remain. Your Windows PIN remains available. See [recovery](docs/MIGRATION.md#recovery) and [privacy](PRIVACY.md) for further details.

---

## Interactive Management Console

For manual testing, individual component diagnostics, or fine-tuning, run the interactive manager:

```powershell
.\.venv\Scripts\python.exe manage.py
```

```text
 1. Enroll a face                 7. Deregister in Settings
 2. Save a Windows PIN for Haze   8. Open Face setup
 3. Test live recognition         9. Open Uninstall in Settings
 4. Run the face service         10. Preview the animation
 5. Run the presence guard       11. Set auto-lock timeout
 6. Register in Settings          0. Exit
```

---

## Security & Privacy Architecture

```mermaid
flowchart TD
    A["Lock Screen (LogonUI.exe, SYSTEM)"] -->|Loads DLL from Program Files| B["FaceCredentialProvider.dll"]
    B -->|Checks server identity, sends nonce + SID| D["Face service (runs as you)"]
    D -->|Locked session? Not paused? Profile for this SID?| E["Camera lease"]
    E -->|Fresh frames| F["FramePipeline: quality, landmarks, SFace, MiniFASNet x2, screen cues"]
    F --> G["Decision engine: multi-frame identity + passive + temporal (+ challenge if unsure)"]
    G -- "REJECTED / INCONCLUSIVE / TIMEOUT / ERROR" --> H["Status shown; Windows sign-in stays available"]
    G -- VERIFIED --> J["Decrypt PIN (DPAPI, your account)"]
    J -->|Reply bound to nonce, SID, session, 3 s expiry| B
    B -->|Valid and fresh, lock screen only| K["Types PIN, shows 'Face verified'"]
    K -->|Windows checks the PIN| L["Windows decides"]
```

1. **Local processing**: detection, landmarks, identity, anti-spoofing and decisions run offline. Preparing components can download Python packages. The model registry checks the models listed in `models/model_manifest.json` before loading them.
2. **Local Credential Storage**: Profiles and saved credentials use current-user Windows DPAPI with application entropy, are bound to your SID, and are replaced atomically. No face photos are stored. The saved PIN is still a reusable sign-in secret, and this project does not provide the same security guarantees as certified Windows Hello face hardware.
3. **Hardware Privacy Indicator**: Presence monitoring opens the camera for samples and releases it between checks. The interval is configurable, and the physical camera LED depends on the device. Verification also opens the camera as needed.
4. **Input-Gated Auto-Lock**: Hardware input signals (`GetLastInputInfo`) check whether the keyboard or mouse was used recently, helping reduce unwanted locking while you work.

---

## Limitations and measured performance

- **No accuracy guarantee.** No anti-spoofing error rate is claimed yet, because none has been measured with physical attacks. Measure on your own camera with [docs/BENCHMARKS.md](docs/BENCHMARKS.md).
- **RGB-only limits.** High-quality masks, skilled video replays and video injected through a compromised driver or capture device may pass. See [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).
- **Same-user malware** can read what you can read, including the saved PIN copy.
- **Always rebuild after modifying provider source.** Rebuild `FaceCredentialProvider.dll` with `credential_provider\build.bat` after changing C++ files and test on a disposable VM first.
- **Measured speed** (4-core cloud CPU, not a laptop): about 44 ms per analysed frame (P95 49 ms), models load in about 0.4 s. The earliest possible decision is about 0.5 s after the first usable frame; a challenge adds 2 to 5 s. Real unlock times on Windows have not been measured yet.

---

## Contributing

Contributions are welcome, especially stronger RGB anti-spoofing against high-resolution phone-screen replays. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md). Include physical test results recorded with `tools/pad_trial.py` where you can. Need help? See [SUPPORT.md](SUPPORT.md). Security issues go through [SECURITY.md](SECURITY.md).

---

## Directory Structure

```
Haze Unlock/
├── assets/                      # Icons and audio
├── credential_provider/         # Native 64-bit C++ Windows Credential Provider
│   ├── build.bat                # MSVC build script (links bcrypt.lib)
│   ├── FaceCredential.cpp/.h    # Verification request, overlay states, lock-screen PIN entry
│   ├── FaceCredentialProvider.cpp # Scenario filter (LOGON, UNLOCK; CREDUI only when allowed)
│   ├── SecureIpc.cpp/.h         # Nonce, server check, strict JSON reader, reply validation
│   ├── FaceOverlay.cpp/.h       # Animation, status text and challenge prompts
│   └── FaceCredentialProvider.dll # Rebuild and verify against the source before testing
├── Desktop/                     # WinUI desktop app (Settings > Security and liveness in SecurityPanel.cs)
├── docs/                        # AUDIT, ARCHITECTURE, HAZEPAD, THREAT_MODEL, BENCHMARKS, MIGRATION, screenshots/
├── engine/
│   ├── antispoof/               # HazePAD layers: passive_pad, screen_analysis, temporal_pad,
│   │                            #   challenge, camera_integrity, illumination (experimental, off)
│   ├── decision_engine.py       # The single fail-closed state machine
│   ├── verification.py          # One attempt; shared by sign-in, Test face and the CLI test
│   ├── face_pipeline.py         # Per-frame analysis
│   ├── identity_engine.py       # SFace templates and multi-frame matching
│   ├── quality_assessment.py    # Quality gate and head pose
│   ├── enrollment.py            # Liveness-checked enrolment
│   ├── windows_auth.py          # Windows confirmation before replacing a profile
│   ├── hazepad_config.py        # All thresholds, each with safe bounds
│   ├── model_registry.py        # Model checksum verification
│   ├── face_engine.py           # Model loading (YuNet, SFace, MediaPipe, MiniFASNet)
│   ├── storage.py               # DPAPI profile and credential storage
│   └── test_live.py             # Command-line live test
├── models/                      # Pinned models and model_manifest.json
├── service/
│   ├── face_service.py          # Face service: pipe server, verification, retry limits
│   ├── secure_ipc.py            # Protocol v2
│   ├── authentication_session.py # Reply binding and retry limiter
│   ├── camera_manager.py        # Camera leases and capture worker
│   └── brightness.py, presence_service.py, presence_config.py, sound_config.py, session_guard.py
├── tests/                       # Python tests, native protocol tests, reference images
├── tools/                       # benchmark.py, pad_trial.py
├── training/                    # export_onnx.py, evaluate.py, calibrate.py
├── first_time_setup.bat, install.bat, uninstall.bat, manage.py
├── save_pin.py, save_password.py, setup_face.py
└── requirements.txt
```

## Documentation

| Document | What it covers |
|---|---|
| [docs/AUDIT.md](docs/AUDIT.md) | What was wrong in 1.x and how 2.0 fixes it |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, the sign-in flow, states, protocol, data on disk |
| [docs/HAZEPAD.md](docs/HAZEPAD.md) | Each anti-spoofing layer and how evidence is combined |
| [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) | Attackers, mitigations and residual risks |
| [docs/BENCHMARKS.md](docs/BENCHMARKS.md) | Measured speed and the physical test protocol |
| [docs/MIGRATION.md](docs/MIGRATION.md) | Upgrading from 1.x, and recovery |
| [PRIVACY.md](PRIVACY.md) | What data is handled, where it lives, and what never leaves your PC |
| [SECURITY.md](SECURITY.md) | Reporting vulnerabilities, security model in short |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Dev setup, rules and the pull request process |
| [SUPPORT.md](SUPPORT.md) | Where to get help and what to include in an issue |
| [CHANGELOG.md](CHANGELOG.md) | What changed in each version |

---

## Diagnostic Logging & Troubleshooting

### Real-Time Logs
Credential Provider and face service events are logged to the file below. It contains no scores, PINs or face data, but every local user can read it:
```
C:\Users\Public\HazeUnlock.log
```
To view live logs in PowerShell:
```powershell
Get-Content -Path "C:\Users\Public\HazeUnlock.log" -Wait -Tail 30
```

---

## Author

**Aryan Das**
- GitHub: [@aryandas079](https://github.com/aryandas079) (https://github.com/aryandas079)
- LinkedIn: [@iam-aryandas](https://linkedin.com/in/iam-aryandas) (https://linkedin.com/in/iam-aryandas)

---

## License and privacy

Licensed under the Apache License, Version 2.0: see [LICENSE](LICENSE). Data handling is described in [PRIVACY.md](PRIVACY.md).
