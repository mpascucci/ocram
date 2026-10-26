"""Minimal client for a local Ollama server (standard library only).

Only local addresses are accepted: student handwriting never leaves the machine.
"""

import base64
import http.client
import json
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


class Ollama:
    def __init__(self, url: str = DEFAULT_URL, timeout: float = 600, num_predict: int | None = None,
                 temperature: float = 0):
        """`timeout`: longest wait for one answer, seconds; `num_predict`: longest
        answer, tokens (None: the model's own limit); `temperature`: 0 for the most likely
        answer, more for answers that change from one request to the next."""
        host = urlparse(url).hostname
        if host not in LOCAL_HOSTS:
            raise ValueError(f"Ollama address {url} is not local; only {', '.join(sorted(LOCAL_HOSTS))} "
                             "are allowed (student data must not leave the machine)")
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.num_predict = num_predict
        self.temperature = temperature

    def _options(self) -> dict:
        options = {"temperature": self.temperature}
        if self.num_predict:
            options["num_predict"] = self.num_predict
        return options

    def _post(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(self.url + path, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read())
        except TimeoutError as e:
            raise OllamaTimeout(f"no answer from the model within {self.timeout:g} s") from e
        except urllib.error.URLError as e:
            if isinstance(e.reason, TimeoutError):
                raise OllamaTimeout(f"no answer from the model within {self.timeout:g} s") from e
            raise OllamaError(f"cannot reach Ollama at {self.url}: {e}") from e
        except (http.client.HTTPException, OSError) as e:   # e.g. the connection dropped
            raise OllamaError(f"Ollama at {self.url} stopped answering: {e}") from e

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

    def chat(self, model: str, prompt: str) -> tuple[str, float]:
        """Text-only request; returns the answer text and the seconds taken."""
        payload = {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False,
                   "think": False, "options": self._options(), "keep_alive": "15m"}
        t = time.time()
        answer = self._post("/api/chat", payload)
        return answer.get("message", {}).get("content", ""), time.time() - t

    def unload(self, model: str) -> None:
        """Free the memory of a model (before loading another one)."""
        try:
            self._post("/api/generate", {"model": model, "keep_alive": 0})
        except OllamaError:
            pass
