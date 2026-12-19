param(
    [string]$CertThumbprint = $env:HAZE_SIGN_CERT_THUMBPRINT,
    [string]$Publisher = 'CN=9FA4E46E-AD2E-4E91-9066-830E5AA934BC',
    [string]$IdentityName = 'aryandas.9875DD0120F1',
    [string]$PublisherDisplayName = 'aryandas',
    [switch]$SkipPublish,
    [switch]$SkipSign
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$csprojPath = Join-Path $PSScriptRoot 'HazeUnlock.csproj'
[xml]$csproj = Get-Content -LiteralPath $csprojPath
$version = ($csproj.Project.PropertyGroup.Version | Where-Object { $_ } | Select-Object -First 1)
if ([string]::IsNullOrWhiteSpace($version)) {
    throw "Could not read <Version> from $csprojPath"
}
$msixVersion = if ($version -match '^\d+\.\d+\.\d+$') { "$version.0" } else { $version }

$stage = Join-Path $PSScriptRoot 'bin\store-publish'
$backend = Join-Path $stage 'Backend'
$output = Join-Path $root 'Release'

function Find-SdkTool([string]$ToolName) {
    $nugetRoot = Join-Path $env:USERPROFILE '.nuget\packages\microsoft.windows.sdk.buildtools'
    if (Test-Path -LiteralPath $nugetRoot) {
        $match = Get-ChildItem -LiteralPath $nugetRoot -Filter $ToolName -Recurse -File -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -match '\\x64\\' } |
            Sort-Object FullName -Descending |
            Select-Object -First 1
        if ($match) { return $match.FullName }
    }
    $kitsRoot = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\bin'
    if (Test-Path -LiteralPath $kitsRoot) {
        $match = Get-ChildItem -LiteralPath $kitsRoot -Filter $ToolName -Recurse -File -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -match '\\x64\\' } |
            Sort-Object FullName -Descending |
            Select-Object -First 1
        if ($match) { return $match.FullName }
    }
    $onPath = Get-Command $ToolName -ErrorAction SilentlyContinue
    if ($onPath) { return $onPath.Source }
    throw "Could not locate $ToolName. Install Windows SDK Build Tools."
}

$makeappx = Find-SdkTool 'makeappx.exe'
$signtool = if (-not $SkipSign) { Find-SdkTool 'signtool.exe' } else { $null }

Push-Location $root
try {
    if (-not $SkipPublish) {
        if (Test-Path -LiteralPath $stage) {
            Remove-Item -LiteralPath $stage -Recurse -Force
        }
        dotnet publish $csprojPath -c Release -r win-x64 --self-contained -o $stage
        if ($LASTEXITCODE -ne 0) { throw 'dotnet publish failed' }
    } elseif (-not (Test-Path -LiteralPath (Join-Path $stage 'HazeUnlock.exe'))) {
        throw "Staging build not found at $stage. Run without -SkipPublish first."
    }

    if (Test-Path -LiteralPath $backend) {
        Remove-Item -LiteralPath $backend -Recurse -Force
    }
    New-Item -ItemType Directory -Force -Path $backend, $output | Out-Null

    $tracked = git ls-files -- assets credential_provider engine enrollment models service ui requirements.txt setup_face.py save_pin.py save_password.py
    $tracked = $tracked | Where-Object { $_ -notmatch '\.runtime\..+\.dll$' }
    $tracked += @('Desktop/camera.py', 'Desktop/prepare.py', 'Desktop/setup_backend.py')
    foreach ($file in $tracked) {
        $source = Join-Path $root $file
        if (!(Test-Path -LiteralPath $source -PathType Leaf)) { throw "Missing backend file $file" }
        $target = Join-Path $backend $file
        New-Item -ItemType Directory -Force -Path (Split-Path $target -Parent) | Out-Null
        Copy-Item -LiteralPath $source -Destination $target -Force
    }

    $manifest = @"
<?xml version="1.0" encoding="utf-8"?>
<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10" xmlns:uap="http://schemas.microsoft.com/appx/manifest/uap/windows10" xmlns:rescap="http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities" IgnorableNamespaces="uap rescap">
  <Identity Name="$IdentityName" Publisher="$Publisher" Version="$msixVersion" ProcessorArchitecture="x64"/>
  <Properties>
    <DisplayName>Haze Unlock</DisplayName>
    <PublisherDisplayName>$PublisherDisplayName</PublisherDisplayName>
    <Logo>Assets\HazeUnlock.png</Logo>
  </Properties>
  <Dependencies>
    <TargetDeviceFamily Name="Windows.Desktop" MinVersion="10.0.19041.0" MaxVersionTested="10.0.26100.0"/>
  </Dependencies>
  <Resources>
    <Resource Language="en-us"/>
  </Resources>
  <Applications>
    <Application Id="HazeUnlock" Executable="HazeUnlock.exe" EntryPoint="Windows.FullTrustApplication">
      <uap:VisualElements DisplayName="Haze Unlock" Description="Face sign-in and walk-away locking for Windows" BackgroundColor="transparent" Square150x150Logo="Assets\HazeUnlock.png" Square44x44Logo="Assets\HazeUnlock.png"/>
    </Application>
  </Applications>
  <Capabilities>
    <rescap:Capability Name="runFullTrust"/>
  </Capabilities>
</Package>
"@
    [IO.File]::WriteAllText((Join-Path $stage 'AppxManifest.xml'), $manifest, [Text.UTF8Encoding]::new($false))

    $baseName = "HazeUnlock_${version}_x64"
    $package = Join-Path $output "$baseName.msix"
    & $makeappx pack /d $stage /p $package /o
    if ($LASTEXITCODE -ne 0) { throw 'Package creation failed' }

    if ($SkipSign) {
        Write-Host "Created unsigned MSIX: $package"
        return
    }

    $cert = if (-not [string]::IsNullOrWhiteSpace($CertThumbprint)) {
        Get-Item -LiteralPath "Cert:\CurrentUser\My\$CertThumbprint" -ErrorAction Stop
    } else {
        Get-ChildItem -LiteralPath 'Cert:\CurrentUser\My' -CodeSigningCert |
            Where-Object { $_.Subject -eq $Publisher -and $_.HasPrivateKey -and $_.NotAfter -gt (Get-Date) } |
            Sort-Object NotAfter -Descending |
            Select-Object -First 1
    }
    if (-not $cert) {
        throw "No valid code-signing certificate found for $Publisher. Pass -CertThumbprint, set HAZE_SIGN_CERT_THUMBPRINT, or use -SkipSign."
    }

    & $signtool sign /fd SHA256 /sha1 $cert.Thumbprint $package
    if ($LASTEXITCODE -ne 0) { throw 'Package signing failed' }

    $cerPath = Join-Path $output "$baseName.cer"
    Export-Certificate -Cert $cert -FilePath $cerPath -Force | Out-Null

    $installer = @"
@echo off
echo Install the included certificate ($baseName.cer) into Trusted People only if you trust its publisher.
echo Then open the MSIX file to install Haze Unlock.
start "" "%~dp0$baseName.msix"
"@
    $installBat = Join-Path $output 'install.bat'
    Set-Content -LiteralPath $installBat -Value $installer -Encoding Ascii

    $zipPath = Join-Path $output "$baseName.zip"
    Compress-Archive -LiteralPath $package, $cerPath, $installBat -DestinationPath $zipPath -Force
    Write-Host "Created signed release: $package and $zipPath"
} finally {
    Pop-Location
}
