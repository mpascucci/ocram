"""Development only: the app reloading itself when a file of omr/ changes, the tablet staying
paired across reloads (omr/gui/tablet.py, keep_pairings). Not part of the installed package, so
not available in normal use; any normal start deletes the kept pairings.

    ~/virtualenvs/omr/bin/python dev_gui.py gui --port 8091 --work ~/Downloads/omr-demo/build/read

The arguments are those of python -m omr gui (or generate-gui, correct-gui, calibrate-gui).
NiceGUI's reload runs this file again in the server process, hence the guard below.
"""

import sys

from omr.__main__ import main

if __name__ in {"__main__", "__mp_main__"}:
    main(sys.argv[1:], dev=True)
