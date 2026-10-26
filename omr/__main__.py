"""Command line: python -m omr <command> ... (installed: omr <command> ..., or
omr-<command> ..., e.g. omr-correct-gui: omr/run.py)

    init          make a new exam in a working folder without one (default: the current folder)
    build         build the proof-reading exam PDF and the solutions PDF of a working folder
    generate-gui  exam generation app in the browser: exam source, class list, PDFs, exam copies PDF
    correct-gui   exam correction app in the browser: scan and read, review, grade, export
    print         make the exam copies PDF with N numbered copies
    scan          align and identify scanned pages (part 2)
    read          read bubbles, crop answers, identify students (part 3)
    pages         export the page table and list open flags
    calibrate     print and scan calibration: the sheet, reading its scan, model benchmark
"""

import argparse
import csv
import sys
from pathlib import Path

from .examfolder import EXAM_KINDS, TERMS, results_db
from .layout import load_layout


def cmd_print(args: argparse.Namespace) -> None:
    from .printing import make_print_pdf
    layout = load_layout(args.layout)
    pdf = Path(args.pdf) if args.pdf else layout.pdf_path()
    out = Path(args.out)
    make_print_pdf(layout, pdf, args.copies, out, first_copy=args.first_copy)
    last = args.first_copy + args.copies - 1
    print(f"{out}: copies {args.first_copy}-{last} of {layout.exam} v{layout.version}, "
          f"{args.copies * layout.n_pages} pages")


def cmd_scan(args: argparse.Namespace) -> None:
    from .scan import check_data_location, report, run_scan
    from .store import Store
    layout = load_layout(args.layout)
    work = Path(args.work)
    warn = lambda msg: print(msg, file=sys.stderr)
    check_data_location(work, "work folder", args.allow_synced, warn)
    inputs = [Path(p) for p in args.scans]
    for p in inputs:
        check_data_location(p, "scans", args.allow_synced, warn)
    print(f"{layout.exam} v{layout.version}, {layout.n_pages} pages; work folder {work}")
    summary = run_scan(layout, work, inputs, dpi=args.dpi)
    store = Store(work)
    try:
        report(summary, store, layout.n_pages)
    finally:
        store.close()


def cmd_read(args: argparse.Namespace) -> None:
    from .ollama import Ollama
    from .printing import read_copies
    from .read import report_read, run_read
    from .roster import load_roster
    from .scan import check_data_location
    from .store import Store
    layout = load_layout(args.layout)
    work = Path(args.work)
    warn = lambda msg: print(msg, file=sys.stderr)
    check_data_location(work, "work folder", args.allow_synced, warn)
    students = None
    if args.roster:
        check_data_location(Path(args.roster), "roster", args.allow_synced, warn)
        students = load_roster(args.roster, warn=warn)
    source = Path(args.source) if args.source else layout.path.with_name(
        layout.path.name.removesuffix(".omr.csv") + ".typ")
    print(f"{layout.exam} v{layout.version}; work folder {work}"
          + (f"; roster {len(students)} students" if students else ""))
    summary = run_read(layout, work, students, source=source, identify_students=not args.no_ident,
                       transcribe=args.transcribe, ollama=Ollama(args.ollama_url),
                       fast=args.fast, strong=args.strong, id_dpi=args.id_dpi,
                       printed=read_copies(Path(args.copies)) if args.copies else None)

    report_read(summary, Store(work))


def cmd_init(args: argparse.Namespace) -> None:
    from .examfolder import ExamInfo, init_exam
    from .scan import check_data_location
    folder = Path(args.folder)
    check_data_location(folder.resolve(), "working folder", args.allow_synced,
                        lambda msg: print(msg, file=sys.stderr))
    try:
        info = ExamInfo(course_code=args.code.upper(), course_title=args.course, kind=args.exam, term=args.term,
                        year=args.year, number=args.number)
    except ValueError as e:
        sys.exit(f"omr init: {e}")
    source = init_exam(folder, args.name or info.file_name(), info)
    print(f"{source}: write the questions, then build with omr build {folder} "
          f"(or omr generate-gui); the steps are in {folder / 'README.md'}")


def cmd_build(args: argparse.Namespace) -> None:
    from .build import BuildError, build
    from .examfolder import exam_source, layout_file
    folder = Path(args.folder)
    source = exam_source(folder)
    if source is None:
        sys.exit(f"omr build: no exam source (.typ) in {folder.resolve()}")
    try:
        for solutions in (False, True):
            built = build(source, solutions)
            for warning in built.warnings:
                print(f"warning: {warning}", file=sys.stderr)
            print(f"built {built.pdf}" + ("" if solutions else f" and {layout_file(source)}; total weight of "
                                          f"the graded items: {built.total_weight:g}"))
    except BuildError as e:
        sys.exit(f"omr build: {e}")


def cmd_generate(args: argparse.Namespace) -> None:
    from .gui.generate import start
    start(port=args.port, show=not args.no_browser)


