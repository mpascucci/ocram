# OCRam installer for Windows: uv (if missing), then OCRam from its latest GitHub release in an environment of
# its own, then the desktop and Start menu shortcuts. No admin rights needed. Paste in PowerShell:
#
#   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/mpascucci/ocram/main/install.ps1 | iex"
#
# The same line again updates OCRam. $env:OCRAM_VERSION = "v0.1.0" (before it) pins a release; $env:OCRAM_SOURCE
# = <folder or URL> installs that instead (e.g. a local copy of the repository). The internet is needed only here:
# the app itself works offline. Uninstall: uninstall.ps1, next to this file.
& {
    $ErrorActionPreference = 'Stop'
    $Repo = 'mpascucci/ocram'
    $Python = '3.13'   # the version the tests run with; uv downloads it; the computer's own only if that fails
    $Manual = "https://github.com/$Repo/blob/main/CONTRIBUTING.md#install-from-the-source"

    function Fail($Message) { throw "OCRam installer: $Message" }

    try {
        $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"   # where uv installs itself and its tools
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
            Write-Host 'Installing uv, the Python installer OCRam uses (astral.sh/uv)...'
            powershell -ExecutionPolicy ByPass -c 'irm https://astral.sh/uv/install.ps1 | iex'
        }
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
            Fail 'uv was installed but can''t be found: open a new PowerShell and paste the line again'
        }
        try { $null = & uv --version } catch {
            Fail "uv can't run on this computer (programs blocked by its administrators?): install OCRam by hand, $Manual"
        }

        if ($env:OCRAM_SOURCE) {
            $Source = $env:OCRAM_SOURCE
        } else {
            $Tag = $env:OCRAM_VERSION
            if (-not $Tag) {
                try { $Tag = (Invoke-RestMethod "https://api.github.com/repos/$Repo/releases/latest").tag_name } catch {
                    Fail "no OCRam release found on https://github.com/$Repo/releases"
                }
            }
            $Source = "https://github.com/$Repo/archive/refs/tags/$Tag.zip"
        }

        Write-Host "Installing OCRam from $Source ..."
        $Spec = if (Test-Path -PathType Container $Source) { $Source } else { "ocram @ $Source" }
        & uv tool install --force --managed-python --python $Python $Spec
        if ($LASTEXITCODE -ne 0) {
            # some computers block the Python uv downloads: use one already installed (e.g. from python.org)
            Write-Host "Trying again with the Python $Python installed on this computer..."
            & uv tool install --force --no-managed-python --python $Python $Spec
        }
        if ($LASTEXITCODE -ne 0) { Fail "uv couldn't install OCRam (the messages above say why). If they say 'Access is denied' or that no Python was found, install Python $Python from https://www.python.org/downloads/ and paste the line again" }

        # the shortcuts, made by OCRam's own Python (they start the app with it; no .exe launcher, which some
        # computers block)
        $ToolPython = Join-Path (& uv tool dir) 'ocram\Scripts\python.exe'
        & $ToolPython -m ocram shortcuts
        if ($LASTEXITCODE -ne 0) { Fail 'OCRam is installed but its shortcuts couldn''t be made' }

        Write-Host ''
        Write-Host 'OCRam is installed: open it from the OCRam icon on the Desktop or in the Start menu.'
        Write-Host 'For the offline AI features (identifying students, transcribing answers), install Ollama:'
        Write-Host '  https://ollama.com/download   (then the app''s setup wizard downloads a model)'
        Write-Host 'To update OCRam, paste the same line again. To uninstall it:'
        Write-Host "  powershell -ExecutionPolicy ByPass -c `"irm https://raw.githubusercontent.com/$Repo/main/uninstall.ps1 | iex`""
    } catch {
        Write-Host $_.Exception.Message -ForegroundColor Red
    }
}
