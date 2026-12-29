"""How Windows treats a connection that is cut while a thread waits to receive from it."""

import sys

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"

# Whether shutting a socket is enough to wake up the thread that waits to receive from it: here, only closing it does.
SHUTTING_WAKES: bool = False
