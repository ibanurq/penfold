"""Only penfold/system/ uses what depends on the system Penfold runs on: no other file of Penfold does.

Neither does what each system's own code shares, penfold/system/shared/: it is checked as the rest of Penfold.

Outside it, the rest of Penfold may use, of Python's own modules and of the GNOME libraries, only what is accepted
below, each checked to do the same on every system: the modules that do, whole; of those that reach the system (os,
sys, subprocess, shutil, mimetypes, GLib, Gio), only the names in a list, however they are written (os.path.sep, from os
import sep, getattr(os, "sep") or under another name). Anything else fails, also what is new: if it does the same on
every system, it is added to the lists; if not, it goes to penfold/system/.

Paths cannot be listed so: the texts are looked at for the Flatpak's own (its description and its folder), Linux's
folders and Windows' drives, whole or written in pieces (also from os.sep, with joinpath or added up). Pieces in a
tuple or a list are taken for a path when the first is one of those folders: ("run", "stop") would be too, and fail,
though it is not one. It is left so: telling them apart would mean guessing, and a path missed is not seen, while a
mistake shows (write those words otherwise).

What a library does inside cannot be seen: a name accepted here may answer otherwise on another system (that is for
whoever takes Penfold there to check).

Inside penfold/system/, what only Windows has (its own modules, such as winreg, names such as ctypes.windll or
os.startfile, its GNOME libraries and its paths: a list) is only used by Windows' own code, penfold/system/windows/.
That each system's own code uses nothing of the other's is checked in tests/test_architecture.py.
"""

import ast
import posixpath
import re
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

PACKAGE_DIRECTORY = Path(__file__).parent.parent / "penfold"
SYSTEM_DIRECTORY = PACKAGE_DIRECTORY / "system"
WINDOWS_DIRECTORY = SYSTEM_DIRECTORY / "windows"
SHARED_DIRECTORY = SYSTEM_DIRECTORY / "shared"

