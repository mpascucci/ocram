"""GUI settings remembered between sessions, in a user config file (not in the
work folder, not in this project): %APPDATA%\\ocram\\gui.toml on Windows,
~/.config/ocram/gui.toml elsewhere; OCRAM_CONFIG overrides the path.

Model settings (Settings tab), one group per use of the local model: answer
transcription, comment suggestions, student identification. Timeouts are in
seconds; max lengths are in tokens (Ollama's num_predict).
"""

import json
import os
import re
import tomllib
from pathlib import Path

from .. import grades

# image display size: CSS pixels per mm of the page. real = the printed size (96 dpi: 96 / 25.4),
# small 70% of it, big 130%
DISPLAY = {"small": round(96 / 25.4 * 0.7, 2), "real": round(96 / 25.4, 2), "big": round(96 / 25.4 * 1.3, 2)}
# image quality for the model: scale applied before sending the image
QUALITY = {"original": 1.0, "1/2": 1 / 2, "1/3": 1 / 3}
# grading: seconds the Done button is seen filled before the next answer opens
DONE_DELAY = {"0 s": 0.0, "0.2 s": 0.2, "0.4 s": 0.4, "0.7 s": 0.7, "1 s": 1.0, "1.5 s": 1.5}
# the Stamp pen (tablet grading): seconds a stroke is remembered, and shown, after it ended: strokes
# closer than that make one writing, and each is erased when it is older
STAMP_DELAY = {"0.3 s": 0.3, "0.5 s": 0.5, "0.7 s": 0.7, "1 s": 1.0}
# grading: how the points of an answer are drawn, a bar or pixel hearts (one per error point)
LIFE_STYLES = {"Bar": "bar", "Hearts": "hearts"}
# grading: the steps of the manual score's slider
MANUAL_PRECISION = {"1": 1.0, "0.5": 0.5, "0.25": 0.25}
# grading: the font size of the inline comments, in points of the printed page (the annotated PDFs use it too;
# the answer images are 300 dpi: 1 pt = 300 / 72 = 4.17 px there)
COMMENT_FONTS = {f"{pt} pt": pt for pt in (6, 7, 8, 9, 10, 11, 12, 14)}
# grading: the line traced by dragging an error mark (X, ~), on the image and in the annotated PDFs
ERROR_LINES = {"Dashed": "dashed", "Continuous": "continuous", "Wave": "wave"}
# the main colour of the exam PDFs (titles, numbers, the heading band), a light and a dark version
# of each; the style writes in a darker shade of a light colour, and in black on it (white on a dark one)
ID_LABELS = ("ID", "Email")   # what the identifier line can ask for when no class list decides it (the editor's switch)

EXAM_COLORS = {
    "#EF4444": "Red (light)", "#991B1B": "Red (dark)",
    "#F97316": "Orange (light)", "#9A3412": "Orange (dark)",
    "#FACC15": "Yellow (light)", "#A16207": "Yellow (dark)",
    "#22C55E": "Green (light)", "#166534": "Green (dark)",
    "#14B8A6": "Teal (light)", "#115E59": "Teal (dark)",
    "#38BDF8": "Sky (light)", "#075985": "Sky (dark)",
    "#3B82F6": "Blue (light)", "#1E40AF": "Blue (dark)",
    "#A855F7": "Purple (light)", "#6B21A8": "Purple (dark)",
    "#EC4899": "Pink (light)", "#9D174D": "Pink (dark)",
    "#B08968": "Brown (light)", "#7C4A1E": "Brown (dark)",
    "#9CA3AF": "Grey (light)", "#374151": "Grey (dark)",
}
EXPORT_FORMATS = {"ods": "OpenOffice", "xlsx": "Excel", "csv": "CSV"}   # the summary table (export.FORMATS)
HTML_NAMES = {"id": "Student ID", "token": "Token"}   # the HTML pages' file names (export.htmlexport.NAME_KINDS)
# identification: the sheets listed
IDENT_FILTERS = {"to_confirm": "To confirm", "confirmed": "Confirmed", "all": "All"}
# the languages offered for the answers' handwriting (the transcription prompt names it); any other can be typed
TRANSCRIBE_LANGUAGES = ("English", "Italian", "French", "Spanish", "German", "Portuguese", "Dutch", "Arabic",
                        "Russian", "Chinese", "Japanese")
