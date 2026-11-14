"""The loose match of dry numerical answers (setting `loose_numbers`): numbers are compared on value.

A solution `0.9834` accepts `0.98340` or `0.98341` (what rounds to it) but not `0.9835`, and
`45.6%` accepts `0.456`. The numbers are read whatever their form: decimal comma or point,
thousands separators, `.5`, `1.2e-3`, `1.2×10^-3`, a `%` (divided by 100), a fraction `1/2`. The text
around the numbers (symbols, units) must be equal. A whole-number solution (`12`) is never loosened:
a count is exact. Only a visual help uses this (gap zigzags, `model_reading.wrong_gaps`), never a mark.
"""

import re
from dataclasses import dataclass
from decimal import Decimal

THIN = " '  "   # thousands separators besides `,` and `.`
TOKEN = re.compile(
    r"(?<![\w.,])(?P<fraction>\d+/\d+)(?![\w/.,])"                                  # 1/2
    r"|(?<![\w.,])(?P<number>"
    r"(?:(?<![\w).,])[+-])?"                                                          # a sign, not an operator
    rf"(?:\d{{1,3}}(?:,\d{{3}})+\.\d+|\d{{1,3}}(?:\.\d{{3}})+,\d+"                   # 1,234.5   1.234,5
    rf"|\d{{1,3}}(?:[.,]\d{{3}}){{2,}}"                                               # 1,234,567
    rf"|\d{{1,3}}(?:[{THIN}]\d{{3}})+(?:[.,]\d+)?"                                    # 1 234,5
    r"|\d+(?:[.,]\d+)?|[.,]\d+)"                                                      # 12   0,5   .5
    r"(?:[eE][+-]?\d+|×10\^[+-]?\d+)?(?:\s?%)?)")                                     # 1.2e-3   1.2×10^-3   45.6 %


@dataclass(frozen=True)
class Number:
    value: Decimal
    ulp: Decimal | None   # one unit of the last digit written; None for a fraction (exact)
    whole: bool           # a plain whole number: never loosened


def _parse(match: re.Match) -> Number:
    if match.group("fraction"):
        a, b = match.group("fraction").split("/")
        return Number(Decimal(a) / Decimal(b) if int(b) else Decimal(0), None, False)
    text = match.group("number")
    percent = text.endswith("%")
    text = text.removesuffix("%").rstrip()
    exponent = 0
    exp = re.search(r"[eE]([+-]?\d+)$|×10\^([+-]?\d+)$", text)
    if exp:
        exponent = int(exp.group(1) or exp.group(2))
        text = text[:exp.start()]
    both = re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+\.\d+", text)
    both_inverted = re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+,\d+", text)
    if both:
        text = text.replace(",", "")
    elif both_inverted:
        text = text.replace(".", "").replace(",", ".")
    elif re.search(rf"[{THIN}]", text):
        text = re.sub(rf"[{THIN}]", "", text).replace(",", ".")
    elif len(re.findall(r"[.,]", text)) >= 2 and not re.search(r"[.,]\d{1,2}$|[.,]\d{4,}$", text):
        text = re.sub(r"[.,]", "", text)
    else:
        text = text.replace(",", ".")
    decimals = len(text.split(".")[1]) if "." in text else 0
    value = Decimal(text) * Decimal(10) ** exponent
    ulp = Decimal(10) ** (exponent - decimals)
    whole = decimals == 0 and not exp and not percent
    if percent:
        value, ulp = value / 100, ulp / 100
    return Number(value, ulp, whole)


def numbers_of(text: str) -> tuple[str, list[Number]]:
    """The text with each number replaced by `#`, and the numbers."""
    found = []

    def take(match: re.Match) -> str:
        found.append(_parse(match))
        return "#"
    return TOKEN.sub(take, text), found


def _close(solution: Number, answer: Number, fewer_digits: bool) -> bool:
    if solution.whole:
        return solution.value == answer.value
    tolerance = solution.ulp if solution.ulp is not None else answer.ulp
    if tolerance is None:   # two fractions
        return abs(solution.value - answer.value) <= Decimal("1e-12")
    # the same value: an answer with more digits rounds to the solution (half a unit of its last
    # digit), a different last digit (0.9835 for 0.9834) does not match
    if abs(solution.value - answer.value) <= tolerance / 2:
        return True
    # an answer with fewer digits is the solution correctly rounded to the answer's last digit
    # (0.12 or 0.43 for 0.121 or 0.429); not a whole number (1 for 0.9834)
    return (fewer_digits and not answer.whole and solution.ulp is not None and answer.ulp > solution.ulp
            and abs(solution.value - answer.value) <= answer.ulp / 2)


def without_spaces(solution: str, answer: str) -> str:
    """A dry numerical value (the solution is only a number): the spaces the model put inside the
    answer's number are removed (`0. 9834`, `98 .34 %`). Several numbers or other text: unchanged."""
    joined = "".join(answer.split())
    if TOKEN.fullmatch(solution.strip()) and TOKEN.fullmatch(joined):
        return joined
    return answer


def same_numbers(solution: str, answer: str, fewer_digits: bool = False) -> bool:
    """The two texts (already in the neutral form of `model_reading`) hold the same numbers (an
    answer with more digits must round to the solution; `fewer_digits`: or the answer is the
    solution correctly rounded to fewer digits), in the same text. Spaces inside a dry numerical answer don't count."""
    answer = without_spaces(solution, answer)
    skeleton_s, numbers_s = numbers_of(solution)
    skeleton_a, numbers_a = numbers_of(answer)
    return (bool(numbers_s) and len(numbers_s) == len(numbers_a)
            and "".join(skeleton_s.split()) == "".join(skeleton_a.split())
            and all(_close(s, a, fewer_digits) for s, a in zip(numbers_s, numbers_a)))
