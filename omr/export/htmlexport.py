"""The HTML export of the corrected exams (plan/16-html-export.md, stage 3).

One page per student, named by a token or by the student's ID, each encrypted with a password derived from
the copy number. The pages go in `html/` (what the teacher uploads or sends); everything that names a student
or holds a password goes in `html_access/` (stays on the teacher's computer):

    html/<name>.html
    html_access/passwords.csv       file, student, identifier, email, password (only with the password switch)
    html_access/export_report.csv   every copy: exported or skipped, and why

The two secrets live in the store's `meta` (`html_token_key`, `html_password_key`, hex): passwords and tokens
are derived from them, never stored, so a re-export gives the same ones. They are made when first needed (the
token key only for a token export). If a key is missing while an earlier export exists, the export refuses
(`KeyLostError`) unless told to make a new key: the passwords and file names already given out would stop
working. The fingerprint `html_export_hash` is its own, not `export_hash` of the PDFs.
"""

import base64
import csv
import hashlib
import hmac
import html
import os
import re
import secrets
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .. import examfolder, grading as g
from ..layout import Layout
from ..roster import identifier_key, normalize_identifier
from ..store import Store
from .bundle import results_hash
from .common import layout_of
from .html import render_plain, student_page
from .protect import derive_password, protected_page

HTML_DIR, ACCESS_DIR = "html", "html_access"
PASSWORDS, REPORT = "passwords.csv", "export_report.csv"
MAX_BYTES = 10_000_000          # SharePoint's limit per file; a sensible size anywhere
TOKEN_CHARS = 16                # base32: 80 bits
PASSWORD_KEY, TOKEN_KEY = "html_password_key", "html_token_key"
NAME_KINDS = ("token", "id")

# the reasons a copy is skipped (the report's texts)
UNASSIGNED = "unassigned (blank or belonging to nobody)"
ABSENT = "absent"
NOT_CONFIRMED = "identification not confirmed"
NO_IDENTIFIER = "typed student with no identifier"
NO_NAME = "the identifier gives no usable file name"
SAME_NAME = "same file name as another student"


class KeyLostError(ValueError):
    """The secret key is missing but an earlier HTML export exists: a new key would stop its passwords and
    file names working. Call again with `new_key=True` to make one anyway."""


@dataclass
class Row:
    copy: int
    status: str                  # "exported" | "skipped"
    reason: str = ""             # why skipped, or a note on an exported page (over the size limit)
    student: str = ""
    identifier: str = ""
    file: str = ""
    size: int = 0                # bytes
    password: str = ""
    first_name: str = ""         # from the class list, to build the file name (not written to the report)
    last_name: str = ""


@dataclass
class HtmlSummary:
    folder: Path
    rows: list[Row] = field(default_factory=list)
    new_keys: list[str] = field(default_factory=list)

    @property
    def exported(self) -> list[Row]:
        return [r for r in self.rows if r.status == "exported"]

    @property
    def skipped(self) -> list[Row]:
        return [r for r in self.rows if r.status == "skipped"]

    @property
    def too_big(self) -> list[Row]:
        return [r for r in self.exported if r.size > MAX_BYTES]


# -- keys, passwords, names ---------------------------------------------------------------------------------
def _read_key(store: Store, name: str) -> bytes | None:
    row = store.db.execute("SELECT value FROM meta WHERE key = ?", (name,)).fetchone()
    return bytes.fromhex(row[0]) if row else None


def _make_key(store: Store, name: str) -> bytes:
    key = secrets.token_bytes(32)
    with store.db:
        store.db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (name, key.hex()))
    return key


def _password_key(store: Store) -> bytes | None:
    """The exam's key (exam.toml, made at init: the same that gives the copy ID printed on the copies), else the
    one in the store's `meta`. TEMPORARY: the store's is the form of working folders made before; remove with
    `examfolder.password_key`'s fallback (before the release)."""
    return examfolder.password_key(examfolder.exam_folder_of(store.work)) or _read_key(store, PASSWORD_KEY)


