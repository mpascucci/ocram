"""Realistic filled-in sheets for demos: fake students write their names, email and
answers in handwriting-style fonts, and answer the multiple choice.

Writing is added to the exam copies PDF pages (vector text in a pen colour) before they
are rendered and "scanned" by synth.py. Answers are the reference solutions from
the exam source with small mistakes, so transcriptions can be compared.
"""

import json
import random
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from ocram.items import parse_items
from ocram.layout import Box, Layout
from ocram.roster import Student

PT = 72 / 25.4  # points per mm
GAP_H = 8.0     # an answer area this low is a gap (7.5 mm): its answer written on its line
PEN = [(0.08, 0.12, 0.45), (0.05, 0.05, 0.08), (0.15, 0.15, 0.2)]  # blue, black, grey-black
FONT_FILES = ["Inkfree.ttf", "segoepr.ttf", "segoesc.ttf", "LHANDW.TTF", "BRADHITC.TTF", "comic.ttf",
              "Bradley Hand Bold.ttf", "Comic Sans MS.ttf", "Chalkduster.ttf"]   # Windows, then macOS
FONT_DIRS = [Path("C:/Windows/Fonts"), Path("/System/Library/Fonts/Supplemental")]
FIRST = ["Ana", "Bob", "Chiara", "Dario", "Elena", "Federico", "Giulia", "Hassan", "Irene", "Jacopo",
         "Kenji", "Laura", "Marco", "Nadia", "Omar", "Paola", "Riccardo", "Sofia", "Tommaso", "Valeria",
         "Amira", "Bruno", "Carla", "Diego", "Emma", "Luca", "Mei"]
LAST = ["Lopez", "Marino", "De Santis", "Rossi", "Bianchi", "Conti", "Ferrari", "Haddad", "Esposito",
        "Romano", "Tanaka", "Gallo", "Greco", "Ricci", "Khan", "Bruno", "Colombo", "Moretti", "Fontana",
        "D'Angelo", "Barbieri", "Costa", "Mancini", "Lombardi", "Silva", "Novak", "Pellegrini"]


@dataclass
class FakeStudent:
    first_name: str
    last_name: str
    email: str


def fake_roster(n: int, rng: random.Random) -> list[FakeStudent]:
    """n students; the second one is a visiting student with another email domain."""
    pairs = list(zip(rng.sample(FIRST, n), rng.sample(LAST, n)))
    students = []
    for i, (first, last) in enumerate(pairs):
        user = f"{first}.{last}".lower().replace(" ", "").replace("'", "") + "26"
        domain = "uni-example.de" if i == 1 else "example.edu"
        students.append(FakeStudent(first, last, f"{user}@{domain}"))
    return students


def as_students(students: list[FakeStudent]) -> list[Student]:
    """The class list as the apps keep it (identifier: the email address)."""
    return [Student(s.first_name, s.last_name, s.email, i + 2) for i, s in enumerate(students)]


def _font_paths() -> list[Path]:
    fonts = [d / f for d in FONT_DIRS for f in FONT_FILES]
    return [f for f in fonts if f.exists()]


def typo(text: str, rng: random.Random, p: float = 0.3) -> str:
    """With probability p, drop, double or swap one character."""
    if len(text) < 4 or rng.random() > p:
        return text
    i = rng.randrange(1, len(text) - 2)
    kind = rng.choice(("drop", "double", "swap"))
    if kind == "drop":
        return text[:i] + text[i + 1:]
    if kind == "double":
        return text[:i] + text[i] + text[i:]
    return text[:i] + text[i + 1] + text[i] + text[i + 2:]


