param(
    [string]$OutDir = '',
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'

# Native tools such as uv write normal progress to stderr. With
# ErrorActionPreference=Stop, Windows PowerShell turns that into a terminating
# error, so run native commands with a temporary non-terminating preference and
# check their exit codes explicitly.
function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments
    )
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $FilePath @Arguments
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previous
    }
    if ($exitCode -ne 0) {
        throw "Command failed ($FilePath $($Arguments -join ' ')) with exit code $exitCode"
    }
}

$projectRoot = Split-Path -Parent $PSScriptRoot
$backendSrc = Join-Path $projectRoot 'backend'
if (-not $OutDir) {
    $OutDir = Join-Path $projectRoot 'release\backend'
}
# The smoke test changes directory, so keep every path absolute from here on.
if (-not [System.IO.Path]::IsPathRooted($OutDir)) {
    $OutDir = Join-Path (Get-Location).Path $OutDir
}
$OutDir = [System.IO.Path]::GetFullPath($OutDir)

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw 'uv is required to build a portable Python runtime. Install uv: https://docs.astral.sh/uv/'
}

Write-Output "Ensuring standalone CPython 3.11 via uv..."
Invoke-Native uv python install 3.11 | Out-Null
$pythonExe = (Invoke-Native uv python find 3.11 | Select-Object -First 1).Trim()
if (-not $pythonExe -or -not (Test-Path $pythonExe)) {
    throw "Could not locate uv standalone Python 3.11."
}
$pythonRoot = Split-Path -Parent $pythonExe
Write-Output "Using standalone Python base: $pythonRoot"

if ($Clean -and (Test-Path $OutDir)) {
    Remove-Item -LiteralPath $OutDir -Recurse -Force
}

$runtimeDir = Join-Path $OutDir 'runtime'
if (Test-Path $runtimeDir) {
    Remove-Item -LiteralPath $runtimeDir -Recurse -Force
}
New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null

# Copy relocatable standalone CPython (exclude dev-only headers/tests/static libs to keep bundle fast & compact)
$excludeDirs = @('include', 'libs', '__pycache__', 'test', 'idlelib', 'ensurepip', 'venv')
Get-ChildItem -LiteralPath $pythonRoot | ForEach-Object {
    if ($_.PSIsContainer -and ($excludeDirs -contains $_.Name)) {
        return
    }
    $dest = Join-Path $runtimeDir $_.Name
    Copy-Item -LiteralPath $_.FullName -Destination $dest -Recurse -Force
}
# Strip Lib/test and Lib/__pycache__ if present inside Lib
foreach ($trim in @('Lib\test', 'Lib\ensurepip', 'Lib\idlelib', 'Lib\turtledemo')) {
    $p = Join-Path $runtimeDir $trim
    if (Test-Path $p) {
        Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction SilentlyContinue
    }
}

$runtimePython = Join-Path $runtimeDir 'python.exe'
if (-not (Test-Path $runtimePython)) {
    throw "Portable python.exe missing at $runtimePython"
}
$extManaged = Join-Path $runtimeDir 'Lib\EXTERNALLY-MANAGED'
if (Test-Path $extManaged) {
    Remove-Item -LiteralPath $extManaged -Force
}

Write-Output "Installing KAI backend dependencies into portable runtime..."
Invoke-Native uv pip install --link-mode=copy --python $runtimePython --break-system-packages $backendSrc

# Ensure pywin32 DLLs are side-by-side with python.exe so COM/SAPI5/UIA work on every clean Windows PC
$pywin32Sys = Join-Path $runtimeDir 'Lib\site-packages\pywin32_system32'
if (Test-Path $pywin32Sys) {
    Copy-Item -Path (Join-Path $pywin32Sys '*.dll') -Destination $runtimeDir -Force
}

# Copy kai_backend source cleanly (overriding editable or stale files, stripping __pycache__)
$kaiPkgDest = Join-Path $OutDir 'kai_backend'
if (Test-Path $kaiPkgDest) {
    Remove-Item -LiteralPath $kaiPkgDest -Recurse -Force
}
Copy-Item -Path (Join-Path $backendSrc 'kai_backend') -Destination $kaiPkgDest -Recurse -Force
Get-ChildItem -Path $OutDir -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
if ($OutDir -like '*src-tauri\resources\backend*') {
    $gitkeep = Join-Path $OutDir '.gitkeep'
    if (-not (Test-Path $gitkeep)) {
        New-Item -ItemType File -Path $gitkeep -Force | Out-Null
    }
}

# Pre-generate comtypes UIAutomation wrappers inside portable site-packages so read-only MSIX/Program Files installs never write there
Invoke-Native $runtimePython -B -c "import comtypes.client; comtypes.client.GetModule('UIAutomationCore.dll')" | Out-Null

# Smoke test portable runtime in isolation
Write-Output "Running self-contained portable backend smoke test..."
Push-Location $OutDir
try {
    $env:PYTHONNOUSERSITE = '1'
    $env:PYTHONUTF8 = '1'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    Invoke-Native $runtimePython -B -c "import sys, fastapi, uvicorn, sounddevice, edge_tts, pyttsx3, speech_recognition, vosk, PIL, mss, win32api, uiautomation, kai_backend.main; print('PORTABLE_OK', sys.executable)"
}
finally {
    Pop-Location
}

Write-Output "Portable backend ready at: $OutDir"
