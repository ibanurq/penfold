"""What Penfold tells of Windows to whoever looks into a problem: its version, its edition and its build."""

import re
import sys

from penfold.system.windows import diagnostics

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"


def test_the_name_of_the_system_has_its_version_and_its_build() -> None:
    name = diagnostics.system_name()
    build = sys.getwindowsversion().build
    # "Windows 11 Professional (10.0.26100)"; on a server (that of the tests), "Windows 2025Server …".
    assert re.fullmatch(rf"Windows \S+ .*\(10\.0\.{build}\)", name), name


def test_run_from_its_code_it_is_in_no_package() -> None:
    assert diagnostics.package_name() is None
