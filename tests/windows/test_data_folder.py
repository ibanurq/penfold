"""Where Penfold keeps its own files on Windows: in the user's folder, never in the one it is installed in."""

import os
import sys
from pathlib import Path

from penfold.recognition.models import default_folder
from penfold.system.diagnostics import log_folder
from penfold.ui.recent_documents import history_file

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"


def test_the_languages_downloaded_the_history_and_the_logs_are_in_the_users_local_application_data() -> None:
    """Where Windows keeps each program's files for the user on that computer (GLib's data and state folders there).

    Not in Penfold's own folder: the user may not write there, nor may a program of the Microsoft Store.
    """
    penfold_folder = Path(os.environ["LOCALAPPDATA"]) / "penfold"
    assert default_folder() == penfold_folder / "tessdata"
    assert history_file() == penfold_folder / "history.json"
    assert log_folder() == penfold_folder / "logs"
