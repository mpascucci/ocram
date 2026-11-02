"""Command line: python -m omr <command> ... (installed: omr <command> ..., or
omr-<command> ..., e.g. omr-correct-gui: omr/run.py)

    init           make a new exam in a working folder without one (default: the current folder)
    build          build the proof-reading exam PDF and the solutions PDF of a working folder
    gui            the app in the browser, on its home screen: generation, correction, calibration
    generate-gui   the app, on exam generation: exam source, class list, PDFs, exam copies PDF
    correct-gui    the app, on exam correction: scan and read, review, grade, export
    calibrate-gui  the app, on printer and scanner calibration

The other steps (exam copies PDF, scan and read, calibration) are done in the app.
"""

import argparse
import sys
from pathlib import Path

from .examfolder import EXAM_KINDS, TERMS, results_db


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
    source = init_exam(folder, args.name or info.file_name(), info, empty=args.empty)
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


def cmd_gui(args: argparse.Namespace) -> None:
    from .gui.main import start
    from .scan import check_data_location
    work = Path(args.work) if args.work else None
    if work is not None:
        if not results_db(work).exists():
            raise SystemExit(f"error: no results store in {work}: open the exam folder in the app and run Read first")
        check_data_location(work, "work folder", args.allow_synced, lambda msg: print(msg, file=sys.stderr))
    start(args.page, work, port=args.port, model=args.model, ollama_url=args.ollama_url, show=not args.no_browser,
          tablet_grading=not args.local_only, dev=args.dev)


def main(argv: list[str] | None = None, command: str | None = None, dev: bool = False) -> None:
    """`command`: run only that one (omr-<command>, omr/run.py); argv are its arguments. `dev`:
    development mode of the gui commands, only from dev_gui.py (not an option: never in normal use)."""
    parser = argparse.ArgumentParser(prog="python -m omr", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, **kwargs) -> argparse.ArgumentParser:
        # its own name in the help of omr-<command>
        return sub.add_parser(name, prog=f"omr-{name}" if name == command else None, **kwargs)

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
    p.add_argument("--empty", action="store_true", help="an empty exam (header only) instead of the example questions")
    p.add_argument("--allow-synced", action="store_true", help="don't warn about OneDrive folders")
    p.set_defaults(func=cmd_init)

    p = add("build", help="build the proof-reading exam PDF and the solutions PDF")
    p.add_argument("folder", nargs="?", default=".", help="the working folder (default: the current one)")
    p.set_defaults(func=cmd_build)

    # one app (omr/gui/main.py); the -gui commands open it on a section
    for name, page, text in (("gui", "/", "open the app in the browser: generation, correction, calibration"),
                             ("generate-gui", "/generate", "open the app on exam generation"),
                             ("correct-gui", "/scan", "open the app on exam correction: scan and read, grade, "
                                                      "export"),
                             ("calibrate-gui", "/calibration", "open the app on printer and scanner calibration")):
        p = add(name, help=text)
        p.add_argument("--work", help="work folder used by scan and read (default: the working folder "
                       "chosen in the app)")
        p.add_argument("--port", type=int, default=8080)
        p.add_argument("--model", help="local model for transcriptions, for this session "
                       "(default: the one chosen in Settings)")
        p.add_argument("--ollama-url", default="http://127.0.0.1:11434", help="local Ollama server")
        p.add_argument("--no-browser", action="store_true", help="don't open the browser")
        p.add_argument("--allow-synced", action="store_true", help="don't warn about OneDrive folders")
        p.add_argument("--local-only", action="store_true", help="accept this computer's browser only: no "
                       "grading on a tablet (by default the app also listens on the local network, closed to "
                       "devices not paired except while the pairing dialog is open)")
        p.set_defaults(func=cmd_gui, page=page)

    if command:
        argv = [command] + list(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(argv)
    args.dev = dev
    try:
        args.func(args)
    except (ValueError, FileNotFoundError) as e:
        raise SystemExit(f"error: {e}")


if __name__ == "__main__":
    main()
