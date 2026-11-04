"""The exam's Typst source as blocks, for the exam editor (plan/11-editor.md, plan/12-typst-syntax.md).

`parse(text)` splits the source into blocks, in file order, and `write(blocks)` joins them
again: `write(parse(text)) == text` for every file, broken ones included. Blocks:

- `header`: everything up to the end of the `#show: exam.with(...)` line (not edited here);
- `section`: a level-1 heading line `= ...`;
- `question`: a well-formed top-level `#question-block(args)[body]` ending its line, with the
  `//` comment lines just above it;
- `pagebreak`: a line `#if not solutions { pagebreak() }` (the proof-reading exam PDF only) or
  `#pagebreak()` (both PDFs);
- `free`: free content at the root, between the other blocks (a section's text, a table, an
  image...): the lines that aren't broken, the blank lines between them included; its boxes as a
  question's free content (`free_items`, `write_free`);
- `raw`: any other Typst code, kept byte for byte; `reason` says why a broken one isn't a card;
- `glue`: blank lines between them.

The scanner follows Typst's delimiters (strings and comments in code; escapes, comments, raw
text and math in markup; brackets) to find where a top-level call or line ends. A block starts
only at a line that begins one (`#question-block`, a section heading: `START`). What the scanner
can't follow becomes raw blocks with their reason: a stray closing bracket or a string not
closed on its line, up to the next start of a block; a bracket that closes only later, or never,
every block up to where it closes (a raw block each, in order), since Typst reads them as inside
it. Only a problem before the end of the header raises `EditorError` (the Source view shows it).

A question's body is a list of items (`group`): its sub-questions (`Sub`: `#multiple-choice`,
`#fill-gaps`, `#open-question`, `#drawing`, their arguments and blocks) and the runs of free
content before, between and after them (`Element`: Text if only light markup, else Typst).
"""

import csv
import io
import re
import textwrap
from dataclasses import dataclass, replace
from pathlib import Path

INDENT = "  "   # of a question's body, as in the template


class EditorError(ValueError):
    """Where the scanner can't follow the source: `pos` (an index), `what` (the message without
    the line); `local` if it doesn't spread (a stray closing bracket, a string not closed on its
    line), else something opened at `pos` never closes."""

    def __init__(self, message: str, pos: int = 0, what: str = "", local: bool = False):
        super().__init__(message)
        self.pos, self.what, self.local = pos, what or message, local


@dataclass(frozen=True)
class Block:
    kind: str   # header, section, question, pagebreak, raw, glue
    text: str
    reason: str = ""   # a raw block the cards can't show: why

    @property
    def lines(self) -> int:
        return self.text.count("\n")


# -- the scanner --------------------------------------------------------------------------

IDENT = re.compile(r"[A-Za-z_][\w-]*")
KEYWORDS = {"let", "set", "show", "if", "for", "while", "import", "include", "return", "context"}


def _fail(text: str, i: int, what: str, local: bool = False) -> EditorError:
    return EditorError(f"line {text.count(chr(10), 0, i) + 1}: {what}", i, what, local)


def _string(text: str, i: int) -> int:
    """`text[i]` is `"`: the index after the closing quote."""
    j = i + 1
    while j < len(text):
        if text[j] == "\\":
            j += 2
        elif text[j] == '"':
            return j + 1
        elif text[j] == "\n":
            break
        else:
            j += 1
    raise _fail(text, i, "a string is not closed", local=True)


def _comment(text: str, i: int) -> int | None:
    """A comment at `i` (`//` to the end of the line, `/* */`): the index after it, else None."""
    if text.startswith("//", i):
        end = text.find("\n", i)
        return len(text) if end < 0 else end
    if text.startswith("/*", i):
        end = text.find("*/", i + 2)
        if end < 0:
            raise _fail(text, i, "a /* comment is not closed")
        return end + 2
    return None


def _raw(text: str, i: int) -> int:
    """`text[i]` is a backtick: the index after the raw text (inline, or a ``` block)."""
    n = len(text) - i - len(text[i:].lstrip("`"))
    if n == 2:            # `` is empty raw text
        return i + 2
    fence = "`" * n
    end = text.find(fence, i + n)
    if end < 0:
        raise _fail(text, i, "raw text (backticks) is not closed")
    return end + n


def _math(text: str, i: int) -> int:
    """`text[i]` is `$`: the index after the closing `$`."""
    j = i + 1
    while j < len(text):
        if text[j] == "\\":
            j += 2
        elif text[j] == '"':
            j = _string(text, j)
        elif text[j] == "$":
            return j + 1
        else:
            j += 1
    raise _fail(text, i, "math ($) is not closed")


CLOSE = {"(": ")", "[": "]", "{": "}"}


def _code(text: str, i: int) -> int:
    """`text[i]` is `(` or `{` in code: the index after its closing bracket."""
    close = CLOSE[text[i]]
    j = i + 1
    while j < len(text):
        c = text[j]
        if c == close:
            return j + 1
        end = _comment(text, j)
        if end is not None:
            j = end
        elif c == '"':
            j = _string(text, j)
        elif c in "({":
            j = _code(text, j)
        elif c == "[":
            j = _markup(text, j)
        elif c == "$":
            j = _math(text, j)
        elif c in ")]}":
            raise _fail(text, j, f"unexpected {c!r}", local=True)
        else:
            j += 1
    raise _fail(text, i, f"{text[i]!r} is not closed")


def _markup(text: str, i: int) -> int:
    """`text[i]` is `[`: the index after the matching `]` of the content block."""
    j = i + 1
    while j < len(text):
        if text[j] == "]":
            return j + 1
        j = _markup_unit(text, j)
    raise _fail(text, i, "'[' is not closed")


def _markup_unit(text: str, j: int) -> int:
    """One unit of markup at `j` (an escape, a comment, raw text, math, an embedded expression,
    a nested content block, else one character): the index after it. A `]` is the caller's."""
    c = text[j]
    if c == "\\":
        return j + 2
    if c == "/" and not (j > 0 and text[j - 1] == ":"):   # not the // of a link (https://)
        end = _comment(text, j)
        if end is not None:
            return end
    if c == "`":
        return _raw(text, j)
    if c == "$":
        return _math(text, j)
    if c == "#":
        return _hash(text, j)
    if c == "[":
        return _markup(text, j)
    return j + 1


def _hash(text: str, i: int) -> int:
    """`text[i]` is `#` in markup: the index after the expression it embeds."""
    j = i + 1
    if j >= len(text):
        return j
    c = text[j]
    if c in "({":
        return _code(text, j)
    if c == "[":
        return _markup(text, j)
    if c == '"':
        return _string(text, j)
    m = IDENT.match(text, j)
    if not m:
        return j
    if m.group() in KEYWORDS:   # a statement: code to the end of its line (blocks may span lines)
        k = m.end()
        while k < len(text) and text[k] != "\n":
            end = _comment(text, k)
            if end is not None:
                k = end
            elif text[k] == '"':
                k = _string(text, k)
            elif text[k] in "({":
                k = _code(text, k)
            elif text[k] == "[":
                k = _markup(text, k)
            elif text[k] == "$":
                k = _math(text, k)
            else:
                k += 1
        return k
    k = m.end()
    while k < len(text):   # calls, content blocks and fields: f(..)[..].g(..)
        if text[k] == "(":
            k = _code(text, k)
        elif text[k] == "[":
            k = _markup(text, k)
        elif text[k] == "." and IDENT.match(text, k + 1):
            k = IDENT.match(text, k + 1).end()
        else:
            break
    return k


def _line_end(text: str, i: int) -> int:
    """From `i`, markup units to the end of the line (a unit may span lines): the index after
    the newline, or the end of the text."""
    j = i
    while j < len(text) and text[j] != "\n":
        if text[j] == "]":
            raise _fail(text, j, "unexpected ']'", local=True)
        j = _markup_unit(text, j)
    return min(j + 1, len(text))


# -- blocks -------------------------------------------------------------------------------

QUESTION = re.compile(r"[ \t]*#question-block(?=[(\[])")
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


# -- questions ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Question:
    """A question block taken apart: `comment` (the lines above), `indent`, the `args` between
    the parentheses (None without them), the `body` between the brackets, and what follows
    (`tail`: the newline, maybe after a comment)."""
    comment: str
    indent: str
    args: str | None
    body: str
    tail: str

    def text(self) -> str:
        args = "" if self.args is None else f"({self.args})"
        return f"{self.comment}{self.indent}#question-block{args}[{self.body}]{self.tail}"


def question(block: Block) -> Question:
    text = block.text
    i = 0
    while not QUESTION.match(text, i):   # after its comment lines
        i = text.index("\n", i) + 1
    at = text.index("#", i)
    k = at + len("#question-block")
    args = None
    if text[k] == "(":
        close = _code(text, k)
        args, k = text[k + 1:close - 1], close
    end = _markup(text, k)
    return Question(text[:i], text[i:at], args, text[k + 1:end - 1], text[end:])


