param(
    [string]$Version = '1.2.0.0',
    [string]$PackageName = $(if ($env:KAI_MSIX_NAME) { $env:KAI_MSIX_NAME } else { 'Haxiontech.KAIDesktop' }),
    [string]$Publisher = $(if ($env:KAI_MSIX_PUBLISHER) { $env:KAI_MSIX_PUBLISHER } else { 'CN=3FF55681-A415-428E-BE9B-AA6E522633DF' }),
    [string]$PublisherDisplayName = $(if ($env:KAI_MSIX_PUBLISHER_DISPLAY) { $env:KAI_MSIX_PUBLISHER_DISPLAY } else { 'Haxiontech' }),
    [string]$ReleaseDir = '',
    [switch]$CreateDevSignedCopy
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if (-not $ReleaseDir) {
    $ReleaseDir = Join-Path $projectRoot 'release'
}

$exePath = Join-Path $ReleaseDir 'kai-desktop.exe'
$backendDir = Join-Path $ReleaseDir 'backend'
$runtimePython = Join-Path $backendDir 'runtime\python.exe'
if (-not (Test-Path $exePath)) { throw "Missing $exePath. Build release first." }
if (-not (Test-Path $runtimePython)) { throw "Missing portable Python runtime at $runtimePython." }

function Find-SdkTool([string]$toolName) {
    $cmd = Get-Command $toolName -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $kitsRoot = 'C:\Program Files (x86)\Windows Kits\10\bin'
    if (Test-Path $kitsRoot) {
        $match = Get-ChildItem -Path $kitsRoot -Directory | Sort-Object Name -Descending | ForEach-Object {
            $cand = Join-Path $_.FullName "x64\$toolName"
            if (Test-Path $cand) { $cand }
        } | Select-Object -First 1
        if ($match) { return $match }
    }
    throw "Windows SDK tool '$toolName' not found. Install Windows 10/11 SDK."
}

$makeappx = Find-SdkTool 'makeappx.exe'
$signtool = Find-SdkTool 'signtool.exe'

$staging = Join-Path $projectRoot 'release-staging\msix'
if (Test-Path $staging) { Remove-Item -LiteralPath $staging -Recurse -Force }
New-Item -ItemType Directory -Path $staging -Force | Out-Null

Write-Output "Staging MSIX payload from $ReleaseDir..."
Copy-Item -Path $exePath -Destination (Join-Path $staging 'kai-desktop.exe') -Force
$wv2 = Join-Path $ReleaseDir 'WebView2Loader.dll'
if (Test-Path $wv2) {
    Copy-Item -Path $wv2 -Destination (Join-Path $staging 'WebView2Loader.dll') -Force
}
Copy-Item -Path $backendDir -Destination (Join-Path $staging 'backend') -Recurse -Force
if (Test-Path (Join-Path $ReleaseDir 'README.md')) {
    Copy-Item -Path (Join-Path $ReleaseDir 'README.md') -Destination $staging -Force
}
if (Test-Path (Join-Path $ReleaseDir 'LICENSE')) {
    Copy-Item -Path (Join-Path $ReleaseDir 'LICENSE') -Destination $staging -Force
}

$assetsDir = Join-Path $staging 'Assets'
& $runtimePython (Join-Path $PSScriptRoot 'generate_store_assets.py') (Join-Path $projectRoot 'src-tauri\icons\icon.png') $assetsDir
if ($LASTEXITCODE -ne 0) { throw 'Failed to generate Microsoft Store MSIX assets.' }

$templatePath = Join-Path $projectRoot 'packaging\msix\AppxManifest.xml.template'
$manifestText = Get-Content -LiteralPath $templatePath -Raw
$manifestText = $manifestText.Replace('__PACKAGE_NAME__', $PackageName).Replace('__PUBLISHER__', $Publisher).Replace('__PUBLISHER_DISPLAY_NAME__', $PublisherDisplayName).Replace('__VERSION__', $Version)
Set-Content -LiteralPath (Join-Path $staging 'AppxManifest.xml') -Value $manifestText -Encoding UTF8

$msixOut = Join-Path $ReleaseDir 'KAI-Desktop-Windows-x64.msix'
if (Test-Path $msixOut) { Remove-Item -LiteralPath $msixOut -Force }

Write-Output "Packing MSIX with $makeappx..."
& $makeappx pack /d $staging /p $msixOut /o
if ($LASTEXITCODE -ne 0) { throw 'makeappx pack failed.' }
Write-Output "Microsoft Store MSIX ready: $msixOut"

if ($CreateDevSignedCopy) {
    $sideloadMsix = Join-Path $ReleaseDir 'KAI-Desktop-Windows-x64-sideload.msix'
    Copy-Item -LiteralPath $msixOut -Destination $sideloadMsix -Force
    $cerPath = Join-Path $ReleaseDir 'KAI-DevTest.cer'
    $cert = Get-ChildItem Cert:\CurrentUser\My | Where-Object { $_.Subject -eq $Publisher } | Select-Object -First 1
    if (-not $cert) {
        $cert = New-SelfSignedCertificate -Type Custom -Subject $Publisher -KeyUsage DigitalSignature -FriendlyName 'KAI Desktop Dev Sideload' -CertStoreLocation 'Cert:\CurrentUser\My' -TextExtension @('2.5.29.37={text}1.3.6.1.5.5.7.3.3', '2.5.29.19={text}')
    }
    Export-Certificate -Cert $cert -FilePath $cerPath -Force | Out-Null
    & $signtool sign /fd SHA256 /sha1 $cert.Thumbprint $sideloadMsix
    if ($LASTEXITCODE -ne 0) { throw 'signtool failed for sideload MSIX.' }
    Write-Output "Dev-signed sideload MSIX ready: $sideloadMsix (trust cert: $cerPath)"
}
