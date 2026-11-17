"""Local-model help while grading (part 4): transcribe an answer, suggest a comment (on a
sketch, from its image: sketches are not transcribed).

Never sets marks or scores: transcriptions are a reading aid, and suggested
comments only fill the comment text box, for the corrector to edit or discard.
"""

import json

import cv2
import numpy as np

from .grading import Item
from .ollama import Ollama
from .prompts import PROMPTS
from .read import DEFAULT_LANGUAGE, TRANSCRIBE_PROMPT_VERSION, clean_transcription, transcribe_prompt

SUGGEST_PROMPT_VERSION = PROMPTS["comment"]["version"]
SUGGEST_PROMPT = PROMPTS["comment"]["text"]
SKETCH_PROMPT_VERSION = PROMPTS["sketch_comment"]["version"]
SKETCH_PROMPT = PROMPTS["sketch_comment"]["text"]


def _scaled(image: np.ndarray, scale: float) -> np.ndarray:
    """`scale` < 1 shrinks the image (faster, but small handwriting gets harder to read)."""
    if scale < 1:
        return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return image


def transcribe(ollama: Ollama, model: str, image: np.ndarray, scale: float = 1.0,
               language: str = DEFAULT_LANGUAGE) -> tuple[str, float, str]:
    """Transcription of an answer crop, in the language the answers are expected in: (text, seconds,
    prompt version)."""
    text, seconds = ollama.chat_image(model, transcribe_prompt(language), _scaled(image, scale))
    return clean_transcription(text), seconds, TRANSCRIBE_PROMPT_VERSION


COMMENT_SCHEMA = {"type": "object", "required": ["correct", "comment"],
                  "properties": {"correct": {"type": "boolean"}, "comment": {"type": "string"}}}


def parse_verdict(text: str) -> tuple[str, bool | None]:
    """The model's {correct, comment} answer as (comment, correct); a malformed answer is kept
    as the comment, with no verdict (None)."""
    try:
        data = json.loads(text)
        comment, correct = data["comment"], data["correct"]
        if isinstance(comment, str) and isinstance(correct, bool):
            return comment.strip().strip('"'), correct
    except (ValueError, KeyError, TypeError):
        pass
    return text.strip().strip('"'), None


def raw_suggestion(comment: str, correct: bool | None) -> str:
    """What is stored as the raw suggestion: the JSON of the verdict, else the comment alone."""
    return json.dumps({"correct": correct, "comment": comment}) if correct is not None else comment


def suggest_comment(ollama: Ollama, model: str, item: Item, answer: str) -> tuple[str, float, bool | None]:
    """A comment judged from the question, the solution and the answer only (not the
    corrector's marks)."""
    prompt = SUGGEST_PROMPT.format(question=item.text or item.label, solution=item.solution or "(not available)",
                                   answer=answer or "(empty)")
    text, seconds = ollama.chat(model, prompt, COMMENT_SCHEMA)
    comment, correct = parse_verdict(text)
    return comment, seconds, correct


def suggest_sketch_comment(ollama: Ollama, model: str, item: Item, image: np.ndarray,
                           scale: float = 1.0) -> tuple[str, float, bool | None]:
    """A comment on a sketch, from its image (a vision model: the transcription one), the
    question and the solution's text."""
    prompt = SKETCH_PROMPT.format(question=item.text or item.label, solution=item.solution or "(not available)")
    text, seconds = ollama.chat_image(model, prompt, _scaled(image, scale), COMMENT_SCHEMA)
    comment, correct = parse_verdict(text)
    return comment, seconds, correct
