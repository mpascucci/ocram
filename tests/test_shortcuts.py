"""The app window (--app-window, ocram/gui/appwindow.py) and the desktop and menu shortcuts (ocram/shortcuts.py):
made in temporary folders, never on the real Desktop; the browser and its process are faked."""

import platform
import sys
import time
from pathlib import Path

import pytest

from ocram import shortcuts
from ocram.gui import appwindow


def test_python_for_shortcut_prefers_pythonw_on_windows(tmp_path):
    python = tmp_path / "python.exe"
    python.write_text("")
    assert shortcuts.python_for_shortcut("win32", str(python)) == str(python)   # no pythonw next to it
    (tmp_path / "pythonw.exe").write_text("")
    assert shortcuts.python_for_shortcut("win32", str(python)) == str(tmp_path / "pythonw.exe")
    assert shortcuts.python_for_shortcut("linux", "/usr/bin/python3") == "/usr/bin/python3"


def test_linux_shortcuts_made_and_removed(tmp_path):
    places = shortcuts.Places(tmp_path / "Desktop", tmp_path / "applications")
    made = shortcuts.create(places, platform="linux", python="/opt/venv/bin/python")
    assert made == [tmp_path / "Desktop" / "ocram.desktop", tmp_path / "applications" / "ocram.desktop"]
    text = made[0].read_text(encoding="utf-8")
    assert 'Exec="/opt/venv/bin/python" -m ocram gui --app-window' in text and "Terminal=false" in text
    assert f"Icon={shortcuts.ICONS / 'ocram.png'}" in text and (shortcuts.ICONS / "ocram.png").is_file()
    assert shortcuts.existing(places, platform="linux") == made
    assert shortcuts.remove(places, platform="linux") == made and not any(p.exists() for p in made)


@pytest.mark.skipif(sys.platform == "win32", reason="a symbolic link needs extra rights on Windows")
def test_mac_app_bundle_and_desktop_link(tmp_path, monkeypatch):
    monkeypatch.setenv("OCRAM_CONFIG", str(tmp_path / "config dir" / "gui.toml"))
    places = shortcuts.Places(tmp_path / "Desktop", tmp_path / "Applications")
    shortcuts.create(places, platform="darwin", python="/Users/x/venv/bin/python")
    app = tmp_path / "Applications" / "OCRam.app"
    script = app / "Contents" / "MacOS" / "OCRam"
    log = tmp_path / "config dir" / "ocram.log"   # started from the Dock, the output goes there (not /dev/null)
    assert script.read_text().endswith(f"exec /usr/bin/arch -{platform.machine()} \"/Users/x/venv/bin/python\" "
                                       f"-m ocram gui --app-window >'{log}' 2>&1\n")
    assert f"mkdir -p '{log.parent}'\n" in script.read_text()
    assert "<string>OCRam</string>" in (app / "Contents" / "Info.plist").read_text()
    assert "<key>CFBundleIconFile</key><string>ocram</string>" in (app / "Contents" / "Info.plist").read_text()
    assert (app / "Contents" / "Resources" / "ocram.icns").read_bytes()[:4] == b"icns"
    assert (tmp_path / "Desktop" / "OCRam.app").resolve() == app.resolve()
    assert len(shortcuts.remove(places, platform="darwin")) == 2 and not app.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="a symbolic link needs extra rights on Windows")
