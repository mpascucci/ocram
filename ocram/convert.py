"""Converting an existing exam into the OCRAM syntax with a language model (plan/13-conversion.md):
the prompts (the instructions of prompts.toml with the syntax guide, basic or complete), the exam
read from a file for the local model, the model's answer cleaned (its Typst only, the comment
block of #fill-gaps removed) and checked by a trial build before it is appended to the source.

The local model is reached through Ollama like every other model call; a chat model (online or
not) is used by the user themselves, who copies the prompt and pastes the answer back.
"""

import ctypes
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import typst

from . import build, editor as E
from .ollama import Ollama
from .prompts import PROMPTS

PROMPT_VERSION = PROMPTS["conversion"]["version"]
GUIDE = Path(__file__).with_name("docs") / "writing-exams.md"
# the files the local model's tab reads (a chat reads the user's file itself)
TEXT_TYPES = (".txt", ".md", ".tex", ".typ")
FILE_TYPES = TEXT_TYPES + (".pdf", ".docx")
NUM_CTX = 16384   # tokens: the prompt (about 2,000 with the cheat sheet) and an exam, and the answer
CHECK_NAME = ".ocram-convert-check.typ"   # the trial build's source, next to the exam's (its #import), removed after
MAX_CHECKS = 12   # trial builds: one more after each question found broken


class ConvertError(ValueError):
    pass


# -- the prompts ---------------------------------------------------------------------------------

def _section(text: str, title: str, until: str) -> str:
    start = text.index(f"\n## {title}\n") + 1
    return text[start:text.index(f"\n## {until}\n", start)].strip() + "\n"


def guide(complete: bool) -> str:
    """The syntax guide for a model: the cheat sheet (the sub-question functions only, for small
    models), or the guide's sections from the cheat sheet to the page breaks (for large ones)."""
    text = GUIDE.read_text(encoding="utf-8")
    return _section(text, "Cheat sheet", "Building" if complete else "Skeleton")


def guide_file(complete: bool) -> tuple[str, str]:
    """The guide as a Markdown file to download: (name, text)."""
    kind = "complete" if complete else "basic"
    return ("ocram-syntax.md" if complete else "ocram-syntax-basic.md",
            f"# The OCRAM exam syntax ({kind})\n\nExams for the OCRAM exam tool are Typst documents; "
            f"their questions are written with the functions below.\n\n{guide(complete)}")


def prompt(complete: bool, exam: str | None = None, solutions: bool = False, file: bool = False) -> str:
    """The conversion prompt: the instructions, the guide, then the exam (None: given by the user
    in the chat, pasted or attached); `solutions`: the model writes the solutions the exam doesn't
    give (else they stay empty); `file`: a chat answers with a file to download (else in the chat)."""
    p = PROMPTS["conversion"]
    output = "output_local" if exam is not None else "output_file" if file else "output_chat"
    text = "\n".join(p[key].strip() for key in ("text", output, "model_solutions" if solutions else "exam_solutions",
                                                "complete" if complete else "basic"))
    text += "\n\nThe syntax guide:\n\n" + guide(complete)
    if exam is None:
        return text + "\nThe exam to convert is the one I give you (pasted or attached)."
    return text + "\nThe exam to convert:\n\n" + exam.strip() + "\n"


# -- the exam's text, for the local model ----------------------------------------------------------

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx_paragraph(p: ET.Element) -> str:
    parts = []
    for el in p.iter():
        if el.tag == W + "t":
            parts.append(el.text or "")
        elif el.tag == W + "tab":
            parts.append("\t")
        elif el.tag in (W + "br", W + "cr"):
            parts.append("\n")
    text = "".join(parts)
    listed = p.find(f"{W}pPr/{W}numPr") is not None
    return f"- {text}" if listed and text.strip() else text


