"""The language the answers are written in (the user setting transcribe_language) is told to the model."""

from ocram import assist
from ocram.gui import settings
from ocram.read import DEFAULT_LANGUAGE, TRANSCRIBE_PROMPT, transcribe_prompt


def test_prompt_names_the_language():
    assert "{language}" in TRANSCRIBE_PROMPT
    assert settings.DEFAULTS["transcribe_language"] == DEFAULT_LANGUAGE == "English"
    assert "written in English" in transcribe_prompt()
    italian = transcribe_prompt("Italian")
    assert "written in Italian" in italian and "{language}" not in italian
    assert transcribe_prompt("  ") == transcribe_prompt()   # nothing typed: English


def test_transcribe_sends_the_prompt_with_the_language():
    sent = []

    class Fake:
        def chat_image(self, model, prompt, image):
            sent.append(prompt)
            return "ciao", 0.1

    text, _, version = assist.transcribe(Fake(), "m", __import__("numpy").zeros((4, 4), "uint8"), 1.0, "Italian")
    assert text == "ciao" and "written in Italian" in sent[0] and version == "8"
