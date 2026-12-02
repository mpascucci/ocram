"""Grading on a tablet paired with the app on the corrector's PC (no_git/TABLET_NOTES.md; plan 10,
scenario 1). When the Tablet switch in Settings is on (off by default, read at the start; --local-only
overrides it), the app listens on the local network, not only on 127.0.0.1;
the PC's own browser (localhost) keeps everything, another device gets in only once paired:

- the PC shows a one-time code (Tablet button in the Grading header), as a QR code of
  http://<PC address>:<port>/pair?code=... and that address as text; valid CODE_MINUTES, once,
  and only while the dialog is open (closing it cancels the code); MAX_ATTEMPTS wrong codes
  cancel it. Without a valid code the network is closed: an unpaired device gets nothing, /pair
  included;
- /pair checks it and gives the device a session cookie (a random token, kept in memory: a
  restart of the app forgets every device); Revoke on the PC ends that session at once;
- a paired device sees Grading only (/grade, its images, the copies' PDFs): every other page
  leads back there. The gate (Gate, an ASGI middleware) refuses the rest, the websocket too.

Plain HTTP on a trusted network: the code and the cookie keep strangers out, but the traffic is
not encrypted (HTTPS with a certificate made by the app: later).

Development only (dev/dev_gui.py, not installed): the pairings are also kept in a
file (DEV_FILE), so that a paired tablet survives the app reloading on code changes. Any start
without it deletes that file (keep_pairings).
"""

import html
import json
import secrets
import socket
import time
from dataclasses import asdict, dataclass, field
from http.cookies import SimpleCookie
from pathlib import Path

COOKIE = "ocram_tablet"
CODE_MINUTES = 5
MAX_ATTEMPTS = 10
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I: easy to type
LOCAL = {"127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost"}
# what a paired device may load: Grading, NiceGUI's own files and websocket, the work folder's files
TABLET_PATHS = ("/grade", "/_nicegui", "/work", "/favicon.ico")
# the read folder (app.CTX.media_route, /work<hash>/...) holds the results store and the exam as printed
# (its key) too: a paired device gets only its images, all Grading shows from there (app.media)
MEDIA_PREFIX, MEDIA_TYPES = "/work", (".png",)
# the app's home-screen entry (Add to Home Screen): the manifest and its icons, served to a device that is
# pairing or paired. Plain HTTP: browsers don't offer a real install there, only this shortcut.
PWA_PATHS = ("/manifest.webmanifest", "/icon-192.png", "/icon-512.png", "/apple-touch-icon.png",
             "/omr-page.css")   # (theme.PAGE_CSS: the page background)
PWA_HEAD = """<link rel="manifest" href="/manifest.webmanifest">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<meta name="theme-color" content="#1565c0">
<meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Grading">"""
MANIFEST = {"name": "Exam grading", "short_name": "Grading", "start_url": "/grade", "scope": "/",
            "display": "standalone", "orientation": "any", "background_color": "#1565c0", "theme_color": "#1565c0",
            "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
                      {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}]}


def icon_png(size: int) -> bytes:
    """The app's icon, a PNG of `size` pixels: a blue square (full bleed, the system rounds it) with a white
    sheet holding a check mark and lines of text. Drawn at 4 times the size and reduced, for smooth edges;
    everything within the central 80% (the maskable safe zone)."""
    import cv2
    import numpy as np
    big = size * 4
    img = np.zeros((big, big, 3), np.uint8)
    top, bottom = np.array([229, 136, 30]), np.array([161, 71, 13])   # BGR: #1e88e5 down to #0d47a1
    img[:] = (top + (bottom - top) * np.linspace(0, 1, big)[:, None, None]).astype(np.uint8)
    u = lambda v: int(round(v * big))   # a share of the icon's side, in pixels
    x0, y0, x1, y1, r = u(0.26), u(0.2), u(0.74), u(0.8), u(0.06)
    white = (255, 255, 255)
    cv2.rectangle(img, (x0 + r, y0), (x1 - r, y1), white, -1)   # the sheet: a rectangle with round corners
    cv2.rectangle(img, (x0, y0 + r), (x1, y1 - r), white, -1)
    for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r), (x0 + r, y1 - r), (x1 - r, y1 - r)):
        cv2.circle(img, (cx, cy), r, white, -1, cv2.LINE_AA)
    blue = (192, 101, 21)   # #1565c0
    cv2.polylines(img, [np.array([(u(0.36), u(0.40)), (u(0.45), u(0.49)), (u(0.64), u(0.31))])], False, blue,
                  u(0.055), cv2.LINE_AA)
    for y, end in ((0.58, 0.64), (0.66, 0.64), (0.74, 0.52)):   # lines of text
        cv2.line(img, (u(0.36), u(y)), (u(end), u(y)), (232, 201, 179), u(0.03), cv2.LINE_AA)
    small = cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(".png", small)
    return data.tobytes()


