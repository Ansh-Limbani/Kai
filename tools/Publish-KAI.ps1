$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$frontendDir = Join-Path $projectRoot 'frontend'
$tauriManifest = Join-Path $projectRoot 'src-tauri\Cargo.toml'
$targetRelease = Join-Path $projectRoot 'src-tauri\target\release'
$release = Join-Path $projectRoot 'release'

Write-Output 'Building KAI React frontend...'
Push-Location $frontendDir
try {
    npm run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
}
finally {
    Pop-Location
}

Write-Output 'Building KAI Tauri desktop shell (release)...'
if ($env:SSL_CERT_FILE -and -not $env:CARGO_HTTP_CAINFO) {
    $env:CARGO_HTTP_CAINFO = $env:SSL_CERT_FILE
    $env:CARGO_HTTP_CHECK_REVOKE = 'false'
}
cargo build --release --manifest-path $tauriManifest
if ($LASTEXITCODE -ne 0) { throw 'Tauri release build failed.' }

$exeSource = Join-Path $targetRelease 'kai-desktop.exe'
if (-not (Test-Path $exeSource)) { throw "Expected executable missing: $exeSource" }

Write-Output 'Stopping running KAI instances...'
Get-Process -Name 'Kai.Desktop','kai-desktop' -ErrorAction SilentlyContinue | Stop-Process -Force
$waitUntil = (Get-Date).AddSeconds(10)
while ((Get-Process -Name 'Kai.Desktop','kai-desktop' -ErrorAction SilentlyContinue) -and (Get-Date) -lt $waitUntil) {
    Start-Sleep -Milliseconds 200
}

New-Item -ItemType Directory -Path $release -Force | Out-Null
# Remove legacy .NET MVP binaries from release folder so only the native desktop app remains
Get-ChildItem -Path $release -ErrorAction SilentlyContinue | Where-Object {
    $_.Name -like 'Kai.*' -or $_.Name -like 'System.*' -or $_.Name -eq 'runtimes'
} | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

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
$shortcut.Description = 'KAI Windows Desktop Companion & AI Assistant'
$shortcut.Save()

Start-Process -FilePath (Join-Path $release 'kai-desktop.exe') -ArgumentList '--background'
Write-Output "KAI published and launched from $release\kai-desktop.exe"
