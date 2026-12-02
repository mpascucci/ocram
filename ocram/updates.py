"""Is there a newer OCRam release? The one place where the app contacts the internet, and only when the user
clicks "Check for updates" (Settings, Install and update): never at startup, never in the background.

One HEAD request to github.com/<repo>/releases/latest, which redirects to .../releases/tag/<tag> (to
.../releases when there is no release yet): the same trick as install.sh, no API and no JSON. The request
carries no identifier and nothing from a working folder (a generic User-Agent). The app never downloads or
installs anything: it shows the installer's command, and the user runs it."""

import re
import ssl
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from importlib import metadata

REPO = "mpascucci/ocram"
RELEASES_URL = f"https://github.com/{REPO}/releases"
LATEST_URL = f"{RELEASES_URL}/latest"
USER_AGENT = "ocram-update-check"
TIMEOUT = 10   # seconds

_RAW = f"https://raw.githubusercontent.com/{REPO}/main"
INSTALL_COMMAND = {
    "windows": f'powershell -ExecutionPolicy ByPass -c "irm {_RAW}/install.ps1 | iex"',
    "unix": f"curl -LsSf {_RAW}/install.sh | sh",
}


class UpdateError(Exception):
    """The check could not be made (offline, GitHub unreachable, an answer that makes no sense): the message
    is shown to the user as it is."""


@dataclass(frozen=True)
class UpdateCheck:
    current: str          # the installed version, "0.1.0"
    latest: str | None    # the latest release's version without the "v", None when there is no release yet
    url: str              # the page of that release (the releases page when there is none)

    @property
    def newer(self) -> bool:
        """A release newer than the installed version exists (False when the installed version is unknown)."""
        if self.latest is None:
            return False
        try:
            return parse_version(self.latest) > parse_version(self.current)
        except ValueError:
            return False


def installed_version() -> str:
    """The version of the installed package (pyproject.toml); "unknown" when run from a copy that was never
    installed."""
    try:
        return metadata.version("ocram")
    except metadata.PackageNotFoundError:
        return "unknown"


def parse_version(text: str) -> tuple[int, ...]:
    """"v0.2.1" or "0.2.1" -> (0, 2, 1); the digits at the start of each part ("0.2.1rc1" -> (0, 2, 1)).
    ValueError for a text that holds no number ("unknown")."""
    parts = []
    for part in text.strip().removeprefix("v").split("."):
        m = re.match(r"\d+", part)
        if not m:
            break
        parts.append(int(m.group()))
    if not parts:
        raise ValueError(f"not a version: {text!r}")
    return tuple(parts)


def installer_command(platform: str | None = None) -> str:
    """The one-line installer for this computer (it updates an installation too)."""
    return INSTALL_COMMAND["windows" if (platform or sys.platform).startswith("win") else "unix"]


def _tls_context() -> ssl.SSLContext:
    """Verify GitHub's certificate against the operating system's store (macOS Keychain, Windows): a python.org
    Python has no certificates of its own, and a school's proxy has its own root certificate."""
    import truststore
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def _final_url() -> str:
    """The address the releases/latest redirect ends at."""
    request = urllib.request.Request(LATEST_URL, method="HEAD", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT, context=_tls_context()) as response:
            return response.geturl()
    except urllib.error.HTTPError as e:
        raise UpdateError(f"GitHub answered {e.code}.") from e
    except (urllib.error.URLError, OSError) as e:   # offline, DNS, timeout, certificate
        raise UpdateError("Could not reach GitHub. Are you online?") from e


def check(final_url=_final_url) -> UpdateCheck:
    """Ask GitHub for the latest release (`final_url`: the function that makes the request; tests give
    their own, never the network). UpdateError when it can't be done."""
    url = final_url()
    marker = "/releases/tag/"
    if marker not in url:   # redirected to the releases page: nothing published yet
        return UpdateCheck(installed_version(), None, RELEASES_URL)
    tag = url.split(marker, 1)[1].strip("/")
    try:
        parse_version(tag)
    except ValueError as e:
        raise UpdateError(f"GitHub's latest release has an unexpected name: {tag!r}.") from e
    return UpdateCheck(installed_version(), tag.removeprefix("v"), url)
