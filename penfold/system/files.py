"""Putting a file just written in the place of another, as saving does, and reading the one that was there.

On Linux, in one step, always; on Windows, not while another program has the file open: it is tried again a while.
"""

import sys

if sys.platform == "win32":
    from penfold.system.windows.files import open_to_read, replace_file
else:
    from penfold.system.linux.files import open_to_read, replace_file

__all__ = ["open_to_read", "replace_file"]
