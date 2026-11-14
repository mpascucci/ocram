"""Units, colours and the layout file shared by the exports."""

from ..layout import Layout, load_layout
from ..store import Store


PT = 72 / 25.4


RED = (0.8, 0.05, 0.05)


BLUE = (0.1, 0.25, 0.8)   # marks of an item with a manual score: shown, not counted


NOTE_FILL = (1, 0.97, 0.85)


def layout_of(store: Store) -> Layout:
    """The layout file the read folder was scanned with."""
    recorded = store.recorded_layout()
    if not recorded:
        raise ValueError(f"no layout file recorded in {store.work}: run Read again")
    if not recorded.exists():
        raise ValueError(f"the layout file of this read folder is missing: {recorded} (scanned with it): "
                         f"run Read again, or start again with a new read folder")
    return load_layout(recorded)


def _fmt(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".")
