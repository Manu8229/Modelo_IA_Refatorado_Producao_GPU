param(
    [ValidateSet("cu118", "cu126", "cu128")]
    [string]$Cuda = "cu128",
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $Root

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    & $Python -m venv .venv
}

$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
$TorchIndex = "https://download.pytorch.org/whl/$Cuda"

& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip uninstall -y onnxruntime onnxruntime-gpu
& $VenvPython -m pip install torch torchvision torchaudio --index-url $TorchIndex
& $VenvPython -m pip install -r requirements-cuda.txt
& $VenvPython -m pip install -r requirements-build.txt
& $VenvPython tools\check_runtime.py --require-cuda --require-onnx-cuda --require-openpyxl --require-snap7
