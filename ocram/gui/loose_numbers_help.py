"""The table of cases of the loose match for numbers (Settings > Offline AI features), opened by the (i)
next to its switch. It lists what `ocram/grading/numbers.py` accepts; `tests/test_numbers.py` pins the same cases."""

from nicegui import ui

from .common import open_once

# (kind, solution, answers that match / don't)
MATCHES = (
    ("Decimal comma", "0.9834", "0,9834"),
    ("More digits that round to the solution", "0.9834", "0.98341"),
    ("", "0.12", "0.121, 0.1204"),
    ("Percent and value", "45.6%", "0.456"),
    ("", "0.456", "45.6%, 45,6 %"),
    ("Same value, other form", "0.5", ".5, 0.50, +0.5, 1/2"),
    ("", "-0.5", "−0.5"),
    ("Thousands separators", "1234.5", "1 234,5, 1,234.5, 1.234,5"),
    ("Powers of ten", "0.0012", "1.2e-3, 1.2 × 10^-3"),
    ("Fractions", "1/3", "0.333"),
    ("", "1/2", "2/4"),
    ("Several numbers, same text around", "0.0822 ≤ P ≤ 0.0825", "0.0822 \\leq P \\leq 0.0825"),
    ("A unit stays", "12.5 km", "12,5 km"),
    ("Spaces inside a lone number", "0.9834", "0. 9834, 0 .9834"),
    ("", "98.34%", "98 .34 %"),
)
FEWER = (
    ("Correctly rounded", "0.121", "0.12"),
    ("", "0.429", "0.43"),
    ("", "0.9834", "98.3%, 0.98"),
    ("A tie: either way", "0.435", "0.43, 0.44"),
    ("Carry", "0.9999", "1.000"),
)
NEVER = (
    ("Another last digit", "0.9834", "0.9835, 0,9835, 0.9833, 0.9836"),
    ("", "98.34%", "0.9835"),
    ("", "0.9834", "98.33%, 98.35%"),
    ("Fewer digits, without the second switch", "0.9834", "0.98, 98.3%"),
    ("Not the rounding, even with it", "0.429", "0.42 (truncated)"),
    ("", "0.9834", "1, 0.9, 97%"),
    ("A percent sign is missing", "0.456", "45.6"),
    ("A whole number is exact", "12", "13, 12.1, 10"),
    ("Another text around the number", "12.5 km", "12.5 m, 12.5, 12,6 km"),
    ("", "0.0822 ≤ P ≤ 0.0825", "0.0822 ≤ P, 0.0822 < P ≤ 0.0825, … ≤ 0.0826"),
    ("Several numbers or a unit: inner spaces count", "3 4", "34"),
    ("", "12.5 km", "12. 5 km"),
    ("Other fractions or no numbers", "1/2", "1/3"),
    ("", "hello", "hallo"),
)


def _table(title: str, text: str, rows: tuple) -> None:
    ui.label(title).classes("font-bold mt-3")
    ui.label(text).classes("text-sm text-grey-8")
    columns = [{"name": "kind", "label": "Case", "field": "kind", "align": "left"},
               {"name": "solution", "label": "Solution", "field": "solution", "align": "left"},
               {"name": "answer", "label": "Answer", "field": "answer", "align": "left"}]
    body = [{"id": i, "kind": k, "solution": s, "answer": a} for i, (k, s, a) in enumerate(rows)]
    ui.table(columns=columns, rows=body, row_key="id", pagination=0) \
        .props("dense flat bordered hide-bottom").classes("w-full")


def loose_numbers_dialog() -> None:
    """Open the table of cases."""
    with ui.dialog() as dialog, ui.card().classes("w-[56rem] max-w-full").mark("loose-numbers-help"):
        ui.label("Loose match for numbers: which answers match").classes("text-lg font-bold")
        ui.label("Only the blue zigzag of a gap follows this match, never a score. An answer matches when "
                 "it has the same value as the solution and the text around the numbers is equal.") \
            .classes("text-sm")
        _table("Matches", "With the loose match switched on.", MATCHES)
        _table("Matches only with \"Accept fewer digits, if correctly rounded\"",
               "The answer is the solution correctly rounded to the answer's last digit.", FEWER)
        _table("Never matches", "Flagged with the zigzag.", NEVER)
        with ui.row().classes("w-full justify-end mt-2"):
            ui.button("Close", on_click=dialog.close).props("flat")
    open_once(dialog)
