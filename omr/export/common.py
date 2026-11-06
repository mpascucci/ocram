"""Units, colours and the layout file shared by the exports."""

from pathlib import Path

from ..examfolder import exam_folder_of
from ..layout import Layout, load_layout
from ..store import Store


PT = 72 / 25.4


RED = (0.8, 0.05, 0.05)


BLUE = (0.1, 0.25, 0.8)   # marks of an item with a manual score: shown, not counted


NOTE_FILL = (1, 0.97, 0.85)


def layout_of(store: Store) -> Layout:
    """The layout file the read folder was scanned with. If it was moved (the read folder
    moved to build/read/, the exam to another folder), a file of the same name is looked
    for in the read folder's exam/ (the snapshot, unpacked), then in the working folder's
    build/ and the working folder itself; the one found is recorded."""
    row = store.db.execute("SELECT value FROM meta WHERE key = 'layout'").fetchone()
    if not row:
        raise ValueError(f"no layout file recorded in {store.work}: run Read again")
    recorded = Path(row[0])
    if recorded.exists():
        return load_layout(recorded)
    folder = exam_folder_of(store.work)
    for moved in (store.work / "exam" / recorded.name, folder / "build" / recorded.name, folder / recorded.name):
        if moved.exists():
            with store.db:
                store.db.execute("UPDATE meta SET value = ? WHERE key = 'layout'", (str(moved.resolve()),))
            return load_layout(moved)
    raise ValueError(f"the layout file of this read folder is missing: {recorded} (scanned with it). Put "
                     f"{recorded.name} (with the exam's .typ and PDF) in {folder / 'build'}, or start again "
                     f"with a new read folder")


def _fmt(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".")
