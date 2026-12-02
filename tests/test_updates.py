"""The update check (ocram/updates.py): the version comparison, the answer of GitHub's redirect read as a
release, and the rule that the check runs only from the button in Settings (OCRam is offline otherwise)."""

import subprocess
import sys
from pathlib import Path

import pytest

from ocram import updates

ROOT = Path(__file__).resolve().parent.parent


def fake(url: str):
    return lambda: url


@pytest.mark.parametrize("text, expected", [("0.2.1", (0, 2, 1)), ("v0.2.1", (0, 2, 1)), ("1.0", (1, 0)),
                                            ("0.3.0rc1", (0, 3, 0)), (" v2.10.0 ", (2, 10, 0))])
def test_parse_version(text, expected):
    assert updates.parse_version(text) == expected


@pytest.mark.parametrize("text", ["", "unknown", "latest", "v"])
def test_parse_version_refuses_what_is_no_version(text):
    with pytest.raises(ValueError):
        updates.parse_version(text)


def test_versions_compare_by_number_not_by_text():
    assert updates.parse_version("0.10.0") > updates.parse_version("0.9.0")   # "0.10" < "0.9" as text


def test_check_newer_release(monkeypatch):
    monkeypatch.setattr(updates, "installed_version", lambda: "0.1.0")
    found = updates.check(fake(f"{updates.RELEASES_URL}/tag/v0.2.0"))
    assert found.newer and found.latest == "0.2.0" and found.current == "0.1.0"
    assert found.url == f"{updates.RELEASES_URL}/tag/v0.2.0"


@pytest.mark.parametrize("installed", ["0.2.0", "0.3.0"])   # the same, and a development copy ahead of the release
def test_check_not_newer(monkeypatch, installed):
    monkeypatch.setattr(updates, "installed_version", lambda: installed)
    assert not updates.check(fake(f"{updates.RELEASES_URL}/tag/v0.2.0")).newer


def test_check_no_release_yet(monkeypatch):
    """Without a release GitHub redirects /releases/latest to /releases."""
    monkeypatch.setattr(updates, "installed_version", lambda: "0.1.0")
    found = updates.check(fake(updates.RELEASES_URL))
    assert found.latest is None and not found.newer and found.url == updates.RELEASES_URL


def test_check_unknown_installed_version(monkeypatch):
    monkeypatch.setattr(updates, "installed_version", lambda: "unknown")
    found = updates.check(fake(f"{updates.RELEASES_URL}/tag/v0.2.0"))
    assert found.latest == "0.2.0" and not found.newer


def test_check_refuses_a_tag_that_is_no_version(monkeypatch):
    monkeypatch.setattr(updates, "installed_version", lambda: "0.1.0")
    with pytest.raises(updates.UpdateError, match="unexpected name"):
        updates.check(fake(f"{updates.RELEASES_URL}/tag/nightly"))


def test_check_passes_on_the_error_of_the_request():
    def offline():
        raise updates.UpdateError("Could not reach GitHub. Are you online?")
    with pytest.raises(updates.UpdateError, match="online"):
        updates.check(offline)


def test_request_verifies_with_the_os_certificate_store(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout=None, context=None):
        seen["context"] = context
        raise updates.urllib.error.URLError("stop")
    monkeypatch.setattr(updates.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(updates.UpdateError):
        updates._final_url()
    assert type(seen["context"]).__module__.startswith("truststore")


def test_installer_command_per_system():
    assert updates.installer_command("win32").startswith("powershell") and "install.ps1" in updates.installer_command("win32")
    for system in ("darwin", "linux"):
        assert updates.installer_command(system).startswith("curl") and "install.sh" in updates.installer_command(system)


def test_request_is_anonymous_and_goes_to_github_only():
    assert updates.LATEST_URL.startswith("https://github.com/")
    assert updates.USER_AGENT == "ocram-update-check"   # generic: no name, no email, no version of the app


def test_version_is_the_installed_one():
    assert updates.installed_version() != ""
    result = subprocess.run([sys.executable, "-m", "ocram", "--version"], capture_output=True, text=True, cwd=ROOT)
    assert result.returncode == 0 and result.stdout.startswith("OCRam ")


def test_check_runs_only_from_the_settings_button():
    """No code starts the check by itself: the only caller of `updates.check` is the Settings page (a click)."""
    callers = [str(p.relative_to(ROOT)) for p in (ROOT / "ocram").rglob("*.py")
               if p.name != "updates.py" and "updates.check" in p.read_text(encoding="utf-8")]
    assert callers == [str(Path("ocram") / "gui" / "settings_page.py")]
    page = (ROOT / "ocram" / "gui" / "settings_page.py").read_text(encoding="utf-8")
    assert page.count("updates.check") == 1 and "run.io_bound(updates.check)" in page   # inside the click handler