def test_mac_shortcuts_made_again_take_the_new_spelling(tmp_path, monkeypatch):
    """Shortcuts made before the name became OCRam (OCRAM.app): made again, they are spelled OCRam, also on a
    disk that ignores case (Mac, Windows), where writing over OCRAM.app would have kept the old spelling."""
    if not (tmp_path / "X").mkdir() and not (tmp_path / "x").exists():
        pytest.skip("a case-sensitive disk: the two spellings are two files")
    monkeypatch.setenv("OCRAM_CONFIG", str(tmp_path / "config" / "gui.toml"))
    places = shortcuts.Places(tmp_path / "Desktop", tmp_path / "Applications")
    (tmp_path / "Applications" / "OCRAM.app" / "Contents").mkdir(parents=True)
    (tmp_path / "Desktop").mkdir()
    (tmp_path / "Desktop" / "OCRAM.app").symlink_to(tmp_path / "Applications" / "OCRAM.app")
    shortcuts.create(places, platform="darwin", python="/Users/x/venv/bin/python")
    assert [p.name for p in (tmp_path / "Applications").iterdir()] == ["OCRam.app"]
    assert [p.name for p in (tmp_path / "Desktop").iterdir()] == ["OCRam.app"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows shortcuts (.lnk)")
def test_windows_shortcuts_made_and_removed(tmp_path):
    places = shortcuts.Places(tmp_path / "Desktop", None)   # the menu left out: only the Desktop
    made = shortcuts.create(places)
    assert made == [tmp_path / "Desktop" / "OCRam.lnk"] and made[0].stat().st_size > 0
    import subprocess
    read = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                           f"(New-Object -ComObject WScript.Shell).CreateShortcut('{made[0]}').IconLocation"],
                          capture_output=True, text=True, timeout=60).stdout.strip()
    assert read.lower() == f"{shortcuts.ICONS / 'ocram.ico'},0".lower()   # the app's icon
    assert shortcuts.remove(places) == made and not made[0].exists()


def test_icon_files():
    """The icon files of the package (ocram/make_icon.py): a .ico with its sizes, a .icns, the PNGs."""
    import struct
    ico = (shortcuts.ICONS / "ocram.ico").read_bytes()
    assert struct.unpack("<HHH", ico[:6]) == (0, 1, 7)   # an icon file, 7 sizes (16 to 256)
    assert (shortcuts.ICONS / "ocram.icns").read_bytes()[:4] == b"icns"
    for name in ("ocram.png", "favicon.png"):
        assert (shortcuts.ICONS / name).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_find_browser(tmp_path, monkeypatch):
    edge, chrome = tmp_path / "msedge.exe", tmp_path / "chrome.exe"
    monkeypatch.setattr(appwindow, "_windows_browsers", lambda: [edge, chrome])
    assert appwindow.find_browser("win32") is None
    chrome.write_text("")
    assert appwindow.find_browser("win32") == str(chrome)
    edge.write_text("")
    assert appwindow.find_browser("win32") == str(edge)   # Edge first on Windows
    monkeypatch.setattr(appwindow.shutil, "which", lambda name: "/usr/bin/chromium" if name == "chromium" else None)
    assert appwindow.find_browser("linux") == "/usr/bin/chromium"


def test_app_command_has_its_own_profile():
    cmd = appwindow.app_command("edge", "http://127.0.0.1:8080/", Path("/cfg/window"))
    assert cmd[:2] == ["edge", "--app=http://127.0.0.1:8080/"]
    assert f"--user-data-dir={Path('/cfg/window')}" in cmd and "--window-size=1400,1000" in cmd


class FakeProcess:
    def __init__(self, seconds: float):
        self.seconds = seconds

    def wait(self) -> None:
        time.sleep(self.seconds)


def test_closing_the_window_stops_the_app(monkeypatch):
    """The window open long enough, then closed: the app stops; a browser that exits at once handed the window
    to one already running: the app keeps running."""
    monkeypatch.setattr(appwindow, "wait_for_port", lambda port, timeout=30: True)
    monkeypatch.setattr(appwindow, "HANDOFF_SECONDS", 0.2)
    stopped = []
    monkeypatch.setattr(appwindow, "open_window", lambda url: FakeProcess(0.4))
    appwindow.run_window("http://127.0.0.1:8080/", 8080, lambda: stopped.append(1))
    assert stopped == [1]
    monkeypatch.setattr(appwindow, "open_window", lambda url: FakeProcess(0))
    appwindow.run_window("http://127.0.0.1:8080/", 8080, lambda: stopped.append(2))
    assert stopped == [1]


