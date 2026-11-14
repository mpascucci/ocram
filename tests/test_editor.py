"""The exam editor's parser (ocram/editor.py, plan/12-typst-syntax.md, stage 1a-2): blocks written
back byte for byte, broken files as raw blocks with their reason, the question model."""

from pathlib import Path

import pytest

from ocram import editor as E
from ocram.examfolder import TEMPLATE

DATA = Path(__file__).parent / "data"
HEAD = '#import "build/omr.typ": *\n#show: exam.with(course: "C")\n\n'


def q(title: str, body: str = "#open-question[Why?][Because.]") -> str:
    return f'#question-block(title: "{title}")[\n  {body}\n]\n\n'


def shown(text: str) -> list[tuple[str, str]]:
    """The blocks but blank lines and the header: (kind, its title or reason)."""
    blocks = E.parse(text)
    assert E.write(blocks) == text
    return [(b.kind, E.fields(b)["title"] if b.kind == "question" else b.reason)
            for b in blocks if b.kind not in ("glue", "header")]


@pytest.mark.parametrize("path", [TEMPLATE, DATA / "midterm_CP1-Fall2026.typ"], ids=["template", "test exam"])
def test_round_trip(path):
    """Every question of the template and of the test exam is a card, its items written back as
    they were; the kinds the cards show."""
    text = path.read_text(encoding="utf-8")
    blocks = E.parse(text)
    assert E.write(blocks) == text
    assert not [b for b in blocks if b.reason]
    for b in blocks:
        if b.kind == "question":
            f = E.fields(b)
            items = E.group(f)
            assert E.write_group(items) == f["body"]
            assert all(it.readable for it in items if isinstance(it, E.Sub))
    if path == TEMPLATE:
        kinds = [E.kind(b) for b in blocks if b.kind == "question"]
        assert kinds == ["Multiple choice", "Mark all that apply", "Group of 3", "Group of 3", "Group of 2",
                         "Open question", "Drawing", "Essay"]


def test_unclosed_bracket_spreads():
    """A bracket never closed: its question and every one after it raw, each a block of its own."""
    text = HEAD + q("A") + q("B", "#open-question[Why?[Because.]") + q("C") + q("D")
    assert shown(text) == [("question", "A"), ("raw", "line 8: '[' is not closed"),
                           ("raw", "inside what line 8 leaves open (never closed): fix line 8 first"),
                           ("raw", "inside what line 8 leaves open (never closed): fix line 8 first")]


def test_bracket_closed_later():
    """A bracket that closes only in a later question: cards again after it."""
    text = HEAD + q("A", "#open-question[Why?[Because.]") + q("B") + q("C", "#open-question[Why?][Because.]]") + q("D")
    inside = "inside what line 4 leaves open (closed only at line 14): fix line 4 first"
    assert shown(text) == [("raw", "line 4: '[' is not closed"), ("raw", inside), ("raw", inside), ("question", "D")]


def test_local_problems():
    """A stray ']', text after a question's ']', a string not closed on its line: that block
    only; a question without its block, or with two."""
    text = (HEAD + q("A") + "Some text ] here\n\n" + q("B").replace("]\n\n", "] more\n\n")
            + '#question-block(title: "C)[\n  #open-question[Why?][Because.]\n]\n\n'
            + '#question-block(title: "E")\n\n' + '#question-block(title: "F")[x][y]\n\n' + q("G"))
    assert shown(text) == [
        ("question", "A"), ("raw", "line 8: unexpected ']'"),
        ("raw", "text after the closing ']' of the #question-block: put it on a line of its own"),
        ("raw", "line 14: a string is not closed"),
        ("raw", "#question-block(title: ...) needs its [...] block of sub-questions"),
        ("raw", "#question-block takes one [...] block, its sub-questions"), ("question", "G")]


def test_broken_header():
    """A problem before the end of the header: the Source view (EditorError)."""
    with pytest.raises(E.EditorError, match="line 1: '\\(' is not closed"):
        E.parse('#show: exam.with(course: "C"\n' + q("A"))
    with pytest.raises(E.EditorError, match="line 1: '\\(' is not closed"):
        E.parse('#let x = (1, 2\n#show: exam.with(course: "C")\n' + q("A"))


def test_plain_raw_and_comments():
    """Typst code between questions is one free block (free content at the root); the comment just
    above a question goes with it; a page break and a section."""
    text = HEAD + "#let x = 1\n#let y = [two\nlines]\n\n// about A\n" + q("A") + "#pagebreak()\n\n= Part 2\n\n" + q("B")
    assert shown(text) == [("free", ""), ("question", "A"), ("pagebreak", ""), ("section", ""), ("question", "B")]
    assert E.question(next(b for b in E.parse(text) if b.kind == "question")).comment == "// about A\n"