def split_args(args: str) -> list[str]:
    """The arguments of a call, stripped, split at the commas outside brackets and strings."""
    parts, depth, start, j = [], 0, 0, 0
    while j < len(args):
        c = args[j]
        end = _comment(args, j)
        if end is not None:
            j = end
            continue
        if c == '"':
            j = _string(args, j)
            continue
        if c in "([{":
            j = _code(args, j) if c != "[" else _markup(args, j)
            continue
        if c == "," and depth == 0:
            parts.append(args[start:j].strip())
            start = j + 1
        j += 1
    if args[start:].strip():
        parts.append(args[start:].strip())
    return parts


def header_fields(text: str) -> dict[str, str]:
    """The exam's details, the string arguments of `#show: exam.with(...)` ({"course": ...,
    "course-code": ...}); {} if the source has none or can't be read."""
    m = re.search(r"^#show:\s*exam\.with\(", text, re.M)
    if not m:
        return {}
    try:
        close = _code(text, m.end() - 1)
    except EditorError:
        return {}
    out = {}
    for a in split_args(text[m.end():close - 1]):
        a = "\n".join(line for line in a.splitlines() if not line.strip().startswith("//")).strip()
        kv = _named(a)
        string = re.fullmatch(r'("(?:[^"\\]|\\.)*")\s*(?://.*)?', kv[1].strip(), re.S) if kv else None
        if string:   # a comment after it left out
            out[kv[0]] = _unquote(string.group(1))
    return out


# -- the header's arguments, for the header card's fields -------------------------------------

HEADER_STRINGS = ("course", "title", "short", "date", "code-language", "course-code", "term-code", "exam-code")
HEADER_ARGS = HEADER_STRINGS + ("instructions",)   # the fields' order
HEADER_CODES = ("course-code", "term-code", "exam-code")
CODE = re.compile(r"[A-Z0-9]+")


@dataclass(frozen=True)
class HeaderArg:
    """A named argument of `exam.with(...)`: its value as written, and where (`start`: its name,
    `value`..`end`: its value, in the header's text)."""
    name: str
    written: str
    start: int
    value: int
    end: int


def _header_call(text: str) -> tuple[int, int] | None:
    """Where the arguments of `#show: exam.with(...)` are: after its `(`, at its `)`."""
    m = re.search(r"^[ \t]*#show:\s*exam\.with\(", text, re.M)
    if not m:
        return None
    try:
        return m.end(), _code(text, m.end() - 1) - 1
    except EditorError:
        return None


def header_args(text: str) -> dict[str, HeaderArg] | None:
    """The named arguments of the header's `exam.with(...)` with their places (the comments
    around them left out); None if the header has none or can't be read."""
    call = _header_call(text)
    if call is None:
        return None
    start, close = call
    out, j, arg, last = {}, start, None, None

    def done() -> None:
        if arg is not None and last is not None:
            m = re.match(r"([A-Za-z_][\w-]*)\s*:\s*", text[arg:last])
            if m:
                out[m.group(1)] = HeaderArg(m.group(1), text[arg + m.end():last], arg, arg + m.end(), last)
    while j < close:
        c = text[j]
        end = _comment(text, j)
        if end is not None:
            j = end
            continue
        if c == ",":
            done()
            arg = last = None
            j += 1
            continue
        if c.isspace():
            j += 1
            continue
        if arg is None:
            arg = j
        if c == '"':
            j = _string(text, j)
        elif c in "([{":
            j = _code(text, j) if c != "[" else _markup(text, j)
        else:
            j += 1
        last = j
    done()
    return out


def header_string(arg: HeaderArg | None) -> str | None:
    """A plain string argument's text ("" when absent); None if it is more (Typst)."""
    if arg is None:
        return ""
    return _unquote(arg.written) if re.fullmatch(r'"(?:[^"\\]|\\.)*"', arg.written, re.S) else None


def set_header_arg(text: str, name: str, value: str | None) -> str:
    """The header with the argument `name` of `exam.with(...)` set to `value` (Typst, as written;
    None removes it, with its line and that line's comment if it has a line of its own): only that value changes, the rest
    byte for byte. A new argument goes after the one before it in HEADER_ARGS (else first)."""
    args = header_args(text)
    if args is None:
        raise ValueError("the header has no exam.with(...) the fields can read")
    old = args.get(name)
    if old is not None and value is not None:
        return text[:old.value] + value + text[old.end:]
    if old is not None:   # removed: with its comma, and its line if it is alone on it
        a, b = old.start, old.end
        m = re.match(r"[ \t]*,", text[b:])
        if m:
            b += m.end()
        line_start = text.rfind("\n", 0, a) + 1
        m = re.match(r"[ \t]*(//[^\n]*)?\n", text[b:])
        if not text[line_start:a].strip() and m:   # its line goes, with its comment
            a, b = line_start, b + m.end()
        elif not m:   # on one line with others: the space after the comma goes too
            b += len(text[b:]) - len(text[b:].lstrip(" \t"))
        return text[:a] + text[b:]
    if value is None:
        return text
    start, close = _header_call(text)
    multi = "\n" in text[start:close]
    order = HEADER_ARGS.index(name) if name in HEADER_ARGS else len(HEADER_ARGS)
    before = [a for a in args.values() if a.name in HEADER_ARGS[:order]]
    if before:   # after the nearest argument before it in the fields' order
        prev = max(before, key=lambda a: HEADER_ARGS.index(a.name))
        p = prev.end
        if not multi:
            return text[:p] + f", {name}: {value}" + text[p:]
        m = re.match(r"[ \t]*,", text[p:])
        if m:
            p += m.end()
        else:   # the last argument without its comma
            text, p, close = text[:p] + "," + text[p:], p + 1, close + 1
        eol = text.find("\n", p)
        if eol < 0 or eol > close:   # `)` on the same line
            return text[:p] + f" {name}: {value}" + text[p:]
        indent = re.match(r"[ \t]*", text[text.rfind("\n", 0, prev.start) + 1:]).group(0)
        return text[:eol] + f"\n{indent}{name}: {value}," + text[eol:]
    if args:   # before the first one
        first = min(args.values(), key=lambda a: a.start)
        if multi:
            indent = re.match(r"[ \t]*", text[text.rfind("\n", 0, first.start) + 1:]).group(0)
            return text[:first.start] + f"{name}: {value},\n{indent}" + text[first.start:]
        return text[:first.start] + f"{name}: {value}, " + text[first.start:]
    return text[:start] + f"{name}: {value}" + text[start:]


@dataclass
class Instructions:
    """The instructions box as the header card shows it: `kind` "default" (auto), "none", "extra"
    (the default rules and `rules`, one per line: default-instructions[...][...]) or "own"
    (`text`, light markup: [...])."""
    kind: str = "default"
    text: str = ""


def instructions_form(arg: HeaderArg | None) -> Instructions | None:
    """The instructions argument as the card's choice; None if it is more (Typst)."""
    if arg is None or arg.written == "auto":
        return Instructions()
    w = arg.written
    if w == "none":
        return Instructions("none")
    if w.startswith("["):
        text = _content(w)
        return Instructions("own", text) if text is not None else None
    if w.startswith("default-instructions["):
        rules, i = [], len("default-instructions")
        while i < len(w):
            if w[i] != "[":
                return None
            try:
                end = _markup(w, i)
            except EditorError:
                return None
            rule = unescape(w[i + 1:end - 1].strip())
            if rule is None or "\n" in rule:
                return None
            rules.append(rule)
            i = end
        return Instructions("extra", "\n".join(rules))
    return None


def instructions_text(ins: Instructions) -> str:
    """The Typst of the instructions argument; extra rules without any: auto."""
    rules = [r.strip() for r in ins.text.splitlines() if r.strip()]
    if ins.kind == "none":
        return "none"
    if ins.kind == "own":
        return f"[{escape(ins.text.strip())}]"
    if ins.kind == "extra" and rules:
        return "default-instructions" + "".join(f"[{escape(r)}]" for r in rules)
    return "auto"


def _named(arg: str) -> tuple[str, str] | None:
    m = re.fullmatch(r"([A-Za-z_][\w-]*)\s*:\s*(.*)", arg, re.S)
    return (m.group(1), m.group(2)) if m else None


def _named_args(args: list[str]) -> dict[str, str]:
    """The named arguments of a call, {name: value as written}."""
    return {kv[0]: kv[1].strip() for kv in map(_named, args) if kv}


def _set_arg(args: list[str], name: str, value: str | None) -> list[str]:
    """The arguments with `name` set to `value` (None removes it), in its place or at the end."""
    out = list(args)
    at = next((i for i, a in enumerate(out) if (_named(a) or ("",))[0] == name), None)
    if value is None:
        if at is not None:
            del out[at]
    elif at is None:
        out.append(f"{name}: {value}")
    else:
        out[at] = f"{name}: {value}"
    return out


