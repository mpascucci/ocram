"""The app in a window of its own (--app-window, and the shortcuts of `ocram shortcuts`): Edge or Chrome started
with --app, no tabs and no address bar, in a browser profile of its own (in the settings folder) so that the
window is its own process: when it closes, the app stops. Without either browser, the default browser's tab."""

import os
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Callable

from . import settings

WINDOW_SIZE = "1400,1000"   # the pages need 1303 px (theme.MIN_WINDOW_PX)
HANDOFF_SECONDS = 3         # a browser that exits sooner handed the window to one already running: not a close


def _windows_browsers() -> list[Path]:
    """Edge first (always there on Windows 10 and 11), then Chrome, in the usual install folders."""
    roots = [os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    tails = [Path("Microsoft/Edge/Application/msedge.exe"), Path("Google/Chrome/Application/chrome.exe")]
    return [Path(r) / t for t in tails for r in roots if r]


MAC_BROWSERS = [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                Path("/Applications/Chromium.app/Contents/MacOS/Chromium")]
LINUX_BROWSERS = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge"]


def find_browser(platform: str = sys.platform) -> str | None:
    """A browser that can open an app window (Chromium-based), or None."""
    if platform == "win32":
        candidates = _windows_browsers()
    elif platform == "darwin":
        candidates = MAC_BROWSERS
    else:
        return next((found for name in LINUX_BROWSERS if (found := shutil.which(name))), None)
    return next((str(p) for p in candidates if p.is_file()), None)


def profile_dir() -> Path:
    """The window's own browser profile, next to the settings (gui.toml): not the user's browser profile."""
    return settings.path().parent / "window"


def app_command(browser: str, url: str, profile: Path) -> list[str]:
    return [browser, f"--app={url}", f"--user-data-dir={profile}", f"--window-size={WINDOW_SIZE}",
            "--no-first-run", "--no-default-browser-check"]


def port_open(port: int, host: str = "127.0.0.1") -> bool:
    """Whether something answers on the port (the app is up, or already running)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex((host, port)) == 0


def wait_for_port(port: int, timeout: float = 30) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if port_open(port):
            return True
        time.sleep(0.2)
    return False


def open_window(url: str) -> subprocess.Popen | None:
    """The app window on `url`; without a browser that can, the default browser (None returned)."""
    browser = find_browser()
    if browser is None:
        print("No Edge or Chrome found for an app window: the app opens in the default browser")
        webbrowser.open(url)
        return None
    profile = profile_dir()
    profile.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(app_command(browser, url, profile), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run_window(url: str, port: int, on_closed: Callable[[], None]) -> None:
    """In a thread of the app: once the app answers, its window; when the window closes, `on_closed` (the app
    stops). A browser that exits at once handed the window to one already running: the app keeps running then."""
    if not wait_for_port(port):
        print(f"The app didn't answer on port {port}: open {url} in a browser")
        return
    started = time.monotonic()
    process = open_window(url)
    if process is None:
        return
    process.wait()
    if time.monotonic() - started < HANDOFF_SECONDS:
        print("The window was handed to a browser already running: the app keeps running (Ctrl+C to stop it)")
        return
    print("The app window was closed: stopping")
    on_closed()
