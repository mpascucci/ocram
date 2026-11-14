"""The Ollama client's errors, against fake local servers (never the real model)."""

import socket
import threading

import pytest

from ocram.ollama import Ollama, OllamaError, OllamaTimeout, vision_models


def fake_server(answer: bool) -> tuple[int, list]:
    """A local server that accepts connections and then stays silent (answer=False)
    or closes them at once (answer=True)."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    held: list = []

    def run():
        while True:   # the client first asks what is loaded (/api/ps), then sends the request
            conn, _ = srv.accept()
            if answer:
                conn.close()
            else:
                held.append(conn)   # keep it open, never answer
    threading.Thread(target=run, daemon=True).start()
    return srv.getsockname()[1], held


def test_timeout():
    port, held = fake_server(answer=False)
    with pytest.raises(OllamaTimeout):
        Ollama(f"http://127.0.0.1:{port}", timeout=0.5).chat("model", "hello")
    for conn in held:
        conn.close()


def test_dropped_connection_is_not_a_timeout():
    port, _ = fake_server(answer=True)
    with pytest.raises(OllamaError) as e:
        Ollama(f"http://127.0.0.1:{port}", timeout=5).chat("model", "hello")
    assert not isinstance(e.value, OllamaTimeout)


def test_only_local_addresses():
    with pytest.raises(ValueError):
        Ollama("http://example.com:11434")


def test_temperature():
    """0 unless asked (comments: the variety of the settings)."""
    assert Ollama()._options()["temperature"] == 0
    assert Ollama(temperature=0.5, num_predict=200)._options() == {"temperature": 0.5, "num_predict": 200}


def test_missing_model_says_so():
    import http.server

    class NotFound(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(404)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), NotFound)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pytest.raises(OllamaError) as e:
            Ollama(f"http://127.0.0.1:{srv.server_port}", timeout=5).chat("qwen-x:3b", "hello")
    finally:
        srv.shutdown()
    assert "qwen-x:3b is not installed" in str(e.value) and "Settings" in str(e.value)


def test_abort_stops_a_request_in_flight():
    """The Cancel button: abort_all closes the connection of a request waiting for the model."""
    from ocram.ollama import OllamaCancelled, abort_all
    port, held = fake_server(answer=False)
    found: list = []

    def ask():
        try:
            Ollama(f"http://127.0.0.1:{port}", timeout=30).chat("model", "hello")
        except OllamaError as e:
            found.append(e)
    t = threading.Thread(target=ask)
    t.start()
    for _ in range(100):   # until the request is waiting on the server
        if held:
            break
        threading.Event().wait(0.05)
    assert held and abort_all() == 1
    t.join(5)
    assert not t.is_alive() and isinstance(found[0], OllamaCancelled)
    for conn in held:
        conn.close()


def test_vision_models():
    """Which models can read images, from /api/show; no filter (None) when Ollama doesn't say."""
    import http.server
    import json

    caps = {"seer": ["completion", "vision"], "writer": ["completion"], "embed": ["embedding"]}

    class Show(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            model = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["model"]
            body = json.dumps({"capabilities": caps[model]} if model in caps else {}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Show)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = Ollama(f"http://127.0.0.1:{server.server_address[1]}")
        assert vision_models(client, ["seer", "writer", "embed"]) == {"seer"}
        assert vision_models(client, ["old-model"]) is None   # no capabilities reported: no filter
    finally:
        server.shutdown()
        from ocram.ollama import CAPABILITIES
        CAPABILITIES.clear()
