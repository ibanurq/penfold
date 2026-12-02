"""The pages in night mode: each look is a colour filter applied on the screen, only while night mode is on."""

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf
import pytest
from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gsk, Gtk

from penfold import config
from penfold.ui.dark_pages import (
    DIMMED,
    NO_LOOKS,
    PAGE_FILTERS,
    ColorFilter,
    DarkLooks,
    ImageLook,
    PageLook,
    night_looks,
    paint_page,
    photos,
)
from tests.gtk_helpers import process_pending_events, wait_until
from tests.test_document_window import open_and_wait

if TYPE_CHECKING:
    from penfold.application import PenfoldApplication
    from penfold.ui.window import PenfoldWindow

WHITE = (1.0, 1.0, 1.0)
BLACK = (0.0, 0.0, 0.0)
ORANGE = (0.9, 0.45, 0.1)


@pytest.fixture
def settings(application: "PenfoldApplication") -> Iterator[Gio.Settings]:  # noqa: ARG001 (its settings schema)
    """Return Penfold's settings, with night mode and the looks put back to their defaults afterwards."""
    penfold_settings = Gio.Settings(schema_id=config.APP_ID)
    yield penfold_settings
    for key in ("night-mode", "dark-pages", "dark-images"):
        penfold_settings.reset(key)
    process_pending_events()


@pytest.fixture
def night(settings: Gio.Settings) -> None:
    """Turn night mode on (the settings fixture turns it off afterwards)."""
    settings.set_boolean("night-mode", True)
    process_pending_events()


@pytest.fixture
def dark(application: "PenfoldApplication") -> Iterator[None]:  # noqa: ARG001 (libadwaita ready)
    """Put the interface in dark style, and back to following the system afterwards."""
    manager = Adw.StyleManager.get_default()
    manager.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    process_pending_events()
    yield
    manager.set_color_scheme(Adw.ColorScheme.DEFAULT)
    process_pending_events()


def lightness(color: tuple[float, float, float]) -> float:
    return max(color) + min(color)


def test_by_default_night_mode_is_off_and_turns_the_pages_and_their_images_dark_gray(settings: Gio.Settings) -> None:
    """Turned on, everything is dark, as in other readers; images apart are a choice."""
    assert not settings.get_boolean("night-mode")
    assert (settings.get_string("dark-pages"), settings.get_string("dark-images")) == ("dark-gray", "same")


@pytest.mark.usefixtures("dark")
def test_with_night_mode_off_the_pages_and_images_are_never_filtered_even_in_dark_style(settings: Gio.Settings) -> None:
    """The dark style is for the interface: the pages stay white, as on paper, until night mode is on."""
    for page in PageLook:
        for images in ImageLook:
            settings.set_string("dark-pages", page)
            settings.set_string("dark-images", images)
            assert night_looks(settings) == NO_LOOKS


def test_the_pages_have_no_unchanged_look() -> None:
    """To see them as they are, night mode is turned off; so Ctrl+I always changes something."""
    assert [str(look) for look in PageLook] == ["black", "dark-gray", "sepia"]
    assert set(PAGE_FILTERS) == set(PageLook)


@pytest.mark.usefixtures("night")
@pytest.mark.parametrize("page", list(PageLook))
def test_in_night_mode_the_images_look_as_the_pages_unchanged_or_dimmed(settings: Gio.Settings, page: PageLook) -> None:
    settings.set_string("dark-pages", page)
    looks = {}
    for images in ImageLook:
        settings.set_string("dark-images", images)
        looks[images] = night_looks(settings)
    assert looks == {
        ImageLook.SAME: DarkLooks(PAGE_FILTERS[page], PAGE_FILTERS[page]),
        ImageLook.UNCHANGED: DarkLooks(PAGE_FILTERS[page], None),
        ImageLook.DIMMED: DarkLooks(PAGE_FILTERS[page], DIMMED),
    }
    assert not looks[ImageLook.SAME].images_apart


