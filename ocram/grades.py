"""Letter grades from the final percentage, by one of two exclusive methods:

- scale: fixed thresholds, a list of (letter, lowest percentage), highest first; below the last
  threshold, the last letter. Written as text, e.g. "A=93 A-=90 B+=87 ... F=0".
- distribution (on a curve): hard thresholds first (from `a_from` %: A, the first letter;
  below `f_below` %: F), then the other students ranked by score, each letter taking its share of
  them, best first ("A=10 A-=10 ... D=10", shares in % adding up to 100). Equal scores get the
  same letter, the better one. F comes only from its threshold.

The settings of both: the default in the user settings (gui.toml, Settings), an exam's own in its
exam.toml (set in Results): the keys of SPEC_KEYS."""

DEFAULT = "A=93 A-=90 B+=87 B=83 B-=80 C+=77 C=73 C-=70 D=60 F=0"
PRESETS = {"A–F with + and −": DEFAULT, "A–F": "A=90 B=80 C=70 D=60 F=0"}
# where the letters start, worst first: D 0, C- 5, C 9, C+ 15, B- 25, B 40, B+ 60, A- 75, A 85 (percentiles)
DEFAULT_SHARES = "A=15 A-=10 B+=15 B=20 B-=15 C+=10 C=6 C-=4 D=5"
FAIL = "F"
METHODS = {"scale": "Scale", "distribution": "Distribution"}
# a grading: the method and the settings of both methods (strings, as saved in gui.toml and exam.toml)
SPEC_KEYS = ("grade_method", "grade_scale", "grade_shares", "grade_a_from", "grade_f_below")
# the default grading (the user's choice, 2026-10-28): the scale; on a curve, A from 90%, F below 20%
DEFAULT_SPEC = {"grade_method": "scale", "grade_scale": PRESETS["A–F"], "grade_shares": DEFAULT_SHARES,
                "grade_a_from": "90", "grade_f_below": "20"}

Scale = list[tuple[str, float]]


def exam_spec(exam: dict, settings: dict) -> tuple[dict, bool]:
    """The grading of an exam (SPEC_KEYS): its own (`exam`, its exam.toml), else the default of the
    user settings; and whether it is the exam's own."""
    if exam.get("grade_method") in METHODS:
        return {k: exam.get(k, DEFAULT_SPEC[k]) for k in SPEC_KEYS}, True
    return {k: settings[k] for k in SPEC_KEYS}, False


def parse(text: str) -> Scale:
    """The scale written as text, highest threshold first; entries that don't read are skipped."""
    return sorted(parse_pairs(text), key=lambda s: -s[1])


def parse_pairs(text: str) -> list[tuple[str, float]]:
    """letter=number entries in their order (shares: best letter first); unreadable ones skipped."""
    pairs = []
    for entry in (text or "").split():
        name, _, number = entry.rpartition("=")
        try:
            pairs.append((name.strip(), float(number)))
        except ValueError:
            continue
    return [p for p in pairs if p[0]]


def format_scale(scale: Scale) -> str:
    return format_pairs(sorted(scale, key=lambda s: -s[1]))


def format_pairs(pairs: list[tuple[str, float]]) -> str:
    return " ".join(f"{name}={number:g}" for name, number in pairs)


def letter(percent: float, scale: Scale) -> str:
    """The letter of a final percentage: the first whose threshold it reaches, else the last one."""
    for name, low in scale:
        if percent >= low:
            return name
    return scale[-1][0] if scale else ""


def number(text: str, default: float) -> float:
    try:
        return float(text)
    except (TypeError, ValueError):
        return default


def by_distribution(percents: dict, shares: list[tuple[str, float]], a_from: float, f_below: float) -> dict:
    """{key: letter} on a curve (module docstring); `percents` {key: final percentage}."""
    if not shares:
        return {}
    out = {k: shares[0][0] for k, p in percents.items() if p >= a_from}
    out |= {k: FAIL for k, p in percents.items() if p < f_below and k not in out}
    rest = sorted((k for k in percents if k not in out), key=lambda k: -percents[k])
    total = sum(s for _, s in shares) or 1
    # the rank where each letter ends: its cumulative share of the students left, rounded
    ends, cumulative = [], 0.0
    for _, share in shares:
        cumulative += share
        ends.append(round(cumulative / total * len(rest)))
    ends[-1] = len(rest)
    k = 0
    for rank, key in enumerate(rest):
        while rank >= ends[k]:
            k += 1
        tied = rank and percents[rest[rank - 1]] == percents[key]
        out[key] = out[rest[rank - 1]] if tied else shares[k][0]   # equal scores: the better letter
    return out


def assign(spec: dict, percents: dict) -> dict:
    """{key: letter} by the method of a grading `spec` (SPEC_KEYS); `percents` {key: final percentage}
    (on a curve: the sheets fully graded only, as the curve depends on all of them)."""
    if spec.get("grade_method") == "distribution":
        return by_distribution(percents, parse_pairs(spec.get("grade_shares", "")),
                               number(spec.get("grade_a_from"), 101), number(spec.get("grade_f_below"), 0))
    scale = parse(spec.get("grade_scale", ""))
    return {k: letter(p, scale) for k, p in percents.items()}


def describe(spec: dict) -> str:
    """One line: the method and its settings."""
    if spec.get("grade_method") == "distribution":
        return (f"on a curve: A from {spec.get('grade_a_from')}%, F below {spec.get('grade_f_below')}%, "
                f"shares {spec.get('grade_shares')}")
    return f"scale {spec.get('grade_scale')}"
