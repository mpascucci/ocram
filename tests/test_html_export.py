"""The HTML page of a corrected exam (plan/16-html-export.md, stage 1): bands, page, no network reference."""

import re

import pytest

from ocram import grading as g
from ocram.export import layout_of
from ocram.export.html import question_bands, render_plain, student_page
from test_part3 import read_run  # noqa: F401  (module fixture: scan + read)
from test_part4 import store  # noqa: F401


def test_bands_tile_each_page_and_keep_the_questions_apart(store):
    layout = layout_of(store)
    bands = question_bands(layout)
    assert {b.question for b in bands} == {i.question for i in g.items(store)}
    for page in range(1, layout.n_pages + 1):
        on_page = [b for b in bands if b.page == page]
        for a, b in zip(on_page, on_page[1:]):
            assert a.y1 == pytest.approx(b.y0)     # each starts where the one before ends: nothing falls between
        assert all(0 <= b.y0 < b.y1 <= layout.height for b in on_page)
    # every box of a question is inside one of its bands
    for box in layout.boxes:
        if box.kind in ("answer-area", "choice", "multichoice") and box.question:
            assert any(b.question == box.question and b.page == box.page and b.y0 <= box.y and box.y + box.h <= b.y1 + 1e-6
                       for b in bands), box


def test_page_1_starts_below_the_instructions_box(store):
    import pymupdf
    from ocram.export.common import PT
    layout = layout_of(store)
    first = next(b for b in question_bands(layout) if b.page == 1)
    page = pymupdf.open(layout.pdf_path())[0]
    label = page.search_for("Instructions")[0]
    frame = next(d["rect"] for d in page.get_drawings() if d.get("rect") is not None and d["rect"].contains(label))
    assert first.y0 >= frame.y1 / PT       # the box is not in the first question's image
    assert first.y0 < frame.y1 / PT + 5    # ...and nothing but a margin is lost under it


def test_a_mark_below_the_answer_widens_the_band(store):
    layout = layout_of(store)
    plain = {(b.page, b.question): b for b in question_bands(layout)}
    key = next(k for k, b in plain.items() if b.y1 + 8 < layout.height - 30)
    wider = {(b.page, b.question): b for b in question_bands(layout, {key: plain[key].y1 + 3})}
    assert wider[key].y1 >= plain[key].y1       # never narrower; it stops before the next question's first box


def test_student_page(store):
    layout = layout_of(store)
    items = g.items(store)
    page = student_page(store, layout, 1)
    assert page.student == "Ana Lopez"
    assert {c.question for c in page.cards} == {i.question for i in items}
    assert all(card.images for card in page.cards)
    assert page.image_bytes < 10_000_000
    text = render_plain(page)
    assert text.startswith("<!doctype html>")
    assert text.count("<section") == len(page.cards)
    assert text.count("<canvas") == sum(len(card.images) for card in page.cards)
    # self-contained: the only addresses are data URIs, no network reference
    assert not re.search(r"""(?:src|href|action)=["']?https?:|url\(\s*["']?https?:|@import|<link|fetch\(|XMLHttpRequest""", text)
    assert "localStorage" not in text and "indexedDB" not in text.replace("IndexedDB", "")


def test_letter_grade_only_when_given(store):
    layout = layout_of(store)
    assert "Grade" not in student_page(store, layout, 1).total
    assert student_page(store, layout, 1, grade_letter="B").total.endswith("Grade B")
    assert "points" in student_page(store, layout, 1, percent=False).total
    assert "%" not in student_page(store, layout, 1, percent=False).total


def test_numbered_comments_are_listed_as_text(store):
    layout = layout_of(store)
    q = g.items(store)[1]
    cid = g.add_comment(store, 2, q, 1, 40, 120, "Mind the <types> & more.", "numbered", save=False)
    try:
        page = student_page(store, layout, 2)
        card = next(c for c in page.cards if c.question == q.question)
        assert card.comments == [(1, "Mind the <types> & more.")]
        text = render_plain(page)
        assert "Mind the &lt;types&gt; &amp; more." in text and 'value="1"' in text
    finally:
        g.delete_comment(store, cid)


