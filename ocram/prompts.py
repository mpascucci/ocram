"""The prompts for the local model, in prompts.toml (package data), so they can be
changed without touching the code; read once, at import."""

import tomllib
from pathlib import Path

PATH = Path(__file__).with_name("prompts.toml")
PROMPTS = tomllib.loads(PATH.read_text(encoding="utf-8"))
