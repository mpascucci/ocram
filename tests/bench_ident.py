"""Benchmark of the handwritten identification: reads the name block of scanned first pages with the
models of the user settings, matches it to the class list, prints the log, the timings and the results.
No store, no GUI, nothing written in the working folder (but the exam as printed, unpacked into its
build/read/exam/ as Read does). Development tool, not part of the package.

    python tests/bench_ident.py --exam <working folder> --scans <file or folder> [<more>...]
    python tests/bench_ident.py --layout <exam>.omr.csv --class-list class_list.csv --scans <...>
    python tests/bench_ident.py --config bench.toml

The models, the timeout, the longest answer and the second model's switch are those of the user settings
(`gui.toml`, or the file named by OCRAM_CONFIG). The strategy, a sheet being "uncertain" until its proposal is
clear (a good match, the runner-up far enough behind; without a class list, any reading):
  pass 1  fast model on every sheet, the image shrunk by each downscaling factor in turn (3, then 2),
          stopping at the first clear proposal; timeout `timeout_downscaled`
  pass 2  fast model on the unmatched sheets, full size (no shrinking); timeout `timeout_full_sized`
  pass 3  second model on the unmatched sheets, full size; timeout `timeout_full_sized`
Only the full-size passes use the app's rule: a sheet goes to them only if it is "unmatched", its best distance
above `mismatch_full_size` (0.40, ident.MISMATCH; without a class list, no reading at all). A sheet matched but not clear
(between `clear_max` and `mismatch_full_size`) stays as it is, reported "unclear".
`auto_timeout`: the first ident.AUTO_TIMEOUT_MIN
readings of a model at a downscaling factor use `timeout_downscaled` / `timeout_full_sized`; the following ones,
ident.estimate_timeout of the answers so far of that model at that factor (the app's rule; the timeouts are not counted).
The defaults of the timeouts, the switch and the answer length are those of the user settings.
Model loading is timed apart from the reading. Only the pages whose QR code says page 1 are read (`any_page`: every aligned page is taken for
a first page, for scans whose QR code is unreadable).

A configuration file (TOML, `--config`; see tests/bench_ident.example.toml) holds the same options as the
flags, under the flags' names with underscores (`class_list`, `any_page`, `downscaling_factors`...), and more:
`tokens`, `temperature`, `num_ctx`, `prompt` (a text file replacing the identification prompt),
`clear_max`, `clear_margin` (the thresholds of ocram.ident). Priority: a flag, then the file,
then the user settings, then the defaults. Relative paths in the file are relative to the file.

Run it with the venv's interpreter. Student names appear in the output: keep it on your computer.
"""

import argparse
import csv
import sys
import time
import tomllib
from pathlib import Path

try:   # colours for the parameters (pip install termcolor); without it the output is plain
    from termcolor import colored
except ImportError:
    def colored(text, *args, **kwargs):
        return text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ocram import ident, snapshot  # noqa: E402
from ocram.align import REF_DPI, align, read_qr, warp  # noqa: E402
from ocram.gui import settings  # noqa: E402
from ocram.layout import load_layout  # noqa: E402
from ocram.ollama import Ollama, OllamaError, OllamaTimeout  # noqa: E402
from ocram.roster import load_roster  # noqa: E402
from ocram.scan import check_code  # noqa: E402
from ocram.scanio import list_inputs, read_images  # noqa: E402

COLUMNS = ["file", "page_in_file", "copy", "read_first_name", "read_last_name", "read_identifier",
           "best_student", "best_identifier", "match_percent", "next_match_percent", "clear", "model", "downscaling_factor",
           "attempts", "seconds", "tokens", "note"]
# the options of the configuration file: name -> its kind (paths are relative to the file)
CONFIG_KEYS = {"exam": "path", "layout": "path", "scans": "paths", "class_list": "path", "any_page": "bool",
               "fast": "str", "strong": "str", "auto_timeout": "bool", "timeout_downscaled": "number", "timeout_full_sized": "number", "tokens": "int", "temperature": "number",
               "num_ctx": "int", "downscaling_factors": "numbers", "prompt": "path",
               "clear_max": "number", "clear_margin": "number", "mismatch_full_size": "number", "csv": "path"}


