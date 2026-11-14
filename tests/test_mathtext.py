"""Formulas of the question and solution texts as MathML (ocram/mathtext.py)."""

import sqlite3

from ocram import mathtext
from ocram.store.schema import SCHEMA_GRADE


def make_db():
    db = sqlite3.connect(":memory:")
    db.executescript(SCHEMA_GRADE)
    return db


def test_which_dollars_are_formulas():
    assert mathtext.formulas("Solution $0.9834$ $0.5239$ and $x$") == ["0.9834", "0.5239", "x"]
    assert mathtext.formulas("it costs $5 and $6") == []             # Pandoc's rule: a digit follows, a space inside
    assert mathtext.formulas(r"a \$5 and \$6 bill") == []            # escaped dollars
    assert mathtext.formulas("$$ a $$ and $ b $") == []              # block math and spaced dollars: not ours
    assert mathtext.formulas("$0.0822 ≤ P ≤ 0.5$") == ["0.0822 ≤ P ≤ 0.5"]


def test_compile_inline_mathml():
    done = mathtext.compile_formulas(["sqrt(x) + a/b", "x^2"])
    assert "<msqrt>" in done["sqrt(x) + a/b"] and "<mfrac>" in done["sqrt(x) + a/b"]
    assert done["x^2"].startswith("<math>") and "<msup>" in done["x^2"]
    assert "<p>" not in done["x^2"]


def test_a_broken_formula_stays_as_written():
    done = mathtext.compile_formulas(["sqrt(", "x^2"])           # the batch fails, then one by one
    assert done["sqrt("] == "" and "<msup>" in done["x^2"]
    text = "ok $x^2$ broken $sqrt($"
    assert mathtext.replace(text, done).endswith("broken $sqrt($")
    assert "<math>" in mathtext.replace(text, done)


def test_compiled_once_and_kept():
    db = make_db()
    assert mathtext.warm(db, ["Solution $x^2$ and $a/b$", "again $x^2$"]) == 2
    assert mathtext.warm(db, ["$x^2$"]) == 0                       # known: nothing compiled
    rows = dict(db.execute("SELECT formula, mathml FROM math").fetchall())
    assert set(rows) == {"x^2", "a/b"}
    out = mathtext.markdown(db, "**Solution** $x^2$ and a price $5 and $6")
    assert "<msup>" in out and out.endswith("a price $5 and $6")
    assert mathtext.markdown(db, "no formula here") == "no formula here"


def test_lines_of_formulas_keep_their_line_breaks_in_markdown():
    import markdown2
    db = make_db()
    out = markdown2.markdown(mathtext.markdown(db, "**Solution**\n\n$x^2$\n$a/b$\nplain"),
                             extras=["fenced-code-blocks", "tables", "break-on-newline"])
    assert out.count("<br />") == 2 and "<msup>" in out and "<mfrac>" in out


def test_one_line_html_escapes_the_text_and_keeps_formulas():
    db = make_db()
    out = mathtext.html_line(db, "a < b; $a/b$; <script>x</script>; $5 and $6")
    assert "<mfrac>" in out and "&lt; b" in out
    assert "<script>" not in out and "&lt;script&gt;" in out and out.endswith("$5 and $6")


def test_formula_missing_from_an_old_store_is_compiled_on_first_view():
    db = make_db()
    assert db.execute("SELECT count(*) FROM math").fetchone()[0] == 0
    assert "<mfrac>" in mathtext.markdown(db, "$a/b$")
    assert db.execute("SELECT count(*) FROM math").fetchone()[0] == 1


def test_transcribed_latex_equals_the_solution_in_typst_math():
    """The blue zigzag (wrong_gaps) must not flag a right answer written in LaTeX."""
    from ocram.grading.model_reading import _same_answer as same
    for solution, written in (("$0.9834$", "0.9834"),
                              ("0.0822≤𝑃≤0.0825", r"0.0822 \leq P \leq 0.0825"),
                              ("$0.0822 <= P <= 0.0825$", "$0.0822 \\le P \\le 0.0825$"),
                              ("$7 × 6$", r"7 \times 6"),
                              ("$a/b$", r"\frac{a}{b}"),
                              ("$x^2$", "x^{2}"),
                              ("$α + 1$", r"\alpha+1"),                    # plain() stores a symbol as its character
                              ("$5 − 3$", "5-3"),
                              ("12 km", r"12 \text{km}")):
        assert same(solution, written), (solution, written)
    for solution, written in (("$0.9834$", "0.9835"), ("$a/b$", r"\frac{b}{a}"), ("$7 × 6$", "7 + 6")):
        assert not same(solution, written), (solution, written)