DEFAULTS = {"display": "real", "quality": "original",
            "transcribe_language": "English",   # the language the answers are written in, told to the model (all exams)
            "stats_grader": "", "stats_hardware": "",   # the grading statistics' export dialog: remembered
            "transcribe_model": "qwen3.5:4b", "transcribe_timeout": 10, "transcribe_tokens": 1024,
            # the batch (Transcribe all): after 3 answers of a question the timeout is estimated from their times
            # (ident.estimate_timeout; transcribe_timeout serves until then); reset for each question
            "transcribe_auto_timeout": True,
            "comment_model": "qwen2.5-coder:3b", "comment_timeout": 10, "comment_tokens": 200,
            "comment_variety": 0.7,   # the model's temperature, 0-1: 0 the same comment at each click
                                      # (transcription and identification stay at 0)
            "ident_model": "", "ident_model2": "",   # "": none chosen (the wizard or Settings sets them)
            "ident_use_model2": False,   # identification: the second model reads again the sheets the first can't match
            # identification requests: the timeout of the fast model's first reading (downscaled crop) and of the
            # full-size readings; with the automatic one, the timeouts serve for the first readings only
            # (ident.estimate_timeout); the answer length in tokens
            "ident_auto_timeout": True, "ident_timeout_downscaled": 10, "ident_timeout_full_sized": 20,
            "ident_tokens": 150,
            # converting an exam (the Exam editor's Convert dialog): the model chosen there ("": the
            # largest qwen3.5 the memory allows, convert.default_model); timeout and answer length not
            # shown in the app
            "conversion_model": "", "conversion_timeout": 600, "conversion_tokens": 8192,
            "negative_crops": True,   # dark theme only: the answer crops shown as a negative (Grading footer switch)
            "dark_theme": False,   # the app in a dark theme (Settings, GUI settings)
            "init_dialog": True,   # Initialize: the dialog telling to go to the Exam editor tab, shown each time
            "conversion_discard": True,   # Convert, offline model: the solutions it writes emptied
            "conversion_solutions": False,   # Import, chat: the prompt asks the model to write the solutions
            "conversion_file": False,   # Import, chat: the prompt asks for a file to download (else in the chat)
            "generate_dir": "",   # the working folder of the generation section
            "correct_dir": "",    # the working folder of the correction section (Scan and read)
            "exams_root": "",  # where the file dialogs start when nothing else is known ("": the home folder)
            "tex": "",         # exam source in the project folder, chosen in Process
            "editor_preview": True,   # exam editor: the preview of the last build shown beside the cards
            "editor_build_on_save": True,    # exam editor: Save also builds
            "gap_char": 5.0,    # fill the gaps: a gap is the answer's characters × this (mm per letter), plus 5 mm
            "gap_min": 1.5,     # fill the gaps: the shortest gap, in cm (all three: GAP_RANGES)
            "gap_round": 1.0,   # fill the gaps: a gap is rounded up to a multiple of this, in mm
            "gap_pad": 1.0,     # fill the gaps: the space before and after a gap, in mm
            "gap_boxed": False, # fill the gaps: a frame instead of a ruled line
            "gap_height": 7.5,  # fill the gaps: the height of a gap, in mm
            # the points written into a new sub-question (Add sub-question), per type (editor.SUB_TYPES):
            # error budget and weight, "" for the style's default (not written)
            **{f"points_{kind}_{what}": "" for kind in ("choice", "fill-gaps", "open-question", "drawing")
               for what in ("budget", "weight")},
            "editor_solutions": False,   # exam editor: the preview shows the solutions PDF (else the proof-reading exam PDF)
            "editor_split": 0.55,     # exam editor: the cards' share of the width, the rest the preview
            "code_in_title": True,   # the exam PDFs' big title starts with the course code (and session): CP1-2 – Title
            "exam_color": "#1E40AF",   # the main colour of the exam PDFs (EXAM_COLORS)
            "id_label": "ID",   # the label of the identifier line without a class list (ID_LABELS): the default of new exams
            "print_named_copies": False,   # Generate, card 4 (with a class list): print the students' names on the copies
            "print_two_sided": False,   # Generate, card 4: the copies PDF for two-sided printing
            # the note printed in place of the answer space of separate-sheet: true ("": this default)
            "separate_note": "Answer on a separate sheet",
            # the instructions box: the user's own rules (after the default ones, one per line) and
            # own text, as last saved in an exam; offered to the other exams and new ones
            "my_rules": "", "my_own_text": "",
            "auto_next": True,  # grading: the next answer opens when one is marked done
            "shown_pad": True,  # grading: answers shown with half a line of the page more above and below
            # Settings, Tablet: the app listens on the local network for paired tablets. Read when the app starts
            # (the address it listens on can't change while it runs); off: only this computer's browser can connect
            "tablet_grading": False,
            "swipe_help": True,        # grading on a tablet: the two-finger swipe help dialog at each opening
            "loose_numbers": False,    # grading: a number written in another form (same value) is no zigzag
            "numbers_fewer_digits": False,   # ... and one correctly rounded to fewer digits (0.12 for 0.121); needs the above
            "manual_precision": "0.5",   # grading: the manual score's steps, in weighted points (MANUAL_PRECISION)
            "ai_comment_tools": False,   # grading: the model's buttons and transcription boxes (Transcribe, Auto comment) shown
            "comment_font": "8 pt",   # grading: the font size of the inline comments (COMMENT_FONTS)
            "comment_wrap": 60,   # grading: the characters per line of an inline comment drawn on the answer
            "stamp_delay": "0.5 s",   # grading, Stamp pen: how long a stroke is remembered and shown (STAMP_DELAY)
            "life_style": "Hearts",   # grading: the error life bar (LIFE_STYLES)
            "error_line_style": "Dashed",   # grading: the line of a dragged error mark (ERROR_LINES)
            "error_line_width": 0.3,        # grading: its thickness, in mm (in GAP_RANGES: its bounds)
            "done_delay": "0.4 s",   # grading: after Done, before the next answer opens (DONE_DELAY)
            "scan_advice_open": True,  # scan and read: the How to scan card unfolded
            "ident_perfect_min": 95,  # identification: a perfect match (Confirm all) from this match (%) ...
            "ident_good_min": 75,     # identification: a proposal is a good match from this match (%) ...
            "ident_margin_min": 15,   # ... when the runner-up's match is at least this many points lower
            "ident_filter": "all",    # identification: the sheets listed (IDENT_FILTERS)
            "grading_open": False,    # results: the Grading card unfolded
            "distribution_open": True,   # results: the Score distribution card unfolded
            "averages_open": True,       # results: its Average score per question unfolded
            "calibration_card_open": False,   # home: the Printer and scanner calibration card unfolded
            "aggregate_exams": "",   # aggregate: the exams in the list, one per line: weight, a tab, the working folder
            # aggregate: the weighted items that aren't exams, one per line: weight, default score, name (tab separated),
            # and the scores typed for students instead of the default: item, student, score (tab separated)
            "aggregate_items": "", "aggregate_values": "",
            "aggregate_order": "",   # aggregate: the columns' order, one per line: exam:<folder> or item:<name>; empty: the exams, then the items
            "aggregate_exams_open": True, "aggregate_scores_open": True,   # aggregate: its cards unfolded
            "aggregate_grading": "",   # aggregate: its grading (grades.SPEC_KEYS as JSON); empty: the default grading
            "aggregate_overrides": "",   # aggregate: the letters chosen by hand, one per line: letter, a tab, the student
            "aggregate_grading_open": False,   # aggregate: the Grading scale card unfolded
            "aggregate_by_name": True,   # aggregate: students matched by name (off: by identifier)
            "models_card_open": False,   # home: the Offline AI features card unfolded (folded by default)
            # the settings page: its cards unfolded
            "settings_root_open": True, "settings_scales_open": True, "settings_gui_open": True,
            "settings_ai_open": True, "settings_ident_open": True,
            # letter grades (grades.py): the method, scale or distribution, and the settings of both;
            # an exam's own in its exam.toml
            **grades.DEFAULT_SPEC,
            "export_format": "xlsx",     # export: the summary table, OpenOffice, Excel or CSV (EXPORT_FORMATS)
            "export_grade_sheet": True,  # export: the letter grades in a sheet of the workbook (not CSV)
            "export_plots": True,        # export: a sheet of statistics and charts in the workbook (not CSV)
            "export_open": False,        # export: the workbook opened when done (not CSV)
            "export_percent_pdfs": True,  # export: the percent score on the annotated PDFs
            "export_grade_pdfs": False,  # export: the grade on the annotated PDFs
            "html_password": True,       # export: each HTML page encrypted, opened with a password
            "html_names": "id",          # export: the HTML files named by the student ID or a token (HTML_NAMES)
            "html_percent": True,        # export: the percent score on the HTML pages
            "html_letters": False}       # export: the letter grade on the HTML pages


