# Threat model

Haze Unlock is a **convenience** sign-in. It is not Windows Hello, it is not certified biometric hardware, and Windows does not treat it as a biometric credential. A face match only lets the credential provider type a saved PIN on the lock screen; Windows still checks the PIN.

## What is protected

| Asset | Where | Why it matters |
|---|---|---|
| The saved PIN or password | `data\credentials.enc` | It signs in to Windows. Anyone with it does not need Haze Unlock. |
| Face templates | `data\face_profile.enc` | Biometric data about the user. Cannot be changed if leaked. |
| The decision to type the PIN | face service and provider | A false "verified" signs someone in. |
| Elevation prompts | Windows CredUI | Typing a secret into UAC would approve admin actions. |

## Who we consider

| Attacker | Capability | In scope |
|---|---|---|
| **Physical, opportunistic** | Has the locked laptop and a photo, a phone video, a printed face, a cut-out or a screen showing the user. | Yes, main target of HazePAD. |
| **Physical, prepared** | Has a high-quality replay on a good display, a 3D-printed or silicone mask, or a deepfake shown on a screen. | Partly. Some will be stopped; none can be ruled out with RGB alone. |
| **Another local user** | A different Windows account on the same PC. | Yes. Cannot read the profile or PIN (current-user DPAPI, DACL), cannot use the pipe (DACL), cannot get a sign-in reply (SYSTEM only). |
| **Malware running as the user** | Code in the user's own session. | Partly. See residual risks. |
| **Malware with admin or SYSTEM, a malicious driver, or a hardware video injector** | Controls Windows or the camera path. | No. Such an attacker already owns the machine. |
| **Remote network attacker** | | The pipe rejects remote clients. Nothing listens on the network. |

## Attacks and mitigations

| Attack | Mitigation | Remaining risk |
|---|---|---|
| Printed photo, photo on a phone or tablet | Passive AI (two models), screen cues, planar-motion test, handheld-display coupling, challenge with parallax | Measure with the protocol in BENCHMARKS.md. |
| Recorded video or GIF replay | Passive AI, screen cues, randomised challenge drawn after the attempt starts; frozen or looping frames fail frame integrity | A live operator responding to challenges with a good display may pass in some conditions. |
| Cut-out photo with real eyes, partial masks | Passive AI (wider 4.0x crop sees edges), non-rigid motion requirement | Moderate. |
| 3D mask | Passive AI where texture gives it away | High-quality masks may pass. RGB has no depth. |
| Deepfake or AI-generated face on a screen | Treated as a screen replay | Same as video replay. |
| Virtual camera (OBS, ManyCam...) | Camera integrity refuses known virtual cameras and software devices without a hardware path | A virtual camera with a convincing hardware-looking name and path needs a challenge, not a refusal. |
| Video injection through a driver or HDMI-to-USB capture device | Frame integrity catches some replays | Out of scope. Not claimed. |
| Many attempts | Retry limit: 5 counted failures pause, waits double from 30 s to 15 min, 3 pauses need a normal Windows sign-in | An attacker gets a bounded number of tries per Windows sign-in. |
| Look-alike or twin | SFace multi-frame matching | Not prevented. |
| Replay of an old "verified" reply | Random nonce, SID, session id, issue tick, TTL at most 3 s | None known. |
| Fake face service (pipe squatting) | Provider checks the server process's token user is the expected user or SYSTEM before reading a reply; `FILE_FLAG_FIRST_PIPE_INSTANCE` | A process running **as the user** can still own the pipe if the real service is not running. It cannot know the PIN, so it can only make the provider type a wrong value, and repeated wrong PINs can trigger Windows' own PIN lockout. |
| Unauthorised client asking for the PIN | Pipe DACL (SYSTEM and owner), impersonation check requires SYSTEM for verify, session must be locked | |
| PIN typed into UAC or another credential dialog | Off by default. Needs an administrator registry value and a config flag. CHANGE_PASSWORD scenario refused. | If an administrator turns it on, a face match can approve elevation. Not recommended. |
| Stealing templates or the PIN from disk | Current-user DPAPI with entropy, SID check, DACL, no pickle | Code running as the user can call DPAPI too. |
| Tampered models | SHA-256 and size check against the manifest before load; any mismatch stops the engine | An attacker who can rewrite the manifest and models together (write access to the install folder) can change the engine. Protect the folder. |
| Tampered config | Overrides outside each setting's safe range are ignored | Within the range, a user-writable config can still move thresholds a little. |
| Privilege escalation through the provider | The provider never starts processes; install.bat no longer creates a SYSTEM task; the DLL is staged in Program Files under a hash-named folder | |

## Residual risks, stated plainly

1. **Same-user malware.** Code running as the user can decrypt the saved PIN with DPAPI, read the profile, replace files in a user-writable project folder, stop the face service, or trigger the Windows Security prompt that guards re-enrolment and wait for the user to approve it. Haze Unlock cannot defend against code that runs as the user. Windows Hello's own PIN protection (TPM) is stronger than a saved PIN copy.
2. **The saved PIN is a reusable secret.** That is how this design works: the provider types it. Prefer a Windows Hello PIN (device-bound) over an account password.
3. **The re-enrolment gate can be bypassed by same-user code.** It uses UserConsentVerifier, which proves the user approved a prompt, not that the request came from the desktop app.
4. **The log file** `C:\Users\Public\HazeUnlock.log` is world-writable and world-readable. 2.0 keeps scores, secrets and user names out of verification lines, but other users can read event times and can fill or edit the file.
5. **The legacy provider path.** Until the DLL is rebuilt, an old provider uses the unauthenticated `VERIFY` command. It is limited to SYSTEM and a locked session, but its replies are not bound to a nonce or SID. Rebuild and set `allow_legacy_provider` to `false`.
6. This document describes the source code. Rebuild `FaceCredentialProvider.dll` with `credential_provider\build.bat` before testing. The included binary has not been verified against this source.
7. **RGB-only PAD has limits.** See the end of [HAZEPAD.md](HAZEPAD.md).

## Testing rules

- Test the credential provider only in a **disposable Windows virtual machine** first. A broken provider can lock you out of sign-in. Keep another way to sign in (PIN, password, or a second admin account) before registering it anywhere.
- Automated tests prove the logic does what it says. They do not prove spoof resistance. Only physical trials can measure that.

## Lock-screen automation (residual risks)

- The sign-in provider lifts the clock page to the PIN page 3 s after the lock appears and keeps scanning while the session is locked. It only sends keys or types the saved PIN while Windows reports the session as locked, because the Winlogon desktop also hosts UAC prompts.
- Residual risk: if another account's PIN box has focus (the "Other user" tile), the saved PIN could be typed into that box. This predates 2.0 and the wider scan window makes it more likely. A wrong entry counts toward Windows' own PIN lockout.
- Unclear face checks (for example in dim light) count toward the retry limit, so continuous scanning can reach the lockout sooner. After the lockouts, a Windows sign-in is required.
- Lock-screen behaviour has not been tested on a real device or a disposable VM yet.
