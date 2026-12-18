# Upgrade and recovery

Keep a working Windows sign-in method. Test provider changes on a disposable Windows system first.

## Build the provider

Use a Visual Studio x64 developer shell with C++ build tools and the Windows SDK. Start in the repository root.

~~~powershell
Push-Location credential_provider
.\build.bat
Pop-Location
~~~

Check the build result before installing. Editing C++ alone leaves the staged DLL unchanged.

## Upgrade an existing setup

1. Preserve independent development work. Uninstall clears active enrollment and can delete the entire project Python environment.
2. Open the app as the account that will use Haze. Both `first_time_setup.bat` and `install.bat` open Face setup. Both require user interaction.
3. Prepare components and complete enrollment. To replace an older installation, choose **Set up from the beginning** and review the erase prompt.
4. Choose **Install**. Haze stages the DLL under `%ProgramFiles%\Haze Unlock Sign-in\<hash>\credential_provider` and registers that copy. The integration helper also checks legacy tasks and 32-bit registration.
5. Lock an existing session to test. After a restart, sign in manually before testing Haze.

## Existing face profiles

2.0 reads a 1.x profile through a restricted loader and rewrites it in the new encrypted format, bound to your account. That works, but **set up your face again**: 1.x accepted samples without liveness checks, and 2.0's enrolment checks pose, liveness and consistency. Until you do, the desktop app shows "Set up again" under Settings, Security and liveness.

Replacing a profile asks Windows to confirm you first (Windows Security prompt). If Windows Hello is not set up, that prompt is unavailable and re-enrolment is refused; set up a Windows Hello PIN first.

## Existing credentials

A 1.x `credentials.enc` used machine-wide DPAPI. 2.0 reads it once and rewrites it for your account only. If reading fails, save the PIN again from the desktop app (**Setup, Save PIN**) or `save_pin.py`.

## Retire the older protocol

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
| The lock screen misbehaves after installing the provider | Sign in with your PIN or password, or another admin account, and choose **Settings → Advanced → Credential provider → Deregister**. If the desktop cannot open, use your Windows recovery options or contact your administrator. |
| You want everything gone | Follow the [removal checklist](../README.md#removal). Check backups and desktop copies separately. |
