"""The scanner: follows Typst's delimiters to find where a call or line ends; `Block`, `EditorError`."""

import re
from dataclasses import dataclass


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
