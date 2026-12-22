"""Penfold runs once on Windows too: started again with a PDF, it hands it to the Penfold running (GApplication).

GApplication does it through D-Bus, as on Linux; on Windows, GLib starts a bus of its own for the user the first time.
Two programs here stand for Penfold: Penfold's own handling of the file handed over is the same on every system.
"""

import os
import subprocess
import sys
from pathlib import Path

from tests.gtk_helpers import wait_until

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"

# An application that opens files: the first one, started without any, waits for them; the next, started with one,
# hands it over to the first and ends. The one that opens it writes which one it is (its process) and the file.
APPLICATION = """
import os
import sys
from pathlib import Path

from gi.repository import Gio, GLib

application_id, received, files = sys.argv[1], Path(sys.argv[2]), sys.argv[3:]
application = Gio.Application(application_id=application_id, flags=Gio.ApplicationFlags.HANDLES_OPEN)
loop = GLib.MainLoop()


def on_open(_application, opened, _count, _hint):
    paths = [file.get_path() for file in opened]
    received.write_text("\\n".join([str(os.getpid()), *paths]), encoding="utf-8")
    loop.quit()


application.connect("open", on_open)
application.register(None)
if files:
    if not application.get_is_remote():
        sys.exit("Started again, it found none running")
    application.open([Gio.File.new_for_path(path) for path in files], "")
    Gio.bus_get_sync(Gio.BusType.SESSION, None).flush_sync(None)
else:
    Path(f"{received}.ready").touch()
    GLib.timeout_add_seconds(60, loop.quit)
    loop.run()
    if not received.exists():
        sys.exit("Nothing was handed over to it")
"""


def test_a_pdf_opened_again_goes_to_the_one_running(tmp_path: Path) -> None:
    """With any letter in its name, as a double click in the File Explorer would give it."""
    application = tmp_path / "application.py"
    application.write_text(APPLICATION, encoding="utf-8")
    application_id = f"io.github.ibanurq.Penfold.Test{os.getpid()}"
    received = tmp_path / "received.txt"
    document = tmp_path / "Factura ñ € Ω.pdf"
    document.write_bytes(b"%PDF-1.7\n")
    # What they write goes to files: the bus GLib starts may keep a pipe open, and reading it would never end.
    with (tmp_path / "first.log").open("wb") as first_log, (tmp_path / "second.log").open("wb") as second_log:
        first = subprocess.Popen(
            [sys.executable, str(application), application_id, str(received)], stdout=first_log, stderr=first_log
        )
        try:
            wait_until(lambda: Path(f"{received}.ready").exists() or first.poll() is not None, timeout=60)
            second = subprocess.run(
                [sys.executable, str(application), application_id, str(received), str(document)],
                stdout=second_log,
                stderr=second_log,
                timeout=60,
                check=False,
            )
            if second.returncode == 0:
                first.wait(timeout=60)
        finally:
            if first.poll() is None:
                first.kill()
                first.wait()
    said = f"first: {(tmp_path / 'first.log').read_text(errors='replace')}"
    said += f"\nsecond: {(tmp_path / 'second.log').read_text(errors='replace')}"
    assert (first.returncode, second.returncode) == (0, 0), said
    process, path = received.read_text(encoding="utf-8").splitlines()
    assert int(process) == first.pid, said
    assert Path(path) == document
