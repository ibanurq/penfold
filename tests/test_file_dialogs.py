"""The files each file chooser shows."""

import pytest
from gi.repository import Gio, Gtk

from penfold.ui.file_dialogs import image_file_dialog, pdf_file_dialog, pdf_or_image_file_dialog

IMAGES = ["photo.jpg", "photo.JPEG", "photo.jfif", "a.png", "a.webp", "a.gif", "a.bmp", "scan.tif", "scan.tiff"]


def shown(dialog: Gtk.FileDialog, names: list[str]) -> list[str]:
    """The files that a file chooser shows, of some with these names."""
    file_filter = dialog.get_default_filter()
    assert file_filter is not None
    matching = []
    for name in names:
        info = Gio.FileInfo()
        info.set_display_name(name)
        info.set_content_type(Gio.content_type_guess(name, None)[0])
        if file_filter.match(info):
            matching.append(name)
    return matching


@pytest.mark.parametrize(
    ("dialog", "names"),
    [
        (pdf_file_dialog("Open"), ["report.pdf", "REPORT.PDF"]),
        (image_file_dialog(), IMAGES),
        (pdf_or_image_file_dialog("Add"), ["report.pdf", "REPORT.PDF", *IMAGES]),
    ],
)
def test_every_ending_of_the_files_that_can_be_read_is_shown(dialog: Gtk.FileDialog, names: list[str]) -> None:
    others = ["notes.txt", "photo.heic", "program.exe"]
    assert shown(dialog, ["report.pdf", "REPORT.PDF", *IMAGES, *others]) == names
