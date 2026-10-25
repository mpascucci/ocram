"""Question text and reference solution of each graded item, from the .tex source.

Used by the GUI (solution shown while grading) and by comment suggestions.
The exam source follows a fixed structure (CLAUDE.md), so it is parsed
directly: questions are numbered like the exam class does (\\tquestion /
\\question in order, parts a, b, ... per parts environment), and solutions are
taken from the solution macros. The result is plain text, not LaTeX.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

VERBATIM_ENVS = ("codesolution", "lstlisting")
CHOICE_ENVS = ("oneparcheckboxes", "checkboxes", "multicheckboxes")


@dataclass
class ItemText:
    question: str
    part: str
    text: str = ""
    solution: str = ""
    title: str = ""     # title of the question (\\tquestion{...}), also for its parts
    section: str = ""   # title of the \\section the question is in
    # one (prompt, solution) per answer area, in source order (= the order of the
    # answer areas in the layout): the line the blank is on, and its solution
    areas: list[tuple[str, str]] = field(default_factory=list)


def _strip_comments(tex: str) -> str:
    out, verbatim = [], None
    for line in tex.splitlines():
        if verbatim:
            out.append(line)
            if re.match(rf"\s*\\end\{{{verbatim}\}}", line):
                verbatim = None
            continue
        m = re.match(rf"\s*\\begin\{{({'|'.join(VERBATIM_ENVS)})\}}", line)
        if m:
            verbatim = m.group(1)
            out.append(line)
            continue
        out.append(re.sub(r"(?<!\\)%.*$", "", line))
    return "\n".join(out)


def _group(s: str, i: int) -> tuple[str, int]:
    """Content of the brace group starting at s[i] == '{', and the index after it."""
    assert s[i] == "{", s[i:i + 20]
    depth, j = 0, i
    while j < len(s):
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
        j += 1
    raise ValueError(f"unbalanced braces near: {s[i:i + 40]!r}")


def _skip_optional(s: str, i: int) -> int:
    """Index after an optional [..] argument at s[i] (after spaces), or i."""
    j = i
    while j < len(s) and s[j] in " \t":
        j += 1
    if j < len(s) and s[j] == "[":
        return s.index("]", j) + 1
    return i


def _replace_macro(s: str, name: str, fn, n_args: int = 1, optional: bool = False) -> str:
    """Replace each \\name[opt]{a1}...{an} by fn(args)."""
    out, i = [], 0
    pattern = re.compile(rf"\\{name}(?![a-zA-Z])\*?")
    while (m := pattern.search(s, i)):
        out.append(s[i:m.start()])
        j = _skip_optional(s, m.end()) if optional else m.end()
        args = []
        for _ in range(n_args):
            while j < len(s) and s[j] in " \t\n":
                j += 1
            arg, j = _group(s, j)
            args.append(arg)
        out.append(fn(*args))
        i = j
    out.append(s[i:])
    return "".join(out)


def _env_bodies(s: str, env: str):
    """(start, end, optional argument, body) of each \\begin{env}...\\end{env}."""
    for m in re.finditer(rf"\\begin\{{{env}\}}(\[[^\]]*\])?(.*?)\\end\{{{env}\}}", s, re.S):
        yield m.start(), m.end(), m.group(1), m.group(2)


def _code_block(body: str) -> str:
    return body.strip("\n")


def to_text(s: str) -> str:
    """LaTeX fragment -> readable plain text."""
    # code listings are verbatim: set aside, put back unchanged at the end
    listings: list[str] = []

    def hold(m: re.Match) -> str:
        listings.append("```\n" + _code_block(m.group(2)) + "\n```")
        return f"\n\x00{len(listings) - 1}\x00\n"
    s = re.sub(r"\\begin\{lstlisting\}(\[[^\]]*\])?\n?(.*?)\\end\{lstlisting\}", hold, s, flags=re.S)
    s = _replace_macro(s, "code", lambda a: f"`{a}`")
    for name in ("texttt", "emph", "textbf", "textit", "textsf", "mbox"):
        s = _replace_macro(s, name, lambda a: a)
    s = _replace_macro(s, "colorbox", lambda c, a: a, n_args=2)
    s = _replace_macro(s, "section", lambda a: "", n_args=1)
    for name in ("vspace", "hspace"):
        s = _replace_macro(s, name, lambda a: "")
    s = s.replace(r"\bonus", "[BONUS] ")
    s = re.sub(r"\\if\\showSolutions[01]\\newpage\\fi", "", s)
    # tables: rows "a & b \\" -> "a | b"
    s = re.sub(r"\\begin\{datatable\}\{[^}]*\}", "", s)
    s = re.sub(r"\\(toprule|midrule|bottomrule)", "", s)
    s = s.replace("&", "|")
    s = re.sub(r"\\begin\{(enumerate|itemize)\}(\[[^\]]*\])?|\\end\{(enumerate|itemize|datatable)\}", "\n", s)
    s = re.sub(r"\\item\s*", "\n- ", s)
    s = s.replace("\\\\", "\n").replace(r"\par", "\n")
    for a, b in ((r"\_", "_"), (r"\{", "{"), (r"\}", "}"), (r"\$", "$"), (r"\%", "%"), (r"\&", "&"),
                 (r"\#", "#"), ("``", '"'), ("''", '"'), (r"\,", " "), ("\\ ", " "), ("\\\n", " "),
                 ("~", " "), ("--", "–")):
        s = s.replace(a, b)
    s = re.sub(r"\\[a-zA-Z]+\*?", "", s)          # remaining commands without arguments
    s = re.sub(r"\{\s*([^{}\n]*?)\}", r"\1", s)   # leftover groups such as {\ttfamily x}
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    return re.sub(r"\x00(\d+)\x00", lambda m: listings[int(m.group(1))], s)


AREA = re.compile(r"@@A(\d+)@@")


def _areas(text: str, blanks: list[tuple[str, str]]) -> tuple[str, list[tuple[str, str]]]:
    """Replace the area placeholders of `text` by their blanks; return the text and,
    for each area, its prompt (the text of its line, or the line before when the
    blank is alone on its line) and its solution."""
    areas = []
    lines = text.split("\n")
    for i, line in enumerate(lines):
        for m in AREA.finditer(line):
            prompt = AREA.sub("", line).strip()
            j = i
            while not prompt and j > 0:
                j -= 1
                prompt = AREA.sub("", lines[j]).strip()
            if prompt.startswith("```"):   # right after a code listing: no one-line prompt
                prompt = ""
            areas.append((re.sub(r"^- ", "", prompt), blanks[int(m.group(1))][1]))
    text = AREA.sub(lambda m: blanks[int(m.group(1))][0], text)
    return re.sub(r"[ \t]+", " ", text).strip(), areas


def _split_item(raw: str) -> tuple[str, str, list[tuple[str, str]]]:
    """Question text, solution text and answer areas of one item's source."""
    solutions: list[str] = []
    blanks: list[tuple[str, str]] = []   # (text shown in place of the area, its solution)

    def area(blank: str, solution: str = "") -> str:
        blanks.append((blank, solution))
        return f" @@A{len(blanks) - 1}@@ "
    s = _replace_macro(raw, "grading", lambda a, b: "", n_args=2)

    # multiple choice: options listed, correct ones in the solution
    def choices(m: re.Match) -> str:
        parts = re.split(r"\\(choice|CorrectChoice)(?![a-zA-Z])", m.group(2))
        options, correct = [], []
        for k in range(1, len(parts) - 1, 2):
            letter = chr(65 + len(options))
            option = to_text(parts[k + 1])
            options.append(f"({letter}) {option}")
            if parts[k] == "CorrectChoice":
                correct.append(f"{letter} ({option})")
        solutions.append("Correct: " + ", ".join(correct))
        kind = "(mark all that apply)\n" if m.group(1) == "multicheckboxes" else ""
        return "\n" + kind + "\n".join(options) + "\n"
    s = re.sub(rf"\\begin\{{({'|'.join(CHOICE_ENVS)})\}}(.*?)\\end\{{\1\}}", choices, s, flags=re.S)

    def code(m: re.Match) -> str:
        solutions.append("```\n" + _code_block(m.group(2)) + "\n```")
        return "\n" + area("[code answer]", solutions[-1]) + "\n"
    s = re.sub(r"\\begin\{codesolution\}(\[[^\]]*\])?\n?(.*?)\\end\{codesolution\}", code, s, flags=re.S)

    def keep(answer: str, blank: str = "____") -> str:
        """Record the solution; the question text gets the blank instead."""
        solutions.append(to_text(answer))
        return area(blank, solutions[-1])
    s = _replace_macro(s, "inlineSolution", keep)
    s = _replace_macro(s, "multilineSolution", lambda n, a: "\n" + keep(a) + "\n", n_args=2, optional=True)
    s = _replace_macro(s, "shortSolution", lambda a: (solutions.append(to_text(a)), "")[1])
    s = _replace_macro(s, "oneLineQuestion", lambda a: a + area("____"))
    s = re.sub(r"\\(answerlines|blank)(\[[^\]]*\])?(\{[^}]*\})?", lambda m: area("____"), s)
    s = s.replace(r"\answerpage", area("", "(answer page)"))
    text, areas = _areas(to_text(s), blanks)
    return text, "\n".join(x for x in solutions if x), areas


