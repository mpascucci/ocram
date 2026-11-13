"""Exports (part 4): the scores (<course>_<title>_scores.csv, .xlsx or .ods) and one annotated PDF per sheet.

The annotated PDF is made of the aligned page images (straightened, so upside-
down scans come out right), with the corrector's marks in red where they were
placed, each item's score in the right margin next to its answer, the total at
the top of page 1, and the comments: inline ones as PDF text annotations at
their spot, numbered ones as [n] stamps with their text on a feedback sheet at
the end (only if the student has numbered comments).
"""

from .common import (
    PT,
    RED,
    BLUE,
    NOTE_FILL,
    layout_of,
    _fmt,
)
from .sheets import (
    FORMATS,
    export_scores,
    _number,
    PlotTables,
    plot_tables,
    _write_xlsx,
    _write_ods,
    _ods_chart,
)
from .pdfs import (
    _anchor,
    _draw_mark,
    LINE_GAP_MM,
    _draw_zero,
    _note_rect,
    score_line,
    annotated_pdf,
    _feedback_sheet,
)
from .bundle import (
    ExportSummary,
    _safe,
    scores_name,
    remove_old_pdfs,
    export_all,
    EXPORTED,
    EXPORT_KEYS,
    results_hash,
    export_state,
)

from .bookmarks import BOOKMARKS_PDF, bookmarks_pdf
from .htmlexport import (
    HtmlSummary,
    KeyLostError,
    export_html,
    html_export_state,
    html_results_hash,
    needs_new_key,
    password_of,
    preview_html,
    read_report,
    index_page,
)

__all__ = ['BOOKMARKS_PDF', 'bookmarks_pdf', 'HtmlSummary', 'KeyLostError', 'export_html', 'html_export_state', 'html_results_hash', 'needs_new_key', 'password_of', 'preview_html', 'read_report', 'index_page', 'PT', 'RED', 'BLUE', 'NOTE_FILL', 'layout_of', '_fmt', 'FORMATS', 'export_scores', '_number', 'PlotTables', 'plot_tables', '_write_xlsx', '_write_ods', '_ods_chart', '_anchor', '_draw_mark', 'LINE_GAP_MM', '_draw_zero', '_note_rect', 'score_line', 'annotated_pdf', '_feedback_sheet', 'ExportSummary', '_safe', 'scores_name', 'remove_old_pdfs', 'export_all', 'EXPORTED', 'EXPORT_KEYS', 'results_hash', 'export_state']