def password_of(store: Store, copy: int) -> str | None:
    """The password of a copy (for the report's "Show password"), None while there is no key."""
    key = _password_key(store)
    return derive_password(key, copy) if key else None


def token_of(key: bytes, identifier: str) -> str:
    """HMAC-SHA256 of the identifier (lower case, no spaces: as the class-list matching), 16 base32 characters."""
    digest = hmac.new(key, normalize_identifier(identifier).encode("utf-8"), hashlib.sha256).digest()
    return base64.b32encode(digest).decode("ascii").lower()[:TOKEN_CHARS]


def id_name(identifier: str) -> str:
    """The student's ID as a file name: lower case, cut at the @, what a file name can't hold replaced."""
    return re.sub(r"[^\w.\-]+", "_", identifier_key(identifier)).strip("_.")


def _name_part(name: str) -> str:
    """A name for a file name: lower case, accents dropped, words joined by hyphens ("Mary Ann" -> "mary-ann")."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")


def named_id(first_name: str, last_name: str, identifier: str) -> str:
    """The file name by ID: `<first-name>_<last-name>_<safe-id>` (a missing name is left out)."""
    parts = [_name_part(first_name), _name_part(last_name), id_name(identifier)]
    return "_".join(p for p in parts if p) if parts[2] else ""


def _existing_export(folder: Path) -> bool:
    return any((folder / HTML_DIR).glob("*.html")) or (folder / ACCESS_DIR / PASSWORDS).exists()


# -- the selection ------------------------------------------------------------------------------------------
def select(store: Store) -> list[Row]:
    """Every copy of the store as a row: skipped with its reason, or "exported" (file and password not set yet).
    Nothing is guessed: a sheet whose student is not confirmed is not exported."""
    unassigned = {r[0] for r in store.db.execute("SELECT copy FROM sheets WHERE status = 'unassigned'")}
    absent = set(store.absent_copies())
    rows = []
    for copy in store.copies():
        sh = g.sheet(store, copy)
        st = g.student(store, sh["identifier"]) if sh and sh["identifier"] else None
        who = (f"{st['first_name']} {st['last_name']}".strip() if st else "")
        ident = sh["identifier"] if sh and sh["identifier"] else ""
        row = Row(copy, "skipped", student=who, identifier=ident,
                  first_name=st["first_name"] if st else "", last_name=st["last_name"] if st else "")
        if copy in unassigned:
            row.reason = UNASSIGNED
        elif copy in absent:
            row.reason = ABSENT
        elif not sh or sh["status"] != "confirmed" or not ident:
            row.reason = NOT_CONFIRMED
        elif st is None or ident.startswith("copy:"):
            row.reason = NO_IDENTIFIER
            row.identifier = ""
        else:
            row.status = "exported"
        rows.append(row)
    return rows


def _name_files(rows: list[Row], kind: str, token_key: bytes | None) -> None:
    """Gives each exported row its file name; two students with the same name are both skipped."""
    for r in rows:
        if r.status != "exported":
            continue
        name = token_of(token_key, r.identifier) if kind == "token" else named_id(r.first_name, r.last_name, r.identifier)
        if name:
            r.file = f"{name}.html"
        else:
            r.status, r.reason = "skipped", NO_NAME
    by_name: dict[str, list[Row]] = {}
    for r in rows:
        if r.status == "exported":
            by_name.setdefault(r.file.lower(), []).append(r)
    for same in by_name.values():
        if len(same) > 1:
            for r in same:
                r.status, r.reason, r.file = "skipped", f"{SAME_NAME} ({', '.join(sorted(o.identifier for o in same if o is not r))})", ""


# -- the fingerprint ----------------------------------------------------------------------------------------
def _html_options(options: dict | None, kind: str, password: bool, letters: bool, percent: bool) -> dict:
    return {**(options or {}), "html_name_kind": kind, "html_password": password, "html_letters": letters,
            "html_percent": percent}


def html_results_hash(store: Store, options: dict | None = None, kind: str = "token", password: bool = True,
                      letters: bool = False, percent: bool = True, absolute: bool = False) -> str:
    return results_hash(store, _html_options(options, kind, password, letters, percent), absolute)


def html_export_state(store: Store, options: dict | None = None, kind: str = "token", password: bool = True,
                      letters: bool = False, percent: bool = True) -> str:
    """"none" (never exported), "current" or "changed" since the last HTML export."""
    row = store.db.execute("SELECT value FROM meta WHERE key = 'html_export_hash'").fetchone()
    if not row:
        return "none"
    # TEMPORARY (2026-11-13): fingerprints made before then held the pages' absolute image paths (see results_hash)
    same = row[0] in (html_results_hash(store, options, kind, password, letters, percent),
                      html_results_hash(store, options, kind, password, letters, percent, absolute=True))
    return "current" if same else "changed"


# -- the export ---------------------------------------------------------------------------------------------
def needs_new_key(store: Store, out_dir: Path, kind: str = "token", password: bool = True) -> bool:
    """A key this export needs is missing while an earlier export exists: exporting would make a new key and
    stop the earlier passwords and file names working (the Export tab asks before it, `new_key=True`)."""
    missing = ((password and _password_key(store) is None) or
               (kind == "token" and _read_key(store, TOKEN_KEY) is None))
    return bool(missing) and _existing_export(out_dir)


def preview_html(store: Store, layout: Layout | None = None, letters: dict | None = None, percent: bool = True,
                 comment_pt: float = 8, line: tuple[str, float] = ("dashed", 0.3)) -> tuple[str, str] | None:
    """The plain (not encrypted) page of the first student that would be exported, to look at the layout:
    (the page, the student), None if no student would be exported. Nothing is written and no key is made.
    `line`: the type and thickness of a dragged error mark's line, as in the annotated PDFs."""
    first = next((r for r in select(store) if r.status == "exported"), None)
    if first is None:
        return None
    page = student_page(store, layout or layout_of(store), first.copy, (letters or {}).get(first.copy, ""),
                        percent, comment_pt=comment_pt, line=line)
    return render_plain(page), first.student


