"""Local-model help while grading (part 4): transcribe an answer, suggest a comment.

Never sets marks or scores: transcriptions are a reading aid, and suggested
comments only fill the comment text box, for the corrector to edit or discard.
"""

import cv2
import numpy as np

from .grading import MARK_VALUES, ZERO, Item
from .ollama import Ollama
from .prompts import PROMPTS
from .read import TRANSCRIBE_PROMPT, TRANSCRIBE_PROMPT_VERSION

SUGGEST_PROMPT_VERSION = PROMPTS["comment"]["version"]
SUGGEST_PROMPT = PROMPTS["comment"]["text"]


def transcribe(ollama: Ollama, model: str, image: np.ndarray, scale: float = 1.0) -> tuple[str, float, str]:
    """Transcription of an answer crop: (text, seconds, prompt version). `scale` < 1
    shrinks the image first (faster, but small handwriting gets harder to read)."""
    if scale < 1:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    text, seconds = ollama.chat_image(model, TRANSCRIBE_PROMPT, image)
    return text.strip(), seconds, TRANSCRIBE_PROMPT_VERSION


def describe_marks(marks: list) -> str:
    if any(m["kind"] == ZERO for m in marks):
        return "no points for this answer"
    full = sum(1 for m in marks if m["kind"] == "X")
    half = sum(1 for m in marks if m["kind"] == "~")
    if not full and not half:
        return "no errors"
    parts = [f"{full} error{'s' * (full != 1)}" if full else "", f"{half} minor error{'s' * (half != 1)}" if half else ""]
    total = sum(MARK_VALUES.get(m["kind"], 0) for m in marks)
    return " and ".join(p for p in parts if p) + f" ({total:g} points lost)"


def suggest_comment(ollama: Ollama, model: str, item: Item, answer: str, marks: list) -> tuple[str, float]:
    prompt = SUGGEST_PROMPT.format(question=item.text or item.label, solution=item.solution or "(not available)",
                                   answer=answer or "(empty)", marks=describe_marks(marks))
    text, seconds = ollama.chat(model, prompt)
    return text.strip().strip('"'), seconds
