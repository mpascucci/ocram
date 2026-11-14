"""An exam's working folder: everything for one exam, outside OneDrive and outside
any shared project (plan/student-data.md).

    <name>.typ                             the exam source (Typst)
    <name>.pdf, <name>_solutions.pdf       proof-reading exam PDF and solutions PDF (ocram/build.py)
    class_list.csv                         the class list (optional)
    README.md                              the steps from writing to grading
    scans/                                 copier files
    <name>_snapshot_<time>.zip             the whole exam except scans/, unzipped here it restores it
                                           (ocram/snapshot.py): written by Make exam copies PDF, completed by
                                           each Export; archive it with scans/
    export/                                the copies to print (<name>_copies_to_print.pdf),
                                           later the scores and the annotated PDFs (correction-pdf/)
    build/                                 never needs opening: exam.toml (the source, the exam's
                                           colour, the identifier label, the grading...), omr.typ (the style),
                                           <name>.omr.csv (layout file), <name>.items.json (question
                                           texts and solutions), copies.csv (who got which named copy), exam.json (summary of
                                           the exam as printed), read/ (the results store, page images and
                                           crops read from the scans; exam/: the exam as printed, unpacked
                                           from the snapshot)

init_exam() makes a new one (in a folder without an exam source) from the package's templates and style, so the folder
keeps its own copy of the style. Older folders (layout file and
copies.csv next to the source, exam.toml at the root or in export/, processing/ or work/, the snapshot in export/,
export/exam_info/) still work: their files are found where they are, or moved where they now belong.
"""

import datetime
import json
import re
import secrets
import shutil
import sqlite3
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .exam_codes import EXAM_KINDS, TERMS, exam_code, term_code
from .roster import DEFAULT_LABEL, FILE_NAME as CLASS_LIST, Student, write_roster

PACKAGE_DIR = Path(__file__).resolve().parent
STYLE_SOURCE = PACKAGE_DIR / "typst" / "omr.typ"
TEMPLATES = PACKAGE_DIR / "templates"
TEMPLATE = TEMPLATES / "exam-template.typ"
TEMPLATE_EMPTY = TEMPLATES / "exam-empty.typ"   # the header and one section heading, no question
EXAM_FILE = "exam.toml"
BUILD = "build"
EXPORT = "export"
READ = "read"         # in build/: what the correction reads from the scans
CORRECTION_PDF = "correction-pdf"   # in export/: one annotated PDF per student
STYLE = "omr.typ"   # in build/: the source imports "build/omr.typ"
INIT_FILES = ("README.md", f"{BUILD}/{STYLE}")   # written by init_exam, never overwritten


def init_problem(folder: Path) -> str:
    """Why init_exam can't initialize this folder ("" if it can): an exam source already
    there, or a file it would overwrite."""
    if not folder.exists():
        return ""
    if any(folder.glob("*.typ")):
        return f"{folder} already has an exam source (.typ)"
    existing = [name for name in INIT_FILES if (folder / name).exists()]
    if existing:
        return f"{folder} already has {', '.join(existing)}: move them away to initialize it"
    return ""


@dataclass(frozen=True)
class ExamInfo:
    """What the Initialize form asks: course code and title, kind of exam (with a number
    for those that repeat: Quiz 2), term and year. The codes make the exam identifier of
    the page QR codes, <course>-<term>-<exam> (CP1-F26-Q2): capitals and digits only,
    so that the QR code stays small."""
    course_code: str      # CP1
    course_title: str     # Computer Programming 1
    kind: str             # a key of EXAM_KINDS
    term: str             # a key of TERMS
    year: int             # 2026
    number: int | None = None
    date: str | None = None   # the exam's date, 2026-12-15 (optional; printed after the title)
    session: int | None = None   # the course session (optional; follows the course code in the exam identifier: CP1-2-F26-Q2)

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Z0-9]+", self.course_code):
            raise ValueError(f"course code {self.course_code!r}: capitals and digits only (e.g. CP1)")
        if self.kind not in EXAM_KINDS:
            raise ValueError(f"exam {self.kind!r}: one of {', '.join(EXAM_KINDS)}")
        if self.term not in TERMS:
            raise ValueError(f"term {self.term!r}: one of {', '.join(TERMS)}")
        if not 2000 <= self.year <= 2099:
            raise ValueError(f"year {self.year}: four digits, e.g. 2026")
        if self.number is not None and self.number < 1:
            raise ValueError(f"exam number {self.number}: 1 or more")
        if self.session is not None and self.session < 1:
            raise ValueError(f"session {self.session}: 1 or more")
        if self.date:
            try:
                datetime.date.fromisoformat(self.date)
            except ValueError:
                raise ValueError(f"date {self.date!r}: YYYY-MM-DD, e.g. 2026-12-15") from None

    @property
    def title(self) -> str:
        """Quiz 2"""
        return self.kind + (f" {self.number}" if self.number else "")

    @property
    def term_name(self) -> str:
        """Fall 2026"""
        return f"{self.term} {self.year}"

    @property
    def term_code(self) -> str:
        """F26"""
        return term_code(self.term, self.year)

    @property
    def exam_code(self) -> str:
        """Q2"""
        return exam_code(self.kind, self.number)

    @property
    def exam_id(self) -> str:
        """CP1-F26-Q2, or CP1-2-F26-Q2 with session 2"""
        session = f"-{self.session}" if self.session else ""
        return f"{self.course_code}{session}-{self.term_code}-{self.exam_code}"

    def file_name(self) -> str:
        """Default name of the source: quiz-2_CP1-F26.typ"""
        return f"{re.sub(r'[^a-z0-9]+', '-', self.title.lower())}_{self.course_code}-{self.term_code}.typ"


