"""Build an exam with Typst (plan/7-markdown-typst.md): the proof-reading exam PDF with
its layout file and items file, or the solutions PDF.

The source, <name>.typ at the root of the working folder, imports the style
(build/omr.typ, copied from ocram/typst/omr.typ). The style records every box the
reading needs, every grading and the text of every question in a metadata labelled
<omr>; after compiling, build() reads them with typst.query and writes

    build/<name>.omr.csv      positions and grading (ocram/layout.py)
    build/<name>.items.json   heading, question texts and solutions (ocram/items.py)

The style checks the structure of the questions while compiling (Typst errors naming
the line); answer space past the bottom margin (a drawing too tall for what follows it)
is a warning.
"""

import csv
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
import typst

from . import printconfig
from .examfolder import (BUILD, EXAM_FILE, EXPORT, STYLE, STYLE_SOURCE, config, exam_file, items_file,
                         layout_file, save_config)
from .gui import settings
from .roster import DEFAULT_LABEL

PT_PER_MM = 72 / 25.4
COLUMNS = ["page", "question", "part", "kind", "label", "x", "y", "w", "h", "correct", "error_budget", "weight", "bonus"]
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


def exam_color(folder: Path) -> str:
    """The exam's main colour: exam_color in its exam.toml (one of settings.EXAM_COLORS), else the
    user settings' exam_color (the default of new exams: the last one chosen)."""
    color = config(folder).get("exam_color", "")
    return color if color in settings.EXAM_COLORS else settings.load()["exam_color"]


def identifier_label(folder: Path) -> str:
    """The label printed before the identifier line: id_label in the exam's exam.toml (chosen with the class
    list, or with the editor's ID / Email switch), else the user settings' id_label (the default of new exams)."""
    label = config(folder).get("id_label") or settings.load()["id_label"]
    return label if label else DEFAULT_LABEL


def inputs(folder: Path, solutions: bool) -> dict[str, str]:
    """sys.inputs of the style: the print settings, the label of the identifier line, the
    exam's main colour (exam_color: its exam.toml, else the user settings' default) with the dark one
    of its hue for text, the length of the gaps (user settings), and which PDF."""
    user = settings.load()
    accent = exam_color(folder)
    values = printconfig.typst_inputs(printconfig.load()) | {
        "id-label": identifier_label(folder), "accent": accent, "accent-dark": settings.dark_color(accent),
        "accent-light": "1" if settings.light_color(accent) else "0",
        "gap-char": str(user["gap_char"]), "gap-min": str(user["gap_min"]), "gap-round": str(user["gap_round"]), "gap-pad": str(user["gap_pad"]),
        "gap-height": str(user["gap_height"]), "gap-boxed": "1" if user["gap_boxed"] else "0",
        "code-in-title": "1" if user["code_in_title"] else "0",
        "separate-note": user["separate_note"].strip() or settings.DEFAULTS["separate_note"]}
    return values | ({"solutions": "1"} if solutions else {})


def build(source: Path, solutions: bool = False) -> Built:
    """Compile the proof-reading exam PDF (then write the layout and items files) or the
    solutions PDF, next to the source."""
    folder = source.parent
    pdf = solutions_pdf(source) if solutions else source.with_suffix(".pdf")
    args = dict(root=str(folder), sys_inputs=inputs(folder, solutions))
    # a source copied into a folder of its own (not initialized): OCRAM's style where it imports it;
    # an existing build/omr.typ is never replaced (the generation app's Update the style does it)
    style = folder / BUILD / STYLE
    added = not style.exists()
    if added:
        style.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(STYLE_SOURCE, style)
    try:
        _, warnings = typst.compile_with_warnings(str(source), output=str(pdf), **args)
        records = [] if solutions else json.loads(typst.query(str(source), "<omr>", field="value", **args))
    except typst.TypstError as e:
        # the diagnostic shows where: file, line and the source line with a pointer
        raise BuildError((getattr(e, "diagnostic", "") or str(e)).strip()) from None
    built = Built(pdf, [f"{BUILD}/{STYLE} was missing: OCRAM's style copied"] * added + [str(w.message) for w in warnings])
    if not solutions:
        check_text_blocks(records, pdf)
        built.warnings += check(records) + check_margin(records, pdf)
        built.total_weight = sum(r["weight"] for r in records if r["kind"] == "grading" and not r["bonus"])
        write_layout(records, pdf, layout_file(source))
        write_items(records, items_file(source), printconfig.typst_inputs(printconfig.load()),
                    settings.load()["gap_pad"])
        if not exam_file(folder).exists():   # a source copied into a folder of its own: exam.toml made here
            save_config(folder, {"source": source.name})
            built.warnings.append(f"{BUILD}/{EXAM_FILE} was missing: made from the source")
        if not config(folder).get("exam_color"):   # the colour it was built with: the exam's from now on
            save_config(folder, config(folder) | {"exam_color": exam_color(folder)})
        if not config(folder).get("id_label"):   # likewise the label it was built with (the scores' header too)
            save_config(folder, config(folder) | {"id_label": identifier_label(folder)})
    return built


