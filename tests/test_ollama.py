"""The Ollama client's errors, against fake local servers (never the real model)."""

import socket
import threading

import pytest

from omr.ollama import Ollama, OllamaError, OllamaTimeout


def fake_server(answer: bool) -> tuple[int, list]:
    """A local server that accepts one connection and then stays silent (answer=False)
    or closes it at once (answer=True)."""
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    held: list = []

    def run():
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
