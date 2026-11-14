"""Setting up the local models (plan/14-model-wizard.md): the download through Ollama (against a fake
local server, never a real download), the model capabilities, the models list and its user copy."""

import http.server
import json
import threading

import pytest

from ocram import ollamasetup
from ocram.ollama import Ollama, OllamaCancelled, OllamaError


def fake_ollama(lines: list[dict], pause: threading.Event | None = None) -> tuple[int, http.server.HTTPServer]:
    """A local server answering /api/pull with these JSON lines (waiting for `pause` after the first,
    when given), /api/show with a vision model's capabilities."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.end_headers()
            if self.path == "/api/show":
                self.wfile.write(json.dumps({"capabilities": ["completion", "vision"]}).encode())
                return
            for n, line in enumerate(lines):
                self.wfile.write(json.dumps(line).encode() + b"\n")
                self.wfile.flush()
                if pause is not None and n == 0:
                    pause.wait(5)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1], srv


def test_pull_reports_progress_over_every_layer():
    port, srv = fake_ollama([{"status": "pulling manifest"},
                             {"status": "pulling a", "digest": "a", "total": 100, "completed": 50},
                             {"status": "pulling b", "digest": "b", "total": 300, "completed": 0},
                             {"status": "pulling a", "digest": "a", "total": 100, "completed": 100},
                             {"status": "success"}])
    seen = []
    Ollama(f"http://127.0.0.1:{port}").pull("m", lambda status, done, total: seen.append((done, total)))
    srv.shutdown()
    assert seen[1] == (50, 100) and seen[2] == (50, 400) and seen[-1] == (100, 400)


def test_pull_of_an_unknown_model_says_so():
    port, srv = fake_ollama([{"status": "pulling manifest"}, {"error": "pull model manifest: file does not exist"}])
    with pytest.raises(OllamaError, match="no model named nope"):
        Ollama(f"http://127.0.0.1:{port}").pull("nope")
    srv.shutdown()


def test_pull_stops_when_asked():
    pause, stop = threading.Event(), threading.Event()
    port, srv = fake_ollama([{"status": "pulling a", "digest": "a", "total": 100, "completed": 1},
                             {"status": "pulling a", "digest": "a", "total": 100, "completed": 2},
                             {"status": "success"}], pause)
    stop.set()                       # the Cancel button, before the next line arrives
    with pytest.raises(OllamaCancelled):
        Ollama(f"http://127.0.0.1:{port}").pull("m", None, stop)
    pause.set()
    srv.shutdown()


def test_capabilities():
    port, srv = fake_ollama([])
    assert "vision" in Ollama(f"http://127.0.0.1:{port}").capabilities("m")
    srv.shutdown()


def test_models_list(tmp_path):
    """The package's list reads cleanly; a bad row is skipped with a warning."""
    models, warnings = ollamasetup.load_list()
    assert models and not warnings and any(m.vision for m in models)
    (tmp_path / "models.csv").write_text("name,size,vision,download name\nMine,3,yes,mine:3b\nBroken,big,no,x\n",
                                               encoding="utf-8")
    models, warnings = ollamasetup.load_list(tmp_path / "models.csv")
    assert [(m.name, m.size, m.vision, m.download) for m in models] == [("Mine", 3.0, True, "mine:3b")]
    assert len(warnings) == 1 and "line 3" in warnings[0]
