"""Respect Initial View: with the preference on, a PDF opens as it asks, as far as Penfold can show it."""

import math
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf
import pytest
from gi.repository import Gio

from penfold import config
from penfold.document.initial_view import Layout
from penfold.ui.document_view import Fit
from tests.gtk_helpers import process_pending_events, wait_until_stable
from tests.sample_pdfs import make_pdf, make_pdf_with_attachments
from tests.test_document_window import open_and_wait, window
from tests.test_slideshow import Desktop

if TYPE_CHECKING:
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

PAGE_COUNT = 6
# The height of an A4 page, in points.
A4_HEIGHT = 842
# The views of the panel (sidebar.py, which needs the interface files loaded first).
PAGES = "pages"
ATTACHMENTS = "attachments"


@pytest.fixture
def settings(history_file: Path) -> Iterator[Gio.Settings]:
    """Respect Initial View on, with nothing remembered; put back to its defaults afterwards."""
    history_file.unlink(missing_ok=True)
    settings = Gio.Settings(schema_id=config.APP_ID)
    settings.set_boolean("respect-initial-view", True)
    yield settings
    for key in ("respect-initial-view", "remember-position"):
        settings.reset(key)


def asking(path: Path, ask: Callable[[pikepdf.Pdf], None], title: str | None = None) -> Path:
    """A PDF of six pages that asks for an initial view, set by a function."""
    make_pdf(path, PAGE_COUNT, title=title)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        ask(pdf)
        pdf.save(path)
    return path


def layout_ticks(window: "PenfoldWindow") -> tuple[bool, ...]:
    return tuple(bool(window.get_action_state(name)) for name in ("continuous", "two-pages", "first-page-alone"))


def test_it_is_off_unless_turned_on(window: "PenfoldWindow", tmp_path: Path) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.PageMode = pikepdf.Name.UseNone
        pdf.Root.PageLayout = pikepdf.Name.TwoPageLeft
        pdf.Root.OpenAction = pikepdf.Array([pdf.pages[3].obj, pikepdf.Name.Fit])

    assert not Gio.Settings(schema_id=config.APP_ID).get_boolean("respect-initial-view")
    assert open_and_wait(window, asking(tmp_path / "asking.pdf", ask))
    view = window.document_view
    assert (view.current_page, view.fit, view.continuous, view.two_pages) == (0, Fit.WIDTH, True, False)
    assert window.split_view.get_show_sidebar()


def test_it_opens_at_the_page_zoom_layout_and_panel_asked(
    window: "PenfoldWindow",
    tmp_path: Path,
    settings: Gio.Settings,  # noqa: ARG001
) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.PageMode = pikepdf.Name.UseNone
        pdf.Root.PageLayout = pikepdf.Name.TwoPageRight
        pdf.Root.OpenAction = pikepdf.Array([pdf.pages[3].obj, pikepdf.Name.FitV, None])

    assert open_and_wait(window, asking(tmp_path / "asking.pdf", ask))
    view = window.document_view
    assert (view.current_page, view.fit) == (3, Fit.PAGE)  # Fitting the height: the whole page.
    assert (view.continuous, view.two_pages, view.first_alone) == (False, True, True)
    assert layout_ticks(window) == (False, True, True)
    assert not window.split_view.get_show_sidebar()


def test_a_percentage_and_a_height_are_shown_as_asked(
    window: "PenfoldWindow",
    tmp_path: Path,
    settings: Gio.Settings,  # noqa: ARG001
) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.OpenAction = pikepdf.Array([pdf.pages[2].obj, pikepdf.Name.XYZ, 0, A4_HEIGHT - 400, 1.5])

    from penfold.ui.respected_view import ZOOM_AT_100_PERCENT

    assert open_and_wait(window, asking(tmp_path / "asking.pdf", ask))
    view = window.document_view
    wait_until_stable(view.reading_point)
    assert view.fit is Fit.MANUAL
    assert math.isclose(view.zoom, 1.5 * ZOOM_AT_100_PERCENT)
    page, top = view.reading_point()
    assert page == 2
    assert math.isclose(top, 400, abs_tol=1)  # On the top third, as a bookmark shows it.


@pytest.mark.parametrize(
    ("panel", "shown"),
    [
        (pikepdf.Name.UseThumbs, PAGES),
        (pikepdf.Name.UseOutlines, PAGES),  # It has no bookmarks: as always.
        (pikepdf.Name.UseAttachments, PAGES),  # Nor attachments.
        (pikepdf.Name.UseOC, PAGES),  # No layers in Penfold.
    ],
)
def test_it_shows_the_panel_asked_unless_it_would_be_empty(
    window: "PenfoldWindow",
    tmp_path: Path,
    settings: Gio.Settings,  # noqa: ARG001
    panel: pikepdf.Name,
    shown: str,
) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.PageMode = panel

    assert open_and_wait(window, asking(tmp_path / "asking.pdf", ask))
    assert window.split_view.get_show_sidebar()
    assert window.sidebar.visible_view == shown


def test_it_shows_the_attachments_asked(
    window: "PenfoldWindow",
    tmp_path: Path,
    settings: Gio.Settings,  # noqa: ARG001
) -> None:
    path = make_pdf_with_attachments(tmp_path / "attached.pdf", {"notes.txt": b"Notes"})
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.Root.PageMode = pikepdf.Name.UseAttachments
        pdf.save(path)
    assert open_and_wait(window, path)
    assert window.sidebar.visible_view == ATTACHMENTS


