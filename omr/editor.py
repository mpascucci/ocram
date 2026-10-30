"""The exam's Typst source as blocks, for the exam editor (plan/11-editor.md, option A).

`parse(text)` splits the source into blocks, in file order, and `write(blocks)` joins them
again: `write(parse(text)) == text` for every file the parser accepts. Blocks:

- `header`: everything up to the end of the `#show: exam.with(...)` line (not edited here);
- `section`: a level-1 heading line `= ...`;
- `question`: a top-level `#question(args)[body]`, or `#long-question(args)[body][solution]`,
  with the `//` comment lines just above it;
- `pagebreak`: a line `#if not solutions { pagebreak() }` (the proof-reading exam PDF only) or
  `#pagebreak()` (both PDFs);
- `raw`: any other Typst code, kept as is;
- `glue`: blank lines between them.

The scanner only finds where a top-level call or line ends: it matches brackets in the right
mode, skipping strings and comments in code, escapes, comments, raw text and math in markup.
A bracket left open makes the parser refuse the file (`EditorError`, with the line).
"""

import re
import textwrap
from dataclasses import dataclass, replace

INDENT = "  "   # of a question's body, as in the template


class EditorError(ValueError):
    pass


@dataclass(frozen=True)
class Block:
    kind: str   # header, section, question, pagebreak, raw, glue
    text: str

    @property
    def lines(self) -> int:
        return self.text.count("\n")


# -- the scanner --------------------------------------------------------------------------

IDENT = re.compile(r"[A-Za-z_][\w-]*")
KEYWORDS = {"let", "set", "show", "if", "for", "while", "import", "include", "return", "context"}


def _fail(text: str, i: int, what: str) -> EditorError:
    return EditorError(f"line {text.count(chr(10), 0, i) + 1}: {what}")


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
    raise _fail(text, i, "a string is not closed")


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
            raise _fail(text, j, f"unexpected {c!r}")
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
            raise _fail(text, j, "unexpected ']'")
        j = _markup_unit(text, j)
    return min(j + 1, len(text))


# -- blocks -------------------------------------------------------------------------------

QUESTION = re.compile(r"[ \t]*#(?:long-)?question(?=[(\[])")
SHOW = re.compile(r"[ \t]*#show:\s*exam\.with\(")
SECTION = re.compile(r"=(?!=)[ \t]")
COMMENT = re.compile(r"[ \t]*//")
PAGEBREAK = re.compile(r"[ \t]*#(?:pagebreak\(\)|if not solutions \{ *pagebreak\(\) *\})[ \t]*\n?$")
EXAM_ONLY = "#if not solutions { pagebreak() }\n"   # a page break of the proof-reading exam PDF only


def parse(text: str) -> list[Block]:
    """The source as blocks (module docstring); raises EditorError if a bracket is left open."""
    blocks: list[Block] = []
    i, header_at = 0, None
    while i < len(text):
        end = text.find("\n", i)
        line = text[i:] if end < 0 else text[i:end + 1]
        if not line.strip():
            kind, j = "glue", i + len(line)
        elif QUESTION.match(text, i):
            k = _hash(text, text.index("#", i))
            j = _line_end(text, k)   # the rest of its line: blank, or a comment
            rest = text[k:j].strip()
            kind = "question" if text[i:k].endswith("]") and (not rest or rest.startswith("//")) else "raw"
        elif header_at is None and not any(b.kind == "question" for b in blocks) and SHOW.match(text, i):
            kind, j = "header", _line_end(text, i)
            header_at = len(blocks)
        elif SECTION.match(line):
            kind, j = "section", i + len(line)
        elif PAGEBREAK.match(line):
            kind, j = "pagebreak", i + len(line)
        else:
            kind, j = "raw", _line_end(text, i)
        blocks.append(Block(kind, text[i:j]))
        i = j
    if header_at is not None:   # what comes before the show rule is part of the header
        blocks[:header_at + 1] = [Block("header", "".join(b.text for b in blocks[:header_at + 1]))]
    return _merge(_attach_comments(blocks))


def _attach_comments(blocks: list[Block]) -> list[Block]:
    """Comment lines just above a question (no blank line between) go with it."""
    out: list[Block] = []
    for b in blocks:
        if b.kind == "question":
            lead = ""
            while out and out[-1].kind == "raw" and COMMENT.match(out[-1].text) and out[-1].lines <= 1:
                lead = out.pop().text + lead
            b = Block("question", lead + b.text)
        out.append(b)
    return out


