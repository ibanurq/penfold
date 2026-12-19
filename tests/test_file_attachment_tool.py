"""The Attach File tool: choosing the file, its icon following the pointer, a click that puts it, the tool before."""

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Gtk

from penfold.document.annotations import Annotation, Kind
from penfold.ui.annotation_toolbar import TOOL_GROUPS, Tool
from penfold.ui.palette import ANNOTATION_COLORS, hex_to_color
from tests.sample_pdfs import make_pdf
from tests.test_annotation_toolbar import settings, shown_tools
from tests.test_document_window import open_and_wait, window
from tests.test_image_tool import FakeFileDialog, choose, click, tool_of
from tests.test_shape_drawing import widget_point

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["settings", "window"]
YELLOW = hex_to_color(ANNOTATION_COLORS[0])


class FakeAnyFileDialog(FakeFileDialog):
    """The file chooser of the tool, with its title."""

    title = ""

    def __init__(self, title: str) -> None:
        super().__init__()
        FakeAnyFileDialog.title = title


@pytest.fixture
def tool_window(window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> "PenfoldWindow":
    """A two-page document, with the file chooser of the tool answering as each test says."""
    monkeypatch.setattr("penfold.ui.annotating.file_dialog", FakeAnyFileDialog)
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf", page_count=2))
    return window


def a_file(tmp_path: Path, name: str = "notes.txt", data: bytes = b"notes") -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def start(window: "PenfoldWindow", path: Path | None, before: Tool = Tool.HIGHLIGHT) -> None:
    """Choose a tool, then the Attach File tool, and answer its file chooser with a file (None: cancelled)."""
    choose(window, before)
    choose(window, Tool.FILE_ATTACHMENT)
    dialog = FakeFileDialog.opened
    assert dialog is not None
    dialog.choose(path)


def attached(window: "PenfoldWindow") -> list[Annotation]:
    assert window.document is not None
    return [item for item in window.document.annotations if item.kind is Kind.FILE_ATTACHMENT]


@pytest.mark.usefixtures("settings")
def test_it_has_a_group_of_its_own_at_the_end_and_is_hidden_by_default(tool_window: "PenfoldWindow") -> None:
    assert TOOL_GROUPS[-1] == (Tool.FILE_ATTACHMENT,)
    assert Tool.FILE_ATTACHMENT not in shown_tools(tool_window)
    bar = tool_window.annotation_toolbar
    button = bar.tool_buttons[Tool.FILE_ATTACHMENT]
    assert not button.get_visible()
    before = button.get_prev_sibling()
    assert isinstance(before, Gtk.Separator)
    assert not before.get_visible()  # Its group leaves no separator while it is hidden.
    assert before.get_prev_sibling() is bar.tool_buttons[Tool.STAMP]
    after = button.get_next_sibling()
    assert isinstance(after, Gtk.Separator)
    assert after.get_next_sibling() is bar.color_button
    assert (button.get_icon_name(), button.get_tooltip_text()) == ("mail-attachment-symbolic", "Attach File")


def test_the_icon_follows_the_pointer_in_the_colour_and_a_click_attaches_the_file(
    tool_window: "PenfoldWindow", tmp_path: Path
) -> None:
    window = tool_window
    start(window, a_file(tmp_path))
    assert FakeAnyFileDialog.title == "Attach File"
    view = window.document_view
    placer = view.image_placer
    assert placer is not None
    assert tool_of(window) is Tool.FILE_ATTACHMENT  # Its button stays pressed meanwhile.
    view.view_pointer._on_motion(None, *widget_point(window, 1, 200, 300))  # type: ignore[arg-type]
    assert placer.frame is not None
    assert placer.frame[1] == pytest.approx((190, 290, 210, 310), abs=0.1)  # Centred on the pointer.
    preview = view.preview
    assert preview is not None
    assert (preview.kind, preview.color) == (Kind.FILE_ATTACHMENT, YELLOW)  # The icon, in the bar's colour.
    click(window, 1, (200, 300))
    (made,) = attached(window)
    assert (made.page, made.managed, made.color, made.author) == (1, True, YELLOW, "Penfold")
    assert made.rectangle == pytest.approx((190, 290, 210, 310), abs=0.1)
    assert made.file is not None
    assert window.document is not None
    assert window.document.attachment_data(made.file) == b"notes"
    assert tool_of(window) is Tool.HIGHLIGHT  # The tool before comes back.
    assert (view.image_placer, view.preview) == (None, None)
    window.activate_action("win.undo", None)
    assert attached(window) == []


def test_the_icon_stays_inside_the_page(tool_window: "PenfoldWindow", tmp_path: Path) -> None:
    window = tool_window
    start(window, a_file(tmp_path))
    click(window, 0, (2, 2))
    (made,) = attached(window)
    assert made.rectangle == pytest.approx((0, 0, 20, 20), abs=0.1)


def test_the_file_attached_is_the_one_chosen_then(tool_window: "PenfoldWindow", tmp_path: Path) -> None:
    window = tool_window
    path = a_file(tmp_path)
    start(window, path)
    path.write_bytes(b"changed afterwards")
    click(window, 0, (100, 100))
    (made,) = attached(window)
    assert made.file is not None
    assert window.document is not None
    assert window.document.attachment_data(made.file) == b"notes"


def test_cancelling_or_esc_or_a_file_that_cannot_be_read_bring_the_tool_before_back(
    tool_window: "PenfoldWindow", tmp_path: Path
) -> None:
    window = tool_window
    start(window, None)
    assert tool_of(window) is Tool.HIGHLIGHT
    start(window, a_file(tmp_path), before=Tool.RECTANGLE)
    window.annotating.leave_tool()
    assert tool_of(window) is Tool.RECTANGLE
    assert window.document_view.image_placer is None
    start(window, tmp_path / "missing.txt")
    assert tool_of(window) is Tool.HIGHLIGHT
    assert attached(window) == []
