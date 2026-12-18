@echo off
setlocal EnableDelayedExpansion
title Haze Unlock - Complete Installer

:: Ensure working directory is the script directory
cd /d "%~dp0"

:: Disable Console QuickEdit Mode so accidental mouse clicks do not pause execution
powershell -NoProfile -Command "Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class CQ { [DllImport(\"kernel32.dll\")] public static extern IntPtr GetStdHandle(int n); [DllImport(\"kernel32.dll\")] public static extern bool GetConsoleMode(IntPtr h, out uint m); [DllImport(\"kernel32.dll\")] public static extern bool SetConsoleMode(IntPtr h, uint m); public static void Fix() { IntPtr h = GetStdHandle(-10); uint m; if (GetConsoleMode(h, out m)) { m &= ~0x0040u; m |= 0x0080u; SetConsoleMode(h, m); } } }'; [CQ]::Fix();" >nul 2>&1

:: 1. Check for Administrator privileges; auto-elevate if not admin
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo ===================================================================
    echo [!] Administrator privileges required.
    echo     Requesting elevation via User Account Control [UAC]...
    echo ===================================================================
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

cls
echo ===================================================================
echo             HAZE UNLOCK - ALL-IN-ONE INSTALLER
echo                        Made by Aryan Das
echo          GitHub:   https://github.com/aryandas079 (@aryandas079)
echo          LinkedIn: https://linkedin.com/in/iam-aryandas (@iam-aryandas)
echo ===================================================================
echo.

set "PROJ_DIR=%~dp0"
if "%PROJ_DIR:~-1%"=="\" set "PROJ_DIR=%PROJ_DIR:~0,-1%"

set "PYTHON=%PROJ_DIR%\.venv\Scripts\python.exe"
set "PYTHONW=%PROJ_DIR%\.venv\Scripts\pythonw.exe"
set "SERVICE_PY=%PROJ_DIR%\service\face_service.py"
set "PRESENCE_PY=%PROJ_DIR%\service\presence_service.py"
set "PRESENCE_CONFIG_PY=%PROJ_DIR%\service\presence_config.py"
set "SOUND_CONFIG_PY=%PROJ_DIR%\service\sound_config.py"
set "DLL=%PROJ_DIR%\credential_provider\FaceCredentialProvider.dll"
set "GUID={C85B5F30-5B1D-4A4A-8A87-3E3F45E412A8}"

:: ---------------------------------------------------------------------
:: Step 1/5: Check / Prepare Python Environment
:: ---------------------------------------------------------------------
echo [*] [1/5] Verifying Python and dependencies...
if not exist "%PYTHON%" (
    echo       Virtual environment [.venv] not found. Checking system Python...
    where python >nul 2>&1
    if !errorLevel! neq 0 (
        echo [ERROR] Python 3.10+ is required but not installed or not in PATH.
        echo Please install Python from https://www.python.org/ or Windows Store and run install.bat again.
        echo.
        pause
        exit /b 1
    )
    echo       Creating virtual environment [.venv]...
    python -m venv "%PROJ_DIR%\.venv"
    if !errorLevel! neq 0 (
        echo [ERROR] Failed to create virtual environment [.venv].
        echo.
        pause
        exit /b 1
    )
    echo       Installing required dependencies from requirements.txt...
    "%PYTHON%" -m pip install -r "%PROJ_DIR%\requirements.txt"
    if !errorLevel! neq 0 (
        echo [ERROR] Failed to install dependencies.
        echo.
        pause
        exit /b 1
    )
) else (
    "%PYTHON%" -c "import cv2, numpy, win32api, mediapipe" >nul 2>&1
    if !errorLevel! neq 0 (
        echo       Installing missing Python dependencies from requirements.txt...
        "%PYTHON%" -m pip install -r "%PROJ_DIR%\requirements.txt"
        if !errorLevel! neq 0 (
            echo [ERROR] Failed to install dependencies. Run first_time_setup.bat to configure Python 3.12.
            echo.
            pause
            exit /b 1
        )
    )
)
echo       Python environment ready.
echo.

:: ---------------------------------------------------------------------
:: Step 2/5: Face Biometric Enrollment, Windows Hello PIN & Lock Screen
:: ---------------------------------------------------------------------
echo [*] [2/5] Setting up Face Biometrics, Windows Hello PIN, and Lock Screen...
echo       A camera window will open. Follow the on-screen head-turn prompts.
echo.
"%PYTHON%" "%PROJ_DIR%\setup_face.py"
if %errorLevel% neq 0 (
    echo.
    echo [ERROR] Setup was cancelled or failed. Installation aborted.
    echo.
    pause
    exit /b %errorLevel%
)
echo.

echo [*] Configure auto-lock when you are not detected...
"%PYTHON%" "%PRESENCE_CONFIG_PY%" --interactive
if !errorLevel! neq 0 (
    echo [ERROR] Could not save the auto-lock timeout.
    pause
    exit /b 1
)
echo.

echo [*] Configure unlock feedback sound...
"%PYTHON%" "%SOUND_CONFIG_PY%" --interactive
if !errorLevel! neq 0 (
    echo [WARNING] Could not save sound preference, defaulting to standard chime.
)
echo.

