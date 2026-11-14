"""The footer of a page not recognised, read by the model (ocram/footer.py; fake model):
the suggestion of the Assign dialog."""

import shutil

import numpy as np

from ocram import grading as g
from ocram.align import PX_PER_MM
from ocram.footer import PAD_MM, parse, read_footers, unread
from ocram.store import Store
from test_part3 import read_run  # noqa: F401  (module fixture: scan + read)


def test_parse():
    assert parse('{"copy": 17, "page": 3}', 7) == (17, 3)
    for raw in ('{"copy": 17, "page": 8}', '{"copy": 0, "page": 3}', '{"copy": 17}', "copy 17", ""):
        assert parse(raw, 7) is None, raw


def test_footer_suggests_the_page(read_run, tmp_path):
    layout, src, *_ = read_run
    work = tmp_path / "work"
    shutil.copytree(src, work)
    s = Store(work)
    row = s.db.execute("SELECT * FROM pages WHERE copy = 3 AND page = 2").fetchone()
    with s.db:   # as if its QR code couldn't be read
        s.db.execute("""UPDATE pages SET copy = NULL, page = NULL, status = 'flagged',
                        problem = 'QR code not readable' WHERE id = ?""", (row["id"],))
    seen = []

    def ask(image):
        seen.append(image)
        return '{"copy": 3, "page": 2}'

    assert read_footers(s, layout, ask) == 1
    box = layout.boxes_on(1, "footer")[0]
    (crop,) = seen   # the printed "Copy 3 · page 2/7", centred in the crop
    assert abs(crop.shape[1] - (60 + 2 * PAD_MM) * PX_PER_MM) < 2
    assert abs(crop.shape[0] - (box.h + 2 * PAD_MM) * PX_PER_MM) < 2
    w = crop.shape[1]
    assert np.mean(crop[:, w // 3:2 * w // 3] < 180) > 0.01 > np.mean(crop[:, :w // 6] < 180)   # ink in the middle
    assert s.db.execute("SELECT footer FROM pages WHERE id = ?", (row["id"],)).fetchone()[0] == "3/2"
    assert g.suggest_assignment(s, row["id"], layout.n_pages) == (3, 2)
    assert not unread(s) and read_footers(s, layout, ask) == 0 and len(seen) == 1   # read once
    s.close()
