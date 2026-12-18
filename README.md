# Haze Unlock

Unlock an existing Windows session with a webcam. Haze checks your face locally and can lock the computer when you leave. The WinUI desktop app manages enrollment, camera checks, sounds and Windows integration.

[Setup](#setup) · [Removal](#removal) · [Privacy](PRIVACY.md) · [Recovery](docs/MIGRATION.md#recovery) · [Development](CONTRIBUTING.md)

![Haze Unlock desktop overview](docs/screenshots/home.png)

> **Before enabling sign-in**
>
> Haze saves an encrypted copy of your Windows credential. After a successful face check, its custom provider attempts to enter that credential. Windows makes the final decision. An RGB camera can be fooled. Keep a working PIN or password and test changes on a spare Windows installation.

## Setup

Use a writable checkout on x64 Windows 10 (build 19041 or later) or Windows 11. Keep the folder in place after installation because startup tasks reference it.

| Requirement | Purpose |
| --- | --- |
| Git and Git LFS | Download the source and SFace model |
| .NET 10 SDK | Build the unpackaged WinUI app |
| 64-bit Python 3.12 | Run the camera and service. Preparation can try installing Python with WinGet |
| MSVC x64 and Windows SDK | Rebuild the native provider from source |
| Webcam and existing Windows PIN | Enroll and test sign-in |

Run these commands in PowerShell as your regular Windows user. The first build and component preparation may need internet access.

~~~powershell
git clone https://github.com/aryandas079/Haze_Unlock.git
cd Haze_Unlock
git lfs pull
.\install.bat
~~~

The launcher builds the app and opens **Face setup**. If Haze is already open, select that page in the existing window. [Rebuild the provider](docs/MIGRATION.md#build-the-provider) before testing source changes to the DLL.

1. **Capture your face.** Prepare components if prompted. Choose your camera, start capture and follow the pose prompts.
2. **Save your PIN.** Enter your current device PIN twice. Haze checks the format and whether the entries match. Only Windows can verify or change the PIN.
3. **Install Windows sign-in.** Review the administrator prompt. Haze stages its provider under Program Files and configures startup for your account.

![Face setup and pose guidance](docs/screenshots/setup.png)

**Test after signing in.** Check the camera in the app, then press **Win + L**. If recognition fails, use the Windows sign-in options. After a restart, sign in manually first. The face service runs in your user session.

## Everyday controls

| Goal | Where to go |
| --- | --- |
| Open the dashboard | Run `Open Haze Unlock.bat` |
| Adjust sound, brightness or walk-away timing | Settings → Unlock |
| Start the app and service at sign-in | Settings → Open on startup |
| Remove only provider registration | Settings → Advanced → Credential provider → Deregister |
| Erase active enrollment and repeat setup | Face setup → Set up from the beginning |

Task Scheduler normally shows **Haze Unlock Face Service** and **Haze Unlock App**. If scheduling fails, a per-user Run entry can start the service alone. Closing the app window can leave the service running.

## Removal

Run `uninstall.bat` to open Settings. Choose **Advanced → Installation → Uninstall** and review the confirmation. Opening Settings alone leaves your installation intact.

- Haze removes Windows integration and startup entries, stops the service and clears the active profile, saved credential and settings. It attempts to remove the project’s entire `.venv` and diagnostic log. Close other programs using that environment first.
- A locked provider file may require a Windows restart. Windows keeps your PIN.
- The desktop executable, source checkout, separate backups and system Python remain. If you copied the app elsewhere, remove that copy and its shortcut separately. Check backups for credentials before sharing a checkout.

See [data locations](PRIVACY.md) and [troubleshooting](SUPPORT.md).

## Directory structure

| Path | Responsibility |
| --- | --- |
| [Desktop](Desktop/) | WinUI pages, preview, preparation and startup |
| [engine](engine/) and [models](models/) | Enrollment, identity checks and HazePAD |
| [service](service/) | Camera, session state and local communication |
| [credential_provider](credential_provider/) | Native Windows sign-in integration |
| [tests](tests/), [tools](tools/) and [training](training/) | Regression tests, benchmarks and evaluation |

## Further reading

- [Architecture](docs/ARCHITECTURE.md) · [HazePAD](docs/HAZEPAD.md) · [Threat model](docs/THREAT_MODEL.md)
- [Benchmarks](docs/BENCHMARKS.md) · [Historical audit](docs/AUDIT.md) · [Changelog](CHANGELOG.md)
- [Contributing](CONTRIBUTING.md) · [Report a vulnerability](SECURITY.md) · [Apache 2.0 license](LICENSE)

Maintained by [Aryan Das](https://github.com/aryandas079).
