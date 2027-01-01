"""The drawings behind the welcome page: they never delay the window, and never get under its text."""

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw, Gdk, Graphene, Gsk, Gtk

from penfold.ui import welcome_background
from penfold.ui.welcome_background import WelcomeBackground, append_drawings
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import make_pdf

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.window import PenfoldWindow

# Half the width of the widest line of the page, in Spanish.
HALF_OF_THE_TEXT = 215


@pytest.fixture
def painted(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What is painted, in order: each image of the window the test watches, and the drawings."""
    order: list[str] = []
    monkeypatch.setattr(welcome_background, "append_drawings", lambda *_arguments, **_style: order.append("drawings"))
    return order


@pytest.fixture
def new_window(application: "PenfoldApplication", painted: list[str]) -> Iterator["PenfoldWindow"]:
    """A window just opened, before it is painted for the first time."""
    window = application.new_window()
    window.present()
    clock = window.get_frame_clock()
    assert clock is not None
    handler = clock.connect("after-paint", lambda _clock: painted.append("window"))
    yield window
    clock.disconnect(handler)
    window.destroy()
    process_pending_events()


def alphas(width: int, height: int, *, dark: bool = False) -> list[bytes]:
    """How opaque each point drawn is, row by row, on a page of this size with nothing else."""
    snapshot, black = Gtk.Snapshot(), Gdk.RGBA()
    black.parse("black")
    append_drawings(snapshot, width, height, black, dark=dark)
    node, display = snapshot.to_node(), Gdk.Display.get_default()
    assert display is not None
    if node is None:
        return [bytes(width)] * height
    renderer = Gsk.CairoRenderer()
    renderer.realize_for_display(display)
    downloader = Gdk.TextureDownloader.new(
        renderer.render_texture(node, Graphene.Rect().init(0, 0, width, height)),
    )
    renderer.unrealize()
    downloader.set_format(Gdk.MemoryFormat.R8G8B8A8)
    data, stride = downloader.download_bytes()
    pixels = data.get_data()
    assert pixels is not None
    return [pixels[row * stride + 3 : row * stride + width * 4 : 4] for row in range(height)]


@pytest.mark.usefixtures("new_window")
def test_the_window_is_painted_first_and_the_drawings_after_it(painted: list[str]) -> None:
    wait_until(lambda: "drawings" in painted)
    assert painted[0] == "window"


def test_started_with_a_pdf_the_drawings_are_never_painted(
    new_window: "PenfoldWindow", painted: list[str], tmp_path: Path
) -> None:
    new_window.document_opening.open_file(make_pdf(tmp_path / "report.pdf"))
    assert new_window.document is not None
    wait_until(lambda: "window" in painted and not new_window.stack.get_transition_running())
    process_pending_events()
    assert "drawings" not in painted


@pytest.mark.usefixtures("application")
@pytest.mark.parametrize("leaving", [False, True])
def test_a_page_on_its_way_out_does_not_get_the_drawings(painted: list[str], *, leaving: bool) -> None:
    """Started with a PDF, the page is still painted for a moment while it fades into the document."""
    stack, background, document = Gtk.Stack(), WelcomeBackground(), Gtk.Label()
    page = Adw.Bin(child=background)
    stack.add_child(page)
    stack.add_child(document)
    stack.set_visible_child(document if leaving else page)
    background.do_snapshot(Gtk.Snapshot())
    process_pending_events()
    background.do_snapshot(Gtk.Snapshot())
    assert painted == ([] if leaving else ["drawings"])


@pytest.mark.parametrize(
    "size", [(350, 450), (690, 800), (890, 600), (1270, 805), (1910, 1025), (2550, 645), (3840, 2060)]
)
def test_nothing_is_drawn_under_the_text(size: tuple[int, int]) -> None:
    width, height = size
    start, end = max(0, width // 2 - HALF_OF_THE_TEXT), min(width, width // 2 + HALF_OF_THE_TEXT)
    assert all(not any(row[start:end]) for row in alphas(width, height))


def test_in_a_wide_window_something_comes_in_from_each_side() -> None:
    rows = alphas(1270, 805)
    assert any(row[0] for row in rows)
    assert any(row[-1] for row in rows)


def test_in_dark_style_they_are_only_a_little_lighter_than_the_page() -> None:
    """White paper, as in light style, would dazzle."""
    assert max(max(row) for row in alphas(1270, 805)) == 255
    assert 0 < max(max(row) for row in alphas(1270, 805, dark=True)) < 30


@pytest.mark.usefixtures("application")
@pytest.mark.parametrize("more_contrast", [False, True])
def test_with_more_contrast_asked_of_the_system_nothing_is_drawn(
    painted: list[str], monkeypatch: pytest.MonkeyPatch, *, more_contrast: bool
) -> None:
    monkeypatch.setattr(Adw.StyleManager, "get_high_contrast", lambda _manager: more_contrast)
    background = WelcomeBackground()
    background.do_snapshot(Gtk.Snapshot())
    process_pending_events()
    background.do_snapshot(Gtk.Snapshot())
    assert painted == ([] if more_contrast else ["drawings"])
