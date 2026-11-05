"""A question block taken apart (`Question`, `question`)."""

import re
from dataclasses import dataclass

from .scan import Block, _code, _markup


QUESTION = re.compile(r"[ \t]*#question-block(?=[(\[])")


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
