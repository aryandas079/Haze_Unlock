# Haze Unlock 2.0 architecture

## Desktop lifecycle

The source launchers build the WinUI project and select a page. The app keeps one visible window. `SetupWorkflow` coordinates confirmation, `SetupComponents` prepares the environment and `Integration` stages or removes the provider through an elevated helper.

`AutoStart` manages two per-user logon tasks named **Haze Unlock Face Service** and **Haze Unlock App**. A fallback Run value named `HazeUnlockService` starts only the service. The project directory must stay available. See [removal](../README.md#removal) for cleanup boundaries.


Haze Unlock is a convenience sign-in for Windows. A face service, running as the signed-in user, decides whether the person in front of an ordinary RGB webcam is the enrolled user and is live. If so, the lock-screen credential provider types the user's saved PIN, and **Windows decides** whether the sign-in succeeds. The face decision never replaces Windows authentication, and every path that lacks evidence ends in "no".

## Components

```mermaid
flowchart LR
    subgraph LogonUI["LogonUI.exe (SYSTEM, secure desktop)"]
        CP["FaceCredentialProvider.dll<br/>FaceCredential.cpp + SecureIpc.cpp"]
        OV["FaceOverlay (status text only)"]
    end
    subgraph User["Signed-in user's session"]
        SVC["service/face_service.py<br/>FaceDaemon"]
        CAM["service/camera_manager.py"]
        RUN["engine/verification.py<br/>VerificationRun"]
        PIPE["engine/face_pipeline.py<br/>FramePipeline"]
        DEC["engine/decision_engine.py<br/>DecisionEngine"]
        STO["engine/storage.py<br/>DPAPI current-user"]
        APP["Desktop app (WinUI)<br/>Settings > Security and liveness"]
    end
    CP -- "protocol v2 over \\.\pipe\HazeUnlockPipe<br/>nonce + SID + TTL" --> SVC
    SVC --> CAM --> RUN --> PIPE --> DEC
    SVC --> STO
    APP -- "DIAGNOSTICS (no secrets, no scores)" --> SVC
    CP --> OV
```

| Part | Runs as | Job |
|---|---|---|
| `credential_provider/` | SYSTEM inside LogonUI | Asks for a verification, shows progress, types the PIN on the lock screen after a valid, bound, fresh `verified` reply. Never starts processes. |
| `service/face_service.py` | The user (desktop app startup entry) | Owns the camera and models, runs attempts, enforces retry limits, releases the saved secret only to SYSTEM for a locked session. |
| `service/secure_ipc.py`, `credential_provider/SecureIpc.cpp` | both | The v2 wire format and a strict JSON reader on the native side. |
| `service/authentication_session.py` | service | Per-attempt binding (nonce, SID, session id, issue tick, TTL) and the retry limiter. |
| `service/camera_manager.py` | service | One named lease at a time, newest-frame capture worker, exposure settling, disconnect detection, release when done. |
| `engine/verification.py` | service, desktop Test face, CLI test, trial recorder | One attempt from frames to a verdict. Every entry point uses this class, so the rules are the same everywhere. |
| `engine/face_pipeline.py` | same | Per frame: detection, landmarks, pose, quality, identity, passive PAD, screen cues. Any component error makes the frame unusable. |
| `engine/decision_engine.py` | same | The single state machine. Combines evidence and fails closed. |
| `engine/antispoof/` | same | The HazePAD layers (see [HAZEPAD.md](HAZEPAD.md)). |
| `engine/identity_engine.py` | same | L2-normalised SFace templates, top-k matching, multi-frame votes, template curation. |
| `engine/enrollment.py` | desktop app, `setup_face.py`, `enrollment/enroll.py` | Guided, liveness-gated enrolment and atomic save. |
| `engine/windows_auth.py` | desktop app | Windows Security confirmation (UserConsentVerifier) before replacing a profile. |
| `engine/model_registry.py` | everywhere | SHA-256 and size check of every model against `models/model_manifest.json` before loading. |
| `engine/storage.py` | service, desktop app | Encrypted profile and credentials in `data\`, bound to the user's SID. |

## One attempt, step by step

1. **LogonUI** loads the provider for `UNLOCK` (or `LOGON` with an existing session). It finds the user's SID for the active session and checks that the face service pipe exists.
2. The provider makes a 128-bit random nonce with `BCryptGenRandom` and opens the pipe with `SECURITY_IDENTIFICATION`. It checks that the server process runs as the expected user (or SYSTEM) with `GetNamedPipeServerProcessId`, then sends `{"v":2,"type":"verify","nonce":...,"sid":...,"scenario":"unlock"}`.
3. The **face service** impersonates the client and requires SYSTEM. It checks that the session is locked (`WTSSessionInfoEx`), that face unlock is not paused, that the profile exists and that the profile's SID is the requested SID.
4. It takes the camera lease and checks camera integrity. Then it creates a `VerificationRun` and feeds it fresh frames. Progress messages (`state`, `status`, optional challenge `prompt`) stream back to the provider, which shows them on the overlay.
5. The **decision engine** moves through the states below until it reaches a terminal state. It never approves from one frame, from one layer, or from a missing result.
6. The final reply carries the nonce, SID, a new server session id, `issued_tick` (`GetTickCount64`) and `ttl_ms` (at most 3000). The PIN is added only for `VERIFIED`.
7. The **provider** validates the reply strictly: protocol version, nonce, SID, freshness and that the status is `verified`. Only on the lock-screen desktop does it type the PIN. Then it zeroes its copy. The overlay says "Face verified". Windows shows whether the sign-in worked.
8. The service records the outcome. Rejected and inconclusive attempts count toward the retry limit. A Windows sign-in by any method (detected when the desktop switches from Winlogon to Default) clears the counters.

## Decision states

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> CAMERA_INITIALIZING: start
    CAMERA_INITIALIZING --> FACE_SEARCHING: camera ready
    CAMERA_INITIALIZING --> REJECTED: virtual camera
    FACE_SEARCHING --> QUALITY_CHECK: face found
    QUALITY_CHECK --> IDENTITY_VERIFYING: usable frame
    IDENTITY_VERIFYING --> LIVENESS_VERIFYING: identity match
    LIVENESS_VERIFYING --> VERIFIED: passive live + natural cue + no doubts
    LIVENESS_VERIFYING --> CHALLENGE_REQUIRED: doubt, or no natural cue after 1.5 s
    CHALLENGE_REQUIRED --> CHALLENGE_VERIFYING
    CHALLENGE_VERIFYING --> VERIFIED: action measured with parallax
    CHALLENGE_VERIFYING --> REJECTED: opposite action
    CHALLENGE_VERIFYING --> INCONCLUSIVE: expired twice
    IDENTITY_VERIFYING --> REJECTED: different person
    LIVENESS_VERIFYING --> REJECTED: spoof evidence
    FACE_SEARCHING --> TIMEOUT: no face
    LIVENESS_VERIFYING --> TIMEOUT: deadline
    QUALITY_CHECK --> ERROR: component failure
```

| State | Status text shown | Counts toward retry limit |
|---|---|---|
| IDLE | Ready | |
| CAMERA_INITIALIZING | Starting camera | |
| FACE_SEARCHING, QUALITY_CHECK | Scanning face, or a quality hint such as "Insufficient lighting", "Move a little closer", "Only one face should be visible" | |
| IDENTITY_VERIFYING | Verifying identity | |
| LIVENESS_VERIFYING | Checking liveness | |
| CHALLENGE_REQUIRED, CHALLENGE_VERIFYING | Additional verification required, plus the prompt | |
| VERIFIED | Face verified | |
| REJECTED | Verification unsuccessful, or Presentation attack suspected | yes |
| INCONCLUSIVE | Verification unsuccessful | yes |
| TIMEOUT | Verification unsuccessful | no |
| ERROR | Verification unsuccessful | no |

Service-level replies add: camera unavailable, too many attempts (with time to wait) and Windows sign-in required.

## Protocol v2

One UTF-8 JSON object per pipe message, at most 4096 bytes. `prompt` appears only while a challenge runs.

```text
request   {"v":2,"type":"verify","nonce":"<32-64 hex>","sid":"S-1-5-21-...","scenario":"unlock|logon|credui"}
progress  {"v":2,"type":"progress","nonce":...,"state":"CHALLENGE_REQUIRED","status":"Additional verification required","prompt":"Turn your head slightly to your left","low_light":false}
result    {"v":2,"type":"result","nonce":...,"sid":...,"session":"<hex>","issued_tick":123456789,"ttl_ms":2000,
           "status":"verified|failed|no_face|locked_out|error|wrong_user","state":...,"reason":...,"status_text":...}
```

`v2` also has `ping`, `status` and `diagnostics`, which any client the pipe DACL admits may call. They return no secrets and no scores.

The pre-2.0 text commands (`PING`, `STATUS`, `DIAGNOSTICS`, `SET_TIMEOUT`, `GET_TIMEOUT`, `STOP`, `RESTART`, and `VERIFY` for an old provider DLL) still work so the desktop app and an un-rebuilt DLL keep working. Legacy `VERIFY` requires SYSTEM, a locked session and `allow_legacy_provider`, and no longer returns a confidence value. Turn it off once the DLL is rebuilt (see [MIGRATION.md](MIGRATION.md)).

## Data on disk

| File | Content | Protection |
|---|---|---|
| `data\face_profile.enc` | Up to 40 SFace templates (128 floats each), labels, quality, enrolment report, user SID, schema and model versions | DPAPI current user plus entropy, DACL (owner, SYSTEM, Administrators), atomic replace |
| `data\credentials.enc` | Saved PIN or password, user SID | Same |
| `data\hazepad_config.json` | Optional overrides | Values outside each setting's safe range are ignored |
| `models\*` | Pinned by SHA-256 in `model_manifest.json` | Checked before every load |
| `C:\Users\Public\HazeUnlock.log` | Service and provider events, no scores or secrets | World-writable (residual risk) |

No photos or video frames are stored by sign-in, enrolment or Test face. The trial recorder (`tools/pad_trial.py`) stores outcomes and session medians only.

## Performance design

- Models load and warm up once when the service starts. A missing or changed model stops the engine (fail closed) instead of loading something else.
- The camera worker keeps only the newest frame, so analysis never works through a backlog.
- Landmarks, identity and passive PAD run only on frames that pass the quality gate.
- Identity matching is one matrix product over the templates.
- The 478-point mesh drawing is for display only and is not on the sign-in path.

Measured numbers are in [BENCHMARKS.md](BENCHMARKS.md).

## Native code

The provider is C++ built with MSVC (`credential_provider/build.bat`). The 2.0 IPC code (`SecureIpc.cpp`) is written so it compiles as C++17 and C++20, and it has a test harness (`tests/native/test_secure_ipc.cpp`) that builds with MinGW on Linux. Moving more of the pipeline to native code (§11 of the spec) is future work: the Python pipeline measures about 45 ms per frame on a 4-core cloud CPU, which is not the bottleneck compared with camera start-up and the evidence window.
