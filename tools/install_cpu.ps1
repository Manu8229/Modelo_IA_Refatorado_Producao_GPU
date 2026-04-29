param(
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $Root

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    & $Python -m venv .venv
}

$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"

& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip uninstall -y onnxruntime onnxruntime-gpu
& $VenvPython -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
& $VenvPython -m pip install -r requirements-cpu.txt
& $VenvPython -m pip install -r requirements-build.txt
& $VenvPython tools\check_runtime.py