def test_free_content_at_root():
    """Free content at the root: the lines after a section, blank lines between them included, one
    free block whose boxes are a question's free content (written back as read, and after an edit);
    a sub-question outside a #question-block stays raw with the reason."""
    run = "Create one script named Full-Name.py.\n\n#table(columns: 2, [a], [b])\n"
    text = HEAD + "= Part 2\n\n" + run + "\n" + q("A") + "\n#open-question[Why?][Because.]\n"
    blocks = E.parse(text)
    assert E.write(blocks) == text
    assert [(b.kind, b.reason) for b in blocks if b.kind != "glue"][1:] == [
        ("section", ""), ("free", ""), ("question", ""),
        ("raw", "a sub-question outside a #question-block: put it inside one")]
    free = next(b for b in blocks if b.kind == "free")
    assert free.text == run
    items = E.free_items(free)
    assert [it.kind for it in items] == ["typst"] and E.write_free(items, free.text) == run
    items.append(E.Element("text", "Use *Python* 3."))
    assert E.write_free(items, free.text) == run.rstrip("\n") + "\n" + E.BOX_DELIMITER + "\nUse *Python* 3.\n"
    assert E.write_free([], free.text) == ""
    raw = next(b for b in blocks if b.reason == E.OUTSIDE)
    wrapped = E.wrap(raw)
    assert wrapped.text == '#question-block(title: "Question")[\n  #open-question[Why?][Because.]\n]\n'
    assert [b.kind for b in E.parse(HEAD + wrapped.text) if b.kind != "glue"][1:] == ["question"]


def test_items_and_free_content():
    """A body as items: free content (text, Typst) before and between sub-questions, the blank
    lines kept; a sub-question the forms can't read is kept as written."""
    body = ("Consider `x`.\n\n#multiple-choice[Pick][\n  - a\n  - #correct[b]\n]\n#table(columns: 2)[a][b]\n\n"
            "Some more.\n#open-question(lines: 3, colour: red)[Why?][Because.]")
    items = E.group({"body": body})
    assert [(type(it).__name__, it.kind if isinstance(it, E.Element) else it.func, it.before) for it in items] == [
        ("Element", "text", 0), ("Sub", "multiple-choice", 1), ("Element", "typst", 0), ("Sub", "open-question", 0)]
    assert items[1].blocks == ["Pick", "- a\n- #correct[b]"] and not items[1].multi
    assert not items[3].readable   # an argument #open-question doesn't take
    assert E.write_group(items) == body


def test_box_delimiter():
    """Two boxes of free content with nothing between them are written with BOX_DELIMITER between
    them and read back as two; the line is a cut only between two runs of free content (inside
    brackets, first, or before a sub-question, it is free content); the blank lines kept."""
    d = E.BOX_DELIMITER
    body = E.write_group([E.Element("text", "Hello *you*."), E.Element("typst", "#v(1em)"), E.Element("text", "")])
    assert body == f"Hello *you*.\n{d}\n#v(1em)"
    assert [(it.kind, it.text) for it in E.group({"body": body})] == [("text", "Hello *you*."), ("typst", "#v(1em)")]
    for body in (f"A\n\n{d}\n\n\nB", f"A\n{d}\n#open-question[x][y]", f"{d}\nA", f"#table(\n{d}\n)\nB"):
        assert E.write_group(E.group({"body": body})) == body, body
    assert [it.kind for it in E.group({"body": f"A\n\n{d}\n\n\nB"})] == ["text", "text"]
    assert [type(it).__name__ for it in E.group({"body": f"A\n{d}\n#open-question[x][y]"})] == ["Element", "Sub"]
    assert len(E.group({"body": f"#table(\n{d}\n)\nB"})) == 1


def test_strip_trailing():
    """Edited fields are written without the spaces at the end of their lines and the blank lines
    at their end (indentation kept); a box not edited is written as read."""
    assert E.strip_trailing("a  \n  - b \t\n\n\n") == "a\n  - b"
    sub = E.new_sub("open-question")
    sub.blocks = ["Why?  \n", "Because. \n\n"]
    assert sub.write() == "#open-question[Why?][Because.]"
    box = E.Element("typst", "#v(1em)  \n\n")
    assert box.write() == box.text
    box.edited = True
    assert box.write() == "#v(1em)"