def _unquote(s: str) -> str | None:
    if len(s) >= 2 and s[0] == s[-1] == '"':
        return re.sub(r"\\(.)", r"\1", s[1:-1])
    return None


def quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def fields(block: Block) -> dict:
    """title (None if not given as a plain string), skip (as written, or None) and the body
    without its indentation."""
    q = question(block)
    named = _named_args(split_args(q.args or ""))
    return {"title": _unquote(named["title"]) if "title" in named else None, "skip": named.get("skip"),
            "body": dedent(q.body)}


def kind(block: Block) -> str:
    """What a question card says it is: its only sub-question's type, the number of its
    sub-questions (skipped ones not counted), or none."""
    subs = [s for s in group(fields(block)) if isinstance(s, Sub) and not s.skipped]
    if not subs:
        return "No sub-question"
    return subs[0].label() if len(subs) == 1 else f"Group of {len(subs)}"


def skipped(block: Block) -> bool:
    """A question left out of the PDFs (`skip: true`)."""
    return block.kind == "question" and fields(block)["skip"] == "true"


def dedent(body: str) -> str:
    """The body as shown in the editor: without the newlines around it and its indentation."""
    return textwrap.dedent(body.strip("\n")).rstrip()


def indent(body: str) -> str:
    """The body as written in the source: on its own lines, indented."""
    body = body.strip("\n").rstrip()
    return "\n" + textwrap.indent(body, INDENT) + "\n" if body else "\n"


def set_fields(block: Block, **changes) -> Block:
    """The question with its title, skip (None removes it) or body changed; the arguments not
    changed are kept as written, and an unchanged body byte for byte."""
    q = question(block)
    old = fields(block)
    if all(old.get(k) == v for k, v in changes.items()):
        return block
    written = split_args(q.args or "")
    args = written
    for f in ("title", "skip"):
        if f in changes and changes[f] != old[f]:
            value = changes[f]
            args = _set_arg(args, f, quote(value) if f == "title" and value is not None else value)
    new_args = q.args if args == written else (", ".join(args) if args or q.args is not None else None)
    body = q.body if "body" not in changes or changes["body"] == old["body"] else indent(changes["body"])
    return Block("question", replace(q, args=new_args, body=body).text())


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


def without_comment(block: Block) -> Block:
    """The question without the comment lines above it (inserted from the template)."""
    q = question(block)
    return Block("question", replace(q, comment="").text())


def blank(block: Block) -> Block:
    """A new question of the kind of `block` (a template's): its title and its first sub-question's
    arguments (points, lines, height...) kept, the texts, the options' texts (which stay correct or
    not) and the solutions emptied (a fill-gaps one needs a gap before it can be saved)."""
    first = next((it for it in group(fields(block)) if isinstance(it, Sub)), None)
    if first is None:
        return without_comment(block)
    options = options_form(first.blocks[1]) if first.func == "multiple-choice" and len(first.blocks) > 1 else None
    if first.func == "multiple-choice":
        blocks = ["", options_text([("", right) for _, right in options or [("", False), ("", True)]])]
    elif first.func == "fill-gaps":
        blocks = [""]
    else:
        blocks = ["", ""]
    sub = replace(first, blocks=blocks, before=0, edited=True)
    return set_fields(without_comment(block), body=write_group([sub]))


# -- operations on the list of blocks ---------------------------------------------------------

def _ends(block: Block) -> Block:
    return block if block.text.endswith("\n") else replace(block, text=block.text + "\n")


def remove(blocks: list[Block], i: int) -> list[Block]:
    """Without block `i` and the blank lines after it (before it, if it is the last)."""
    out = list(blocks)
    del out[i]
    if i < len(out) and out[i].kind == "glue":
        del out[i]
    elif i == len(out) and i > 0 and out[i - 1].kind == "glue":
        del out[i - 1]
    return out


def insert(blocks: list[Block], i: int, block: Block) -> list[Block]:
    """`block` inserted before block `i` (at the end if `i` is the length), with a blank line
    between it and its neighbours."""
    out = list(blocks)
    if 0 < i and not out[i - 1].text.endswith("\n"):
        out[i - 1] = _ends(out[i - 1])
    new = [_ends(block)]
    if i < len(out) and out[i].kind != "glue":
        new.append(Block("glue", "\n"))
    if i > 0 and out[i - 1].kind != "glue":
        new.insert(0, Block("glue", "\n"))
    out[i:i] = new
    return _merge(out)


def merge_target(blocks: list[Block], i: int, step: int) -> int | None:
    """The question question `i` merges with: the next block above (-1) or below (+1), blank lines
    not counted, if it is a question; else None (a section, a page break, free content between)."""
    others = [k for k, b in enumerate(blocks) if b.kind not in ("glue", "header") and k != i]
    near = [k for k in others if k < i][-1:] if step < 0 else [k for k in others if k > i][:1]
    return near[0] if near and blocks[near[0]].kind == "question" else None


def merge(blocks: list[Block], i: int, step: int) -> list[Block]:
    """Question `i` merged with the one above (-1) or below (+1) (merge_target): one question, the
    upper one's title and arguments, its items then the lower one's; unchanged without a target."""
    j = merge_target(blocks, i, step)
    if j is None:
        return list(blocks)
    upper, lower = sorted((i, j))
    items = group(fields(blocks[upper])) + group(fields(blocks[lower]))
    merged = set_fields(blocks[upper], body=write_group(items))
    out = remove(blocks, lower)
    at = next(k for k, b in enumerate(out) if b is blocks[upper])
    out[at] = merged
    return out


def move(blocks: list[Block], i: int, step: int) -> list[Block]:
    """Block `i` moved past `step` other blocks (blank lines don't count): -1 up, +1 down.
    Unchanged at the top (after the header) or the bottom."""
    others = [k for k, b in enumerate(blocks) if b.kind not in ("glue", "header") and k != i]
    before = [k for k in others if k < i]
    after = [k for k in others if k > i]
    if step < 0 and before:
        target = before[-1]
    elif step > 0 and after:
        target = after[0]
    else:
        return list(blocks)
    block = blocks[i]
    out = remove(blocks, i)
    target_block = blocks[target]
    at = next(k for k, b in enumerate(out) if b is target_block)
    return insert(out, at if step < 0 else at + 1, block)


def move_to(blocks: list[Block], i: int, j: int) -> list[Block]:
    """Block `i` dropped on block `j` (drag and drop): before it when moving up, after it when
    moving down. Unchanged on itself, a blank line or the header."""
    if i == j or blocks[j].kind in ("glue", "header") or blocks[i].kind in ("glue", "header"):
        return list(blocks)
    block, target = blocks[i], blocks[j]
    out = remove(blocks, i)
    at = next(k for k, b in enumerate(out) if b is target)
    return insert(out, at + 1 if i < j else at, block)


def line_of(blocks: list[Block], line: int) -> int | None:
    """The index of the block holding `line` (1-based) of the written text."""
    first = 1
    for k, b in enumerate(blocks):
        if first <= line < first + max(b.lines, 1):
            return k
        first += b.lines
    return None


# -- light markup: the fields of the forms --------------------------------------------------
# The fields hold light markup: `code`, $math$, *bold*, _italic_ and lists stay markup (a
# backslash before $ * _ ` writes the character); everything else is escaped when written, so
# that a field can't break the build. A block not written the form's way stays Typst text.

KEPT_ESCAPES = "$*_`"   # the user's own: \$ is a dollar sign
ESCAPED = "\\#[]<@"
HEADING = re.compile(r"={2,}[ \t]")   # == Section, === Subsection at a line's start: kept (a single = is the exam's sections)


def _verbatim(s: str, i: int) -> int | None:
    """Raw text or math at `i`, closed: the index after it, else None."""
    try:
        return _raw(s, i) if s[i] == "`" else _math(s, i)
    except EditorError:
        return None


def _line_start(s: str, i: int) -> bool:
    return not s[s.rfind("\n", 0, i) + 1:i].strip()


def _structural(line: str) -> bool:
    """A line that is a list item, a heading or the edge of a code or math block: no line break beside it."""
    return re.match(r"([-+] |={2,}[ \t]|```|\$ )", line.lstrip()) is not None


def _break_after(s: str, i: int) -> bool:
    """The newline at `i` of a field is a line break (Typst's backslash at the end of the line): between
    two lines of text, not beside a blank line, the end of the text, a list item, a heading or a block."""
    cur = s[s.rfind("\n", 0, i) + 1:i]
    j = s.find("\n", i + 1)
    nxt = s[i + 1:len(s) if j < 0 else j]
    return bool(cur.strip() and nxt.strip()) and not _structural(cur) and not _structural(nxt)


