#!/usr/bin/env python3
"""Try Penfold's installer on Windows as anyone would use it, with a picture of the screen at each step.

It installs Penfold, opens two documents with it, installs it again, open and closed, and uninstalls it:

    python build-aux/windows/try-installer.py INSTALLER PICTURES

For GitHub Actions: it is done for the user who runs it, so it stops if that user already has Penfold.
"""

import ctypes
import os
import subprocess
import sys
import time
import winreg
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

import cairo
from PIL import ImageGrab

LOCAL_DATA = Path(os.environ["LOCALAPPDATA"]).resolve()
INSTALLED = LOCAL_DATA / "Programs" / "Penfold"
PROGRAM = INSTALLED / "app" / "Penfold.exe"
LOG = LOCAL_DATA / "penfold" / "logs" / "penfold.log"
SHORTCUT = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Penfold.lnk"
EXTENSION_KEY = r"Software\Classes\.pdf"
COMMAND_KEY = r"Software\Classes\Penfold.PDF\shell\open\command"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Penfold"
# What the installer writes in the registry, for the user: each key, with the name of the value.
REGISTERED = (
    (COMMAND_KEY, ""),
    (r"Software\Classes\Penfold.PDF\DefaultIcon", ""),
    (r"Software\Classes\.pdf\OpenWithProgids", "Penfold.PDF"),
    (r"Software\RegisteredApplications", "Penfold"),
    (r"Software\Penfold\Capabilities\FileAssociations", ".pdf"),
    (UNINSTALL_KEY, "UninstallString"),
)
# How the installer ends when Penfold is open and nobody can be asked to close it (installer.nsi).
STILL_OPEN = 2
# The variables a program started from Windows has: none of MSYS2's, whose programs would otherwise be at hand.
WINDOWS_VARIABLES = (
    "APPDATA",
    "COMSPEC",
    "HOMEDRIVE",
    "HOMEPATH",
    "LOCALAPPDATA",
    "NUMBER_OF_PROCESSORS",
    "PATHEXT",
    "PROCESSOR_ARCHITECTURE",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "SYSTEMDRIVE",
    "SYSTEMROOT",
    "USERNAME",
    "USERPROFILE",
    "WINDIR",
)
# How long to wait for a window, a program to end or files to go, in seconds, and for a window to be drawn whole.
PATIENCE = 90
DRAWN = 6
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
WM_CLOSE = 0x10
WM_COMMAND = 0x111
# The button of an installer that goes on ("Install", "Finish").
NEXT_BUTTON = 1

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
WindowCallback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = (WindowCallback, wintypes.LPARAM)
user32.GetDlgItem.argtypes = (wintypes.HWND, ctypes.c_int)
user32.GetDlgItem.restype = wintypes.HWND
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, wintypes.LPDWORD)
user32.IsWindowEnabled.argtypes = (wintypes.HWND,)
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
kernel32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, wintypes.LPDWORD)


def windows_environment() -> dict[str, str]:
    """The variables of a program started from Windows; the interface in Spanish, for the pictures."""
    environment = {name: os.environ[name] for name in WINDOWS_VARIABLES if name in os.environ}
    system = Path(os.environ["SYSTEMROOT"])
    temporary = str(LOCAL_DATA / "Temp")
    # MSYS2 sets MSYSTEM in the programs it starts if it is not there; empty, it is as if not set.
    return environment | {
        "PATH": f"{system / 'System32'};{system}",
        "TEMP": temporary,
        "TMP": temporary,
        "MSYSTEM": "",
        "LANGUAGE": "es",
    }


def program_of(window: int) -> Path | None:
    """The program a window is of; None if Windows does not say."""
    process_id = wintypes.DWORD()
    user32.GetWindowThreadProcessId(window, ctypes.byref(process_id))
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, process_id)
    if not process:
        return None
    try:
        name = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(name))
        said = kernel32.QueryFullProcessImageNameW(process, 0, name, ctypes.byref(size))
        return Path(name.value) if said else None
    finally:
        kernel32.CloseHandle(process)


def windows_of(program: Path) -> list[int]:
    """The windows a program shows on the screen."""
    found: list[int] = []

    @WindowCallback
    def look(window: int, _data: int) -> bool:
        if user32.IsWindowVisible(window) and program_of(window) == program:
            found.append(window)
        return True

    user32.EnumWindows(look, 0)
    return found


def installer_window(installer: Path) -> int | None:
    """The window of an installer, once it has its buttons (not the small one that shows it is being checked)."""
    return next((window for window in windows_of(installer) if user32.GetDlgItem(window, NEXT_BUTTON)), None)


def title_of(window: int) -> str:
    """The title of a window."""
    text = ctypes.create_unicode_buffer(500)
    user32.GetWindowTextW(window, text, len(text))
    return text.value


def wait_until(happened: Callable[[], object], what: str) -> None:
    """Wait for something to happen, looking twice a second; if it does not, say what was waited for and stop."""
    deadline = time.monotonic() + PATIENCE
    while not happened():
        assert time.monotonic() < deadline, f"Waited in vain: {what}"
        time.sleep(0.5)