@dataclass
class Device:
    token: str
    name: str      # from the browser's user agent: iPad, Android...
    address: str
    paired: float  # time.time()


@dataclass
class Pairing:
    enabled: bool = False        # the app listens on the network (the Tablet switch was on at the start)
    local_only: bool = False     # started with --local-only: the switch is overridden
    port: int = 8080
    code: str = ""               # the current one-time code ("" once used, cancelled or never made)
    expires: float = 0.0
    attempts: int = 0            # wrong codes typed since the current one was made
    devices: dict[str, Device] = field(default_factory=dict)   # by token
    kept: Path | None = None     # development only: the file the devices are kept in (keep_pairings)


STATE = Pairing()


def enable(port: int) -> None:
    STATE.enabled, STATE.port = True, port


def dev_file() -> Path:
    from .settings import path
    return path().parent / "dev_pairings.json"


def keep_pairings(dev: bool, file: Path | None = None) -> None:
    """In development (dev/dev_gui.py): the devices paired so far read from `file`, and written to it
    at each change. Otherwise (every normal start) the file is deleted: pairings in memory only."""
    file = file or dev_file()
    if not dev:
        STATE.kept = None
        file.unlink(missing_ok=True)
        return
    STATE.kept = file
    try:
        STATE.devices = {d["token"]: Device(**d) for d in json.loads(file.read_text(encoding="utf-8"))}
    except (OSError, ValueError, TypeError):
        STATE.devices = {}


def _save_devices() -> None:
    if STATE.kept is not None:
        STATE.kept.parent.mkdir(parents=True, exist_ok=True)
        STATE.kept.write_text(json.dumps([asdict(d) for d in STATE.devices.values()]), encoding="utf-8")


def new_code(now: float | None = None) -> str:
    """A new one-time code (the previous one no longer works)."""
    STATE.code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    STATE.expires = (time.time() if now is None else now) + CODE_MINUTES * 60
    STATE.attempts = 0
    return STATE.code


def code_valid(now: float | None = None) -> bool:
    return bool(STATE.code) and (time.time() if now is None else now) < STATE.expires


def pair(code: str, user_agent: str, address: str, now: float | None = None) -> str | None:
    """A device sends a code: its session token if the code is the current one (then used up),
    else None (a wrong code counts as an attempt; too many cancel the code)."""
    typed = (code or "").strip().upper().replace(" ", "").replace("-", "")
    if not code_valid(now):
        return None
    if not secrets.compare_digest(typed.encode(), STATE.code.encode()):
        STATE.attempts += 1
        if STATE.attempts >= MAX_ATTEMPTS:
            STATE.code = ""
        return None
    STATE.code = ""
    token = secrets.token_urlsafe(32)
    STATE.devices[token] = Device(token, device_name(user_agent), address, time.time() if now is None else now)
    _save_devices()
    return token


def cancel_code() -> None:
    """The pairing dialog closed: no code, the network closed to unpaired devices again."""
    STATE.code = ""


def revoke(token: str) -> None:
    STATE.devices.pop(token, None)
    _save_devices()


# one grader: Grading is open on one page at a time (on the network), the last one opened; the
# others are locked until "Grade here" (no two devices marking the same answers at once)
GRADING = {"holder": None, "where": ""}


