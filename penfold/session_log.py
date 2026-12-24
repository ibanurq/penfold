"""The log of a session: what Penfold and its libraries warn of, for About → Troubleshooting and, on Windows, a file.

Everything goes through Python's logging: Penfold's messages and those of its libraries in Python, Python's warnings,
the errors nothing caught, and the messages of the libraries of GLib (GTK, libadwaita, Poppler…), which GLib hands over
to Penfold. The terminal shows them as it did before. What is kept for others to read has no names of documents: each
path a message writes, or the error that came with it, becomes <file 1.pdf>, <file 2.pdf>… (the same file, the same
number), and the user's folder, which on Windows has their name, ~. A library could still write a name in a message of
its own: whoever passes the log on looks at it first.

On Windows, which has no terminal for the programs started from it, the log also goes to a file, one for each of the
last sessions, with what Python knows of a crash: where every thread was. Its last line says that Penfold closed
correctly: without it, Penfold ended in another way (a crash, or Windows shut down with it open).
"""

import contextlib
import ctypes
import faulthandler
import functools
import logging
import os
import re
import sys
import threading
from collections import deque
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import TextIO

from gi.repository import GLib

from penfold import config
from penfold.system import diagnostics

TERMINAL_FORMAT = "%(levelname)s %(name)s: %(message)s"
KEPT_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
KEPT_TIME_FORMAT = "%H:%M:%S"
# How many messages are kept, the last ones: one repeated without end must not fill the memory.
KEPT_MESSAGES = 1000
# Where the system has no terminal (Windows), the log of each session also goes to a file: this one's and those of the
# sessions before it are kept, the newest first.
KEPT_SESSIONS = 5
FILE_NAME = "penfold.log"
# How long the file of a session may grow, in bytes (some ten thousand lines); a crash report still goes after it.
FILE_LIMIT = 1_000_000
LEFT_OUT = "… The rest of the log of this session is left out: its file would grow too big."
CLOSED = "Penfold closed correctly"
# The messages of GLib that its own writer shows (in the terminal, as always), with the level they get in Python's
# logging; the others (information and debugging) it only shows if asked to, with G_MESSAGES_DEBUG.
GLIB_LEVELS = (
    (GLib.LogLevelFlags.LEVEL_ERROR, logging.CRITICAL),
    (GLib.LogLevelFlags.LEVEL_CRITICAL, logging.CRITICAL),
    (GLib.LogLevelFlags.LEVEL_WARNING, logging.WARNING),
    (GLib.LogLevelFlags.LEVEL_MESSAGE, logging.INFO),
)
# The fields of a message of GLib that Penfold keeps: the library it comes from (its domain) and the message.
GLIB_DOMAIN = "GLIB_DOMAIN"
GLIB_MESSAGE = "MESSAGE"
# Marks the messages of GLib, which GLib shows in the terminal itself.
FROM_GLIB = "from_glib"
# A path written in a message, or in an error, between the letters and the dashes of a name: "/a/b.pdf" is not in
# "/a/b.pdf2", and the name "b.pdf" is not in "ab.pdf".
NAME_CHARACTER = r"[\w-]"

logger = logging.getLogger(__name__)


