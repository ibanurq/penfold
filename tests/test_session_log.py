"""The log of a session: what is kept of it for About, without the names of documents, and what the terminal shows."""

import logging
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from penfold import config, main, session_log
from penfold.errors import PenfoldError
from penfold.session_log import KeptMessages, PathHider, SessionLog

PROJECT_DIRECTORY = Path(__file__).parent.parent
WINDOWS_DOCUMENT = r"C:\Users\Alex\Facturas\Factura 2026.pdf"


@pytest.fixture
def log() -> SessionLog:
    return SessionLog("/home/alex")


@pytest.fixture
def logger(log: SessionLog) -> Iterator[logging.Logger]:
    """A logger of its own that only writes to what is kept of log (not to the root's, nor to the terminal)."""
    kept_logger = logging.getLogger("penfold.test")
    kept_logger.propagate = False
    kept_logger.addHandler(log.kept)
    yield kept_logger
    kept_logger.removeHandler(log.kept)
    kept_logger.propagate = True


def test_a_path_is_hidden_with_the_extension_of_its_file() -> None:
    hider = PathHider("/home/alex")
    hider.remember("/home/alex/Facturas/factura ñ 2026.pdf")
    assert hider.hide("Could not save /home/alex/Facturas/factura ñ 2026.pdf.") == "Could not save <file 1.pdf>."


def test_the_same_path_keeps_its_number_and_another_one_takes_the_next() -> None:
    hider = PathHider("/home/alex")
    for path in ("/media/usb/a.pdf", "/media/usb/b.png", "/media/usb/a.pdf", "/media/usb"):
        hider.remember(path)
    hidden = hider.hide("/media/usb/a.pdf, /media/usb/b.png, /media/usb/a.pdf and /media/usb")
    assert hidden == "<file 1.pdf>, <file 2.png>, <file 1.pdf> and <file 3>"


def test_a_windows_path_is_hidden_as_errors_and_glib_write_it_and_in_other_capitals() -> None:
    hider = PathHider(r"C:\Users\Alex")
    hider.remember(WINDOWS_DOCUMENT)
    texts = (
        WINDOWS_DOCUMENT,
        repr(WINDOWS_DOCUMENT),
        "C:/Users/Alex/Facturas/Factura 2026.pdf",
        r"c:\users\alex\facturas\factura 2026.PDF",
    )
    assert [hider.hide(text) for text in texts] == ["<file 1.pdf>", "'<file 1.pdf>'", "<file 1.pdf>", "<file 1.pdf>"]


def test_the_name_of_a_file_is_hidden_alone_too_if_it_has_an_extension() -> None:
    hider = PathHider("/home/alex")
    hider.remember("/home/alex/Facturas/factura.pdf")
    hider.remember("/home/alex/Facturas")
    assert hider.hide("qpdf: factura.pdf (offset 12): no trailer") == "qpdf: <file 1.pdf> (offset 12): no trailer"
    assert hider.hide("Facturas, all of them") == "Facturas, all of them"


def test_a_path_or_a_name_within_a_longer_one_is_not_taken_for_it() -> None:
    hider = PathHider("/home/alex")
    hider.remember("/media/usb/b.pdf")
    assert hider.hide("/media/usb/b.pdf2 ab.pdf b.pdf-old") == "/media/usb/b.pdf2 ab.pdf b.pdf-old"


def test_the_users_folder_is_hidden_as_a_tilde() -> None:
    text = "/home/alex/Proyectos/penfold/window.py, /home/alexis/a.py and /home/alex"
    assert PathHider("/home/alex").hide(text) == "~/Proyectos/penfold/window.py, /home/alexis/a.py and ~"
    windows = PathHider(r"C:\Users\Alex Pérez")
    assert windows.hide(r"C:\Users\Alex Pérez\AppData\Local\penfold") == r"~\AppData\Local\penfold"


def test_a_folder_of_no_one_is_not_hidden() -> None:
    assert PathHider("/root").hide("/root/a.py") == "/root/a.py"
    assert PathHider("/").hide("/usr/lib/a.py") == "/usr/lib/a.py"


@pytest.mark.parametrize("path", ["", ".", "/", "C:\\", "C:", "//"])
def test_a_path_that_leads_to_no_file_is_not_remembered(path: str) -> None:
    hider = PathHider("/home/alex")
    hider.remember(path)
    assert hider.hide("C:\\ / . a") == "C:\\ / . a"