def _merge(blocks: list[Block]) -> list[Block]:
    """Consecutive raw lines (and blank lines) as one block."""
    out: list[Block] = []
    for b in blocks:
        if out and b.kind == out[-1].kind and b.kind in ("raw", "glue"):
            out[-1] = Block(b.kind, out[-1].text + b.text)
        else:
            out.append(b)
    return out


def write(blocks: list[Block]) -> str:
    return "".join(b.text for b in blocks)


# -- questions ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Question:
    """A question block taken apart: `comment` (the lines above), `indent`, the function
    (`question` or `long-question`), the `args` between the parentheses, the `body` between the
    brackets, a long question's `solution` in the second brackets (None without them), and what
    follows (`tail`: the newline)."""
    comment: str
    indent: str
    func: str
    args: str
    body: str
    solution: str | None
    tail: str

    def text(self) -> str:
        solution = "" if self.solution is None else f"[{self.solution}]"
        return f"{self.comment}{self.indent}#{self.func}({self.args})[{self.body}]{solution}{self.tail}"


def question(block: Block) -> Question:
    text = block.text
    call = re.compile(r"[ \t]*#((?:long-)?question)(?=[(\[])")
    m = call.search(text)
    while COMMENT.match(text, m.start()) or (m.start() > 0 and text[m.start() - 1] != "\n"):
        m = call.search(text, m.end())
    start = text.index("#", m.start())
    k = m.end()
    args = ""
    if text[k] == "(":
        close = _code(text, k)
        args, k = text[k + 1:close - 1], close
    end = _markup(text, k)
    body, solution = text[k + 1:end - 1], None
    if end < len(text) and text[end] == "[":   # a long question's model answer
        close = _markup(text, end)
        solution, end = text[end + 1:close - 1], close
    tail = text[end:]   # the newline, maybe after a comment (parse checked it)
    return Question(text[:m.start()], text[m.start():start], m.group(1), args, body, solution, tail)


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


def _named(arg: str) -> tuple[str, str] | None:
    m = re.fullmatch(r"([A-Za-z_][\w-]*)\s*:\s*(.*)", arg, re.S)
    return (m.group(1), m.group(2)) if m else None


def _unquote(s: str) -> str | None:
    if len(s) >= 2 and s[0] == s[-1] == '"':
        return re.sub(r"\\(.)", r"\1", s[1:-1])
    return None


def quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


FIELDS = ("max", "weight", "bonus", "skip", "pages", "lines")   # pages, lines: long questions


def fields(block: Block) -> dict:
    """title (None if not a plain string), max, weight, bonus, skip, pages, lines (as written, or None),
    the body and the solution (a long question's, else None) without their indentation, whether
    it is a long question and whether it has parts."""
    q = question(block)
    args = split_args(q.args)
    title = None
    named = {}
    for a in args:
        kv = _named(a)
        if kv:
            named[kv[0]] = kv[1].strip()
        elif title is None:
            title = _unquote(a)
    body = dedent(q.body)
    return {"title": title, **{f: named.get(f) for f in FIELDS}, "body": body,
            "solution": None if q.solution is None else dedent(q.solution),
            "long": q.func == "long-question", "parts": re.search(r"#part\b", q.body) is not None}


KINDS = (("choices", "Multiple choice"), ("checkboxes", "Mark all that apply"), ("sketch", "Drawing"),
         ("blank", "Short answers"), ("answer", "Open question"))


def kind(block: Block) -> str:
    """The kind of question, as the template names them: Essay (a long question), Parts, else
    from the first answer space found in this order (multiple choice before the rest), Text
    without any."""
    f = fields(block)
    if f["long"]:
        return "Essay"
    if f["parts"]:
        return "Parts"
    return next((name for func, name in KINDS if re.search(rf"#{func}\b", f["body"])), "Text")


def skipped(block: Block) -> bool:
    """A question left out of the PDFs (`skip: true`)."""
    return block.kind == "question" and fields(block)["skip"] == "true"


def dedent(body: str) -> str:
    """The body as shown in the editor: without the newlines around it and its indentation."""
    return textwrap.dedent(body.strip("\n")).rstrip()


