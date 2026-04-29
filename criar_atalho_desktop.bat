@echo off
chcp 65001 >nul
:: Cria atalho "Inspecao Visual IA" na Area de Trabalho (usa criar_atalho.ps1)

cd /d "%~dp0"

echo.
echo ========================================
echo  Criando Atalho na Area de Trabalho
echo ========================================
echo.

powershell -ExecutionPolicy Bypass -NoProfile -File "%~dp0criar_atalho.ps1"
if errorlevel 1 (
    echo.
    pause
    exit /b 1
)

echo.
echo ========================================
echo  CONCLUIDO!
echo ========================================
echo.
pause