def test_a_message_is_kept_with_its_time_and_its_paths_hidden(log: SessionLog, logger: logging.Logger) -> None:
    logger.warning("Could not save %s", Path("/home/alex/Facturas/factura.pdf"))
    logger.warning("Could not download the file of %s", "spa")
    assert re.fullmatch(r"\d\d:\d\d:\d\d WARNING penfold\.test: Could not save <file 1\.pdf>", log.kept.messages()[0])
    assert log.kept.messages()[1].endswith(": Could not download the file of spa")


def test_the_paths_given_by_name_are_hidden_too(log: SessionLog, logger: logging.Logger) -> None:
    logger.warning("Could not open %(path)s", {"path": Path("/media/usb/a.pdf")})
    assert log.text().endswith(": Could not open <file 1.pdf>")


def test_the_paths_of_an_error_and_of_those_behind_it_are_hidden(
    log: SessionLog, logger: logging.Logger, tmp_path: Path
) -> None:
    missing = tmp_path / "Facturas de Alex.pdf"
    copy = tmp_path / "copia.pdf"
    try:
        try:
            missing.read_bytes()
        except OSError as error:
            raise PenfoldError(copy) from error
    except PenfoldError:
        logger.exception("Could not save it")
    text = log.text()
    assert "Alex" not in text
    assert "copia" not in text
    # The error first, then the one behind it (whose message is in the system's language).
    assert "PenfoldError: <file 1.pdf>" in text
    assert re.search(r"FileNotFoundError: .*'<file 2\.pdf>'", text)


def test_a_warning_of_python_is_kept_without_the_line_break_it_ends_with(
    log: SessionLog, logger: logging.Logger
) -> None:
    logger.warning("a.py:1: UserWarning: a warning\n  warnings.warn('a warning')\n")
    assert log.text().endswith("  warnings.warn('a warning')")


def test_only_the_last_messages_are_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session_log, "KEPT_MESSAGES", 3)
    kept = KeptMessages(PathHider("/home/alex"))
    for number in range(5):
        kept.handle(logging.makeLogRecord({"msg": "message %d", "args": (number,), "levelno": logging.WARNING}))
    assert [message[-9:] for message in kept.messages()] == ["message 2", "message 3", "message 4"]


def test_nothing_is_kept_before_a_message(log: SessionLog) -> None:
    assert log.text() == ""


def test_the_file_of_a_session_starts_with_penfold_the_system_and_when_then_what_was_kept(
    log: SessionLog, logger: logging.Logger, tmp_path: Path
) -> None:
    logger.warning("Could not save %s", Path("/home/alex/Facturas/factura.pdf"))
    handler = log.open_file(tmp_path)
    handler.stream.close()
    heading, message = (tmp_path / "penfold.log").read_text(encoding="utf-8").splitlines()
    started = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d"
    assert re.fullmatch(rf"Penfold {re.escape(config.VERSION)} on .+, started {started}", heading)
    assert message.endswith("WARNING penfold.test: Could not save <file 1.pdf>")


def test_the_messages_after_go_to_the_file_too_without_names(
    log: SessionLog, logger: logging.Logger, tmp_path: Path
) -> None:
    handler = log.open_file(tmp_path)
    logger.addHandler(handler)
    try:
        logger.warning("Could not save %s", Path("/home/alex/Facturas/factura.pdf"))
        logger.warning("Could not open %s again", Path("/home/alex/Facturas/factura.pdf"))
    finally:
        logger.removeHandler(handler)
        handler.stream.close()
    lines = (tmp_path / "penfold.log").read_text(encoding="utf-8").splitlines()
    messages = [line.split(": ", 1)[1] for line in lines[1:]]
    assert messages == ["Could not save <file 1.pdf>", "Could not open <file 1.pdf> again"]


def test_the_files_of_the_sessions_before_move_back_and_the_oldest_goes(log: SessionLog, tmp_path: Path) -> None:
    names = ["penfold.log", *(f"penfold.{number}.log" for number in range(1, session_log.KEPT_SESSIONS))]
    for number, name in enumerate(names):
        (tmp_path / name).write_text(f"session {number}", encoding="utf-8")
    log.open_file(tmp_path).stream.close()
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(names)
    assert [(tmp_path / name).read_text(encoding="utf-8") for name in names[1:]] == [
        f"session {number}" for number in range(session_log.KEPT_SESSIONS - 1)
    ]
    assert (tmp_path / "penfold.log").read_text(encoding="utf-8").startswith("Penfold ")


