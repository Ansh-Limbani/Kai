param(
    [switch]$NoLaunch,
    [switch]$SkipInstaller
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$frontendDir = Join-Path $projectRoot 'frontend'
$tauriManifest = Join-Path $projectRoot 'src-tauri\Cargo.toml'
$tauriResourcesBackend = Join-Path $projectRoot 'src-tauri\resources\backend'
$targetRelease = Join-Path $projectRoot 'src-tauri\target\release'
$release = Join-Path $projectRoot 'release'
$bundleBackend = Join-Path $release 'backend'

Write-Output 'Stopping running KAI instances...'
Get-Process -Name 'Kai.Desktop','kai-desktop' -ErrorAction SilentlyContinue | Stop-Process -Force
$waitUntil = (Get-Date).AddSeconds(10)
while ((Get-Process -Name 'Kai.Desktop','kai-desktop' -ErrorAction SilentlyContinue) -and (Get-Date) -lt $waitUntil) {
    Start-Sleep -Milliseconds 200
}

Write-Output 'Building self-contained portable Python backend...'
& (Join-Path $PSScriptRoot 'Build-PortableBackend.ps1') -OutDir $tauriResourcesBackend -Clean
if ($LASTEXITCODE -ne 0) { throw 'Portable backend build failed.' }

if ($env:SSL_CERT_FILE -and -not $env:CARGO_HTTP_CAINFO) {
    $env:CARGO_HTTP_CAINFO = $env:SSL_CERT_FILE
    $env:CARGO_HTTP_CHECK_REVOKE = 'false'
}

Write-Output 'Building KAI frontend & Tauri desktop shell...'
Push-Location $frontendDir
try {
    npm run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
}
finally {
    Pop-Location
}

$nsisBuiltByTauri = $false
if ($SkipInstaller) {
    cargo build --release --manifest-path $tauriManifest
    if ($LASTEXITCODE -ne 0) { throw 'Tauri release build failed.' }
} else {
    Push-Location $projectRoot
    try {
        $tauriBin = Join-Path $frontendDir 'node_modules\.bin\tauri.cmd'
        if (Test-Path $tauriBin) {
            & $tauriBin build --bundles nsis
            if ($LASTEXITCODE -eq 0) {
                $nsisBuiltByTauri = $true
            } else {
                Write-Warning 'Tauri NSIS bundler returned non-zero (likely offline/proxy TLS). Falling back to cargo release + local makensis.exe.'
                cargo build --release --manifest-path $tauriManifest
                if ($LASTEXITCODE -ne 0) { throw 'Tauri release build failed.' }
            }
        } else {
            cargo build --release --manifest-path $tauriManifest
            if ($LASTEXITCODE -ne 0) { throw 'Tauri release build failed.' }
        }
    }
    finally {
        Pop-Location
    }
}

$exeSource = Join-Path $targetRelease 'kai-desktop.exe'
if (-not (Test-Path $exeSource)) { throw "Expected executable missing: $exeSource" }

New-Item -ItemType Directory -Path $release -Force | Out-Null
# Remove legacy .NET MVP binaries and old .venv/staging artifacts from release folder
Get-ChildItem -Path $release -ErrorAction SilentlyContinue | Where-Object {
    $_.Name -like 'Kai.*' -or $_.Name -like 'System.*' -or $_.Name -eq 'runtimes' -or $_.Name -like '*.msix' -or $_.Name -like '*.cer' -or $_.Name -like 'KAI-Setup-*.exe'
} | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

if (Test-Path $bundleBackend) { Remove-Item -LiteralPath $bundleBackend -Recurse -Force }
Copy-Item -Path $tauriResourcesBackend -Destination $bundleBackend -Recurse -Force
Copy-Item -Path (Join-Path $projectRoot 'README.md') -Destination $release -Force
Copy-Item -Path (Join-Path $projectRoot 'LICENSE') -Destination $release -Force

$copied = $false
for ($attempt = 1; $attempt -le 12 -and -not $copied; $attempt++) {
    try {
        Copy-Item -Path $exeSource -Destination (Join-Path $release 'kai-desktop.exe') -Force
        $copied = $true
    }
    catch {
        if ($attempt -eq 12) { throw }
        Start-Sleep -Milliseconds 400
    }
}
$wv2 = Join-Path $targetRelease 'WebView2Loader.dll'
if (Test-Path $wv2) {
    Copy-Item -Path $wv2 -Destination (Join-Path $release 'WebView2Loader.dll') -Force
}

# Create clean Portable ZIP (before copying MSIX/NSIS outputs into release/)
$zipPath = Join-Path $projectRoot 'release\KAI-Desktop-Windows.zip'
if (Test-Path $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
Compress-Archive -Path (Join-Path $release '*') -DestinationPath $zipPath -CompressionLevel Optimal

# Build/copy NSIS installer
$tauriConf = Get-Content -LiteralPath (Join-Path $projectRoot 'src-tauri\tauri.conf.json') -Raw | ConvertFrom-Json
$nsisDir = Join-Path $targetRelease 'bundle\nsis'
$nsisOut = Join-Path $release 'KAI-Setup-Windows-x64.exe'
if ($nsisBuiltByTauri -and (Test-Path $nsisDir)) {
    $nsisExe = Get-ChildItem -Path $nsisDir -Filter '*-setup.exe' | Select-Object -First 1
    if ($nsisExe) {
        Copy-Item -LiteralPath $nsisExe.FullName -Destination $nsisOut -Force
    }
} elseif (-not $SkipInstaller) {
    $makensis = @(
        (Get-Command makensis.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue),
        (Join-Path $env:LOCALAPPDATA 'tauri\NSIS\makensis.exe'),
        'C:\Program Files (x86)\NSIS\makensis.exe'
    ) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
    if ($makensis) {
        $nsiScript = Join-Path $projectRoot 'packaging\nsis\kai-installer.nsi'
        Write-Output "Building Windows NSIS installer via $makensis..."
        & $makensis "/DVERSION=$($tauriConf.version)" "/DSOURCE_DIR=$release" "/DOUT_FILE=$nsisOut" "/DICON_FILE=$(Join-Path $projectRoot 'src-tauri\icons\icon.ico')" $nsiScript
        if ($LASTEXITCODE -ne 0) { throw 'NSIS installer build failed.' }
    } else {
        Write-Warning 'makensis.exe not found; skipping Windows installer .exe.'
        $nsisOut = $null
    }
} else {
    $nsisOut = $null
}

# Build Microsoft Store MSIX + dev sideload MSIX
$msixVer = "$($tauriConf.version).0"
& (Join-Path $PSScriptRoot 'Build-MSIX.ps1') -Version $msixVer -ReleaseDir $release -CreateDevSignedCopy
if ($LASTEXITCODE -ne 0) { throw 'MSIX build failed.' }

$runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$existingRun = Get-ItemProperty -Path $runKey -Name 'KAI' -ErrorAction SilentlyContinue
if ($existingRun) {
    New-ItemProperty -Path $runKey -Name 'KAI' -Value ('"{0}" --background' -f (Join-Path $release 'kai-desktop.exe')) -PropertyType String -Force | Out-Null
}

$startMenuPrograms = Join-Path ([Environment]::GetFolderPath('StartMenu')) 'Programs'
New-Item -ItemType Directory -Path $startMenuPrograms -Force | Out-Null
$shortcutPath = Join-Path $startMenuPrograms 'KAI.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = Join-Path $release 'kai-desktop.exe'
$shortcut.WorkingDirectory = $release
$shortcut.IconLocation = Join-Path $projectRoot 'src-tauri\icons\icon.ico'
$shortcut.Description = 'KAI Desktop Companion, Voice Assistant & AI Studio'
$shortcut.Save()

if (-not $NoLaunch) {
    Start-Process -FilePath (Join-Path $release 'kai-desktop.exe') -ArgumentList '--background'
}
Write-Output "KAI published from $release\kai-desktop.exe"
Write-Output "Portable ZIP: $zipPath"
if ($nsisOut) { Write-Output "Windows Installer: $nsisOut" }
Write-Output "Microsoft Store MSIX: $(Join-Path $release 'KAI-Desktop-Windows-x64.msix')"