def parse_items(tex_path: str | Path) -> dict[tuple[str, str], ItemText]:
    """Items keyed by (question, part), part '' for text outside a parts environment."""
    tex = _strip_comments(Path(tex_path).read_text(encoding="utf-8"))
    m = re.search(r"\\begin\{questions\}(.*)\\end\{questions\}", tex, re.S)
    if not m:
        raise ValueError(f"{tex_path}: no questions environment")
    body = m.group(1)
    token = re.compile(r"\\tquestion(?=\{)|\\titledquestion(?=\{)|\\question(?![a-zA-Z])|"
                       r"\\begin\{parts\}|\\end\{parts\}|\\part(?![a-zA-Z])|\\section\*?(?=\{)")
    raw: dict[tuple[str, str], list[str]] = {}
    titles: dict[str, str] = {}
    # the section the questions are in: the last one before the questions, then
    # each \section inside the questions environment
    before = re.findall(r"\\section\*?\{([^{}]*)\}", tex[:m.start()])
    section = to_text(before[-1]) if before else ""
    sections: dict[str, str] = {}
    q, part_no, current, i = 0, 0, None, 0
    pos = 0
    while (t := token.search(body, pos)):
        if current:
            raw.setdefault(current, []).append(body[i:t.start()])
        word, pos = t.group(), t.end()
        if word.startswith(r"\section"):
            name, pos = _group(body, pos)
            section, i = to_text(name), pos
            continue
        if word in (r"\tquestion", r"\titledquestion", r"\question"):
            q += 1
            sections[str(q)] = section
            if word != r"\question":
                titles[str(q)], pos = _group(body, pos)
            current = (str(q), "")
        elif word == r"\begin{parts}":
            part_no, current = 0, None
        elif word == r"\end{parts}":
            current = (str(q), "")
        else:  # \part
            part_no += 1
            current = (str(q), chr(96 + part_no))
        i = pos
    if current:
        raw.setdefault(current, []).append(body[i:])

    items: dict[tuple[str, str], ItemText] = {}
    for (qq, pp), chunks in raw.items():
        text, solution, areas = _split_item("".join(chunks))
        if not text and not solution:
            continue
        title = titles.get(qq, "")
        if title and not pp:
            text = f"{to_text(title)}. {text}"
        items[(qq, pp)] = ItemText(qq, pp, text, solution, to_text(title), sections.get(qq, ""), areas)
    # parts get the question title and introduction as context; a question graded as
    # a whole gets the text of its parts (e.g. one code answer for parts a and b)
    intros = {qq: item.text for (qq, pp), item in items.items() if not pp}
    parts: dict[str, list[str]] = {}
    for (qq, pp), item in items.items():
        if pp:
            parts.setdefault(qq, []).append(f"({pp}) {item.text}")
            context = intros.get(qq) or to_text(titles.get(qq, ""))
            item.text = f"{context}\n\n({pp}) {item.text}" if context else item.text
    for qq, texts in parts.items():
        if (qq, "") in items:
            items[(qq, "")].text += "\n\n" + "\n\n".join(texts)
    return items