def escape(s: str, keep: str = "", breaks: bool = False) -> str:
    """A field's text as Typst markup (`unescape(escape(s)) == s`); `keep`: characters left as
    they are; `breaks`: a newline between two lines of text is a line break (a backslash at the
    end of the line), else Typst reads it as a space."""
    out, i = [], 0
    while i < len(s):
        c, after = s[i], s[i + 1:i + 2]
        if c == "\n" and breaks and _break_after(s, i):
            out.append("\\\n")
            i += 1
            continue
        end = _verbatim(s, i) if c in "`$" else None
        if end is not None:
            out.append(s[i:end])
            i = end
            continue
        if c == "\\" and after and after in KEPT_ESCAPES:
            out.append(s[i:i + 2])
            i += 2
            continue
        if (c in ESCAPED and c not in keep) or c in "`$" or (_line_start(s, i) and ((c == "=" and not HEADING.match(s, i))
                                                                       or (c == "/" and after == " "))) \
                or (c == "/" and after in ("/", "*") and not (i > 0 and s[i - 1] == ":")):   # a link's // kept
            out.append("\\" + c)
        else:
            out.append(c)
        i += 1
    return "".join(out)


def unescape(m: str, brackets: bool = False, breaks: bool = False) -> str | None:
    """Typst markup as a field's text; None if it holds more than light markup (code, content
    brackets, labels, references, comments, headings); `brackets`: balanced brackets kept as
    text (a gap's answer, `#blank[[20, 30]]`); `breaks`: a line break (a backslash at the end of
    a line) is a newline of the text (see `escape`)."""
    out, i = [], 0
    while i < len(m):
        c, after = m[i], m[i + 1:i + 2]
        if brackets and c == "[":
            try:
                end = _markup(m, i)
            except EditorError:
                return None
            inner = unescape(m[i + 1:end - 1], True, breaks)
            if inner is None:
                return None
            out.append(f"[{inner}]")
            i = end
            continue
        end = _verbatim(m, i) if c in "`$" else None
        if end is not None:
            out.append(m[i:end])
            i = end
            continue
        if c == "\\":
            if after and after in KEPT_ESCAPES:
                out.append(m[i:i + 2])
            elif breaks and after == "\n":
                out.append("\n")
            elif after and not after.isalnum() and not after.isspace() \
                    and not (_line_start(m, i) and after in "-+"):   # not an escaped list marker
                out.append(after)
            else:   # a line break, a unicode escape
                return None
            i += 2
            continue
        if breaks and c == "\n" and _break_after(m, i):   # a wrapped line of the source: Typst reads a space
            out.append(" ")
            i += 1
            continue
        if c in "#[]" or (c == "@" and re.match(r"@\w", m[i:])) or re.match(r"<[\w\-:.]+>", m[i:]) \
                or (c == "/" and after in ("/", "*") and not (i > 0 and m[i - 1] == ":")) \
                or (_line_start(m, i) and ((c == "=" and not HEADING.match(m, i)) or (c == "/" and after == " "))):
            return None
        out.append(c)
        i += 1
    return "".join(out)


def _content(arg: str) -> str | None:
    """`[...]` as a field's text, else None."""
    if not (arg.startswith("[") and arg.endswith("]")) or _markup(arg, 0) != len(arg):
        return None
    return unescape(arg[1:-1].strip())


GAP = "\ue000"   # a gap's place while the text around it is escaped or unescaped


GAP_OPEN, GAP_CLOSE = "<<", ">>"   # a gap in the card's field, and in code blocks by default (the style's)


def gaps_text(body: str) -> str | None:
    """A fill-gaps text as the card's field: light markup, each `#blank[answer]` written
    `<<answer>>` (light markup inside); code blocks as written (their gaps the style's); None if
    it holds more (a `#blank` with arguments, code, a literal `<<`...)."""
    rest, gaps, i = [], [], 0
    while i < len(body):
        c = body[i]
        end = _verbatim(body, i) if c in "`$" else None
        if end is not None or c == "\\":
            end = end or i + 2
            rest.append(body[i:end])
            i = end
            continue
        if body.startswith("#blank[", i):
            try:
                end = _markup(body, i + 6)
            except EditorError:
                return None
            gap = unescape(body[i + 7:end - 1].strip(), brackets=True)
            try:   # `<<...>>` must read back as this gap (an answer holding `>>` wouldn't)
                if gap is None or split_gaps(f"{GAP_OPEN}{gap}{GAP_CLOSE}") != (GAP, [gap]):
                    return None
            except ValueError:
                return None
            gaps.append(gap)
            rest.append(GAP)
            i = end
            continue
        if c == GAP:
            return None
        rest.append(c)
        i += 1
    text = unescape("".join(rest), breaks=True)
    try:   # a `<<` of the text itself would read as a gap
        if text is None or split_gaps(text)[1]:
            return None
    except ValueError:
        return None
    for gap in gaps:
        text = text.replace(GAP, f"{GAP_OPEN}{gap}{GAP_CLOSE}", 1)
    return text


def gap_spans(text: str) -> tuple[list[tuple[int, int]], list[tuple[int, int]], int | None]:
    """Where the gaps of the card's field are: each `<<...>>` (start, end; it closes at the first
    `>>`), the raw text and math (start, end: they hold no such gap), and where a `<<` never
    closed starts (None if none)."""
    gaps, verbatim, i = [], [], 0
    while i < len(text):
        end = _verbatim(text, i) if text[i] in "`$" else None
        if end is not None:
            verbatim.append((i, end))
            i = end
            continue
        if not text.startswith(GAP_OPEN, i):
            i += 1
            continue
        j = text.find(GAP_CLOSE, i + len(GAP_OPEN))
        if j < 0:
            return gaps, verbatim, i
        gaps.append((i, j + len(GAP_CLOSE)))
        i = j + len(GAP_CLOSE)
    return gaps, verbatim, None


def delimiters(sub: "Sub") -> tuple[str, str]:
    """The pair that marks a gap in the code blocks of a fill-gaps (`gap-delimiters:`, written
    as two plain strings), else the default."""
    m = re.fullmatch(r'\(\s*"([^"\\]+)"\s*,\s*"([^"\\]+)"\s*\)', (sub.arg("gap-delimiters") or "").strip())
    return (m[1], m[2]) if m else (GAP_OPEN, GAP_CLOSE)


def code_gap_spans(text: str, pair: tuple[str, str] = (GAP_OPEN, GAP_CLOSE)) -> tuple[list[tuple[int, int]], int | None]:
    """The gaps in the code blocks (```) of the field, as the style reads them: on one line,
    `pair[0]` up to the next `pair[1]` (start, end); where one never closed on its line starts."""
    spans, (_, verbatim, _) = [], gap_spans(text)
    opening, closing = pair
    for a, b in verbatim:
        if not text.startswith("```", a):
            continue
        i = text.find("\n", a, b) + 1 or b   # the code starts after the ```lang line
        while (i := text.find(opening, i, b)) >= 0:
            line_end = text.find("\n", i, b)
            line_end = b - 3 if line_end < 0 else line_end
            j = text.find(closing, i + len(opening), line_end)
            if j < 0:
                return spans, i
            spans.append((i, j + len(closing)))
            i = j + len(closing)
    return spans, None


def split_gaps(text: str) -> tuple[str, list[str]]:
    """The card's field as its text with a GAP mark per gap, and the gaps' answers (`gap_spans`).
    Raises ValueError when a `<<` is never closed."""
    spans, _, unclosed = gap_spans(text)
    if unclosed is not None:
        where = f" (line {text.count(chr(10), 0, unclosed) + 1})" if "\n" in text else ""
        raise ValueError(f"has a gap not closed: '{GAP_OPEN}' without '{GAP_CLOSE}'" + where)
    rest, gaps, i = [], [], 0
    for a, b in spans:
        rest.append(text[i:a] + GAP)
        gaps.append(text[a + len(GAP_OPEN):b - len(GAP_CLOSE)].strip())
        i = b
    rest.append(text[i:])
    return "".join(rest), gaps


def code_gaps(text: str, pair: tuple[str, str] = (GAP_OPEN, GAP_CLOSE)) -> list[str]:
    """The answers of the gaps in the code blocks. Raises ValueError when one isn't closed on
    its line."""
    spans, unclosed = code_gap_spans(text, pair)
    if unclosed is not None:
        raise ValueError(f"has a gap in the code not closed on its line: '{pair[0]}' without '{pair[1]}' "
                         f"(line {text.count(chr(10), 0, unclosed) + 1})")
    return [text[a + len(pair[0]):b - len(pair[1])].strip() for a, b in spans]


def all_gaps(text: str, pair: tuple[str, str] = (GAP_OPEN, GAP_CLOSE)) -> list[str]:
    """Every gap's answer, in the text and in the code (ValueError: one not closed)."""
    return split_gaps(text)[1] + code_gaps(text, pair)