def indent(body: str) -> str:
    """The body as written in the source: on its own lines, indented."""
    return "\n" + textwrap.indent(body.strip("\n").rstrip(), INDENT) + "\n"


def set_fields(block: Block, **changes) -> Block:
    """The question with its title, its fields (None removes one) or its body changed; the
    arguments not changed are kept as written, and an unchanged body byte for byte."""
    q = question(block)
    old = fields(block)
    if all(old.get(k) == v for k, v in changes.items()):
        return block
    args = split_args(q.args)
    if "title" in changes and changes["title"] != old["title"]:
        positional = [i for i, a in enumerate(args) if not _named(a)]
        if positional:
            args[positional[0]] = quote(changes["title"])
        else:
            args.insert(0, quote(changes["title"]))
    for f in FIELDS:
        if f not in changes or changes[f] == old[f]:
            continue
        at = next((i for i, a in enumerate(args) if (_named(a) or ("",))[0] == f), None)
        value = changes[f]
        if value is None:
            if at is not None:
                del args[at]
        elif at is None:
            args.append(f"{f}: {value}")
        else:
            args[at] = f"{f}: {value}"
    new_args = q.args if args == split_args(q.args) else ", ".join(args)
    body = q.body if "body" not in changes or changes["body"] == old["body"] else indent(changes["body"])
    solution = q.solution
    if "solution" in changes and changes["solution"] != old["solution"]:
        solution = None if changes["solution"] is None else indent(changes["solution"])
    return Block("question", replace(q, args=new_args, body=body, solution=solution).text())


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


# -- operations on the list of blocks ---------------------------------------------------------

def _ends(block: Block) -> Block:
    return block if block.text.endswith("\n") else Block(block.kind, block.text + "\n")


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


# -- forms (option B): a question's body as fields ----------------------------------------
# The fields hold light markup: `code`, $math$, *bold*, _italic_ and lists stay markup (a
# backslash before $ * _ ` writes the character); everything else is escaped when written, so
# that a field can't break the build. A body not written the form's way stays Typst text.

KEPT_ESCAPES = "$*_`"   # the user's own: \$ is a dollar sign
ESCAPED = "\\#[]<@"


def _verbatim(s: str, i: int) -> int | None:
    """Raw text or math at `i`, closed: the index after it, else None."""
    try:
        return _raw(s, i) if s[i] == "`" else _math(s, i)
    except EditorError:
        return None


def _line_start(s: str, i: int) -> bool:
    return not s[s.rfind("\n", 0, i) + 1:i].strip()


def escape(s: str) -> str:
    """A field's text as Typst markup (`unescape(escape(s)) == s`)."""
    out, i = [], 0
    while i < len(s):
        c, after = s[i], s[i + 1:i + 2]
        end = _verbatim(s, i) if c in "`$" else None
        if end is not None:
            out.append(s[i:end])
            i = end
            continue
        if c == "\\" and after and after in KEPT_ESCAPES:
            out.append(s[i:i + 2])
            i += 2
            continue
        if c in ESCAPED or (_line_start(s, i) and (c == "=" or (c == "/" and after == " "))) \
                or (c == "/" and after in ("/", "*") and not (i > 0 and s[i - 1] == ":")):   # a link's // kept
            out.append("\\" + c)
        else:
            out.append(c)
        i += 1
    return "".join(out)


def unescape(m: str) -> str | None:
    """Typst markup as a field's text; None if it holds more than light markup (code, content
    brackets, labels, references, comments, headings)."""
    out, i = [], 0
    while i < len(m):
        c, after = m[i], m[i + 1:i + 2]
        end = _verbatim(m, i) if c in "`$" else None
        if end is not None:
            out.append(m[i:end])
            i = end
            continue
        if c == "\\":
            if after and after in KEPT_ESCAPES:
                out.append(m[i:i + 2])
            elif after and not after.isalnum() and not after.isspace() \
                    and not (_line_start(m, i) and after in "-+"):   # not an escaped list marker
                out.append(after)
            else:   # a line break, a unicode escape
                return None
            i += 2
            continue
        if c in "#[]" or (c == "@" and re.match(r"@\w", m[i:])) or re.match(r"<[\w\-:.]+>", m[i:]) \
                or (c == "/" and after in ("/", "*") and not (i > 0 and m[i - 1] == ":")) \
                or (_line_start(m, i) and (c == "=" or (c == "/" and after == " "))):
            return None
        out.append(c)
        i += 1
    return "".join(out)