def say(message: str = "") -> None:
    print(message, flush=True)


def kv(name: str, value) -> str:
    """A parameter: its name in cyan, its value in yellow."""
    return f"{colored(name, 'cyan')}={colored(str(value), 'yellow')}"


def load_config(path: Path | None) -> dict:
    """The options of the configuration file, checked; its paths made absolute from the file's folder."""
    if path is None:
        return {}
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        sys.exit(f"{path}: {e}")
    base = path.resolve().parent
    cfg = {}
    for key, value in raw.items():
        kind = CONFIG_KEYS.get(key)
        if kind is None:
            sys.exit(f"{path}: unknown option {key!r} (known: {', '.join(CONFIG_KEYS)})")
        is_int = isinstance(value, int) and not isinstance(value, bool)
        ok = {"path": isinstance(value, str), "str": isinstance(value, str), "bool": isinstance(value, bool),
              "paths": isinstance(value, list) and all(isinstance(v, str) for v in value),
              "numbers": isinstance(value, list) and bool(value) and all(
                  isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 for v in value),
              "number": is_int or isinstance(value, float), "int": is_int}[kind]
        if not ok:
            sys.exit(f"{path}: {key} must be a {kind}")
        if kind == "path":
            value = (base / value).resolve() if value else None
        elif kind == "paths":
            value = [(base / v).resolve() for v in value]
        cfg[key] = value
    return cfg


