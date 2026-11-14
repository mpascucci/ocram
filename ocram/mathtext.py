"""Math in the question and solution texts, shown as MathML in the apps' pages.

The texts the build records write a formula between dollars, in Typst's math (`plain()` in
ocram/typst/omr.typ: `$sqrt(x) + a/b$`). Typst's HTML export turns it into MathML, which the
browsers draw themselves (no script, no font, offline). Each formula is compiled once: Read
does it for every text of the exam (`warm`, called by `read.load_items`), and the results are
kept in the store's `math` table; a formula found there is only looked up (`markdown`), one
that is not (a folder read before this existed) is compiled on first use and kept.

A dollar sign is a formula's delimiter only as in Pandoc: no space just inside it, and the
closing one not followed by a digit, so that "$5 and $6" stays as written. A formula Typst
can't compile stays as written too.
"""

import html
import re
import sqlite3
from collections.abc import Iterable

import typst

# `\$` is an escaped dollar (editor/text.py keeps it)
SPAN = re.compile(r"(?<![\\$])\$(?=[^\s$])([^$\n]*?[^\s$\\])\$(?![\d$])")

_PAGE = "#set page(width: auto, height: auto, margin: 0pt)\n"
_INLINE = re.compile(r"<p><math>(.*?)</math></p>", re.DOTALL)


def formulas(text: str) -> list[str]:
    """The formulas of a text (without their dollars), in order."""
    return [m.group(1) for m in SPAN.finditer(text or "")]


def _mathml(source: str) -> list[str] | None:
    """Typst's HTML of a document of paragraphs, one inline formula each: their MathML, or None
    if it doesn't compile or the count is wrong."""
    try:
        page = typst.compile(input=source.encode("utf-8"), format="html").decode("utf-8")
    except Exception:   # a Typst error: unclosed delimiter, unknown function...
        return None
    return [f"<math>{inner}</math>" for inner in _INLINE.findall(page)]


def compile_formulas(wanted: Iterable[str]) -> dict[str, str]:
    """formula → MathML ('' when Typst can't compile it: it stays as written). One document for
    all of them; if that fails, one by one."""
    wanted = list(dict.fromkeys(wanted))
    if not wanted:
        return {}
    done = _mathml(_PAGE + "\n\n".join(f"${f}$" for f in wanted))
    if done is not None and len(done) == len(wanted):
        return dict(zip(wanted, done))
    result = {}
    for f in wanted:
        one = _mathml(_PAGE + f"${f}$")
        result[f] = one[0] if one and len(one) == 1 else ""
    return result


def replace(text: str, rendered: dict[str, str]) -> str:
    """The text with each formula that has a MathML replaced by it, in a <span>: Markdown takes a
    line that starts with <math> for a block of HTML and loses the line breaks around it."""
    def sub(match: re.Match) -> str:
        mathml = rendered.get(match.group(1))
        return f"<span>{mathml}</span>" if mathml else match.group(0)
    return SPAN.sub(sub, text or "")


def html_line(db: sqlite3.Connection, text: str) -> str:
    """The text as HTML for `ui.html` (a one-line label): the text escaped, its formulas as MathML."""
    return html_text(text, lookup(db, [text]))


def lookup(db: sqlite3.Connection, texts: Iterable[str]) -> dict[str, str]:
    """formula → MathML for the formulas of the texts (compiled now if Read didn't; '' if Typst can't)."""
    texts = list(texts)
    warm(db, texts)
    return _known(db, list(dict.fromkeys(f for text in texts for f in formulas(text))))


def html_text(text: str, known: dict[str, str]) -> str:
    """The text escaped for HTML, its formulas replaced by their MathML in `known` (`lookup`)."""
    parts, last = [], 0
    for match in SPAN.finditer(text or ""):
        parts.append(html.escape(text[last:match.start()]))
        parts.append(known.get(match.group(1)) or html.escape(match.group(0)))
        last = match.end()
    parts.append(html.escape((text or "")[last:]))
    return "".join(parts)


def _known(db: sqlite3.Connection, wanted: list[str]) -> dict[str, str]:
    known = {}
    for i in range(0, len(wanted), 500):
        chunk = wanted[i:i + 500]
        for formula, mathml in db.execute(
                f"SELECT formula, mathml FROM math WHERE formula IN ({','.join('?' * len(chunk))})", chunk):
            known[formula] = mathml
    return known


def warm(db: sqlite3.Connection, texts: Iterable[str]) -> int:
    """Compile and keep the formulas of the texts that the `math` table doesn't have; how many."""
    wanted = list(dict.fromkeys(f for text in texts for f in formulas(text)))
    known = _known(db, wanted)
    missing = [f for f in wanted if f not in known]
    if missing:
        with db:
            db.executemany("INSERT OR REPLACE INTO math (formula, mathml) VALUES (?, ?)",
                           compile_formulas(missing).items())
    return len(missing)


def markdown(db: sqlite3.Connection, text: str) -> str:
    """The text for `ui.markdown` with its formulas as MathML (compiled now if Read didn't)."""
    wanted = list(dict.fromkeys(formulas(text)))
    if not wanted:
        return text
    warm(db, [text])
    return replace(text, _known(db, wanted))
