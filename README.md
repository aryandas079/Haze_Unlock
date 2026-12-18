<div align="center">

<img src="Desktop/Assets/HazeUnlock.png" alt="Haze Unlock logo" width="120">

# Haze Unlock

**Face unlock for Windows sign-in using an ordinary camera. Local, open source, and built for Windows.**

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011%20(64--bit)-0078D6?logo=windows)](https://microsoft.com)
[![Language](https://img.shields.io/badge/Language-C%2B%2B17%20%7C%20Python%203.12-00599C?logo=c%2B%2B)](https://python.org)
[![Computer Vision](https://img.shields.io/badge/CV-YuNet%20%7C%20SFace%20%7C%20MiniFASNet-5C3EE8?logo=opencv)](https://opencv.org)
[![Anti-spoofing](https://img.shields.io/badge/Anti--spoofing-HazePAD%202.0-8A2BE2)](docs/HAZEPAD.md)
[![Security](https://img.shields.io/badge/Security-Fails%20closed%20%C2%B7%20DPAPI%20per%20user-success)](docs/THREAT_MODEL.md)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)

[Quick start](#quick-start) · [Screenshots](#screenshots) · [How it works](#how-it-works) · [Privacy](PRIVACY.md) · [Docs](#documentation) · [Contributing](CONTRIBUTING.md)

</div>

> **Before enabling sign-in**
>
> Haze saves an encrypted copy of your Windows credential. After a successful face check, its custom provider attempts to enter that credential. Windows makes the final decision. An RGB camera can be fooled. Keep a working PIN or password and test changes on a spare Windows installation.

Haze uses your webcam to check your face locally and can lock Windows when you leave. The desktop app brings setup, camera controls, sounds and sign-in settings together.

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/home.png" alt="Haze Unlock home"><br><sub><b>Home.</b> Your sign-in status at a glance.</sub></td>
    <td width="50%"><img src="docs/screenshots/setup.png" alt="Face setup"><br><sub><b>Setup.</b> Guided face capture and sign-in setup.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/screenshots/settings.png" alt="Settings"><br><sub><b>Settings.</b> Personalize sounds, appearance and locking.</sub></td>
    <td><img src="docs/screenshots/security.png" alt="Security and liveness"><br><sub><b>Security.</b> Check protection and recent activity.</sub></td>
  </tr>
</table>

### The Haze animation

<p align="center"><img src="docs/hello_animation.gif" alt="Haze Unlock face animation" width="360"></p>

---

## Quick start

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

**Test after signing in.** Check the camera in the app, then press **Win + L**. If recognition fails, use the Windows sign-in options. After a restart, sign in manually first. The face service runs in your user session.

---

## How it works

Haze checks your face and liveness locally. After a successful verification, its Windows sign-in provider attempts to enter your saved PIN. Windows then checks the PIN. Read more in the [architecture guide](docs/ARCHITECTURE.md).

---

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

## Documentation

- [Architecture](docs/ARCHITECTURE.md) · [HazePAD](docs/HAZEPAD.md) · [Threat model](docs/THREAT_MODEL.md)
- [Benchmarks](docs/BENCHMARKS.md) · [Historical audit](docs/AUDIT.md) · [Changelog](CHANGELOG.md)
- [Contributing](CONTRIBUTING.md) · [Report a vulnerability](SECURITY.md) · [Apache 2.0 license](LICENSE)

Maintained by [Aryan Das](https://github.com/aryandas079).
