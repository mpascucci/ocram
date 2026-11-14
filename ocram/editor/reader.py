"""Parsing the source into blocks (`parse`), writing it back (`write`), and the blocks of sections and page breaks."""

import re

from .args import indent, quote
from .cards import Element, Sub, group, write_group
from .question import QUESTION
from .scan import Block, EditorError, _code, _hash, _line_end, _markup


# -- blocks -------------------------------------------------------------------------------

SHOW = re.compile(r"[ \t]*#show:\s*exam\.with\(")
SHOW_LINE = re.compile(r"^[ \t]*#show:\s*exam\.with\(", re.M)
SECTION = re.compile(r"=(?!=)[ \t]")
START = re.compile(r"[ \t]*#question-block[(\[]|=(?!=)[ \t]")   # a line that starts a top-level block
COMMENT = re.compile(r"[ \t]*//")
PAGEBREAK = re.compile(r"[ \t]*#(?:pagebreak\(\)|if not solutions \{ *pagebreak\(\) *\})[ \t]*\n?$")
EXAM_ONLY = "#if not solutions { pagebreak() }\n"   # a page break of the proof-reading exam PDF only


def _line(text: str, i: int) -> int:
    return text.count("\n", 0, i) + 1


def _starts(text: str, i: int, j: int) -> list[int]:
    """The lines after the one at `i`, before `j`, that start a top-level block (START)."""
    out = []
    k = text.find("\n", i)
    while 0 <= k and k + 1 < j:
        if START.match(text, k + 1):
            out.append(k + 1)
        k = text.find("\n", k + 1)
    return out


def _next_start(text: str, i: int) -> int:
    starts = _starts(text, i, len(text))
    return starts[0] if starts else len(text)


def _problem(text: str, i: int, j: int) -> tuple[int, str] | None:
    """The scanner's first complaint about `text[i:j]` read alone: (its line in the file, the
    message with that line)."""
    part, k = text[i:j], 0
    try:
        while k < len(part):
            k = _line_end(part, k)
    except EditorError as e:
        line = _line(text, i + e.pos)
        return line, f"line {line}: {e.what}"
    return None


def _spread(text: str, i: int, j: int | None) -> list[Block]:
    """Something opened in the block at `i` closes only at `j` (never if None): raw blocks to
    there, cut where blocks would start, the first with the scanner's complaint, the others
    saying what holds them."""
    end = len(text) if j is None else j
    cuts = [i, *_starts(text, i, end), end]
    found = _problem(text, cuts[0], cuts[1])
    line, reason = found or (_line(text, i), f"line {_line(text, i)}: not closed before line {_line(text, cuts[1])}")
    closed = "never closed" if j is None else f"closed only at line {_line(text, j - 1)}"
    out = [Block("raw", text[cuts[0]:cuts[1]], reason)]
    out += [Block("raw", text[a:b], f"inside what line {line} leaves open ({closed}): fix line {line} first")
            for a, b in zip(cuts[1:-1], cuts[2:])]
    return out


def _question(text: str, i: int) -> tuple[Block, int]:
    """The `#question-block` call on the line at `i`, to the end of its line: a question block,
    or raw with the reason it isn't one; EditorError where the scanner fails."""
    at = text.index("#", i)
    k = _hash(text, at)
    j = _line_end(text, k)   # the rest of its line: blank, or a comment
    rest = text[k:j].strip()
    p = at + len("#question-block")
    if text[p] == "(":
        p = _code(text, p)
    reason = ""
    if p >= len(text) or text[p] != "[":
        reason = "#question-block(title: ...) needs its [...] block of sub-questions"
    elif _markup(text, p) != k:
        reason = "#question-block takes one [...] block, its sub-questions"
    elif rest and not rest.startswith("//"):
        reason = "text after the closing ']' of the #question-block: put it on a line of its own"
    return Block("raw" if reason else "question", text[i:j], reason), j


