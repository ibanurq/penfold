"""The layers only depend on each other in one direction.

The system layer, which every other one may use, uses nothing of Penfold but errors and config: a list of what it may
use, so that a new folder is not allowed to it without anyone deciding so. Inside it, each system's own code
(penfold/system/linux/, penfold/system/windows/) uses nothing of the other's, nor what picks between them, but what
they share (penfold/system/shared/), which uses neither. What a layer may not import, it may not reach through the
modules of Penfold it imports either: the system layer uses GTK, for example.
"""

import ast
import functools
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

PACKAGE_DIRECTORY = Path(__file__).parent.parent / "penfold"

FORBIDDEN_IMPORTS = {
    "document": ("gi", "cairo", "penfold.rendering", "penfold.signing", "penfold.ui", "penfold.application"),
    "rendering": ("penfold.ui", "penfold.application", "penfold.recognition", "penfold.signing"),
    "recognition": ("penfold.ui", "penfold.application", "penfold.network", "penfold.signing"),
    "signing": (
        "gi",
        "cairo",
        "penfold.network",
        "penfold.recognition",
        "penfold.rendering",
        "penfold.ui",
        "penfold.application",
    ),
    "network": (
        "penfold.document",
        "penfold.rendering",
        "penfold.recognition",
        "penfold.signing",
        "penfold.ui",
        "penfold.application",
    ),
}
# The layers that may only use some of Penfold, and what; each system's own code, as a layer of its own.
ALLOWED_IMPORTS = {
    "system": ("penfold.system", "penfold.errors", "penfold.config"),
    "system/linux": ("penfold.system.linux", "penfold.system.shared", "penfold.errors", "penfold.config"),
    "system/windows": ("penfold.system.windows", "penfold.system.shared", "penfold.errors", "penfold.config"),
    "system/shared": ("penfold.system.shared", "penfold.errors", "penfold.config"),
}


def imported_modules(source_file: Path) -> Iterator[str]:
    """Yield the absolute name of everything a Python file imports: "from penfold import ui" gives penfold.ui.

    What comes from a module (a submodule, or a name in it) is within it: penfold.ui.window.PenfoldWindow.
    """
    tree = ast.parse(source_file.read_text(encoding="utf-8"), filename=str(source_file))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            yield from (f"{node.module}.{alias.name}" for alias in node.names)


def module_files(module: str) -> Iterator[Path]:
    """Yield the files of Penfold that importing a module of it runs: those of its packages, then its own."""
    parts = module.split(".")
    for end in range(1, len(parts) + 1):
        path = PACKAGE_DIRECTORY.parent.joinpath(*parts[:end])
        yield from (file for file in (path / "__init__.py", path.with_suffix(".py")) if file.is_file())


@functools.cache
def imports_of(source_file: Path) -> tuple[str, ...]:
    """What a file of Penfold imports, read once: every file of a layer reaches many of the same ones."""
    return tuple(imported_modules(source_file))


def used_modules(source_file: Path) -> Iterator[tuple[str, Path]]:
    """Yield everything a Python file uses, each with the file that imports it.

    That is what it imports and, as far as it goes, what the modules of Penfold it imports import.
    """
    seen = {source_file}
    pending = [source_file]
    while pending:
        importer = pending.pop()
        for module in imports_of(importer):
            yield module, importer
            if is_within(module, "penfold"):
                found = [file for file in module_files(module) if file not in seen]
                seen.update(found)
                pending.extend(found)


def is_within(module: str, package: str) -> bool:
    """Tell whether a module is a package or one of its submodules."""
    return module == package or module.startswith(f"{package}.")


def may_use(layer: str, module: str) -> bool:
    """Whether a layer with a list of what it may use of Penfold may import a module: outside Penfold, always."""
    return not is_within(module, "penfold") or any(is_within(module, allowed) for allowed in ALLOWED_IMPORTS[layer])


def is_forbidden(layer: str, module: str) -> bool:
    """Whether the rule of a layer forbids it a module."""
    return any(is_within(module, forbidden) for forbidden in FORBIDDEN_IMPORTS[layer])


def layer_violations(root: Path, layer: str, wrong: Callable[[str], bool]) -> list[str]:
    """What the files of a layer (the folder of that name in root) use that is wrong for it (see used_modules).

    The paths, with "/" on every system.
    """
    return [
        f"{source_file.relative_to(root).as_posix()} imports {module}"
        + ("" if importer == source_file else f" (through {importer.relative_to(PACKAGE_DIRECTORY).as_posix()})")
        for source_file in sorted((root / layer).rglob("*.py"))
        for module, importer in used_modules(source_file)
        if wrong(module)
    ]


