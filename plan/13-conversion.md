# 13. Converting an existing exam into the omr syntax (proof of concept)

Status: planned and done 2026-11-02 (to try in the app; a real-model test only with the user's OK).

An exam written elsewhere (Word, PDF, Markdown, LaTeX, plain text) rewritten in the omr Typst
syntax by a language model, then reviewed and appended to the exam source. Two ways: a large chat
model the user talks to themselves (the app only gives the prompt and takes the answer back), or the
local model through Ollama (offline, like every other model call of omr).

## Decisions (the user, 2026-11-02)

1. **Place**: a **Convert** button in the Exam editor's tool bar opens a dialog.
2. **The dialog has two tabs, Chat and Offline model**, and one Review part below them, shared.
3. **Chat tab**: no file is loaded there; the user adds their exam (file or text) in the chat
   themselves. Two buttons copy a prompt to the clipboard:
   - **Copy basic prompt**: the conversion instructions and the cheat sheet (the "Cheat sheet"
     section of `omr/docs/writing-exams.md`: sub-question functions only), for small LLMs;
   - **Copy complete prompt**: the conversion instructions and the guide's sections from "Cheat
     sheet" to "Page breaks" (skeleton, every type, code and tables, more Typst: tables, images,
     listings, grid, page breaks), for a large online model. Extracted from the guide at each copy,
     so it follows the docs. "Building", "Editing after printing", "Changing the style" are left out
     (the app, not the syntax). An extra rule for images: the model can't make the image files, so
     it writes `#image-style` with `images/placeholder.svg` (the editor's `PLACEHOLDER`) and a caption
     describing the original figure; the user replaces it in the image card (Browse).

   Beside each button, a **download link** for the same syntax guide as a Markdown file
   (`omr-syntax-basic.md`, `omr-syntax-complete.md`), to attach to a chat, or to keep in a chat
   project, instead of pasting it (`ui.download` of the text: nothing is written in the working
   folder). The two guides are the same text as the prompts, without the conversion instructions
   (the user writes their own request in the chat).

   Then a field where the user pastes the chat's answer, and **Check**, which fills the Review.
4. **Offline model tab**: the exam from a file (**Browse…**) or pasted text. Formats read with what
   is already installed: `.txt`, `.md`, `.tex` as text; `.pdf` with pymupdf (text only); `.docx` with
   the standard library (`zipfile` + `xml.etree`: paragraphs, list items, table rows as lines). A
   note says that images, and the formulas of PDF and Word files, are not carried over. Always the
   basic instructions (a 4b model gets confused by more). **The whole exam in one model call** (a
   proof of concept: no splitting), with the progress shown as for the other model calls and Stop.
5. **Review** (both tabs): the converted Typst cut into `#question-block`s by the editor's parser
   (`editor.parse`), one line per question: its title, ✓ or ✗ with the reason (a raw block's reason
   from the parser, or the trial build's error on that question's line); a note per question where
   the `#fill-gaps` comment block was removed. The text stays editable (a small code editor) and
   **Check** runs again. **Append** adds the questions after the last block of the source, saves (the
   `.bak` as for Save) and builds; broken questions arrive as raw Typst cards, fixed in the editor.
   Nothing of the exam is changed before Append.
6. **The second block of `#fill-gaps` is stripped** (a text pass on the answer, both tabs).
7. **Model**: chosen in the Offline model tab, from the models installed in Ollama, and remembered
   (`gui.toml` `conversion_model`; not in Settings, the user); timeout (600 s) and max tokens (8192)
   in `gui.toml` only. The default by the RAM: `qwen3.5:9b` with 16 GB or more, `qwen3.5:4b`
   below (the RAM read with the standard library: `os.sysconf` on macOS/Linux, `ctypes`
   `GlobalMemoryStatusEx` on Windows).

## How

- **`omr/convert.py`** (new, no GUI): `instructions(complete: bool) -> str` (the prompt: the
  instructions from `prompts.toml` plus the guide's sections); `read_exam(path) -> str` (the formats
  above; `ConvertError` for others or an empty text, e.g. a scanned PDF); `answer_typst(text)` (keeps
  the Typst of an answer: drops a ```` ```typst ```` fence around it, an `#import`/`#show: exam` the
  model added, text before the first `#question-block`); `strip_fill_gaps_comment(text)` (the
  bracket matcher of the editor); `review(source, text) -> list[Row]` (parse, then a **trial build**
  of the exam's source with the questions appended, written to a temporary file inside the working
  folder's `build/` and removed after, the error's line mapped to its question); `convert(ollama,
  model, exam_text) -> str` (one `chat` call).
- **`omr/prompts.toml`**: a `[conversion]` prompt with its version (the instructions: answer with
  Typst only, `#question-block`s only, no header, keep the questions' order and wording, the solutions
  when the exam gives them, else write the solution; the image rule for the complete prompt).
- **`omr/ollama.py`**: `chat` gets an optional context size (`num_ctx`): Ollama's default context
  (4096 tokens or less in older versions) cuts the cheat sheet plus an exam; the conversion asks for
  16384.
- **`omr/gui/settings.py`**: `conversion_model` ("": the default by the RAM), `conversion_timeout`
  (600 s), `conversion_tokens` (8192).
- **`omr/gui/editor.py`**: the button (after the exam colour, icon `auto_fix_high`), the dialog
  (the two tabs, the Review, Append). The model call through the shared `claim_model` (the header
  shows it, one request at a time) and Stop (`abort_all`).
- **Tests** (fakes of the model, no real call): `tests/test_convert.py` (each format read, the
  strip, the fence and header cleaning, the prompt's sections, the review on a good and a broken
  answer, the trial build leaving no file behind); `test_gui.py`: the dialog's Chat tab, Check and
  Append on a pasted answer.
- **Docs**: `omr/docs/writing-exams.md` (a short "Converting an exam" paragraph, after the cheat
  sheet section ends: not inside it), `docs/workflow.md` one line; `no_git/ARCHITECTURE.md`.

## Cost

About one session. New: one module, one dialog, one prompt, three settings (`gui.toml` only). Touched lightly:
`ollama.py` (one optional argument), the editor's tool bar (one button). No change to the style, the syntax, the layout or items files, the store. The trial build
is one Typst compile (a second or two). A real-model test (both tabs: the local 4b on the template's
questions written as plain text, about 3 calls) only with the user's OK.

## Left out of the proof of concept

- Splitting long exams (one call per question): if one call is too slow or too poor with the 4b model.
- Images and formulas of PDF and Word in the offline tab (only the Chat tab, where the user gives the
  original file to the chat, keeps them).

## Done (2026-11-02)

As planned, with these differences: the answer field is shared by both tabs (the chat's answer is
pasted there, the local model writes there), Check cleans it in place; the trial build compiles
`.omr-convert-check.typ` next to the source (its `#import`), to a temporary PDF, and removes it;
a question found broken is left out and the build tried again (at most 12 builds), its reason
Typst's first line with the line counted in the answer. Append in the editor: a question Save
refuses (e.g. no `#correct`) stays in the editor unsaved, with Save's reason. The guide's
"Converting an exam" section is the last one (outside the complete prompt's sections).
