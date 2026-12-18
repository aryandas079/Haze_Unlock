@echo off
setlocal

set "VCVARS="
if exist "D:\Visual Studio\VC\Auxiliary\Build\vcvars64.bat" set "VCVARS=D:\Visual Studio\VC\Auxiliary\Build\vcvars64.bat"
if not defined VCVARS (
    for /f "usebackq tokens=*" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath 2^>nul`) do (
        if exist "%%i\VC\Auxiliary\Build\vcvars64.bat" set "VCVARS=%%i\VC\Auxiliary\Build\vcvars64.bat"
    )
)
if defined VCVARS call "%VCVARS%"

echo ===================================================================
echo        HAZE UNLOCK - CREDENTIAL PROVIDER BUILD
echo                        Made by Aryan Das
echo          GitHub:   https://github.com/aryandas079 (@aryandas079)
echo          LinkedIn: https://linkedin.com/in/iam-aryandas (@iam-aryandas)
echo ===================================================================
echo.
echo Compiling Modern V2 FaceCredentialProvider.dll (x64)...
cd /d "%~dp0"

cl.exe /O2 /Oi /EHsc /std:c++17 /W3 /D_USRDLL /D_WINDLL /DUNICODE /D_UNICODE ^
    FaceCredentialProvider.cpp FaceCredential.cpp FaceOverlay.cpp SecureIpc.cpp dllmain.cpp ^
    /link /DLL /DEF:FaceCredentialProvider.def ^
    /OUT:FaceCredentialProvider.dll ^
    user32.lib advapi32.lib gdi32.lib shlwapi.lib ole32.lib secur32.lib gdiplus.lib wtsapi32.lib credui.lib winmm.lib dwmapi.lib bcrypt.lib

if %ERRORLEVEL% equ 0 (
    echo.
    echo =======================================================
    echo [SUCCESS] FaceCredentialProvider.dll built successfully!
    echo =======================================================
) else (
    echo.
    echo [ERROR] Build failed with code %ERRORLEVEL%
)

endlocal
