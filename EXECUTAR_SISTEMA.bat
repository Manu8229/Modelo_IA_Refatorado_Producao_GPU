@echo off
REM ============================================================
REM ATALHO PARA O EXECUTAVEL CORRETO
REM ============================================================
REM
REM ATENCAO: O executavel esta em dist\InspecaoVisual\
REM          NAO execute o .exe da pasta build\ (nao funciona)
REM
REM ============================================================

echo.
echo ============================================================
echo   Sistema de Inspecao Visual YOLO - EXECUTAVEL
echo ============================================================
echo.

if not exist "dist\InspecaoVisual\InspecaoVisual.exe" (
    echo ERRO: Executavel nao encontrado!
    echo.
    echo Execute primeiro: pyinstaller qt_gui.spec
    echo.
    pause
    exit /b 1
)

echo Iniciando aplicacao...
echo.
echo Local: dist\InspecaoVisual\InspecaoVisual.exe
echo.

cd /d "%~dp0dist\InspecaoVisual"
start "" "InspecaoVisual.exe"

echo.
echo Aplicacao iniciada!
echo.
echo NOTA: Se a janela nao aparecer, verifique:
echo   - Barra de tarefas (pode estar minimizado)
echo   - Outros monitores
echo   - Antivirus bloqueando
echo.
