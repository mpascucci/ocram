"""The app in a window of its own (--app-window, and the shortcuts of `ocram shortcuts`): Edge or Chrome started
with --app, no tabs and no address bar, in a browser profile of its own (in the settings folder) so that the
window is its own process: when it closes, the app stops. Without either browser, the default browser's tab.
On the Mac a browser keeps running after its last window closes, so the app also stops when no page has been
connected for IDLE_SECONDS (`stop_when_idle`)."""

import asyncio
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

WINDOW_SIZE = "1400,1000"   # the pages need 1283 px (theme.MIN_WINDOW_PX)
HANDOFF_SECONDS = 3         # a browser that exits sooner handed the window to one already running: not a close
IDLE_SECONDS = 5            # no page this long: the window was closed (a reload or another page reconnects sooner)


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


_window: subprocess.Popen | None = None   # the browser started by run_window, quit by close_window


def close_window() -> None:
    """When the app stops: quit the browser of its window if it still runs. On the Mac it outlives its last window
    and stays in the Dock, where a click opens an empty browser window; elsewhere it has already exited."""
    if _window is not None and _window.poll() is None:
        _window.terminate()
        try:
            _window.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _window.kill()


def run_window(url: str, port: int, on_closed: Callable[[], None]) -> None:
    """In a thread of the app: once the app answers, its window; when the window closes, `on_closed` (the app
    stops). A browser that exits at once handed the window to one already running: the app keeps running then."""
    if not wait_for_port(port):
        print(f"The app didn't answer on port {port}: open {url} in a browser")
        return
    global _window
    started = time.monotonic()
    process = _window = open_window(url)
    if process is None:
        return
    process.wait()
    if time.monotonic() - started < HANDOFF_SECONDS:
        print(f"The window was handed to a browser already running: the app stops {IDLE_SECONDS} s after its "
              "window closes")
        return
    print("The app window was closed: stopping")
    on_closed()


class IdleStop:
    """Whether the app window is gone, from the server's side: once a page has connected, no page connected for
    `grace` seconds. Before the first connection the window is still opening: never idle. A paired tablet is a
    page too, so grading on it keeps the app running."""

    def __init__(self, connected: Callable[[], bool], grace: float = IDLE_SECONDS):
        self.connected, self.grace = connected, grace
        self.seen = False                  # a page has connected at least once
        self.since: float | None = None    # when the last page went away

    def due(self, now: float) -> bool:
        if self.connected():
            self.seen, self.since = True, None
            return False
        if not self.seen:
            return False
        if self.since is None:
            self.since = now
        return now - self.since >= self.grace


_ever_connected: set[str] = set()   # the ids of the clients (pages) whose websocket has connected once


def note_connected(client) -> None:
    """app.on_connect: this page has connected (so, without a socket later, it was closed or is reloading)."""
    _ever_connected.add(client.id)


def any_page_connected(clients=None) -> bool:
    """A page of the app is there: its websocket open, or on its way (made by the server, not connected yet:
    while another page is built, however long that takes, the app isn't idle). A page that never connects
    keeps the app running: the safe side."""
    if clients is None:
        from nicegui import Client
        clients = list(Client.instances.values())
    return any(c.has_socket_connection or c.id not in _ever_connected for c in clients)


async def stop_when_idle(on_idle: Callable[[], None], idle: IdleStop | None = None, every: float = 1.0) -> None:
    """On the app's event loop (an async startup handler): `on_idle` (the app stops) once `idle` is due. On the
    Mac closing the window leaves the browser running, so `run_window` never sees it close; this sees it."""
    idle = idle or IdleStop(any_page_connected)
    while not idle.due(time.monotonic()):
        await asyncio.sleep(every)
    print(f"No app window for {idle.grace:g} s: stopping")
    on_idle()