# The paths that only some systems have, written as they are or as the start of a longer one: the Flatpak's own (its
# description, and /app, where it is installed) and Linux's folders.
SYSTEM_PATHS = (
    "/.flatpak-info",
    "/app",
    "/usr",
    "/run",
    "/tmp",
    "/etc",
    "/var",
    "/proc",
    "/home",
    "/opt",
    "/dev",
    "/sys",
    "/bin",
    "/sbin",
    "/lib",
    "/lib64",
    "/mnt",
    "/media",
    "/srv",
    "/root",
    "/boot",
)
# A Windows path: a drive ("C:\", "C:/") or a shared folder ("\\server").
WINDOWS_PATH = re.compile(r"[A-Za-z]:[\\/]|\\\\")
# Python's own modules that do the same on every system, used whole.
PORTABLE_MODULES = frozenset(
    {
        "atexit",
        "bisect",
        "collections",
        "collections.abc",
        "concurrent.futures",
        "contextlib",
        "copy",
        "dataclasses",
        "datetime",
        "enum",
        "faulthandler",
        "functools",
        "gettext",
        "hashlib",
        "http.client",
        "io",
        "itertools",
        "json",
        "logging",
        "math",
        "pathlib",
        "re",
        "secrets",
        "socket",
        "ssl",
        "statistics",
        "string",
        "struct",
        "tempfile",
        "threading",
        "time",
        "types",
        "typing",
        "unicodedata",
        "urllib.parse",
        "uuid",
        "weakref",
        "zlib",
    }
)
# Of the modules that reach the system, or tell the systems apart, the names that do the same on every system.
ACCEPTED_NAMES = {
    "os": frozenset({"O_CREAT", "O_EXCL", "O_WRONLY", "PathLike", "close", "fsdecode", "open"}),
    # stderr is None if Windows starts Penfold without a console: penfold/session_log.py asks.
    "sys": frozenset({"__excepthook__", "argv", "excepthook", "stderr", "version_info"}),
    # Not starting a program: on Windows, it needs to be told not to open a window (penfold/system/programs.py).
    "subprocess": frozenset({"CompletedProcess", "TimeoutExpired"}),
    # Reading the text of a message of GLib, which it gives by where it is in memory (penfold/session_log.py), and
    # calling a library that penfold/system/ loads (penfold/signing/): no long numbers, whose size changes.
    "ctypes": frozenset(
        {
            "CFUNCTYPE",
            "POINTER",
            "Structure",
            "_Pointer",
            "addressof",
            "c_char",
            "c_char_p",
            "c_int",
            "c_size_t",
            "c_uint",
            "c_void_p",
            "create_string_buffer",
            "memmove",
            "string_at",
        }
    ),
    # A file seen as if it were in memory, only to read it or with changes that are only there (asked with access,
    # which every system has).
    "mmap": frozenset({"ACCESS_COPY", "ACCESS_READ", "mmap"}),
    "shutil": frozenset({"copy2", "copyfile", "copymode", "move", "rmtree"}),
    "mimetypes": frozenset({"guess_type"}),
    "GLib": frozenset(
        {
            "Bytes",
            "DateTime",
            "Error",
            "LogField",
            "LogLevelFlags",
            "LogWriterOutput",
            "MAJOR_VERSION",
            "MICRO_VERSION",
            "MINOR_VERSION",
            "OptionArg",
            "OptionFlags",
            "SOURCE_CONTINUE",
            "SOURCE_REMOVE",
            "Variant",
            "VariantBuilder",
            "VariantDict",
            "VariantType",
            "filename_to_uri",
            "format_size",
            "get_home_dir",
            "get_language_names",
            "get_monotonic_time",
            "get_user_data_dir",
            "idle_add",
            "log_set_writer_func",
            "log_writer_default",
            "markup_escape_text",
            "source_remove",
            "timeout_add",
        }
    ),
    "Gio": frozenset(
        {
            "Application",
            "ApplicationFlags",
            "AsyncResult",
            "File",
            "FileMonitor",
            "FileMonitorFlags",
            "Icon",
            "ListModel",
            "ListStore",
            "Menu",
            "MenuItem",
            "MenuModel",
            "PropertyAction",
            "Resource",
            "Settings",
            "SettingsBindFlags",
            "SimpleAction",
            "SimpleActionGroup",
            "resources_register",
        }
    ),
}
# The GNOME libraries Penfold uses (the others are of one system: GLibUnix, GioUnix, GdkX11, GdkWin32…).
GNOME_LIBRARIES = frozenset(
    {"Adw", "Gdk", "Gio", "GLib", "GObject", "Graphene", "Gsk", "Gtk", "Pango", "PangoCairo", "Poppler"}
)
GNOME = "gi.repository"
# What only Windows has, which only penfold/system/windows/ may use: its own modules, names in modules every system has
# and its own GNOME libraries (and its paths, WINDOWS_PATH).
WINDOWS_MODULES = frozenset({"_winapi", "ctypes.wintypes", "msvcrt", "nt", "winreg", "winsound"})
WINDOWS_NAMES = {
    "ctypes": frozenset(
        {
            "FormatError",
            "GetLastError",
            "HRESULT",
            "OleDLL",
            "WINFUNCTYPE",
            "WinDLL",
            "WinError",
            "get_last_error",
            "oledll",
            "set_last_error",
            "windll",
        }
    ),
    "os": frozenset({"add_dll_directory", "startfile"}),
    "signal": frozenset({"CTRL_BREAK_EVENT", "CTRL_C_EVENT"}),
    "ssl": frozenset({"enum_certificates", "enum_crls"}),
    "subprocess": frozenset(
        {
            "ABOVE_NORMAL_PRIORITY_CLASS",
            "BELOW_NORMAL_PRIORITY_CLASS",
            "CREATE_BREAKAWAY_FROM_JOB",
            "CREATE_DEFAULT_ERROR_MODE",
            "CREATE_NEW_CONSOLE",
            "CREATE_NEW_PROCESS_GROUP",
            "CREATE_NO_WINDOW",
            "DETACHED_PROCESS",
            "HIGH_PRIORITY_CLASS",
            "IDLE_PRIORITY_CLASS",
            "NORMAL_PRIORITY_CLASS",
            "REALTIME_PRIORITY_CLASS",
            "STARTF_USESHOWWINDOW",
            "STARTF_USESTDHANDLES",
            "STARTUPINFO",
            "SW_HIDE",
        }
    ),
    "sys": frozenset({"dllhandle", "getwindowsversion", "winver"}),
}
WINDOWS_LIBRARIES = frozenset({"GdkWin32", "GioWin32", "GLibWin32"})


