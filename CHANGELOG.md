# Changelog

All notable changes to Haze Unlock are documented here.

## 1.0.3

### Added
- Portable release packaging in `Desktop/package-release.ps1` (reads `<Version>` from `Desktop/HazeUnlock.csproj`, auto-discovers Windows SDK build tools, accepts `-CertThumbprint` / `HAZE_SIGN_CERT_THUMBPRINT` / `-SkipSign` / `-SkipPublish`).
- GitHub Actions CI workflow (`.github/workflows/ci.yml`) running `pytest tests`, Desktop Release build, `SetupTests`, and native Credential Provider x64 build on `windows-latest`.

### Changed
- **Start service on sign-in**: starts only the background face service via Task Scheduler (`RestartOnFailure` every 1 minute, up to 3 retries) without opening the desktop app in the taskbar after a restart.
- Non-blocking service startup: `service/face_service.py` opens its IPC pipe immediately while model loading and warm-up finish on a background thread; incoming verification requests wait up to 25 seconds for readiness.
- Faster face unlock: reduced camera stabilization wait (`500 ms` -> `150 ms`) and lowered default `TemporalConfig.min_frames` (`5` -> `4`) and `min_window_ms` (`450 ms` -> `300 ms`).
- Built-in speaker audio routing: `service/sound_config.py` routes unlock and failure chimes directly to the device's internal speakers via `winmm` `waveOut` instead of the current default audio output.
- Hardened `credential_provider/build.bat` to locate MSVC via `vswhere.exe` only and propagate build exit codes.
- Removed stale `FaceCredentialProvider.runtime.subsecond.*.dll` snapshot and dead `AppTask` helpers in `Desktop/AutoStart.cs`.

### Fixed
- Walk-away lock: a single face detection no longer restarts the countdown. A face has to be seen in two of the last three checks, so a stray detection in an empty or dim room cannot keep the PC unlocked. Keyboard or mouse use still restarts it. The watcher's startup line shows the configured check interval.
- Walk-away lock: the watcher now rests while Windows is locked. It used to miss the lock, keep using the camera on the lock screen (where the sign-in face check needs it) and lock again every 2 minutes.

## 2.0.0 (HazePAD), unreleased

Security and anti-spoofing upgrade. See [docs/AUDIT.md](docs/AUDIT.md) for what changed and why, and [docs/MIGRATION.md](docs/MIGRATION.md) before upgrading.

### Desktop workflow
- Routed the batch launchers and console registration options through the desktop app. Setup and removal require a choice in the app.
- Removed broad Python process termination from the launchers.
- Clarified the scope of active data removal and separate backups.

### Setup and dependencies
- Updated minimum versions of OpenCV, NumPy, pywin32, pywebview and ONNX Runtime.
- Fixed component preparation so a matching four-part OpenCV version skips installation.
- Corrected Git LFS tracking for the small YuNet detector.

### Added
- Settings: Open on startup toggle (Services). It starts the face service and a minimized app through two sign-in scheduled tasks, so face unlock is ready within seconds of a restart. Uninstall now removes the Windows integration, startup entry, saved face, PIN and settings. Start over installs missing components first, including Python 3.12 through winget when none is found.
- Lock screen: the sign-in provider moves the clock page to the PIN page 3 s after the lock appears and keeps scanning while locked. The camera rests while the display is off. It only types while Windows reports a locked session (never into UAC prompts), and stops after a saved PIN fails.
- HazePAD: quality gate, two passive MiniFASNet models (converted to ONNX and checked against PyTorch), graded screen and print cues, temporal liveness (parallax, blinks, planar and handheld-display detection, frame integrity), randomised challenges when uncertain, camera integrity checks, and an experimental illumination module that is off and not used for decisions.
- One fail-closed decision engine with explicit states, shared by Windows sign-in, Test face and the command-line test.
- Multi-frame SFace identity with curated templates (up to 40).
- Liveness-checked enrolment with measured pose and expression, and a Windows confirmation before replacing a profile or enrolling where a PIN is saved.
- Protocol v2 between the provider and the face service: nonce, SID, session id and expiry on every reply, server identity check by the provider, strict JSON parsing, streamed progress and challenge prompts.
- Retry limits with growing pauses; a normal Windows sign-in clears them.
- Camera manager with named leases and a newest-frame capture worker.
- Model manifest with SHA-256 checks before loading.
- Settings > Security and liveness in the desktop app.
- `tools/benchmark.py`, `tools/pad_trial.py`, `training/evaluate.py` (APCER, BPCER, FMR with Wilson intervals) and `training/calibrate.py`.
- Documentation: architecture, HazePAD, threat model, benchmarks, migration and recovery.

### Changed
- Profiles and saved credentials use current-user DPAPI with entropy, are bound to the user's SID, are stored as JSON and replaced atomically. 1.x files are migrated through a restricted loader.
- The provider no longer starts Python, types into credential dialogs only when an administrator allows it, refuses the change-password scenario, and says "Face verified" instead of "Welcome".
- `install.bat` stages the DLL in Program Files and no longer creates a SYSTEM boot task.
- The failure sound plays only when a face was seen and not accepted.
- Diagnostics and replies no longer contain similarity percentages or scores.

### Removed
- Single-frame approval, the landmark-free "biological skin" fallback, and decisions based on MediaPipe's inferred depth.

### Known limitations
- Rebuild the included provider DLL from source before testing Windows sign-in.
- No anti-spoofing error rates are claimed yet; they need physical testing.

## Documentation (unreleased)

- README redesign with screenshots and a quick start.
- Added PRIVACY.md, SUPPORT.md, an expanded CONTRIBUTING.md, CODEOWNERS, `.editorconfig` and an issue-template chooser.

## Earlier unreleased changes

- Added standard contribution, security, conduct, issue-template, and pull-request documentation.
- Added configurable walk-away auto-lock presets.
- Presence monitoring now samples every 5 seconds and releases the camera between samples so the privacy indicator turns off between checks.
- Ultra-fast camera detection (<0.5s) using native Windows Media Foundation (MSMF) and lock-screen pre-warming.
- 12,500+ dense 3D depth point cloud projection with wireframe Delaunay mesh lines for real-time anatomical curvature and planarity verification.
- High-precision anti-spoofing against mobile phones, tablets, photos, and video replays via screen bezel detection, 2D FFT subpixel moiré analysis, glass glare rejection, and biological hemoglobin subsurface scattering.
- Improved lock-screen face verification, animation feedback, and PIN-entry handling.

## Existing behavior

- Supports Windows 10/11 64-bit systems with a standard RGB camera.
- Stores enrolled credentials using Windows DPAPI.
- Integrates with the Windows lock screen through a native credential provider.