DATE_LINE = "  // date: \"2026-12-15\",           // the exam's date, printed after the title (optional)\n"


def init_exam(folder: Path, name: str, info: ExamInfo, instructions: str | None = None,
              empty: bool = False) -> Path:
    """Initialize a folder without an exam source: the source from the template, the style,
    a README with the steps, build/exam.toml (the source) and scans/. Files already
    there (a class list, scans) are kept. `instructions`: the header's instructions argument
    (Typst; the template's `auto` if None). `empty`: the header and a section
    heading only, instead of one example question of each kind. Returns the source."""
    if not name.endswith(".typ") or Path(name).name != name:
        raise ValueError(f"{name!r}: the file name must end in .typ (no folders)")
    problem = init_problem(folder)
    if problem:
        raise ValueError(problem)
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / name
    values = {"@COURSE@": info.course_title, "@TITLE@": info.title, "@TERM@": info.term_name,
              "@SHORT@": f"{info.course_code} {info.title}", "@CODE@": info.course_code,
              "@TERMCODE@": info.term_code, "@EXAMCODE@": info.exam_code, "@SOURCE@": name, "@STEM@": source.stem}
    for template, out in ((TEMPLATE_EMPTY if empty else TEMPLATE, source), (TEMPLATES / "README.md", folder / "README.md")):
        text = template.read_text(encoding="utf-8")
        for key, value in values.items():
            text = text.replace(key, value)
        if out == source and info.date:   # the template's commented example line, made real
            text = text.replace(DATE_LINE, f'  date: "{info.date}",\n', 1)
        if out == source and info.session:   # after the exam code, as the editor writes it
            line = f'  exam-code: "{info.exam_code}",\n'
            text = text.replace(line, line + f"  session: {info.session},\n", 1)
        if out == source and instructions:
            text = text.replace("  instructions: auto,\n", f"  instructions: {instructions},\n", 1)
        out.write_text(text, encoding="utf-8")
    (folder / BUILD).mkdir(exist_ok=True)
    shutil.copy2(STYLE_SOURCE, folder / BUILD / STYLE)
    (folder / "scans").mkdir(exist_ok=True)
    if not empty:   # the example exam's pictures
        (folder / "images").mkdir(exist_ok=True)
        for picture in sorted((TEMPLATES / "images").glob("*")):
            shutil.copy2(picture, folder / "images" / picture.name)
    save_config(folder, config(folder) | {"source": name})
    return source


def password_key(folder: Path) -> bytes | None:
    """The exam's secret key, from the snapshot's build/exam.key (the snapshot is the truth once it exists), else
    the one an HTML export made in the results store (`meta`, `html_password_key`). TEMPORARY: the store's is the
    form of working folders made before the key was in the snapshot; remove in the refactoring before the
    release (only the snapshot's)."""
    from . import snapshot   # snapshot imports this module
    key = snapshot.entry_text(folder, f"{BUILD}/{KEY_FILE}")
    if key and key.strip():
        return bytes.fromhex(key.strip())
    db = folder / BUILD / READ / "results.sqlite"   # TEMPORARY
    if db.exists():
        try:
            with sqlite3.connect(db) as con:
                row = con.execute("SELECT value FROM meta WHERE key = 'html_password_key'").fetchone()
        except sqlite3.Error:
            return None
        return bytes.fromhex(row[0]) if row else None
    return None