# -- stage 2: the password-protected page ---------------------------------------------

def test_container_round_trip():
    from ocram.export.protect import pack, unpack
    images = [b"\xff\xd8abc", b"", bytes(range(256))]
    assert unpack(pack("<p>é ü ☃</p>", images)) == ("<p>é ü ☃</p>", images)


def test_protected_page_opens_only_with_its_password(store):
    from ocram.export.protect import open_protected, protected_page
    page = student_page(store, layout_of(store), 1)
    shell = protected_page(page, "K7#M4R", iterations=1000)
    # nothing about the student or the course before the page is open
    visible = re.sub(r'(<script type="application/json" id="omr-payload">).*?(</script>)', r"\1\2", shell, flags=re.S)
    for secret in ("Ana", "Lopez", page.course, page.title, "points"):
        assert secret not in visible       # (the payload itself is base64 of random bytes)
    html, images = open_protected(shell, "K7#M4R")
    assert html == render_plain(page, [f"@{n}" for n in range(len(images))])
    assert images == [img for card in page.cards for img, _, _ in card.images]
    with pytest.raises(ValueError, match="wrong password"):
        open_protected(shell, "K7#M4S")


def test_typed_password_is_normalised_like_in_the_browser(store):
    """Python and shell.js both remove the spaces and upper-case what is typed: a known-answer check, derived
    here by hand with hashlib and AES-GCM and not through the module's own key function."""
    import base64, hashlib, json
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from ocram.export.protect import protected_page
    page = student_page(store, layout_of(store), 1)
    shell = protected_page(page, " k7#m4r ", iterations=1000)   # given in any case, with spaces
    payload = json.loads(shell.split('id="omr-payload">')[1].split("</script>")[0])
    key = hashlib.pbkdf2_hmac("sha256", b"K7#M4R", base64.b64decode(payload["salt"]), 1000, 32)
    plain = AESGCM(key).decrypt(base64.b64decode(payload["iv"]), base64.b64decode(payload["data"]), b"omr-html-1")
    assert plain[4:5] == b"{"                   # the container's header
    assert "const normalise" not in shell and "toUpperCase().replace" not in shell
    assert r".replace(/\s+/g, '').toUpperCase()" in shell    # shell.js: the same normalisation


def test_protected_page_parameters(store):
    from ocram.export.protect import ITERATIONS, protected_page
    import json
    page = student_page(store, layout_of(store), 1)
    assert ITERATIONS == 1_000_000
    a = protected_page(page, "AAAAAA", iterations=1000)
    b = protected_page(page, "AAAAAA", iterations=1000)
    pa, pb = (json.loads(s.split('id="omr-payload">')[1].split("</script>")[0]) for s in (a, b))
    assert pa["salt"] != pb["salt"] and pa["iv"] != pb["iv"]      # fresh each time
    assert pa["kdf"] == "PBKDF2-SHA256" and pa["iter"] == 1000
    assert len(a) < 3_000_000                                      # the images aren't base64 inside base64
    assert not re.search(r"""(?:src|href|action)=["']?https?:|<link|fetch\(|XMLHttpRequest|localStorage""", a)


# -- stage 3: the export ------------------------------------------------------------------------------------
@pytest.fixture
def sheets(store):
    """The three sheets confirmed (they are only proposed after Read); the store is shared by the module's
    tests, so everything the test changes is put back."""
    before = [tuple(r) for r in store.db.execute("SELECT * FROM sheets")]
    keys = store.db.execute("SELECT key FROM meta").fetchall()
    with store.db:
        store.db.execute("UPDATE sheets SET status = 'confirmed'")
    yield store
    with store.db:
        store.db.execute("DELETE FROM sheets")
        store.db.executemany("INSERT INTO sheets VALUES (?, ?, ?, ?, ?, ?, ?, ?)", before)
        store.db.execute("DELETE FROM absent_sheets")
        store.db.execute("DELETE FROM meta WHERE key LIKE 'html_%'")
        assert {r[0] for r in keys} <= {r[0] for r in store.db.execute("SELECT key FROM meta")}


