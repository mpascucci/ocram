#!/bin/sh
# OCRam installer for macOS and Linux: uv (if missing), then OCRam from its latest GitHub release in an
# environment of its own, then the desktop and menu shortcuts. No admin rights needed. Paste in a Terminal:
#
#   curl -LsSf https://raw.githubusercontent.com/mpascucci/ocram/main/install.sh | sh
#
# The same line again updates OCRam. OCRAM_VERSION=v0.1.0 (before `sh`) pins a release; OCRAM_SOURCE=<folder or
# URL> installs that instead (e.g. a local copy of the repository). The internet is needed only here: the app
# itself works offline. Uninstall: uninstall.sh, next to this file.
set -eu

REPO="mpascucci/ocram"
PYTHON="3.13"   # the version the tests run with; uv downloads it (--managed-python below), never the computer's own Python

say() { printf '%s\n' "$*"; }
fail() { printf 'OCRam installer: %s\n' "$*" >&2; exit 1; }

latest_tag() {
    # github.com/<repo>/releases/latest redirects to .../releases/tag/<tag> (to .../releases without a release)
    url=$(curl -fsSLI -o /dev/null -w '%{url_effective}' "https://github.com/$REPO/releases/latest") || return 1
    tag=${url##*/releases/tag/}
    [ "$tag" != "$url" ] && [ -n "$tag" ] || return 1
    printf '%s\n' "$tag"
}

command -v curl >/dev/null 2>&1 || fail "curl is needed (it comes with macOS; on Linux install it first)"

PATH="${XDG_BIN_HOME:-$HOME/.local/bin}:$PATH"; export PATH   # where uv installs itself and its tools
if ! command -v uv >/dev/null 2>&1; then
    say "Installing uv, the Python installer OCRam uses (astral.sh/uv)..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
fi
command -v uv >/dev/null 2>&1 || fail "uv was installed but can't be found: open a new Terminal and paste the line again"

if [ -n "${OCRAM_SOURCE:-}" ]; then
    source=$OCRAM_SOURCE
else
    tag=${OCRAM_VERSION:-}
    [ -n "$tag" ] || tag=$(latest_tag) || fail "no OCRam release found on https://github.com/$REPO/releases"
    source="https://github.com/$REPO/archive/refs/tags/$tag.zip"
fi

say "Installing OCRam from $source ..."
if [ -d "$source" ]; then
    uv tool install --force --managed-python --python "$PYTHON" "$source"
else
    uv tool install --force --managed-python --python "$PYTHON" "ocram @ $source"
fi

# the shortcuts, made by OCRam's own Python (they start the app with it)
"$(uv tool dir)/ocram/bin/python" -m ocram shortcuts

say ""
say "OCRam is installed: open it from the OCRam icon on the Desktop or in Applications."
say "For the offline AI features (identifying students, transcribing answers), install Ollama:"
say "  https://ollama.com/download   (then the app's setup wizard downloads a model)"
say "To update OCRam, paste the same line again. To uninstall it:"
say "  curl -LsSf https://raw.githubusercontent.com/$REPO/main/uninstall.sh | sh"