def claim_grading(client_id: str, where: str) -> None:
    GRADING.update(holder=client_id, where=where)


def holds_grading(client_id: str) -> bool:
    return GRADING["holder"] in (None, client_id)


def where_is(request) -> str:
    """The device of a page, as the lock names it: "the PC", or "the tablet (iPad · 10.0.0.5)"."""
    if not is_tablet(request):
        return "the PC"
    device = STATE.devices.get(request.cookies.get(COOKIE, ""))
    return f"the tablet ({device.name} · {device.address})" if device else "the tablet"


def device_name(user_agent: str) -> str:
    ua = user_agent or ""
    for key, name in (("iPad", "iPad"), ("iPhone", "iPhone"), ("Android", "Android"), ("CrOS", "Chromebook"),
                      ("Windows", "Windows"), ("Macintosh", "Mac"), ("Linux", "Linux")):
        if key in ua:
            return name
    return "Device"


def is_local(address: str | None) -> bool:
    return address in LOCAL


def addresses() -> list[str]:
    """The PC's addresses on the local network, the most likely first: the one of the default
    route (a UDP socket only picks the route: nothing is sent), then the host name's, if they
    are still this computer's (the router's name lookup may keep an old one)."""
    found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.254.254.254", 1))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    return list(dict.fromkeys(a for a in found if not a.startswith("127.") and _own(a))) or ["127.0.0.1"]


def _own(address: str) -> bool:
    """Whether the address is this computer's: only those can be bound."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind((address, 0))
        return True
    except OSError:
        return False


def pair_url(address: str, code: str) -> str:
    return f"http://{address}:{STATE.port}/pair?code={code}"


def token_of(cookie_header: str) -> str | None:
    """The session token of a request's Cookie header, if it belongs to a paired device."""
    cookie = SimpleCookie()
    try:
        cookie.load(cookie_header or "")
    except Exception:   # a malformed header: no token
        return None
    token = cookie[COOKIE].value if COOKIE in cookie else None
    return token if token in STATE.devices else None


def is_tablet(request) -> bool:
    """The page is opened by a paired device (not the PC's own browser)."""
    if request is None or not STATE.enabled:
        return False
    client = getattr(request, "client", None)
    return not is_local(client.host if client else None)


# -- the gate: an ASGI middleware in front of the whole app ----------------------------

