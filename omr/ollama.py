"""Minimal client for a local Ollama server (standard library only).

Only local addresses are accepted: student handwriting never leaves the machine.
"""

import base64
import http.client
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

import cv2
import numpy as np

DEFAULT_URL = "http://127.0.0.1:11434"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class OllamaError(RuntimeError):
    pass


class OllamaTimeout(OllamaError):
    """The model took longer than the timeout (Ollama may still finish it in the background)."""


class OllamaCancelled(OllamaError):
    """The request was stopped by the user (`abort_all`): Ollama stops generating when the connection closes."""


class _Call:
    """One request in flight, so that it can be stopped from another thread."""
    def __init__(self, conn: http.client.HTTPConnection):
        self.conn, self.cancelled = conn, False


_ACTIVE: set[_Call] = set()
_LOCK = threading.Lock()


def abort_all() -> int:
    """Stop every request in flight (the Cancel button): their connections are closed, which makes
    Ollama stop generating, and each raises OllamaCancelled. Returns how many were stopped."""
    with _LOCK:
        calls = list(_ACTIVE)
    for call in calls:
        call.cancelled = True
        try:
            if call.conn.sock:
                call.conn.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        call.conn.close()
    return len(calls)


class Ollama:
    def __init__(self, url: str = DEFAULT_URL, timeout: float = 600, num_predict: int | None = None,
                 temperature: float = 0, num_ctx: int | None = None):
        """`timeout`: longest wait for one answer, seconds; `num_predict`: longest
        answer, tokens (None: the model's own limit); `temperature`: 0 for the most likely
        answer, more for answers that change from one request to the next; `num_ctx`: the
        context, prompt and answer, in tokens (None: Ollama's default, a few thousand)."""
        host = urlparse(url).hostname
        if host not in LOCAL_HOSTS:
            raise ValueError(f"Ollama address {url} is not local; only {', '.join(sorted(LOCAL_HOSTS))} "
                             "are allowed (student data must not leave the machine)")
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.num_predict = num_predict
        self.temperature = temperature
        self.num_ctx = num_ctx

    def _options(self) -> dict:
        options = {"temperature": self.temperature}
        if self.num_predict:
            options["num_predict"] = self.num_predict
        if self.num_ctx:
            options["num_ctx"] = self.num_ctx
        return options

    def _post(self, path: str, payload: dict) -> dict:
        u = urlparse(self.url)
        conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=self.timeout)
        call = _Call(conn)
        with _LOCK:
            _ACTIVE.add(call)
        try:
            conn.request("POST", path, body=json.dumps(payload).encode(),
                         headers={"Content-Type": "application/json"})
            r = conn.getresponse()
            status, data = r.status, r.read()
        except Exception as e:
            if call.cancelled:
                raise OllamaCancelled("stopped") from e
            if isinstance(e, TimeoutError):
                raise OllamaTimeout(f"no answer from the model within {self.timeout:g} s") from e
            if isinstance(e, ConnectionRefusedError):
                raise OllamaError(f"cannot reach Ollama at {self.url}: {e}") from e
            if isinstance(e, (http.client.HTTPException, OSError)):   # e.g. the connection dropped
                raise OllamaError(f"Ollama at {self.url} stopped answering: {e}") from e
            raise
        finally:
            with _LOCK:
                _ACTIVE.discard(call)
            conn.close()
        if call.cancelled:
            raise OllamaCancelled("stopped")
        if status == 404 and payload.get("model"):   # Ollama answers 404 for a model it doesn't have
            model = payload["model"]
            raise OllamaError(f"the model {model} is not installed in Ollama: choose another in Settings "
                              f"(or install it with `ollama pull {model}`)")
        if status >= 400:
            raise OllamaError(f"Ollama at {self.url} refused the request: HTTP {status}")
        return json.loads(data)

    def models(self) -> set[str]:
        try:
            with urllib.request.urlopen(self.url + "/api/tags", timeout=10) as r:
                return {m["name"] for m in json.loads(r.read())["models"]}
        except (urllib.error.URLError, OSError) as e:
            raise OllamaError(f"Ollama is not running at {self.url} (start the Ollama app): {e}") from e

    def chat_image(self, model: str, prompt: str, image: np.ndarray, schema: dict | None = None) -> tuple[str, float]:
        """Send one image with a prompt; returns the answer text and the seconds taken."""
        ok, png = cv2.imencode(".png", image)
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt,
                          "images": [base64.b64encode(png.tobytes()).decode()]}],
            "stream": False,
            "think": False,
            "options": self._options(),
            "keep_alive": "15m",
        }
        if schema:
            payload["format"] = schema
        t = time.time()
        answer = self._post("/api/chat", payload)
        return answer.get("message", {}).get("content", ""), time.time() - t

    def chat(self, model: str, prompt: str, schema: dict | None = None) -> tuple[str, float]:
        """Text-only request; returns the answer text and the seconds taken."""
        payload = {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False,
                   "think": False, "options": self._options(), "keep_alive": "15m"}
        if schema:
            payload["format"] = schema
        t = time.time()
        answer = self._post("/api/chat", payload)
        return answer.get("message", {}).get("content", ""), time.time() - t

    def unload(self, model: str) -> None:
        """Free the memory of a model (before loading another one)."""
        try:
            self._post("/api/generate", {"model": model, "keep_alive": 0})
        except OllamaError:
            pass