def _content(arg: str) -> str | None:
    """`[...]` as a field's text, else None."""
    if not (arg.startswith("[") and arg.endswith("]")) or _markup(arg, 0) != len(arg):
        return None
    return unescape(arg[1:-1].strip())


def choice_form(body: str) -> dict | None:
    """A multiple-choice or mark-all-that-apply body as a form: the question's text, the
    options (text, correct), the layout (multiple choice: on one line or not; mark all that
    apply: the columns), the note; None if it isn't written the form's way (text, one
    #choices(...) or #checkboxes(...), maybe a #note[...]) or, for multiple choice, has several
    correct options."""
    m = re.search(r"^#(choices|checkboxes)\(", body, re.M)
    if not m:
        return None
    multi = m.group(1) == "checkboxes"
    close = _code(body, m.end() - 1)
    options, inline, columns = [], True, 2
    for a in split_args(body[m.end():close - 1]):
        kv = _named(a)
        if kv:
            value = kv[1].strip()
            if not multi and kv[0] == "inline" and value in ("true", "false"):
                inline = value == "true"
            elif multi and kv[0] == "columns" and value.isdigit() and 1 <= int(value) <= 4:
                columns = int(value)
            else:
                return None
            continue
        right = a.startswith("correct[")
        text = _content(a[len("correct"):] if right else a)
        if text is None:
            return None
        options.append((text, right))
    rest, note = body[close:].strip(), ""
    if rest:
        if not rest.startswith("#note["):
            return None
        end = _markup(rest, len("#note"))
        note = _content(rest[len("#note"):end])
        if note is None or rest[end:].strip():
            return None
    text = unescape(body[:m.start()].strip())
    if text is None or (not multi and sum(right for _, right in options) > 1):
        return None
    form = {"text": text, "options": options, "multi": multi, "note": note}
    form.update({"columns": columns} if multi else {"inline": inline})
    return form


def choice_body(form: dict) -> str:
    """The body written from a choice form (`choice_form` reads it back)."""
    options = ", ".join(("correct" if right else "") + f"[{escape(text.strip())}]"
                        for text, right in form["options"])
    if form["multi"]:
        if form["columns"] != 2:
            options += f", columns: {form['columns']}"
    elif not form["inline"]:
        options += ", inline: false"
    lines = [escape(form["text"].strip())] if form["text"].strip() else []
    lines.append(f"#{'checkboxes' if form['multi'] else 'choices'}({options})")
    if form["note"].strip():
        lines.append(f"#note[{escape(form['note'].strip())}]")
    return "\n".join(lines)


def blank_form(body: str) -> dict | None:
    """A short-answers body as a form: the question's text, the blanks (prompt, answer); None if
    it isn't written the form's way (text, then one list item per blank, `+ prompt #blank[answer]`,
    the blank at the end of its line, no width)."""
    lines = body.rstrip().split("\n")
    blanks = []
    while lines:
        m = re.match(r"\+ (.*?)#blank\[", lines[-1])
        if not m:
            break
        line, start = lines[-1], m.end() - 1
        try:
            end = _markup(line, start)
        except EditorError:   # the answer goes on to the next lines
            return None
        prompt, answer = unescape(m.group(1).strip()), _content(line[start:end])
        if prompt is None or answer is None or line[end:].strip():
            return None
        blanks.insert(0, (prompt, answer))
        lines.pop()
    text = unescape("\n".join(lines).strip())
    if not blanks or text is None:
        return None
    return {"text": text, "blanks": blanks}


def blank_body(form: dict) -> str:
    """The body written from a short-answers form (`blank_form` reads it back)."""
    lines = [escape(form["text"].strip())] if form["text"].strip() else []
    lines += [" ".join(["+", escape(prompt.strip()), f"#blank[{escape(answer.strip())}]"] if prompt.strip()
                       else ["+", f"#blank[{escape(answer.strip())}]"])
              for prompt, answer in form["blanks"]]
    return "\n".join(lines)


def form_problems(form: dict) -> list[str]:
    """What keeps a form from being saved."""
    if "blanks" in form:
        out = [] if form["blanks"] else ["needs at least one blank"]
        if any(not answer.strip() for _, answer in form["blanks"]):
            out.append("has a blank without an answer")
        return out
    out = []
    if len(form["options"]) < 2:
        out.append("needs at least two options")
    if not any(right for _, right in form["options"]):
        out.append("has no correct option")
    return out