CHOICES = {"display": DISPLAY, "quality": QUALITY, "done_delay": DONE_DELAY, "stamp_delay": STAMP_DELAY, "life_style": LIFE_STYLES, "manual_precision": MANUAL_PRECISION,"error_line_style": ERROR_LINES, "comment_font": COMMENT_FONTS, "exam_color": EXAM_COLORS,
           "grade_method": grades.METHODS, "export_format": EXPORT_FORMATS, "html_names": HTML_NAMES,
           "ident_filter": IDENT_FILTERS}
# numbers with their own bounds (the editor's settings dialog): (lowest, highest, step)
GAP_RANGES = {"gap_char": (2.0, 15.0, 0.5), "gap_min": (0.5, 5.0, 0.5), "gap_round": (1.0, 10.0, 1.0), "gap_pad": (0.0, 10.0, 0.5),
              "gap_height": (5.0, 15.0, 0.5),
              "error_line_width": (0.1, 1.0, 0.1)}
BOOLS = {k for k, v in DEFAULTS.items() if isinstance(v, bool)}
NUMBERS = {k for k, v in DEFAULTS.items() if isinstance(v, int)} - BOOLS
FRACTIONS = {k for k, v in DEFAULTS.items() if isinstance(v, float)} - set(GAP_RANGES)   # from 0 to 1


