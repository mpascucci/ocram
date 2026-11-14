"""Sub-questions and free content (text, table, image, code, space): read and written as cards."""

import csv
import io
import re
import textwrap
from dataclasses import dataclass
from pathlib import Path

from .args import _named, _named_args, _set_arg, dedent, indent, split_args
from .scan import EditorError, _code, _hash, _line_end, _markup
from .text import GAP_CLOSE, GAP_OPEN, all_gaps, escape, gaps_text, unescape


def delimiters(sub: "Sub") -> tuple[str, str]:
    """The pair that marks a gap in the code blocks of a fill-gaps (`gap-delimiters:`, written
    as two plain strings), else the default."""
    m = re.fullmatch(r'\(\s*"([^"\\]+)"\s*,\s*"([^"\\]+)"\s*\)', (sub.arg("gap-delimiters") or "").strip())
    return (m[1], m[2]) if m else (GAP_OPEN, GAP_CLOSE)


# -- sub-questions and free content (plan/12-typst-syntax.md) -------------------------------

TYPES = {"multiple-choice": "Multiple choice", "fill-gaps": "Fill the gaps", "open-question": "Open question",
         "drawing": "Drawing"}
POINTS = ("error-budget", "weight", "bonus", "skip")
OWN_ARGS = {"multiple-choice": ("columns", "size"), "fill-gaps": ("gap-delimiters",),
            "open-question": ("lines", "ruled", "pages", "grid", "separate-sheet"),
            "drawing": ("height", "pages", "grid", "image", "separate-sheet")}
# the arguments of the answer space, refused with separate-sheet: true (cleared when it is ticked)
SPACE_ARGS = {"open-question": ("lines", "ruled", "pages", "grid"), "drawing": ("height", "pages", "grid", "image")}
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
        target.write_bytes((Path(__file__).parent.parent / "templates" / "placeholder.svg").read_bytes())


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
