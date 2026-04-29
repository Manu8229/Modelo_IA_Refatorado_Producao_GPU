@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" tools\check_runtime.py --require-cuda --require-onnx-cuda --require-openpyxl --require-snap7 --config config.yaml.producao
pause