class PathHider:
    r"""Hides the paths in a text: each one remembered, as <file 1.pdf>…, and the user's folder, as ~.

    The forms a path is written in are hidden too: with its backslashes doubled, as in an error ('C:\\Users…'), with
    slashes, as GLib writes them on Windows, and its file's name alone, if it has an extension. Without minding
    capitals, which Windows does not mind either.
    """

    def __init__(self, home: str) -> None:
        """Hide the user's folder, home; a folder of no one's (/root), not."""
        self._home = home
        self._hidden: dict[str, str] = {}
        self._replacements: dict[str, str] = {}
        self._pattern: re.Pattern[str] | None = None
        self._lock = threading.Lock()

    def remember(self, path: str) -> None:
        r"""Hide a path from now on, as the next <file N>, with its extension; not one to no file ("/", "C:\")."""
        name = file_name(path)
        if not name:
            return
        with self._lock:
            if path not in self._hidden:
                self._hidden[path] = f"<file {len(self._hidden) + 1}{Path(name).suffix}>"
                self._pattern = None

    def hide(self, text: str) -> str:
        """The text with the paths remembered, and the user's folder, hidden."""
        with self._lock:
            if self._pattern is None:
                self._replacements = self._find_replacements()
                forms = sorted(self._replacements, key=len, reverse=True)
                alternatives = "|".join(map(re.escape, forms))
                self._pattern = re.compile(rf"(?<!{NAME_CHARACTER})(?:{alternatives})(?!{NAME_CHARACTER})", re.I)
            pattern, replacements = self._pattern, self._replacements
        if not replacements:
            return text
        # A form matched in other capitals is found as written in lower case; one that changes length so (a rare
        # letter) still matched a path.
        return pattern.sub(lambda match: replacements.get(match.group().lower(), "<file>"), text)

    def _find_replacements(self) -> dict[str, str]:
        """What replaces each form of the paths remembered, and of the user's folder, by the form in lower case."""
        replacements: dict[str, str] = {}
        for path, hidden in self._hidden.items():
            for form in written_forms(path):
                replacements.setdefault(form.lower(), hidden)
            name = file_name(path)
            if Path(name).suffix:
                replacements.setdefault(name.lower(), hidden)
        if len(path_parts(self._home)) > 1:
            for form in written_forms(self._home):
                replacements.setdefault(form.lower(), "~")
        return replacements


def path_parts(path: str) -> list[str]:
    r"""The names a path is made of, whatever it is written with: "C:\Users/Alex" gives ["C:", "Users", "Alex"]."""
    return [part for part in re.split(r"[\\/]", path) if part]


def file_name(path: str) -> str:
    r"""The name of the file or folder a path leads to; empty for a root ("/", "C:\") or a path to none ("", ".")."""
    parts = path_parts(path)
    name = parts[-1] if parts else ""
    return "" if name in {".", ".."} or name.endswith(":") else name


def written_forms(path: str) -> set[str]:
    """How a path may be written: as it is, as an error writes it (its backslashes doubled), with slashes (by GLib)."""
    return {path, repr(path)[1:-1], path.replace("\\", "/")}


def paths_in(record: logging.LogRecord) -> Iterator[str]:
    """The paths a record writes: its arguments that are paths, and those of the errors that came with it.

    Of an error, also the paths it was made with (Penfold's own errors, such as one saving) and those of the system's
    (OSError's file names); of those that led to it, the same.
    """
    arguments = record.args.values() if isinstance(record.args, Mapping) else record.args or ()
    yield from (os.fsdecode(argument) for argument in arguments if isinstance(argument, os.PathLike))
    error = record.exc_info[1] if record.exc_info else None
    seen: set[int] = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        yield from (os.fsdecode(argument) for argument in error.args if isinstance(argument, os.PathLike))
        if isinstance(error, OSError):
            names = (error.filename, error.filename2)
            yield from (os.fsdecode(name) for name in names if isinstance(name, str | bytes | os.PathLike))
        error = error.__cause__ or error.__context__


class PrivateFormatter(logging.Formatter):
    """Writes a message with the time, and without the names of documents."""

    def __init__(self, hider: PathHider) -> None:
        """Hide the paths with hider, which remembers those of each message for the ones after it."""
        super().__init__(KEPT_FORMAT, KEPT_TIME_FORMAT)
        self._hider = hider

    def format(self, record: logging.LogRecord) -> str:
        """The message as logging writes it (with its error, if one came with it), its paths hidden.

        Without the line break that ends Python's warnings.
        """
        for path in paths_in(record):
            self._hider.remember(path)
        return self._hider.hide(super().format(record).rstrip("\n"))


