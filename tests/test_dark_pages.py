"""The pages in dark style: each look is a colour filter applied on the screen, only while the app is dark."""

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from gi.repository import Adw, Gdk, Gio, Graphene, Gsk, Gtk

from penfold import config
from penfold.ui.dark_pages import PAGE_FILTERS, ColorFilter, PageLook, page_filter
from tests.gtk_helpers import process_pending_events, wait_until
from tests.test_document_window import open_and_wait

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.window import PenfoldWindow

WHITE = (1.0, 1.0, 1.0)
BLACK = (0.0, 0.0, 0.0)
ORANGE = (0.9, 0.45, 0.1)


@pytest.fixture
def dark(application: "PenfoldApplication") -> Iterator[None]:  # noqa: ARG001 (libadwaita ready)
    """Put the app in dark style, and back to following the system afterwards."""
    manager = Adw.StyleManager.get_default()
    manager.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    process_pending_events()
    yield
    manager.set_color_scheme(Adw.ColorScheme.DEFAULT)
    process_pending_events()


@pytest.fixture
def settings(application: "PenfoldApplication") -> Iterator[Gio.Settings]:  # noqa: ARG001 (its settings schema)
    """Return Penfold's settings, with the look of the pages put back to its default afterwards."""
    penfold_settings = Gio.Settings(schema_id=config.APP_ID)
    yield penfold_settings
    penfold_settings.reset("dark-pages")


def lightness(color: tuple[float, float, float]) -> float:
    return max(color) + min(color)


def test_by_default_the_pages_are_dark_gray_in_dark_style(settings: Gio.Settings) -> None:
    assert settings.get_string("dark-pages") == PageLook.DARK_GRAY


@pytest.mark.usefixtures("application")
def test_in_light_style_the_pages_are_never_filtered() -> None:
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)
    try:
        assert all(page_filter(look) is None for look in PageLook)
    finally:
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.DEFAULT)


@pytest.mark.usefixtures("dark")
def test_in_dark_style_each_look_has_its_filter_and_unchanged_none() -> None:
    assert [page_filter(look) for look in PageLook] == [PAGE_FILTERS[look] for look in PageLook]
    assert page_filter(PageLook.UNCHANGED) is None


@pytest.mark.parametrize(
    ("look", "paper", "ink"),
    [
        (PageLook.BLACK, BLACK, WHITE),
        (PageLook.DARK_GRAY, (0.14, 0.14, 0.15), (0.85, 0.85, 0.85)),
        (PageLook.SEPIA, (0.96, 0.91, 0.8), (0.28, 0.2, 0.12)),
    ],
)
def test_each_look_turns_the_white_paper_and_the_black_text(
    look: PageLook, paper: tuple[float, float, float], ink: tuple[float, float, float]
) -> None:
    color_filter = PAGE_FILTERS[look]
    assert color_filter is not None
    assert color_filter.apply(WHITE) == pytest.approx(paper)
    assert color_filter.apply(BLACK) == pytest.approx(ink)


@pytest.mark.parametrize("look", [PageLook.BLACK, PageLook.DARK_GRAY])
def test_the_dark_looks_keep_the_hue_of_a_colour(look: PageLook) -> None:
    """An orange stays orange (red first, then green, then blue), only its lightness is turned round."""
    color_filter = PAGE_FILTERS[look]
    assert color_filter is not None
    red, green, blue = color_filter.apply(ORANGE)
    assert red > green > blue
    assert lightness((red, green, blue)) > lightness(ORANGE) - 0.3


def rendered(color_filter: ColorFilter, color: tuple[float, float, float]) -> tuple[int, ...]:
    """The colour GTK paints a square of a colour with, through a filter."""
    snapshot = Gtk.Snapshot()
    color_filter.push(snapshot)
    paint = Gdk.RGBA()
    paint.red, paint.green, paint.blue, paint.alpha = (*color, 1.0)
    snapshot.append_color(paint, Graphene.Rect().init(0, 0, 4, 4))
    snapshot.pop()
    node = snapshot.to_node()
    assert node is not None
    renderer = Gsk.CairoRenderer()
    display = Gdk.Display.get_default()
    assert display is not None
    renderer.realize_for_display(display)
    downloader = Gdk.TextureDownloader.new(renderer.render_texture(node, Graphene.Rect().init(0, 0, 4, 4)))
    renderer.unrealize()
    downloader.set_format(Gdk.MemoryFormat.R8G8B8)
    data, _stride = downloader.download_bytes()
    pixels = data.get_data()
    assert pixels is not None
    return tuple(pixels[:3])