def cmd_gui(args: argparse.Namespace) -> None:
    from .gui.app import start
    from .scan import check_data_location
    work = Path(args.work) if args.work else None
    if work is not None:
        if not results_db(work).exists():
            raise SystemExit(f"error: no results store in {work}: run omr scan and omr read first")
        check_data_location(work, "work folder", args.allow_synced, lambda msg: print(msg, file=sys.stderr))
    start(work, port=args.port, model=args.model, ollama_url=args.ollama_url, show=not args.no_browser)


def cmd_calibrate(args: argparse.Namespace) -> None:
    import shutil
    from dataclasses import replace
    from . import calibrate, printconfig
    if args.action == "sheet":
        out = Path(args.out or "omr-calibration.pdf")
        shutil.copy2(calibrate.SHEET_PDF, out)
        print(f"wrote {out}: print it at 100% (both pages), fill in page 1 as it asks, scan both pages, then "
              f"omr calibrate read <scan> --save")
        return
    if not args.scan:
        raise SystemExit(f"error: calibrate {args.action} needs the scan file of the calibration sheet")
    cal = calibrate.read_calibration(Path(args.scan), printconfig.ghostscript() is not None)
    saved = printconfig.load()
    if args.action == "read":
        print("\n".join(calibrate.report(cal)))
        if args.save:
            cfg = replace(cal.config, printer=args.printer if args.printer is not None else (saved.printer if saved else ""),
                          scanner=args.scanner if args.scanner is not None else (saved.scanner if saved else ""),
                          benchmark=saved.benchmark if saved else [])
            print(f"saved {printconfig.save(cfg)}: build the exam again to use it")
        return
    from .gui import settings
    from .ollama import Ollama
    s = settings.load()
    models = args.models.split(",") if args.models else [m for m in (s["ident_model"], s["ident_model2"]) if m]
    rows = calibrate.benchmark(cal, models, Ollama(args.ollama_url, timeout=s["ident_timeout"]))
    for r in rows:
        print(f"{r['model']:24} {r['task']:9} error {r['error']:.0%}  {r['seconds']:6.1f} s  {r['text']}")
    if args.save:
        if saved is None:
            raise SystemExit("error: no calibration saved yet: run omr calibrate read <scan> --save first")
        print(f"saved {printconfig.save(replace(saved, benchmark=rows))}")


PAGE_COLUMNS = ["file", "idx", "status", "copy", "page", "qr_text", "image", "aligned", "markers",
                "method", "warp_error_mm", "rotation_deg", "ink", "transform"]


