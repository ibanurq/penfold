"""How Linux treats a connection that is cut while a thread waits to receive from it."""

import sys

# Only for Linux, where penfold/system/ picks it: checking the types for Windows (mypy --platform win32) skips
# the rest of this file.
assert sys.platform != "win32"

# Whether shutting a socket is enough to wake up the thread that waits to receive from it.
SHUTTING_WAKES: bool = True
