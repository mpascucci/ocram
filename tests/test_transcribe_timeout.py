"""The automatic timeout of Transcribe all (setting "Automatic timeout (batch)", ocram/gui/page_helpers.py
transcription_of): the configured timeout for a question's first answers, then the estimate from their times
(ident.estimate_timeout); off, or outside a batch, always the configured one. The fake model records the
timeout each request was given."""

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from ocram.gui import page_helpers as ph
from ocram.gui.answer_views import View


@pytest.fixture
def fake_model(monkeypatch):
    """Requests' timeouts, seconds; each fake answer takes 2 s."""
    timeouts = []

    def transcribe(client, model, image, quality, language):
        timeouts.append(client.timeout)
        return "text", 2.0, "v1"

    async def io_bound(fn, *args):
        return fn(*args)
    monkeypatch.setattr(ph, "transcribe", transcribe)
    monkeypatch.setattr(ph, "run", SimpleNamespace(io_bound=io_bound))
    monkeypatch.setattr(ph, "read_png", lambda path: None)
    monkeypatch.setattr(ph, "db", lambda: None)
    monkeypatch.setattr(ph.g, "transcription", lambda *a: None)          # never transcribed yet
    monkeypatch.setattr(ph.g, "save_transcription", lambda *a: None)
    monkeypatch.setattr(ph.A, "ollama", lambda use="": SimpleNamespace(timeout=10.0))   # a new client per request
    return timeouts


def run_batch(monkeypatch, auto: bool, times: list | None) -> None:
    monkeypatch.setattr(ph.CTX, "settings", {"transcribe_model": "fake", "transcribe_auto_timeout": auto,
                                             "quality": next(iter(ph.QUALITY)), "transcribe_language": "English"})
    view = View(Path("answer.png"), 1, 0, 0, 10, 10, 1)

    async def main():
        for copy in range(1, 6):   # one question, five copies, as Transcribe all does
            await ph.transcription_of(copy, None, view, times=times)
    asyncio.run(main())


def test_batch_timeout_estimated_after_three_answers(fake_model, monkeypatch):
    times = []
    run_batch(monkeypatch, auto=True, times=times)
    # the configured 10 s for the first three, then twice the mean of steady 2 s answers: 4 s (below the configured)
    assert fake_model == [10.0, 10.0, 10.0, 4.0, 4.0]
    assert times == [2.0] * 5


def test_batch_timeout_switch_off(fake_model, monkeypatch):
    run_batch(monkeypatch, auto=False, times=[])
    assert fake_model == [10.0] * 5


def test_single_transcription_keeps_configured_timeout(fake_model, monkeypatch):
    run_batch(monkeypatch, auto=True, times=None)   # a click on Transcribe in Grading: no batch, no times
    assert fake_model == [10.0] * 5