def test_dimmed_images_keep_their_colours_darker() -> None:
    assert DIMMED.apply(ORANGE) == pytest.approx((0.558, 0.279, 0.062))


def test_a_picture_that_covers_almost_all_its_page_is_taken_as_the_page() -> None:
    """A scanned page darkens like any other: its picture covers 90 % of the page or more."""
    small, scan, almost = (10, 10, 100, 100), (0, 0, 200, 300), (0, 0, 200, 269)
    assert photos([small, scan, almost], (200, 300)) == [small, almost]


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
    assert color_filter.apply(WHITE) == pytest.approx(paper)
    assert color_filter.apply(BLACK) == pytest.approx(ink)


@pytest.mark.parametrize("look", [PageLook.BLACK, PageLook.DARK_GRAY])
def test_the_dark_looks_keep_the_hue_of_a_colour(look: PageLook) -> None:
    """An orange stays orange (red first, then green, then blue), only its lightness is turned round."""
    color_filter = PAGE_FILTERS[look]
    red, green, blue = color_filter.apply(ORANGE)
    assert red > green > blue
    assert lightness((red, green, blue)) > lightness(ORANGE) - 0.3


def append_square(snapshot: Gtk.Snapshot, color: tuple[float, float, float], size: float = 4) -> None:
    paint = Gdk.RGBA()
    paint.red, paint.green, paint.blue, paint.alpha = (*color, 1.0)
    snapshot.append_color(paint, Graphene.Rect().init(0, 0, size, size))


def pixels_of(snapshot: Gtk.Snapshot, size: int) -> tuple[bytes, int]:
    """The pixels GTK paints what was drawn on a snapshot with, in a square of a size, and their stride."""
    node = snapshot.to_node()
    assert node is not None
    renderer = Gsk.CairoRenderer()
    display = Gdk.Display.get_default()
    assert display is not None
    renderer.realize_for_display(display)
    downloader = Gdk.TextureDownloader.new(renderer.render_texture(node, Graphene.Rect().init(0, 0, size, size)))
    renderer.unrealize()
    downloader.set_format(Gdk.MemoryFormat.R8G8B8)
    data, stride = downloader.download_bytes()
    pixels = data.get_data()
    assert pixels is not None
    return pixels, stride


def rendered(color_filter: ColorFilter, color: tuple[float, float, float]) -> tuple[int, ...]:
    """The colour GTK paints a square of a colour with, through a filter."""
    snapshot = Gtk.Snapshot()
    color_filter.push(snapshot)
    append_square(snapshot, color)
    snapshot.pop()
    pixels, _stride = pixels_of(snapshot, 4)
    return tuple(pixels[:3])


@pytest.mark.parametrize("look", [PageLook.BLACK, PageLook.DARK_GRAY, PageLook.SEPIA])
@pytest.mark.parametrize("color", [WHITE, BLACK, ORANGE, (0.2, 0.5, 0.9)])
def test_gtk_paints_with_the_same_colours_the_filter_gives(look: PageLook, color: tuple[float, float, float]) -> None:
    color_filter = PAGE_FILTERS[look]
    expected = tuple(round(part * 255) for part in color_filter.apply(color))
    assert rendered(color_filter, color) == pytest.approx(expected, abs=2)


def test_a_page_is_painted_with_its_look_and_again_in_its_images_with_theirs() -> None:
    """A white page whose left half is an image: dark gray outside it, dimmed white inside."""
    gray = PAGE_FILTERS[PageLook.DARK_GRAY]
    snapshot = Gtk.Snapshot()
    paint_page(
        snapshot,
        DarkLooks(gray, DIMMED),
        lambda drawn: append_square(drawn, WHITE, 10),
        [Graphene.Rect().init(0, 0, 5, 10)],
    )
    pixels, _stride = pixels_of(snapshot, 10)
    assert tuple(pixels[6:9]) == pytest.approx((158, 158, 158), abs=1)  # In the image.
    assert tuple(pixels[24:27]) == pytest.approx((36, 36, 38), abs=1)  # Out of it.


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
    box = view._boxes[0]
    x = box.x - view.hadjustment.get_value() + x_points * view.zoom
    y = box.y - view.vadjustment.get_value() + y_points * view.zoom
    return screen_pixel(window, x, y)