def ensure_password_key(folder: Path) -> bytes:
    """`password_key`, or a new one when the exam has none yet: made when the copies are printed (the first time
    the snapshot is made), as the copy ID on them is derived from it, and written to build/exam.key, which the
    snapshot made right after keeps (it holds all of build/ but read/). A printed-again exam keeps the snapshot's
    key; one found in the results store (an exam exported before) is copied, so that the passwords already given
    out stay valid."""
    key = password_key(folder)
    if key is None:
        key = secrets.token_bytes(32)
    path = folder / BUILD / KEY_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_text(encoding="utf-8").strip() != key.hex():
        path.write_text(key.hex() + "\n", encoding="utf-8")
    return key


FILE_REF = re.compile(r'"([^"\n]+)"')


def typ_files(source: Path) -> tuple[list[str], list[str]]:
    """The files an exam source refers to by a quoted relative path (images, data, any static
    content): those that exist next to it, and those that don't (a quoted string with a file
    extension that isn't a file). Paths outside its folder and the style are left out."""
    found, missing = [], []
    for ref in dict.fromkeys(FILE_REF.findall(source.read_text(encoding="utf-8"))):
        path = Path(ref)
        try:
            if path.is_absolute() or ".." in path.parts or path.parts[0] == BUILD:
                continue
            if (source.parent / path).is_file():
                found.append(ref)
            elif re.fullmatch(r"[\w./ -]+\.[A-Za-z0-9]{2,5}", ref):
                missing.append(ref)
        except (OSError, ValueError, IndexError):   # a quoted text that isn't a path
            continue
    return found, missing


def import_typ(folder: Path, source: Path) -> Path:
    """Initialize a folder without an exam source with an existing .typ file as it is: the file
    and the files it refers to (`typ_files`) copied, the style, build/exam.toml (the source) and scans/. Returns the new source."""
    problem = init_problem(folder)
    if problem:
        raise ValueError(problem)
    text = source.read_text(encoding="utf-8")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / source.name
    target.write_text(text, encoding="utf-8")
    for ref in typ_files(source)[0]:
        (folder / ref).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source.parent / ref, folder / ref)
    (folder / BUILD).mkdir(exist_ok=True)
    shutil.copy2(STYLE_SOURCE, folder / BUILD / STYLE)
    (folder / "scans").mkdir(exist_ok=True)
    save_config(folder, config(folder) | {"source": source.name})
    return target


def clear_problem(folder: Path) -> str:
    """Why a working folder must not be cleared ("" if it may): a drive root, the user's home, or a
    folder that holds this project."""
    folder = folder.resolve()
    if folder.parent == folder:
        return f"{folder} is a drive root"
    if folder == Path.home().resolve():
        return f"{folder} is your home folder"
    if folder == PACKAGE_DIR.parent or folder in PACKAGE_DIR.parents or (folder / ".git").exists():
        return f"{folder} holds code (this project, or a git repository)"
    return ""


def clear_folder(folder: Path) -> int:
    """Delete everything in a working folder (the folder itself stays). A link or junction is
    removed, never followed. Returns how many entries were deleted."""
    problem = clear_problem(folder)
    if problem:
        raise ValueError(problem)
    n = 0
    for entry in folder.iterdir():
        if entry.is_symlink() or entry.is_junction():
            entry.rmdir() if entry.is_junction() and not entry.is_symlink() else entry.unlink()
        elif entry.is_dir():
            shutil.rmtree(entry)
        else:
            entry.unlink()
        n += 1
    return n


def info_dir_old(folder: Path) -> Path:
    """export/exam_info/ of a previous version (exam.toml, snapshot, results store): its
    files are moved where they now belong."""
    return folder / EXPORT / "exam_info"


def exam_file(folder: Path) -> Path:
    """build/exam.toml, where it is written. A folder from before the move has it in export/ (or in
    export/exam_info/, or at the root): read from there until the next write moves it to build/.
    TEMPORARY: remove the old places in the refactoring before the release (only build/)."""
    new = folder / BUILD / EXAM_FILE
    if new.exists():
        return new
    for old in _old_exam_files(folder):
        if old.exists():
            return old
    return new


def _old_exam_files(folder: Path) -> list[Path]:
    return [folder / EXPORT / EXAM_FILE, info_dir_old(folder) / EXAM_FILE, folder / EXAM_FILE]


# what exam.toml keeps: what nothing else holds (the rest is read from the source, the layout and the
# files: the exam codes from the header, the class list from class_list.csv, the copies from the PDF)
KEPT = ("source", "exam_color", "id_label", "read_class_list", "statistics",
        "grade_method", "grade_scale", "grade_shares", "grade_a_from", "grade_f_below")

