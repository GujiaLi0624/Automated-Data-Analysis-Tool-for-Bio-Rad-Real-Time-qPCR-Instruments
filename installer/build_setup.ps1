# Build the installer exe (bundles the app exe as payload).
# Usage: powershell -ExecutionPolicy Bypass -File .\installer\build_setup.ps1

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Definition
$proj = Split-Path -Parent $here
Set-Location $proj

$python = 'python'
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { $python = 'py' }

$app = Join-Path $proj 'dist\qPCR分析程序.exe'
if (-not (Test-Path $app)) { throw "run build.ps1 first to create $app" }

Get-Process -Name 'qPCR分析程序_安装包' -ErrorAction SilentlyContinue | Stop-Process -Force

& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name "qPCR分析程序_安装包" `
    --icon "$proj\icon.ico" `
    --add-data "$app;payload" `
    --exclude-module PyQt5 `
    --exclude-module PyQt6 `
    --exclude-module PySide2 `
    --exclude-module PySide6 `
    --distpath "$proj\dist" `
    --workpath "$proj\build_setup" `
    --specpath "$proj\build_setup" `
    "$here\setup_gui.py"

if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

$exe = Join-Path $proj 'dist\qPCR分析程序_安装包.exe'
$mb = [math]::Round((Get-Item $exe).Length / 1MB, 1)
Write-Host "Setup OK: $exe  ($mb MB)"