class Writer:
    """Writes in one handwriting font and pen colour on the pages of one copy."""

    def __init__(self, doc: pymupdf.Document, first_page: int, n_pages: int, rng: random.Random):
        self.doc, self.first, self.rng = doc, first_page, rng
        self.font = rng.choice(_font_paths())
        self.color = rng.choice(PEN)
        for i in range(n_pages):
            doc[first_page + i].insert_font(fontname="hw", fontfile=str(self.font))

    def page(self, n: int) -> pymupdf.Page:
        return self.doc[self.first + n - 1]

    def text(self, page: int, x: float, y: float, text: str, size: float) -> None:
        """Text with its baseline at (x, y) mm."""
        jitter = lambda: self.rng.uniform(-0.3, 0.3)
        self.page(page).insert_text(((x + jitter()) * PT, (y + jitter()) * PT), text, fontname="hw",
                                    fontsize=size, color=self.color)

    def box_text(self, box: Box, text: str) -> None:
        """Fit text (several lines) in an answer area, as large as reads naturally."""
        page = self.page(box.page)
        rect = pymupdf.Rect(box.x * PT, (box.y + 0.5) * PT, (box.x + box.w) * PT, (box.y + box.h) * PT)
        # shrink to fit, but not below a size people write at: then spill below the
        # area, as students do
        for size, extra in ((12, 0), (11, 0), (10, 0), (9, 0), (9, 6), (9, 12), (8, 20)):
            shape = page.new_shape()
            if shape.insert_textbox(rect + (0, 0, 0, extra * PT), text, fontname="hw", fontfile=str(self.font),
                                    fontsize=size, color=self.color,
                                    lineheight=1.5 if "\n" in text else 1.2) >= 0:
                shape.commit()
                return

    def fill_bubble(self, box: Box) -> None:
        cx, cy = box.center()
        self.page(box.page).draw_circle((cx * PT, cy * PT), 1.6 * PT, color=self.color, fill=self.color)

    def cross_bubble(self, box: Box) -> None:
        cx, cy = box.center()
        page = self.page(box.page)
        for s in (1, -1):
            page.draw_line(((cx - 3.5) * PT, (cy - s * 3.5) * PT), ((cx + 3.5) * PT, (cy + s * 3.5) * PT),
                           color=self.color, width=1.4)


def fill_copy(doc: pymupdf.Document, layout: Layout, copy: int, student: FakeStudent,
              solutions: dict[tuple[str, str], list[str]], rng: random.Random, printed: bool = False) -> dict:
    """Write one student's sheet; returns what was written (for checking results).
    `printed`: the name is already printed on the copy, so the student doesn't write it."""
    w = Writer(doc, (copy - 1) * layout.n_pages, layout.n_pages, rng)
    truth: dict = {"copy": copy, "identifier": student.email, "font": w.font.name, "printed": printed, "answers": {}}
    if not printed:
        write_name(w, layout, student, rng)
    fill_answers(w, layout, solutions, rng, truth)
    return truth


def write_name(w: Writer, layout: Layout, student: FakeStudent, rng: random.Random) -> None:
    """Identification: one capital per box, the email address on the identifier line."""
    for kind, name in (("firstname", student.first_name), ("lastname", student.last_name)):
        boxes = sorted(layout.boxes_on(1, kind), key=lambda b: int(b.label))
        for box, ch in zip(boxes, name.upper()):
            if ch != " ":
                w.text(1, box.x + 0.7, box.y + box.h - 1.3, ch, 13)
    (line,) = layout.boxes_on(1, "identifier")
    email = student.email.upper() if rng.random() < 0.6 else student.email
    w.text(1, line.x + 3, line.y + line.h - 2.5, email, 13)