NO_IDENT_MODEL = "No identification model is chosen: choose one in Settings, Offline AI features."


def ident_timeouts(s: dict):
    """The identification's request timeouts (ident.IdTimeouts) from the settings."""
    from ..ident import IdTimeouts
    return IdTimeouts(float(s["ident_timeout_downscaled"]), float(s["ident_timeout_full_sized"]),
                      bool(s["ident_auto_timeout"]))


def ident_fallback(s: dict) -> str:
    """The identification's second model, "" when its switch is off (or none is chosen)."""
    return s["ident_model2"] if s["ident_use_model2"] else ""


def light_color(color: str) -> bool:
    """Whether an exam colour takes black text on it, not white: only the light yellow."""
    return EXAM_COLORS.get(color, "") == "Yellow (light)"


def dark_color(color: str) -> str:
    """The dark exam colour of the same hue (a dark colour: itself), for text in the colour."""
    hue = EXAM_COLORS.get(color, "").removesuffix(" (light)").removesuffix(" (dark)")
    return next((c for c, name in EXAM_COLORS.items() if name == f"{hue} (dark)"), color)


def path() -> Path:
    if os.environ.get("OCRAM_CONFIG"):
        return Path(os.environ["OCRAM_CONFIG"])
    base = Path(os.environ["APPDATA"]) if os.name == "nt" and os.environ.get("APPDATA") else Path.home() / ".config"
    return base / "ocram" / "gui.toml"


def load() -> dict:
    settings = dict(DEFAULTS)
    try:
        saved = tomllib.loads(path().read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return settings
    for key, value in saved.items():
        if key in BOOLS:
            if isinstance(value, bool):
                settings[key] = value
        elif key in NUMBERS:
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                settings[key] = value
        elif key in GAP_RANGES:
            low, high, _ = GAP_RANGES[key]
            if isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high:
                settings[key] = float(value)
        elif key in FRACTIONS:
            if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1:
                settings[key] = float(value)
        elif key in DEFAULTS and isinstance(value, str):
            settings[key] = value
    for key, options in CHOICES.items():
        if settings[key] not in options:
            settings[key] = DEFAULTS[key]
    return settings


def exams_root(settings: dict) -> Path:
    """The exams root folder (Settings): the home folder if none is set or it no longer exists."""
    root = Path(settings["exams_root"]).expanduser() if settings["exams_root"] else Path.home()
    return root if root.is_dir() else Path.home()


def save(settings: dict) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# OCRam grading GUI settings (written by the GUI)"]
    # literal strings ('...'): Windows paths keep their backslashes
    lines += [f"{key} = {str(settings[key]).lower()}" if key in BOOLS else
              f"{key} = {settings[key]}" if key in NUMBERS | FRACTIONS | set(GAP_RANGES) else
              f"{key} = '{settings[key]}'" if not re.search(r"['\n\r\t]", str(settings[key])) else
              f"{key} = {json.dumps(str(settings[key]))}" for key in DEFAULTS]   # quotes, lines: a basic string
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
