# Cria atalho "Inspecao Visual IA" na Area de Trabalho
# Uso: executar de dentro da pasta do projeto ou: powershell -ExecutionPolicy Bypass -File "C:\caminho\criar_atalho.ps1"

$ErrorActionPreference = "Stop"
$projectDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
$exePath = Join-Path $projectDir "dist\InspecaoVisual\InspecaoVisual.exe"
$workDir = Join-Path $projectDir "dist\InspecaoVisual"

if (-not (Test-Path -LiteralPath $exePath)) {
    Write-Host "AVISO: Executavel ainda nao existe em:" -ForegroundColor Yellow
    Write-Host "  $exePath" -ForegroundColor Yellow
    Write-Host "O atalho sera criado mesmo assim. Gere o .exe com ATUALIZAR_EXECUTAVEL.bat e depois use o atalho." -ForegroundColor Yellow
    echo ""
}

$Desktop = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $Desktop "Inspecao Visual IA.lnk"

$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $exePath
$Shortcut.WorkingDirectory = $workDir
$Shortcut.IconLocation = "$exePath,0"
$Shortcut.Description = "Sistema de Inspecao Visual com YOLO + IA"
$Shortcut.Save()
[System.Runtime.Interopservices.Marshal]::ReleaseComObject($WshShell) | Out-Null

# Criar tambem um .bat na area de trabalho (fallback se o .lnk nao abrir)
$batPath = Join-Path $Desktop "Inspecao Visual IA.bat"
$batContent = "@echo off`r`ncd /d `"$workDir`"`r`nstart `"`" `"$exePath`"`r`n"
[System.IO.File]::WriteAllText($batPath, $batContent, [System.Text.Encoding]::Default)

Write-Host "Atalho criado/atualizado com sucesso!" -ForegroundColor Green
Write-Host "  .lnk: $ShortcutPath" -ForegroundColor Gray
Write-Host "  .bat: $batPath (use este se o atalho nao abrir)" -ForegroundColor Gray
Write-Host "  Alvo: $exePath" -ForegroundColor Gray
