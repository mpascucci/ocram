"""The `#show: exam.with(...)` call: the exam's details and instructions."""

import re
from dataclasses import dataclass

from .args import _named, _unquote, split_args
from .scan import EditorError, _code, _comment, _markup, _string
from .text import _content, escape, unescape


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
HEADER_ARGS = HEADER_STRINGS + ("session", "instructions")   # the fields' order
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


def exam_identifier(text: str, missing: str = "") -> str:
    """The exam identifier of the QR codes written in the header, `CP1-F26-Q2` or, with a session, `CP1-2-F26-Q2`.
    A code that isn't there is shown as `missing` (the editor shows "?"); without `missing`, the identifier is
    empty as soon as a code is missing."""
    d = header_fields(text)
    parts = [d.get(c) or missing for c in HEADER_CODES]
    if not all(parts):
        return ""
    args = header_args(text) or {}
    session = args.get("session")
    if session is not None and re.fullmatch(r"\d+", session.written):
        parts.insert(1, session.written)   # after the course code
    return "-".join(parts)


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
