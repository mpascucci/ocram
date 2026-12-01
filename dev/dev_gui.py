"""Development only: the app reloading itself when a file of ocram/ changes, the tablet staying
paired across reloads (ocram/gui/tablet.py, keep_pairings). Not part of the installed package, so
not available in normal use; any normal start deletes the kept pairings.

    ~/virtualenvs/omr/bin/python dev/dev_gui.py gui --port 8091 --work ~/Downloads/ocram-demo/build/read

The arguments are those of python -m ocram gui (or generate-gui, correct-gui).
NiceGUI's reload runs this file again in the server process, hence the guard below.

Alt+click on any element of the page copies a line saying where it is and which ocram/ code made
it (dev/dev_inspector.py), to paste to Claude.
"""

import sys

from ocram.__main__ import main

if __name__ in {"__main__", "__mp_main__"}:
    import dev_inspector
    dev_inspector.install()
    main(sys.argv[1:], dev=True)
