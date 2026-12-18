$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$stage = Join-Path $PSScriptRoot 'bin/store-publish'
$backend = Join-Path $stage 'Backend'
$output = Join-Path $root 'Release'
New-Item -ItemType Directory -Force -Path $backend, $output | Out-Null
Push-Location $root
try {
    $tracked = git ls-files -- assets credential_provider engine enrollment models service ui requirements.txt setup_face.py save_pin.py save_password.py
    $tracked += @('Desktop/camera.py', 'Desktop/prepare.py', 'Desktop/setup_backend.py')
    foreach ($file in $tracked) {
        $source = Join-Path $root $file
        if (!(Test-Path -LiteralPath $source -PathType Leaf)) { throw "Missing backend file $file" }
        $target = Join-Path $backend $file
        New-Item -ItemType Directory -Force -Path (Split-Path $target -Parent) | Out-Null
        Copy-Item -LiteralPath $source -Destination $target -Force
    }
    $manifest = @'
<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10" xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10" xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities" IgnorableNamespaces="uap rescap">
<Identity Name="aryandas.9875DD0120F1" Publisher="CN=9FA4E46E-AD2E-4E91-9066-830E5AA934BC" Version="1.0.2.0" ProcessorArchitecture="x64"/>
<Properties><DisplayName>Haze Unlock</DisplayName><PublisherDisplayName>aryandas</PublisherDisplayName><Logo>Assets\HazeUnlock.png</Logo></Properties>
<Dependencies><TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.19041.0" MaxVersionTested="10.0.26100.0"/></Dependencies>
<Resources><Resource Language="en-us"/></Resources>
<Applications><Application Id="HazeUnlock" Executable="HazeUnlock.exe" EntryPoint="Windows.FullTrustApplication"><uap:VisualElements DisplayName="Haze Unlock" Description="Face sign-in and walk-away locking for Windows" BackgroundColor="transparent" Square150x150Logo="Assets\HazeUnlock.png" Square44x44Logo="Assets\HazeUnlock.png"/></Application></Applications>
<Capabilities><rescap:Capability Name="runFullTrust"/></Capabilities>
</Package>
'@
    [IO.File]::WriteAllText((Join-Path $stage 'AppxManifest.xml'), $manifest, [Text.UTF8Encoding]::new($false))
    $tools = Join-Path $env:USERPROFILE '.nuget/packages/microsoft.windows.sdk.buildtools/10.0.26100.1742/bin/10.0.26100.0/x64'
    $package = Join-Path $output 'HazeUnlock_1.0.2_x64.msix'
    & (Join-Path $tools 'makeappx.exe') pack /d $stage /p $package /o
    if ($LASTEXITCODE -ne 0) { throw 'Package creation failed' }
    $cert = Get-Item 'Cert:\CurrentUser\My\1AE74FD8516F38E21CDBC84BA5AD6AD6F9094A7F'
    & (Join-Path $tools 'signtool.exe') sign /fd SHA256 /sha1 $cert.Thumbprint $package
    if ($LASTEXITCODE -ne 0) { throw 'Package signing failed' }
    Export-Certificate -Cert $cert -FilePath (Join-Path $output 'HazeUnlock_1.0.2_x64.cer') | Out-Null
    $installer = @'
@echo off
echo Install the included certificate into Trusted People only if you trust its publisher.
echo Then open the MSIX file to install Haze Unlock.
start "" "%~dp0HazeUnlock_1.0.2_x64.msix"
'@
    Set-Content -LiteralPath (Join-Path $output 'install.bat') -Value $installer -Encoding Ascii
    Compress-Archive -LiteralPath $package,(Join-Path $output 'HazeUnlock_1.0.2_x64.cer'),(Join-Path $output 'install.bat') -DestinationPath (Join-Path $output 'HazeUnlock_1.0.2_x64.zip') -Force
} finally { Pop-Location }