def cmd_pages(args: argparse.Namespace) -> None:
    from .store import Store
    work = Path(args.work)
    if not results_db(work).exists():
        raise SystemExit(f"error: no results store in {work}")
    store = Store(work)
    try:
        out = Path(args.csv) if args.csv else work / "pages.csv"
        with open(out, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(PAGE_COLUMNS)
            for row in store.pages():
                writer.writerow([row[c] for c in PAGE_COLUMNS])
        print(f"wrote {out}")
        flags = store.open_flags()
        print(f"open flags: {len(flags)}")
        for fl in flags:
            print(f"  [{fl['kind']}] {fl['message']}")
        warnings = store.warnings()
        print(f"warnings: {len(warnings)}")
        for fl in warnings:
            print(f"  [{fl['kind']}] {fl['message']}")
    finally:
        store.close()


def main(argv: list[str] | None = None, command: str | None = None) -> None:
    """`command`: run only that one (omr-<command>, omr/run.py); argv are its arguments."""
    parser = argparse.ArgumentParser(prog="python -m omr", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, **kwargs) -> argparse.ArgumentParser:
        # its own name in the help of omr-<command>
        return sub.add_parser(name, prog=f"omr-{name}" if name == command else None, **kwargs)

    p = add("print", help="make the exam copies PDF with N numbered copies")
    p.add_argument("--layout", required=True, help="<exam>.omr.csv from the student build")
    p.add_argument("--pdf", help="proof-reading exam PDF (default: next to the layout file)")
    p.add_argument("--copies", type=int, required=True)
    p.add_argument("--first-copy", type=int, default=1, help="number of the first copy (default 1)")
    p.add_argument("--out", required=True, help="exam copies PDF to write")
    p.set_defaults(func=cmd_print)

    p = add("scan", help="align and identify scanned pages")
    p.add_argument("--layout", required=True, help="<exam>.omr.csv from the student build")
    p.add_argument("--work", required=True, help="work folder (outside OneDrive and this project)")
    p.add_argument("--dpi", type=int, default=300, help="resolution for rendering PDF scans (default 300)")
    p.add_argument("--allow-synced", action="store_true", help="don't warn about OneDrive folders")
    p.add_argument("scans", nargs="+", help="scan files (PDF, PNG, JPG, TIFF) or folders")
    p.set_defaults(func=cmd_scan)

    p = add("read", help="read bubbles, crop answers, identify students (after scan)")
    p.add_argument("--layout", required=True, help="<exam>.omr.csv from the student build")
    p.add_argument("--work", required=True, help="work folder used by scan")
    p.add_argument("--roster", help="class list written by the apps (class_list.csv: First name, Last name, Identifier)")
    p.add_argument("--source", help="exam source, for question texts and solutions (default: next to the layout)")
    p.add_argument("--no-ident", action="store_true", help="skip student identification")
    p.add_argument("--copies", help="copies.csv of an exam copies PDF with names: those sheets are identified "
                   "from their copy number")
    p.add_argument("--transcribe", default="none",
                   help="transcribe open answers: none (default), all, or items such as 3b,7")
    p.add_argument("--id-dpi", type=int, default=150, help="resolution of the first identification read (default 150)")
    p.add_argument("--fast", default="qwen3.5:2b", help="model for pass 1 and transcriptions")
    p.add_argument("--strong", default="qwen3.5:4b", help="model for pass 2 (sheets pass 1 can't match)")
    p.add_argument("--ollama-url", default="http://127.0.0.1:11434", help="local Ollama server")
    p.add_argument("--allow-synced", action="store_true", help="don't warn about OneDrive folders")
    p.set_defaults(func=cmd_read)

    p = add("init", help="make a new exam in a working folder without one")
    p.add_argument("folder", nargs="?", default=".",
                   help="the working folder (default: the current one; created if missing; no .typ in it)")
    p.add_argument("--code", required=True, help="course code, capitals and digits, e.g. CP1")
    p.add_argument("--course", required=True, help="course title, e.g. 'Computer Programming 1'")
    p.add_argument("--exam", default="Midterm", choices=list(EXAM_KINDS), help="kind of exam (default Midterm)")
    p.add_argument("--number", type=int, help="number of the exam, for those that repeat (Quiz 2)")
    p.add_argument("--term", required=True, choices=list(TERMS), help="term: Fall, Spring or Summer")
    p.add_argument("--year", type=int, required=True, help="year of the term, e.g. 2026")
    p.add_argument("--name", help="file name of the exam source (default from the fields, e.g. "
                                  "midterm_CP1-F26.typ)")
    p.add_argument("--allow-synced", action="store_true", help="don't warn about OneDrive folders")
    p.set_defaults(func=cmd_init)

    p = add("build", help="build the proof-reading exam PDF and the solutions PDF")
    p.add_argument("folder", nargs="?", default=".", help="the working folder (default: the current one)")
    p.set_defaults(func=cmd_build)

    p = add("generate-gui", help="open the exam generation app in the browser")
    p.add_argument("--port", type=int, default=8081)
    p.add_argument("--no-browser", action="store_true", help="don't open the browser")
    p.set_defaults(func=cmd_generate)

    p = add("correct-gui", help="open the exam correction app in the browser: scan and read, grade, "
                                           "export")
    p.add_argument("--work", help="work folder used by scan and read (default: the exam folder "
                   "chosen in the Load tab)")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--model", help="local model for transcriptions, for this session "
                   "(default: the one chosen in the Settings tab)")
    p.add_argument("--ollama-url", default="http://127.0.0.1:11434", help="local Ollama server")
    p.add_argument("--no-browser", action="store_true", help="don't open the browser")
    p.add_argument("--allow-synced", action="store_true", help="don't warn about OneDrive folders")
    p.set_defaults(func=cmd_gui)

    p = add("pages", help="export the page table and list open flags")
    p.add_argument("--work", required=True)
    p.add_argument("--csv", help="output CSV (default: <work>/pages.csv)")
    p.set_defaults(func=cmd_pages)

    p = add("calibrate", help="print and scan calibration: the sheet, reading its scan, model benchmark")
    p.add_argument("action", choices=["sheet", "read", "benchmark"],
                   help="sheet: write the calibration sheet to print; read: measure its scan and propose print "
                        "settings; benchmark: the identification models on its handwriting")
    p.add_argument("scan", nargs="?", help="scan of the filled-in calibration sheet (read, benchmark)")
    p.add_argument("--out", help="sheet: PDF to write (default omr-calibration.pdf)")
    p.add_argument("--save", action="store_true", help="read: save the proposed settings; benchmark: save the "
                   "results (in the user's print.toml)")
    p.add_argument("--printer", help="read --save: printer name (optional)")
    p.add_argument("--scanner", help="read --save: scanner name (optional)")
    p.add_argument("--models", help="benchmark: models, comma separated (default: the identification models "
                   "of the correction app's settings)")
    p.add_argument("--ollama-url", default="http://127.0.0.1:11434", help="local Ollama server")
    p.set_defaults(func=cmd_calibrate)

    if command:
        argv = [command] + list(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (ValueError, FileNotFoundError) as e:
        raise SystemExit(f"error: {e}")


if __name__ == "__main__":
    main()
