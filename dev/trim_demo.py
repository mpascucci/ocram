"""Development only: a copy of a demo working folder whose class list keeps only the students that have a scanned
copy (the others show in Identification as "Without a scanned copy" rows), reusing the demo's scans and everything
read from them. The original is never written.

    python dev/trim_demo.py --demo <demo working folder> --out <new folder, not existing>

What it changes in the copy: `class_list.csv` and, in `build/read/results.sqlite`, the tables `students` (and their
`row`, the line in the CSV) and `candidates` (the other students' rows removed, the ranks counted again).
The snapshot zip keeps the class list as printed, which is what it is for."""

import argparse
import csv
import shutil
import sqlite3
import sys
from pathlib import Path


def trim(demo: Path, out: Path) -> list[str]:
    """Copy `demo` to `out` and cut its roster to the students with a sheet; returns the identifiers kept."""
    if out.exists():
        sys.exit(f"{out} exists: choose a new folder")
    shutil.copytree(demo, out, ignore=shutil.ignore_patterns("screenshots"))
    db = out / "build" / "read" / "results.sqlite"
    store = sqlite3.connect(db)
    try:
        kept = [r[0] for r in store.execute("SELECT identifier FROM sheets WHERE identifier IS NOT NULL "
                                            "GROUP BY identifier ORDER BY MIN(copy)")]
        marks = ",".join("?" * len(kept))
        store.execute(f"DELETE FROM students WHERE identifier NOT IN ({marks})", kept)
        store.execute(f"DELETE FROM candidates WHERE identifier NOT IN ({marks})", kept)
        for (copy,) in store.execute("SELECT DISTINCT copy FROM candidates").fetchall():
            rows = store.execute("SELECT rowid FROM candidates WHERE copy = ? ORDER BY rank", (copy,)).fetchall()
            for rank, (rowid,) in enumerate(rows, 1):
                store.execute("UPDATE candidates SET rank = ? WHERE rowid = ?", (rank, rowid))
        # the class list: the header and the kept students, in their order; `row` = the line in the file
        path = out / "class_list.csv"
        with path.open(newline="", encoding="utf-8-sig") as f:
            lines = list(csv.reader(f))
        header, body = lines[0], lines[1:]
        id_col = header.index("Identifier")
        body = [r for r in body if r and r[id_col] in kept]
        with path.open("w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f, lineterminator="\r\n").writerows([header, *body])
        for line, r in enumerate(body, 2):
            store.execute("UPDATE students SET row = ? WHERE identifier = ?", (line, r[id_col]))
        store.commit()
    finally:
        store.close()
    return kept


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--demo", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    kept = trim(args.demo, args.out)
    print(f"{args.out}: {len(kept)} students kept: {', '.join(kept)}")


if __name__ == "__main__":
    main()