def _docx(path: Path) -> str:
    """The text of a Word file: paragraphs, list items as `- `, table rows as cells joined by |
    (images and equations are lost)."""
    try:
        with zipfile.ZipFile(path) as z:
            root = ET.fromstring(z.read("word/document.xml"))
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        raise ConvertError(f"{path.name} is not a Word file that can be read: {e}") from None
    body = root.find(W + "body")
    lines = []
    for el in (body if body is not None else []):
        if el.tag == W + "p":
            lines.append(_docx_paragraph(el))
        elif el.tag == W + "tbl":
            for row in el.iter(W + "tr"):
                cells = [" ".join(_docx_paragraph(p) for p in tc.iter(W + "p")).strip() for tc in row.iter(W + "tc")]
                lines.append(" | ".join(cells))
    return "\n".join(lines)


def _pdf(path: Path) -> str:
    import fitz   # pymupdf
    try:
        with fitz.open(path) as doc:
            return "\n\n".join(page.get_text() for page in doc)
    except (fitz.FileDataError, RuntimeError) as e:
        raise ConvertError(f"{path.name} is not a PDF that can be read: {e}") from None


def read_exam(path: Path) -> str:
    """The text of an exam file: text, Markdown, LaTeX or Typst as it is, a PDF's text (pymupdf),
    a Word file's paragraphs (the standard library)."""
    suffix = path.suffix.lower()
    if suffix in TEXT_TYPES:
        text = path.read_text(encoding="utf-8", errors="replace")
    elif suffix == ".pdf":
        text = _pdf(path)
    elif suffix == ".docx":
        text = _docx(path)
    else:
        raise ConvertError(f"{path.name}: not a file that can be read here (" + ", ".join(FILE_TYPES)
                           + "); paste its text instead")
    if not text.strip():
        raise ConvertError(f"{path.name} has no text" + (" (a scanned PDF?)" if suffix == ".pdf" else ""))
    return text


# -- the local model --------------------------------------------------------------------------------

def ram_gb() -> float | None:
    """The computer's memory, in GB (None if it can't be read)."""
    try:
        if sys.platform == "win32":
            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                            ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                            ("total_page", ctypes.c_ulonglong), ("avail_page", ctypes.c_ulonglong),
                            ("total_virtual", ctypes.c_ulonglong), ("avail_virtual", ctypes.c_ulonglong),
                            ("avail_extended", ctypes.c_ulonglong)]
            s = Status()
            s.length = ctypes.sizeof(Status)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
            return s.total / 2 ** 30
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30
    except (AttributeError, ValueError, OSError):
        return None


def default_model() -> str:
    """The largest qwen3.5 the memory allows: 9b with 16 GB, else 4b (smaller ones get the syntax wrong)."""
    ram = ram_gb()
    return "qwen3.5:9b" if ram is not None and ram >= 15 else "qwen3.5:4b"   # 16 GB reads a little less


def convert(client: Ollama, model: str, exam: str) -> tuple[str, float]:
    """One call of the local model on the whole exam, with the basic prompt: (its answer, seconds)."""
    return client.chat(model, prompt(False, exam))


# -- the answer ------------------------------------------------------------------------------------

FENCE_LINE = re.compile(r"^[ \t]*```[\w-]*[ \t]*$", re.M)
FILL_GAPS = re.compile(r"#fill-gaps(?=[(\[])")


def strip_fill_gaps_comment(text: str) -> tuple[str, int]:
    """Every #fill-gaps without its second block (the comment: small models write the answers
    there again); returns the text and how many were removed. A call it can't follow is left."""
    out, i, removed = [], 0, 0
    for m in FILL_GAPS.finditer(text):
        if m.start() < i:
            continue
        try:
            j = m.end()
            if text[j] == "(":
                j = E._code(text, j)
            if j >= len(text) or text[j] != "[":
                continue
            j = E._markup(text, j)
            if j < len(text) and text[j] == "[":
                k = E._markup(text, j)
                out.append(text[i:j])
                i = k
                removed += 1
        except E.EditorError:
            continue
    return "".join(out) + text[i:], removed


def _unfenced(text: str) -> str:
    """A model's answer without the Markdown fence around its code."""
    fences = list(FENCE_LINE.finditer(text))
    first = text.find("#question-block")
    if len(fences) >= 2 and 0 <= fences[0].start() < first:   # opened before the first question: the
        text = text[fences[0].end():fences[-1].start()]          # answer's own fence, closed by the last
    return text.replace("\r\n", "\n").strip("\n") + "\n"


