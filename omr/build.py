"""Build an exam with Typst (plan/7-markdown-typst.md): the proof-reading exam PDF with
its layout file and items file, or the solutions PDF.

The source, <name>.typ at the root of the working folder, imports the style
(build/omr.typ, copied from omr/typst/omr.typ). The style records every box the
reading needs, every grading and the text of every question in a metadata labelled
<omr>; after compiling, build() reads them with typst.query and writes

    build/<name>.omr.csv      positions and grading (omr/layout.py)
    build/<name>.items.json   heading, question texts and solutions (omr/items.py)

and checks the grading: answer space without max and weight is a warning, answer
space or grading outside the parts of a question with parts an error; answer space
past the bottom margin (a sketch too tall for what follows it) a warning.
"""

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
import typst

from . import printconfig
from .examfolder import id_label, items_file, layout_file
from .gui import settings

PT_PER_MM = 72 / 25.4
COLUMNS = ["page", "question", "part", "kind", "label", "x", "y", "w", "h", "correct", "max", "weight", "bonus"]
ANSWER_KINDS = ("answer-area", "choice", "multichoice")


class BuildError(RuntimeError):
    pass


@dataclass
class Built:
    pdf: Path
    warnings: list[str] = field(default_factory=list)
    total_weight: float = 0.0   # of the graded items, bonus items not counted


def solutions_pdf(source: Path) -> Path:
    return source.with_name(source.stem + "_solutions.pdf")


def inputs(folder: Path, solutions: bool) -> dict[str, str]:
    """sys.inputs of the style: the print settings, the label of the identifier line, the
    exam's main colour (user settings) with the dark one of its hue for text, and which PDF."""
    accent = settings.load()["exam_color"]
    values = printconfig.typst_inputs(printconfig.load()) | {
        "id-label": id_label(folder), "accent": accent, "accent-dark": settings.dark_color(accent),
        "accent-light": "1" if settings.light_color(accent) else "0"}
    return values | ({"solutions": "1"} if solutions else {})


def build(source: Path, solutions: bool = False) -> Built:
    """Compile the proof-reading exam PDF (then write the layout and items files) or the
    solutions PDF, next to the source."""
    folder = source.parent
    pdf = solutions_pdf(source) if solutions else source.with_suffix(".pdf")
    args = dict(root=str(folder), sys_inputs=inputs(folder, solutions))
    try:
        _, warnings = typst.compile_with_warnings(str(source), output=str(pdf), **args)
        records = [] if solutions else json.loads(typst.query(str(source), "<omr>", field="value", **args))
    except typst.TypstError as e:
        # the diagnostic shows where: file, line and the source line with a pointer
        raise BuildError((getattr(e, "diagnostic", "") or str(e)).strip()) from None
    built = Built(pdf, [str(w.message) for w in warnings])
    if not solutions:
        built.warnings += check(records) + check_margin(records, pdf)
        built.total_weight = sum(r["weight"] for r in records if r["kind"] == "grading" and not r["bonus"])
        write_layout(records, pdf, layout_file(source))
        write_items(records, items_file(source), printconfig.typst_inputs(printconfig.load()))
    return built


def _item(r: dict) -> str:
    return f"{r['question']}{r['part']}"


def check(records: list[dict]) -> list[str]:
    """Warnings about the grading; raises BuildError where the items can't be graded."""
    graded = {(r["question"], r["part"]) for r in records if r["kind"] == "grading"}
    answers = [r for r in records if r["kind"] in ANSWER_KINDS]
    with_parts = {q for q, p in graded if p} | {r["question"] for r in answers if r["part"]}
    errors = [f"question {q} has max and weight and also parts: give them to the parts only"
              for q, p in sorted(graded) if not p and q in with_parts]
    errors += [f"question {q} has parts and also answer space outside them: make that answer space a part "
               f"of its own, or turn the parts into a list if one answer covers them all"
               for q in sorted({r["question"] for r in answers if not r["part"] and r["question"] in with_parts})]
    if errors:
        raise BuildError("; ".join(errors))
    missing = sorted({_item(r) for r in answers if (r["question"], r["part"]) not in graded})
    return [f"question {item or '(none)'} has answer space but no max and weight" for item in missing]


def check_margin(records: list[dict], pdf: Path) -> list[str]:
    """Warnings about answer space running past the bottom margin of its page: a sketch
    (#sketch) is at most one page high, but what follows it in its question is not counted."""
    exam = next((r for r in records if r["kind"] == "exam"), {})
    if "margin-bottom" not in exam:
        return []
    with pymupdf.open(pdf) as doc:
        bottom = doc[0].rect.height / PT_PER_MM - exam["margin-bottom"]
    over = sorted({_item(r) for r in records if r["kind"] in ANSWER_KINDS and r["y"] + r["h"] > bottom + 0.5})
    return [f"question {item}: answer space runs past the bottom margin of the page: make its sketch shorter"
            for item in over]


def _mm(x: float) -> str:
    return f"{x:.2f}"


def write_layout(records: list[dict], pdf: Path, path: Path) -> None:
    """The layout file: one row per page, per recorded box and per graded item."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for n, page in enumerate(pymupdf.open(pdf), start=1):
        rows.append({"page": n, "kind": "page", "x": "0", "y": "0",
                     "w": _mm(page.rect.width / PT_PER_MM), "h": _mm(page.rect.height / PT_PER_MM)})
    for r in records:
        if r["kind"] == "grading":
            rows.append({"question": r["question"], "part": r["part"], "kind": "grading", "max": r["max"],
                         "weight": r["weight"], "bonus": int(r["bonus"])})
        elif "page" in r:
            rows.append({"page": r["page"], "question": r["question"], "part": r["part"], "kind": r["kind"],
                         "label": r["label"], "x": _mm(r["x"]), "y": _mm(r["y"]), "w": _mm(r["w"]),
                         "h": _mm(r["h"]), "correct": int(r["correct"]) if r["kind"] in ANSWER_KINDS else ""})
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, COLUMNS, restval="")
        w.writeheader()
        w.writerows(rows)


def write_items(records: list[dict], path: Path, printing: dict[str, str]) -> None:
    """The items file: the exam's heading, the print settings it was built with, and every
    question and part, with its text and solutions (omr/items.py)."""
    exam = next((r for r in records if r["kind"] == "exam"), {})
    data = {"course": exam.get("course", ""), "title": exam.get("title", ""), "short": exam.get("short", ""),
            "exam": exam.get("exam-id", ""), "print": printing,
            "items": [{k: r[k] for k in ("question", "part", "title", "text", "solutions", "areas", "sketches", "section")}
                      for r in records if r["kind"] == "item"]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
