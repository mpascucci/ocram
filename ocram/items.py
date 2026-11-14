"""Question text and reference solution of each graded item, from the items file
(build/<name>.items.json) written by the build (ocram/build.py) from what the style
records: plain text, code in backticks.

Used by the GUI (solution shown while grading) and by comment suggestions.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .examfolder import items_file

AREA = "\x01"   # where an answer area is in a recorded text (ocram/typst/omr.typ: area-mark)


@dataclass
class ItemText:
    question: str
    part: str
    text: str = ""
    solution: str = ""
    title: str = ""     # title of the question, also for its parts
    section: str = ""   # title of the section the question is in
    # one (prompt, solution) per answer area, in source order (= the order of the
    # answer areas in the layout): the line the blank is on, and its solution
    areas: list[tuple[str, str]] = field(default_factory=list)


def _clean(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _areas(text: str, solutions: list[str], sketches: list[bool] = ()) -> tuple[str, list[tuple[str, str]]]:
    """Replace the area marks of `text` by blanks ([sketch] for a sketch area); return the
    text and, for each area, its prompt (the text of its line, or the line before when the
    area is alone on its line) and its solution."""
    areas = []
    lines = text.split("\n")
    for i, line in enumerate(lines):
        for _ in range(line.count(AREA)):
            prompt = line.replace(AREA, "").strip()
            j = i
            while not prompt and j > 0:
                j -= 1
                prompt = lines[j].replace(AREA, "").strip()
            if prompt.startswith("```"):   # right after a code block: no one-line prompt
                prompt = ""
            areas.append((re.sub(r"^- ", "", prompt), solutions[len(areas)] if len(areas) < len(solutions) else ""))
    blanks = iter(enumerate(areas))

    def blank(_) -> str:
        k, (_, solution) = next(blanks)
        if k < len(sketches) and sketches[k]:
            return "[sketch]"
        return "[code answer]" if solution.startswith("```") else "____"
    text = re.sub(AREA, blank, text)
    return _clean(text), areas


def read(path: Path) -> dict:
    """The items file; empty if the exam wasn't built."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def heading(path: Path) -> tuple[str, str]:
    """Course and title of the exam ("CP1 – Computer Programming 1", "Midterm · Fall 2026")
    from its items file; empty if not built."""
    data = read(path)
    return data.get("course", ""), data.get("title", "")


def parse_items(source: str | Path) -> dict[tuple[str, str], ItemText]:
    """Items of an exam source keyed by (question, part), part '' for a question; from its
    items file (in build/, or next to the source in an unpacked snapshot)."""
    data = read(items_file(Path(source)))
    items: dict[tuple[str, str], ItemText] = {}
    for r in data.get("items", []):
        text, areas = _areas(r["text"], r["areas"], r.get("sketches", []))
        items[(r["question"], r["part"])] = ItemText(r["question"], r["part"], text, "\n\n".join(r["solutions"]),
                                                     r["title"], r["section"], areas)
    # questions get their title, parts the question's title and introduction as context
    titles = {q: it.title for (q, p), it in items.items() if not p}
    for (q, p), item in items.items():
        if not p:
            item.text = f"{item.title}. {item.text}" if item.title else item.text
    intros = {q: it.text for (q, p), it in items.items() if not p}
    for (q, p), item in items.items():
        if p:
            item.title = titles.get(q, "")
            context = intros.get(q, "")
            item.text = f"{context}\n\n({p}) {item.text}" if context else f"({p}) {item.text}"
    return {k: v for k, v in items.items() if v.text or v.solution}