PAIR_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>OCRam: pair this tablet</title>
{pwa}
<style>body{{font-family:system-ui,sans-serif;max-width:28rem;margin:3rem auto;padding:0 1rem;color:#1f2937}}
h1{{font-size:1.4rem}} input{{font-size:1.6rem;letter-spacing:.2em;width:100%;padding:.4rem;text-transform:uppercase}}
button{{font-size:1.2rem;margin-top:1rem;padding:.6rem 1.2rem;background:#1565c0;color:#fff;border:0;border-radius:6px}}
.error{{color:#b91c1c;font-weight:bold}}</style></head><body>
<h1>Grade on this tablet</h1>{message}
<form method="get" action="/pair"><p>Type the code shown in OCRam on the PC (Grading, tablet button),
or scan its QR code.</p><input name="code" autocomplete="off" autofocus>
<button type="submit">Pair</button></form></body></html>"""

CLOSED_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>OCRam</title></head>
<body style="font-family:system-ui,sans-serif;max-width:28rem;margin:3rem auto;padding:0 1rem">
<p>Not available. To pair this tablet, open the tablet button in Grading on the PC, then scan its
QR code.</p></body></html>"""


def _headers(scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


def _query(scope) -> dict[str, str]:
    from urllib.parse import parse_qs
    return {k: v[0] for k, v in parse_qs(scope.get("query_string", b"").decode("latin-1")).items()}


async def _send(send, status: int, body: str = "", headers: list[tuple[str, str]] = ()) -> None:
    data = body.encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"text/html; charset=utf-8"),
                            (b"content-length", str(len(data)).encode()), (b"cache-control", b"no-store")]
                + [(k.encode(), v.encode()) for k, v in headers]})
    await send({"type": "http.response.body", "body": data})


class Gate:
    """In front of the app (main.start, when it listens on the network): the PC (localhost) passes; another
    device may open /pair while the PC's pairing dialog shows a code, and once paired (the cookie)
    Grading only; the rest is refused."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] not in ("http", "websocket") or not STATE.enabled:
            return await self.app(scope, receive, send)
        client = scope.get("client")
        if is_local(client[0] if client else None):
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        headers = _headers(scope)
        paired = token_of(headers.get("cookie", "")) is not None
        if scope["type"] == "websocket":
            if paired and path.startswith("/_nicegui"):
                return await self.app(scope, receive, send)
            await send({"type": "websocket.close", "code": 1008})
            return
        if not paired and not code_valid():   # no pairing dialog open on the PC: closed
            return await _send(send, 403, CLOSED_PAGE)
        if path in PWA_PATHS:
            return await self.app(scope, receive, send)
        if path == "/pair":
            return await self.pair(scope, send, headers, client)
        if not paired:
            return await _send(send, 403, PAIR_PAGE.format(
                pwa=PWA_HEAD, message='<p class="error">This device isn\'t paired with OCRam.</p>'))
        if path.startswith(MEDIA_PREFIX) and not path.lower().endswith(MEDIA_TYPES):
            return await _send(send, 403)
        if path.startswith(TABLET_PATHS):
            return await self.app(scope, receive, send)
        await _send(send, 303, headers=[("location", "/grade")])   # any other page: Grading

    async def pair(self, scope, send, headers, client) -> None:
        code = _query(scope).get("code")
        if code is None:
            return await _send(send, 200, PAIR_PAGE.format(pwa=PWA_HEAD, message=""))
        token = pair(code, headers.get("user-agent", ""), client[0] if client else "")
        if token is None:
            return await _send(send, 403, PAIR_PAGE.format(pwa=PWA_HEAD, message=(
                f'<p class="error">The code {html.escape(code[:16])} is wrong, used or expired: '
                "show a new one on the PC.</p>")))
        await _send(send, 303, headers=[
            ("location", "/grade"),
            ("set-cookie", f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax")])


# -- the PC's side: the Tablet button and its dialog ------------------------------------

def disconnect(token: str) -> None:
    """The pages a revoked device has open reload: the gate then refuses them."""
    from nicegui import Client
    for client in list(Client.instances.values()):
        request = getattr(client, "request", None)
        if request is not None and request.cookies.get(COOKIE) == token:
            client.run_javascript("location.reload()")


def tablet_button() -> None:
    """In the Grading header, on the PC: pair a tablet for grading."""
    from nicegui import ui
    ui.button(icon="tablet_mac", on_click=pairing_dialog).props("flat round dense color=white").mark("tablet") \
        .tooltip("Grade on a tablet: pair it with this app")


def pairing_dialog() -> None:
    from nicegui import ui
    from .common import open_once
    choice = {"address": None}
    with ui.dialog() as dialog, ui.card().classes("w-[34rem] max-w-full"):
        ui.label("Grade on a tablet").classes("text-lg font-bold")
        if not STATE.enabled:
            from .app import CTX
            switch_on = bool(CTX.settings["tablet_grading"])
            if STATE.local_only:
                ui.label("The app was started with --local-only, which overrides the Tablet switch in Settings: "
                         "it accepts this computer's browser only. To pair a tablet, start it without that "
                         "option:").classes("text-sm")
                ui.label("python -m ocram gui").classes("font-mono text-sm bg-grey-2 px-2 py-1")
            elif switch_on:
                ui.label("Tablet grading is on in Settings, but the app started with it off. Restart OCRam "
                         "to apply it.").classes("text-sm")
            else:
                ui.label("Tablet grading is off: the app accepts this computer's browser only. To pair a "
                         "tablet, turn on Tablet grading in Settings (Tablet tab), then restart OCRam.") \
                    .classes("text-sm")
            ui.label("The tablet then opens Grading only, after scanning a one-time code shown here (the tablet "
                     "and this computer on the same network, the port open). The connection is plain HTTP: "
                     "use it on a trusted network (the university's, at home), not on a public Wi-Fi.") \
                .classes("text-sm text-grey-8")

            def to_settings() -> None:
                from . import settings_page
                settings_page.REOPEN["tab"] = "Tablet"
                ui.navigate.to("/settings")

            with ui.row().classes("w-full items-center"):
                if not STATE.local_only:
                    ui.button("Open settings", icon="settings", on_click=to_settings).props("outline") \
                        .mark("tablet-open-settings")
                ui.space()
                ui.button("Close", on_click=dialog.close).props("flat")
            open_once(dialog)
            return
        found = addresses()
        choice["address"] = found[0]

        @ui.refreshable
        def code_view() -> None:
            import segno
            if not code_valid():
                ui.label("No valid code: the last one was used, cancelled or has expired.").classes("text-sm")
                ui.button("New code", icon="qr_code", on_click=lambda: (new_code(), code_view.refresh()))
                return
            url = pair_url(choice["address"], STATE.code)
            with ui.row().classes("items-center gap-4 no-wrap"):
                ui.html(segno.make(url, error="m").svg_inline(scale=5, dark="#000", light="#fff"), sanitize=False)                     .classes("omr-keep-white p-2 rounded").style("background: #fff").mark("pair-qr")   # white behind it, in the dark theme too (contrast)
                with ui.column().classes("gap-1"):
                    ui.label("Scan it with the tablet's camera.").classes("text-sm")
                    ui.label("Can't scan the QR code? On the tablet:").classes("text-sm")
                    # two lines: the address (the QR code's, without the code), then the code to type
                    address = f"http://{choice['address']}:{STATE.port}/pair"
                    ui.link(address, address, new_tab=True).classes("font-mono text-sm break-all").mark("pair-link")
                    with ui.row().classes("items-baseline gap-2"):
                        ui.label("enter the code").classes("text-sm")
                        ui.label(f"{STATE.code[:4]} {STATE.code[4:]}").classes("font-mono font-bold text-lg").mark("pair-code")
                    left = max(0, int(STATE.expires - time.time()))
                    ui.label(f"Valid once, {left // 60}:{left % 60:02d} min left").classes("text-xs text-grey-7")

        @ui.refreshable
        def device_list() -> None:
            ui.label("Paired devices" if STATE.devices else "No device paired yet").classes("font-bold mt-2")
            for d in list(STATE.devices.values()):
                with ui.row().classes("items-center gap-3 w-full"):
                    ui.icon("tablet_mac")
                    ui.label(f"{d.name} · {d.address} · since {time.strftime('%H:%M', time.localtime(d.paired))}")
                    ui.space()
                    ui.button("Revoke", icon="link_off",
                              on_click=lambda d=d: (revoke(d.token), disconnect(d.token), device_list.refresh())) \
                        .props("flat dense color=negative")
            ui.label("Pairing lasts until the app stops: after a restart, pair again.").classes("text-xs text-grey-7")

        if len(found) > 1:
            ui.select(found, value=found[0], label="This computer's address (the tablet's network)",
                      on_change=lambda e: (choice.update(address=e.value), code_view.refresh())).classes("w-72")
        if not code_valid():
            new_code()
        code_view()
        device_list()
        seen = {"state": (STATE.code, len(STATE.devices))}

        def tick() -> None:   # a device paired (the code used), the countdown
            now = (STATE.code, len(STATE.devices))
            if now != seen["state"]:
                seen["state"] = now
                device_list.refresh()
            code_view.refresh()
        ui.timer(1.0, tick)
        ui.label("Unpaired devices can reach the app only while this dialog shows a code. Plain HTTP: on a "
                 "trusted network only. If the tablet can't connect, the firewall must let Python in on this "
                 "network (Windows asks at the first start: allow private networks).").classes("text-xs text-grey-7")
        with ui.row().classes("w-full"):
            ui.space()
            ui.button("Close", on_click=dialog.close).props("flat")
    dialog.on_value_change(lambda e: None if e.value else cancel_code())   # closed: the network too
    open_once(dialog)
