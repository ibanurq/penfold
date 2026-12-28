"""How Python is asked to run a module of Penfold on its own, with only Python's own modules and Penfold's."""

from pathlib import Path

# What Python runs: the module (its second argument), found in the folder of Penfold's code (the first).
RUN_MODULE = "import importlib, sys; sys.path.insert(0, sys.argv[1]); importlib.import_module(sys.argv[2]).main()"


def python_arguments(code: Path, module: str) -> list[str]:
    """The arguments with which Python runs the main() of a module of Penfold, whose code is in a folder.

    Isolated (-I) and without the other packages installed (-S): no variable or file of the user, nor any package,
    changes what it runs.
    """
    return ["-I", "-S", "-c", RUN_MODULE, str(code), module]
