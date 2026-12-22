"""What Penfold tells of Windows to whoever looks into a problem."""

import platform
import sys

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"


def system_name() -> str:
    """Its version, its edition and its build: "Windows 11 Professional (10.0.26100)"."""
    release, version, _service_pack, _processors = platform.win32_ver()
    name = " ".join(filter(None, ("Windows", release, platform.win32_edition())))
    return f"{name} ({version})" if version else name


def package_name() -> str | None:
    """None: run from its code, with MSYS2's libraries."""
    return None