def gap_marks(text: str, pair: tuple[str, str] = (GAP_OPEN, GAP_CLOSE)) -> list[tuple[int, int, str]]:
    """The colours of the card's field: (start, end, class) for each gap's delimiters and answer
    (in the text and in code blocks), the raw text and math, and a gap never closed (to the end
    of its line)."""
    spans, verbatim, unclosed = gap_spans(text)
    code, code_unclosed = code_gap_spans(text, pair)
    marks = [(a, b, ("raw-block" if text.startswith("```", a) else "raw") if text[a] == "`" else "math")
             for a, b in verbatim]
    for (a, b), (o, c) in [(g, (len(GAP_OPEN), len(GAP_CLOSE))) for g in spans] + [(g, tuple(map(len, pair))) for g in code]:
        marks += [(a, a + o, "gap-bracket"), (b - c, b, "gap-bracket")]
        if b - c > a + o:
            marks.append((a + o, b - c, "gap-answer"))
    for start in (unclosed, code_unclosed):
        if start is not None:
            line_end = text.find("\n", start)
            marks.append((start, len(text) if line_end < 0 else line_end, "gap-error"))
    return sorted(marks)


def markup_marks(text: str) -> list[tuple[int, int, str]]:
    """The look of a free-text field (the card's CodeMirror): (start, end, class) for *bold* and
    _italic_ (their marks `dim`, the words bold or italic), the `== Section` lines (`sec`: bold), raw
    text and math (as typed, coloured). Like Typst: a mark inside a word is text, an emphasis never
    closed or crossing a blank line shows nothing."""
    marks: list[tuple[int, int, str]] = []
    first = {"*": None, "_": None}
    names = {"*": "bold", "_": "italic"}
    verbatim: list[tuple[int, int]] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c in "`$":
            end = _verbatim(text, i)
            if end is not None:
                verbatim.append((i, end))
                marks.append((i, end, ("raw-block" if text.startswith("```", i) else "raw") if c == "`" else "math"))
                i = end
                continue
        if c in "*_" and not (text[i - 1:i].isalnum() and text[i + 1:i + 2].isalnum()):
            if first[c] is None:
                first[c] = i
            else:
                marks += [(first[c], i + 1, names[c]), (first[c], first[c] + 1, "dim"), (i, i + 1, "dim")]
                first[c] = None
        elif c == "\n" and re.match(r"\n[ \t]*\n", text[i:]):
            first = dict.fromkeys(first)
        i += 1
    for m in re.finditer(r"^(={2,})[ \t].*$", text, re.M):
        if not any(a <= m.start() < b for a, b in verbatim):
            marks += [(m.start(), m.end(), "sec"), (m.start(), m.end(1), "dim")]
    return sorted(marks)


def gaps_body(text: str) -> str:
    """The fill-gaps text written from the card's field (`gaps_text` reads it back): the text
    escaped, each `<<answer>>` a `#blank[answer]` (code blocks as written). Raises ValueError (`split_gaps`)."""
    rest, gaps = split_gaps(text.replace(GAP, ""))
    out = escape(rest.strip(), breaks=True)
    for gap in gaps:
        out = out.replace(GAP, f"#blank[{_escape_gap(gap)}]", 1)
    return out


def _escape_gap(gap: str) -> str:
    """A gap's answer as markup: its brackets left as they are when they balance (`[20, 30]`)."""
    kept = escape(gap, keep="[]")
    try:
        if _markup(f"[{kept}]", 0) == len(kept) + 2 and unescape(kept, brackets=True) == gap:
            return kept
    except EditorError:
        pass
    return escape(gap)


# -- sub-questions and free content (plan/12-typst-syntax.md) -------------------------------

TYPES = {"multiple-choice": "Multiple choice", "fill-gaps": "Fill the gaps", "open-question": "Open question",
         "drawing": "Drawing"}
POINTS = ("error-budget", "weight", "bonus", "skip")
OWN_ARGS = {"multiple-choice": ("columns", "size"), "fill-gaps": ("gap-delimiters",),
            "open-question": ("lines", "ruled", "pages", "grid", "separate-sheet"),
            "drawing": ("height", "pages", "grid", "separate-sheet")}
# the arguments of the answer space, refused with separate-sheet: true (cleared when it is ticked)
SPACE_ARGS = {"open-question": ("lines", "ruled", "pages", "grid"), "drawing": ("height", "pages", "grid")}
BLOCKS = {"multiple-choice": (2, 3), "fill-gaps": (1, 2), "open-question": (2, 2), "drawing": (2, 2)}
SUB_LINE = re.compile(r"([ \t]*)#(multiple-choice|fill-gaps|open-question|drawing)(?=[(\[])")
FREE = {"text": "Text", "typst": "Typst", "table": "Table", "image": "Image", "listing": "Code", "space": "Space"}
# the + menu's sub-questions: (function, arguments, blocks)
SUB_TYPES = {"choice": "Multiple choice", "fill-gaps": "Fill the gaps", "open-question": "Open question",
             "drawing": "Drawing"}
NEW_SUBS = {"choice": ("multiple-choice", [], ["", "-\n- #correct[]"]),
            "fill-gaps": ("fill-gaps", [], ["This is a #blank[small] gap.\n+ A gap at the end of a list item: #blank[line]"]),
            "open-question": ("open-question", [], ["", ""]),
            "drawing": ("drawing", ["height: 6cm"], ["", ""])}


@dataclass
class Element:
    """A run of free content in a question (text, a table, code, a page break...): `text` as
    written (without the body's indentation), the blank lines before it; kind `text` if it is
    only light markup (edited as a field), else `typst`."""
    kind: str
    text: str
    before: int = 0
    after: int = 0   # the blank lines between it and a BOX_DELIMITER after it
    skipped: bool = False   # a box left out (any kind): written as SKIPPED_BOX, then its lines commented
    cut: bool = True   # skipped: a BOX_DELIMITER after it before the next box (as read; new ones have it)
    edited: bool = False   # typed in the editor: written without trailing spaces (else as read)

    def write(self) -> str:
        text = strip_trailing(self.text) if self.edited else self.text
        if not self.skipped:
            return text
        return "\n".join([SKIPPED_BOX] + [f"// {line}" if line else "//" for line in text.split("\n")])


# the line the editor writes between two boxes of free content (nothing else between them), so
# that they read back as two boxes; a comment for Typst
BOX_DELIMITER = "// --- (box delimiter, added by editor) ---"
# the line before a skipped box (Text, table or Typst), its lines commented out after it ("// ", "//" if empty)
SKIPPED_BOX = BOX_DELIMITER + " (skipped)"


def strip_trailing(text: str) -> str:
    """Without the spaces at the end of its lines and the blank lines at its end (an edited field)."""
    return "\n".join(line.rstrip() for line in text.split("\n")).rstrip("\n")


def _uncomment(line: str) -> str:
    return line[3:] if line.startswith("// ") else line[2:]


@dataclass
class Sub:
    """A sub-question: its function (TYPES), its arguments as written, its blocks' content
    (without their indentation), its source as written (`text`, kept until it is edited), the
    blank lines before it and its indentation (`lead`); `readable` if the forms can show it (the
    arguments its function takes, its number of blocks)."""
    func: str
    args: list[str]
    blocks: list[str]
    text: str = ""
    before: int = 0
    lead: str = ""
    readable: bool = True
    edited: bool = False
    gaps_error: str = ""   # the fill-gaps card's field can't be written (a `<<` not closed)

    @property
    def multi(self) -> bool:
        """A multiple choice with several correct options (mark all that apply: square boxes)."""
        return self.func == "multiple-choice" and len(self.blocks) > 1 and _corrects(self.blocks[1]) >= 2

    def arg(self, name: str) -> str | None:
        return _named_args(self.args).get(name)

    def set_arg(self, name: str, value: str | None) -> None:
        self.args = _set_arg(self.args, name, value)
        self.edited = True

    @property
    def skipped(self) -> bool:
        return self.arg("skip") == "true"

    def label(self) -> str:
        if self.func == "multiple-choice" and self.multi:
            return "Mark all that apply"
        if self.func == "open-question" and self.arg("pages"):
            return "Essay"
        return TYPES[self.func]

    def write(self) -> str:
        """Its source: as written until edited, else from its arguments and blocks."""
        if not self.edited:
            return self.text
        args = f"({', '.join(self.args)})" if self.args else ""
        out = f"#{self.func}{args}" + "".join(_wrap(strip_trailing(b), self.func == "multiple-choice" and i == 1)
                                              for i, b in enumerate(self.blocks))
        return self.lead + out.replace("\n", "\n" + self.lead) if self.lead else out


def _wrap(content: str, lines: bool = False) -> str:
    """A block's content in brackets: on lines of its own, indented, if it has several (or `lines`)."""
    content = content.strip("\n").rstrip()
    return "[" + indent(content) + "]" if "\n" in content or (lines and content) else f"[{content}]"