def test_idle_stop_waits_for_a_page_then_its_absence():
    """Not idle before the first page connects (the window still opening); idle `grace` seconds after the last
    page goes; a page coming back (a reload, the tablet) starts the count again."""
    pages = [False]
    idle = appwindow.IdleStop(lambda: pages[0], grace=10)
    assert not idle.due(0) and not idle.due(100)     # no page yet: never idle
    pages[0] = True
    assert not idle.due(101)
    pages[0] = False
    assert not idle.due(102) and not idle.due(111)   # gone at 102: 9 s
    pages[0] = True
    assert not idle.due(111.5)                       # back (a reload): the count starts again
    pages[0] = False
    assert not idle.due(112) and idle.due(122)


def test_stop_when_idle_calls_on_idle(monkeypatch):
    """The startup coroutine: polls until the app has had no page for `grace`, then stops it once."""
    import asyncio
    states = iter([False, True, True, False, False, False])
    clock = iter(range(100))
    monkeypatch.setattr(appwindow.time, "monotonic", lambda: next(clock))
    stopped = []
    idle = appwindow.IdleStop(lambda: next(states), grace=2)
    asyncio.run(appwindow.stop_when_idle(lambda: stopped.append(1), idle, every=0))
    assert stopped == [1]


def test_a_page_being_built_counts_as_there(monkeypatch):
    """While the window moves to a slow page, the old one has gone and the new one isn't connected yet: the new
    one (made, never connected) keeps the app from stopping; a page closed after connecting doesn't."""
    from types import SimpleNamespace as Page
    monkeypatch.setattr(appwindow, "_ever_connected", set())
    old = Page(id="old", has_socket_connection=True)
    appwindow.note_connected(old)
    assert appwindow.any_page_connected([old])
    old.has_socket_connection = False                      # closed, or left for another page
    assert not appwindow.any_page_connected([old])
    new = Page(id="new", has_socket_connection=False)      # the next page, still being built
    assert appwindow.any_page_connected([old, new])
    appwindow.note_connected(new)                          # it connected, then the window closed
    assert not appwindow.any_page_connected([old, new])


def test_close_window_quits_a_browser_left_running(monkeypatch):
    """When the app stops, the window's browser still running (the Mac, in the Dock) is quit; one already gone
    (Windows, Linux) is left alone."""
    import subprocess
    browser = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    monkeypatch.setattr(appwindow, "_window", browser)
    appwindow.close_window()
    assert browser.poll() is not None
    appwindow.close_window()                       # already gone: nothing to do
    monkeypatch.setattr(appwindow, "_window", None)
    appwindow.close_window()                       # no window started (default browser's tab)


def test_shortcuts_command(monkeypatch, tmp_path, capsys):
    from ocram.__main__ import main
    made = [tmp_path / "OCRam.lnk"]
    monkeypatch.setattr(shortcuts, "create", lambda: made)
    monkeypatch.setattr(shortcuts, "remove", lambda: [])
    main(["shortcuts"])
    assert f"made {made[0]}" in capsys.readouterr().out
    main(["shortcuts", "--remove"])
    assert "no OCRam shortcut found" in capsys.readouterr().out


def test_second_launch_only_opens_a_window(monkeypatch):
    """--app-window while the app already runs on the port: a window on it, no second server."""
    from ocram.__main__ import main
    from ocram.gui import main as gui_main
    opened = []
    monkeypatch.setattr(appwindow, "port_open", lambda port: True)
    monkeypatch.setattr(appwindow, "open_window", lambda url: opened.append(url))
    monkeypatch.setattr(gui_main, "start", lambda *a, **k: pytest.fail("a second server was started"))
    main(["correct-gui", "--app-window", "--port", "8123"])
    assert opened == ["http://127.0.0.1:8123/scan"]
