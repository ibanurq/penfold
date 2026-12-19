"""Only penfold/system/ uses what depends on the system Penfold runs on: no other file of Penfold does.

It looks at each file's tree for what is known to differ from one system to another: the Flatpak's description of
itself and Linux's own folders, the C library's translations and the region's formats, finding a program, asking which
system it is, and what only Windows has. What is not in its lists it cannot see: what is found to differ is added.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

PACKAGE_DIRECTORY = Path(__file__).parent.parent / "penfold"
SYSTEM_DIRECTORY = PACKAGE_DIRECTORY / "system"

# The paths that only some systems have, written as they are or as the start of a longer one.
SYSTEM_PATHS = ("/.flatpak-info", "/usr", "/run", "/tmp")
# What a module only has on some systems, or what tells the systems apart.
SYSTEM_NAMES = {
    "locale.bindtextdomain",
    "locale.textdomain",
    "locale.nl_langinfo",
    "shutil.which",
    "sys.platform",
    "os.name",
    "ctypes.windll",
}
# The modules that tell the systems apart, or that only Windows has.
SYSTEM_MODULES = ("platform", "winreg", "msvcrt")


def system_uses(source: str) -> Iterator[str]:
    """Yield what a Python source uses that depends on the system."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if _is_system_path(node.value):
                yield repr(node.value)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if f"{node.value.id}.{node.attr}" in SYSTEM_NAMES:
                yield f"{node.value.id}.{node.attr}"
        elif isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names if _is_system_module(alias.name))
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield from _imported_from(node.module, [alias.name for alias in node.names])


def _is_system_path(text: str) -> bool:
    return any(text == path or text.startswith(f"{path}/") for path in SYSTEM_PATHS)


def _is_system_module(module: str) -> bool:
    return any(module == used or module.startswith(f"{used}.") for used in SYSTEM_MODULES)


def _imported_from(module: str, names: list[str]) -> Iterator[str]:
    """What depends on the system in "from module import names": the module itself, or some of the names."""
    if _is_system_module(module):
        yield module
    else:
        yield from (f"{module}.{name}" for name in names if f"{module}.{name}" in SYSTEM_NAMES)


def test_no_file_outside_the_system_layer_depends_on_the_system() -> None:
    uses = [
        f"{source_file.relative_to(PACKAGE_DIRECTORY)} uses {used}"
        for source_file in sorted(PACKAGE_DIRECTORY.rglob("*.py"))
        if not source_file.is_relative_to(SYSTEM_DIRECTORY)
        for used in system_uses(source_file.read_text(encoding="utf-8"))
    ]
    assert not uses, "Only penfold/system/ may use what depends on the system:\n" + "\n".join(uses)


@pytest.mark.parametrize(
    "source",
    [
        'FLATPAK_INFO = Path("/.flatpak-info")',
        'Path("/usr/share/iso-codes/json/iso_639-3.json")',
        'Path("/run") / "user"',
        'folder = "/tmp/penfold"',
        "locale.bindtextdomain(domain, folder)",
        "locale.textdomain(domain)",
        "locale.nl_langinfo(locale.D_FMT)",
        "from locale import nl_langinfo",
        "shutil.which(name)",
        "from shutil import which",
        'if sys.platform == "win32": pass',
        'if os.name == "nt": pass',
        "import platform",
        "from platform import system",
        "import winreg",
        "import msvcrt",
        "ctypes.windll.shell32",
        "from ctypes import windll",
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
        "import tempfile",
        "tempfile.mkdtemp(prefix=PREFIX)",
        "locale.setlocale(locale.LC_ALL, '')",
        "gettext.bindtextdomain(domain, folder)",
        "shutil.rmtree(folder)",
        "Path(GLib.get_user_data_dir())",
        "from penfold.system.programs import find_program",
    ],
)
def test_leaves_alone_what_does_not_depend_on_the_system(source: str) -> None:
    assert not list(system_uses(source))