@pytest.mark.parametrize("layer", sorted(FORBIDDEN_IMPORTS))
def test_layer_does_not_import_upper_layers(layer: str) -> None:
    violations = layer_violations(PACKAGE_DIRECTORY, layer, lambda module: is_forbidden(layer, module))
    assert not violations, "\n".join(violations)


@pytest.mark.parametrize("layer", sorted(ALLOWED_IMPORTS))
def test_layer_only_uses_what_it_may_of_penfold(layer: str) -> None:
    violations = layer_violations(PACKAGE_DIRECTORY, layer, lambda module: not may_use(layer, module))
    assert not violations, "\n".join(violations)


def test_the_process_that_signs_only_needs_python_and_penfold() -> None:
    """It is run without the packages installed (penfold/system/shared/own_modules.py)."""
    used = {module for module, _importer in used_modules(PACKAGE_DIRECTORY / "signing" / "worker.py")}
    others = {
        module
        for module in used
        if not is_within(module, "penfold") and module.partition(".")[0] not in sys.stdlib_module_names
    }
    assert "penfold.signing.cms.CmsSignature" in used
    assert not others


def test_what_a_layer_may_not_import_is_seen_through_other_modules_of_penfold(tmp_path: Path) -> None:
    """Not through the system layer either, which every layer may use: what penfold/system/opening.py picks uses GTK."""
    (tmp_path / "document").mkdir()
    source = "from penfold.system.opening import open_with_system\n"
    (tmp_path / "document" / "module.py").write_text(source, encoding="utf-8")
    violations = layer_violations(tmp_path, "document", lambda module: is_forbidden("document", module))
    expected = [
        *(f"imports gi.repository.{name} (through system/linux/opening.py)" for name in ("Gio", "GLib", "Gtk")),
        "imports gi.repository.Gtk (through system/windows/opening.py)",
    ]
    assert sorted(violations) == sorted(f"document/module.py {violation}" for violation in expected)


@pytest.mark.parametrize(
    ("source", "imported"),
    [
        ("import penfold.ui.window", ["penfold.ui.window"]),
        ("from penfold import ui, config", ["penfold.ui", "penfold.config"]),
        ("from penfold.ui.window import PenfoldWindow", ["penfold.ui.window.PenfoldWindow"]),
        ("from gi.repository import Gtk", ["gi.repository.Gtk"]),
    ],
)
def test_every_way_of_importing_is_seen(tmp_path: Path, source: str, imported: list[str]) -> None:
    source_file = tmp_path / "module.py"
    source_file.write_text(source, encoding="utf-8")
    assert list(imported_modules(source_file)) == imported


@pytest.mark.parametrize(
    ("module", "allowed"),
    [
        ("penfold.config", True),
        ("penfold.errors.PenfoldError", True),
        ("penfold.system.linux.flatpak.in_flatpak", True),
        ("gi.repository.Gio", True),
        ("penfold.ui", False),
        ("penfold.document.document.OpenDocument", False),
        ("penfold.signing.certificates", False),
        ("penfold", False),
    ],
)
def test_the_system_layer_may_only_use_errors_and_config(module: str, allowed: bool) -> None:
    assert may_use("system", module) is allowed


@pytest.mark.parametrize(
    ("layer", "module", "allowed"),
    [
        ("system/linux", "penfold.system.linux.flatpak.in_flatpak", True),
        ("system/linux", "penfold.errors.PenfoldError", True),
        ("system/linux", "penfold.system.windows.opening", False),
        ("system/linux", "penfold.system.opening.open_with_system", False),  # what picks, which reaches Windows'
        ("system/linux", "penfold.system", False),
        ("system/linux", "penfold.system.shared.copies", True),
        ("system/windows", "penfold.system.windows.opening", True),
        ("system/windows", "penfold.config", True),
        ("system/windows", "penfold.system.linux.flatpak", False),
        ("system/windows", "penfold.system.sandbox", False),
        ("system/windows", "penfold.ui", False),
        ("system/windows", "penfold.system.shared.copies.folder_for_opening", True),
        ("system/shared", "penfold.system.shared.copies", True),
        ("system/shared", "penfold.system.linux.flatpak", False),
        ("system/shared", "penfold.system.windows", False),
        ("system/shared", "penfold.system.opening", False),
    ],
)
def test_each_system_uses_nothing_of_the_other(layer: str, module: str, allowed: bool) -> None:
    assert may_use(layer, module) is allowed


def test_relative_imports_are_not_used() -> None:
    relative_imports = [
        str(source_file.relative_to(PACKAGE_DIRECTORY))
        for source_file in sorted(PACKAGE_DIRECTORY.rglob("*.py"))
        for node in ast.walk(ast.parse(source_file.read_text(encoding="utf-8")))
        if isinstance(node, ast.ImportFrom) and node.level > 0
    ]
    assert not relative_imports, "Use absolute imports so the layer rule can be checked: " + ", ".join(relative_imports)