# -- elements (the element editor, plan/11-editor.md) ---------------------------------------

ELEMENTS = {"text": "Text", "answer": "Lines", "blanks": "Short answers", "sketch": "Drawing",
            "choices": "Multiple choice", "checkboxes": "Mark all that apply", "note": "Note", "part": "Part",
            "typst": "Typst"}
WRITTEN = ("answer", "blanks", "sketch")    # written answer space, any number in an item
CHOICE = ("choices", "checkboxes")          # one per item, and then no other answer space
CALL_LINE = re.compile(r"#([A-Za-z_][\w-]*)")


@dataclass
class Element:
    """One element of a question's (or a part's) body: its kind (ELEMENTS), its source as
    written (`text`, without the body's indentation), the blank lines before it; a part also
    its arguments and its own elements (the text rewritten from them by `refresh_part`)."""
    kind: str
    text: str
    before: int = 0
    args: str = ""
    children: list["Element"] | None = None


def elements(body: str) -> list["Element"]:
    """A body (without its indentation) as elements: `write_elements(elements(body)) == body`.
    A line starting with a call that ends its line (maybe lines below) is that call's element;
    consecutive `+ prompt #blank[answer]` lines are Short answers; the other lines up to a blank
    line, a call or a blank's line are Text, or Typst if they hold more than light markup; a call
    the forms can't read is Typst too. An empty body is one empty Text."""
    out: list[Element] = []
    i, n, before = 0, len(body), 0
    run: tuple[str, int] | None = None   # the text or blanks lines being gathered: kind, start

    def close(end: int) -> None:
        nonlocal run, before
        if run:
            kind, start = run
            text = body[start:end].rstrip("\n")
            out.append(_element(kind if kind == "blanks" else "text", text, before))
            before, run = 0, None

    while i < n:
        j = body.find("\n", i)
        line = body[i:n if j < 0 else j]
        if not line.strip():
            close(i)
            before += 1
            i = n if j < 0 else j + 1
            continue
        m = CALL_LINE.match(line)
        if m:
            end = _hash(body, i)
            rest_end = body.find("\n", end)
            rest_end = n if rest_end < 0 else rest_end
            if not body[end:rest_end].strip():   # the call ends its line
                close(i)
                out.append(_element(m.group(1), body[i:end], before))
                before = 0
                i = rest_end + 1
                continue
        kind = "blanks" if blank_form(line) else "text"
        if run and run[0] != kind:
            close(i)
        if not run:
            run = (kind, i)
        i = _line_end(body, i)
    close(n)
    return out or [Element("text", "")]


def _element(kind: str, text: str, before: int) -> "Element":
    """An element of that kind (a function's name for a call) if its form can read it, else Typst."""
    if kind == "part":
        part = _part(text)
        if part:
            return Element("part", text, before, part[0], elements(part[1]))
    elif kind in ELEMENTS and kind != "typst" and element_form(Element(kind, text)) is not None:
        return Element(kind, text, before)
    return Element("typst", text, before)


def _part(text: str) -> tuple[str, str] | None:
    """`#part(args)[body]`: (args, the body without its indentation); None with other arguments."""
    if not text.startswith("#part(") or not text.endswith("]"):
        return None
    close = _code(text, len("#part"))
    if close >= len(text) or text[close] != "[" or _markup(text, close) != len(text):
        return None
    args = text[len("#part("):close - 1]
    if any((_named(a) or ("",))[0] not in ("max", "weight", "bonus") for a in split_args(args)):
        return None
    return args, dedent(text[close + 1:-1])


def write_elements(els: list["Element"]) -> str:
    """The body from its elements; an empty one (a Text just added) writes nothing."""
    return "\n".join("\n" * e.before + e.text for e in els if e.text)


def part_fields(el: "Element") -> dict:
    """A part's max, weight, bonus as written (None if not given)."""
    named = {kv[0]: kv[1].strip() for kv in map(_named, split_args(el.args)) if kv}
    return {f: named.get(f) for f in ("max", "weight", "bonus")}


def set_part(el: "Element", **changes) -> None:
    """A part's max, weight or bonus changed (None removes it); its text rewritten."""
    values = part_fields(el) | changes
    el.args = ", ".join(f"{f}: {v}" for f, v in values.items() if v is not None)
    refresh_part(el)


