r"""PDFs in network folders on Windows (\\server\share): opened, saved over and saved in one, as any other."""

import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf

from tests.gtk_helpers import wait_until
from tests.sample_pdfs import make_pdf
from tests.test_document_window import window
from tests.test_page_editing import select
from tests.test_sidebar import open_and_wait

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

# Only for Windows (tests/conftest.py leaves this folder out on Linux): checking the types for Linux skips the rest of
# this file.
assert sys.platform == "win32"

__all__ = ["window"]


def through_the_network(folder: Path) -> Path:
    r"""A folder of this computer, reached through the network as from another (\\localhost\C$\...).

    Windows shares each of its drives with its administrators, as the user of the tests is.
    """
    return Path(f"\\\\localhost\\{folder.drive[0]}$\\") / folder.relative_to(folder.anchor)


def saved(window: "PenfoldWindow", target: Path | None = None) -> bool:
    """Save the window's document, over its file or in the target, and tell whether it was saved."""
    document = window.document
    assert document is not None
    done: list[bool] = []
    window.document_saving._write(document.save_plan(target), done.append)
    wait_until(lambda: bool(done), timeout=30)
    return done[0]


def test_a_pdf_in_a_network_folder_is_opened_and_saved_over(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.ui.window import window_showing

    shared = through_the_network(tmp_path)
    assert shared.is_dir()
    invoice = shared / "invoice.pdf"
    make_pdf(tmp_path / "invoice.pdf", page_count=3)
    open_and_wait(window, invoice)
    assert window_showing(window.get_application(), invoice) is window
    select(window, 0)
    window.activate_action("win.rotate-pages-right", None)
    assert saved(window)
    with pikepdf.open(tmp_path / "invoice.pdf") as written:
        assert written.pages[0].obj.Rotate == 90
    assert [path.name for path in tmp_path.iterdir()] == ["invoice.pdf"]  # Nothing written aside is left.


def test_a_pdf_is_saved_as_a_new_file_in_a_network_folder(window: "PenfoldWindow", tmp_path: Path) -> None:
    open_and_wait(window, make_pdf(tmp_path / "invoice.pdf", page_count=3))
    shared = through_the_network(tmp_path) / "copy.pdf"
    assert saved(window, shared)
    with pikepdf.open(tmp_path / "copy.pdf") as written:
        assert len(written.pages) == 3
    assert window.document is not None
    assert window.document.path == shared
