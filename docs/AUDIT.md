# Haze Unlock 2.0 audit

This audit covers `main` at commit `88cec4e` (after PR #5), before the HazePAD work. Line numbers refer to that commit. Each finding lists what was wrong, why it mattered and what 2.0 does instead.

Severity: **Critical** means an attacker could get a Windows sign-in or elevation without the user. **High** means a spoof or misuse was likely to succeed in practice. **Medium** means a weakness that needed other conditions. **Low** means robustness or honesty problems.

## What already worked and was kept

- YuNet detection and SFace embeddings through OpenCV DNN.
- The overlay animation, low-light boost on the lock screen, sounds, the walk-away guard and the desktop app.
- The pipe DACL was already limited to SYSTEM and the daemon owner, and `VERIFY` already required a SYSTEM client (`service/face_service.py:50-76`).
- The desktop app already staged the DLL in Program Files and started the daemon as the user.

## Findings

| # | Severity | Finding | Where (88cec4e) | 2.0 fix |
|---|---|---|---|---|
| 1 | High | **Single-frame approval.** A frame with cosine similarity at or above 0.40 that passed the liveness function unlocked immediately (`target_frames = 1`). One good photo frame was enough. | `service/face_service.py:450-455` | `DecisionEngine` needs at least 5 fresh frames over 450 ms, 3 identity matches, 3 passive frames and a natural cue or a passed challenge. |
| 2 | High | **Liveness approved without landmarks.** When MediaPipe found no landmarks, a skin-texture fallback returned "Live human verified". Missing evidence became a pass. | `engine/face_engine.py:723-730` | Missing landmarks or any failed component makes the frame unusable. `face_pipeline.py` records the error and the decision fails closed. |
| 3 | High | **MediaPipe z treated as measured depth.** MediaPipe's z is inferred from a 2D image by a model that has learned what faces look like, so a photo of a face gets a convincing "3D" mesh. The "12,500 depth points" and planarity test measured the model's prior, not the scene. | `engine/face_engine.py:323-416`, `:733-746` | No decision uses z. Geometry evidence comes from 2D landmark motion over time: homography residual (parallax) against planar fit. The dense mesh is drawn for display only. |
| 4 | High | **Unreachable planar check.** The motion-planarity test ran only when `not is_3d_convex`, but non-convex faces had already returned earlier, so it never ran. | `engine/face_engine.py:740-746`, `:788-803` | `temporal_pad.py` computes planar and non-rigid evidence on every fresh frame pair. Tests cover a moved flat photo. |
| 5 | Medium | **Hardcoded hand-tuned thresholds.** FFT, Laplacian and chrominance limits were fixed constants that rejected sharp real faces on good cameras and passed blurry screens. | `engine/face_engine.py:236-320`, `:600-700` | Every threshold lives in `engine/hazepad_config.py` with a floor and ceiling. User overrides can only move within the safe range. Classical cues are graded supporting evidence and can never approve. |
| 6 | Medium | **Uncalibrated percentages.** `confidence = similarity * 100` and a weighted "optical score" were shown as if they were probabilities. | `service/face_service.py:462`, `engine/face_engine.py:820-851` | No percentages anywhere. Replies carry state and status text only. Scores stay inside the service and are not in diagnostics. |
| 7 | Medium | **Different rules in enrolment, test and sign-in.** Each path called the engine in its own way, so a face could pass Test face and fail at sign-in, or the other way round. | `setup_face.py`, `engine/test_live.py`, `service/face_service.py` | One `FramePipeline` and one `VerificationRun` are shared by sign-in, Test face and the CLI test. Enrolment uses the same pipeline plus its own liveness gate. |
| 8 | Medium | **Camera races.** The camera was released on a background thread while the next request could open it, and the presence monitor competed with verification. | `service/face_service.py:270-345` | `service/camera_manager.py` grants one named lease at a time. Async release keeps the lease until the device is closed. |
| 9 | High | **Pickle deserialisation.** Profile and credential files were unpickled. Anyone who can write the file can run code in the daemon. | `engine/storage.py:3`, `:79`, `:129` | JSON inside DPAPI. v1 files go through a restricted unpickler that accepts only plain containers and numpy arrays, then are rewritten as v2. |
| 10 | High | **Machine-scope DPAPI.** `CRYPTPROTECT_LOCAL_MACHINE` lets any process on the machine, under any account, decrypt the saved PIN. | `engine/storage.py:11-32`, `:87-107` | Current-user DPAPI with application entropy, a stored SID that is checked on load, an explicit DACL and atomic replace. |
| 11 | High | **Unbound replies and a naive parser.** The provider searched the reply for substrings (`ExtractJsonString`) and accepted any `"status": "verified"` from whatever owned the pipe. Replies were not tied to a request, user, session or time. | `credential_provider/FaceCredential.cpp:597-640`, `:1030-1050` | Protocol v2: random nonce, user SID, server session id, `GetTickCount64` issue time and a TTL of at most 3 s. A strict JSON reader rejects duplicates, bad escapes, trailing data and oversize messages. The provider checks the server process's token before trusting it. |
| 12 | Critical | **PIN typed into any "Windows Security" dialog.** After a face match the provider typed the saved PIN into any window titled "Windows Security", including User Account Control. Malware could trigger an elevation prompt and have it approved by the user's face alone. `CHANGE_PASSWORD` was also accepted. | `credential_provider/FaceCredential.cpp:721-790`, `:955-965`; `FaceCredentialProvider.cpp:106` | Credential dialogs are off. Turning them on needs both `HKLM\SOFTWARE\HazeUnlock\AllowCredentialDialogs=1` (administrator) and `allow_credential_dialogs` in the config. `CHANGE_PASSWORD` is refused. The daemon releases a secret only to SYSTEM and only for a locked session. |
| 13 | Critical | **SYSTEM launches Python from a user-writable folder.** `EnsureDaemonRunning` started `.venv\Scripts\pythonw.exe` from the DLL's directory as SYSTEM. If the project folder was user-writable, any user could replace the interpreter or script and get SYSTEM. | `credential_provider/FaceCredential.cpp:870-935` | Removed. The provider never starts processes. The daemon runs as the user from the desktop app's startup entry. |
| 14 | Critical | **install.bat ran the daemon as SYSTEM from the project folder** (`schtasks /sc onstart /ru SYSTEM`) and registered the DLL in place with `regsvr32`. Same privilege escalation as #13. | `install.bat:144-160` | install.bat stages the DLL to `%ProgramFiles%\Haze Unlock Sign-in\<SHA-256>\`, registers it under `HKLM\SOFTWARE\Classes` only, removes the SYSTEM task and starts the daemon as the user. |
| 15 | Medium | **No retry limit.** The lock screen polled forever, so an attacker could try many photos or videos. | `credential_provider/FaceCredential.cpp:946-1130` | `RetryLimiter`: 5 counted failures pause face unlock with doubling waits (30 s up to 15 min). After 3 pauses only a normal Windows sign-in turns it back on. |
| 16 | Low | **"Welcome" before Windows agreed.** The overlay said "Welcome, user" as soon as the face matched, before Windows accepted the PIN. | `credential_provider/FaceOverlay.cpp:378` | The overlay says "Face verified". Windows shows its own result. |
| 17 | Low | **A failure sound on every polling round,** so an empty room beeped. | `service/face_service.py` | Only counted failures (a face was seen and not accepted) play the failure sound. No-face rounds are silent and not counted. |
| 18 | Low | **World-writable log.** `C:\Users\Public\HazeUnlock.log` can be read and written by every local user. | `service/face_service.py`, `FaceCredential.cpp` | Kept for compatibility. It no longer contains scores, PINs or user names in verification lines. Listed as a residual risk. |

## Plan that was followed

1. Models first: convert MiniFASNetV2 and V1-SE to ONNX, check equivalence with PyTorch, pin every model by SHA-256 in `models/model_manifest.json`.
2. One per-frame pipeline and one decision engine, with every layer able to say "not enough evidence".
3. Storage and IPC: remove pickle and machine-scope DPAPI, add binding to the protocol, harden the provider.
4. Enrolment with liveness and a Windows confirmation before replacing a profile.
5. Install and uninstall scripts.
6. Tests for each layer, native tests for the C++ protocol code, and a benchmark.
7. Documentation, including what is not solved.