def refresh_part(el: "Element") -> None:
    """A part's text from its arguments and its elements."""
    el.text = f"#part({el.args})[{indent(write_elements(el.children or []))}]"


def _call(text: str, name: str) -> tuple[list[str], str] | None:
    """`#name(args)[content]` (the arguments optional): (the arguments, the content as a field's
    text), None otherwise."""
    if not text.startswith("#" + name):
        return None
    k, args = len(name) + 1, []
    if text[k:k + 1] == "(":
        close = _code(text, k)
        args, k = split_args(text[k + 1:close - 1]), close
    arg = text[k:]   # the content, without the indentation of its lines
    if not (arg.startswith("[") and arg.endswith("]")) or _markup(arg, 0) != len(arg):
        return None
    content = unescape(dedent(arg[1:-1]))
    return None if content is None else (args, content)


def _brackets(s: str) -> str:
    """A field's text as a content block: on its own lines, indented, if it has several."""
    s = escape(s.strip())
    return f"[{indent(s)}]" if "\n" in s else f"[{s}]"


def element_form(el: "Element") -> dict | None:
    """The form of an element: text {text}, answer {lines, solution}, sketch {height (cm),
    solution}, note {text}, choices and checkboxes `choice_form`'s, blanks `blank_form`'s; None
    if it isn't written the form's way."""
    if el.kind == "text":
        text = unescape(el.text)
        return None if text is None else {"text": text}
    if el.kind in CHOICE:
        form = choice_form(el.text)
        return form if form and not form["text"] and not form["note"] and el.text.startswith("#") else None
    if el.kind == "blanks":
        form = blank_form(el.text)
        return form if form and not form["text"] else None
    if el.kind in ("answer", "sketch", "note"):
        call = _call(el.text, el.kind)
        if call is None:
            return None
        args, content = call
        if el.kind == "note":
            return None if args else {"text": content}
        key, default, unit = ("lines", "3", "") if el.kind == "answer" else ("height", "6", "cm")
        values = dict(map(_named, args)) if all(map(_named, args)) else None
        if values is None or set(values) - {key}:
            return None
        value = values.get(key, default + unit).strip()
        if not re.fullmatch(r"\d+(\.\d+)?" + unit, value) or (not unit and "." in value):
            return None
        return {key: value.removesuffix(unit) if unit else value, "solution": content}
    return None


def form_text(kind: str, form: dict) -> str:
    """An element's source from its form (`element_form` reads it back)."""
    if kind == "text":
        return escape(form["text"].strip())
    if kind in CHOICE:
        return choice_body({**form, "text": "", "note": ""})
    if kind == "blanks":
        return blank_body({**form, "text": ""})
    if kind == "note":
        return "#note" + _brackets(form["text"])
    if kind == "answer":
        return f"#answer(lines: {form['lines']})" + _brackets(form["solution"])
    return f"#sketch(height: {form['height']}cm)" + _brackets(form["solution"])


NEW_ELEMENTS = {"text": "", "answer": "#answer(lines: 3)[]", "blanks": "+ #blank[]",
                "sketch": "#sketch(height: 6cm)[]", "choices": "#choices([], correct[])",
                "checkboxes": "#checkboxes(correct[], [])", "note": "#note[]",
                "part": "#part(max: 1, weight: 1)[\n]", "typst": ""}


def new_element(kind: str) -> "Element":
    if kind == "part":
        return Element("part", NEW_ELEMENTS["part"], 0, "max: 1, weight: 1", [Element("text", "")])
    return Element(kind, NEW_ELEMENTS[kind])


def _holds(els: list["Element"], kinds: tuple[str, ...], funcs: str) -> bool:
    """Whether the elements hold one of these kinds, or a Typst element one of these functions."""
    return any(e.kind in kinds or (e.kind == "typst" and re.search(rf"#(?:{funcs})\b", e.text)) for e in els)