def test_skipped_box():
    """A skipped box (Typst, or Text read back as Text): SKIPPED_BOX then its lines commented ("// ", "//" if empty), read back
    as a skipped box (first, between two boxes, before a sub-question); a delimiter after it
    when a box follows; hand-written variants kept byte for byte."""
    s, d = E.SKIPPED_BOX, E.BOX_DELIMITER
    items = [E.Element("text", "A"), E.Element("typst", "#v(1em)\n\n// c", skipped=True), E.Element("typst", "#v(2em)")]
    body = E.write_group(items)
    assert body == f"A\n{s}\n// #v(1em)\n//\n// // c\n{d}\n#v(2em)"
    assert [(it.kind, it.skipped, it.text) for it in E.group({"body": body})] == [
        ("text", False, "A"), ("typst", True, "#v(1em)\n\n// c"), ("typst", False, "#v(2em)")]
    for body in (f"#open-question[x][y]\n{s}\n// #table(columns: 2,\n//   [x], [y])\n#open-question[x][y]",
                 f"{s}\n// #v(1em)\nIntro.", f"Intro.\n\n{s}\n// #v(1em)\n\nMore.", f"{s}\n// a\n{d}\n// b"):
        assert E.write_group(E.group({"body": body})) == body, body
    items = E.group({"body": f"#open-question[x][y]\n{s}\n// #v(1em)\n#open-question[x][y]"})
    assert [type(it).__name__ for it in items] == ["Sub", "Element", "Sub"] and items[1].skipped
    items[1].skipped = False
    assert E.write_group(items) == "#open-question[x][y]\n#v(1em)\n#open-question[x][y]"
    items = E.group({"body": f"{s}\n// Some *text*.\n#open-question[x][y]"})   # a skipped Text box
    assert (items[0].kind, items[0].skipped, items[0].text) == ("text", True, "Some *text*.")
    items[0].skipped = False
    assert E.write_group(items) == "Some *text*.\n#open-question[x][y]"


def test_sub_edited():
    """A sub-question edited: written from its arguments and blocks; options and gaps as forms."""
    body = '#multiple-choice(weight: 2)[Which?][\n  - `int`\n  - #correct[`num`]\n][\n  A comment.\n]'
    (sub,) = E.group({"body": body})
    assert sub.label() == "Multiple choice" and E.options_form(sub.blocks[1]) == [("`int`", False), ("`num`", True)]
    sub.set_arg("error-budget", "2")
    sub.set_arg("weight", None)
    sub.blocks[1] = E.options_text([("`int` #1", True), ("[none]", True)])
    assert E.write_group([sub]) == ('#multiple-choice(error-budget: 2)[Which?][\n  - #correct[`int` \\#1]\n'
                                    '  - #correct[\\[none\\]]\n][A comment.]')
    fill = '#fill-gaps(weight: 3)[Write the value.\n  + `7 // 2` #blank[`3`]\n]'
    (gaps,) = E.group({"body": fill})
    assert E.gaps_text(gaps.blocks[0]) == "Write the value.\n+ `7 // 2` <<`3`>>"
    gaps.blocks[0], gaps.edited = E.gaps_body("Write #1:\n+ `a[0]` << `1` >>\n+ `<<x>>` <<[20, 30]>> and <<a[0]>>"), True
    assert E.write_group([gaps]) == ("#fill-gaps(weight: 3)[\n  Write \\#1:\n  + `a[0]` #blank[`1`]\n"
                                     "  + `<<x>>` #blank[[20, 30]] and #blank[a[0]]\n]")


