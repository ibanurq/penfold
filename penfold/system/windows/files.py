"""Putting a file just written in the place of another, as saving does, on Windows."""

import ctypes
import sys
import time
from ctypes import wintypes
from pathlib import Path

from penfold.errors import FileInUseError

# Only for Windows, where penfold/system/ picks it: checking the types for Linux skips the rest of this file.
assert sys.platform == "win32"

# How many times a file is tried to be put in place, and how long to wait between them, in seconds: about 3 seconds in
# all, as an antivirus may hold a file just written, or the File Explorer the file it shows a preview of.
ATTEMPTS = 10
WAIT = 0.3
# CreateFileW: asking to delete a file, sharing it with whatever else has it open, if it already exists.
DELETE = 0x00010000
FILE_SHARE_ALL = 0x1 | 0x2 | 0x4  # Reading, writing and deleting.
OPEN_EXISTING = 3
# What GetLastError says when another program has the file open and does not share it as asked.
ERROR_SHARING_VIOLATION = 32
INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.argtypes = (
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.LPVOID,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HANDLE,
)
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
kernel32.CloseHandle.restype = wintypes.BOOL


def replace_file(new: Path, target: Path) -> None:
    """Put a new file in the place of another; the target may not exist.

    Windows does not let it be replaced while another program has it open (unless that program allows it), and some
    hold a file only for a moment: it is tried again for a while.

    Raises:
        FileInUseError: another program still has the target open.
        OSError: it cannot be put there for another reason; the new file is left as it is.
    """
    for _attempt in range(ATTEMPTS - 1):
        try:
            new.replace(target)
        except PermissionError:
            time.sleep(WAIT)
        else:
            return
    try:
        new.replace(target)
    except PermissionError as error:
        if in_use(target):
            raise FileInUseError(str(target)) from error
        raise


def in_use(path: Path) -> bool:
    """Whether another program has a file open, and does not let it be deleted or replaced meanwhile."""
    handle = kernel32.CreateFileW(str(path), DELETE, FILE_SHARE_ALL, None, OPEN_EXISTING, 0, None)
    if handle == INVALID_HANDLE_VALUE:
        return ctypes.get_last_error() == ERROR_SHARING_VIOLATION
    kernel32.CloseHandle(handle)
    return False