KEY_FILE = "exam.key"   # build/: the exam's secret (hex), made when the copies are first printed and kept in the
                        # snapshot; the copy IDs and the HTML export's passwords derive from it
                        # (`export.protect.derive_password`). A file of its own: exam.toml is rewritten from dicts
                        # that keep only KEPT keys.


def config(folder: Path) -> dict:
    """build/exam.toml of a working folder (KEPT): source (file name), exam_color, id_label (the label
    printed before the identifier line), read_class_list, statistics, the exam's grading."""
    try:
        return tomllib.loads(exam_file(folder).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def config_text(values: dict) -> str:
    """exam.toml's text for `values` (only KEPT keys)."""
    lines = ["# settings of this exam kept by OCRAM (nothing here needs editing by hand)"]
    # literal strings ('...'): Windows paths keep their backslashes
    lines += [f"{k} = '{v}'" if "'" not in str(v) else f"{k} = {json.dumps(str(v))}"
              for k, v in values.items() if v and k in KEPT]
    return "\n".join(lines) + "\n"


def save_config(folder: Path, values: dict) -> None:
    """Write build/exam.toml; a file of the old places is removed (moved: `values` came from it)."""
    path = folder / BUILD / EXAM_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(config_text(values), encoding="utf-8")
    for old in _old_exam_files(folder):
        old.unlink(missing_ok=True)


def exam_source(folder: Path) -> Path | None:
    """The exam source of a working folder: the one in exam.toml, else the only .typ."""
    name = config(folder).get("source")
    if name and (folder / name).exists():
        return folder / name
    sources = sorted(folder.glob("*.typ"))
    return sources[0] if len(sources) == 1 else None


def read_dir(folder: Path) -> Path:
    """build/read/: page images, answer crops, the results store. The processing/ or work/
    folder of an older working folder is moved to it."""
    new = folder / BUILD / READ
    if not new.exists():
        for old in (folder / "processing", folder / "work"):
            if (old / "results.sqlite").exists():
                new.parent.mkdir(exist_ok=True)
                old.rename(new)
                break
    results_db(new)   # a store left in export/exam_info/: moved back
    return new


def results_db(work: Path) -> Path:
    """The results store of a read folder: results.sqlite in it. One left in
    export/exam_info/ by a previous version is moved back."""
    db = work / "results.sqlite"
    if not db.exists() and work.name == READ and work.parent.name == BUILD:
        old = info_dir_old(work.parent.parent) / "results.sqlite"
        if old.exists():
            work.mkdir(parents=True, exist_ok=True)
            old.rename(db)
    return db


def exam_folder_of(read: Path) -> Path:
    """The working folder of a read folder (build/read/; older folders: processing/)."""
    return read.parent.parent if read.parent.name == BUILD else read.parent


def _built(source: Path, name: str) -> Path:
    """A file made by the build or the print, in build/ (in an unpacked snapshot, build/read/exam/:
    next to the source)."""
    new, flat = source.parent / BUILD / name, source.parent / name
    return flat if flat.exists() and not new.exists() else new


def layout_file(source: Path) -> Path:
    return _built(source, source.stem + ".omr.csv")


def items_file(source: Path) -> Path:
    """The question texts and solutions recorded by the build (ocram/items.py)."""
    return _built(source, source.stem + ".items.json")


def copies_file(source: Path) -> Path:
    """copies.csv: who got which copy printed with a name."""
    return _built(source, "copies.csv")


def print_pdf(source: Path) -> Path:
    """Default path of the exam copies PDF of an exam: export/<name>_copies_to_print.pdf."""
    return source.parent / EXPORT / (source.stem + "_copies_to_print.pdf")


def compiled_copy(source: Path) -> Path:
    """The last version of the source that built, kept by the build: build/<name>.typ.good (the
    editor offers it when the source can't be read)."""
    return source.parent / BUILD / (source.name + ".good")


def roster_path(folder: Path) -> Path | None:
    """The class list of the folder: class_list.csv, if it is there."""
    path = folder / CLASS_LIST
    return path if path.exists() else None


def save_class_list(folder: Path, students: list[Student] | None, label: str = DEFAULT_LABEL) -> None:
    """The class list of a working folder (plan/6-identifier-roster.md): class_list.csv, and the
    label printed before the identifier line in exam.toml (given to the style at the next build).
    None: no class list, the default label."""
    label = label.strip() or DEFAULT_LABEL
    if students:
        write_roster(students, folder / CLASS_LIST)
    else:
        (folder / CLASS_LIST).unlink(missing_ok=True)
    save_config(folder, config(folder) | {"id_label": label if students else ""})