def test_gaps_field():
    """The fill-gaps card's field: `gaps_text` and `gaps_body` read each other back on the
    template and the test exam; more than light markup, or a gap `<<...>>` can't show, stays
    Typst (None); a `<<` not closed can't be written; code blocks kept as written, their gaps
    counted (the question's `gap-delimiters`)."""
    for path in (Path(E.__file__).parent.parent / "templates/exam-template.typ", DATA / "midterm_CP1-Fall2026.typ"):
        subs = [it for b in E.parse(path.read_text(encoding="utf-8")) if b.kind == "question"
                for it in E.group(E.fields(b)) if isinstance(it, E.Sub) and it.func == "fill-gaps"]
        assert subs
        for sub in subs:
            text = E.gaps_text(sub.blocks[0])
            assert text is not None and E.gaps_text(E.gaps_body(text)) == text   # a wrapped line of the source reads as a space
    assert E.gaps_text("#blank[`x`] and #blank[[1, [2]]]") == "<<`x`>> and <<[1, [2]]>>"
    for typst in ("#blank(width: 2cm)[x]", "#blank[a>>]", "a \\<\\< b #blank[x]", "#emph[a] #blank[x]"):
        assert E.gaps_text(typst) is None, typst
    with pytest.raises(ValueError, match="gap not closed"):
        E.gaps_body("an <<open gap")
    sub = E.new_sub("fill-gaps")
    assert E.gaps_text(sub.blocks[0]) == "This is a <<small>> gap.\n+ A gap at the end of a list item: <<line>>"
    assert E.sub_problems(sub) == []
    sub.blocks[0] = E.gaps_body("an <<>> empty gap")
    assert E.sub_problems(sub) == ["has a gap without an answer"]
    sub.blocks[0] = E.gaps_body("no gap")
    assert E.sub_problems(sub) == ["needs at least one gap: <<answer>>"]
    code = "Complete:\n```python\nfor i in <<range>>(3):\n    x = [[1]] >> 1\n```"
    assert E.gaps_body(code) == code.replace("\\", "") and E.gaps_text(E.gaps_body(code)) == code
    sub.blocks[0] = E.gaps_body(code)
    assert E.all_gaps(code) == ["range"] and E.sub_problems(sub) == []
    sub.set_arg("gap-delimiters", '("[[", "]]")')
    assert E.delimiters(sub) == ("[[", "]]") and E.all_gaps(code, E.delimiters(sub)) == ["1"]
    sub.blocks[0] = E.gaps_body("```\nx = 1 << 2\n```")
    sub.set_arg("gap-delimiters", None)
    assert E.sub_problems(sub) == ["has a gap in the code not closed on its line: '<<' without '>>' (line 2)"]
    (custom,) = E.group({"body": '#fill-gaps(gap-delimiters: ("{{", "}}"))[\n  ```\n  x = {{1}}\n  ```\n]'})
    assert custom.readable and E.delimiters(custom) == ("{{", "}}")


def test_sub_problems():
    """What Save refuses: options without a correct one or without text, a blank without an
    answer, pages: with other sub-questions. The shape of a multiple choice follows its correct
    options (one: one answer, two or more: mark all that apply), never refused."""
    choice = E.new_sub("choice")
    assert E.sub_problems(choice) == ["has an option without text"]
    choice.blocks[1] = E.options_text([("a", False), ("b", False)])
    assert E.sub_problems(choice) == ["has no correct option"]
    choice.blocks[1] = E.options_text([("a", True), ("b", False)])
    assert E.sub_problems(choice) == [] and not choice.multi and choice.label() == "Multiple choice"
    choice.blocks[1] = E.options_text([("a", True), ("b", True)])
    assert E.sub_problems(choice) == [] and choice.multi and choice.label() == "Mark all that apply"
    assert list(E.SUB_TYPES) == ["choice", "fill-gaps", "open-question", "drawing"]
    essay = E.new_sub("open-question")
    essay.set_arg("pages", "1")
    assert essay.label() == "Essay" and E.sub_problems(essay, alone=False) == ["has pages: but isn't alone in its question"]


def test_set_fields():
    """The title and skip of a question changed, the other arguments and the body kept."""
    (block,) = [b for b in E.parse(HEAD + q("A")) if b.kind == "question"]
    out = E.set_fields(block, title='Say "hi"', skip="true")
    assert out.text.startswith('#question-block(title: "Say \\"hi\\"", skip: true)[\n  #open-question')
    assert E.skipped(out) and not E.skipped(E.set_fields(out, skip=None))
    assert E.set_fields(block, body="#drawing[A][B]").text == '#question-block(title: "A")[\n  #drawing[A][B]\n]\n'


def test_gap_marks():
    """The colours of the fill-gaps field: each gap's delimiters and answer, inline code and math
    (no gap there), the gaps of code blocks, a << never closed to the end of its line."""
    text = "A `x<<1>>` is <<a[0]>> and $<<y>>$ <<ok>>\n+ then <<bad\nnext"
    assert [(text[a:b], c) for a, b, c in E.gap_marks(text)] == [
        ("`x<<1>>`", "raw"), ("<<", "gap-bracket"), ("a[0]", "gap-answer"), (">>", "gap-bracket"),
        ("$<<y>>$", "math"), ("<<", "gap-bracket"), ("ok", "gap-answer"), (">>", "gap-bracket"),
        ("<<bad", "gap-error")]
    assert E.gap_marks("<<>>") == [(0, 2, "gap-bracket"), (2, 4, "gap-bracket")]   # an empty gap: no answer
    code = "```\nx = <<1>> << 2\n```"
    assert [(code[a:b], c) for a, b, c in E.gap_marks(code)] == [
        (code, "raw-block"), ("<<", "gap-bracket"), ("1", "gap-answer"), (">>", "gap-bracket"), ("<< 2", "gap-error")]


