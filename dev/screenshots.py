"""Development only: retake the README screenshots (docs/images/) from a demo working folder, without the user.

    python dev/screenshots.py --demo <demo working folder, scans read> --out <folder for the PNGs>
                              [--only home,create-editor] [--port 8765]

How: the demo folder is copied to a scratch folder (the original is never written), the app is started on a
spare port with its own settings file (OCRAM_CONFIG) pointing at the copy, and Edge or Chrome, headless, is
driven over its DevTools port (websockets, already installed with the app) to open each page at 1386 x 1032 and
save it. No window title bar (a page capture); the model is never called (the demo's store already holds the
read results and transcriptions). Not part of the installed package; never in git's tests.
"""

import argparse
import base64
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ocram.gui import appwindow   # noqa: E402  (find_browser, port_open)

SIZE = (1386, 1032)   # the README's images, all the same size (no_git/SCREENSHOTS.md)


class Page:
    """One headless browser tab, driven over the DevTools protocol."""

    def __init__(self, ws_url: str):
        self.ws = connect(ws_url, max_size=None)
        self.n = 0
        self.send("Page.enable")
        self.resize(*SIZE)

    def resize(self, width: int, height: int, scale: float = 1) -> None:
        """The viewport in CSS pixels, and the pixel density: the PNG is width x scale by height x scale."""
        self.send("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=scale,
                  mobile=False)

    def send(self, method: str, **params) -> dict:
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            message = json.loads(self.ws.recv(timeout=60))
            if message.get("id") == self.n:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']}")
                return message.get("result", {})

    def js(self, expression: str):
        result = self.send("Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True)
        return result.get("result", {}).get("value")

    def goto(self, url: str, settle: float = 2.5) -> None:
        self.send("Page.navigate", url=url)
        time.sleep(0.5)
        end = time.monotonic() + 30
        while time.monotonic() < end and self.js("document.readyState") != "complete":
            time.sleep(0.2)
        time.sleep(settle)   # NiceGUI builds the page after the socket connects

    def click_text(self, text: str, selector: str = "button, .q-tab, .q-toggle, .q-item") -> bool:
        """Click the first element of `selector` whose text is `text`."""
        return bool(self.js(
            "(() => { const t = " + json.dumps(text) + "; const e = [...document.querySelectorAll("
            + json.dumps(selector) + ")].find(x => x.innerText.trim().split('\\n').pop().trim() === t); if (e) e.click(); return !!e })()"))

    def mouse_click(self, expression: str) -> None:
        """A real mouse click at the centre of the element `expression` (JavaScript) gives: Quasar's selects
        open on the mouse events, not on a script's click()."""
        box = self.js("(() => { const r = (" + expression + ").getBoundingClientRect(); "
                      "return [r.x + r.width / 2, r.y + r.height / 2] })()")
        for kind in ("mousePressed", "mouseReleased"):
            self.send("Input.dispatchMouseEvent", type=kind, x=box[0], y=box[1], button="left", clickCount=1)

    def render_svg(self, svg: Path, png: Path, size: tuple[int, int], width: int) -> None:
        """An SVG file drawn to a PNG `width` pixels wide, on a transparent background (the browser draws it at
        its declared `size`, the pixel density does the scaling, so it stays sharp)."""
        self.send("Emulation.setDefaultBackgroundColorOverride", color={"r": 0, "g": 0, "b": 0, "a": 0})
        self.resize(size[0], size[1], width / size[0])
        self.send("Page.navigate", url=svg.resolve().as_uri())
        time.sleep(3)
        self.shot(png)
        self.send("Emulation.setDefaultBackgroundColorOverride")   # the opaque white again, for the next shots
        self.resize(*SIZE)

    def shot(self, path: Path) -> None:
        data = self.send("Page.captureScreenshot", format="png")["data"]
        path.write_bytes(base64.b64decode(data))
        print(f"  {path}")


# What to take: name in docs/images, the section's page, and what to do on it first. `do` gets the Page.
def shot_home(p: Page, base: str) -> None:
    p.goto(base + "/")


def shot_editor(p: Page, base: str) -> None:
    p.goto(base + "/generate/edit", settle=5)
    # Q4 (the planets) unfolded: a click on the chevron of its card, a real mouse click like the selects'
    p.mouse_click("[...document.querySelectorAll('.q-expansion-item')].find(e => e.querySelector('.q-item')"
                  ".innerText.includes('Q4')).querySelector('.q-item__section--side:last-child')")
    time.sleep(2)
    # the preview on page 2 (the planet picture): another URL of the PDF viewer, with #page=2
    p.js("(() => { const f = document.querySelector('iframe'); f.src = f.src.split('#')[0] + '&p=2#page=2' })()")
    time.sleep(4)
    p.send("Input.dispatchMouseEvent", type="mouseMoved", x=1200, y=1000)   # no hover state or tooltip


def shot_identification(p: Page, base: str) -> None:
    p.goto(base + "/ident", settle=4)


TABLET = (800, 1280, 2)   # a Galaxy Tab's screen in portrait: CSS pixels and density (a 1600 x 2560 PNG)


def grading(item: str, copy: int = 1, compare: bool = False, code: str = "", touch: bool = False):
    """A shot of Grading on an item and a copy, the copies compared or not, the transcription's code language
    (the select under it) set to `code` if given, in the tablet's layout (`/grade?touch=1`, the PC's preview of it)
    and a tablet's screen size if `touch`."""
    def shot(p: Page, base: str) -> None:
        if touch:
            p.resize(*TABLET)
        p.goto(base + "/ident", settle=4)   # Grading opens once every sheet is confirmed: click each Confirm
        for _ in range(10):
            if not p.click_text("Confirm", "button"):
                break
            time.sleep(1.5)
        p.goto(base + f"/grade?item={item}&copy={copy}" + ("&touch=1" if touch else ""), settle=5)
        if touch:   # the first-use hint on swiping with two fingers
            p.click_text("Got it", "button")
            time.sleep(1)
        if compare:
            p.click_text("Compare", ".q-toggle")
            time.sleep(3)
        if code:
            p.mouse_click("[...document.querySelectorAll('.q-select')].find(x => x.innerText.includes("
                          "'Code language')).querySelector('.q-field__control')")
            time.sleep(1)
            p.click_text(code, ".q-menu .q-item")
            p.send("Input.dispatchMouseEvent", type="mouseMoved", x=1200, y=800)   # no tooltip in the shot
            time.sleep(2)
    return shot


def aggregate_settings(series: Path) -> str:
    """The Aggregate page's settings for the `tests/synth.py --series` folder: its four exams with their weights
    (quiz1 10%, midterm 30%, quiz2 20%, final 40%) and the attendance of attendance.csv, as Add attendance and
    Import would leave them (an item of weight 0: the attendance doesn't count in the final score)."""
    from ocram import aggregate as agg
    exams = [("10", "quiz1"), ("30", "midterm"), ("20", "quiz2"), ("40", "final")]
    values = []
    with (series / "attendance.csv").open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            key = agg.key_text((row["First name"], row["Last name"], row["Email"]))
            values.append(f"Attendance\t{key}\t{row['Attendance (%)']}")
    return "".join(f"{k} = {json.dumps(v)}\n" for k, v in (
        ("aggregate_exams", "\n".join(f"{w}\t{series / name}" for w, name in exams)),
        ("aggregate_items", "0\t100\tAttendance\t0\t1\t"),
        ("aggregate_values", "\n".join(values))))


def shot_aggregate(p: Page, base: str) -> None:
    """The Aggregate page with its four exams, and the summary charts' dialog (the Show Charts button)."""
    p.goto(base + "/aggregate", settle=6)
    p.click_text("Show Charts", "button")
    time.sleep(3)


# name: (what to do, the settings of the run: text, or a function of the --series folder). Each shot has its own app, started on a fresh copy of the demo: what
# one shot does to the store (an identification the app confirms by itself) can't reach the next.
# ident_good_min 90: a match under 90% (the demo's "Anira" for "Amira", 87%) is shown as a proposal to confirm, as
# in the README's identification image; Grading, which opens only once every student is confirmed, needs 75.
CONFIRMED = "ident_good_min = 75\n"
SHOTS = {"home": (shot_home, ""), "create-editor": (shot_editor, ""),
         "identification": (shot_identification, "ident_good_min = 90\n"),
         "grading-fill-gaps-transcription": (grading("3b"), CONFIRMED),
         "grading-mcq": (grading("1", compare=True), CONFIRMED),
         "grading-fill-gaps-planets": (grading("4a", compare=True), CONFIRMED),
         "grading-fill-gaps-planets-tablet": (grading("4a", compare=True, touch=True), CONFIRMED),
         "grading-open-transcription": (grading("5a", copy=2), CONFIRMED),
         "grading-code-transcription": (grading("6", copy=2, code="Python"), CONFIRMED),
         "grading-open-comment": (grading("5a"), CONFIRMED),
         "grading-drawing": (grading("7"), CONFIRMED),
         "aggregate-charts": (shot_aggregate, aggregate_settings)}


def write_settings(path: Path, generate_dir: Path, correct_dir: Path, extra: str = "") -> None:
    def q(p: Path) -> str:
        return json.dumps(str(p))   # a TOML basic string: the same escapes for a path
    path.write_text(f"generate_dir = {q(generate_dir)}\ncorrect_dir = {q(correct_dir)}\n{extra}", encoding="utf-8")


FRAMED = {"grading-fill-gaps-planets-tablet": "grading-tablet"}   # shot: besides its PNG, an SVG of it inside a
# tablet, and the PNG named here (the README's: SIZE, transparent) drawn from that SVG
ALIASES = {"grading-tablet": "grading-fill-gaps-planets-tablet"}   # --only names that make a shot's other files


def frame_svg(png: Path, svg: Path, declared: tuple[int, int] | None = None) -> tuple[int, int]:
    """Write the SVG of `png` in a tablet; returns the size the SVG declares (width, height). With `declared`, the
    SVG has exactly that size and the tablet (with its stylus) is centred on a transparent canvas of that shape,
    as tall as it allows: for a PNG of the same size as the other screenshots."""
    """The screenshot inside the drawing of a tablet (a portrait one): a dark body with rounded corners, a black
    glass border, the front camera and the side buttons, and the picture embedded (so the SVG is one file)
    clipped to the rounded screen."""
    data = png.read_bytes()
    w, h = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    bezel = round(w * 0.065)                       # the body's edge around the screen
    margin = round(w * 0.03)                       # room for the shadow and the side buttons
    body_w, body_h = w + 2 * bezel, h + 2 * bezel
    pen_len, pen_t = round(w * 0.78), round(w * 0.034)   # the stylus beside the tablet's right edge
    pen_gap = 2 * pen_t                                  # between the body and the stylus: two thicknesses
    total_w, total_h = body_w + 2 * margin + round(pen_t * 2.8), body_h + 2 * margin   # room for it on the right
    x0, y0 = margin + bezel, margin + bezel        # the screen's corner
    corner, screen_corner = round(body_w * 0.075), round(body_w * 0.022)
    button = round(w * 0.006)
    # the stylus (an S Pen) standing beside the right edge, detached, below the side buttons, tip up
    pen_x, pen_y = margin + body_w + pen_gap + pen_t // 2, margin + round(body_h * 0.60)
    tip = round(pen_t * 2.4)                       # the cone
    left = -pen_len // 2
    if declared:   # the drawing's box grown to the shape of the canvas, centred
        view_w = max(total_w, round(total_h * declared[0] / declared[1]))
        view_h = round(view_w * declared[1] / declared[0])
        view_x, view_y, shown = -(view_w - total_w) // 2, -(view_h - total_h) // 2, declared
    else:
        view_x = view_y = 0
        view_w, view_h, shown = total_w, total_h, (total_w // 4, total_h // 4)
    encoded = base64.b64encode(data).decode("ascii")
    svg.write_text(f"""<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" \
viewBox="{view_x} {view_y} {view_w} {view_h}" width="{shown[0]}" height="{shown[1]}" role="img" \
aria-label="OCRam grading on a tablet">
  <defs>
    <linearGradient id="body" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#4a4d53"/><stop offset="0.5" stop-color="#2b2d31"/>
      <stop offset="1" stop-color="#1c1d20"/>
    </linearGradient>
    <clipPath id="screen"><rect x="{x0}" y="{y0}" width="{w}" height="{h}" rx="{screen_corner}"/></clipPath>
    <linearGradient id="pen" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#55585e"/><stop offset="0.45" stop-color="#2a2c30"/>
      <stop offset="1" stop-color="#121315"/>
    </linearGradient>
    <linearGradient id="pen-tip" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#f1f2f4"/><stop offset="1" stop-color="#a9acb2"/>
    </linearGradient>
    <filter id="pen-shadow" x="-5%" y="-100%" width="110%" height="300%">
      <feDropShadow dx="{round(pen_t * 0.25)}" dy="{-round(pen_t * 0.55)}" stdDeviation="{round(pen_t * 0.35)}" \
flood-color="#000" flood-opacity="0.4"/>
    </filter>
    <filter id="shadow" x="-10%" y="-5%" width="120%" height="115%">
      <feDropShadow dx="0" dy="{round(w * 0.012)}" stdDeviation="{round(w * 0.014)}" flood-color="#000" \
flood-opacity="0.35"/>
    </filter>
  </defs>
  <rect x="{margin + body_w - button // 2}" y="{margin + round(body_h * 0.10)}" width="{button * 2}" \
height="{round(body_h * 0.05)}" rx="{button}" fill="#2a2c30"/>
  <rect x="{margin + body_w - button // 2}" y="{margin + round(body_h * 0.18)}" width="{button * 2}" \
height="{round(body_h * 0.09)}" rx="{button}" fill="#2a2c30"/>
  <rect x="{margin}" y="{margin}" width="{body_w}" height="{body_h}" rx="{corner}" fill="url(#body)" \
stroke="#5b5f66" stroke-width="3" filter="url(#shadow)"/>
  <rect x="{x0 - 5}" y="{y0 - 5}" width="{w + 10}" height="{h + 10}" rx="{screen_corner + 5}" fill="#000"/>
  <image x="{x0}" y="{y0}" width="{w}" height="{h}" clip-path="url(#screen)" preserveAspectRatio="xMidYMid slice" \
href="data:image/png;base64,{encoded}" xlink:href="data:image/png;base64,{encoded}"/>
  <circle cx="{margin + body_w // 2}" cy="{margin + bezel // 2}" r="{round(bezel * 0.17)}" fill="#0b0c0e" \
stroke="#26282c" stroke-width="3"/>
  <g transform="translate({pen_x} {pen_y}) rotate(90)" filter="url(#pen-shadow)">
    <rect x="{left + tip}" y="{-pen_t // 2}" width="{pen_len - tip}" height="{pen_t}" rx="{pen_t // 2}" \
fill="url(#pen)"/>
    <polygon points="{left},0 {left + tip},{-pen_t // 2} {left + tip},{pen_t // 2}" fill="url(#pen-tip)"/>
    <circle cx="{left + round(pen_t * 0.12)}" cy="0" r="{round(pen_t * 0.12)}" fill="#1d1e21"/>
    <rect x="{left + tip - round(pen_t * 0.12)}" y="{-pen_t // 2}" width="{round(pen_t * 0.34)}" height="{pen_t}" \
fill="#b9bcc1"/>
    <rect x="{left + tip + round(pen_t * 3.2)}" y="{-round(pen_t * 0.2)}" width="{round(pen_t * 2.6)}" \
height="{round(pen_t * 0.4)}" rx="{round(pen_t * 0.2)}" fill="#8c8f96"/>
    <rect x="{left + tip + round(pen_t * 0.5)}" y="{-round(pen_t * 0.38)}" width="{pen_len - tip - pen_t}" \
height="{round(pen_t * 0.1)}" rx="{round(pen_t * 0.05)}" fill="#ffffff" fill-opacity="0.22"/>
    <rect x="{left + pen_len - round(pen_t * 1.1)}" y="{-pen_t // 2}" width="{round(pen_t * 0.5)}" \
height="{pen_t}" fill="#3b3d43"/>
  </g>
</svg>
""", encoding="utf-8")
    print(f"  {svg}")
    return shown


def stop(process: subprocess.Popen | None) -> None:
    """End a process and its children: on Windows the app's worker processes would outlive it, holding its port
    and the open files of the demo copy."""
    if process is None or process.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
    else:
        process.terminate()
    process.wait(timeout=20)


def wait_for(url: str, seconds: float = 40) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            urllib.request.urlopen(url, timeout=1)
            return True
        except OSError:
            time.sleep(0.3)
    return False


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--demo", required=True, type=Path, help="demo working folder with its scans read")
    ap.add_argument("--out", required=True, type=Path, help="folder for the PNGs (made if missing)")
    ap.add_argument("--series", type=Path, help="for aggregate-charts: the folder made by "
                    "tests/synth.py --out <folder> --copies 18 --series")
    ap.add_argument("--print-toml", type=Path, help="a print.toml (the calibration, next to the app's gui.toml, "
                    "e.g. %%APPDATA%%\\ocram\\print.toml) copied to the runs' settings: the home screen shows it as "
                    "calibrated. Without it: not calibrated")
    ap.add_argument("--only", help="comma-separated names, among " + ", ".join(SHOTS))
    ap.add_argument("--port", type=int, default=8765, help="the app's port, and the browser's is this + 1")
    args = ap.parse_args()
    names = [ALIASES.get(n, n) for n in args.only.split(",")] if args.only else list(SHOTS)
    names = list(dict.fromkeys(names))   # an alias and its shot named together: once
    unknown = [n for n in names if n not in SHOTS]
    if unknown:
        sys.exit(f"unknown shot(s): {', '.join(unknown)}")
    if "aggregate-charts" in names and not args.series:
        if args.only:
            sys.exit("aggregate-charts needs --series <folder>")
        names.remove("aggregate-charts")   # a run of every shot without the series: all the others
    if appwindow.port_open(args.port):
        sys.exit(f"port {args.port} is in use: close that app or use --port")
    browser = appwindow.find_browser()
    if browser is None:
        sys.exit("no Edge or Chrome found")
    args.out.mkdir(parents=True, exist_ok=True)

    scratch = Path(tempfile.mkdtemp(prefix="ocram-shots-"))
    server = tab = None
    base = f"http://127.0.0.1:{args.port}"
    debug = args.port + 1
    settings = scratch / "gui.toml"
    try:
        tab = subprocess.Popen([browser, "--headless=new", f"--remote-debugging-port={debug}",
                                f"--user-data-dir={scratch / 'profile'}", f"--window-size={SIZE[0]},{SIZE[1]}",
                                "--hide-scrollbars", "--no-first-run", "--no-default-browser-check", "about:blank"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not wait_for(f"http://127.0.0.1:{debug}/json/version"):
            sys.exit("the browser didn't start")
        target = next(t for t in json.load(urllib.request.urlopen(f"http://127.0.0.1:{debug}/json"))
                      if t["type"] == "page")
        page = Page(target["webSocketDebuggerUrl"])
        for name in names:
            print(name)
            read, unread = scratch / f"{name}-demo", scratch / f"{name}-unread"   # unread: no "already read" banner
            shutil.copytree(args.demo, read, ignore=shutil.ignore_patterns("screenshots"))
            shutil.copytree(read, unread, ignore=shutil.ignore_patterns("read"))
            func, extra = SHOTS[name]
            if callable(extra):   # the Aggregate shot: its own copy of the series (a store is written by the app)
                series = scratch / f"{name}-series"
                shutil.copytree(args.series, series)
                extra = extra(series)
            write_settings(settings, unread, read, extra)
            if args.print_toml:
                shutil.copyfile(args.print_toml, settings.with_name("print.toml"))
            server = subprocess.Popen([sys.executable, "-m", "ocram", "gui", "--no-browser", "--local-only",
                                       "--port", str(args.port)], cwd=ROOT, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, env={**os.environ, "OCRAM_CONFIG": str(settings)})
            if not wait_for(base + "/"):
                sys.exit("the app didn't start")
            page.resize(*SIZE)   # a shot may change it (the tablet's); the next one starts from the standard
            func(page, base)
            page.shot(args.out / f"{name}.png")
            if name in FRAMED:
                frame_svg(args.out / f"{name}.png", args.out / f"{name}.svg")
                # the README's PNG: the same size as every other screenshot, so that the images have one height
                canvas = scratch / f"{FRAMED[name]}.svg"
                page.render_svg(canvas, args.out / f"{FRAMED[name]}.png", frame_svg(args.out / f"{name}.png", canvas, SIZE),
                                SIZE[0])
            stop(server)
            server = None
    finally:
        stop(server)
        stop(tab)
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