def export(store, tmp_path, **kw):
    from ocram.export import export_html
    return export_html(store, tmp_path, iterations=1000, **kw)


def reasons(summary):
    return {r.copy: r.reason for r in summary.skipped}


def test_derived_password_is_stable_and_in_the_alphabet():
    from ocram.export.protect import ALPHABET, derive_password
    assert len(ALPHABET) == 35 and len(set(ALPHABET)) == 35 and not set("IOQ01&+=?") & set(ALPHABET)
    key = bytes(range(32))
    pw = derive_password(key, 7)
    assert pw == derive_password(key, 7) and len(pw) == 6 and set(pw) <= set(ALPHABET)
    assert pw != derive_password(key, 8) and pw != derive_password(bytes(32), 7)
    # known answer, worked out by hand from the definition
    import hashlib, hmac
    n = int.from_bytes(hmac.new(key, b"7", hashlib.sha256).digest()[:8], "big") % 35 ** 6
    assert sum(ALPHABET.index(c) * 35 ** i for i, c in enumerate(reversed(pw))) == n


def test_index_page_links_the_exported_pages(tmp_path):
    """The temporary index: a link to each exported page (its address on this computer), the names escaped."""
    from ocram.export import index_page
    pages = tmp_path / "html"
    page = index_page([("Lopez, Ana", "ana_lopez_x.html"), ("O'Brien <b>, Tim", "t o.html")], pages)
    assert page.count("<li>") == 2 and "2 pages" in page and "password" in page
    assert f'href="{(pages / "ana_lopez_x.html").resolve().as_uri()}"' in page
    assert "t%20o.html" in page and "&lt;b&gt;" in page and "<b>" not in page   # a name can't inject markup
    assert "not password protected" in index_page([("A", "a.html")], pages, protected=False)


def test_export_by_student_id(sheets, tmp_path):
    from ocram.export.protect import derive_password, open_protected
    summary = export(sheets, tmp_path, kind="id")
    assert [r.file for r in summary.exported] == ["ana_lopez_ana.lopez26.html", "bob_marino_bob.marino26.html", "chiara_de-santis_chiara.desantis26.html"]
    assert sorted(p.name for p in (tmp_path / "html").iterdir()) == sorted(r.file for r in summary.exported)
    assert "html_token_key" not in summary.new_keys and summary.new_keys == ["html_password_key"]   # no token key
    assert sheets.db.execute("SELECT 1 FROM meta WHERE key = 'html_token_key'").fetchone() is None
    # each page opens with the password of its copy, and only that one
    first = summary.exported[0]
    shell = (tmp_path / "html" / first.file).read_text(encoding="utf-8")
    key = bytes.fromhex(sheets.db.execute("SELECT value FROM meta WHERE key = 'html_password_key'").fetchone()[0])
    assert first.password == derive_password(key, first.copy)
    html, _ = open_protected(shell, first.password.lower())
    assert "Ana Lopez" in html
    with pytest.raises(ValueError):
        open_protected(shell, summary.exported[1].password)
    # the access folder names the students; the pages' folder holds nothing else
    lines = (tmp_path / "html_access" / "passwords.csv").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "file,student,identifier,email,password" and len(lines) == 4
    assert "ana_lopez_ana.lopez26.html,Ana Lopez,ana.lopez26@example.edu,ana.lopez26@example.edu," + first.password in lines
    assert len((tmp_path / "html_access" / "export_report.csv").read_text(encoding="utf-8").splitlines()) == 4


