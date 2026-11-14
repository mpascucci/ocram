"""The exam's Typst source as blocks, for the exam editor (plan/11-editor.md, plan/12-typst-syntax.md).

`parse(text)` splits the source into blocks, in file order, and `write(blocks)` joins them
again: `write(parse(text)) == text` for every file, broken ones included. Blocks:

- `header`: everything up to the end of the `#show: exam.with(...)` line (not edited here);
- `section`: a level-1 heading line `= ...`;
- `question`: a well-formed top-level `#question-block(args)[body]` ending its line, with the
  `//` comment lines just above it;
- `pagebreak`: a line `#if not solutions { pagebreak() }` (the proof-reading exam PDF only) or
  `#pagebreak()` (both PDFs);
- `free`: free content at the root, between the other blocks (a section's text, a table, an
  image...): the lines that aren't broken, the blank lines between them included; its boxes as a
  question's free content (`free_items`, `write_free`);
- `raw`: any other Typst code, kept byte for byte; `reason` says why a broken one isn't a card;
- `glue`: blank lines between them.

The scanner follows Typst's delimiters (strings and comments in code; escapes, comments, raw
text and math in markup; brackets) to find where a top-level call or line ends. A block starts
only at a line that begins one (`#question-block`, a section heading: `START`). What the scanner
can't follow becomes raw blocks with their reason: a stray closing bracket or a string not
closed on its line, up to the next start of a block; a bracket that closes only later, or never,
every block up to where it closes (a raw block each, in order), since Typst reads them as inside
it. Only a problem before the end of the header raises `EditorError` (the Source view shows it).

A question's body is a list of items (`group`): its sub-questions (`Sub`: `#multiple-choice`,
`#fill-gaps`, `#open-question`, `#drawing`, their arguments and blocks) and the runs of free
content before, between and after them (`Element`: Text if only light markup, else Typst).

The package, one module per layer (each imports only modules earlier in this list):

- `scan`: the scanner, `Block`, `EditorError`;
- `question`: a question block taken apart;
- `args`: the arguments of a call as text, a body's indentation;
- `text`: light markup, escaping, the gaps of a fill-gaps text;
- `cards`: sub-questions and free content (`Sub`, `Element`, `Table`, `Image`...);
- `reader`: `parse`, `write`, the blocks of sections and page breaks;
- `header`: the `#show: exam.with(...)` call;
- `ops`: a question's fields and the operations on the list of blocks;
- `syntax`: the Source view (unmatched brackets, highlighting).

This file re-exports every public name, so callers use `from ocram import editor as E` and `E.parse`.
"""

from .scan import *
from .question import *
from .args import *
from .text import *
from .cards import *
from .reader import *
from .header import *
from .ops import *
from .syntax import *
from .scan import _code, _markup   # used by convert.py