def _item(r: dict) -> str:
    return f"{r['question']}{r['part']}"


def check(records: list[dict]) -> list[str]:
    """The style checks the structure as it builds (a Typst error naming the line: a
    sub-question outside a #question-block, a #blank outside #fill-gaps, a wrong number of
    blocks...); here, only that every item with answer space is graded (an error: the style
    records a grading with every sub-question)."""
    graded = {(r["question"], r["part"]) for r in records if r["kind"] == "grading"}
    missing = sorted({_item(r) for r in records if r["kind"] in ANSWER_KINDS and (r["question"], r["part"]) not in graded})
    if missing:
        raise BuildError(f"answer space without grading: {', '.join(m or '(no question)' for m in missing)}")
    return []


def check_text_blocks(records: list[dict], pdf: Path) -> None:
    """A #fill-gaps never splits across pages (it is graded on its whole text block): one
    taller than a page body runs past the bottom margin, a BuildError."""
    exam = next((r for r in records if r["kind"] == "exam"), {})
    if "margin-bottom" not in exam:
        return
    with pymupdf.open(pdf) as doc:
        body = doc[0].rect.height / PT_PER_MM - exam["margin-top"] - exam["margin-bottom"]
    tall = sorted({_item(r) for r in records if r["kind"] == "text-block" and r["h"] > body + 0.5})
    if tall:
        raise BuildError("; ".join(f"question {item}: a fill the gaps can't be longer than a page: "
                                   "split it into two sub-questions" for item in tall))


def check_margin(records: list[dict], pdf: Path) -> list[str]:
    """Warnings about answer space running past the bottom margin of its page: a drawing
    (#drawing) is at most one page high, but what follows it in its question is not counted."""
    exam = next((r for r in records if r["kind"] == "exam"), {})
    if "margin-bottom" not in exam:
        return []
    with pymupdf.open(pdf) as doc:
        bottom = doc[0].rect.height / PT_PER_MM - exam["margin-bottom"]
    over = sorted({_item(r) for r in records if r["kind"] in ANSWER_KINDS and r["y"] + r["h"] > bottom + 0.5})
    return [f"question {item}: answer space runs past the bottom margin of the page: make its drawing shorter"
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
            rows.append({"question": r["question"], "part": r["part"], "kind": "grading", "error_budget": r["error_budget"],
                         "weight": r["weight"], "bonus": int(r["bonus"])})
        elif "page" in r:
            rows.append({"page": r["page"], "question": r["question"], "part": r["part"], "kind": r["kind"],
                         "label": r["label"], "x": _mm(r["x"]), "y": _mm(r["y"]), "w": _mm(r["w"]),
                         "h": _mm(r["h"]), "correct": int(r["correct"]) if r["kind"] in ANSWER_KINDS else ""})
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, COLUMNS, restval="", lineterminator="\n")   # LF, as git stores it
        w.writeheader()
        w.writerows(rows)


def merged_items(records: list[dict]) -> list[dict]:
    """The items' texts, one per question and sub-question (a part): a question's only
    sub-question (recorded without its letter) joined to its question (its title and
    introduction, then the sub-question's text); the free content between sub-questions
    (item-extra) joined before the sub-question after it, or after the last one."""
    keys = ("question", "part", "title", "text", "solutions", "areas", "sketches", "section")
    out: dict[tuple, dict] = {}
    for r in (r for r in records if r["kind"] == "item"):
        item = {k: r[k] for k in keys}
        old = out.get((r["question"], r["part"]))
        if old is None:
            out[(r["question"], r["part"])] = item
            continue
        old["title"] = old["title"] or item["title"]
        old["text"] = "\n\n".join(t for t in (old["text"], item["text"]) if t)
        for k in ("solutions", "areas", "sketches"):
            old[k] = old[k] + item[k]
    for r in (r for r in records if r["kind"] == "item-extra"):
        item = out.get((r["question"], r["part"]))
        if item is not None:
            texts = (r["text"], item["text"]) if r["where"] == "before" else (item["text"], r["text"])
            item["text"] = "\n\n".join(t for t in texts if t)
    return list(out.values())


def write_items(records: list[dict], path: Path, printing: dict[str, str], gap_pad: float = 0.0) -> None:
    """The items file: the exam's heading, the print settings it was built with, and every
    question and part, with its text and solutions (ocram/items.py)."""
    exam = next((r for r in records if r["kind"] == "exam"), {})
    data = {"course": exam.get("course", ""), "title": exam.get("title", ""), "short": exam.get("short", ""),
            "exam": exam.get("exam-id", ""), "print": printing,
            "gap_pad_mm": gap_pad,   # the space around a gap when built: a gap's crop includes it
            "items": merged_items(records)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