def _unindent(block: str) -> str:
    """A block's content as edited: without the newlines around it and the indentation of its
    lines (of the lines after the first when the text starts right after the bracket)."""
    s = block.strip("\n")
    first, nl, rest = s.partition("\n")
    if nl and block[:1] != "\n" and first.strip() and not first[:1].isspace():
        return (first + "\n" + textwrap.dedent(rest)).rstrip()
    return dedent(block)


def _corrects(options: str) -> int:
    return len(re.findall(r"#correct\[", options))


def _sub(text: str, lead: str, func: str, before: int) -> Sub:
    """The sub-question written `text` (a whole call: `#func(args)[...]...`)."""
    k = len(lead) + 1 + len(func)
    args = ""
    if text[k] == "(":
        close = _code(text, k)
        args, k = text[k + 1:close - 1], close
    blocks = []
    while k < len(text) and text[k] == "[":
        end = _markup(text, k)
        blocks.append(text[k + 1:end - 1])
        k = end
    split = split_args(args)
    lo, hi = BLOCKS[func]
    readable = k == len(text) and lo <= len(blocks) <= hi \
        and all((_named(a) or ("",))[0] in POINTS + OWN_ARGS[func] for a in split)
    blocks = [_unindent(b) for b in blocks]
    return Sub(func, split, blocks, text, before, lead, readable)


def free_kind(text: str) -> str:
    """A run of free content's box: text (light markup only), table or image (as their cards write
    them), else typst."""
    if unescape(text, breaks=True) is not None:
        return "text"
    return "table" if table_form(text) else "image" if image_form(text) else "listing" if listing_form(text) \
        else "space" if space_form(text) is not None else "typst"


def group(f: dict) -> list[Element | Sub]:
    """A question's body (`fields`) as its items, in order (`write_group(group(f)) == f["body"]`):
    a line starting with a type function whose call ends its line is a sub-question; the lines
    between them (blank lines inside included) a run of free content, cut into boxes at the
    BOX_DELIMITER lines that stand between two of them (elsewhere such a line is free content);
    a SKIPPED_BOX line and the comment lines after it a skipped box (its kind as unskipped)."""
    body = f["body"]
    out: list[Element | Sub] = []
    n, i, before = len(body), 0, 0
    run: tuple[int, int] | None = None   # free content being gathered: its start, the blank lines before it

    def close(end: int, delimited: bool = False) -> None:
        nonlocal run, before
        if run is None:
            return
        chunk = body[run[0]:end]
        text = chunk.rstrip("\n")
        blank = max(chunk[len(text):].count("\n") - 1, 0)
        out.append(Element(free_kind(text), text, run[1], blank if delimited else 0))
        before, run = (0 if delimited else blank), None

    def free_after(j: int) -> bool:
        """The next line that isn't blank, from `j`, is free content (not a sub-question)."""
        while j < n:
            e = body.find("\n", j)
            e = n if e < 0 else e
            if body[j:e].strip():
                m = SUB_LINE.match(body, j)
                if not m:
                    return True
                end = _hash(body, m.end(1))
                after = body.find("\n", end)
                return bool(body[end:n if after < 0 else after].strip())   # not a sub-question line
            j = e + 1
        return False

    while i < n:
        eol = body.find("\n", i)
        eol = n if eol < 0 else eol
        if not body[i:eol].strip():
            if run is None:
                before += 1
            i = eol + 1
            continue
        line = body[i:eol].strip()
        if line == SKIPPED_BOX:   # a skipped box: the comment lines after it
            close(i)
            j, lines = eol + 1, []
            while j < n:
                e = body.find("\n", j)
                e = n if e < 0 else e
                own = body[j:e]
                if not own.startswith("//") or own.strip() in (BOX_DELIMITER, SKIPPED_BOX):
                    break
                lines.append(_uncomment(own))
                j = e + 1
            text = "\n".join(lines)
            out.append(Element(free_kind(text), text, before, skipped=True, cut=False))
            before, i = 0, j
            continue
        if run is None and line == BOX_DELIMITER and before == 0 and out \
                and isinstance(out[-1], Element) and out[-1].skipped and free_after(eol + 1):
            out[-1].cut, i = True, eol + 1   # the delimiter after a skipped box
            continue
        if run is not None and line == BOX_DELIMITER and free_after(eol + 1):
            close(i, delimited=True)
            i = eol + 1
            continue
        m = SUB_LINE.match(body, i)
        if m:
            end = _hash(body, m.end(1))
            after = body.find("\n", end)
            after = n if after < 0 else after
            if not body[end:after].strip():   # the call ends its line
                close(i)
                out.append(_sub(body[i:end], m.group(1), m.group(2), before))
                before = 0
                i = after + 1
                continue
        if run is None:
            run, before = (i, before), 0
        i = _line_end(body, i)
    close(n)
    return out


def write_group(items: list[Element | Sub]) -> str:
    """A question's body from its items; an empty Text (just added) writes nothing; between two
    boxes of free content, a BOX_DELIMITER line (none before a skipped box: its own line cuts)."""
    kept = [it for it in items if it.write()]
    lines = []
    for j, it in enumerate(kept):
        lines.append("\n" * it.before + it.write())
        nxt = kept[j + 1] if j + 1 < len(kept) else None
        if isinstance(it, Element) and isinstance(nxt, Element) and not nxt.skipped and \
                (not it.skipped or it.cut or (nxt.before == 0 and nxt.write().startswith("//"))):
            lines.append("\n" * it.after + BOX_DELIMITER)
    return "\n".join(lines)


def new_sub(kind: str, error_budget: str = "", weight: str = "") -> Sub:
    """A new sub-question of that kind (SUB_TYPES): empty texts, its answer space; its points the
    style's defaults, or `error_budget` and `weight` written (the editor's settings, as numbers)."""
    func, args, blocks = NEW_SUBS[kind]
    args = list(args)
    if error_budget:
        args = [f"error-budget: {error_budget}"] + args
    if weight:
        args = _set_arg(args, "weight", weight)
        args.insert(1 if error_budget else 0, args.pop())
    sub = Sub(func, args, list(blocks), edited=True)
    sub.text = sub.write()
    return sub


def _cells(s: str) -> list[str] | None:
    """`[a], [b], [c]` as the cells' markup; None if it isn't only that."""
    cells, i = [], 0
    while True:
        if s[i:i + 1] != "[":
            return None
        try:
            end = _markup(s, i)
        except EditorError:
            return None
        cells.append(s[i + 1:end - 1])
        if end == len(s):
            return cells
        if s[end:end + 2] != ", ":
            return None
        i = end + 2


MAX_TABLE_COLUMNS = 20   # a table card's widest grid (wider: a Typst box)


def paste_block(rows: list[list[str]], r: int, c: int, text: str) -> list[list[str]]:
    """Cells copied from a spreadsheet (tab-separated lines, quoted as Excel does) pasted into
    a table card's grid from row r, column c: the grid grows to hold them (columns past
    MAX_TABLE_COLUMNS dropped); a line break inside a cell becomes a space."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n")
    block = [[x.replace("\n", " ").strip() for x in line] or [""]
             for line in csv.reader(io.StringIO(lines), delimiter="\t")]
    while len(block) > 1 and block[-1] == [""]:   # the line break after the last row
        block.pop()
    width = max(len(rows[0]), min(MAX_TABLE_COLUMNS, c + max(len(b) for b in block)))
    out = [row + [""] * (width - len(row)) for row in rows]
    out += [[""] * width for _ in range(r + len(block) - len(out))]
    for i, line in enumerate(block):
        for j, value in enumerate(line[:width - c]):
            out[r + i][c + j] = value
    return out


def table_tsv(rows: list[list[str]]) -> str:
    """A table card's grid as tab-separated lines, as spreadsheets paste them."""
    return "\n".join("\t".join(x.replace("\t", " ") for x in row) for row in rows) + "\n"


# A table card's style: the arguments of the style's #table-style (omitted when the default),
# the choices of each (the first the default), the GUI's labels
TABLE_CHOICES = {"borders": ("none", "horizontal", "grid"), "width": ("fit", "full"),
                 "position": ("center", "left"), "size": ("normal", "small"),
                 "spacing": ("normal", "compact"), "align": ("left", "center", "right")}


@dataclass
class Table:
    """A table card: its cells (light markup) and its style. The caption titles the card and
    prints under the table, numbered: "Table 1: <caption>", empty "Table 1" alone (written
    `caption: auto`); show_caption False: not printed, not numbered."""
    rows: list[list[str]]
    header: bool = True             # the first row a table.header (bold, repeated on the next page)
    caption: str = ""
    show_caption: bool = True
    first_column: bool = False      # the first column bold on a tint, as the header
    borders: str = "none"           # none (a rule above and below), horizontal, grid
    stripes: bool = True            # every other row on a light tint
    header_colour: bool = False     # the header's text in the exam colour
    width: str = "fit"              # fit (to the content) or full (the text width, equal columns)
    position: str = "center"
    size: str = "normal"            # the text: normal or small
    spacing: str = "normal"         # the cells' inset: normal or compact
    align: str = "left"             # the cells' text

    def style(self) -> dict:
        """Everything but the cells and the caption (a new table takes the last one's)."""
        return {k: v for k, v in vars(self).items() if k not in ("rows", "caption")}