HEADER_DETAILS = ("course", "title", "short", "date")   # what the complete prompt asks of the exam's header


def answer_header(text: str) -> dict[str, str]:
    """The exam's details in the header of a model's answer (the complete prompt asks for it):
    course, title, short, date (an ISO date only), those written as plain non-empty strings; {}
    without a header."""
    try:
        blocks = E.parse(_unfenced(text))
    except E.EditorError:
        return {}
    header = next((b for b in blocks if b.kind == "header"), None)
    args = E.header_args(header.text) if header else None
    if not args:
        return {}
    found = {name: E.header_string(args.get(name)) for name in HEADER_DETAILS}
    out = {name: value.strip() for name, value in found.items() if value and value.strip()}
    if "date" in out and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", out["date"]):
        del out["date"]
    return out


def set_details(source_text: str, details: dict[str, str]) -> str:
    """The exam's header with these details (course, title, short, date) as plain strings; the rest
    of the header as it was."""
    for name in HEADER_DETAILS:
        if details.get(name):
            source_text = E.set_header_arg(source_text, name, E.quote(details[name]))
    return source_text


def answer_typst(text: str) -> str:
    """The questions of a model's answer: without a Markdown fence around it, an #import or exam
    header it added, or sentences before the first question and after the last one."""
    text = _unfenced(text)
    try:
        blocks = E.parse(text)
    except E.EditorError:   # a broken header: kept for the review to show
        return text
    blocks = [b for b in blocks if b.kind != "header"]
    for k, b in enumerate(blocks):   # an #import line the model added, at the start of free content
        if b.kind in ("raw", "free") and re.match(r"\s*#import\b", b.text):
            rest = re.sub(r"\A\s*#import\b[^\n]*\n?", "", b.text)
            blocks[k] = E.Block("glue", "") if not rest.strip() else E.Block(b.kind, rest, b.reason)

    def chatter(b: E.Block) -> bool:   # a sentence of the model, not code
        return b.kind == "glue" or (b.kind in ("raw", "free") and not b.reason
                                    and not b.text.lstrip().startswith(("#", "=", "//")))
    while blocks and chatter(blocks[0]):
        blocks.pop(0)
    while blocks and chatter(blocks[-1]):
        blocks.pop()
    return E.write(blocks).strip("\n") + "\n"


def discard_solutions(text: str) -> str:
    """Every #open-question and #drawing with an empty solution block (the local model writes
    solutions the exam doesn't give); #correct and the #blank answers stay (the build needs them).
    A question the editor can't take apart is left as it is."""
    try:
        blocks = E.parse(text)
    except E.EditorError:
        return text
    for k, b in enumerate(blocks):
        if b.kind != "question":
            continue
        try:
            items = E.group(E.fields(b))
        except (E.EditorError, ValueError):
            continue
        subs = [it for it in items if isinstance(it, E.Sub) and it.readable
                and it.func in ("open-question", "drawing") and len(it.blocks) > 1 and it.blocks[1].strip()]
        for sub in subs:
            sub.blocks[1] = ""
            sub.edited = True
        if subs:
            blocks[k] = E.set_fields(b, body=E.write_group(items))
    return E.write(blocks)


def clean(answer: str) -> str:
    """The answer as it is appended without a check: its Typst only (`answer_typst`), without the
    comment blocks of #fill-gaps."""
    return strip_fill_gaps_comment(answer_typst(answer))[0]


@dataclass
class Row:
    """One block of the converted text in the review."""
    kind: str        # question, section, free (free content at the root), raw (broken code), pagebreak
    title: str
    ok: bool = True
    reason: str = ""
    notes: list[str] = field(default_factory=list)


@dataclass
class Review:
    text: str               # the cleaned answer, to append
    rows: list[Row]
    error: str = ""         # a build error that isn't on one question (the exam itself, the style)
    header: dict[str, str] = field(default_factory=dict)   # the exam's details in the answer's header

    @property
    def ok(self) -> bool:
        return not self.error and all(r.ok for r in self.rows)


