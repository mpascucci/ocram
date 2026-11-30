"""Desktop and menu shortcuts that start OCRAM in its own window (`ocram shortcuts`, and Settings, GUI settings):
for users who don't open a terminal. Each one runs this Python with `-m ocram gui --app-window` (on Windows
pythonw: no console window), so it follows the environment OCRAM is installed in.

- Windows: OCRam.lnk on the Desktop and in the Start menu's Programs (made by Windows' own WScript.Shell).
- Mac: OCRam.app in ~/Applications (a script in an app bundle), and a link to it on the Desktop.
- Linux: ocram.desktop in ~/.local/share/applications and on the Desktop.

Their icon is the app's (ocram/icons/: .ico, .icns, .png), taken from this installation."""

import platform
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

NAME = "OCRam"
DESCRIPTION = "OCRam: paper exams, graded on your computer"
ARGS = ["-m", "ocram", "gui", "--app-window"]
ICONS = Path(__file__).resolve().parent / "icons"   # the app's icon, package data (ocram/make_icon.py)


@dataclass
class Places:
    """Where the shortcuts go (None: not made there)."""
    desktop: Path | None
    menu: Path | None


def python_for_shortcut(platform: str = sys.platform, executable: str = sys.executable) -> str:
    """The interpreter the shortcut runs: this one; on Windows its pythonw (no console window) when there is one."""
    if platform == "win32":
        windowless = Path(executable).with_name("pythonw.exe")
        if windowless.is_file():
            return str(windowless)
    return executable


def _windows_folder(csidl: int) -> Path:
    """A shell folder of this user (the Desktop may be redirected, to OneDrive say: asked to Windows)."""
    import ctypes
    buf = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf)
    return Path(buf.value)


def _linux_desktop() -> Path:
    try:
        out = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True, timeout=5).stdout.strip()
        if out:
            return Path(out)
    except (OSError, subprocess.SubprocessError):
        pass
    return Path.home() / "Desktop"


def default_places(platform: str = sys.platform) -> Places:
    if platform == "win32":
        return Places(_windows_folder(0x10), _windows_folder(0x02))   # CSIDL_DESKTOPDIRECTORY, CSIDL_PROGRAMS
    if platform == "darwin":
        return Places(Path.home() / "Desktop", Path.home() / "Applications")
    return Places(_linux_desktop(), Path.home() / ".local" / "share" / "applications")


def file_name(platform: str = sys.platform) -> str:
    return {"win32": f"{NAME}.lnk", "darwin": f"{NAME}.app"}.get(platform, "ocram.desktop")


def desktop_entry(python: str) -> str:
    """The Linux shortcut (freedesktop .desktop file)."""
    return ("[Desktop Entry]\nType=Application\nName=OCRam\n"
            f"Comment={DESCRIPTION}\nExec=\"{python}\" {' '.join(ARGS)}\nIcon={ICONS / 'ocram.png'}\n"
            "Terminal=false\nCategories=Education;Office;\n")


def log_path() -> Path:
    """ocram.log in the settings folder, as `log_without_console` writes it on Windows."""
    from .gui import settings
    return settings.path().parent / "ocram.log"


def mac_script(python: str, log: Path, machine: str | None = None) -> str:
    """The Mac app bundle's executable. Started from the Dock or Finder, its output goes to /dev/null (not None,
    so `log_without_console` doesn't catch it): the script sends it to `log` instead. A script isn't a Mach-O, so
    macOS may run it under Rosetta (x86_64) on Apple Silicon, and a universal python then can't load the venv's
    arm64 packages: `arch` starts python as `machine`, the architecture of the python making the shortcut."""
    folder, log = shlex.quote(str(log.parent)), shlex.quote(str(log))
    machine = machine or platform.machine()
    return (f"#!/bin/sh\nmkdir -p {folder}\n"
            f"exec /usr/bin/arch -{machine} \"{python}\" {' '.join(ARGS)} >{log} 2>&1\n")


MAC_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>OCRam</string>
  <key>CFBundleIdentifier</key><string>org.ocram.launcher</string>
  <key>CFBundleExecutable</key><string>OCRam</string>
  <key>CFBundleIconFile</key><string>ocram</string>
  <key>CFBundlePackageType</key><string>APPL</string>
</dict></plist>
"""


def _ps_quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _make_windows(paths: list[Path], python: str) -> None:
    lines = ["$w = New-Object -ComObject WScript.Shell"]
    for path in paths:
        lines += [f"$s = $w.CreateShortcut({_ps_quote(str(path))})", f"$s.TargetPath = {_ps_quote(python)}",
                  f"$s.Arguments = {_ps_quote(' '.join(ARGS))}", f"$s.WorkingDirectory = {_ps_quote(str(Path.home()))}",
                  f"$s.Description = {_ps_quote(DESCRIPTION)}",
                  f"$s.IconLocation = {_ps_quote(str(ICONS / 'ocram.ico') + ',0')}", "$s.Save()"]
    done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "; ".join(lines)],
                          capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise OSError(f"the shortcuts couldn't be made: {done.stderr.strip() or done.stdout.strip()}")


def _make_mac(app: Path, python: str) -> None:
    (app / "Contents" / "MacOS").mkdir(parents=True, exist_ok=True)
    (app / "Contents" / "Resources").mkdir(parents=True, exist_ok=True)
    (app / "Contents" / "Info.plist").write_text(MAC_PLIST, encoding="utf-8")
    (app / "Contents" / "Resources" / "ocram.icns").write_bytes((ICONS / "ocram.icns").read_bytes())   # CFBundleIconFile
    script = app / "Contents" / "MacOS" / NAME
    script.write_text(mac_script(python, log_path()), encoding="utf-8")
    script.chmod(0o755)


def create(places: Places | None = None, platform: str = sys.platform, python: str | None = None) -> list[Path]:
    """Make the shortcuts (replacing those already there); returns their paths."""
    places = places or default_places(platform)
    python = python or python_for_shortcut(platform)
    name = file_name(platform)
    dirs = [d for d in (places.desktop, places.menu) if d is not None]
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)
    paths = [d / name for d in dirs]
    for old in existing(places, platform):   # deleted, not overwritten: on a case-insensitive disk (Mac, Windows)
        _remove(old)                         # writing over OCRAM.app would keep that spelling, not NAME's
    if platform == "win32":
        _make_windows(paths, python)
    elif platform == "darwin":   # the app in Applications; on the Desktop a link to it
        app = (places.menu or places.desktop) / name
        _make_mac(app, python)
        if places.menu and places.desktop:
            (places.desktop / name).symlink_to(app)
    else:
        for p in paths:
            p.write_text(desktop_entry(python), encoding="utf-8")
            p.chmod(0o755)
    return paths


def existing(places: Places | None = None, platform: str = sys.platform) -> list[Path]:
    places = places or default_places(platform)
    name = file_name(platform)
    return [d / name for d in (places.desktop, places.menu) if d is not None and ((d / name).exists() or (d / name).is_symlink())]


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        import shutil
        shutil.rmtree(path)
    else:
        path.unlink()


def remove(places: Places | None = None, platform: str = sys.platform) -> list[Path]:
    """Delete the shortcuts made by `create`; returns those deleted."""
    found = existing(places, platform)
    for p in found:
        _remove(p)
    return found
