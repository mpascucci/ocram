"""Light markup: escaping and unescaping the fields of the forms, the gaps of a fill-gaps text."""

import re

from .scan import EditorError, _markup, _math, _raw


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