_TABLE_ARGS = ("caption", "show-caption", "first-column", "borders", "stripes", "header-colour", "position", "size",
               "spacing", "align")   # #table-style's, in the order written


def table_text(t: Table) -> str:
    """A table card as Typst (`table_form` reads it back): #table-style with the arguments that
    aren't the default, around a #table of one line per row, the cells light markup, the header's
    bold; full width: equal fr columns."""
    default = Table([[""]])
    args = []
    for arg in _TABLE_ARGS:
        key = arg.replace("-", "_")
        value = getattr(t, key)
        if arg == "caption":
            args.append(f"caption: [{escape(value)}]" if value else "caption: auto")
        elif value != getattr(default, key):
            args.append(f"{arg}: " + (str(value).lower() if isinstance(value, bool) else f'"{value}"'))
    n = len(t.rows[0])
    columns = f"(1fr,) * {n}" if t.width == "full" else str(n)
    lines = ["#table-style" + (f"({', '.join(args)})" if args else "") + "[", f"#table(columns: {columns},"]
    for k, row in enumerate(t.rows):
        cells = [escape(c) for c in row]
        if t.header and k == 0:
            lines.append("  table.header(" + ", ".join(f"[*{c}*]" if c else "[]" for c in cells) + "),")
        else:
            lines.append("  " + ", ".join(f"[{c}]" for c in cells) + ",")
    return "\n".join(lines + [")", "]"])


def _table_args(s: str) -> dict | None:
    """#table-style's arguments as the table card writes them, by field name; None otherwise."""
    out, i = {}, 0
    while i < len(s):
        m = re.match(r"([a-z-]+): ", s[i:])
        if not m or m.group(1) not in _TABLE_ARGS:
            return None
        key, i = m.group(1).replace("-", "_"), i + m.end()
        if key == "caption" and s.startswith("auto", i):
            value, i = "", i + 4
        elif key == "caption" and s[i:i + 1] == "[":
            try:
                end = _markup(s, i)
            except EditorError:
                return None
            value, i = unescape(s[i + 1:end - 1]), end
        elif (b := re.match(r"true|false", s[i:])):
            value, i = b.group() == "true", i + b.end()
        elif (q := re.match(r'"([a-z]+)"', s[i:])):
            value, i = q.group(1), i + q.end()
        else:
            return None
        if value is None or (key in TABLE_CHOICES and value not in TABLE_CHOICES[key]):
            return None
        out[key] = value
        if i < len(s):
            if s[i:i + 2] != ", ":
                return None
            i += 2
    return out


def table_form(text: str) -> Table | None:
    """Free content that is a table as the table card writes it (`table_text`); None for any
    other Typst (a Typst box)."""
    m = re.fullmatch(r"#table-style(?:\((.*?)\))?\[\n#table\(columns: (\d+|\(1fr,\) \* \d+),\n(.*)\n\)\n\]",
                     text, re.S)
    if not m:
        return None
    args = _table_args(m.group(1) or "")
    n = int(m.group(2).rsplit(" ", 1)[-1].strip("(),"))
    if args is None or not 1 <= n <= MAX_TABLE_COLUMNS:
        return None
    rows, header = [], False
    for k, line in enumerate(m.group(3).split("\n")):
        head = re.fullmatch(r"  table\.header\((.*)\),", line) if k == 0 else None
        body = head or re.fullmatch(r"  (.*),", line)
        cells = _cells(body.group(1)) if body else None
        if cells is None or len(cells) != n:
            return None
        if head:
            header = True
            cells = [c[1:-1] if len(c) >= 2 and c[0] == c[-1] == "*" else c for c in cells]
        texts = [unescape(c) for c in cells]
        if any(x is None or "\n" in x for x in texts):
            return None
        rows.append(texts)
    if "caption" not in args:
        return None
    t = Table(rows, header, **args,
              width="full" if m.group(2).startswith("(") else "fit")
    return t if table_text(t) == text else None


IMAGE_POSITIONS = ("center", "left", "right")
PLACEHOLDER = "images/placeholder.svg"   # a new image card's (a square crossed by its diagonals)


def placeholder_image(folder: Path) -> None:
    """images/placeholder.svg (a square crossed by its diagonals) for a new image card, if missing."""
    target = folder / PLACEHOLDER
    if not target.exists():
        target.parent.mkdir(exist_ok=True)
        target.write_bytes((Path(__file__).parent / "templates" / "placeholder.svg").read_bytes())


@dataclass
class Image:
    """An image card: a file of the exam folder (its path from there, e.g. images/tree.png), its
    width (% of the text width), its position, and a caption that titles the card and, shown,
    prints under the image, numbered: "Figure 1: <caption>", empty "Figure 1" alone (written
    `caption: auto`); show_caption False: not printed, not numbered."""
    path: str = PLACEHOLDER
    width: int = 50
    position: str = "center"
    caption: str = ""
    show_caption: bool = True


def image_text(im: Image) -> str:
    """An image card as Typst (`image_form` reads it back): #image-style with the arguments that
    aren't the default, around the #image."""
    args = [f'position: "{im.position}"'] if im.position != "center" else []
    if im.caption:
        args.append(f"caption: [{escape(im.caption)}]")
        if not im.show_caption:
            args.append("show-caption: false")
    elif im.show_caption:
        args.append("caption: auto")
    return ("#image-style" + (f"({', '.join(args)})" if args else "")
            + f'[#image("{im.path}", width: {im.width}%)]')


def image_form(text: str) -> Image | None:
    """Free content that is an image as the image card writes it (`image_text`); None for any
    other Typst (a Typst box)."""
    m = re.fullmatch(r'#image-style(?:\((.*)\))?\[#image\("([^"\\\n]+)", width: (\d+)%\)\]', text)
    if not m:
        return None
    im = Image(m.group(2), int(m.group(3)))
    args = m.group(1) or ""
    pos = re.match(r'position: "([a-z]+)"(?:, |$)', args)
    if pos:
        im.position, args = pos.group(1), args[pos.end():]
    im.show_caption = args == "caption: auto"   # no caption: not shown
    if args.startswith("caption: ["):
        try:
            end = _markup(args, len("caption: "))
        except EditorError:
            return None
        im.caption = unescape(args[len("caption: ") + 1:end - 1]) or ""
        im.show_caption = args[end:] != ", show-caption: false"
    if im.position not in IMAGE_POSITIONS or not 1 <= im.width <= 100:
        return None
    return im if image_text(im) == text else None


@dataclass
class Listing:
    """A listing card: code with line numbers (`#listing`), its language (empty: none) and its code."""
    code: str = ""
    lang: str = "python"


def listing_text(li: Listing) -> str:
    """A listing card as Typst (`listing_form` reads it back)."""
    return f"#listing[```{li.lang}\n{li.code}\n```]"


def listing_form(text: str) -> Listing | None:
    """Free content that is exactly a listing as the card writes it (`listing_text`); None for any
    other Typst (a Typst box)."""
    m = re.fullmatch(r"#listing\[```([\w+#.-]*)\n(.*)\n```\]", text, re.S)
    if not m or "```" in m.group(2):
        return None
    li = Listing(m.group(2), m.group(1))
    return li if listing_text(li) == text else None


def space_text(cm: float) -> str:
    """A space card as Typst (`space_form` reads it back): `#v(1cm)`."""
    return f"#v({cm:g}cm)"


def space_form(text: str) -> float | None:
    """Free content that is exactly a vertical space as the card writes it (`space_text`), its height
    in cm; None for any other Typst (a Typst box)."""
    m = re.fullmatch(r"#v\((\d+(?:\.\d+)?)cm\)", text)
    return float(m.group(1)) if m and space_text(float(m.group(1))) == text else None


def last_table(blocks: list) -> Table | None:
    """The last table card of the exam (its style for a new table), or None."""
    tables = [t for b in blocks if b.kind == "question"
              for it in group(fields(b)) if isinstance(it, Element) and it.kind == "table"
              and (t := table_form(it.text))]
    return tables[-1] if tables else None