def test_token_names_are_stable_and_hide_the_student(sheets, tmp_path):
    a = export(sheets, tmp_path, kind="token")
    names = [r.file for r in a.exported]
    assert a.new_keys == ["html_password_key", "html_token_key"]
    assert all(re.fullmatch(r"[a-z2-7]{16}\.html", n) for n in names) and len(set(names)) == 3
    assert not any(s in n for n in names for s in ("ana", "lopez", "bob"))
    b = export(sheets, tmp_path, kind="token")                    # the same names and passwords again
    assert [r.file for r in b.exported] == names and b.new_keys == []
    assert [r.password for r in b.exported] == [r.password for r in a.exported]
    # the same students under another kind of name: the old pages are replaced, not kept
    export(sheets, tmp_path, kind="id")
    assert sorted(p.name for p in (tmp_path / "html").iterdir()) == ["ana_lopez_ana.lopez26.html", "bob_marino_bob.marino26.html", "chiara_de-santis_chiara.desantis26.html"]


def test_not_confirmed_is_skipped(store, tmp_path):
    summary = export(store, tmp_path, kind="id")                  # the sheets are only proposed
    assert summary.exported == [] and set(reasons(summary).values()) == {"identification not confirmed"}
    assert list((tmp_path / "html").iterdir()) == []
    store.db.execute("DELETE FROM meta WHERE key LIKE 'html_%'")
    store.db.commit()


def test_absent_unassigned_and_typed_students_are_skipped(sheets, tmp_path):
    g.set_absent(sheets, 1, True)
    g.assign_none(sheets, 2)
    sheets.db.execute("UPDATE sheets SET identifier = 'copy:3' WHERE copy = 3")
    sheets.db.commit()
    summary = export(sheets, tmp_path, kind="id")
    assert summary.exported == []
    assert reasons(summary) == {1: "absent", 2: "unassigned (blank or belonging to nobody)",
                                3: "typed student with no identifier"}
    report = (tmp_path / "html_access" / "export_report.csv").read_text(encoding="utf-8")
    assert "skipped,absent" in report


def test_same_id_name_skips_both(sheets, tmp_path):
    """Two students with the same names whose identifiers give the same file name (the part before the @) are both left out."""
    with sheets.db:
        sheets.db.execute("INSERT INTO students VALUES ('ana.lopez26@other.edu', 'Ana', 'Lopez', 9)")
        sheets.db.execute("UPDATE sheets SET identifier = 'ana.lopez26@other.edu' WHERE copy = 2")
    try:
        summary = export(sheets, tmp_path, kind="id")
        assert [r.copy for r in summary.exported] == [3]
        assert set(reasons(summary)) == {1, 2} and all("same file name" in t for t in reasons(summary).values())
        assert export(sheets, tmp_path / "t", kind="token").exported.__len__() == 3     # a token tells them apart
    finally:
        sheets.db.execute("DELETE FROM students WHERE identifier = 'ana.lopez26@other.edu'")
        sheets.db.commit()


def test_without_password_the_page_is_plain(sheets, tmp_path):
    summary = export(sheets, tmp_path, kind="id", password=False)
    page = (tmp_path / "html" / "ana_lopez_ana.lopez26.html").read_text(encoding="utf-8")
    assert "Ana Lopez" in page and "omr-payload" not in page
    assert not (tmp_path / "html_access" / "passwords.csv").exists()
    assert summary.new_keys == [] and all(r.password == "" for r in summary.exported)


def test_a_lost_key_asks_before_a_new_one(sheets, tmp_path):
    from ocram.export import KeyLostError
    first = export(sheets, tmp_path, kind="id")
    with sheets.db:
        sheets.db.execute("DELETE FROM meta WHERE key = 'html_password_key'")        # the store was rebuilt
    before = sorted((tmp_path / "html").iterdir())
    with pytest.raises(KeyLostError):
        export(sheets, tmp_path, kind="id")
    assert sorted((tmp_path / "html").iterdir()) == before                            # nothing was written
    assert sheets.db.execute("SELECT 1 FROM meta WHERE key = 'html_password_key'").fetchone() is None
    again = export(sheets, tmp_path, kind="id", new_key=True)
    assert again.new_keys == ["html_password_key"]
    assert [r.password for r in again.exported] != [r.password for r in first.exported]