def screen_pixel(window: "PenfoldWindow", x: float, y: float) -> tuple[int, ...]:
    """The colour on the screen at a point of the view (in its pixels), as it draws it now."""
    view = window.document_view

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
    column, row = round(x), round(y)
    return tuple(pixels[row * stride + column * 3 : row * stride + column * 3 + 3])


def test_the_view_filters_the_page_and_its_annotations_in_night_mode_and_follows_the_setting(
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
    assert paper == (255, 255, 255)  # Night mode off, as it is.
    gray = PAGE_FILTERS[PageLook.DARK_GRAY]
    red, green, blue = (part / 255 for part in inside)
    filtered = tuple(round(part * 255) for part in gray.apply((red, green, blue)))
    application = window.get_application()
    assert application is not None
    application.activate_action("night-mode", None)  # Ctrl+I.
    assert settings.get_boolean("night-mode")
    # Each change draws the view again: wait for the next drawing.
    wait_until(lambda: view_pixel(window, 300, 300) != paper)
    assert view_pixel(window, 300, 300) == pytest.approx((36, 36, 38), abs=2)
    assert view_pixel(window, 120, 80) == pytest.approx(filtered, abs=3)
    settings.set_string("dark-pages", "black")  # A choice in Preferences shows at once.
    wait_until(lambda: view_pixel(window, 300, 300) == pytest.approx((0, 0, 0), abs=2))
    application.activate_action("night-mode", None)  # Off again.
    wait_until(lambda: view_pixel(window, 300, 300) == paper)
    assert view_pixel(window, 120, 80) == inside


def filtered_pixel(color_filter: ColorFilter | None, pixel: tuple[int, ...]) -> tuple[int, ...]:
    """The colour a filter gives a colour of the screen (0 to 255)."""
    if color_filter is None:
        return pixel
    red, green, blue = (part / 255 for part in pixel)
    return tuple(round(part * 255) for part in color_filter.apply((red, green, blue)))


def pictured_pdf(path: Path, picture: tuple[float, float, float, float]) -> Path:
    """A page with a red picture (left, bottom, right, top in PDF units) and an image stamp of another program.

    The stamp, at 350 to 470 across and 140 to 200 down from the top, is blue on its left half, orange on its right.
    """
    from tests.test_images import stamp
    from tests.test_page_images import make_page

    left, bottom, right, top = picture
    make_page(path, f"q {right - left} 0 0 {top - bottom} {left} {bottom} cm /Red Do Q".encode())
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.pages[0].obj.Annots = pdf.make_indirect(
            pikepdf.Array([pdf.make_indirect(stamp(pdf, [350, 400, 470, 460]))])
        )
        pdf.save(path)
    return path


def open_drawn(window: "PenfoldWindow", path: Path) -> None:
    open_and_wait(window, path)
    renderer = window.document_view.renderer
    assert renderer is not None
    window.document_view.queue_draw()
    wait_until(lambda: any(key.source == 0 for key in renderer._cache))


@pytest.mark.usefixtures("night")
def test_in_night_mode_the_pictures_and_image_annotations_have_the_look_of_the_images(
    window: "PenfoldWindow", tmp_path: Path, settings: Gio.Settings
) -> None:
    from penfold.document.annotations import Kind
    from penfold.document.commands.annotations import ChangeAnnotation
    from penfold.document.reshaping import moved

    open_drawn(window, pictured_pdf(tmp_path / "pictures.pdf", (150, 300, 270, 360)))
    gray = PAGE_FILTERS[PageLook.DARK_GRAY]
    red, blue = (255, 0, 0), (40, 90, 220)
    paper, picture, stamped = (300, 500), (210, 270), (380, 170)
    expected = {
        "same": (filtered_pixel(gray, red), filtered_pixel(gray, blue)),
        "unchanged": (red, blue),
        "dimmed": (filtered_pixel(DIMMED, red), filtered_pixel(DIMMED, blue)),
    }
    for images, (red_shown, blue_shown) in expected.items():
        settings.set_string("dark-images", images)

        def shown(red_shown: tuple[int, ...] = red_shown) -> bool:
            return bool(view_pixel(window, *picture) == pytest.approx(red_shown, abs=3))

        wait_until(shown)
        assert view_pixel(window, *stamped) == pytest.approx(blue_shown, abs=3)
        assert view_pixel(window, *paper) == pytest.approx((36, 36, 38), abs=2)
    # Moved, the stamp is painted by Penfold with the drawing of its program: still dimmed.
    document = window.document
    assert document is not None
    [image] = [item for item in document.annotations if item.kind is Kind.IMAGE]
    document.execute(ChangeAnnotation(document, image, moved(image, (0, 200), (595, 600))))
    wait_until(lambda: view_pixel(window, 380, 370) == pytest.approx(expected["dimmed"][1], abs=3))
    assert view_pixel(window, *stamped) == pytest.approx((36, 36, 38), abs=2)  # Where it was, the page.


@pytest.mark.usefixtures("night")
def test_a_scanned_page_darkens_like_any_other(window: "PenfoldWindow", tmp_path: Path, settings: Gio.Settings) -> None:
    """Its picture covers the whole page: it takes the look of the pages, not that of the images."""
    settings.set_string("dark-images", "dimmed")
    open_drawn(window, pictured_pdf(tmp_path / "scan.pdf", (0, 0, 595, 600)))
    gray = PAGE_FILTERS[PageLook.DARK_GRAY]
    wait_until(lambda: view_pixel(window, 100, 100) == pytest.approx(filtered_pixel(gray, (255, 0, 0)), abs=3))


@pytest.mark.usefixtures("night")
def test_in_night_mode_the_thumbnails_look_as_the_pages(
    window: "PenfoldWindow", tmp_path: Path, settings: Gio.Settings
) -> None:
    from tests.test_thumbnail_annotations import thumbnail_pixel

    settings.set_string("dark-images", "unchanged")
    open_drawn(window, pictured_pdf(tmp_path / "pictures.pdf", (150, 300, 270, 360)))
    # The part of the page shown in the document has a soft box in the accent colour over it: dark paper under it.
    wait_until(lambda: max(thumbnail_pixel(window, 0, 400, 500)) < 100)
    red, green, blue = thumbnail_pixel(window, 0, 210, 270)  # The picture, unchanged: red.
    assert red > 150 > 2 * max(green, blue)
    settings.set_boolean("night-mode", False)  # The thumbnails follow at once.
    wait_until(lambda: min(thumbnail_pixel(window, 0, 400, 500)) > 150)


def test_in_night_mode_form_fields_and_the_text_box_being_written_look_as_the_page(
    window: "PenfoldWindow", tmp_path: Path, settings: Gio.Settings
) -> None:
    """They are not part of the page as Poppler draws it, but take its look, so that they do not stand out."""
    from penfold.ui.form_text import FieldEditor
    from tests.test_forms import build_form

    open_drawn(window, build_form(tmp_path / "form.pdf"))
    view = window.document_view
    [field] = [
        editor
        for editor in view._form_layer._editors.values()
        if isinstance(editor, FieldEditor) and editor.field.name == "name"
    ]
    found, bounds = field.view.compute_bounds(view)
    assert found
    inside = (bounds.get_x() + 3, bounds.get_y() + bounds.get_height() / 2)  # Left of its text, which is on the right.
    editor = view.write_text_box(0, (350, 40), 150, (0.1, 0.1, 0.1))
    process_pending_events()
    found, box = editor.text_view.compute_bounds(view)
    assert found
    in_box = (box.get_x() + box.get_width() - 4, box.get_y() + box.get_height() / 2)
    light_field, light_box = screen_pixel(window, *inside), screen_pixel(window, *in_box)
    gray = PAGE_FILTERS[PageLook.DARK_GRAY]
    settings.set_boolean("night-mode", True)
    wait_until(lambda: screen_pixel(window, *inside) != light_field)
    assert screen_pixel(window, *inside) == pytest.approx(filtered_pixel(gray, light_field), abs=3)
    assert screen_pixel(window, *in_box) == pytest.approx(filtered_pixel(gray, light_box), abs=3)


def test_the_text_of_a_box_being_written_is_black_in_dark_style_too(
    window: "PenfoldWindow", tmp_path: Path, settings: Gio.Settings
) -> None:
    """As it will be once written: the dark style of the app does not give it its own light text."""
    from tests.sample_pdfs import make_pdf

    assert not settings.get_boolean("night-mode")
    open_drawn(window, make_pdf(tmp_path / "blank.pdf", 1))
    view = window.document_view
    editor = view.write_text_box(0, (100, 60), 200, (0.1, 0.1, 0.1), text="Some words")
    manager = Adw.StyleManager.get_default()
    manager.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    try:
        process_pending_events()
        found, box = editor.text_view.compute_bounds(view)
        assert found

        def darkest() -> int:
            """The darkest grey of the box, along the middle of its first line."""
            y = box.get_y() + box.get_height() / 2
            return min(sum(screen_pixel(window, box.get_x() + step, y)) // 3 for step in range(4, 80))

        wait_until(lambda: darkest() < 80)  # Black letters (light ones would leave only the light box).
    finally:
        manager.set_color_scheme(Adw.ColorScheme.DEFAULT)
        process_pending_events()


def menu_actions(model: Gio.MenuModel) -> list[list[str]]:
    """The action of each item of a menu, by section ("" for an item without one, as the style circles)."""
    sections = []
    for index in range(model.get_n_items()):
        section = model.get_item_link(index, Gio.MENU_LINK_SECTION)
        assert section is not None
        actions = []
        for item in range(section.get_n_items()):
            action = section.get_item_attribute_value(item, Gio.MENU_ATTRIBUTE_ACTION, GLib.VariantType("s"))
            actions.append(action.get_string() if action is not None else "")
        sections.append(actions)
    return sections


def test_night_mode_is_in_every_main_menu_in_a_section_of_its_own_after_new_window(window: "PenfoldWindow") -> None:
    buttons = (window.welcome_menu_button, window.sidebar.main_menu_button, window.document_header.main_menu_button)
    for button in buttons:
        model = button.get_menu_model()
        assert model is not None
        sections = menu_actions(model)
        night = sections.index(["app.night-mode"])
        assert sections[night - 1][-1] == "app.new-window"
        assert sections[night + 1][0] == "app.preferences"


def test_ctrl_i_turns_night_mode_on_and_off_and_it_is_kept(
    application: "PenfoldApplication", settings: Gio.Settings
) -> None:
    assert application.get_accels_for_action("app.night-mode") == ["<Control>i"]
    assert application.get_action_state("night-mode") == GLib.Variant.new_boolean(False)  # A tick in the menu.
    application.activate_action("night-mode", None)
    assert settings.get_boolean("night-mode")
    assert application.get_action_state("night-mode") == GLib.Variant.new_boolean(True)
    settings.set_boolean("night-mode", False)  # From another window: the menu follows.
    assert application.get_action_state("night-mode") == GLib.Variant.new_boolean(False)


def test_night_mode_is_among_the_keyboard_shortcuts(application: "PenfoldApplication") -> None:
    from penfold.ui.shortcuts_dialog import shortcut_groups

    shortcuts = {
        shortcut.description: shortcut.accelerator
        for group in shortcut_groups(application)
        for shortcut in group.shortcuts
    }
    assert shortcuts["Night mode"] == "<Control>i"
