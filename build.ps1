# 打包为单文件 Windows exe（PyInstaller）
# 用法（PowerShell）：
#   powershell -ExecutionPolicy Bypass -File .\build.ps1

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $root

# 优先使用 PATH 中的 python，找不到则回退到 py 启动器
$python = 'python'
if (-not (Get-Command python -ErrorAction SilentlyContinue)) { $python = 'py' }

Write-Host "Python: $python"
& $python -c "import matplotlib, numpy, PIL, PyInstaller; print('dependencies OK')"
if ($LASTEXITCODE -ne 0) {
    throw "缺少依赖，请先执行： $python -m pip install -r requirements.txt pyinstaller"
}

& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name "qPCR分析程序" `
    --icon "$root\icon.ico" `
    --hidden-import matplotlib.backends.backend_agg `
    --hidden-import matplotlib.pyplot `
    --hidden-import PIL.ImageTk `
    --hidden-import PIL.ImageGrab `
    --exclude-module PyQt5 `
    --exclude-module PyQt6 `
    --exclude-module PySide2 `
    --exclude-module PySide6 `
    --exclude-module IPython `
    --exclude-module notebook `
    --exclude-module pytest `
    --distpath "$root\dist" `
    --workpath "$root\build" `
    --specpath "$root\build" `
    "$root\main.py"

if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

$exe = Join-Path $root 'dist\qPCR分析程序.exe'
if (Test-Path $exe) {
    $mb = [math]::Round((Get-Item $exe).Length / 1MB, 1)
    Write-Host "Build OK: $exe  ($mb MB)"
} else {
    throw "Output exe not found"
}
