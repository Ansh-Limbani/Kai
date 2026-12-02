$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$project = Join-Path $projectRoot 'src\Kai.Desktop\Kai.Desktop.csproj'
$staging = Join-Path $projectRoot 'release-staging'
$release = Join-Path $projectRoot 'release'

dotnet publish $project --configuration Release --runtime win-x64 --self-contained false --output $staging
if ($LASTEXITCODE -ne 0) { throw 'KAI publish failed; the current release was not changed.' }

Get-Process Kai.Desktop -ErrorAction SilentlyContinue | Stop-Process -Force
$waitUntil = (Get-Date).AddSeconds(10)
while ((Get-Process Kai.Desktop -ErrorAction SilentlyContinue) -and (Get-Date) -lt $waitUntil) {
    Start-Sleep -Milliseconds 200
}
New-Item -ItemType Directory -Path $release -Force | Out-Null
$copied = $false
for ($attempt = 1; $attempt -le 10 -and -not $copied; $attempt++) {
    try {
        Copy-Item -Path (Join-Path $staging '*') -Destination $release -Recurse -Force
        $copied = $true
    }
    catch {
        if ($attempt -eq 10) { throw }
        Start-Sleep -Milliseconds 300
    }
}

$runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
New-ItemProperty -Path $runKey -Name 'KAI' -Value ('"{0}" --background' -f (Join-Path $release 'Kai.Desktop.exe')) -PropertyType String -Force | Out-Null
$startMenuPrograms = Join-Path ([Environment]::GetFolderPath('StartMenu')) 'Programs'
New-Item -ItemType Directory -Path $startMenuPrograms -Force | Out-Null
$shortcutPath = Join-Path $startMenuPrograms 'KAI.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = Join-Path $release 'Kai.Desktop.exe'
$shortcut.WorkingDirectory = $release
$shortcut.Description = 'KAI Windows desktop assistant'
$shortcut.Save()
Start-Process -FilePath (Join-Path $release 'Kai.Desktop.exe') -ArgumentList '--background' -WindowStyle Hidden
Write-Output "KAI published and restarted from $release"
