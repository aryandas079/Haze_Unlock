@echo off
setlocal
cd /d "%~dp0"
set "APP=Desktop\bin\Release\net10.0-windows10.0.19041.0\win-x64\HazeUnlock.exe"
if not exist "%APP%" (
    dotnet build Desktop\HazeUnlock.csproj -c Release
    if errorlevel 1 (
        pause
        exit /b 1
    )
)
start "" "%APP%"
