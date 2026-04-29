@echo off
chcp 65001 >nul
REM ============================================================
REM  Atualiza o executável (InspecaoVisual.exe) com o código atual
REM  e verifica que todos os componentes estão empacotados.
REM ============================================================

cd /d "%~dp0"

echo.
echo ============================================================
echo   ATUALIZAR EXECUTÁVEL - Sistema de Inspeção Visual IA
echo ============================================================
echo.

REM Usar .venv do projeto (obrigatório para garantir todos os pacotes)
set PYTHON_CMD=
if exist ".venv\Scripts\python.exe" (
    set "PYTHON_CMD=.venv\Scripts\python.exe"
    echo [OK] Usando Python do ambiente virtual: .venv
) else (
    echo [ERRO] Ambiente virtual .venv não encontrado!
    echo   Crie com: python -m venv .venv
    echo   Ative e instale: pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)
echo.

echo [1/3] Gerando executável com PyInstaller...
echo.
"%PYTHON_CMD%" -m PyInstaller qt_gui.spec --noconfirm
if errorlevel 1 (
    echo.
    echo ERRO: Falha no build. Verifique se PyInstaller está instalado:
    echo   .venv\Scripts\pip.exe install pyinstaller
    echo.
    pause
    exit /b 1
)

echo.
echo [2/3] Verificando build...
echo.
"%PYTHON_CMD%" verify_build.py --fix
if errorlevel 2 (
    echo.
    echo AVISO: Build concluído com avisos. Verifique acima.
) else if errorlevel 1 (
    echo.
    echo ERRO: Verificação falhou! Componentes faltando no build.
    echo   Corrija os problemas acima antes de distribuir.
    echo.
    pause
    exit /b 1
)

echo.
echo [3/3] Executável atualizado em: dist\InspecaoVisual\InspecaoVisual.exe
echo.

REM Atualizar atalho na área de trabalho (aponta para o mesmo .exe, já atualizado)
echo Deseja atualizar o atalho na Área de Trabalho? (S/N)
set /p R="Resposta: "
if /i "%R%"=="S" (
    call "%~dp0criar_atalho_desktop.bat"
) else (
    echo Para criar/atualizar o atalho depois, execute: criar_atalho_desktop.bat
)

echo.
echo ============================================================
echo   CONCLUÍDO. O .exe na pasta dist foi atualizado.
echo   O atalho da área de trabalho (se existir) já aponta para ele.
echo ============================================================
echo.
pause
