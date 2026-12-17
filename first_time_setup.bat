@echo off
setlocal EnableDelayedExpansion
title Haze Unlock - First Time Device Setup

:: Ensure working directory is the script directory
cd /d "%~dp0"

:: 1. Request Administrator privileges if not already elevated
net session >nul 2>&1
if %errorLevel% neq 0 (
    echo ===================================================================
    echo [!] Administrator privileges required for first-time setup.
    echo     Requesting elevation via User Account Control [UAC]...
    echo ===================================================================
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

cls
echo ===================================================================
echo        HAZE UNLOCK - FIRST-TIME DEVICE SETUP
echo ===================================================================
echo.

set "PROJ_DIR=%~dp0"
if "%PROJ_DIR:~-1%"=="\" set "PROJ_DIR=%PROJ_DIR:~0,-1%"
set "VENV_DIR=%PROJ_DIR%\.venv"
set "VENV_PYTHON=%VENV_DIR%\Scripts\python.exe"

:: 2. Install Visual C++ 2015-2022 Redistributable (x64) & Git
echo [*] [1/6] Checking system prerequisites (VC++ Redistributable, Git)...
where winget >nul 2>&1
if %errorLevel% equ 0 (
    winget list --id Microsoft.VCRedist.2015+.x64 >nul 2>&1
    if !errorLevel! neq 0 (
        echo [*] Installing Microsoft Visual C++ Redistributable (x64)...
        winget install -e --id Microsoft.VCRedist.2015+.x64 --accept-package-agreements --accept-source-agreements --silent
    ) else (
        echo       Visual C++ Redistributable (x64) already installed.
    )

    where git >nul 2>&1
    if !errorLevel! neq 0 (
        echo [*] Installing Git...
        winget install -e --id Git.Git --accept-package-agreements --accept-source-agreements --silent
    ) else (
        echo       Git already installed.
    )
) else (
    echo [!] winget not found; skipping automatic VCRedist/Git check.
)
echo.

:: 3. Locate or install a compatible Python (3.10 - 3.12 with SSL support)
echo [*] [2/6] Checking for compatible Python (3.10 - 3.12)...
set "HOST_PYTHON="

:: Check py launcher for 3.12, 3.11, 3.10
for %%V in (3.12 3.11 3.10) do (
    if not defined HOST_PYTHON (
        py -%%V -c "import ssl, sys; sys.exit(0)" >nul 2>&1
        if !errorLevel! equ 0 (
            for /f "delims=" %%P in ('py -%%V -c "import sys; print(sys.executable)"') do set "HOST_PYTHON=%%P"
        )
    )
)

:: Check common Python 3.12/3.11/3.10 install paths if py launcher didn't find one
if not defined HOST_PYTHON (
    for %%D in (
        "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
        "%ProgramFiles%\Python312\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
        "%ProgramFiles%\Python311\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
        "%ProgramFiles%\Python310\python.exe"
    ) do (
        if not defined HOST_PYTHON if exist %%D (
            %%D -c "import ssl, sys; sys.exit(0)" >nul 2>&1
            if !errorLevel! equ 0 set "HOST_PYTHON=%%~D"
        )
    )
)

:: Install Python 3.12 via py manager or winget if no compatible Python was found
if not defined HOST_PYTHON (
    echo [!] Compatible Python (3.10 - 3.12) with SSL was not found.
    where py >nul 2>&1
    if !errorLevel! equ 0 (
        echo [*] Installing Python 3.12 via Python Install Manager [py install 3.12]...
        py install 3.12
        for /f "delims=" %%P in ('py -3.12 -c "import sys; print(sys.executable)" 2^>nul') do set "HOST_PYTHON=%%P"
    )
)

if not defined HOST_PYTHON (
    where winget >nul 2>&1
    if !errorLevel! equ 0 (
        echo [*] Installing Python 3.12 via winget...
        winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
        if !errorLevel! neq 0 (
            echo [ERROR] Automatic Python 3.12 installation failed.
            echo Please install Python 3.12 from https://www.python.org/downloads/ and re-run.
            pause
            exit /b 1
        )
        for %%D in (
            "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
            "%ProgramFiles%\Python312\python.exe"
        ) do (
            if not defined HOST_PYTHON if exist %%D (
                set "HOST_PYTHON=%%~D"
            )
        )
        if not defined HOST_PYTHON (
            for /f "delims=" %%P in ('py -3.12 -c "import sys; print(sys.executable)" 2^>nul') do set "HOST_PYTHON=%%P"
        )
    ) else (
        echo [ERROR] Neither py manager nor winget succeeded, and Python 3.10 - 3.12 was not found.
        echo Please install Python 3.12 from https://www.python.org/downloads/ and re-run.
        pause
        exit /b 1
    )
)

if not defined HOST_PYTHON (
    echo [ERROR] Could not locate Python 3.12 executable after installation.
    echo Please close this window, open a new terminal, and run first_time_setup.bat again.
    pause
    exit /b 1
)
echo       Using Python: "%HOST_PYTHON%"
echo.

:: 4. Ensure .venv uses a compatible Python (3.10 - 3.12) with SSL
echo [*] [3/6] Preparing virtual environment [.venv]...
set "RECREATE_VENV=0"
if not exist "%VENV_PYTHON%" (
    set "RECREATE_VENV=1"
) else (
    "%VENV_PYTHON%" -c "import sys, ssl; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 12) else 1)" >nul 2>&1
    if !errorLevel! neq 0 (
        echo [!] Existing .venv uses an incompatible or broken Python build. Recreating with Python 3.12...
        set "RECREATE_VENV=1"
    )
)

if "!RECREATE_VENV!"=="1" (
    if exist "%VENV_DIR%" (
        taskkill /F /IM python.exe >nul 2>&1
        taskkill /F /IM pythonw.exe >nul 2>&1
        rmdir /s /q "%VENV_DIR%"
    )
    "%HOST_PYTHON%" -m venv "%VENV_DIR%"
    if !errorLevel! neq 0 (
        echo [ERROR] Failed to create virtual environment [.venv].
        pause
        exit /b 1
    )
)
echo       Virtual environment ready.
echo.

:: 5. Install and verify all Python dependencies
echo [*] [4/6] Installing and verifying Python packages...
"%VENV_PYTHON%" -m pip install --upgrade pip
"%VENV_PYTHON%" -m pip install -r "%PROJ_DIR%\requirements.txt"
if !errorLevel! neq 0 (
    echo [ERROR] Failed to install packages from requirements.txt.
    pause
    exit /b 1
)

"%VENV_PYTHON%" -c "import cv2, numpy, win32api, mediapipe; print('      All Python modules verified (cv2, numpy, pywin32, mediapipe).')"
if !errorLevel! neq 0 (
    echo [ERROR] Package verification failed. One or more modules could not be imported.
    pause
    exit /b 1
)
echo.

:: 6. Ensure Credential Provider DLL exists (install VS Build Tools if build is needed)
echo [*] [5/6] Checking Credential Provider DLL...
if not exist "%PROJ_DIR%\credential_provider\FaceCredentialProvider.dll" (
    echo [!] FaceCredentialProvider.dll not found. Checking for MSBuild...
    where msbuild >nul 2>&1
    if !errorLevel! neq 0 (
        where winget >nul 2>&1
        if !errorLevel! equ 0 (
            echo [*] Installing Visual Studio 2022 Build Tools (C++ Desktop)...
            winget install -e --id Microsoft.VisualStudio.2022.BuildTools --accept-package-agreements --accept-source-agreements --override "--quiet --wait --norestart --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
        )
    )
) else (
    echo       FaceCredentialProvider.dll found.
)
echo.

:: 7. Hand off to install.bat for enrollment, DLL registration, and service startup
echo [*] [6/6] Launching Haze Unlock installer...
echo.
call "%PROJ_DIR%\install.bat"
exit /b %errorLevel%
