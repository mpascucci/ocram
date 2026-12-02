"""The start-up splash (ocram/splash.py): when it closes, and that it needs nothing of the package."""

import subprocess
import sys

from ocram import splash


def test_closes_a_margin_after_the_app_answers():
    c = splash.Countdown(started=0, timeout=45, margin=2.5)
    assert not c.done(1, answers=False)
    assert not c.done(10, answers=True)      # answered at 10
    assert not c.done(12, answers=False)     # the margin counts from the first answer
    assert c.done(12.6, answers=False)


def test_closes_as_soon_as_a_page_has_connected(tmp_path, monkeypatch):
    c = splash.Countdown(started=0, timeout=45, margin=15)
    assert not c.done(5, answers=True)
    assert c.done(6, answers=True, connected=True)       # long before the margin
    monkeypatch.setattr(splash.tempfile, "gettempdir", lambda: str(tmp_path))
    assert not splash.marker(8080).exists()
    splash.mark_ready(8080)                              # what the app does when a page connects
    assert splash.marker(8080).exists()


def test_gives_up_when_the_app_never_answers():
    c = splash.Countdown(started=0, timeout=45, margin=2.5)
    assert not c.done(44, answers=False)
    assert c.done(45, answers=False)


def test_runs_by_file_without_importing_the_package():
    """The splash is started by file path: a heavy import would delay it as much as the app."""
    code = ("import runpy, sys; "
            f"runpy.run_path({str(splash.__file__)!r}, run_name='splash_check'); "
            "assert 'ocram' not in sys.modules, 'imports the package'")
    subprocess.run([sys.executable, "-I", "-c", code], check=True)
