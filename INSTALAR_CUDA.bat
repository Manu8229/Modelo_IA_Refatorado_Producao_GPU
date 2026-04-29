@echo off
cd /d "%~dp0"
set CUDA_FLAVOR=%~1
if "%CUDA_FLAVOR%"=="" set CUDA_FLAVOR=cu128
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install_cuda.ps1" -Cuda "%CUDA_FLAVOR%"
pause
