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
from collections.abc import Callable
import urllib.request
from urllib.parse import urlparse

import cv2
import numpy as np

DEFAULT_URL = "http://127.0.0.1:11434"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


CAPABILITIES: dict[str, set[str]] = {}   # model name -> what it can do, once Ollama said (vision_models)


def vision_models(client, names) -> set[str] | None:
    """Those of `names` that can read images (`client.capabilities`, asked once per model in a session);
    None when Ollama says nothing for any of them (an older version): no filter."""
    for m in names:
        if m not in CAPABILITIES:
            found = client.capabilities(m)
            if found:
                CAPABILITIES[m] = found
    known = {m: CAPABILITIES.get(m) for m in names}
    if not any(known.values()):
        return None
    return {m for m, c in known.items() if c and "vision" in c}


class OllamaError(RuntimeError):
    pass


class OllamaTimeout(OllamaError):
    """The model took longer than the timeout (Ollama may still finish it in the background)."""


class OllamaCancelled(OllamaError):
    """The request was stopped by the user (`abort_all`): Ollama stops generating when the connection closes."""


def pull_error(model: str, error: str) -> str:
    """Ollama's error for a download, in plain words."""
    low = error.lower()
    if "file does not exist" in low or "not found" in low or "manifest" in low and "unknown" in low:
        return f"Ollama's library has no model named {model}: check the name"
    if "no space" in low or "disk" in low:
        return f"not enough disk space to download {model} ({error})"
    if any(w in low for w in ("dial tcp", "lookup", "no such host", "network", "timeout", "connection")):
        return f"Ollama couldn't reach its library to download {model} (is this computer online?): {error}"
    return f"Ollama couldn't download {model}: {error}"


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
        sock = call.conn.sock
        try:
            if sock:
                sock.shutdown(socket.SHUT_RDWR)
                # Windows: shutdown doesn't wake a read waiting in another thread, closing the socket does; and
                # close() is deferred while the response's file object still uses it, so close it for real
                getattr(sock, "_real_close", sock.close)()
        except OSError:
            pass
        call.conn.close()
    return len(calls)