def _title(b: E.Block) -> str:
    if b.kind == "question":
        try:
            return E.fields(b)["title"] or "(no title)"
        except (E.EditorError, ValueError):
            pass
    first = b.text.strip().splitlines()[0] if b.text.strip() else ""
    return first[:60] + ("…" if len(first) > 60 else "")


def _trial(source: Path, text: str) -> str | None:
    """Build the exam with `text` appended (the proof-reading exam PDF, to a temporary file):
    None, or Typst's diagnostic."""
    folder = source.parent
    check = folder / CHECK_NAME
    check.write_text(text, encoding="utf-8")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            typst.compile(str(check), output=str(Path(tmp) / "check.pdf"), root=str(folder),
                          sys_inputs=build.inputs(folder, False))
        return None
    except typst.TypstError as e:
        return (getattr(e, "diagnostic", "") or str(e)).strip()
    finally:
        check.unlink(missing_ok=True)


def _error_line(message: str) -> int | None:
    m = re.search(re.escape(CHECK_NAME) + r":(\d+)", message)
    return int(m.group(1)) if m else None


def review(source: Path, answer: str, base: str | None = None) -> Review:
    """The model's answer cleaned and checked: one row per block, a question broken for the
    editor's parser (its reason) or for a trial build of the exam with the answer appended
    (Typst's error); a question with an error is left out and the build tried again, so that
    every broken question is found. `base`: the exam's text to append to (the editor's, with
    unsaved edits; else the source as saved). The exam source is not changed."""
    notes = {}
    cleaned = answer_typst(answer)
    try:
        blocks = E.parse(cleaned)
    except E.EditorError as e:
        return Review(cleaned, [], f"The answer can't be read: {e}")
    for k, b in enumerate(blocks):   # the comment blocks of #fill-gaps, question by question
        if b.kind == "question":
            stripped, n = strip_fill_gaps_comment(b.text)
            if n:
                blocks[k] = E.Block(b.kind, stripped, b.reason)
                notes[k] = [f"comment block of #fill-gaps removed ({n})" if n > 1 else
                            "comment block of #fill-gaps removed"]
    text = E.write(blocks)
    rows: dict[int, Row] = {}
    for k, b in enumerate(blocks):
        if b.kind == "glue":
            continue
        kind = b.kind if b.kind in ("question", "section", "pagebreak", "free") else "raw"
        rows[k] = Row(kind, _title(b), not b.reason, b.reason, notes.get(k, []))
    if not any(r.kind == "question" for r in rows.values()) and all(r.ok for r in rows.values()):
        return Review(text, list(rows.values()), "No question in the answer", answer_header(answer))
    base = (source.read_text(encoding="utf-8") if base is None else base).rstrip("\n") + "\n\n"
    offset = base.count("\n")
    error = ""
    left = [k for k in rows if rows[k].ok]
    for _ in range(MAX_CHECKS):
        # the answer without the questions found broken; each kept block's first line in it
        kept = [k for k in range(len(blocks)) if k in left or blocks[k].kind == "glue"]
        starts, line = {}, offset + 1
        for k in kept:
            starts[k] = line
            line += blocks[k].lines
        message = _trial(source, base + "".join(blocks[k].text for k in kept))
        if message is None:
            break
        line = _error_line(message)
        if line is None or line <= offset:   # in the style, or in the exam before the answer
            error = ("The exam doesn't build without the answer either: fix it first.\n" if line else
                     "The build failed outside the converted questions.\n") + message
            break
        k = next((k for k in reversed(kept) if starts[k] <= line), None)
        if k is None or k not in left:
            error = message
            break
        # Typst's first line, with the line counted in the text of the review (the answer from line 1)
        at = line - starts[k] + 1 + sum(blocks[j].lines for j in range(k))
        first = message.splitlines()[0].removeprefix("error:").strip().removeprefix("panicked with:").strip()
        rows[k].ok, rows[k].reason = False, f"line {at}: {first}"
        left.remove(k)
    else:
        error = "Too many broken questions: the others are not checked."
    return Review(text, list(rows.values()), error, answer_header(answer))


def append(source_text: str, text: str) -> str:
    """The source with the converted text after its last block (a blank line between)."""
    return source_text.rstrip("\n") + "\n\n" + text.strip("\n") + "\n"