def fill_answers(w: Writer, layout: Layout, solutions: dict[tuple[str, str], list[str]],
                 rng: random.Random, truth: dict) -> None:
    # multiple choice: mostly right, sometimes wrong, one change of mind per sheet
    groups: dict[tuple[str, str], list[Box]] = {}
    for b in layout.boxes:
        if b.kind in ("choice", "multichoice"):
            groups.setdefault((b.question, b.part), []).append(b)
    changed = False
    for key, boxes in groups.items():
        if boxes[0].kind == "choice":
            right = rng.random() < 0.7
            pick = next(b for b in boxes if b.correct) if right else rng.choice([b for b in boxes if not b.correct])
            if not changed and rng.random() < 0.5:
                first = rng.choice([b for b in boxes if b is not pick])
                w.fill_bubble(first)
                w.cross_bubble(first)
                changed = True
            w.fill_bubble(pick)
            chosen = [pick.label]
        else:
            chosen = [b.label for b in boxes if b.correct != (rng.random() < 0.15)]
            for b in boxes:
                if b.label in chosen:
                    w.fill_bubble(b)
        truth["answers"][f"{key[0]}{key[1]}"] = chosen

    # open answers: the solution with small mistakes; a few left blank
    for (q, p), texts in solutions.items():
        areas = [b for b in layout.boxes if b.kind == "answer-area" and (b.question, b.part) == (q, p)
                 and b.label != "separate"]   # answered on a separate sheet: nothing is written on the page
        if rng.random() < 0.1:
            continue
        lines = texts if len(texts) == len(areas) else ["\n".join(texts)] + [""] * (len(areas) - 1)
        for area, text in zip(areas, lines):
            if text and area.h < GAP_H and "\n" not in text:   # a gap: on its line
                w.text(area.page, area.x + 1.5, area.y + area.h - 2.2, typo(text, rng), 12)
            elif text:
                w.box_text(area, "\n".join(typo(t, rng) for t in text.split("\n")))


def area_solutions(layout: Layout, source: Path) -> dict[tuple[str, str], list[str]]:
    """Text to write in the answer areas of each item: one solution per area when the items
    file has one for each (the gaps of a fill the gaps, inline areas), else the whole solution
    in the first area (code without its backticks)."""
    items = parse_items(source)
    out: dict[tuple[str, str], list[str]] = {}
    for g in layout.grading:
        item = items.get((g.question, g.part))
        if not item:
            continue
        areas = sum(1 for b in layout.boxes if b.kind == "answer-area" and (b.question, b.part) == (g.question, g.part))
        if areas > 1 and len(item.areas) == areas and all(s for _, s in item.areas):
            out[(g.question, g.part)] = [s.replace("`", "") for _, s in item.areas]
            continue
        if not item.solution or item.solution.startswith("Correct:"):
            continue
        sol = item.solution.replace("```\n", "").replace("\n```", "").replace("`", "")
        lines = sol.split("\n")
        out[(g.question, g.part)] = lines if areas > 1 and len(lines) == areas else [sol]
    return out


def demo_students(copies: int, seed: int = 1, extra_students: int = 2) -> list[FakeStudent]:
    """The fake class: copy c is written by student c - 1; the last `extra_students` have
    no sheet."""
    if copies + extra_students > len(FIRST):
        raise ValueError(f"at most {len(FIRST) - extra_students} copies for the demo")
    return fake_roster(copies + extra_students, random.Random(seed))


def demo_class_list(students: list[FakeStudent], seed: int = 1) -> list[Student]:
    """The class list, in an order unrelated to the copies."""
    shuffled = students[:]
    random.Random(seed).shuffle(shuffled)
    return as_students(shuffled)


def fill_print_pdf(layout: Layout, print_pdf: Path, source: Path, students: list[FakeStudent], copies: int,
                   out_dir: Path, seed: int = 1, named: int = 0) -> Path:
    """Fill every copy of the exam copies PDF (copies 1..named have the name printed, so their
    students don't write it); write filled.pdf and truth.json (who wrote which copy, and
    their multiple-choice answers)."""
    rng = random.Random(seed)
    solutions = area_solutions(layout, source)
    doc = pymupdf.open(print_pdf)
    truth = [fill_copy(doc, layout, c, students[c - 1], solutions, rng, printed=c <= named)
             for c in range(1, copies + 1)]
    filled = out_dir / "filled.pdf"
    doc.save(filled, garbage=3, deflate=True)
    (out_dir / "truth.json").write_text(json.dumps(truth, indent=1), encoding="utf-8")
    return filled
