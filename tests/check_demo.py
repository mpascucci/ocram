"""Compare what Read found in a demo folder with the demo's truth.json.

    python tests/check_demo.py <demo folder>

Shows, for each copy: who really wrote it, the student proposed by the
identification, what the model read, and the multiple-choice answers read
against the ones written. Demo folders only (made by tests/synth.py).
"""

import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ocram.examfolder import read_dir, results_db  # noqa: E402


def main(folder: Path) -> None:
    truth = {t["copy"]: t for t in json.loads((folder / "truth.json").read_text(encoding="utf-8"))}
    db = sqlite3.connect(results_db(read_dir(folder)))
    db.row_factory = sqlite3.Row
    sheets = {r["copy"]: r for r in db.execute("SELECT * FROM sheets")}
    readings: dict[int, list] = {}
    for r in db.execute("SELECT * FROM id_readings ORDER BY id"):
        readings.setdefault(r["copy"], []).append(r)

    print("IDENTIFICATION")
    right = 0
    for copy, t in sorted(truth.items()) if sheets else []:
        s = sheets.get(copy)
        proposed = s["identifier"] if s else None
        ok = proposed == t["identifier"]
        right += ok
        status = "OK   " if ok else ("NONE " if not proposed else "WRONG")
        detail = f"distance {s['distance']:.2f}, {'clear' if s['clear'] else 'UNCLEAR'}" if s and s["distance"] is not None else ""
        print(f"  {status} copy {copy}: written by {t['identifier']}")
        if not ok:
            print(f"        proposed: {proposed}")
        if detail:
            print(f"        {detail}")
        for r in readings.get(copy, []):
            read = f"{r['first_name']!r} {r['last_name']!r} {r['identifier']!r}" if r["ok"] else f"invalid: {r['raw'][:60]!r}"
            print(f"        {r['model']} @ {r['dpi']} dpi, {r['seconds']:.0f} s: {read}")
    if not sheets:
        print("  no identification results: run Read in the correction app (with Ollama running)")
    else:
        print(f"  {right}/{len(truth)} copies identified correctly")

    print("MULTIPLE CHOICE")
    errors = 0
    for copy, t in sorted(truth.items()):
        for item, written in t["answers"].items():
            got = [r["label"] for r in db.execute(
                "SELECT label FROM bubbles WHERE copy = ? AND question || part = ? AND class = 'filled' ORDER BY label",
                (copy, item))]
            seen = db.execute("SELECT 1 FROM bubbles WHERE copy = ? AND question || part = ?", (copy, item)).fetchone()
            if not seen:
                print(f"  -     copy {copy} Q{item}: not read (page missing?)")
            elif sorted(written) != got:
                errors += 1
                print(f"  WRONG copy {copy} Q{item}: written {written}, read {got}")
    print(f"  {'all bubbles read correctly' if not errors else f'{errors} item(s) read wrong'}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