def test_fingerprint_is_the_html_exports_own(sheets, tmp_path):
    from ocram.export import export_state, html_export_state
    assert html_export_state(sheets) == "none"
    export(sheets, tmp_path, kind="id")
    assert html_export_state(sheets, kind="id") == "current"
    assert html_export_state(sheets, kind="token") == "changed"                       # an option the export has
    assert html_export_state(sheets, {"export_format": "csv"}, kind="id") == "changed"
    assert export_state(sheets) == "none"                                             # the PDFs' fingerprint is not touched
    g.set_absent(sheets, 1, True)
    assert html_export_state(sheets, kind="id") == "changed"


def test_progress_is_reported(sheets, tmp_path):
    calls = []
    export(sheets, tmp_path, kind="id", progress=lambda done, total, text: calls.append((done, total, text)))
    assert calls == [(1, 3, "Ana Lopez"), (2, 3, "Bob Marino"), (3, 3, "Chiara De Santis")]


def test_comment_formulas_are_drawn_as_math(store):
    from ocram import mathtext
    from ocram.export.html import Card, StudentPage
    comments = [(1, "Use $sqrt(x)$ here, not <b>$5 and $6</b>"), (2, "No formula & plain")]
    page = StudentPage("Course", "Title", "Ana", "100%", [Card("1", "Q1", "1 / 1", [], comments)])
    page.math = mathtext.lookup(store.db, (t for _, t in comments))
    text = render_plain(page)
    assert "<math" in text and "sqrt(x)" not in text           # the formula is MathML now
    assert "&lt;b&gt;$5 and $6&lt;/b&gt;" in text               # money and markup stay escaped text
    assert "No formula &amp; plain" in text
    assert not re.search(r"""(?:src|href)=["']?https?:""", text)


def test_copy_pdf_holds_every_page_of_the_copy(store, tmp_path):
    import pymupdf
    pdf = g.copy_pdf(store, 1, tmp_path / "all.pdf")
    assert pdf is not None
    assert len(pymupdf.open(pdf)) == len(g.copy_pages(store, 1)) > 1
    assert g.copy_pdf(store, 999, tmp_path / "none.pdf") is None


def test_bookmarks_pdf(store, tmp_path):
    import pymupdf
    from ocram.export.bookmarks import bookmarks_pdf
    layout = layout_of(store)
    out = tmp_path / "bookmarks.pdf"
    assert bookmarks_pdf(store, layout, out) == 0 and not out.exists()      # nothing bookmarked: no file
    items = g.items(store)
    g.set_bookmark(store, 1, items[0], True)
    g.set_bookmark(store, 1, items[0], True)                                  # twice: still one
    g.set_bookmark(store, 2, items[0], True)
    assert g.is_bookmarked(store, 1, items[0]) and not g.is_bookmarked(store, 1, items[-1])
    seen = []
    assert bookmarks_pdf(store, layout, out, progress=lambda d, t, text: seen.append((d, t))) == 2
    assert seen[-1][0] == seen[-1][1]                                         # the progress reaches its end
    text = "".join(p.get_text() for p in pymupdf.open(out))
    assert f"Q{items[0].question}" in text and "copy 1" in text and "copy 2" in text
    g.set_bookmark(store, 1, items[0], False)
    assert g.bookmarked(store) == [(2, items[0].question, items[0].part)]


def test_named_id_file_name():
    from ocram.export.htmlexport import named_id
    assert named_id("Mary Ann", "O'Brien", "m.obrien@x.edu") == "mary-ann_o-brien_m.obrien"
    assert named_id("Matas", "Česnavičius", "s123") == "matas_cesnavicius_s123"
    assert named_id("", "", "s123") == "s123" and named_id("Ana", "Lopez", "") == ""