def registered_value(key: str, name: str) -> str | None:
    """A value of the user's registry; None if it is not there."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened:
            return str(winreg.QueryValueEx(opened, name)[0])
    except FileNotFoundError:
        return None


class Trial:
    """The steps, with a picture of each in a folder."""

    def __init__(self, installer: Path, pictures: Path) -> None:
        """Try an installer."""
        self._installer = installer
        self._pictures = pictures
        self._taken = 0
        self._documents = [self._document(name) for name in ("Factura de Iñaki.pdf", "Second document.pdf")]

    def run(self) -> None:
        """Take every step; a picture of the screen also if one fails."""
        try:
            self._install()
            self._open_documents()
            self._install_over_it_with_its_window()
            self._uninstall()
        except BaseException:
            self._picture("failure")
            raise

    def _install(self) -> None:
        print("Installing, without a window")
        default = registered_value(EXTENSION_KEY, "")
        subprocess.run([self._installer, "/S"], env=windows_environment(), timeout=300, check=True)
        assert PROGRAM.is_file()
        assert not PROGRAM.with_name("penfold-check.exe").exists()
        assert SHORTCUT.is_file()
        for key, name in REGISTERED:
            value = registered_value(key, name)
            print(f"  {key} [{name}] = {value}")
            assert value is not None, key
        # The application that opens PDF documents is the user's choice.
        assert registered_value(EXTENSION_KEY, "") == default

    def _open_documents(self) -> None:
        print("Opening a document, and then another one with Penfold open")
        first = self._open(self._documents[0])
        wait_until(lambda: windows_of(PROGRAM), "the window of the first document")
        self._picture("document")
        second = self._open(self._documents[1])
        assert second.wait(PATIENCE) == 0  # It gives the document to the Penfold open, and ends.
        self._picture("second-document")
        assert first.poll() is None
        print("Installing again with Penfold open")
        again = subprocess.run([self._installer, "/S"], env=windows_environment(), timeout=300, check=False)
        assert again.returncode == STILL_OPEN
        assert PROGRAM.is_file()
        self._close_penfold()
        assert first.wait(PATIENCE) == 0

    def _open(self, document: Path) -> subprocess.Popen[bytes]:
        """Open a document as Windows does, with the command registered."""
        command = registered_value(COMMAND_KEY, "")
        assert command is not None
        return subprocess.Popen(command.replace("%1", str(document)), env=windows_environment(), cwd=document.parent)

    def _install_over_it_with_its_window(self) -> None:
        print("Installing again, with its window")
        installer = subprocess.Popen([self._installer], env=windows_environment())
        wait_until(lambda: installer_window(self._installer), "the window of the installer")
        window = installer_window(self._installer)
        self._picture("installer-welcome")
        user32.PostMessageW(window, WM_COMMAND, NEXT_BUTTON, 0)
        time.sleep(2)
        self._picture("installer-installing", drawn=0)
        # It cannot be pressed while it installs.
        wait_until(lambda: user32.IsWindowEnabled(user32.GetDlgItem(window, NEXT_BUTTON)), "the end of the installer")
        self._picture("installer-end")
        user32.PostMessageW(window, WM_COMMAND, NEXT_BUTTON, 0)
        assert installer.wait(PATIENCE) == 0
        wait_until(lambda: windows_of(PROGRAM), "the window of the Penfold opened by the installer")
        self._picture("opened-by-the-installer")
        self._close_penfold()

    def _uninstall(self) -> None:
        print("Uninstalling")
        command = registered_value(UNINSTALL_KEY, "QuietUninstallString")
        assert command is not None
        # It goes on in a copy of itself, and this one ends at once: Windows does not delete a program that runs.
        subprocess.run(command, env=windows_environment(), timeout=300, check=True)
        wait_until(lambda: registered_value(UNINSTALL_KEY, "DisplayName") is None, "the end of the uninstaller")
        assert not INSTALLED.exists(), sorted(INSTALLED.rglob("*"))
        assert not SHORTCUT.exists()
        left = [key for key, name in REGISTERED if registered_value(key, name) is not None]
        assert not left, left
        assert LOG.is_file()  # What the user had in Penfold stays.

    def _close_penfold(self) -> None:
        """Close its windows, as their button does, and read what it wrote in its log."""
        for window in windows_of(PROGRAM):
            print(f"  Closing {title_of(window)!r}")
            user32.PostMessageW(window, WM_CLOSE, 0, 0)
        wait_until(lambda: not windows_of(PROGRAM), "Penfold to close")
        log = LOG.read_text(encoding="utf-8")
        print(log)
        assert " ERROR " not in log
        assert " CRITICAL " not in log

    def _picture(self, name: str, drawn: float = DRAWN) -> None:
        """Save a picture of the screen, once its windows have had time to be drawn."""
        time.sleep(drawn)
        self._taken += 1
        ImageGrab.grab().save(self._pictures / f"{self._taken}-{name}.png")

    def _document(self, name: str) -> Path:
        """A PDF with its name written in it."""
        path = LOCAL_DATA / "Temp" / name
        with path.open("wb") as file, cairo.PDFSurface(file, 595, 842) as surface:
            context = cairo.Context(surface)
            context.set_font_size(30)
            context.move_to(60, 100)
            context.show_text(path.stem)
        return path


def main() -> None:
    """Try the installer given, and leave the pictures in the folder given."""
    if len(sys.argv) != 3:  # noqa: PLR2004 (the program, and what it is given)
        raise SystemExit(__doc__)
    if INSTALLED.exists():
        raise SystemExit(f"This user already has Penfold, in {INSTALLED}")
    installer, pictures = (Path(argument).resolve() for argument in sys.argv[1:])
    pictures.mkdir(parents=True, exist_ok=True)
    Trial(installer, pictures).run()


if __name__ == "__main__":
    main()