def test_unmatched_brackets():
    """The brackets without a partner: nesting checked, ( ) and { } in markup only after a #
    expression (prose parentheses are text), strings, raw text, math, comments and escapes
    skipped; none in the template, the test exam or the style."""
    cases = {"#f(a, [b])": [], "#f(a]": [2, 4], "Prose (a smile :) and 1) item.": [],
             "#table(columns: 2, [x], [y]": [6], "#let x = (1, 2\nText": [9], "#if true { [a] } else { [b] }": [],
             "`(]` and $(a, b]$": [], '#f("(")': [], "a ] b": [2], "#{ let x = (1 }": [11],
             "// (in a comment\nok": [], "\\[ escaped": [], "#f([a)]": [2], '#image("x.png").width': []}
    for text, found in cases.items():
        assert E.unmatched_brackets(text) == found, text
    for path in (TEMPLATE, DATA / "midterm_CP1-Fall2026.typ", Path(E.__file__).parent.parent / "typst" / "omr.typ"):
        assert E.unmatched_brackets(path.read_text(encoding="utf-8")) == [], path


def test_image_card():
    """An image as the image card writes it (#image-style around an #image, the arguments not
    default) reads back as an image box; any other image is a Typst box; a skipped one stays an
    image."""
    images = [E.Image(), E.Image(show_caption=False), E.Image("images/tree-2.png", 30, "left", "A *tree* [1]", False),
              E.Image("images/a.svg", 100, "right", "Fig"), E.Image(caption="c")]
    for im in images:
        text = E.image_text(im)
        assert E.image_form(text) == im and E.free_kind(text) == "image"
    # shown without a caption: "Figure 1" alone (caption: auto); hidden without one: no argument
    assert E.image_text(E.Image()) == '#image-style(caption: auto)[#image("images/placeholder.svg", width: 50%)]'
    assert E.image_text(E.Image(show_caption=False)) == '#image-style[#image("images/placeholder.svg", width: 50%)]'
    for other in ('#image("a.png")', '#image-style[#image("a.png", width: 5cm)]',
                  '#image-style(position: "top")[#image("a.png", width: 50%)]',
                  '#image-style(show-caption: false)[#image("a.png", width: 50%)]'):
        assert E.image_form(other) is None and E.free_kind(other) == "typst"
    body = E.image_text(images[1])
    text = HEAD + '#question-block(title: "Q")[\n  ' + body + '\n  #open-question[x][y]\n]\n'
    q = next(b for b in E.parse(text) if b.kind == "question")
    (el,) = [it for it in E.group(E.fields(q)) if isinstance(it, E.Element)]
    assert el.kind == "image" and E.write(E.parse(text)) == text


def test_table_card():
    """A table as the table card writes it (#table-style around a #table, the arguments not
    default) reads back as a table box with its style and caption; any other table is a Typst
    box; a skipped table stays a table; a new table takes the last table's style."""
    rows = [["Name", "Type"], ["`x`", "int"], ["a [b] c", ""]]
    tables = [E.Table(rows), E.Table(rows, header=False, caption="Results"),
              E.Table(rows, caption="Results: *x* [1]", show_caption=False, first_column=True, borders="grid",
                      stripes=False, header_colour=True, width="full", position="left", size="small",
                      spacing="compact", align="right")]
    for t in tables:
        text = E.table_text(t)
        assert E.table_form(text) == t
        assert [it.kind for it in E.group({"body": f"Intro.\n{E.BOX_DELIMITER}\n{text}"})] == ["text", "table"]
    assert E.table_text(tables[0]).splitlines()[:3] == [
        "#table-style(caption: auto)[", "#table(columns: 2,", "  table.header([*Name*], [*Type*]),"]
    assert E.table_text(tables[1]).splitlines()[0] == "#table-style(caption: [Results])["
    assert E.table_text(tables[2]).splitlines()[:2] == [
        '#table-style(caption: [Results: *x* \\[1\\]], show-caption: false, first-column: true, borders: "grid", '
        'stripes: false, header-colour: true, position: "left", size: "small", spacing: "compact", align: "right")[',
        "#table(columns: (1fr,) * 2,"]
    for other in ("#table(columns: 2, [a], [b])", "#table(columns: 2,\n  [a], [b],\n)",
                  "#table-style(caption: auto)[\n#table(columns: 2,\n  [#v(1em)], [b],\n)\n]",
                  "#table-style(caption: auto)[\n#table(columns: 2,\n  [a], [b], [c],\n)\n]",
                  '#table-style(caption: auto, borders: "dotted")[\n#table(columns: 1,\n  [a],\n)\n]',
                  '#table-style(borders: "grid")[\n#table(columns: 1,\n  [a],\n)\n]',   # no caption argument
                  '#table-style(caption: auto, stripes: true)[\n#table(columns: 1,\n  [a],\n)\n]'):   # a default written
        assert E.table_form(other) is None and E.free_kind(other) == "typst", other
    box = E.Element("table", E.table_text(tables[1]), skipped=True)
    assert [(it.kind, it.skipped) for it in E.group({"body": box.write()})] == [("table", True)]
    body = "\n\n".join([E.table_text(tables[2]), E.BOX_DELIMITER, E.table_text(tables[0]), "#open-question[x][y]"])
    blocks = E.parse(f'#question-block(title: "T")[\n{body}\n]\n\n#question-block(title: "U")[\n'
                     f'{E.table_text(tables[2])}\n#open-question[x][y]\n]\n')
    assert E.last_table(blocks).style() == tables[2].style()
    assert E.last_table(blocks[:1]) == tables[0] and E.last_table([]) is None


