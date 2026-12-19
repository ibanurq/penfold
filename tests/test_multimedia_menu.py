"""Multimedia on a page in the window: its row in the side panel, its menu, and its double click."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf
import pytest

from penfold.document.annotations import Annotation, Kind
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import (
    allowing,
    make_pdf_with_3d,
    make_pdf_with_screen,
    make_pdf_with_sound,
    make_pdf_with_video,
)
from tests.test_attachments_view import FakeFileDialog, opened
from tests.test_file_attachment_menu import close_menu, menu_enabled
from tests.test_shape_drawing import widget_point
from tests.test_sidebar import open_and_wait, window

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["opened", "window"]
# The video (or other multimedia) of the sample, on its first page: from (100, 242) to (300, 342) unturned, from the
# top left corner.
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
    window.document_view.view_pointer._ask_for_menu(*widget_point(window, 0, *INSIDE))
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
        view.view_pointer._on_pressed(None, 2, *widget_point(window, 0, *point))  # type: ignore[arg-type]
        process_pending_events()
    view.view_pointer._on_pressed(None, 2, *widget_point(window, 0, *OUTSIDE))  # type: ignore[arg-type]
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
    window.document_view.view_pointer._on_pressed(None, 2, *widget_point(window, 0, *INSIDE))  # type: ignore[arg-type]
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


def file_dialog_shown() -> FakeFileDialog | None:
    """The file chooser shown last, if any since it was forgotten (FakeFileDialog.opened = None)."""
    return FakeFileDialog.opened


@dataclass(frozen=True)
class Case:
    """A type of multimedia, as a sample makes it: its PDF, its type, its icon, its name, and its file's name.

    A file not opened (a 3D object in PRC) is only downloaded: Open is greyed out, and a double click downloads it.
    """

    make: Callable[[Path], Path]
    kind: Kind
    icon: str
    name: str
    file_name: str
    opened: bool = True


SOUND_ICON, MODEL_ICON = "audio-x-generic-symbolic", "penfold-type-3d-object-symbolic"
EACH_TYPE = [
    Case(make_pdf_with_screen, Kind.VIDEO, "camera-video-symbolic", "Video", "talk.mp4"),
    Case(
        lambda path: make_pdf_with_screen(path, "talk.wav", content_type="audio/x-wav"),
        Kind.SOUND,
        SOUND_ICON,
        "Sound",
        "talk.wav",
    ),
    Case(
        lambda path: make_pdf_with_video(path, "tune.wav", content="Sound"), Kind.SOUND, SOUND_ICON, "Sound", "tune.wav"
    ),
    Case(make_pdf_with_sound, Kind.SOUND, SOUND_ICON, "Sound", "Sound.wav"),
    Case(
        lambda path: make_pdf_with_video(path, "part.prc", content="3D"),
        Kind.OBJECT_3D,
        MODEL_ICON,
        "3D Object",
        "part.prc",
        opened=False,
    ),
    Case(make_pdf_with_3d, Kind.OBJECT_3D, MODEL_ICON, "3D Object", "3D Object.u3d"),
    Case(
        lambda path: make_pdf_with_3d(path, b"PRC model", file_format="PRC"),
        Kind.OBJECT_3D,
        MODEL_ICON,
        "3D Object",
        "3D Object.prc",
        opened=False,
    ),
    Case(
        lambda path: make_pdf_with_video(path, "intro.swf", content="Flash"),
        Kind.FLASH,
        "applications-multimedia-symbolic",
        "Flash Animation",
        "intro.swf",
    ),
]


@pytest.mark.parametrize("case", EACH_TYPE)
def test_every_type_has_its_row_its_menu_and_its_double_click(
    window: "PenfoldWindow", tmp_path: Path, opened: list[Path], case: Case
) -> None:
    from penfold.ui.sidebar import sidebar

    open_and_wait(window, case.make(tmp_path / "media.pdf"))
    window.sidebar.show_view(sidebar.ANNOTATIONS)
    view = window.annotations_view
    wait_until(lambda: len(view.bound_rows()) == 1)
    (row,) = view.bound_rows()
    assert row.icon.get_icon_name() == case.icon
    assert row.annotation is not None
    assert view._kind_names[row.annotation.kind] == case.name  # What screen readers say of its type.
    shown = case.name if case.file_name.startswith(case.name) else case.file_name  # A file Penfold makes: its type.
    wait_until(lambda: row.body.get_text() == f"{shown}\nThe experiment")
    assert open_menu(window, case.kind) == ["_Open", "_Download…", "_Lock", "_Delete"]
    enabled = menu_enabled(window)
    assert enabled["open-annotation-file"] is case.opened
    assert all(enabled[action] for action in ("download-annotation-file", "lock-annotation"))
    close_menu(window)
    FakeFileDialog.opened = None
    window.document_view.view_pointer._on_pressed(None, 2, *widget_point(window, 0, *INSIDE))  # type: ignore[arg-type]
    process_pending_events()
    dialog = file_dialog_shown()
    if case.opened:
        assert [path.name for path in opened] == [case.file_name]
        assert dialog is None
    else:  # Downloaded instead.
        assert opened == []
        assert dialog is not None
        assert (dialog.title, dialog.initial_name) == ("Download Attachment", case.file_name)
