"""The install and uninstall lines (install.sh, install.ps1, uninstall.sh, uninstall.ps1 at the repository's root):
their syntax, and the lines the README gives match the scripts' own. A real run installs uv and makes shortcuts
outside the project: done by hand, not here."""

import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ["install.sh", "uninstall.sh", "install.ps1", "uninstall.ps1"]


def paste_line(script: str) -> str:
    """The line to paste, as the script's header comment gives it."""
    lines = (ROOT / script).read_text(encoding="utf-8").splitlines()
    (line,) = [l.strip("# ").strip() for l in lines[:12] if "raw.githubusercontent.com" in l]
    return line


@pytest.mark.parametrize("script", SCRIPTS)
def test_the_readme_gives_each_scripts_line(script):
    line = paste_line(script)
    assert f"/main/{script}" in line
    assert line in (ROOT / "README.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("script", SCRIPTS)
def test_scripts_are_lf(script):
    assert b"\r\n" not in (ROOT / script).read_bytes()   # sh fails on CR; .ps1 is fine either way, kept LF


@pytest.mark.parametrize("script", ["install.sh", "uninstall.sh"])
def test_sh_syntax(script):
    subprocess.run(["sh", "-n", str(ROOT / script)], check=True)


@pytest.mark.parametrize("script", ["install.ps1", "uninstall.ps1"])
def test_powershell_syntax(script):
    shell = shutil.which("pwsh") or shutil.which("powershell")
    if shell is None:
        pytest.skip("no PowerShell here")
    check = (f"$e = $null; [System.Management.Automation.Language.Parser]::ParseFile('{ROOT / script}', "
             "[ref]$null, [ref]$e) > $null; if ($e) { $e | ForEach-Object { $_.ToString() }; exit 1 }")
    done = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", check], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_installed_python_is_one_ocram_supports():
    """Both installers ask uv for the same Python, within pyproject's requires-python."""
    wanted = {re.search(r"PYTHON\s*=\s*['\"]([\d.]+)['\"]", (ROOT / s).read_text(encoding="utf-8"),
                        re.IGNORECASE).group(1) for s in ("install.sh", "install.ps1")}
    assert len(wanted) == 1
    minimum = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["requires-python"]
    version = tuple(int(n) for n in wanted.pop().split("."))
    assert version >= tuple(int(n) for n in minimum.removeprefix(">=").split("."))


def test_the_uninstaller_keeps_exam_folders_and_asks_for_settings():
    for script in ("uninstall.sh", "uninstall.ps1"):
        text = (ROOT / script).read_text(encoding="utf-8")
        assert "exam working folders were not touched" in text
        assert "[y/N]" in text
    assert "</dev/tty" in (ROOT / "uninstall.sh").read_text(encoding="utf-8")   # not the pipe: the terminal
