"""Grading model on top of the results store (part 4): scores, marks, comments,
identification decisions and flags. Used by the GUI and by the exports.

Scoring (plan/4-gui.md):
    item score  = (error_budget - errors) / error_budget * weight, floored at 0
    errors      = sum of marks: X = 1, ~ = 0.5, 0 = all of the item's points
    exam score  = sum of item scores / W * 100, W = total weight of the non-bonus items
"""

from .item_model import (
    MARK_VALUES,
    ZERO,
    MANUAL,
    MARK_KINDS,
    COMMENT_MODES,
    remember_comment,
    wrap_comment,
    Item,
    _sort_key,
    items,
    item_score,
    errors_of,
    set_item_params,
)
from .marks import (
    answer_status,
    can_confirm,
    set_done,
    answer_warning,
    crops_of,
    marks_of,
    add_mark,
    delete_mark,
    is_zero,
    answer_start,
    set_zero,
    manual_score,
    set_manual_score,
    manual_copies,
    shown_marks,
    wave_points,
)
from .notes import (
    handwriting_of,
    add_handwriting,
    handwriting_png,
    handwriting_at,
    delete_handwriting,
    comments_of,
    comment_numbers,
    add_comment,
    draft,
    verdict,
    set_draft,
    update_comment,
    delete_comment,
    _comment_event,
    comment_library,
    set_comment_mode,
    is_commented,
)
from .identity import (
    SheetScore,
    sheet_score,
    sheet,
    student,
    students,
    candidates,
    grade_overrides,
    set_grade_override,
    score_overrides,
    set_score_override,
    confirm_student,
    _confirm_event,
    NO_ID,
    has_class_list,
    shown_identifier,
    confirm_typed_student,
    unconfirm_student,
    assign_none,
    set_absent,
    absent_score,
)
from .pages import (
    open_flags,
    scanned_page,
    copy_pages,
    missing_pages,
    suggest_assignment,
    unconfirmed,
    ident_blocked,
    grading_blocked,
    export_blocked,
    copy_choices,
    copy_summary,
    page_scan,
    page_pdf,
    copy_pdf,
    page_image,
)
from .bookmarks import is_bookmarked, set_bookmark, bookmarked
from .model_reading import (
    transcription,
    _same_answer,
    wrong_gaps,
    review_gap,
    gap_ticks,
    unreview_gap,
    model_progress,
    has_written_answers,
    has_text_areas,
    edit_transcription,
    save_transcription,
)

__all__ = ['MARK_VALUES', 'ZERO', 'MANUAL', 'MARK_KINDS', 'COMMENT_MODES', 'remember_comment', 'wrap_comment', 'Item', '_sort_key', 'items', 'item_score', 'errors_of', 'set_item_params', 'answer_status', 'can_confirm', 'set_done', 'answer_warning', 'crops_of', 'marks_of', 'add_mark', 'delete_mark', 'is_zero', 'answer_start', 'set_zero', 'manual_score', 'set_manual_score', 'manual_copies', 'shown_marks', 'wave_points', 'handwriting_of', 'add_handwriting', 'handwriting_png', 'handwriting_at', 'delete_handwriting', 'comments_of', 'comment_numbers', 'add_comment', 'draft', 'verdict', 'set_draft', 'update_comment', 'delete_comment', '_comment_event', 'comment_library', 'set_comment_mode', 'is_commented', 'SheetScore', 'sheet_score', 'sheet', 'student', 'students', 'candidates', 'grade_overrides', 'set_grade_override', 'score_overrides', 'set_score_override', 'confirm_student', '_confirm_event', 'NO_ID', 'has_class_list', 'shown_identifier', 'confirm_typed_student', 'unconfirm_student', 'assign_none', 'set_absent', 'absent_score', 'open_flags', 'scanned_page', 'copy_pages', 'missing_pages', 'suggest_assignment', 'unconfirmed', 'ident_blocked', 'grading_blocked', 'export_blocked', 'copy_choices', 'copy_summary', 'page_scan', 'page_pdf', 'copy_pdf', 'is_bookmarked', 'set_bookmark', 'bookmarked', 'page_image', 'transcription', '_same_answer', 'wrong_gaps', 'review_gap', 'gap_ticks', 'unreview_gap','model_progress', 'has_written_answers', 'has_text_areas', 'edit_transcription', 'save_transcription']