class KeptMessages(logging.Handler):
    """Keeps the last messages, written without names, for About."""

    def __init__(self, hider: PathHider) -> None:
        """Keep the messages written with hider's paths hidden."""
        super().__init__()
        self.setFormatter(PrivateFormatter(hider))
        self._messages: deque[str] = deque(maxlen=KEPT_MESSAGES)

    def emit(self, record: logging.LogRecord) -> None:
        """Keep a message (with the lock of the handler, which logging takes)."""
        try:
            self._messages.append(self.format(record))
        except Exception:  # noqa: BLE001 - as every handler of logging: it says so, and Penfold goes on.
            self.handleError(record)

    def messages(self) -> list[str]:
        """The messages kept, the oldest first; those of several lines (an error, with where it was), whole."""
        self.acquire()
        try:
            return list(self._messages)
        finally:
            self.release()


class SessionFile(logging.Handler):
    """Writes the messages to the file of the session, without names, up to FILE_LIMIT."""

    def __init__(self, stream: TextIO, hider: PathHider) -> None:
        """Write to stream, open, with hider's paths hidden."""
        super().__init__()
        self.setFormatter(PrivateFormatter(hider))
        self.stream = stream
        self._size = 0
        self._full = False

    def write(self, text: str) -> None:
        """Write a line (or several), if it fits; the first that does not says that the rest is left out."""
        if self._full:
            return
        size = len(text.encode(errors="backslashreplace")) + 1
        if self._size + size > FILE_LIMIT:
            self._full = True
            text = LEFT_OUT
        self.stream.write(f"{text}\n")
        self.stream.flush()
        self._size += size

    def write_end(self) -> None:
        """Write that Penfold closed correctly, also in a file already full."""
        self.acquire()
        try:
            self.stream.write(f"{datetime.now().strftime(KEPT_TIME_FORMAT)} {CLOSED}\n")
            self.stream.flush()
        finally:
            self.release()

    def emit(self, record: logging.LogRecord) -> None:
        """Write a message (with the lock of the handler, which logging takes)."""
        try:
            self.write(self.format(record))
        except Exception:  # noqa: BLE001 - as every handler of logging: it says so, and Penfold goes on.
            self.handleError(record)


def open_session_file(folder: Path) -> TextIO:
    """Open the file of this session in a folder, the files of the sessions before moved back one place.

    The oldest of KEPT_SESSIONS goes.

    Raises:
        OSError: the folder cannot be made, or a file moved or opened.
    """
    folder.mkdir(parents=True, exist_ok=True)
    for number in reversed(range(1, KEPT_SESSIONS)):
        with contextlib.suppress(FileNotFoundError):
            (folder / session_file_name(number - 1)).replace(folder / session_file_name(number))
    return (folder / FILE_NAME).open("w", encoding="utf-8", errors="backslashreplace")


def session_file_name(number: int) -> str:
    """The name of the file of a session: penfold.log, this one's; penfold.1.log, the one before it, and so on."""
    return FILE_NAME if number == 0 else f"penfold.{number}.log"


class SessionLog:
    """The log of this session: what is kept of it, without names, and its file, if it has one."""

    def __init__(self, home: str) -> None:
        """Hide the user's folder, home, in what is kept."""
        self.hider = PathHider(home)
        self.kept = KeptMessages(self.hider)
        # Where the files of the sessions are, once this one writes its own.
        self.folder: Path | None = None
        self._file: SessionFile | None = None
        self._started = False

    def start(self) -> None:
        """Keep every message from now on, and show them in the terminal as before, if there is one; only once.

        Also, if Penfold crashes in C code (GTK, Poppler, qpdf), the terminal shows where every thread was.
        """
        if self._started:
            return
        self._started = True
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        # None if Windows starts Penfold without a console.
        if sys.stderr is not None:
            faulthandler.enable()
            terminal = logging.StreamHandler()
            terminal.setFormatter(logging.Formatter(TERMINAL_FORMAT))
            terminal.addFilter(lambda record: not getattr(record, FROM_GLIB, False))
            root.addHandler(terminal)
        root.addHandler(self.kept)
        # pikepdf says at INFO level that it has started; only its warnings are of interest.
        logging.getLogger("pikepdf").setLevel(logging.WARNING)
        logging.captureWarnings(True)
        sys.excepthook = log_uncaught
        threading.excepthook = log_uncaught_in_thread
        # Only once in a process: GLib does not take another.
        GLib.log_set_writer_func(write_glib_message, None)

    def keep_in_file(self, folder: Path) -> None:
        """Write the log in a file in a folder too, from what was kept; and there where every thread was, in a crash.

        Only once, and only after start().
        """
        if not self._started or self.folder is not None:
            return
        try:
            handler = self.open_file(folder)
        except OSError:
            logger.warning("Could not keep the log of this session in a file", exc_info=True)
            return
        logging.getLogger().addHandler(handler)
        faulthandler.enable(handler.stream)
        self.folder = folder
        self._file = handler

    def close(self) -> None:
        """Write at the end of the file of the session, if it has one, that Penfold closed correctly.

        The file stays open: Python and GTK still have to finish, and could crash.
        """
        if self._file is None:
            return
        try:
            self._file.write_end()
        except OSError:
            logger.warning("Could not write the end of the log of this session", exc_info=True)

    def open_file(self, folder: Path) -> SessionFile:
        """Open the file of this session in a folder, with a heading and the messages kept so far.

        Raises:
            OSError: the folder cannot be made, or a file moved or opened.
        """
        handler = SessionFile(open_session_file(folder), self.hider)
        started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        handler.write(f"Penfold {config.VERSION} on {diagnostics.system_name()}, started {started}")
        for message in self.kept.messages():
            handler.write(message)
        return handler

    def text(self) -> str:
        """The messages kept, one after another."""
        return "\n".join(self.kept.messages())


