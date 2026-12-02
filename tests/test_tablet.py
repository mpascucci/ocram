"""Tablet pairing (ocram/gui/tablet.py): one-time codes, sessions, and the gate in front of the app
(an ASGI middleware, called here with fake requests)."""

import asyncio

import pytest

from ocram.gui import tablet as T


@pytest.fixture(autouse=True)
def fresh():
    T.STATE.__init__()
    T.enable(8080)
    yield
    T.STATE.__init__()


def test_code_once_and_expiry():
    code = T.new_code(now=1000)
    assert len(code) == 8 and set(code) <= set(T.CODE_ALPHABET)
    assert T.pair(code, "Mozilla (iPad)", "10.0.0.5", now=1000 + T.CODE_MINUTES * 60 + 1) is None   # expired
    code = T.new_code(now=1000)
    token = T.pair(f"{code[:4].lower()} {code[4:]}", "Mozilla (iPad)", "10.0.0.5", now=1001)   # as typed
    assert token and T.STATE.devices[token].name == "iPad"
    assert T.pair(code, "", "10.0.0.6", now=1002) is None      # used up
    T.revoke(token)
    assert not T.STATE.devices


def test_wrong_codes_cancel_the_code():
    code = T.new_code(now=0)
    for _ in range(T.MAX_ATTEMPTS):
        assert T.pair("WRONGXYZ", "", "10.0.0.9", now=1) is None
    assert T.pair(code, "", "10.0.0.5", now=1) is None   # cancelled after too many attempts


def call(path: str, host: str = "10.0.0.5", cookie: str = "", kind: str = "http", query: str = "") -> dict:
    """Send one request through the gate: what the app saw, and the response."""
    seen, sent = [], []

    async def app(scope, receive, send):
        seen.append(scope["path"])

    async def send(message):
        sent.append(message)

    async def receive():
        return {}

    headers = [(b"cookie", cookie.encode())] if cookie else []
    scope = {"type": kind, "path": path, "client": (host, 50000), "headers": headers,
             "query_string": query.encode()}
    asyncio.run(T.Gate(app)(scope, receive, send))
    start = next((m for m in sent if m["type"] == "http.response.start"), None)
    return {"passed": bool(seen), "status": start["status"] if start else None,
            "headers": {k.decode(): v.decode() for k, v in start["headers"]} if start else {},
            "closed": any(m["type"] == "websocket.close" for m in sent)}


def test_gate():
    assert call("/results", host="127.0.0.1")["passed"]                 # the PC: everything
    r = call("/grade")
    assert not r["passed"] and r["status"] == 403                        # not paired
    assert call("/_nicegui_ws/socket.io/", kind="websocket")["closed"]
    r = call("/pair")                                                    # no pairing dialog open: closed
    assert r["status"] == 403 and not r["passed"]
    code = T.new_code()                                                  # the dialog opens
    assert call("/pair")["status"] == 200                                # the form to type the code
    assert call("/pair", query="code=NOPE1234")["status"] == 403
    r = call("/pair", query=f"code={code}")
    assert r["status"] == 303 and r["headers"]["location"] == "/grade"
    cookie = r["headers"]["set-cookie"].split(";")[0]
    assert "HttpOnly" in r["headers"]["set-cookie"]
    assert call("/grade", cookie=cookie)["passed"]
    assert call("/grade/copy/1.pdf", cookie=cookie)["passed"]
    assert call("/_nicegui/3.0/static/x.js", cookie=cookie)["passed"]
    assert call("/_nicegui_ws/socket.io/", cookie=cookie, kind="websocket")["passed"]
    assert call("/work123/gui/shown/q1a/c001-1.png", cookie=cookie)["passed"]       # the read folder's images
    for other in ("/work123/results.sqlite", "/work123/exam/build/exam.key", "/work123/exam/exam.typ",
                  "/work123/x.png/../results.sqlite"):                               # nothing else of it
        r = call(other, cookie=cookie)
        assert not r["passed"] and r["status"] == 403, other
    assert call("/work123/results.sqlite", host="127.0.0.1")["passed"]               # the PC: still everything
    r = call("/results", cookie=cookie)                                 # not Grading: back to it
    assert not r["passed"] and r["status"] == 303 and r["headers"]["location"] == "/grade"
    assert not call("/grade", cookie="ocram_tablet=forged")["passed"]
    assert call("/pair")["status"] == 403                                # code used: closed again
    assert call("/grade", cookie=cookie)["passed"]                       # the paired device still gets in
    T.new_code()
    T.cancel_code()                                                      # the dialog closed
    assert call("/pair")["status"] == 403
    T.revoke(cookie.split("=", 1)[1])
    assert call("/grade", cookie=cookie)["status"] == 403


def test_gate_off_local_only():
    T.STATE.enabled = False
    assert call("/results")["passed"]   # --local-only: not on the network, the gate lets all through


def test_listens_on_network_only_when_switched_on():
    from ocram.gui import settings
    from ocram.gui.main import listens_on_network
    assert settings.DEFAULTS["tablet_grading"] is False       # the app starts without listening to the network
    assert not listens_on_network(dict(settings.DEFAULTS))
    on = dict(settings.DEFAULTS, tablet_grading=True)
    assert listens_on_network(on)
    assert not listens_on_network(on, local_only=True)        # --local-only wins over the switch


def test_addresses_only_own(monkeypatch):
    # the router's name lookup may keep an address the computer no longer has (192.0.2.1: never assigned)
    monkeypatch.setattr(T.socket, "gethostbyname_ex", lambda name: (name, [], ["192.0.2.1"]))
    assert "192.0.2.1" not in T.addresses()


def test_one_grading_page():
    T.GRADING.update(holder=None, where="")
    assert T.holds_grading("pc")                 # nobody yet
    T.claim_grading("pc", "the PC")
    T.claim_grading("tab", "the tablet")         # the last one opened takes it
    assert T.holds_grading("tab") and not T.holds_grading("pc")
    T.GRADING.update(holder=None, where="")


def test_pairings_kept_only_in_dev(tmp_path):
    kept = tmp_path / "dev_pairings.json"
    T.keep_pairings(True, kept)                     # dev/dev_gui.py: kept on disk
    token = T.pair(T.new_code(), "Mozilla (iPad)", "10.0.0.5")
    T.STATE.devices = {}                            # the app reloads...
    T.keep_pairings(True, kept)
    assert token in T.STATE.devices                 # ...the tablet still paired
    T.revoke(token)
    assert token not in kept.read_text()
    T.pair(T.new_code(), "Mozilla (iPad)", "10.0.0.5")
    T.keep_pairings(False, kept)                    # a normal start: the file deleted, nothing written
    assert not kept.exists()
    T.pair(T.new_code(), "Mozilla (iPad)", "10.0.0.6")
    assert not kept.exists()


def test_no_dev_option(monkeypatch):
    """Development mode only from dev/dev_gui.py: no option of the commands turns it on."""
    import ocram.gui.main
    from ocram.__main__ import main
    seen = {}
    monkeypatch.setattr(ocram.gui.main, "start", lambda *a, **k: seen.update(k))
    main(["gui", "--no-browser"])
    assert seen["dev"] is False
    with pytest.raises(SystemExit):
        main(["gui", "--dev"])
