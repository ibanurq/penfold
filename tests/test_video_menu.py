"""A video on a page in the window: its row in the side panel, its menu, and its double click."""

from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf

from penfold.document.annotations import Annotation, Kind
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import allowing, make_pdf_with_sound, make_pdf_with_video
from tests.test_attachments_view import FakeFileDialog, opened
from tests.test_file_attachment_menu import close_menu, menu_enabled
from tests.test_shape_drawing import widget_point
from tests.test_sidebar import open_and_wait, window

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["opened", "window"]
# The video of the sample, on its first page: from (100, 242) to (300, 342) unturned, from the top left corner.
INSIDE = (200.0, 292.0)
NEAR_ITS_CORNER = (105.0, 337.0)
OUTSIDE = (200.0, 400.0)


def the_video(window: "PenfoldWindow", kind: Kind = Kind.VIDEO) -> Annotation:
    assert window.document is not None
    (found,) = window.document.annotations
    assert found.kind is kind
    return found


def open_menu(window: "PenfoldWindow", kind: Kind = Kind.VIDEO) -> list[str]:
    """Show the menu of the video (or of the multimedia of another type there), and return its items."""
    window.document_view._ask_for_menu(*widget_point(window, 0, *INSIDE))
    process_pending_events()
    assert window.annotation_editing.annotation is the_video(window, kind)
    menu = window.annotation_editing.menu
    assert menu is not None
    model = menu.get_menu_model()
    assert model is not None
    section = model.get_item_link(0, "section")
    assert section is not None
    labels = [section.get_item_attribute_value(item, "label", None) for item in range(section.get_n_items())]
    return [label.get_string() for label in labels if label is not None]


def test_the_panel_lists_it_as_a_video_with_its_file_name(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.ui.sidebar import sidebar

    open_and_wait(window, make_pdf_with_video(tmp_path / "video.pdf"))
    window.sidebar.show_view(sidebar.ANNOTATIONS)
    view = window.annotations_view
    wait_until(lambda: len(view.bound_rows()) == 1)
    (row,) = view.bound_rows()
    assert row.icon.get_icon_name() == "camera-video-symbolic"
    assert row.annotation is not None
    assert view._kind_names[row.annotation.kind] == "Video"  # What screen readers say of its type.
    wait_until(lambda: row.body.get_text() == "clip.mp4\nThe experiment")


def test_its_menu_opens_downloads_locks_and_deletes_it(
    window: "PenfoldWindow", tmp_path: Path, opened: list[Path]
) -> None:
    open_and_wait(window, make_pdf_with_video(tmp_path / "video.pdf"))
    assert open_menu(window) == ["_Open", "_Download…", "_Lock", "_Delete"]  # No colours, no Rename….
    enabled = menu_enabled(window)
    assert not enabled["annotation-menu-color"]
    assert not enabled["rename-annotation-file"]
    assert all(enabled[name] for name in ("open-annotation-file", "download-annotation-file", "lock-annotation"))
    assert enabled["delete-annotation"]
    window.activate_action("win.open-annotation-file", None)
    assert [path.name for path in opened] == ["clip.mp4"]
    assert opened[0].read_bytes() == b"frames"
    close_menu(window)
    open_menu(window)
    window.activate_action("win.download-annotation-file", None)
    dialog = FakeFileDialog.opened
    assert dialog is not None
    assert (dialog.title, dialog.initial_name) == ("Download Attachment", "clip.mp4")
    dialog.choose(tmp_path / "saved.mp4")
    assert (tmp_path / "saved.mp4").read_bytes() == b"frames"
    close_menu(window)
    open_menu(window)
    window.activate_action("win.lock-annotation", None)
    process_pending_events()
    assert the_video(window).locked


def test_a_double_click_anywhere_on_it_opens_its_file(
    window: "PenfoldWindow", tmp_path: Path, opened: list[Path]
) -> None:
    open_and_wait(window, make_pdf_with_video(tmp_path / "video.pdf"))
    view = window.document_view
    for point in (INSIDE, NEAR_ITS_CORNER):
        view._on_pressed(None, 2, *widget_point(window, 0, *point))  # type: ignore[arg-type]
        process_pending_events()
    view._on_pressed(None, 2, *widget_point(window, 0, *OUTSIDE))  # type: ignore[arg-type]
    process_pending_events()
    assert [path.name for path in opened] == ["clip.mp4", "clip.mp4"]


def test_one_outside_the_pdf_is_neither_opened_nor_downloaded(
    window: "PenfoldWindow", tmp_path: Path, opened: list[Path]
) -> None:
    open_and_wait(window, make_pdf_with_video(tmp_path / "outside.pdf", file="outside"))
    open_menu(window)
    enabled = menu_enabled(window)
    assert not enabled["open-annotation-file"]
    assert not enabled["download-annotation-file"]
    close_menu(window)
    window.document_view._on_pressed(None, 2, *widget_point(window, 0, *INSIDE))  # type: ignore[arg-type]
    process_pending_events()
    assert opened == []


def test_without_permission_to_annotate_it_is_still_opened_and_downloaded(
    window: "PenfoldWindow", tmp_path: Path
) -> None:
    path = make_pdf_with_video(tmp_path / "protected.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.save(path, encryption=pikepdf.Encryption(owner="owner", user="", allow=allowing()))
    open_and_wait(window, path)
    open_menu(window)
    enabled = menu_enabled(window)
    assert enabled["open-annotation-file"]
    assert enabled["download-annotation-file"]
    assert not enabled["lock-annotation"]
    assert not enabled["delete-annotation"]
    close_menu(window)


def test_a_sound_without_a_file_name_is_named_after_its_type(
    window: "PenfoldWindow", tmp_path: Path, opened: list[Path]
) -> None:
    from penfold.ui.sidebar import sidebar

    open_and_wait(window, make_pdf_with_sound(tmp_path / "sound.pdf"))
    window.sidebar.show_view(sidebar.ANNOTATIONS)
    view = window.annotations_view
    wait_until(lambda: len(view.bound_rows()) == 1)
    (row,) = view.bound_rows()
    assert row.icon.get_icon_name() == "audio-x-generic-symbolic"
    wait_until(lambda: row.body.get_text() == "Sound\nThe experiment")  # Its type, without the extension.
    assert open_menu(window, Kind.SOUND) == ["_Open", "_Download…", "_Lock", "_Delete"]
    window.activate_action("win.open-annotation-file", None)
    assert [path.name for path in opened] == ["Sound.wav"]
    assert opened[0].read_bytes()[:4] == b"RIFF"
    close_menu(window)
    open_menu(window, Kind.SOUND)
    window.activate_action("win.download-annotation-file", None)
    dialog = FakeFileDialog.opened
    assert dialog is not None
    assert dialog.initial_name == "Sound.wav"
    close_menu(window)
