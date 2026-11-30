#!/bin/sh
# OCRam uninstaller for macOS and Linux: the shortcuts, OCRam itself, and (if you say yes) its settings folder.
# uv and Ollama are kept (other programs may use them): the commands to remove them are printed at the end.
# Exam working folders are never touched. Paste in a Terminal:
#
#   curl -LsSf https://raw.githubusercontent.com/mpascucci/ocram/main/uninstall.sh | sh
set -eu

say() { printf '%s\n' "$*"; }

PATH="${XDG_BIN_HOME:-$HOME/.local/bin}:$PATH"; export PATH
SETTINGS="${XDG_CONFIG_HOME:-$HOME/.config}/ocram"   # ocram/gui/settings.py: ~/.config/ocram

if command -v uv >/dev/null 2>&1 && [ -x "$(uv tool dir)/ocram/bin/python" ]; then
    "$(uv tool dir)/ocram/bin/python" -m ocram shortcuts --remove || say "(the shortcuts couldn't be removed)"
    uv tool uninstall ocram
    say "OCRam uninstalled."
else
    say "OCRam isn't installed with uv on this computer. If you installed it with pip:"
    say "  ocram shortcuts --remove   then   pip uninstall ocram"
fi

if [ -d "$SETTINGS" ]; then
    # piped into sh, the script's input is the pipe: the answer is read from the terminal itself
    printf 'Delete the settings folder %s (settings, calibration, the app window'"'"'s browser profile)? [y/N] ' \
        "$SETTINGS"
    { read -r answer </dev/tty; } 2>/dev/null || answer=n
    case $answer in
        y|Y|yes|Yes) rm -rf "$SETTINGS"; say "Deleted $SETTINGS" ;;
        *) say "Kept $SETTINGS" ;;
    esac
fi

say ""
say "Your exam working folders were not touched."
say "uv and Ollama were kept. To remove uv too:"
say "  uv cache clean && rm -rf \"\$(uv python dir)\" \"\$(uv tool dir)\" && rm -f ~/.local/bin/uv ~/.local/bin/uvx"
say "Ollama and its models (Mac): quit Ollama, delete it from Applications, then delete ~/.ollama"
say "  (Linux: see https://docs.ollama.com/linux, Uninstall)"
