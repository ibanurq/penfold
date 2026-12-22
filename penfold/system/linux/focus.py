"""Handing over the focus, from a Penfold started while another one runs to that one, on Linux: GTK does it."""

import sys

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"


def hand_over_focus() -> None:
    """Nothing to do: GTK hands over the permission the desktop gives to whatever it starts, along with the files."""
