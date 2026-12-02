"""The start-up splash of the app window (the shortcuts: `gui --app-window`): the app takes seconds to import its
libraries before anything shows, so `cmd_gui` starts this file in a process of its own first thing, and it shows a
small "Starting" window until the app answers (plus a margin for the browser window to open on top).

It is run by file path, never imported by the app: standard library only (no `ocram` package import, whose
imports are what is slow), and a separate process so that the app's imports can't freeze it. Where tkinter is
missing or fails, it does nothing and the app starts as it would without it."""

import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TIMEOUT_SECONDS = 45   # the app never answered: give up
MARGIN_SECONDS = 15    # after the app answers, no page yet (the app's marker never came): close anyway
POLL_MS = 150
ICON = Path(__file__).resolve().parent / "icons" / "ocram.png"
ICON_SUBSAMPLE = 8     # the icon is 1024 px: 128 px on screen


def port_open(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.2)
        return s.connect_ex((host, port)) == 0


def marker(port: int) -> Path:
    """The file the app creates when its first page connects (the window has loaded): the splash closes then."""
    return Path(tempfile.gettempdir()) / f"ocram-splash-{port}"


def mark_ready(port: int) -> None:
    """In the app, when a page connects."""
    try:
        marker(port).touch()
    except OSError:
        pass


class Countdown:
    """When the splash closes: as soon as a page has connected, else `margin` seconds after the port first
    answers, or `timeout` seconds after the start if it never does."""

    def __init__(self, started: float, timeout: float = TIMEOUT_SECONDS, margin: float = MARGIN_SECONDS):
        self.started, self.timeout, self.margin = started, timeout, margin
        self.answered: float | None = None

    def done(self, now: float, answers: bool, connected: bool = False) -> bool:
        if connected:
            return True
        if answers and self.answered is None:
            self.answered = now
        if self.answered is not None:
            return now - self.answered >= self.margin
        return now - self.started >= self.timeout


def show(port: int) -> None:
    import tkinter as tk
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg="white", highlightthickness=1, highlightbackground="#9aa0a6")
    try:
        icon = tk.PhotoImage(file=str(ICON)).subsample(ICON_SUBSAMPLE)
        tk.Label(root, image=icon, bg="white").pack(padx=48, pady=(28, 4))
    except tk.TclError:
        pass   # no icon, the text alone
    tk.Label(root, text="OCRam", bg="white", fg="#202124", font=("Segoe UI", 20, "bold")).pack()
    tk.Label(root, text="Starting…", bg="white", fg="#5f6368", font=("Segoe UI", 11)).pack(pady=(0, 28))
    root.update_idletasks()
    x = (root.winfo_screenwidth() - root.winfo_width()) // 2
    y = (root.winfo_screenheight() - root.winfo_height()) // 3
    root.geometry(f"+{x}+{y}")
    countdown = Countdown(time.monotonic())

    def tick() -> None:
        if countdown.done(time.monotonic(), port_open(port), marker(port).exists()):
            marker(port).unlink(missing_ok=True)
            root.destroy()
        else:
            root.after(POLL_MS, tick)

    root.after(POLL_MS, tick)
    root.mainloop()


def start(port: int) -> None:
    """In the app's process, first thing: show the splash in a process of its own (never raises)."""
    if sys.platform == "darwin":
        return   # tkinter's window registers a second Dock app: when it quits, the launcher's Dock icon goes too
    try:
        marker(port).unlink(missing_ok=True)   # one left by an earlier run would close the splash at once
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), str(port)], creationflags=flags,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


if __name__ == "__main__":
    try:
        show(int(sys.argv[1]))
    except Exception:   # no tkinter, no display: the app starts without it
        pass
