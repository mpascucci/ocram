# OCRam uninstaller for Windows: the shortcuts, OCRam itself, and (if you say yes) its settings folder.
# uv and Ollama are kept (other programs may use them): the commands to remove them are printed at the end.
# Exam working folders are never touched. Paste in PowerShell:
#
#   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/mpascucci/ocram/main/uninstall.ps1 | iex"
& {
    $ErrorActionPreference = 'Stop'
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    $Settings = Join-Path $env:APPDATA 'ocram'   # ocram/gui/settings.py: %APPDATA%\ocram

    try {
        $ToolPython = $null
        if (Get-Command uv -ErrorAction SilentlyContinue) {
            $ToolPython = Join-Path (& uv tool dir) 'ocram\Scripts\python.exe'
        }
        if ($ToolPython -and (Test-Path $ToolPython)) {
            & $ToolPython -m ocram shortcuts --remove
            if ($LASTEXITCODE -ne 0) { Write-Host '(the shortcuts couldn''t be removed)' }
            & uv tool uninstall ocram
            if ($LASTEXITCODE -ne 0) { throw 'uv couldn''t uninstall OCRam: close the OCRam window and try again' }
            Write-Host 'OCRam uninstalled.'
        } else {
            Write-Host 'OCRam isn''t installed with uv on this computer. If you installed it with pip:'
            Write-Host '  python -m ocram shortcuts --remove   then   python -m pip uninstall ocram'
        }

        if (Test-Path $Settings) {
            $Answer = Read-Host "Delete the settings folder $Settings (settings, calibration, the app window's browser profile)? [y/N]"
            if ($Answer -match '^(y|yes)$') {
                Remove-Item -Recurse -Force $Settings
                Write-Host "Deleted $Settings"
            } else {
                Write-Host "Kept $Settings"
            }
        }

        Write-Host ''
        Write-Host 'Your exam working folders were not touched.'
        Write-Host 'uv and Ollama were kept. To remove uv too:'
        Write-Host '  uv cache clean; Remove-Item -Recurse -Force "$(uv python dir)", "$(uv tool dir)"; Remove-Item "$env:USERPROFILE\.local\bin\uv*.exe"'
        Write-Host 'Ollama and its models: uninstall Ollama in Settings > Apps, then delete the folder .ollama in your user folder.'
    } catch {
        Write-Host "OCRam uninstaller: $($_.Exception.Message)" -ForegroundColor Red
    }
}
