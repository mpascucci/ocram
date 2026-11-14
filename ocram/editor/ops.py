"""A question block's fields and the operations on the list of blocks (insert, move, merge...)."""

from dataclasses import replace

from .args import _named_args, _set_arg, _unquote, dedent, indent, quote, split_args
from .cards import Element, Sub, Table, group, options_form, options_text, table_form, write_group
from .question import question
from .reader import _merge
from .scan import Block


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


def last_table(blocks: list) -> Table | None:
    """The last table card of the exam (its style for a new table), or None."""
    tables = [t for b in blocks if b.kind == "question"
              for it in group(fields(b)) if isinstance(it, Element) and it.kind == "table"
              and (t := table_form(it.text))]
    return tables[-1] if tables else None