def allowed(els: list["Element"], level: str) -> list[str]:
    """The elements Add offers in a list, following the build's integrity rules: level `question`,
    `part`, `sub` (a group's sub-question: one answer), `intro` (a group's, no answer space) or
    `essay` (a long question's text: no answer space). An item with multiple choice
    takes no other answer space; one with written answer space no multiple choice; a question
    with parts only text and parts; parts only in a question; a note only with multiple choice."""
    if level in ("essay", "intro"):   # a long question's text, a group's intro
        return ["text", "typst"]
    if level == "sub":   # a sub-question: its one answer, the text around it
        if _holds(els, CHOICE, "choices|checkboxes"):
            return ["text", "note", "typst"]
        return ["text", "typst"] if _holds(els, WRITTEN, "answer|blank|sketch") else \
            ["text", *WRITTEN, *CHOICE, "typst"]
    if level == "question" and _holds(els, ("part",), "part"):
        return ["text", "part", "typst"]
    if _holds(els, CHOICE, "choices|checkboxes"):
        return ["text", "note", "typst"]
    if _holds(els, WRITTEN, "answer|blank|sketch"):
        return ["text", *WRITTEN, "typst"]
    return ["text", *WRITTEN, *CHOICE] + (["part"] if level == "question" else []) + ["typst"]


def element_problems(els: list["Element"]) -> list[str]:
    """What keeps the elements from being saved (the forms' problems), parts included."""
    out = []
    for e in els:
        if e.kind == "part":
            out += [f"part {p}" for p in element_problems(e.children or [])]
        elif e.kind in CHOICE or e.kind == "blanks":
            form = element_form(e)
            out += form_problems(form) if form else []
    return out


# -- question groups (plan/11-editor.md, "Question groups") ---------------------------------

ANSWERS = WRITTEN + CHOICE
SUB_TYPES = {"blanks": "Short answers", "answer": "Open question", "sketch": "Drawing",
             "choices": "Multiple choice", "checkboxes": "Mark all that apply"}


@dataclass
class Sub:
    """A sub-question of a group: its elements (its text, its answer, a note, Typst), its points
    (as written, None if not given), and the `#part` it was read from (written as it was until
    the sub-question is edited; None for a plain question's only one)."""
    els: list[Element]
    max: str | None = None
    weight: str | None = None
    bonus: str | None = None
    part: Element | None = None
    edited: bool = False

    def kind(self) -> str | None:
        """Its type: the kind of its first answer element (SUB_TYPES), None without one."""
        return next((e.kind for e in self.els if e.kind in ANSWERS), None)


def group(f: dict) -> tuple[list[Element], list[Sub]] | None:
    """A question's fields (`fields`) as a group: the intro (the elements before the first part)
    and the sub-questions (each part; a plain question with answer space or points is one, its
    points the question's; without either, none). None if it isn't one: a long question, or
    something other than parts after the first part."""
    if f["long"]:
        return None
    els = elements(f["body"])
    first = next((i for i, e in enumerate(els) if e.kind == "part"), None)
    if first is None:
        if f["max"] or f["weight"] or any(e.kind in ANSWERS for e in els):
            return [], [Sub(els, f["max"], f["weight"], f["bonus"])]
        return els, []
    if any(e.kind != "part" for e in els[first:]):
        return None
    subs = [Sub(e.children or [], **part_fields(e), part=e) for e in els[first:]]
    return els[:first], subs


def write_group(intro: list[Element], subs: list[Sub]) -> tuple[str, dict]:
    """The body and the question's points from a group: every sub-question a part, with its
    points (a question's only part is printed without its letter); the question has none. A
    plain question read and not edited is written back as it was."""
    if len(subs) == 1 and subs[0].part is None and not subs[0].edited:
        s = subs[0]
        return write_elements(intro + s.els), {"max": s.max, "weight": s.weight, "bonus": s.bonus}
    parts = []
    for s in subs:
        if s.part is None or s.edited:
            args = ", ".join(f"{k}: {v}" for k, v in (("max", s.max), ("weight", s.weight), ("bonus", s.bonus))
                             if v is not None)
            s.part = Element("part", "", s.part.before if s.part else 0, args, s.els)
            refresh_part(s.part)
            s.edited = False
        parts.append(s.part)
    return write_elements(intro + parts), {"max": None, "weight": None, "bonus": None}


def new_sub(kind: str) -> Sub:
    """A new sub-question of that type: an empty text, its answer; 1 point, weight 1."""
    return Sub([Element("text", ""), new_element(kind)], "1", "1", edited=True)


# -- highlighting (the Source view) --------------------------------------------------------

NUMBER = re.compile(r"\d+(?:\.\d+)?(?:cm|mm|pt|em|in|deg|fr|%)?\b")
CONSTANTS = {"true", "false", "none", "auto"}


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