def test_the_folder_of_the_files_is_made_if_it_is_not_there(log: SessionLog, tmp_path: Path) -> None:
    log.open_file(tmp_path / "penfold" / "logs").stream.close()
    assert (tmp_path / "penfold" / "logs" / "penfold.log").is_file()


def test_a_folder_that_cannot_be_made_is_an_error(log: SessionLog, tmp_path: Path) -> None:
    (tmp_path / "penfold").write_text("a file, not a folder", encoding="utf-8")
    with pytest.raises((NotADirectoryError, FileExistsError)):  # Linux's error, and Windows'
        log.open_file(tmp_path / "penfold" / "logs")


def test_a_file_too_big_says_that_the_rest_is_left_out(
    log: SessionLog, logger: logging.Logger, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_log, "FILE_LIMIT", 300)
    handler = log.open_file(tmp_path)
    logger.addHandler(handler)
    try:
        for number in range(20):
            logger.warning("message %d", number)
    finally:
        logger.removeHandler(handler)
        handler.stream.close()
    lines = (tmp_path / "penfold.log").read_text(encoding="utf-8").splitlines()
    assert lines[-1] == session_log.LEFT_OUT
    assert re.search(r"message \d+$", lines[-2])
    assert "message 19" not in lines
    assert sum(len(line.encode()) + 1 for line in lines[:-1]) <= session_log.FILE_LIMIT


def test_the_end_is_written_also_in_a_file_too_big(
    log: SessionLog, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_log, "FILE_LIMIT", 100)
    handler = log.open_file(tmp_path)
    handler.write("x" * 100)
    handler.write_end()
    handler.stream.close()
    lines = (tmp_path / "penfold.log").read_text(encoding="utf-8").splitlines()
    assert lines[-2] == session_log.LEFT_OUT
    assert re.fullmatch(r"\d\d:\d\d:\d\d Penfold closed correctly", lines[-1])


def test_the_end_without_a_file_is_nothing(log: SessionLog) -> None:
    log.close()  # As on Linux.
    assert log.text() == ""


@pytest.mark.usefixtures("application")
def test_penfold_says_that_it_closed_correctly_once_it_has_run(monkeypatch: pytest.MonkeyPatch) -> None:
    done: list[str] = []

    class Application:
        def run(self, _arguments: list[str]) -> int:
            done.append("run")
            return 3

    monkeypatch.setattr("penfold.application.PenfoldApplication", Application)
    for name in ("set_up_translations", "load_resources"):
        monkeypatch.setattr(main, name, lambda _folder: None)
    monkeypatch.setattr(session_log, "start", lambda: done.append("start"))
    monkeypatch.setattr(session_log, "close", lambda: done.append("close"))
    assert main.main("", "") == 3
    assert done == ["start", "run", "close"]


# Run apart: GLib takes its writer once in a process, and Penfold's way of logging stays for the rest of it.
SESSION = """
import logging
import threading
import warnings
from pathlib import Path

from gi.repository import GLib

from penfold import session_log

session_log.start()
document = Path(GLib.get_home_dir()) / "Facturas" / "factura ñ.pdf"
logging.getLogger("penfold.test").warning("Could not save %s", document)
warnings.warn("a warning of Python", UserWarning)
fields = {"MESSAGE": GLib.Variant("s", "a warning of GTK about factura ñ.pdf")}
GLib.log_variant("Gtk", GLib.LogLevelFlags.LEVEL_WARNING, GLib.Variant("a{sv}", fields))
fields = {"MESSAGE": GLib.Variant("s", "what GLib only shows when asked to")}
GLib.log_variant("Gtk", GLib.LogLevelFlags.LEVEL_DEBUG, GLib.Variant("a{sv}", fields))
worker = threading.Thread(target=lambda: 1 / 0, name="worker")
worker.start()
worker.join()
loop = GLib.MainLoop()


def fail():
    loop.quit()
    raise ValueError("in a callback")


GLib.idle_add(fail)
loop.run()
print(session_log.current().text())
"""


