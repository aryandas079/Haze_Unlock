# Upgrading to 2.0, and recovery

Read this before installing 2.0 on a machine that runs Haze Unlock 1.x. Test on a **disposable Windows virtual machine first**, and keep a working PIN or password for every account you care about.

## Before you start

1. Make sure you can sign in to Windows without Haze Unlock (PIN or password).
2. Close the desktop app and stop the face service (Settings, Services, or `uninstall.bat` step 1).
3. Optional: copy the `data\` folder somewhere safe. It holds your encrypted profile and saved PIN.

## Step 1: rebuild the sign-in provider

The repository contains the provider source for 2.0, but the committed `credential_provider\FaceCredentialProvider.dll` is still the **1.x build**. Rebuild it from a "x64 Native Tools Command Prompt for VS":

```cmd
cd credential_provider
build.bat
```

The build now compiles `SecureIpc.cpp` and links `bcrypt.lib`. If you have local edits to `FaceCredential.cpp` (for example your own JSON parsing changes), note that 2.0 replaces `ExtractJsonString` with the strict reader in `SecureIpc.cpp`. Merge by keeping the 2.0 version.

## Step 2: install

Recommended: open the desktop app, **Settings, Advanced, Installation, Install**. It stages the DLL under `%ProgramFiles%\Haze Unlock Sign-in\<hash>\`, registers it and starts the face service as you.

Or run `install.bat` as administrator. 2.0's installer:

- copies the DLL and its assets to `%ProgramFiles%\Haze Unlock Sign-in\<SHA-256 of the DLL>\` and registers that copy under `HKLM\SOFTWARE\Classes` only;
- deletes the 1.x `HazeUnlockDaemon` SYSTEM task and the WOW6432Node registration;
- starts the face service as you. After a restart it starts again when you sign in.

**The first sign-in after a restart uses your PIN or password.** The face service runs in your session, so it is not there before you sign in. This is intentional: 1.x ran it as SYSTEM from a user-writable folder, which let any user become SYSTEM.

## Step 3: your face profile

2.0 reads a 1.x profile through a restricted loader and rewrites it in the new encrypted format, bound to your account. That works, but **set up your face again**: 1.x accepted samples without liveness checks, and 2.0's enrolment checks pose, liveness and consistency. Until you do, the desktop app shows "Set up again" under Settings, Security and liveness.

Replacing a profile asks Windows to confirm you first (Windows Security prompt). If Windows Hello is not set up, that prompt is unavailable and re-enrolment is refused; set up a Windows Hello PIN first.

## Step 4: your saved PIN

A 1.x `credentials.enc` used machine-wide DPAPI. 2.0 reads it once and rewrites it for your account only. If reading fails, save the PIN again from the desktop app (**Setup, Save PIN**) or `save_pin.py`.

## Step 5: turn off the old protocol

Once the rebuilt DLL is installed and face unlock works, stop accepting the 1.x `VERIFY` command. Create or edit `data\hazepad_config.json`:

```json
{ "allow_legacy_provider": false }
```

Restart the face service. Settings, Security and liveness then shows "Older sign-in provider: Off". If it said "In use" before, the old DLL was still installed.

## Credential dialogs (UAC and other Windows Security prompts)

Off by default, and staying off is recommended: with it on, a face match can approve an administrator prompt. To turn it on anyway, both are needed:

```cmd
reg add HKLM\SOFTWARE\HazeUnlock /v AllowCredentialDialogs /t REG_DWORD /d 1 /f
```

and in `data\hazepad_config.json`:

```json
{ "allow_credential_dialogs": true }
```

To turn it off, delete the registry value or set either one back.

## Recovery

| Problem | What to do |
|---|---|
| Face unlock never starts on the lock screen | Sign in with your PIN. Check Settings, Security and liveness: "Service offline" means the face service is not running (Settings, Services, Restart). "Needs attention" next to security models means a model file is missing or changed: restore `models\` from the repository. |
| "Windows sign-in required" | Too many unsuccessful attempts. Sign in once with your PIN or password; face unlock turns back on by itself. |
| "Paused for N s" | Wait, or sign in with your PIN. |
| Face unlock says no every time | Set up your face again in good, even light. Check the camera shows as "Hardware camera". If a challenge appears and is hard for you, edit `challenge.allowed` (see [HAZEPAD.md](HAZEPAD.md)) or use your PIN. |
| The lock screen misbehaves after installing the provider | Sign in with your PIN or password, or another admin account, and run `uninstall.bat` or Settings, Advanced, Credential provider, Deregister. From Safe Mode, delete `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Authentication\Credential Providers\{C85B5F30-5B1D-4A4A-8A87-3E3F45E412A8}`. |
| You want everything gone | `uninstall.bat` removes the provider, the Program Files copy, the startup entries, the credential-dialog setting, and (if you say yes) the encrypted profile, saved PIN and `hazepad_config.json`. |