@functools.cache
def current() -> SessionLog:
    """The log of this session."""
    return SessionLog(GLib.get_home_dir())


def start() -> None:
    """Keep every message of this session from now on (main(), first of all)."""
    current().start()


def keep_in_file() -> None:
    """Write the log of this session in a file too, on a system that keeps them (Windows); only once.

    Only in the instance of Penfold that shows the windows (in its do_startup): the others hand their files over to it
    and end, and would move its file away.
    """
    folder = diagnostics.log_folder()
    if folder is not None:
        current().keep_in_file(folder)


def close() -> None:
    """Say in the file of this session, if it has one, that Penfold closed correctly (main(), last of all)."""
    current().close()


def log_uncaught(kind: type[BaseException], error: BaseException, trace: TracebackType | None) -> None:
    """Log an error nothing caught, with where it was, as Python would show it; Ctrl+C in the terminal, as Python does.

    GTK's signals and Penfold's callbacks end here too, through PyGObject.
    """
    if issubclass(kind, KeyboardInterrupt):
        sys.__excepthook__(kind, error, trace)
        return
    logger.error("An error not caught", exc_info=(kind, error, trace))


def log_uncaught_in_thread(arguments: threading.ExceptHookArgs) -> None:
    """Log an error nothing caught in a thread of Penfold's, as log_uncaught; a thread that exits, as Python, not."""
    if arguments.exc_type is SystemExit:
        return
    name = arguments.thread.name if arguments.thread is not None else "?"
    logger.error("An error not caught, in the thread %s", name, exc_info=arguments.exc_value)


def write_glib_message(
    level: GLib.LogLevelFlags, fields: Sequence[GLib.LogField], _n_fields: int, user_data: None
) -> GLib.LogWriterOutput:
    """Keep a message of GLib's libraries that GLib shows, then let GLib show it, as it does (it may end Penfold)."""
    kept_level = next((kept for glib_level, kept in GLIB_LEVELS if level & glib_level), None)
    if kept_level is not None:
        texts = {field.key: field_text(field) for field in fields if field.key in {GLIB_DOMAIN, GLIB_MESSAGE}}
        domain = texts.get(GLIB_DOMAIN) or "GLib"
        logging.getLogger(domain).log(kept_level, "%s", texts.get(GLIB_MESSAGE, ""), extra={FROM_GLIB: True})
    return GLib.log_writer_default(level, fields, user_data)


def field_text(field: GLib.LogField) -> str:
    """The text of a field of a message of GLib, as long as it says, or up to its zero byte if it says -1."""
    data = ctypes.string_at(field.value) if field.length < 0 else ctypes.string_at(field.value, field.length)
    return data.decode(errors="replace")
