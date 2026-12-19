@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "PAGE="
if /i "%~1"=="--setup" set "PAGE=--setup"
if /i "%~1"=="--settings" set "PAGE=--settings"
set "APP=Desktop\bin\Release\net10.0-windows10.0.19041.0\win-x64\HazeUnlock.exe"
dotnet build Desktop\HazeUnlock.csproj -c Release
if errorlevel 1 goto failed
if not exist "%APP%" goto failed
start "" "%APP%" %PAGE%
if errorlevel 1 goto failed
popd
exit /b 0
:failed
echo Could not start Haze Unlock. Check the .NET 10 SDK and the build output above.
popd
pause
exit /b 1