def test_table_paste_and_copy():
    """Cells copied from a spreadsheet (tabs, Excel's quotes, Windows line breaks) paste as a
    block from a cell, the grid growing (at most MAX_TABLE_COLUMNS columns); Copy gives
    tab-separated lines that paste back the same."""
    grid = [["a", "b"], ["c", "d"]]
    assert E.paste_block(grid, 1, 1, 'x\ty\r\n"p\nq"\t r \r\n') == [["a", "b", ""], ["c", "x", "y"], ["", "p q", "r"]]
    assert grid == [["a", "b"], ["c", "d"]]                            # not changed in place
    assert E.paste_block(grid, 0, 0, "x\n\ny\n") == [["x", "b"], ["", "d"], ["y", ""]]   # an empty line: a row
    assert E.paste_block([[""]], 0, 0, "1\t2\t3\n4") == [["1", "2", "3"], ["4", "", ""]]   # Paste: the whole table
    wide = E.paste_block([["", ""]], 0, 1, "\t".join(map(str, range(30))))
    assert len(wide[0]) == E.MAX_TABLE_COLUMNS and wide[0][1:3] == ["0", "1"]
    rows = [["Name", "*bold* `x`"], ["", "a\tb"]]
    assert E.table_tsv(rows) == "Name\t*bold* `x`\n\ta b\n"
    assert E.paste_block([[""]], 0, 0, E.table_tsv(rows)) == [["Name", "*bold* `x`"], ["", "a b"]]


def test_header_args():
    """The header card's fields: one argument set, removed (with its line and comment) or added
    after the one before it; the rest byte for byte."""
    from ocram.examfolder import TEMPLATE
    head = E.parse(TEMPLATE.read_text(encoding="utf-8"))[0].text
    args = E.header_args(head)
    assert list(args) == [a for a in E.HEADER_ARGS if a not in ("date", "code-language", "session")] and args["instructions"].written == "auto"
    dated = E.set_header_arg(head, "date", '"2026-12-15"')   # after the running header, before the date's comment
    assert '  short: "@SHORT@",                // running header text\n  date: "2026-12-15",\n  // date:' in dated
    assert E.header_fields(dated)["date"] == "2026-12-15"
    changed = E.set_header_arg(head, "title", '"Final"')
    assert changed == head.replace('"@TITLE@ · @TERM@"', '"Final"')
    removed = E.set_header_arg(head, "short", None)
    assert "short" not in removed and "running header text" not in removed
    assert removed.replace('\n  course-code', '') != removed   # the next lines kept
    back = E.set_header_arg(removed, "short", '"S"')
    assert '  title: "@TITLE@ · @TERM@",\n  short: "S",\n  // date: "2026-12-15"' in back
    assert E.set_header_arg('#show: exam.with(course: "a")\n', "title", '"T"') == '#show: exam.with(course: "a", title: "T")\n'
    assert E.set_header_arg('#show: exam.with(title: "a")\n', "course", '"C"') == '#show: exam.with(course: "C", title: "a")\n'
    assert E.set_header_arg('#show: exam.with()\n', "course", '"C"') == '#show: exam.with(course: "C")\n'
    assert E.set_header_arg('#show: exam.with(course: "a", title: "b")\n', "course", None) == '#show: exam.with(title: "b")\n'
    assert E.set_header_arg('#show: exam.with(\n  course: "a"\n)\n', "title", '"b"') == \
        '#show: exam.with(\n  course: "a",\n  title: "b",\n)\n'
    assert E.header_string(E.header_args('#show: exam.with(course: "a" + "b")')["course"]) is None
    assert E.header_args('#show: exam.with(course: "a"') is None