def export_html(store: Store, out_dir: Path, layout: Layout | None = None, kind: str = "token", password: bool = True,
                letters: dict | None = None, percent: bool = True, options: dict | None = None,
                comment_pt: float = 8, new_key: bool = False,
                progress: Callable[[int, int, str], None] | None = None,
                iterations: int | None = None, line: tuple[str, float] = ("dashed", 0.3)) -> HtmlSummary:
    """Writes `out_dir/html/<name>.html` for each exported student and, in `out_dir/html_access/`, the
    passwords (with `password`) and the report. `kind`: "token" or "id" (the file names). `letters`
    {copy: letter grade}: given, the grade shows on the page, else not. `progress(done, total, text)` is called
    after each page (PBKDF2 at 1,000,000 iterations and the rendering take a second or so each). Raises
    `KeyLostError` before writing anything if a key is missing while an earlier export exists (`new_key`
    makes one anyway); `iterations` is for the tests."""
    if kind not in NAME_KINDS:
        raise ValueError(f"unknown kind of file name {kind!r} (one of {', '.join(NAME_KINDS)})")
    layout = layout or layout_of(store)
    pkey = _password_key(store) if password else None
    tkey = _read_key(store, TOKEN_KEY) if kind == "token" else None
    if needs_new_key(store, out_dir, kind, password) and not new_key:
        raise KeyLostError("the secret key of the earlier HTML export is missing from the results: a new one would "
                           "stop the passwords and file names already given out from working")
    summary = HtmlSummary(out_dir)
    if password and pkey is None:
        pkey = _make_key(store, PASSWORD_KEY)
        summary.new_keys.append(PASSWORD_KEY)
    if kind == "token" and tkey is None:
        tkey = _make_key(store, TOKEN_KEY)
        summary.new_keys.append(TOKEN_KEY)

    rows = select(store)
    _name_files(rows, kind, tkey)
    summary.rows = rows
    todo = [r for r in rows if r.status == "exported"]
    html_dir, access = out_dir / HTML_DIR, out_dir / ACCESS_DIR
    html_dir.mkdir(parents=True, exist_ok=True)
    access.mkdir(parents=True, exist_ok=True)
    items = g.items(store)
    kwargs = {} if iterations is None else {"iterations": iterations}
    for n, r in enumerate(todo):
        page = student_page(store, layout, r.copy, (letters or {}).get(r.copy, ""), percent, items, comment_pt,
                            line=line)
        if password:
            r.password = derive_password(pkey, r.copy)
            text = protected_page(page, r.password, **kwargs)
        else:
            text = render_plain(page)
        data = text.encode("utf-8")
        r.size = len(data)
        if r.size > MAX_BYTES:
            r.reason = f"over {MAX_BYTES // 1_000_000} MB"
        path = html_dir / r.file
        tmp = path.with_name(path.name + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        if progress:
            progress(n + 1, len(todo), r.student)
    # what the last export left and this one doesn't make (another kind of name, a student no longer exported)
    keep = {r.file for r in todo}
    for old in html_dir.glob("*.html"):
        if old.name not in keep:
            old.unlink()
    if password:
        _write_csv(access / PASSWORDS, ("file", "student", "identifier", "email", "password"),
                   [(r.file, r.student, r.identifier, r.identifier if "@" in r.identifier else "", r.password)
                    for r in todo])
    else:
        (access / PASSWORDS).unlink(missing_ok=True)
    _write_csv(access / REPORT, ("copy", "student", "identifier", "status", "reason", "file", "size_kb"),
               [(r.copy, r.student, r.identifier, r.status, r.reason, r.file, round(r.size / 1000) if r.size else "")
                for r in rows])
    with store.db:
        store.db.execute("INSERT OR REPLACE INTO meta VALUES ('html_export_hash', ?)",
                         (html_results_hash(store, options, kind, password, bool(letters), percent),))
    return summary


def index_page(entries: list[tuple[str, str]], html_dir: Path, protected: bool = True) -> str:
    """A temporary index of the exported pages, to open in the browser and click through them: `entries`
    (name shown, file name in `html_dir`), a link to each. It is written outside the export folder (nothing
    to upload, and it names the students) and its links are the pages' addresses on this computer."""
    esc = html.escape
    rows = "".join(f'<li><a href="{esc(Path(html_dir, file).resolve().as_uri())}" target="_blank">{esc(name)}</a>'
                   f' <span class="file">{esc(file)}</span></li>' for name, file in entries)
    note = ("Each page asks for its password (the Passwords button of the Export tab)." if protected
            else "The pages are not password protected.")
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>Exported pages</title><style>"
            "body{font:16px/1.5 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem}"
            "li{margin:.15rem 0}.file{color:#777;font-size:.8em;margin-left:.6em}.note{color:#555}"
            f"</style></head><body><h1>Exported pages</h1><p class=\"note\">{len(entries)} pages. {esc(note)} "
            f"Temporary index: it is not in the export folder.</p><ol>{rows}</ol></body></html>")


def read_report(out_dir: Path) -> HtmlSummary | None:
    """The last export's report (`html_access/export_report.csv`) as a summary, to show it again without
    exporting: None if there is none. Sizes are the report's kilobytes; passwords are not in it (derived
    again from the key: `password_of`)."""
    path = out_dir / ACCESS_DIR / REPORT
    if not path.is_file():
        return None
    with path.open(newline="", encoding="utf-8") as f:
        return HtmlSummary(out_dir, [
            Row(int(r["copy"]), r["status"], r["reason"], r["student"], r["identifier"], r["file"],
                int(r["size_kb"] or 0) * 1000) for r in csv.DictReader(f)])


def _write_csv(path: Path, head: tuple[str, ...], rows: list) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)