def options_form(block: str) -> list[tuple[str, bool]] | None:
    """A multiple choice's options block as (text, correct) pairs; None if it isn't one list item
    (`-` or `+`) per line of light markup, a correct one's text in `#correct[...]`."""
    out = []
    for line in block.split("\n"):
        m = re.fullmatch(r"[-+](?:[ \t]+(.*))?", line.strip())
        if not m:
            return None
        item = (m.group(1) or "").strip()
        try:
            right = item.startswith("#correct[") and _markup(item, len("#correct")) == len(item)
        except EditorError:   # goes on to the next line
            return None
        text = unescape(item[len("#correct["):-1].strip() if right else item)
        if text is None:
            return None
        out.append((text, right))
    return out or None


def options_text(options: list[tuple[str, bool]]) -> str:
    """The options block written from the pairs (`options_form` reads it back)."""
    return "\n".join(("- " + (f"#correct[{escape(text.strip())}]" if right else escape(text.strip()))).rstrip()
                     for text, right in options)


def sub_problems(sub: Sub, alone: bool = True) -> list[str]:
    """What keeps a sub-question from being saved; `alone`: the only one of its question."""
    out = []
    if not sub.readable:
        return out
    if sub.func == "multiple-choice":
        options = options_form(sub.blocks[1])
        if options is not None:
            right = sum(r for _, r in options)
            if len(options) < 2:
                out.append("needs at least two options")
            if any(not text.strip() for text, _ in options):
                out.append("has an option without text")
            if not right:
                out.append("has no correct option")
    elif sub.func == "fill-gaps":
        if sub.gaps_error:
            out.append(sub.gaps_error)
        else:
            text = gaps_text(sub.blocks[0])
            try:
                gaps = all_gaps(text, delimiters(sub)) if text is not None else None
            except ValueError as e:
                out.append(str(e))
            else:
                if gaps is not None and any(not gap for gap in gaps):
                    out.append("has a gap without an answer")
                elif gaps == [] or (gaps is None and "#blank" not in sub.blocks[0]):
                    out.append("needs at least one gap: <<answer>>")
    if sub.arg("pages") and not alone:
        out.append("has pages: but isn't alone in its question")
    return out


# -- highlighting (the Source view) --------------------------------------------------------

NUMBER = re.compile(r"\d+(?:\.\d+)?(?:cm|mm|pt|em|in|deg|fr|%)?\b")
CONSTANTS = {"true", "false", "none", "auto"}


def unmatched_brackets(text: str) -> list[int]:
    """The positions of the brackets ( ) [ ] { } that have no partner, in order. Nesting is
    checked (`(]`: both). Skipped: strings, raw text, math, comments, escapes; in markup only
    `[ ]` count, and `( )` `{ }` right after a `#` expression (`#f(..)`, `#{..}`): parentheses
    in prose are text. Best effort, never raises; follows the same modes as `highlight`."""
    n, out = len(text), []
    stack: list[tuple[str, int]] = []   # (the open bracket, or "line": a `#let` / `#if`... to the end of its line)
    chain = -1   # where a ( or [ continues a `#f` call

    def in_code() -> bool:
        return bool(stack) and stack[-1][0] in "({line"

    def skip_string(i: int) -> int:
        j = i + 1
        while j < n and text[j] not in '"\n':
            j += 2 if text[j] == "\\" else 1
        return min(j + 1, n)

    def skip_comment(i: int) -> int | None:
        if text.startswith("//", i):
            end = text.find("\n", i)
            return n if end < 0 else end
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            return n if end < 0 else end + 2
        return None

    i = 0
    while i < n:
        c = text[i]
        code = in_code()
        if code and stack[-1][0] == "line" and c == "\n":
            stack.pop()
            continue
        if c == "\\" and not code:
            i += 2
            continue
        if (c == "/" and (code or not (i > 0 and text[i - 1] == ":"))) and (end := skip_comment(i)) is not None:
            i = end
            continue
        if c == "`" and not code or c == "$":
            try:
                i = _raw(text, i) if c == "`" else _math(text, i)
            except EditorError:
                i = n
            continue
        if c == '"' and code:
            i = skip_string(i)
            continue
        if c in ")]}" and (code or c == "]"):
            while stack and stack[-1][0] == "line":
                stack.pop()
            deeper = [k for k, (b, _) in enumerate(stack) if b != "line" and CLOSE[b] == c]
            if deeper:   # it closes the last one of its kind: those opened after it are unclosed
                k = deeper[-1]
                out += [pos for b, pos in stack[k + 1:] if b != "line"]
                del stack[k:]
                chain = i + 1   # f(..)[..]: a call goes on
            else:
                out.append(i)
            i += 1
            continue
        if c in "([{" and (code or c == "[" or i == chain):
            stack.append((c, i))
            i += 1
            continue
        if c == "#" and not code:
            j = i + 1
            nxt = text[j:j + 1]
            if nxt in ("(", "{", "["):
                chain = j
            elif nxt == '"':
                i = skip_string(j)
                continue
            elif m := IDENT.match(text, j):
                if m.group() in KEYWORDS:
                    stack.append(("line", i))
                chain = m.end()
                i = m.end()
                continue
            i = j
            continue
        if c == "." and i == chain and (m := IDENT.match(text, i + 1)):
            chain = i = m.end()
            continue
        i += 1
    out += [pos for b, pos in stack if b != "line"]
    return sorted(out)


def highlight(text: str) -> list[tuple[int, int, str]]:
    """Spans of the source to colour, (start, end, class), classes comment, string, raw, math,
    func, keyword, param, number, heading, escape. Follows markup and code as the scanner does;
    best effort, never raises (an unclosed bracket colours to the end)."""
    spans: list[tuple[int, int, str]] = []
    n = len(text)

    def span(i: int, j: int, cls: str) -> int:
        if j > i:
            spans.append((i, j, cls))
        return j

    def comment(i: int) -> int | None:
        if text.startswith("//", i):
            end = text.find("\n", i)
            return span(i, n if end < 0 else end, "comment")
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            return span(i, n if end < 0 else end + 2, "comment")
        return None

    def verbatim(i: int) -> int:
        try:
            end = _raw(text, i) if text[i] == "`" else _math(text, i)
        except EditorError:
            end = n
        return span(i, end, "raw" if text[i] == "`" else "math")

    def string(i: int) -> int:
        j = i + 1
        while j < n and text[j] not in '"\n':
            j += 2 if text[j] == "\\" else 1
        return span(i, min(j + 1, n), "string")

    def markup(i: int, inside: bool) -> int:
        while i < n:
            c = text[i]
            if c == "]" and inside:
                return i + 1
            if c == "\\":
                i = span(i, min(i + 2, n), "escape")
            elif c == "/" and not (i > 0 and text[i - 1] == ":") and (end := comment(i)) is not None:
                i = end
            elif c in "`$":
                i = verbatim(i)
            elif c == "#":
                i = embedded(i)
            elif c == "[":
                i = markup(i + 1, True)
            elif c == "=" and not inside and _line_start(text, i):
                end = text.find("\n", i)
                i = span(i, n if end < 0 else end, "heading")
            else:
                i += 1
        return n

    def code(i: int, close: str | None) -> int:
        """Code up to `close` (the index after it), or to the end of the line if None."""
        while i < n:
            c = text[i]
            if c == close or (close is None and c == "\n"):
                return i + 1 if close else i
            if (end := comment(i)) is not None:
                i = end
            elif c == '"':
                i = string(i)
            elif c in "({":
                i = code(i + 1, CLOSE[c])
            elif c == "[":
                i = markup(i + 1, True)
            elif c == "$":
                i = verbatim(i)
            elif (m := IDENT.match(text, i)) and not (i > 0 and (text[i - 1].isalnum() or text[i - 1] == "_")):
                word, j = m.group(), m.end()
                cls = ("keyword" if word in KEYWORDS | CONSTANTS else
                       "func" if text[j:j + 1] in ("(", "[") else
                       "param" if re.match(r"\s*:(?!:)", text[j:]) and close == ")" else None)
                i = span(i, j, cls) if cls else j
            elif (m := NUMBER.match(text, i)) and not (i > 0 and (text[i - 1].isalnum() or text[i - 1] == "_")):
                i = span(i, m.end(), "number")
            else:
                i += 1
        return n

    def embedded(i: int) -> int:
        """`#` in markup: the expression it embeds."""
        j = i + 1
        c = text[j:j + 1]
        if c in ("(", "{"):
            return code(j + 1, CLOSE[c])
        if c == "[":
            return markup(j + 1, True)
        if c == '"':
            return string(j)
        m = IDENT.match(text, j)
        if not m:
            return j
        if m.group() in KEYWORDS:
            return code(span(i, m.end(), "keyword"), None)
        k = span(i, m.end(), "func")
        while k < n:   # calls, content blocks and fields: f(..)[..].g(..)
            if text[k] == "(":
                k = code(k + 1, ")")
            elif text[k] == "[":
                k = markup(k + 1, True)
            elif text[k] == "." and (m := IDENT.match(text, k + 1)):
                k = span(k + 1, m.end(), "func")
            else:
                break
        return k

    markup(0, False)
    return spans