def test_instructions_form():
    """The instructions: default, none, extra rules, own text; anything else Typst (None)."""
    def form(w):
        return E.instructions_form(E.HeaderArg("instructions", w, 0, 0, 0))
    assert form("auto") == E.Instructions() and E.instructions_form(None) == E.Instructions()
    assert form("none") == E.Instructions("none")
    assert form("[Open *book*.]") == E.Instructions("own", "Open *book*.")
    assert form("default-instructions[Calculators.][No phones.]") == E.Instructions("extra", "Calculators.\nNo phones.")
    assert form("default-instructions([a])") is None and form("my-rules") is None
    for ins in (E.Instructions("none"), E.Instructions("own", "A #1 rule"), E.Instructions("extra", "A\nB")):
        assert form(E.instructions_text(ins)) == ins
    assert E.instructions_text(E.Instructions("extra", "  \n")) == "auto"


def test_new_sub_points():
    """A new sub-question with the editor's default points: written before its own arguments."""
    assert E.new_sub("open-question").write() == "#open-question[][]"
    assert E.new_sub("open-question", "3", "2").write() == "#open-question(error-budget: 3, weight: 2)[][]"
    assert E.new_sub("drawing", "", "2").write().startswith("#drawing(weight: 2, height: 6cm)")


def test_separate_sheet_argument():
    """separate-sheet: on #open-question and #drawing is read by the forms (not on the other kinds);
    SPACE_ARGS, cleared when it is ticked, are the arguments the style refuses with it."""
    body = ("#open-question(separate-sheet: true)[Why?][Because.]\n#drawing(separate-sheet: true)[Draw.][A tree.]\n"
            "#fill-gaps(separate-sheet: true)[a #blank[b]]")
    items = E.group({"body": body})
    assert [it.readable for it in items] == [True, True, False]
    sub = E.group({"body": "#open-question(lines: 3, ruled: false)[Why?][Because.]"})[0]
    for key in E.SPACE_ARGS["open-question"]:
        sub.set_arg(key, None)
    sub.set_arg("separate-sheet", "true")
    assert sub.write() == "#open-question(separate-sheet: true)[Why?][Because.]"


def test_merge_questions():
    """Merge up / down: two adjacent questions become one (the upper one's title and arguments, its
    items then the lower one's); none across a section, nor at the ends."""
    body = ('#question-block(title: "One")[\n  Intro.\n  #open-question[A?][a]\n]\n\n'
            '#question-block(title: "Two")[\n  #drawing[B?][b]\n]\n\n= Part 2\n\n'
            '#question-block(title: "Three")[\n  #open-question[C?][c]\n]\n')
    blocks = E.parse(HEAD + body)
    q = [k for k, b in enumerate(blocks) if b.kind == "question"]
    assert E.merge_target(blocks, q[0], -1) is None and E.merge_target(blocks, q[2], -1) is None   # a section between
    for k, step in ((q[0], 1), (q[1], -1)):
        merged = E.merge(blocks, k, step)
        questions = [b for b in merged if b.kind == "question"]
        assert len(questions) == 2 and E.fields(questions[0])["title"] == "One"
        assert E.write_group(E.group(E.fields(questions[0]))) == \
            "Intro.\n#open-question[A?][a]\n#drawing[B?][b]"
    assert E.merge(blocks, q[2], 1) == blocks


def test_headings_in_fields():
    """== Section and === Subsection stay markup in a field; a single = (the exam's sections) is escaped."""
    for text in ("== Section\nText", "=== Subsection", "a\n== B"):
        assert E.escape(text) == text and E.unescape(text) == text
    assert E.escape("= One") == "\\= One" and E.unescape("= One") is None
    assert E.escape("==x") == "\\==x" and E.unescape(E.escape("==x")) == "==x"


def test_line_breaks_in_free_text_fields():
    """With breaks, a newline between two lines of text is a Typst line break (a backslash at the line's
    end) and reads back; not beside a blank line, a list item, a heading, a block, nor at the end."""
    def esc(s):
        return E.escape(s, breaks=True)
    assert esc("a\nb") == "a\\\nb" and E.unescape("a\\\nb", breaks=True) == "a\nb"
    assert E.unescape("a\\\nb") is None   # not in the other fields
    assert E.escape("a\nb") == "a\nb"
    for same in ("a\n\nb", "a\n", "a\n\n", "\na", "- x\n- y", "- x\ntext", "text\n- x", "== H\ntext", "text\n== H",
                 "a\n```\ncode\n```\nb", "a `x\ny` b"):
        assert esc(same) == same, same
    for text in ("a\nb\nc", "a\\\nb", "one\ntwo\n\nthree\nfour", "x\n- y\nz\nw"):
        assert E.unescape(esc(text), breaks=True) == text, text