def parse(text: str) -> list[Block]:
    """The source as blocks (module docstring); raises EditorError for a problem before the end
    of the header."""
    blocks: list[Block] = []
    i, header_at = 0, None
    while i < len(text):
        end = text.find("\n", i)
        line = text[i:] if end < 0 else text[i:end + 1]
        try:
            if not line.strip():
                block, j = Block("glue", line), i + len(line)
            elif QUESTION.match(text, i):
                block, j = _question(text, i)
            elif header_at is None and not any(b.kind == "question" for b in blocks) and SHOW.match(text, i):
                j = _line_end(text, i)
                block = Block("header", text[i:j])
            elif SECTION.match(line):
                block, j = Block("section", line), i + len(line)
            elif PAGEBREAK.match(line):
                block, j = Block("pagebreak", line), i + len(line)
            else:
                j = _line_end(text, i)
                block = Block("raw", text[i:j])
        except EditorError as e:
            if header_at is None and SHOW_LINE.search(text, i):   # the header is not reached
                raise
            if e.local:
                j = _next_start(text, i)
                blocks.append(Block("raw", text[i:j], str(e)))
                i = j
                continue
            blocks += _spread(text, i, None)
            break
        inner = _starts(text, i, j) if block.kind not in ("glue", "section", "pagebreak") else []
        if inner:   # a bracket left open holds the blocks that follow
            if header_at is None and SHOW_LINE.search(text, i, j):
                raise EditorError(f"line {_line(text, i)}: not closed before line {_line(text, inner[0])}", i)
            blocks += _spread(text, i, j)
        else:
            if block.kind == "header":
                header_at = len(blocks)
            blocks.append(block)
        i = j
    if header_at is not None:   # what comes before the show rule is part of the header
        blocks[:header_at + 1] = [Block("header", "".join(b.text for b in blocks[:header_at + 1]))]
    return _free(_merge(_attach_comments(blocks)))


def _attach_comments(blocks: list[Block]) -> list[Block]:
    """Comment lines just above a question (no blank line between) go with it."""
    out: list[Block] = []
    for b in blocks:
        if b.kind == "question":
            lead = ""
            while out and out[-1].kind == "raw" and not out[-1].reason and COMMENT.match(out[-1].text) \
                    and out[-1].lines <= 1:
                lead = out.pop().text + lead
            b = Block("question", lead + b.text)
        out.append(b)
    return out


def _merge(blocks: list[Block]) -> list[Block]:
    """Consecutive raw lines (not broken ones) and blank lines as one block."""
    out: list[Block] = []
    for b in blocks:
        if out and b.kind == out[-1].kind and b.kind in ("raw", "glue") and not b.reason and not out[-1].reason:
            out[-1] = Block(b.kind, out[-1].text + b.text)
        else:
            out.append(b)
    return out


# the reason of a raw block holding a sub-question at the root (the editor's Wrap puts it in a question)
OUTSIDE = "a sub-question outside a #question-block: put it inside one"


def wrap(block: Block, title: str = "Question") -> Block:
    """A raw block with a sub-question at the root (OUTSIDE) wrapped in a #question-block: its
    lines, indented, as the question's body (free content around the sub-question included)."""
    return Block("question", f"#question-block(title: {quote(title)})[{indent(block.text)}]\n")


def _free(blocks: list[Block]) -> list[Block]:
    """Free content at the root (between sections, questions and page breaks: a section's text, a
    table, an image...): the Typst lines that aren't broken, with the blank lines between them, as
    one `free` block, its boxes those of a question's free content (`free_items`). One holding a
    sub-question stays raw, with the reason."""
    out: list[Block] = []
    k = 0
    while k < len(blocks):
        b = blocks[k]
        if b.kind != "raw" or b.reason:
            out.append(b)
            k += 1
            continue
        end = k + 1   # after the run's last raw line, the blank lines between kept inside
        j = k + 1
        while j < len(blocks) and (blocks[j].kind == "glue" or (blocks[j].kind == "raw" and not blocks[j].reason)):
            if blocks[j].kind == "raw":
                end = j + 1
            j += 1
        text = "".join(x.text for x in blocks[k:end])
        items = free_items(Block("free", text))
        if any(isinstance(it, Sub) for it in items):
            out.append(Block("raw", text, OUTSIDE))
        elif write_free(items, text) != text:   # not read back as written: a Typst card as before
            out.append(Block("raw", text))
        else:
            out.append(Block("free", text))
        k = end
    return out


def free_items(block: Block) -> list["Element | Sub"]:
    """A root `free` block's boxes, as in a question's body (`group`)."""
    return group({"body": block.text.rstrip("\n")})


def write_free(items: list["Element | Sub"], old: str = "\n") -> str:
    """A `free` block's text from its boxes, ending as `old` (its newlines after the last line)."""
    body = write_group(items)
    return body + "\n" * max(len(old) - len(old.rstrip("\n")), 1) if body else ""


def write(blocks: list[Block]) -> str:
    return "".join(b.text for b in blocks)


def section_title(block: Block) -> str:
    return block.text.strip()[1:].strip()


def section(title: str) -> Block:
    return Block("section", f"= {title.strip()}\n")


def set_section(block: Block, title: str) -> Block:
    return block if title.strip() == section_title(block) else section(title)


def pagebreak(solutions_too: bool = False) -> Block:
    """A page break of the proof-reading exam PDF, or of both PDFs."""
    return Block("pagebreak", "#pagebreak()\n" if solutions_too else EXAM_ONLY)


def solutions_too(block: Block) -> bool:
    """Whether a page break also breaks the solutions PDF."""
    return "if not solutions" not in block.text