def system_uses(source: str) -> Iterator[str]:
    """Yield what a Python source uses that depends on the system, or that is not known not to."""
    tree = ast.parse(source)
    modules = _modules_by_name(tree)
    roots = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    for node in ast.walk(tree):
        yield from _node_uses(node, modules, roots)


def _node_uses(node: ast.AST, modules: dict[str, str], roots: set[int]) -> Iterator[str]:
    """What one node uses that depends on the system; modules, by the name they go by; roots, the names before a dot."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        if _is_system_path(node.value):
            yield repr(node.value)
    elif isinstance(node, ast.Import):
        yield from (used for alias in node.names if (used := _unaccepted(alias.name)))
    elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
        yield from _imported_from(node.module, [alias.name for alias in node.names])
    elif isinstance(node, ast.Attribute | ast.Name):
        yield from _name_uses(node, modules, roots)
    elif (path := _path_in_pieces(node)) and _is_system_path(path):
        yield repr(path)


def _name_uses(node: ast.Attribute | ast.Name, modules: dict[str, str], roots: set[int]) -> Iterator[str]:
    """What a name uses: a name in a module (os.environ), a module whole (as in getattr(os, "sep")), or __import__."""
    if isinstance(node, ast.Attribute):
        if isinstance(node.value, ast.Name) and node.value.id in modules:
            yield from filter(None, [_unaccepted_attribute(modules[node.value.id], node.attr)])
    elif node.id == "__import__":
        yield node.id
    elif node.id in modules and id(node) not in roots and modules[node.id] in ACCEPTED_NAMES:
        yield modules[node.id]


def _modules_by_name(tree: ast.AST) -> dict[str, str]:
    """The modules a file imports, by the name they go by in it: "import locale as region" gives {"region": "locale"}.

    A GNOME library goes by its own name: "from gi.repository import GLib" gives {"GLib": "GLib"}. From a module, a name
    goes by its full name: "from os import path" gives {"path": "os.path"}.
    """
    modules = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    modules[alias.asname] = alias.name
                else:
                    top = alias.name.split(".")[0]
                    modules[top] = top
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            prefix = "" if node.module == GNOME else f"{node.module}."
            for alias in node.names:
                modules[alias.asname or alias.name] = f"{prefix}{alias.name}"
    return modules


def _unaccepted(name: str) -> str | None:
    """The name, if Penfold may not use it outside penfold/system/: a module, or a name in one (os.environ).

    Only Python's own modules and the GNOME libraries are looked at: Penfold's and other libraries are left alone.
    """
    module, _dot, attribute = name.rpartition(".")
    if module in ACCEPTED_NAMES:
        return None if attribute in ACCEPTED_NAMES[module] else name
    if name in ACCEPTED_NAMES or name in PORTABLE_MODULES or name in GNOME_LIBRARIES:
        return None
    if name.split(".", maxsplit=1)[0] in sys.stdlib_module_names:
        return name
    return None


def _unaccepted_attribute(module: str, attribute: str) -> str | None:
    """The name, if module.attribute is one Penfold may not use outside penfold/system/; module, as imported.

    Only the modules with names accepted one by one are looked at: os.environ, and also os.path.sep (from os.path) or
    path.sep (with "from os import path"): os.path is not accepted.
    """
    top, *inside = module.split(".")
    if top not in ACCEPTED_NAMES:
        return None
    first = inside[0] if inside else attribute
    return None if first in ACCEPTED_NAMES[top] else f"{top}.{first}"


def _imported_from(module: str, names: list[str]) -> Iterator[str]:
    """What depends on the system in "from module import names": the module itself, or some of the names."""
    if module == GNOME:
        yield from (f"{GNOME}.{name}" for name in names if name not in GNOME_LIBRARIES)
    elif module in ACCEPTED_NAMES:
        yield from (used for name in names if (used := _unaccepted(f"{module}.{name}")))
    elif used := _unaccepted(module):
        yield used


def _path_in_pieces(node: ast.AST) -> str | None:
    """The path a node writes in pieces from the root ("/" or os.sep), if it writes one.

    As in Path("/", "usr"), Path("/") / "usr", Path("/").joinpath("usr") or "/" + "usr". The pieces in a tuple or a
    list, ("run", "user"), need no root: that is how they are compared with the parts of a path.
    """
    if isinstance(node, ast.Tuple | ast.List):
        pieces = _leading_texts(node.elts)
        return posixpath.join("/", *pieces) if len(pieces) > 1 else None
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "joinpath":
        pieces = _leading_texts(node.args)
        return posixpath.join("/", *pieces) if pieces and _is_root(node.func.value) else None
    if isinstance(node, ast.Call):
        pieces = _leading_texts(node.args)
        return posixpath.join(*pieces) if len(pieces) > 1 and pieces[0] == "/" else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div | ast.Add) and _is_root(node.left):
        pieces = _leading_texts([node.right])
        return posixpath.join("/", *pieces) if pieces else None
    return None


def _is_root(node: ast.expr) -> bool:
    """Whether a node is the root folder alone: "/", os.sep, Path("/") or Path(os.sep)."""
    arguments = node.args if isinstance(node, ast.Call) else [node]
    return len(arguments) == 1 and _leading_texts(arguments) == ["/"]


def _leading_texts(nodes: list[ast.expr]) -> list[str]:
    """The texts written as they are at the start of nodes, up to the first that is not one; os.sep counts as "/"."""
    texts = []
    for node in nodes:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            texts.append(node.value)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os":
            if node.attr != "sep":
                break
            texts.append("/")
        else:
            break
    return texts


def _is_system_path(text: str) -> bool:
    linux = any(text == path or text.startswith(f"{path}/") for path in SYSTEM_PATHS)
    return linux or WINDOWS_PATH.match(text) is not None


def windows_uses(source: str) -> Iterator[str]:
    """Yield what a Python source uses that only Windows has: a module, a name in one, a GNOME library or a path."""
    tree = ast.parse(source)
    modules = _modules_by_name(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and WINDOWS_PATH.match(node.value):
            yield repr(node.value)
        elif isinstance(node, ast.Import):
            yield from filter(_only_on_windows, (alias.name for alias in node.names))
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield from filter(_only_on_windows, (f"{node.module}.{alias.name}" for alias in node.names))
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in modules:
            yield from filter(_only_on_windows, [f"{modules[node.value.id]}.{node.attr}"])


def _only_on_windows(name: str) -> bool:
    """Whether a module, or a name in one ("os.startfile", "gi.repository.GdkWin32"), only exists on Windows."""
    module, _dot, attribute = name.rpartition(".")
    if module == GNOME:
        return attribute in WINDOWS_LIBRARIES
    return name in WINDOWS_MODULES or module in WINDOWS_MODULES or attribute in WINDOWS_NAMES.get(module, frozenset())


def test_no_file_outside_the_system_layer_depends_on_the_system() -> None:
    uses = [
        f"{source_file.relative_to(PACKAGE_DIRECTORY)} uses {used}"
        for source_file in sorted(PACKAGE_DIRECTORY.rglob("*.py"))
        if not source_file.is_relative_to(SYSTEM_DIRECTORY) or source_file.is_relative_to(SHARED_DIRECTORY)
        for used in system_uses(source_file.read_text(encoding="utf-8"))
    ]
    assert not uses, (
        "Only penfold/system/ may use what depends on the system; what does the same on every system is added to the "
        "lists of tests/test_system_use.py:\n" + "\n".join(uses)
    )


def test_only_windows_own_code_uses_what_only_windows_has() -> None:
    uses = [
        f"{source_file.relative_to(PACKAGE_DIRECTORY)} uses {used}"
        for source_file in sorted(PACKAGE_DIRECTORY.rglob("*.py"))
        if not source_file.is_relative_to(WINDOWS_DIRECTORY)
        for used in windows_uses(source_file.read_text(encoding="utf-8"))
    ]
    assert not uses, "Only penfold/system/windows/ may use what only Windows has:\n" + "\n".join(uses)


@pytest.mark.parametrize(
    "source",
    [
        'FLATPAK_INFO = Path("/.flatpak-info")',
        'Path("/usr/share/iso-codes/json/iso_639-3.json")',
        'Path("/run") / "user"',
        'folder = "/tmp/penfold"',
        'parts[1:4] == ("run", "flatpak", "doc")',
        'Path("/") / "usr" / "share"',
        'Path("/", "usr", "share")',
        "import locale\nlocale.bindtextdomain(domain, folder)",
        "import locale",
        "from locale import nl_langinfo",
        "import locale as region\nregion.nl_langinfo(region.D_FMT)",
        "import shutil\nshutil.which(name)",
        "from shutil import which",
        "import shutil as files\nfiles.which(name)",
        'import sys\nif sys.platform == "win32": pass',
        'import os\nif os.name == "nt": pass',
        "import os\nos.uname()",
        "import platform",
        "from platform import system",
        "import winreg",
        "import msvcrt",
        'import ctypes\nctypes.CDLL("libintl.so.8")',
        "from ctypes import windll",
        'Path("/app/share/locale")',
        'Path("/etc/os-release")',
        'open("/proc/self/mountinfo")',
        'Path("/var/lib/flatpak")',
        'Path("/home") / user',
        'Path("/opt/penfold")',
        'import os\nPath(os.sep) / "usr"',
        'import os\nos.path.join(os.sep, "usr", "share")',
        'Path("/").joinpath("usr", "share")',
        '"/" + "usr/share"',
        'import os\nos.sep + "tmp"',
        "import os\nos.getuid()",
        'import os\nos.environ["XDG_RUNTIME_DIR"]',
        'import os\nos.environ.get("FLATPAK_ID")',
        'import os\nos.getenv("APPDATA")',
        "from os import environ",
        'from gi.repository import GLib\nGLib.getenv("XDG_DATA_DIRS")',
        # Written as the fourth review found it unseen (revisiones/261219-4, H-3).
        'import os\nPath(os.path.sep) / "usr"',
        'import os\nos.path.join(os.path.sep, "usr")',
        "from os import sep",
        "from os import path\npath.sep",
        "import os.path\nos.path.sep",
        "import os.path as paths\npaths.sep",
        'import os\nos.path.expandvars("$HOME")',
        'from gi.repository import GLib\nGLib.find_program_in_path("tesseract")',
        "import os\nos.startfile(path)",
        "import subprocess\nsubprocess.run(arguments, creationflags=subprocess.CREATE_NO_WINDOW)",
        "import subprocess\nsubprocess.STARTUPINFO()",
        "import subprocess\nsubprocess.Popen(arguments, stdout=subprocess.PIPE)",
        "from subprocess import run",
        'import ctypes\nctypes.WinDLL("shell32")',
        "import sys\nsys.getwindowsversion()",
        "import os\nos.add_dll_directory(folder)",
        'Path("C:/Program Files/Tesseract-OCR")',
        'Path("C:\\\\Program Files")',
        'Path("\\\\\\\\server\\\\share")',
        "import fcntl",
        "import pwd",
        "import signal\nsignal.signal(signal.SIGHUP, handler)",
        "from gi.repository import GLib\nGLib.unix_signal_add(GLib.PRIORITY_DEFAULT, 1, quit)",
        "from gi.repository import GLibUnix",
        "from gi.repository import GdkX11",
        'Path("/dev/null")',
        'Path("/sys/class")',
        'Path("/bin/sh")',
        'Path("/lib/x86_64-linux-gnu")',
        'Path("/mnt/data")',
        'Path("/media/usb")',
        # Other ways around the lists.
        'import os\ngetattr(os, "startfile")(path)',
        "import os\nopener = os\nopener.startfile(path)",
        '__import__("os").startfile(path)',
        'import importlib\nimportlib.import_module("os")',
        'import sys\nsys.modules["os"]',
        "from gi.repository import Gio\nGio.Subprocess.new(arguments, Gio.SubprocessFlags.NONE)",
        "from gi.repository import Gio\nGio.AppInfo.launch_default_for_uri(uri, None)",
    ],
)
def test_finds_what_depends_on_the_system(source: str) -> None:
    assert list(system_uses(source))


@pytest.mark.parametrize(
    "source",
    [
        '"""The Flatpak describes its permissions in /.flatpak-info."""',
        'pdf.Root["/Annots"]',
        'resource_path = "/io/github/ibanurq/Penfold/ui/window.ui"',
        'Path("/usr-guide.pdf")',
        'Path("/") / name',
        '"/".join(parts)',
        'filesystem.rstrip("/")',
        '("usr-guide", "run-on")',
        "import tempfile",
        "import tempfile\ntempfile.mkdtemp(prefix=PREFIX)",
        "import gettext\ngettext.bindtextdomain(domain, folder)",
        "import shutil\nshutil.rmtree(folder)",
        "from gi.repository import GLib\nPath(GLib.get_user_data_dir())",
        "from penfold.system.programs import find_program",
        'Path("/application.pdf")',
        'Path(folder).joinpath("usr", "share")',
        '"/" + name',
        "import os\nos.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)",
        "from subprocess import CompletedProcess",
        "import sys\nPenfoldApplication().run(sys.argv)",
        "from collections.abc import Callable",
        "from gi.repository import Adw, Gio, GLib, Gtk\nGLib.idle_add(show)",
        "import pikepdf\npikepdf.open(path)",
        "from penfold.document.saving import save",
        "from . import saving",
        'label = "C: the third column"',
        "path = Path(name)",
    ],
)
def test_leaves_alone_what_does_not_depend_on_the_system(source: str) -> None:
    assert not list(system_uses(source))


@pytest.mark.parametrize(
    "source",
    [
        "import winreg",
        "import winreg as registry\nregistry.OpenKey(registry.HKEY_CURRENT_USER, key)",
        "from winreg import HKEY_CURRENT_USER",
        "import msvcrt",
        "import ctypes\nctypes.windll.shell32",
        "from ctypes import windll",
        'import ctypes\nctypes.WinDLL("kernel32")',
        "from ctypes import wintypes",
        "import ctypes.wintypes",
        "import os\nos.startfile(path)",
        "import os as system\nsystem.startfile(path)",
        "import subprocess\nsubprocess.run(arguments, creationflags=subprocess.CREATE_NO_WINDOW)",
        "from subprocess import STARTUPINFO",
        'import ssl\nssl.enum_certificates("MY")',
        "import sys\nsys.getwindowsversion()",
        "from gi.repository import GdkWin32",
        'Path("C:/Users")',
        'Path("\\\\\\\\server\\\\share")',
    ],
)
def test_finds_what_only_windows_has(source: str) -> None:
    assert list(windows_uses(source))


@pytest.mark.parametrize(
    "source",
    [
        "import ctypes",
        "import os\nos.open(path, flags)",
        "import subprocess\nsubprocess.run(arguments)",
        'import sys\nif sys.platform == "win32": pass',
        "import ssl\nssl.create_default_context()",
        "from gi.repository import Gtk",
        "from penfold.system.windows.opening import open_with_system",
        "windll = None",
        'label = "C: the third column"',
    ],
)
def test_leaves_alone_what_every_system_has(source: str) -> None:
    assert not list(windows_uses(source))