def test_markup_marks():
    """The look of a free-text field: bold and italic words (their marks dim), sections in bold, code and math
    as typed; a mark inside a word, or never closed, shows nothing."""
    def spans(text):
        return {(text[a:z], c) for a, z, c in E.markup_marks(text)}
    got = spans("A *bold* and _it_, snake_case, `a*b`, $x_1*2$.\n== Sec *b*\nno *close\n\nnext_ x")
    assert {("*bold*", "bold"), ("_it_", "italic"), ("`a*b`", "raw"), ("$x_1*2$", "math"), ("== Sec *b*", "sec"),
            ("==", "dim"), ("*b*", "bold")} <= got
    assert not any(t.startswith("*close") or t.startswith("_case") for t, _ in got)
    assert spans("```\n== no\n```") == {("```\n== no\n```", "raw-block")}


def test_blank_question_from_a_template_one():
    """A question added from the + menu: its title and points kept, the texts, the options' texts and the
    solutions emptied (the template's one example per kind stays the source of the kinds)."""
    q = next(b for b in E.parse(TEMPLATE.read_text(encoding="utf-8"))
             if b.kind == "question" and E.fields(b)["title"] == "Mark all that apply")
    new = E.blank(q)
    sub = next(it for it in E.group(E.fields(new)) if isinstance(it, E.Sub))
    assert E.fields(new)["title"] == "Mark all that apply" and sub.arg("weight") == "3"
    options = E.options_form(sub.blocks[1])
    assert sub.blocks[0] == "" and [right for _, right in options].count(True) == 3
    assert all(not text for text, _ in E.options_form(sub.blocks[1]))
    assert len([it for it in E.group(E.fields(new)) if isinstance(it, E.Sub)]) == 1


def test_gaps_field_line_breaks():
    """A newline between two lines of the fill-gaps text is a line break (a backslash), read back as a newline."""
    text = "First <<a>> line\nSecond line\n\nNew paragraph\n- item\n- item"
    body = E.gaps_body(text)
    assert body == "First #blank[a] line\\\nSecond line\n\nNew paragraph\n- item\n- item"
    assert E.gaps_text(body) == text


def test_listing_card():
    """A `#listing[```lang ... ```]` as the card writes it is a Listing card (kind `listing`); any other
    #listing (text around it, an argument, a ``` inside) stays Typst."""
    li = E.Listing("for i in range(3):\n    print(i)", "python")
    text = E.listing_text(li)
    assert text == "#listing[```python\nfor i in range(3):\n    print(i)\n```]"
    assert E.listing_form(text) == li and E.free_kind(text) == "listing"
    assert E.listing_form(E.listing_text(E.Listing())) == E.Listing("", "python")   # the new card: no code
    assert E.listing_form(E.listing_text(E.Listing("x", ""))) == E.Listing("x", "")
    for other in ("#listing[```python\nx\n```] and more", "#listing(x)[```python\nx\n```]", "#listing[```python\nx```]"):
        assert E.listing_form(other) is None and E.free_kind(other) == "typst", other


def test_space_card():
    """`#v(2.5cm)` as the card writes it is a Space card (kind `space`); other lengths stay Typst."""
    assert E.space_text(1.0) == "#v(1cm)" and E.space_text(2.5) == "#v(2.5cm)"
    assert E.space_form("#v(2.5cm)") == 2.5 and E.free_kind("#v(2.5cm)") == "space"
    for other in ("#v(1em)", "#v(1cm) text", "#v(0.50cm)", "#v(-1cm)"):
        assert E.space_form(other) is None and E.free_kind(other) != "space", other


def test_header_code_language():
    """`code-language:` is a header argument after the date: set, read back, removed; the style's default
    (python) is not written."""
    text = '#import "build/omr.typ": *\n\n#show: exam.with(\n  course: "C",\n  date: "2026-12-15",\n  course-code: "A1",\n)\n'
    new = E.set_header_arg(text, "code-language", E.quote("java"))
    assert E.header_fields(new)["code-language"] == "java"
    assert new.index("date:") < new.index("code-language:") < new.index("course-code:")
    assert E.set_header_arg(new, "code-language", None) == text
