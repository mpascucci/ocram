"""The Source view: unmatched brackets and syntax highlighting."""

import re

from .scan import CLOSE, EditorError, IDENT, KEYWORDS, _math, _raw
from .text import _line_start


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