:: ---------------------------------------------------------------------
:: Step 3/5: Register Native Credential Provider DLL
:: ---------------------------------------------------------------------
echo [*] [3/5] Registering Credential Provider into Windows Logon...
if not exist "%DLL%" (
    echo       Building Credential Provider DLL...
    call "%PROJ_DIR%\credential_provider\build.bat"
    if not exist "%DLL%" (
        echo [ERROR] Build failed. Could not find %DLL%.
        echo.
        pause
        exit /b 1
    )
)

:: LogonUI runs as SYSTEM, so it must never load a DLL from this editable project folder.
:: Stage a hash-named copy under Program Files (administrators only can write there),
:: the same layout the desktop app uses, and register that copy.
echo       Staging the provider under Program Files...
set "DLL_HASH="
for /f "usebackq delims=" %%H in (`powershell -NoProfile -Command "(Get-FileHash -Algorithm SHA256 -LiteralPath '%DLL%').Hash"`) do set "DLL_HASH=%%H"
if not defined DLL_HASH (
    echo [ERROR] Could not hash %DLL%.
    pause
    exit /b 1
)
set "STAGE=%ProgramFiles%\Haze Unlock Sign-in\!DLL_HASH!"
if not exist "!STAGE!\credential_provider" mkdir "!STAGE!\credential_provider"
if not exist "!STAGE!\assets" mkdir "!STAGE!\assets"
copy /y "%DLL%" "!STAGE!\credential_provider\FaceCredentialProvider.dll" >nul
if exist "%PROJ_DIR%\assets" copy /y "%PROJ_DIR%\assets\hello_*.*" "!STAGE!\assets\" >nul 2>&1
set "STAGED_DLL=!STAGE!\credential_provider\FaceCredentialProvider.dll"
if not exist "!STAGED_DLL!" (
    echo [ERROR] Could not stage the provider DLL.
    pause
    exit /b 1
)

echo       Configuring Windows Registry entries...
reg delete "HKCR\CLSID\%GUID%" /f >nul 2>&1
reg add "HKLM\SOFTWARE\Classes\CLSID\%GUID%\InprocServer32" /ve /d "!STAGED_DLL!" /f >nul 2>&1
reg add "HKLM\SOFTWARE\Classes\CLSID\%GUID%\InprocServer32" /v "ThreadingModel" /d "Apartment" /f >nul 2>&1

reg add "HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Authentication\Credential Providers\%GUID%" /ve /d "Haze Unlock" /f >nul 2>&1
reg add "HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Authentication\Credential Providers\%GUID%" /v "Disabled" /t REG_DWORD /d 0 /f >nul 2>&1

echo       [SUCCESS] Credential provider registered in Windows LogonUI.
echo.

:: ---------------------------------------------------------------------
:: Step 4/5: Configure Automatic Startup (Boot, Restart, and User Logon)
:: ---------------------------------------------------------------------
echo [*] [4/5] Configuring automatic background startup...
taskkill /F /IM pythonw.exe >nul 2>&1

:: The face service runs as you, at sign-in. Older versions created a SYSTEM boot task that ran
:: Python from this user-writable folder (a privilege-escalation path); remove it if present.
schtasks /delete /tn "HazeUnlockDaemon" /f >nul 2>&1
:: The presence watcher needs the interactive user's camera session, not SYSTEM.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$action=New-ScheduledTaskAction -Execute '%PYTHONW%' -Argument '\"%PRESENCE_PY%\"'; $trigger=New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; $principal=New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType InteractiveToken -RunLevel Highest; Register-ScheduledTask -TaskName 'HazeUnlockPresence' -Action $action -Trigger $trigger -Principal $principal -Force" >nul 2>&1

:: Register HKCU Run key for user logon redundancy
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "HazeUnlockService" /t REG_SZ /d "\"%PYTHONW%\" \"%SERVICE_PY%\"" /f >nul
echo       Sign-in startup configured for this account.
echo.

:: ---------------------------------------------------------------------
:: Step 5/5: Start Face Service in Background
:: ---------------------------------------------------------------------
echo [*] [5/5] Starting face service daemon in background...
start "" "%PYTHONW%" "%SERVICE_PY%"
start "" "%PYTHONW%" "%PRESENCE_PY%"
echo       Background service is now active and listening.
echo.

:: ---------------------------------------------------------------------
:: Installation Summary
:: ---------------------------------------------------------------------
echo ===================================================================
echo                     INSTALLATION SUCCESSFUL!
echo ===================================================================
echo.
echo What was configured:
echo   1. Face profile enrolled with HazePAD liveness checks.
echo   2. Windows Hello PIN encrypted with Windows DPAPI for your account only.
echo   3. Haze Unlock face overlay integrated with lock screen.
echo   4. Credential Provider registered without cluttering sign-in tiles.
echo   5. Face service starts when you sign in (first sign-in after a restart uses your PIN).
echo   6. Camera turns ON only to verify face and turns OFF immediately.
echo.
echo Test it right now:
echo   Press [Win + L] to lock your screen!
echo.
echo For support or updates:
echo   Author:   Aryan Das
echo   GitHub:   https://github.com/aryandas079 (@aryandas079)
echo   LinkedIn: https://linkedin.com/in/iam-aryandas (@iam-aryandas)
echo ===================================================================
echo.
pause