def main() -> None:
    p = argparse.ArgumentParser(description="Benchmark of the handwritten identification (no GUI).")
    p.add_argument("--config", type=Path, help="configuration file (TOML): the options below and more")
    p.add_argument("--exam", type=Path, help="working folder of the exam (its snapshot gives the layout)")
    p.add_argument("--layout", type=Path, help="the exam's layout file (<name>.omr.csv)")
    p.add_argument("--scans", type=Path, nargs="+", help="scan files or folders")
    p.add_argument("--class-list", type=Path, help="class list written by the apps (default: the snapshot's)")
    p.add_argument("--any-page", action="store_true", default=None, help="take every aligned page for a first page")
    p.add_argument("--fast", help="fast model (default: the settings')")
    p.add_argument("--strong", help="second model (default: the settings', if its switch is on); '' for none")
    p.add_argument("--timeout-downscaled", type=float, help="seconds per request of pass 1 (downscaled images), once the model is loaded")
    p.add_argument("--timeout-full-sized", type=float, help="timeout of passes 2 and 3, at full size (default: the same as --timeout-downscaled)")
    p.add_argument("--downscaling-factors", type=float, nargs="+", help="pass 1: the factors the fast model "
                   "tries in turn until the proposal is clear; the image is shrunk by each (default 3 2)")
    p.add_argument("--auto-timeout", action="store_true", default=None, help="experimental: the timeout of a request "
                   "is the mean plus 3 standard deviations (at least twice the mean) of the answers so far of that model and factor, "
                   "after the first 3")
    p.add_argument("--csv", type=Path, help="write the results here")
    args = p.parse_args()
    cfg = load_config(args.config)

    def opt(name: str, default=None):
        """A flag, else the configuration file, else `default`."""
        value = getattr(args, name, None)
        return value if value is not None else cfg.get(name, default)

    s = settings.load()
    fast = opt("fast", s["ident_model"])
    strong = opt("strong", settings.ident_fallback(s))
    timeout_downscaled = float(opt("timeout_downscaled", s["ident_timeout_downscaled"]))
    timeout_full_sized = float(opt("timeout_full_sized", s["ident_timeout_full_sized"]))
    tokens = opt("tokens", s["ident_tokens"])
    factors = opt("downscaling_factors", [3, 2])
    clear_max, clear_margin = opt("clear_max", ident.CLEAR_MAX), opt("clear_margin", ident.CLEAR_MARGIN)
    auto_timeout = bool(opt("auto_timeout", s["ident_auto_timeout"]))
    mismatch_full_size = float(opt("mismatch_full_size", ident.MISMATCH))
    prompt_file = opt("prompt")
    prompt = prompt_file.read_text(encoding="utf-8") if prompt_file else ident.PROMPT
    exam, layout_file, scans, class_list_arg = opt("exam"), opt("layout"), opt("scans"), opt("class_list")
    if bool(exam) == bool(layout_file):
        sys.exit("give the exam: either exam (working folder) or layout (layout file), as a flag or in the config")
    if not scans:
        sys.exit("give the scans: --scans, or scans in the config")
    if not fast:
        sys.exit("no identification model: choose one in Settings, or pass --fast")
    def client(seconds: float) -> Ollama:
        return Ollama(timeout=seconds, num_predict=tokens, temperature=opt("temperature", 0), num_ctx=opt("num_ctx"))

    ollama, ollama_slow = client(timeout_downscaled), client(timeout_full_sized)   # pass 1; passes 2 and 3
    try:
        installed = ollama.models()
    except OllamaError as e:
        sys.exit(str(e))
    missing = [m for m in (fast, strong) if m and m not in installed]
    if missing:
        sys.exit(f"not installed in Ollama: {', '.join(missing)}")

    if exam:
        snap = snapshot.current(exam)
        if snap is None:
            sys.exit(f"{exam}: no snapshot of the exam (make the exam copies PDF in Generation)")
        layout_path = snapshot.extract(snap, exam)
        class_list = class_list_arg or snapshot.roster(exam)
    else:
        layout_path, class_list = layout_file, class_list_arg
    layout = load_layout(layout_path)
    students = load_roster(class_list, warn=say) if class_list else []
    say(f"exam {layout.exam} v{layout.version}, {layout.n_pages} pages; "
        + (f"class list {class_list.name}, {len(students)} students" if students else "no class list"))
    say("  ".join([kv("fast", fast), kv("strong", strong or "none"), kv("timeout_downscaled", f"{timeout_downscaled:g} s")]
                   + [kv("timeout_full_sized", f"{timeout_full_sized:g} s")]
                   + [kv("clear_max", clear_max), kv("clear_margin", clear_margin), kv("mismatch_full_size", mismatch_full_size)]
                   + ([kv("auto_timeout", "on")] if auto_timeout else [])
                   + [kv("tokens", tokens), kv("downscaling_factors", ", ".join(f"{f:g}" for f in factors))]
                   + ([kv("config", args.config)] if args.config else [])))

    # -- the first pages, aligned
    t0 = time.monotonic()
    sheets: list[dict] = []   # file, page_in_file, copy, aligned image
    skipped = 0
    for path in list_inputs(scans):
        t = time.monotonic()
        for n, gray in enumerate(read_images(path), 1):
            alignment = align(gray, layout)
            if alignment is None:
                skipped += 1
                continue
            aligned = warp(gray, alignment, layout)
            copy, page, problem = check_code(read_qr(aligned, layout), layout)
            if page == 1 or opt("any_page"):
                sheets.append({"file": path.name, "page_in_file": n, "copy": copy, "image": aligned})
            else:
                skipped += 1
        say(f"{path.name}: read and aligned in {time.monotonic() - t:.1f} s")
    say(f"{len(sheets)} first pages found, {skipped} other pages skipped; {time.monotonic() - t0:.1f} s")
    if not sheets:
        sys.exit("nothing to read")

    # -- the readings
    stats: dict[tuple[str, float], list[float]] = {}   # (model, factor) -> seconds of each call
    tokens: dict[tuple[str, float], int] = {}          # (model, factor) -> tokens of the answers, in all
    loads: dict[str, float] = {}
    base_timeouts: dict[int, float] = {}               # client -> its configured timeout (for auto_timeout)
    timeouts = 0

    def load(model: str, client_: Ollama) -> None:
        t = time.monotonic()
        client_.ensure_loaded(model)
        loads[model] = loads.get(model, 0) + time.monotonic() - t
        say(f"model {model}: ready after {time.monotonic() - t:.1f} s")

    def clear_ranking(ranked: list) -> bool:
        """A clear proposal: the best distance at most clear_max, the runner-up clear_margin further."""
        return bool(ranked) and ranked[0].distance <= clear_max and (
            len(ranked) < 2 or ranked[1].distance - ranked[0].distance >= clear_margin)

    def attempt(sheet: dict, model: str, factor: float, client_: Ollama) -> bool:
        """One reading of the sheet; True if it timed out."""
        nonlocal timeouts
        base = base_timeouts.setdefault(id(client_), client_.timeout)
        if auto_timeout:   # the app's estimate from the answers so far of this model and factor (else the configured one)
            client_.timeout = ident.estimate_timeout(stats.get((model, factor), []), base)
        t = time.monotonic()
        try:
            raw, seconds = client_.chat_image(model, prompt, ident.id_crop(sheet["image"], layout, REF_DPI / factor),
                                              ident.SCHEMA)
            written = client_.last_usage[1]
        except OllamaTimeout as e:
            timeouts += 1
            sheet["attempts"].append((model, factor, time.monotonic() - t, None, 0))
            say(f"    {kv('downscaling', f'{factor:g}')}  {colored(str(e), 'red')}")
            sheet["timed_out"] = True
            return True
        reading = ident.parse_reading(raw)
        stats.setdefault((model, factor), []).append(seconds)
        sheet["attempts"].append((model, factor, seconds, reading, written))
        tokens[(model, factor)] = tokens.get((model, factor), 0) + written
        if reading:
            ranked = ident.rank(reading, students) if students else []
            if not ranked or ranked[0].distance < sheet["best_distance"]:
                sheet.update(reading=reading, ranked=ranked, model=model, factor=factor,
                             best_distance=ranked[0].distance if ranked else 1.0)
        shown = "  ".join(kv(k, repr(v)) for k, v in (reading or {}).items()) or colored("(no valid reading)", "red")
        quality = ""
        if reading and students:   # this trial's own ranking: best distance, margin to the runner-up, verdict
            ranked_now = ident.rank(reading, students)
            if ranked_now:
                margin = f"{ranked_now[1].distance - ranked_now[0].distance:.2f}" if len(ranked_now) > 1 else "-"
                sure = clear_ranking(ranked_now)
                quality = (f"  {kv('distance', f'{ranked_now[0].distance:.2f}')}  {kv('margin', margin)}  "
                           + colored("certain" if sure else "uncertain", "green" if sure else "red"))
        say(f"    {kv('downscaling', f'{factor:g}')}  {kv('time', f'{seconds:.1f} s')}  {kv('tokens', written)}"
            f"{quality}  {shown}  {kv('timeout', f'{client_.timeout:.1f} s')}")
        return False

    def title(sheet: dict) -> None:
        """The scan and page, above the readings of the sheet (indented below it)."""
        say(f"  {sheet['file']}[{sheet['page_in_file']}]" + (f"  copy {sheet['copy']}" if sheet["copy"] else ""))

    def certain(sheet: dict) -> bool:
        """A clear proposal (as the Identification page judges it); without a class list, any reading."""
        if not students:
            return "reading" in sheet
        return clear_ranking(sheet.get("ranked") or [])

    def unmatched(sheet: dict) -> bool:
        """Matches nobody: the best distance above `mismatch_full_size` (the app's rule for reading again at full size);
        without a class list, no reading."""
        if not students:
            return "reading" not in sheet
        ranked = sheet.get("ranked") or []
        return not ranked or ranked[0].distance > mismatch_full_size

    for sheet in sheets:
        sheet.update(attempts=[], best_distance=1.0)
    durations: dict[int, float] = {}

    say(f"\npass 1: {fast}, downscaling {', '.join(f'{f:g}' for f in factors)}, timeout {timeout_downscaled:g} s")
    load(fast, ollama)
    start = time.monotonic()
    for sheet in sheets:
        title(sheet)
        for factor in factors:   # until the proposal is clear (a timeout leaves the sheet)
            if attempt(sheet, fast, factor, ollama) or certain(sheet):
                break
    durations[1] = time.monotonic() - start

    uncertain = [sh for sh in sheets if unmatched(sh)]
    if uncertain:
        say(f"\npass 2: {fast}, full size, timeout {timeout_full_sized:g} s, on {len(uncertain)} unmatched sheets")
        start = time.monotonic()
        for sheet in uncertain:
            title(sheet)
            attempt(sheet, fast, 1, ollama_slow)
        durations[2] = time.monotonic() - start

    uncertain = [sh for sh in sheets if unmatched(sh)]
    if uncertain and strong and strong != fast:
        say(f"\npass 3: {strong}, full size, timeout {timeout_full_sized:g} s, on {len(uncertain)} unmatched sheets")
        ollama.unload(fast)
        load(strong, ollama_slow)
        start = time.monotonic()
        for sheet in uncertain:
            title(sheet)
            attempt(sheet, strong, 1, ollama_slow)
        durations[3] = time.monotonic() - start

    # -- the results
    rows = []
    say("\nresults:")
    for sh in sheets:
        ranked = sh.get("ranked") or []
        best = ranked[0] if ranked else None
        clear = certain(sh) and best is not None
        reading = sh.get("reading") or {}
        note = "timed out" if not reading and sh.get("timed_out") else ("" if reading else "not read")
        row = {"file": sh["file"], "page_in_file": sh["page_in_file"], "copy": sh["copy"] or "",
               "read_first_name": reading.get("first_name", ""), "read_last_name": reading.get("last_name", ""),
               "read_identifier": reading.get("identifier", ""),
               "best_student": f"{best.student.first_name} {best.student.last_name}" if best else "",
               "best_identifier": best.student.identifier if best else "",
               "match_percent": ident.match_percent(best.distance) if best else "",
               "next_match_percent": ident.match_percent(ranked[1].distance) if len(ranked) > 1 else "",
               "clear": "yes" if clear else "no" if best else "", "model": sh.get("model", ""),
               "downscaling_factor": sh.get("factor", ""), "attempts": len(sh["attempts"]),
               "seconds": round(sum(a[2] for a in sh["attempts"]), 1),
               "tokens": sum(a[4] for a in sh["attempts"]),
               "note": note}
        rows.append(row)
        say(f"  {row['file']}[{row['page_in_file']}] copy {row['copy'] or '?'}: "
            f"{row['read_first_name']} {row['read_last_name']} {row['read_identifier']}"
            + (f" -> {row['best_student']} ({row['match_percent']}%, next {row['next_match_percent']}%, "
               f"{'clear' if clear else 'unclear'})" if best else "")
            + (f" [{note}]" if note else "")
            + f"  {row['attempts']} calls, {row['seconds']} s, {row['tokens']} tokens")

    say("\ntimings:")
    for model, seconds in loads.items():
        say(f"  loading {model}: {seconds:.1f} s")
    for (model, factor_), times in sorted(stats.items()):
        say(f"  {model} downscaled by {factor_:g}: {len(times)} calls, {sum(times):.1f} s in all, "
            f"{sum(times) / len(times):.1f} s each (min {min(times):.1f}, max {max(times):.1f}); "
            f"{tokens[(model, factor_)]} tokens")
    say("  " + ", ".join(f"pass {n} {seconds:.1f} s" for n, seconds in durations.items())
        + f"; {timeouts} timeouts; {sum(1 for sh in sheets if not certain(sh))} sheets still uncertain")
    say(f"  total {time.monotonic() - t0:.1f} s for {len(sheets)} sheets; "
        f"{sum(tokens.values())} tokens")
    if students:
        taken = {r["best_identifier"] for r in rows if r["best_identifier"]}
        say(f"  matched {sum(1 for r in rows if r['clear'] == 'yes')} clear, "
            f"{sum(1 for r in rows if r['clear'] == 'no')} unclear, {sum(1 for r in rows if not r['best_student'])} "
            f"unmatched; {len(taken)} different students of {len(students)}")
    csv_path = opt("csv")
    if csv_path:
        with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS)
            w.writeheader()
            w.writerows(rows)
        say(f"results written to {csv_path}")


if __name__ == "__main__":
    main()
