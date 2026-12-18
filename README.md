# Haze Unlock (Face ID on Any Camera)

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011%20(64--bit)-0078D6?logo=windows)](https://microsoft.com)
[![Language](https://img.shields.io/badge/Language-C%2B%2B17%20%7C%20Python%203.10%2B-00599C?logo=c%2B%2B)](https://python.org)
[![Computer Vision](https://img.shields.io/badge/CV-OpenCV%20DNN%20(YuNet%20%2B%20SFace)-5C3EE8?logo=opencv)](https://opencv.org)
[![Security](https://img.shields.io/badge/Security-Windows%20DPAPI%20Encrypted-success)](#security--privacy)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)

**Haze Unlock** adds camera based face verification to Windows sign-in using a standard RGB laptop or USB webcam. Recognition and liveness checks run locally; actual unlock time depends on camera startup, lighting, and Windows sign-in behavior.

Created by **Aryan Das**  
- GitHub: [@aryandas079](https://github.com/aryandas079) (https://github.com/aryandas079)  
- LinkedIn: [@iam-aryandas](https://linkedin.com/in/iam-aryandas) (https://linkedin.com/in/iam-aryandas)  

It integrates with Windows sign-in through a native 64-bit C++ Credential Provider. The provider draws an animated eye near the top of the screen, displays low light and welcome feedback, and attempts to enter the saved PIN after successful verification. Overlay visibility on the native clock page varies with Windows' secure desktop; the PIN page is the fallback.

---

## Built With

The project combines low-level Windows operating system internals with modern deep learning and computer vision:

### Core Technologies and Frameworks
| Layer | Technologies Used | Description |
| :--- | :--- | :--- |
| **Biometric AI and Vision** | **OpenCV DNN**, **YuNet (2023mar)**, **SFace (2021dec)** | Face detection and 128-dimensional feature matching. Timing varies by machine and camera. |
| **Liveness and Diagnostics** | **Laplacian Texture Variance**, **YCrCb Chromaticity**, **MediaPipe 478 Mesh** | Evaluates 3D depth volume, surface curvature, optical Moiré patterns, and pure cheek skin texture to reject 2D screen and photo spoofs. |
| **Lock Screen Integration** | **C++17**, **Windows Credential Provider SDK** (`ICredentialProviderCredential3`) | Native 64-bit DLL loaded directly by `LogonUI.exe` on the secure `Winlogon` desktop. |
| **Visual Animation and HUD** | **Win32 Layered Windows**, **GDI+**, `BITMAPV5HEADER` | Transparent overlay in the lock-screen clock area, featuring gaze tracking, a 900-degree spin, wink, bold Segoe UI welcome text, and drop shadows. |
| **Audio Feedback Engine** | **Win32 WaveOut**, **Direct Audio Routing**, `sound_config.py` | Plays selectable feedback chimes (Windows Hello chime, Windows Unlock, Chimes, Ding, Tada, or custom WAV) through system speakers with a silent option. |
| **Biometric and Credential Vault**| **Windows DPAPI** (`CryptProtectData` / `CryptUnprotectData`) | Local encryption tied to the Windows account context; this is not a hardware-backed biometric credential. |
| **Inter-Process Communication** | **Win32 Named Pipes** (`\\.\pipe\HazeUnlockPipe`) | IPC between the credential provider and background vision daemon. |
| **Automated Unlock Engine** | **Win32 `SendInput`** (`KEYEVENTF_UNICODE`) | Attempts to enter the saved Windows sign-in PIN into the active sign-in field after face verification. Windows remains responsible for authenticating it. |
| **Presence & User Activity** | **Win32 `GetLastInputInfo`**, **DirectShow camera polling** | Automatically locks the workstation on prolonged face absence while preventing premature lockouts during active typing and mouse movement. |
| **Tooling and Compilers** | **MSVC x64** (`cl.exe`, `link.exe`), **Python 3.10+ Virtual Environment** | Visual Studio 2022/2026 C++ toolchain and Windows SDK (`user32`, `gdiplus`, `credui`, `secur32`, `wtsapi32`, `winmm`). |

---

## Key Features

- **First-Time Device Bootstrap & One-Click Installation**: `first_time_setup.bat` installs all system prerequisites on a fresh Windows PC (Visual C++ Redistributable, Git, Python 3.12, `.venv`, and dependencies) and hands off to `install.bat`. `uninstall.bat` cleanly removes everything.
- **Standard RGB Camera Support**: Works on 720p/1080p laptop webcams and USB cameras without infrared.
- **Native Animation**: Animated eye and verified face feedback near the top of the sign-in screen. Windows may show it on the PIN page instead of the clock page.
- **Low-Light Lock Screen Illumination**: Displays a bold "Low lighting detected" subtitle and temporarily boosts display brightness to 100% *only* on the lock screen when ambient light is low, restoring your original brightness immediately after verification without affecting desktop or video playback.
- **Selectable Unlock Sound**: Choose between the default Windows Hello chime, Windows Unlock, Windows Notify, classic chimes, custom WAV files, or silent mode.
- **Verified Welcome Feedback**: After a match, displays a clearly visible bold Segoe UI "Welcome, <username>" message before PIN entry.
- **Native Windows Spotlight Preserved**: Leaves Windows Spotlight, lock-screen wallpapers, and widgets untouched.
- **Camera Verification**: DirectShow is preferred, with MSMF as fallback. The current daemon allows up to 2.5 seconds per verification request; a sub-second unlock is not guaranteed.
- **12,500+ Dense 3D Depth Point Cloud Projection**: Projects over 12,500 continuous 3D depth points and wireframe Delaunay mesh lines across the facial manifold to compute 3D surface curvature, normal vector azimuth dispersion, and planarity ratio.
- **RGB Liveness Checks**: Multiple image and motion heuristics attempt to detect phone screens, printed photos, and replay videos. RGB-only checks cannot guarantee spoof resistance, so keep the normal Windows PIN available. Checks include:
  - Phone chassis border and screen bezel edge detection
  - LCD/OLED subpixel frequency and optical Moiré pattern analysis (2D FFT)
  - Pure skin Laplacian micro-texture frequency verification
  - Glass mirror specular reflection detection
  - Biological hemoglobin subsurface scattering (melanin/Hb spectral absorption)
  - True 3D depth volume planarity verification (rejects flat 2D presentations)
- **Consecutive 3s Blink & Instant Presence Detection**: Samples consecutively every 3 seconds with instant Frame-1 detection (and a Frame-2 double-take fallback for exposure settling), releasing the camera immediately after each check so the webcam LED turns off.
- **Immediate Activity-Aware Walk-Away Auto-Lock**: Tracks continuous wall-clock absence time (filtering out sensor noise/phantom detections) and locks the workstation immediately once the configured timeout elapses. Active typing or mouse input resets the timer so the PC never locks prematurely while in use.
- **Desktop startup** runs the face service after Windows sign-in. The legacy scripts use a boot task.

---

## Set up Haze in the desktop app

Open **Haze Unlock → Setup**. If the camera components are missing, select **Prepare components**. This checks the installed components first and skips the package installer when they already work. If needed, it uses Python 3.12 and downloads dependencies from `requirements.txt`.

1. Select a camera and choose **Start setup**. Follow all seven prompts. Stopping early keeps the previous profile.
2. Choose **Save PIN** and confirm your current Windows PIN (4–63 English letters, digits or symbols without spaces). Haze keeps an encrypted copy for automatic entry after a match. To change your actual PIN, follow the link to Windows sign-in options. Saving a copy does not check it against Windows.
3. Choose **Install** and approve the Windows administrator prompt. This uses the saved enrollment, registers the provider, replaces older Haze startup tasks, and starts the face service. Newly saved desktop PINs use current-user DPAPI. After a reboot, sign in through Windows first. Haze starts in your session for subsequent unlocks.

Use **Camera → Test face** to check recognition locally. This test does not verify a PIN or a lock-screen unlock. Keep another Windows sign-in method available.

**Settings → Advanced** offers separate controls for the sign-in provider and background services. **Deregister** keeps the profile and services. **Uninstall** removes Windows integration and startup while keeping the app and enrollment. **Setup → Set up from the beginning** checks components before erasing the saved Haze credentials, face profile and preferences. After cleanup, choose **Start camera** in the first step or **Later** to come back. Photos and the Windows PIN are unchanged.

## Legacy batch installation

The following scripts use a separate, machine-wide startup configuration. Avoid mixing them with the desktop setup. The legacy scripts can stop unrelated Python processes.

### 1. Download or Clone the Repository
```powershell
git clone https://github.com/aryandas079/Haze_Unlock.git "Haze Unlock"
cd "Haze Unlock"
```

### 2. Run First-Time Setup or the All-in-One Installer
On a **fresh Windows device** (without Python 3.12 or dependencies installed), double-click `first_time_setup.bat` (or run in an elevated command prompt):
```cmd
first_time_setup.bat
```
It automatically installs Visual C++ Redistributable (x64), Git, Python 3.12 (via `py` or `winget`), creates `.venv` with all packages from `requirements.txt`, verifies imports, and launches `install.bat`.

If Python 3.12 and dependencies are already ready, you can run `install.bat` directly:
```cmd
install.bat
```

The installer automatically guides you through the full onboarding:
1. **Administrator Elevation**: Prompts for UAC elevation if not already running as admin.
2. **Environment Setup**: Verifies `.venv` and all required Python packages (`opencv-python`, `numpy`, `pywin32`, `mediapipe`).
3. **Face Biometric Enrollment**: Opens the camera setup flow for multi-angle samples and PIN enrollment.
4. **Windows Hello PIN Setup**: Asks for your Windows Hello PIN once and encrypts it locally with Windows DPAPI.
5. **Auto-Lock Timeout Configuration**: Prompts you to pick your preferred absence auto-lock duration (30s, 1m, 2m, 5m, 10m, 30m, 1hr, or Never).
6. **Unlock Sound Preference**: Allows selecting an unlock feedback chime (with audio previews) or choosing silent mode.
7. **Credential Provider Registration**: Registers `FaceCredentialProvider.dll` with Windows LogonUI (`regsvr32`).
8. **Startup Tasks**: Registers `HazeUnlockDaemon` at system startup and a separate presence watcher at user logon.
9. **Service Startup**: Launches the background daemon immediately so you are ready to use it without rebooting.

### 3. Test It
Press <kbd>Win</kbd> + <kbd>L</kbd> to lock your screen. Look at your camera. Keep your usual Windows PIN available if face verification or automatic entry fails.

---

## Complete Removal: One-Click Uninstaller

To completely remove Haze Unlock from your device:

Double-click `uninstall.bat` (or run in an elevated command prompt):
```cmd
uninstall.bat
```

The uninstaller automatically:
1. Terminates any running background face service.
2. Deletes the Windows boot-time Scheduled Task and registry startup keys.
3. Unregisters `FaceCredentialProvider.dll` from Windows LogonUI (`regsvr32 /u`).
4. Cleans up all Credential Provider registry entries from `HKLM`.
5. Prompts whether you want to delete your saved biometric data and encrypted PIN.
6. Restores Windows native sign-in state completely intact.

---

## Interactive Management Console

For manual testing, individual component diagnostics, or fine-tuning, run the interactive manager:

```powershell
.\.venv\Scripts\python.exe manage.py
```

```
Options:
  1. Enroll Face Profile (Run this first!)
  2. Save Windows Hello PIN for Instant Auto-Unlock
  3. Live Camera & Face Recognition Test (Visual HUD)
  4. Start Background Face ID Daemon (Named Pipe Service)
  5. Start Walk-Away Auto-Lock (Presence Guard)
  6. Register Native Windows Lock Screen Credential Provider
  7. Unregister Credential Provider
  8. Run All-in-One Installer (install.bat)
  9. Run All-in-One Uninstaller (uninstall.bat)
 10. Preview Transparent Haze Unlock HTML/SVG Animation
 11. Set Face-Absence Auto-Lock Timeout
  0. Exit
```

---

## Security & Privacy Architecture

```mermaid
flowchart TD
    A["Lock Screen (LogonUI.exe)"] -->|Loads DLL| B["FaceCredentialProvider.dll"]
    B -->|Displays Native Overlay| C["Top-Center Sign-In Animation"]
    B -->|Sends VERIFY over Named Pipe| D["service/face_service.py"]
    D -->|Opens Camera| E["Webcam Hardware (Index 0)"]
    E -->|Captured Frame| F["FaceEngine (YuNet + SFace)"]
    F -->|Face Match| G{"Match >= 0.40 & Live?"}
    G -- No --> H["Windows sign-in remains available"]
    G -- Yes --> J["Decrypt PIN via Windows DPAPI"]
    J -->|Return verified + PIN + sound| B
    B -->|Moves Animation & Shows Bold Welcome| C
    B -->|Plays Configured Unlock Sound| N["System Speakers or Silent"]
    B -->|SimulatePinInput via SendInput| K["Slide up curtain & Enter PIN"]
    K -->|Windows validates PIN| L["Windows Desktop Unlocked"]
    D -->|Release Camera After Each 3s Sample| M["Webcam LED Off Between Checks"]
```

1. **Zero Cloud Dependencies**: 100% of detection, alignment, feature extraction, and matching runs entirely offline on your local machine.
2. **Local Credential Storage**: Profiles and saved credentials use Windows DPAPI (`win32crypt.CryptProtectData`). The saved PIN is still a reusable sign-in secret, and this project does not provide the same security guarantees as certified Windows Hello face hardware.
3. **Hardware Privacy Indicator**: During presence monitoring, the camera is opened for each approximately 3-second sample and released (`cv2.VideoCapture.release()`), so the physical camera LED is normally off between checks. Verification also opens the camera as needed.
4. **Input-Gated Auto-Lock**: Hardware input signals (`GetLastInputInfo`) verify whether the keyboard or mouse was used recently, ensuring you are not locked out while looking down or reading.

---

## Known Issues

- **Mobile Phone Detection (Anti-Spoofing)**: There is currently an issue with the RGB mobile phone detection method in `engine/face_engine.py`. Phone screen spoof detection may produce inconsistent results or false positives/negatives depending on camera optics, screen brightness, and ambient lighting. Keep your Windows PIN enabled as the primary secure fallback while this is being improved.

---

## Contributing

Contributions are welcome. We are actively seeking input from the computer vision and security community to further harden RGB anti-spoofing against high-res phone screen replays.

- Check out the open issue: **[Strengthen Anti-Spoofing Against Phone Screens](https://github.com/aryandas079/Haze_Unlock/issues)**
- Feel free to submit an issue or open a Pull Request with improvements to `engine/face_engine.py`.

---

## Directory Structure

```
Haze Unlock/
├── assets/                  # High-DPI icons & audio assets
│   ├── hello_normal.png     # Official Windows Hello face icon
│   ├── hello_wink.png       # Happy winking face icon
│   └── hello_verified.wav   # Default soft chime feedback sound
├── credential_provider/     # Native 64-bit C++ Windows Credential Provider
│   ├── build.bat            # MSVC compiler script
│   ├── FaceCredential.cpp   # Credential tile logic & PIN auto-unlock simulation
│   ├── FaceCredential.h     # ICredentialProviderCredential3 interface definitions
│   ├── FaceCredentialProvider.cpp # Ambient overlay registration (0 sign-in tiles)
│   ├── FaceOverlay.cpp      # Clock-area animation and verified welcome overlay
│   ├── FaceOverlay.h        # Overlay state machine & GDI+ renderer
│   └── FaceCredentialProvider.dll # Compiled 64-bit binary
├── engine/                  # Biometric detection & verification engine
│   ├── face_engine.py       # YuNet detector + SFace recognizer + Liveness filters
│   ├── storage.py           # DPAPI profile & PIN encryption handlers
│   └── test_live.py         # Real-time visual verification HUD
├── models/                  # Pretrained ONNX deep learning models
│   ├── face_detection_yunet_2023mar.onnx
│   └── face_recognition_sface_2021dec.onnx
├── service/                 # Background system services
│   ├── brightness.py        # Lock-screen-only low-light panel illumination controller
│   ├── face_service.py      # Named pipe IPC daemon and configurable presence auto-lock
│   ├── presence_service.py  # Interactive-user 3-second double-take camera pulse watcher
│   ├── presence_config.py   # Auto-lock presets and persisted timeout
│   ├── sound_config.py      # Unlock feedback sound selector & preview engine
│   └── session_guard.py     # Walk-away auto-lock presence monitor
├── first_time_setup.bat     # Fresh-device bootstrapper (VC++, Git, Python 3.12, .venv)
├── install.bat              # Single All-in-One installer (Setup + PIN + Register + Auto-Start)
├── manage.py                # Unified interactive CLI manager
├── README.md                # Documentation
├── requirements.txt         # Python package dependencies
├── save_password.py         # Password storage utility
├── save_pin.py              # DPAPI Windows Hello PIN storage tool
├── setup_face.py            # Graphical 4-angle enrollment application
└── uninstall.bat            # Single All-in-One uninstaller
```

---

## Diagnostic Logging & Troubleshooting

### Real-Time Logs
Windows Credential Provider actions are logged directly to:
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

## License

This project is licensed under the Apache License, Version 2.0. See the [LICENSE](LICENSE) file for the full license text.