LOAD_TIMEOUT = 600   # longest wait for a model to load into memory, seconds (not part of a request's timeout)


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
        self.last_usage = (0, 0)   # tokens of the last chat answer: (read = prompt and image, written = answer)

    def _options(self) -> dict:
        options = {"temperature": self.temperature}
        if self.num_predict:
            options["num_predict"] = self.num_predict
        if self.num_ctx:
            options["num_ctx"] = self.num_ctx
        return options

    def _post(self, path: str, payload: dict, timeout: float | None = None) -> dict:
        return self._request("POST", path, payload, timeout)

    def _request(self, method: str, path: str, payload: dict | None, timeout: float | None = None) -> dict:
        timeout = timeout or self.timeout
        payload = payload or {}
        u = urlparse(self.url)
        conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
        call = _Call(conn)
        with _LOCK:
            _ACTIVE.add(call)
        try:
            conn.connect()
            if call.cancelled:   # Cancel came while connecting: there was no socket to close yet
                raise OllamaCancelled("stopped")
            if method == "POST":
                conn.request("POST", path, body=json.dumps(payload).encode(),
                             headers={"Content-Type": "application/json"})
            else:
                conn.request("GET", path)
            r = conn.getresponse()
            status, data = r.status, r.read()
        except Exception as e:
            if call.cancelled:
                raise OllamaCancelled("stopped") from e
            if isinstance(e, TimeoutError):
                raise OllamaTimeout(f"no answer from the model within {timeout:g} s") from e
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

    def ensure_loaded(self, model: str) -> None:
        """Load `model` into memory if it isn't (Ollama's /api/ps lists the loaded ones), waiting up to
        LOAD_TIMEOUT: the timeout of a request is then only the model's reading, not its loading.
        If Ollama doesn't say what is loaded, nothing is done (the request loads it)."""
        try:   # (a request like the others, so that Cancel reaches it)
            info = self._request("GET", "/api/ps", None, timeout=min(10, self.timeout))
            running = {name for m in info.get("models", []) for name in (m.get("name"), m.get("model"))}
        except OllamaCancelled:
            raise
        except (OllamaError, ValueError):
            return
        if model not in running:
            self._post("/api/generate", {"model": model, "keep_alive": "15m", "options": self._options()},
                       timeout=LOAD_TIMEOUT)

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
        self.ensure_loaded(model)
        t = time.time()
        answer = self._post("/api/chat", payload)
        self.last_usage = (answer.get("prompt_eval_count") or 0, answer.get("eval_count") or 0)
        return answer.get("message", {}).get("content", ""), time.time() - t

    def chat(self, model: str, prompt: str, schema: dict | None = None) -> tuple[str, float]:
        """Text-only request; returns the answer text and the seconds taken."""
        payload = {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False,
                   "think": False, "options": self._options(), "keep_alive": "15m"}
        if schema:
            payload["format"] = schema
        self.ensure_loaded(model)
        t = time.time()
        answer = self._post("/api/chat", payload)
        self.last_usage = (answer.get("prompt_eval_count") or 0, answer.get("eval_count") or 0)
        return answer.get("message", {}).get("content", ""), time.time() - t

    def capabilities(self, model: str) -> set[str]:
        """What an installed model can do, as Ollama says (`/api/show`): "completion", "vision"...;
        empty if Ollama doesn't say (older versions)."""
        try:
            return set(self._post("/api/show", {"model": model}).get("capabilities") or [])
        except OllamaError:
            return set()

    def pull(self, model: str, progress: Callable[[str, int, int], None] | None = None,
             stop: threading.Event | None = None) -> None:
        """Download a model into Ollama (`/api/pull`; Ollama itself downloads it from its library,
        this client only talks to the local server). `progress(status, done, total)` in bytes over
        every layer seen so far; `stop` set: the download stops (OllamaCancelled; what was downloaded
        stays in Ollama's cache and is resumed by the next pull)."""
        u = urlparse(self.url)
        conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=60)   # between two lines
        call = _Call(conn)
        with _LOCK:
            _ACTIVE.add(call)
        layers: dict[str, tuple[int, int]] = {}   # digest -> (completed, total)
        try:
            conn.request("POST", "/api/pull", body=json.dumps({"model": model, "stream": True}).encode(),
                         headers={"Content-Type": "application/json"})
            r = conn.getresponse()
            if r.status >= 400 and r.status != 500:
                raise OllamaError(f"Ollama refused to download {model}: HTTP {r.status}")
            for line in r:
                if stop is not None and stop.is_set():
                    call.cancelled = True
                    raise OllamaCancelled("stopped")
                if not line.strip():
                    continue
                msg = json.loads(line)
                if "error" in msg:
                    raise OllamaError(pull_error(model, msg["error"]))
                if msg.get("digest") and msg.get("total"):
                    layers[msg["digest"]] = (int(msg.get("completed") or 0), int(msg["total"]))
                if progress:
                    progress(msg.get("status", ""), sum(c for c, _ in layers.values()),
                             sum(t for _, t in layers.values()))
                if msg.get("status") == "success":
                    return
            raise OllamaError(f"the download of {model} stopped before the end")
        except (OllamaError, json.JSONDecodeError):
            raise
        except Exception as e:
            if call.cancelled or (stop is not None and stop.is_set()):
                raise OllamaCancelled("stopped") from e
            if isinstance(e, ConnectionRefusedError):
                raise OllamaError(f"cannot reach Ollama at {self.url}: {e}") from e
            if isinstance(e, (http.client.HTTPException, OSError)):
                raise OllamaError(f"the download of {model} stopped: {e}") from e
            raise
        finally:
            with _LOCK:
                _ACTIVE.discard(call)
            conn.close()

    def unload(self, model: str) -> None:
        """Free the memory of a model (before loading another one)."""
        try:
            self._post("/api/generate", {"model": model, "keep_alive": 0})
        except OllamaError:
            pass
