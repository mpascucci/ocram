"""The loose match of numerical answers (ocram/grading/numbers.py, the `loose_numbers` setting)."""

import pytest

from ocram.grading.model_reading import _same_answer
from ocram.gui import settings


def loose(answer, solution):
    return _same_answer(answer, solution, True)


@pytest.mark.parametrize("solution, answer", [
    ("$0.9834$", "0,9834"),                                                      # decimal comma
    ("$0.9834$", "0.98341"),                                                     # more digits, rounds to the solution
    ("$45.6%$", "0.456"), ("0.456", "45.6%"), ("0.456", "45,6 %"),               # percent
    ("0.5", ".5"), ("0.5", "0.50"), ("0.5", "+0.5"), ("-0.5", "−0.5"),           # forms of one value
    ("1234.5", "1 234,5"), ("1234.5", "1,234.5"), ("1234.5", "1.234,5"), ("1234567.0", "1,234,567.0"),
    ("0.0012", "1.2e-3"), ("0.0012", r"1.2 \times 10^{-3}"), ("1.2e-3", "0.0012"),
    ("$0.5$", "1/2"), ("1/3", "0.333"), ("1/2", "2/4"),                          # fractions
    ("$0.0822 ≤ P ≤ 0.0825$", r"0.0822 \leq P \leq 0.0825"),                    # several numbers
    ("12.5 km", "12,5 km"),                                                      # the unit stays
])
def test_numbers_that_match(solution, answer):
    assert loose(answer, solution), (solution, answer)


@pytest.mark.parametrize("solution, answer", [
    ("$0.9834$", "0.9835"), ("$0.9834$", "0,9835"), ("$0.9834$", "0.9833"),     # another last digit
    ("$0.9834$", "0.9836"), ("$0.9834$", "0.98"),                                # two units off; fewer digits
    ("$0.0822 ≤ P ≤ 0.0825$", r"0.0822 \leq P \leq 0.0826"), ("12.5 km", "12,6 km"),
    ("0.456", "45.6"),                                                           # no percent sign: ambiguous
    ("12", "13"), ("120", "121"), ("12", "12.1"),                                # a whole-number solution is exact
    ("12.5 km", "12.5 m"), ("12.5 km", "12.5"),                                  # another text around the number
    ("0.0822 ≤ P ≤ 0.0825", "0.0822 ≤ P"), ("0.0822 ≤ P ≤ 0.0825", "0.0822 < P ≤ 0.0825"),
    ("$a/b$", "b/a"), ("1/2", "1/3"), ("hello", "hallo"),                        # no numbers, other text
])
def test_numbers_that_do_not_match(solution, answer):
    assert not loose(answer, solution), (solution, answer)


def test_the_rule_is_off_by_default():
    assert not _same_answer("0.9835", "$0.9834$")                  # strict, as before
    assert _same_answer("0.9834", "$0.9834$")                      # but the dollars never count
    assert settings.DEFAULTS["loose_numbers"] is False
    assert "loose_numbers" in settings.BOOLS                       # saved in gui.toml like the other switches


@pytest.mark.parametrize("solution, answer", [
    ("0.9834", "98.34%"), ("98.34%", "0.9834"), ("$98.34%$", "0,9834"),          # the percent's last digit is its own
])
def test_percent_and_value_forms_of_the_same_number(solution, answer):
    assert loose(answer, solution), (solution, answer)


@pytest.mark.parametrize("solution, answer", [
    ("0.9834", "98.36%"), ("0.9834", "98.3%"), ("98.34%", "0.9836"),
    ("0.9834", "98.33%"), ("0.9834", "98.35%"), ("98.34%", "0.9835"),            # one unit of the last digit off
])
def test_percent_two_units_off_or_fewer_digits_are_flagged(solution, answer):
    assert not loose(answer, solution), (solution, answer)


@pytest.mark.parametrize("solution, answer", [
    ("0.121", "0.12"), ("0.429", "0.43"), ("0.9834", "98.3%"), ("0.9834", "0.98"),   # correctly rounded
    ("0.435", "0.43"), ("0.435", "0.44"),                                              # a tie: either way
    ("0.9999", "1.000"),                                                               # carry
    ("0.12", "0.121"), ("0.12", "0.1204"),                                             # more digits: within the last digit
])
def test_fewer_digits_if_correctly_rounded(solution, answer):
    assert _same_answer(answer, solution, True, True), (solution, answer)


@pytest.mark.parametrize("solution, answer", [
    ("0.429", "0.42"), ("0.121", "0.13"), ("0.9834", "1"), ("0.9834", "0.9"),       # truncated, off, whole number
    ("0.9834", "97%"), ("12", "10"),                                                   # not the rounding / a count
])
def test_fewer_digits_not_rounded_are_flagged(solution, answer):
    assert not _same_answer(answer, solution, True, True), (solution, answer)


def test_fewer_digits_needs_its_switch():
    assert not _same_answer("0.43", "0.429", True, False)          # fewer digits: flagged unless the switch is on
    assert _same_answer("0.43", "0.429", True, True)
    assert _same_answer("0.4290", "0.429", True, False)            # more digits that round to the solution: the loose match alone
    assert not _same_answer("0.43", "0.4291", True, False)
    assert _same_answer("0.43", "0.4291", True, True)
    assert not _same_answer("0.43", "0.4291", False, True)         # without the loose match nothing applies
    assert settings.DEFAULTS["numbers_fewer_digits"] is False and "numbers_fewer_digits" in settings.BOOLS


@pytest.mark.parametrize("solution, answer", [
    ("0.9834", "0. 9834"), ("0.9834", "0 .9834"), ("0.9834", " 0.98 34 "),       # spaces the model put inside a number
    ("98.34%", "98 .34 %"), ("0.9834", "98.34 %"), ("0.0012", "1.2 e-3"),
    ("1234.5", "1 234,5"), ("1234.5", "1234 ,5"), ("-0.5", "- 0.5"),
])
def test_spaces_inside_a_dry_number_do_not_count(solution, answer):
    assert loose(answer, solution), (solution, answer)


@pytest.mark.parametrize("solution, answer", [
    ("3 4", "34"), ("3; 4", "3 4"),            # several numbers: their spaces mean something
    ("12.5 km", "12. 5 km"),                   # a number with a unit is not a dry value: unchanged
    ("0.9834", "0. 9836"),                     # spaces removed, but the value is still two units off
])
def test_spaces_stay_where_the_answer_is_not_a_single_number(solution, answer):
    assert not loose(answer, solution), (solution, answer)