@pytest.fixture(scope="module")
def session() -> subprocess.CompletedProcess[str]:
    """A session that logs a message of each kind: what it keeps, and what it shows in the terminal."""
    # Python writes in UTF-8, also on Windows, where it would write what goes to a pipe in the system's code page.
    environment = {**os.environ, "PYTHONUTF8": "1"}
    return subprocess.run(
        [sys.executable, "-c", SESSION],
        cwd=PROJECT_DIRECTORY,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        timeout=60,
    )


def test_a_session_keeps_the_messages_of_each_kind_without_names(session: subprocess.CompletedProcess[str]) -> None:
    kept = session.stdout
    assert "WARNING penfold.test: Could not save <file 1.pdf>\n" in kept
    assert "WARNING py.warnings: " in kept
    assert "UserWarning: a warning of Python" in kept
    assert "WARNING Gtk: a warning of GTK about <file 1.pdf>\n" in kept
    assert "ERROR penfold.session_log: An error not caught, in the thread worker\n" in kept
    assert "ZeroDivisionError" in kept
    assert "ERROR penfold.session_log: An error not caught\n" in kept
    assert "ValueError: in a callback" in kept
    assert "factura" not in kept
    assert "what GLib only shows when asked to" not in kept


def test_the_terminal_shows_them_as_before_with_their_names(session: subprocess.CompletedProcess[str]) -> None:
    """Python's, as logging writes them; GLib's, once, as GLib writes them."""
    terminal = session.stderr
    assert re.search(r"WARNING penfold\.test: Could not save .+Facturas.factura", terminal)
    assert terminal.count("a warning of GTK about factura") == 1
    assert "Gtk-WARNING **" in terminal
    assert "ValueError: in a callback" in terminal
    assert "what GLib only shows when asked to" not in terminal


# Run apart too: Penfold closes, as main() does, after writing its log in a file.
CLOSING = """
import logging
import sys
from pathlib import Path

from penfold import session_log

session_log.start()
session_log.current().keep_in_file(Path(sys.argv[1]))
logging.getLogger("penfold.test").warning("The last message")
session_log.close()
"""


def test_the_file_of_a_session_closed_correctly_ends_saying_so(tmp_path: Path) -> None:
    arguments = [sys.executable, "-c", CLOSING, str(tmp_path)]
    closed = subprocess.run(arguments, cwd=PROJECT_DIRECTORY, capture_output=True, timeout=60, check=True)
    lines = (tmp_path / "penfold.log").read_text(encoding="utf-8").splitlines()
    assert lines[1].endswith(" WARNING penfold.test: The last message")
    assert re.fullmatch(r"\d\d:\d\d:\d\d Penfold closed correctly", lines[2])
    assert len(lines) == 3
    assert b"closed correctly" not in closed.stderr  # Only in the file: the terminal shows no more than before.


# Run apart too: Penfold ends in a crash, after writing its log in a file.
CRASH = """
import faulthandler
import logging
import sys
from pathlib import Path

from gi.repository import GLib

from penfold import session_log

session_log.start()
logging.getLogger("penfold.test").warning("Before the file: %s", Path(GLib.get_home_dir()) / "factura.pdf")
session_log.current().keep_in_file(Path(sys.argv[1]))
fields = {"MESSAGE": GLib.Variant("s", "a warning of GTK")}
GLib.log_variant("Gtk", GLib.LogLevelFlags.LEVEL_WARNING, GLib.Variant("a{sv}", fields))
faulthandler._sigsegv()
"""


def test_the_file_has_what_came_before_and_after_and_where_penfold_crashed(tmp_path: Path) -> None:
    arguments = [sys.executable, "-c", CRASH, str(tmp_path)]
    crashed = subprocess.run(arguments, cwd=PROJECT_DIRECTORY, capture_output=True, timeout=60, check=False)
    assert crashed.returncode != 0
    lines = (tmp_path / "penfold.log").read_text(encoding="utf-8", errors="replace").splitlines()
    assert lines[0].startswith(f"Penfold {config.VERSION} on ")
    assert lines[1].endswith(" WARNING penfold.test: Before the file: <file 1.pdf>")
    assert lines[2].endswith(" WARNING Gtk: a warning of GTK")
    assert "Fatal Python error: Segmentation fault" in lines[3:]
    assert not any(session_log.CLOSED in line for line in lines)