@pytest.mark.parametrize("look", [PageLook.BLACK, PageLook.DARK_GRAY, PageLook.SEPIA])
@pytest.mark.parametrize("color", [WHITE, BLACK, ORANGE, (0.2, 0.5, 0.9)])
def test_gtk_paints_with_the_same_colours_the_filter_gives(look: PageLook, color: tuple[float, float, float]) -> None:
    color_filter = PAGE_FILTERS[look]
    assert color_filter is not None
    expected = tuple(round(part * 255) for part in color_filter.apply(color))
    assert rendered(color_filter, color) == pytest.approx(expected, abs=2)


@pytest.fixture
def window(application: "PenfoldApplication") -> Iterator["PenfoldWindow"]:
    from penfold.ui.window import PenfoldWindow

    new_window = PenfoldWindow(application)
    new_window.set_default_size(1100, 750)
    new_window.present()
    yield new_window
    new_window.destroy()
    process_pending_events()


def view_pixel(window: "PenfoldWindow", x_points: float, y_points: float) -> tuple[int, ...]:
    """The colour on the screen at a point of the first page, as the view draws it now."""
    view = window.document_view
    assert view.hadjustment is not None
    assert view.vadjustment is not None

    def draw_view() -> "Gsk.RenderNode | None":
        snapshot = Gtk.Snapshot()
        Gtk.WidgetPaintable.new(view).snapshot(snapshot, view.get_width(), view.get_height())
        return snapshot.to_node()

    wait_until(lambda: draw_view() is not None)  # Once it has been drawn on the screen.
    node = draw_view()
    gsk_renderer = window.get_renderer()
    assert node is not None
    assert gsk_renderer is not None
    downloader = Gdk.TextureDownloader.new(gsk_renderer.render_texture(node, None))
    downloader.set_format(Gdk.MemoryFormat.R8G8B8)
    data, stride = downloader.download_bytes()
    pixels = data.get_data()
    assert pixels is not None
    box = view._boxes[0]
    x = round(box.x - view.hadjustment.get_value() + x_points * view.zoom)
    y = round(box.y - view.vadjustment.get_value() + y_points * view.zoom)
    return tuple(pixels[y * stride + x * 3 : y * stride + x * 3 + 3])


def test_the_view_filters_the_page_and_its_annotations_in_dark_style_and_follows_the_setting(
    window: "PenfoldWindow", tmp_path: Path, settings: Gio.Settings
) -> None:
    from penfold.document.annotations import Kind, Style, new_annotation
    from penfold.document.commands.annotations import AddAnnotations
    from tests.sample_pdfs import make_pdf

    open_and_wait(window, make_pdf(tmp_path / "blank.pdf", 1))
    document = window.document
    assert document is not None
    orange = new_annotation(Kind.RECTANGLE, 0, (40, 40, 200, 120), ORANGE, "Iban", style=Style(filled=True))
    document.execute(AddAnnotations(document, [orange]))
    view = window.document_view
    renderer = view.renderer
    assert renderer is not None
    view.queue_draw()
    wait_until(lambda: any(key.source == 0 for key in renderer._cache))
    paper, inside = view_pixel(window, 300, 300), view_pixel(window, 120, 80)
    assert paper == (255, 255, 255)  # In light style, as it is.
    gray = PAGE_FILTERS[PageLook.DARK_GRAY]
    assert gray is not None
    red, green, blue = (part / 255 for part in inside)
    filtered = tuple(round(part * 255) for part in gray.apply((red, green, blue)))
    manager = Adw.StyleManager.get_default()
    manager.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    try:
        # Each change draws the view again: wait for the next drawing.
        wait_until(lambda: view_pixel(window, 300, 300) != paper)
        assert view_pixel(window, 300, 300) == pytest.approx((36, 36, 38), abs=2)
        assert view_pixel(window, 120, 80) == pytest.approx(filtered, abs=3)
        settings.set_string("dark-pages", "unchanged")
        wait_until(lambda: view_pixel(window, 300, 300) == paper)
        assert view_pixel(window, 120, 80) == inside
    finally:
        manager.set_color_scheme(Adw.ColorScheme.DEFAULT)
        process_pending_events()