def test_the_layout_asked_is_only_for_its_document(
    window: "PenfoldWindow",
    tmp_path: Path,
    settings: Gio.Settings,  # noqa: ARG001
) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.PageLayout = pikepdf.Name.SinglePage

    asked, plain = asking(tmp_path / "asking.pdf", ask), make_pdf(tmp_path / "plain.pdf")
    assert open_and_wait(window, asked)
    assert layout_ticks(window) == (False, False, False)
    assert open_and_wait(window, plain)
    assert layout_ticks(window) == (True, False, False)  # The reader's.
    assert window.document_view.continuous
    assert open_and_wait(window, asked)
    window.activate_action("win.two-pages", None)  # Changed by the reader: the reader's from now on.
    process_pending_events()
    assert open_and_wait(window, plain)
    assert layout_ticks(window) == (False, True, False)
    assert (window.document_view.continuous, window.document_view.two_pages) == (False, True)


def test_where_it_was_left_wins_over_where_it_asks(
    window: "PenfoldWindow",
    tmp_path: Path,
    settings: Gio.Settings,  # noqa: ARG001
) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.OpenAction = pikepdf.Array([pdf.pages[3].obj, pikepdf.Name.Fit])

    asked, plain = asking(tmp_path / "asking.pdf", ask), make_pdf(tmp_path / "plain.pdf")
    assert open_and_wait(window, asked)
    assert window.document_view.current_page == 3  # The first time, where it asks.
    window.document_view.go_to(1)
    process_pending_events()
    assert open_and_wait(window, plain)
    assert open_and_wait(window, asked)
    assert window.document_view.current_page == 1  # Then, where it was left.


def test_without_remembering_positions_it_always_opens_where_it_asks(
    window: "PenfoldWindow", tmp_path: Path, settings: Gio.Settings
) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.OpenAction = pikepdf.Array([pdf.pages[3].obj, pikepdf.Name.Fit])

    settings.set_boolean("remember-position", False)
    asked, plain = asking(tmp_path / "asking.pdf", ask), make_pdf(tmp_path / "plain.pdf")
    assert open_and_wait(window, asked)
    window.document_view.go_to(1)
    process_pending_events()
    assert open_and_wait(window, plain)
    assert open_and_wait(window, asked)
    assert window.document_view.current_page == 3


def test_full_screen_presents_the_slides_and_leaves_them_with_the_panel_asked(
    window: "PenfoldWindow",
    tmp_path: Path,
    settings: Gio.Settings,  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.PageMode = pikepdf.Name.FullScreen
        pdf.Root.ViewerPreferences = pikepdf.Dictionary(NonFullScreenPageMode=pikepdf.Name.UseNone)
        pdf.Root.OpenAction = pikepdf.Array([pdf.pages[2].obj, pikepdf.Name.Fit])

    desktop = Desktop(window, monkeypatch)
    assert open_and_wait(window, asking(tmp_path / "asking.pdf", ask))
    assert window.slideshow.running
    assert desktop.is_full()
    assert window.document_view.current_page == 2
    window.slideshow.stop()
    process_pending_events()
    assert not desktop.is_full()
    assert not window.split_view.get_show_sidebar()  # The panel for after full screen: none.


def test_full_screen_without_a_panel_asked_leaves_the_slides_with_the_usual_one(
    window: "PenfoldWindow",
    tmp_path: Path,
    settings: Gio.Settings,  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.PageMode = pikepdf.Name.FullScreen

    Desktop(window, monkeypatch)
    assert open_and_wait(window, asking(tmp_path / "asking.pdf", ask))
    assert window.slideshow.running
    window.slideshow.stop()
    process_pending_events()
    assert window.split_view.get_show_sidebar()
    assert window.sidebar.visible_view == PAGES


def test_the_window_is_named_after_the_title_asked(
    window: "PenfoldWindow",
    tmp_path: Path,
    settings: Gio.Settings,  # noqa: ARG001
) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.ViewerPreferences = pikepdf.Dictionary(DisplayDocTitle=True)

    assert open_and_wait(window, asking(tmp_path / "titled.pdf", ask, title="A Report"))
    assert window.get_title() == "A Report — Penfold"
    assert open_and_wait(window, asking(tmp_path / "untitled.pdf", ask))
    assert window.get_title() == "untitled.pdf — Penfold"  # Without a title, its file name.
    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf", title="Plain"))
    assert window.get_title() == "plain.pdf — Penfold"


def test_changing_the_preference_applies_to_the_next_document(
    window: "PenfoldWindow", tmp_path: Path, settings: Gio.Settings
) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.OpenAction = pikepdf.Array([pdf.pages[3].obj, pikepdf.Name.Fit])

    settings.set_boolean("respect-initial-view", False)
    assert open_and_wait(window, asking(tmp_path / "asking.pdf", ask))
    settings.set_boolean("respect-initial-view", True)
    process_pending_events()
    assert window.document_view.current_page == 0  # The document being read stays as it is.


@pytest.mark.usefixtures("application")  # Its module needs the interface files, which the application loads.
@pytest.mark.parametrize(
    ("layout", "first_alone", "reader", "ticks"),
    [
        (Layout.NOT_SET, True, (False, True, False), (False, True, False)),
        (Layout.SINGLE_PAGE, True, (True, True, True), (False, False, True)),
        (Layout.CONTINUOUS, False, (False, True, True), (True, False, True)),
        (Layout.TWO_PAGES, True, (True, False, False), (False, True, True)),
        (Layout.TWO_PAGES_CONTINUOUS, False, (False, False, True), (True, True, False)),
    ],
)
def test_each_layout_is_ticked_as_asked(
    layout: Layout, first_alone: bool, reader: tuple[bool, bool, bool], ticks: tuple[bool, bool, bool]
) -> None:
    from penfold.ui.respected_view import requested_layout

    assert requested_layout(layout, first_alone, reader) == ticks
