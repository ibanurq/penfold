"""The menu of an annotation of a page: a right click on it, its colours and Delete."""

from pathlib import Path
from typing import TYPE_CHECKING

import pikepdf
import pytest
from gi.repository import Adw, Gdk, GLib, Gtk

from penfold.document.annotations import (
    LOCKED_CONTENTS_FLAG,
    LOCKED_FLAG,
    Annotation,
    Background,
    Kind,
    LineEnds,
    LineStyle,
)
from penfold.rendering.text_box import text_height
from penfold.ui.palette import color_to_hex
from tests.gtk_helpers import process_pending_events, wait_until
from tests.sample_pdfs import allowing, make_pdf
from tests.test_document_window import open_and_wait, window
from tests.test_shape_drawing import widget_point

if TYPE_CHECKING:
    from penfold.document.history import Command
    from penfold.ui.format_popover import FormatPopover
    from penfold.ui.window import PenfoldWindow

__all__ = ["window"]

GREEN = "#8ff0a4"
PAGE_HEIGHT = 842


def entry(subtype: str, rect: list[float], **entries: object) -> pikepdf.Dictionary:
    dictionary = pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name(subtype), Rect=pikepdf.Array(rect))
    for key, value in entries.items():
        dictionary[f"/{key}"] = value
    return dictionary


def make_annotated_pdf(path: Path, *, permissions: tuple[str, ...] | None = None) -> Path:
    """A page with annotations of another program.

    A highlight, a square polygon that measures its area, a polygon of two vertices (which Penfold cannot draw: another
    type), a comment, a text box and an arrow.

    They are near the top, so that the menu can point at them in the window.
    """
    make_pdf(path, page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        annotations = [
            entry(
                "/Highlight",
                [100, 700, 300, 720],
                QuadPoints=pikepdf.Array([100, 720, 300, 720, 100, 700, 300, 700]),
                C=pikepdf.Array([0.976, 0.941, 0.42]),
            ),
            entry(
                "/Polygon",
                [100, 400, 300, 600],
                Vertices=pikepdf.Array([100, 400, 300, 400, 300, 600, 100, 600]),
                C=pikepdf.Array([1, 0, 0]),
                Measure=pikepdf.Dictionary(Type=pikepdf.Name.Measure),
            ),
            entry("/Polygon", [400, 700, 500, 800], Vertices=pikepdf.Array([400, 700, 500, 800])),
            entry("/Text", [520, 780, 540, 800], Contents=pikepdf.String("Old note"), C=pikepdf.Array([1, 1, 0])),
            entry(
                "/FreeText",
                [320, 620, 520, 660],
                Contents=pikepdf.String("Old box"),
                DA=pikepdf.String("0 g /Helv 11 Tf"),
                C=pikepdf.Array([0.6, 0.757, 0.945]),
                IC=pikepdf.Array([0.944, 0.966, 0.992]),  # Penfold's soft background
            ),
            entry(
                "/Line",
                [300, 740, 420, 790],
                L=pikepdf.Array([310, 750, 410, 780]),
                LE=pikepdf.Array([pikepdf.Name("/None"), pikepdf.Name.OpenArrow]),
                BS=pikepdf.Dictionary(W=3),
                C=pikepdf.Array([1, 0, 0]),
            ),
        ]
        pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(item) for item in annotations]))
        if permissions is None:
            pdf.save(path)
        else:
            pdf.save(path, encryption=pikepdf.Encryption(owner="owner", user="", allow=allowing(*permissions)))
    return path


@pytest.fixture
def annotated_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    assert open_and_wait(window, make_annotated_pdf(tmp_path / "annotated.pdf"))
    return window


def right_click(window: "PenfoldWindow", x: float, y: float) -> None:
    """Right-click a point of the first page as the PDF places it (from its bottom left corner)."""
    view = window.document_view
    view.view_pointer._ask_for_menu(*widget_point(window, 0, x, PAGE_HEIGHT - y))
    process_pending_events()


def annotation(window: "PenfoldWindow", kind: Kind) -> Annotation:
    assert window.document is not None
    return next(item for item in window.document.annotations if item.kind is kind)


def test_a_right_click_opens_the_menu_of_the_annotation_under_it(annotated_window: "PenfoldWindow") -> None:
    window = annotated_window
    editing = window.annotation_editing
    right_click(window, 200, 710)
    highlight = annotation(window, Kind.HIGHLIGHT)
    assert editing.menu is not None
    assert editing.menu.get_visible()
    assert (editing.annotation, window.document_view.marked) == (highlight, highlight)  # Outlined.
    color = window.lookup_action("annotation-menu-color")
    assert color is not None
    state = color.get_state()
    assert state is not None
    assert state.get_string() == "#f9f06b"  # Its yellow has the ring.
    menu = editing.menu
    menu.popdown()
    process_pending_events()
    assert (editing.menu is None, window.document_view.marked is None) == (True, True)  # mypy narrows menu


def test_a_right_click_elsewhere_does_nothing(annotated_window: "PenfoldWindow") -> None:
    right_click(annotated_window, 450, 500)
    assert annotated_window.annotation_editing.menu is None


def test_a_colour_changes_the_annotation_and_closes_the_menu(annotated_window: "PenfoldWindow") -> None:
    window = annotated_window
    assert window.document is not None
    right_click(window, 200, 710)
    window.activate_action("win.annotation-menu-color", GLib.Variant.new_string(GREEN))
    process_pending_events()
    changed = annotation(window, Kind.HIGHLIGHT)
    assert changed.managed
    assert changed.color == pytest.approx((0x8F / 255, 0xF0 / 255, 0xA4 / 255))
    assert window.annotation_editing.menu is None
    assert [item.kind for item in window.document.replaced_annotations] == [Kind.HIGHLIGHT]  # Poppler leaves it out.
    window.activate_action("win.undo")
    assert not annotation(window, Kind.HIGHLIGHT).managed


def test_delete_deletes_it_with_a_toast_to_undo_it(annotated_window: "PenfoldWindow") -> None:
    window = annotated_window
    assert window.document is not None
    right_click(window, 200, 710)
    window.activate_action("win.delete-annotation")
    process_pending_events()
    assert Kind.HIGHLIGHT not in [item.kind for item in window.document.annotations]
    assert window._edit_toast is not None
    toast, _command = window._edit_toast
    assert toast.get_title() == "Annotation deleted"
    toast.emit("button-clicked")
    assert annotation(window, Kind.HIGHLIGHT) is not None


def test_types_penfold_does_not_make_can_only_be_deleted(annotated_window: "PenfoldWindow") -> None:
    window = annotated_window
    right_click(window, 450, 750)
    assert window.annotation_editing.annotation == annotation(window, Kind.OTHER)
    color, delete = window.lookup_action("annotation-menu-color"), window.lookup_action("delete-annotation")
    assert color is not None
    assert delete is not None
    assert (color.get_enabled(), delete.get_enabled()) == (False, True)


def test_a_measure_is_only_moved_or_deleted(annotated_window: "PenfoldWindow") -> None:
    from penfold.ui.annotation_editing import _reshape_label

    window = annotated_window
    right_click(window, 101, 500)  # On the measure's left side.
    measure = annotation(window, Kind.POLYGON)
    assert window.annotation_editing.annotation == measure
    enabled = {}
    for name in ("annotation-menu-color", "edit-annotation-text", "format-annotation", "reshape-annotation"):
        action = window.lookup_action(name)
        assert action is not None
        enabled[name] = action.get_enabled()
    assert enabled == {
        "annotation-menu-color": False,
        "edit-annotation-text": False,
        "format-annotation": False,
        "reshape-annotation": True,
    }
    assert _reshape_label(measure) == "_Move"  # Without handles: Penfold would lose its number.
    window.activate_action("win.annotation-menu-color", GLib.Variant.new_string(GREEN))
    process_pending_events()
    assert annotation(window, Kind.POLYGON) is measure


def test_without_permission_to_annotate_everything_is_greyed_out(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, make_annotated_pdf(tmp_path / "locked.pdf", permissions=("print_highres",)))
    right_click(window, 200, 710)
    assert window.annotation_editing.menu is not None
    for name in ("annotation-menu-color", "delete-annotation"):
        action = window.lookup_action(name)
        assert action is not None
        assert not action.get_enabled()


def test_the_text_of_a_comment_is_changed_in_its_conversation(annotated_window: "PenfoldWindow") -> None:
    window = annotated_window
    right_click(window, 530, 790)
    assert window.annotation_editing.annotation == annotation(window, Kind.COMMENT)
    window.activate_action("win.edit-annotation-text")  # Not in a comment's menu: it does nothing.
    process_pending_events()
    assert window.document_view.text_editor is None
    window.activate_action("win.open-conversation")
    process_pending_events()
    dialog = window.annotation_editing.conversation
    assert dialog is not None
    dialog.edit_text(annotation(window, Kind.COMMENT))  # Without an author: anyone's.
    card = dialog.writing_card
    assert card is not None
    assert card.text == "Old note"
    card.text_view.get_buffer().set_text("New note")
    card.apply_button.emit("clicked")
    process_pending_events()
    comment = annotation(window, Kind.COMMENT)
    assert (comment.text, comment.managed) == ("New note", True)


def test_edit_text_writes_a_text_box_on_the_page(annotated_window: "PenfoldWindow") -> None:
    window = annotated_window
    old = annotation(window, Kind.TEXT_BOX)
    right_click(window, 420, 640)
    window.activate_action("win.edit-annotation-text")
    process_pending_events()
    editor = window.document_view.text_editor
    assert editor is not None
    assert editor.text == "Old box"
    assert window.document_view._hidden is old  # Not painted under the editor.
    editor.text_view.get_buffer().set_text("Two lines\nof text")
    process_pending_events()
    zoom = window.document_view.zoom
    assert editor.height(zoom) == pytest.approx(text_height("Two lines\nof text", 200) * zoom, abs=1)
    editor.text_view.get_buffer().set_text("A new text, long enough to need a few more lines in this box. " * 3)
    editor.finish(apply=True)
    process_pending_events()
    box = annotation(window, Kind.TEXT_BOX)
    assert box.text.startswith("A new text")
    assert (box.managed, bool(box.drawing), window.document_view._hidden is None) == (True, True, True)
    assert box.rectangle[:3] == pytest.approx(old.rectangle[:3])  # Same corner and width, taller.
    assert box.rectangle[3] > old.rectangle[3]


def test_the_menu_has_the_items_of_the_type() -> None:
    from penfold.ui.annotation_editing import _menu_model

    texts = []
    for with_text, with_format, reshape in (
        (False, False, None),
        (True, False, None),
        (False, True, None),
        (True, True, None),
        (False, True, "_Adjust Ends"),
        (True, False, "_Move"),
    ):
        model = _menu_model(colored=True, with_text=with_text, with_format=with_format, reshape=reshape)
        found = []
        for index in range(model.get_n_items()):
            section = model.get_item_link(index, "section")
            assert section is not None
            for item in range(section.get_n_items()):
                label = section.get_item_attribute_value(item, "label", None)
                if label is not None:
                    found.append(label.get_string())
        texts.append(found)
    assert texts == [
        ["_Lock", "_Delete"],
        ["_Edit Text…", "_Lock", "_Delete"],
        ["_Format…", "_Lock", "_Delete"],
        ["_Edit Text…", "_Format…", "_Lock", "_Delete"],
        ["_Format…", "_Adjust Ends", "_Lock", "_Delete"],
        ["_Edit Text…", "_Move", "_Lock", "_Delete"],
    ]
    comment = _menu_model(
        colored=True, conversation=True, with_text=True, with_format=False, reshape="_Move", locked=True
    )
    section = comment.get_item_link(0, "section")
    assert section is not None
    items = [section.get_item_attribute_value(item, "label", None) for item in range(section.get_n_items())]
    assert [label.get_string() for label in items if label is not None] == [
        "_Open Comment…",
        "_Edit Text…",
        "_Move",
        "_Unlock",
        "_Delete",
    ]


def open_format(window: "PenfoldWindow", x: float, y: float) -> "FormatPopover":
    right_click(window, x, y)
    window.activate_action("win.format-annotation")
    process_pending_events()
    popover = window.annotation_editing.format_popover
    assert popover is not None
    return popover


def labels_of(row: Adw.ComboRow) -> list[str]:
    """The options of a drop-down row, as it shows them."""
    labels = row.get_model()
    assert isinstance(labels, Gtk.StringList)
    return [labels.get_string(index) or "" for index in range(labels.get_n_items())]


def rows_of(popover: "FormatPopover") -> dict[str, Gtk.Widget]:
    """The rows of the panel, by their title."""
    rows: dict[str, Gtk.Widget] = {}
    child = popover.get_child()
    assert child is not None
    list_box = child.get_last_child()
    assert isinstance(list_box, Gtk.ListBox)
    index = 0
    while (row := list_box.get_row_at_index(index)) is not None:
        assert isinstance(row, Adw.PreferencesRow)
        rows[row.get_title()] = row
        index += 1
    return rows


def test_format_changes_show_at_once_and_are_undone_as_one(annotated_window: "PenfoldWindow") -> None:
    window = annotated_window
    assert window.document is not None
    popover = open_format(window, 200, 710)  # The highlight.
    assert list(rows_of(popover)) == ["Opacity"]
    opacity = rows_of(popover)["Opacity"]
    assert isinstance(opacity, Adw.ActionRow)
    scale = next(widget for widget in _descendants(opacity) if isinstance(widget, Gtk.Scale))
    scale.set_value(50)
    scale.set_value(30)
    popover.activate_action("format.color", GLib.Variant.new_string(GREEN))
    highlight = annotation(window, Kind.HIGHLIGHT)
    assert (highlight.managed, highlight.style.opacity, color_to_hex(highlight.color or (0, 0, 0))) == (
        True,
        0.3,
        GREEN,
    )
    popover.popdown()
    process_pending_events()
    window.activate_action("win.undo")  # All of it, at once.
    original = annotation(window, Kind.HIGHLIGHT)
    assert (original.managed, original.style.opacity) == (False, 1.0)


def test_shapes_rows_and_a_value_of_another_program(annotated_window: "PenfoldWindow") -> None:
    window = annotated_window
    popover = open_format(window, 360, 765)  # The arrow, 3 points wide.
    rows = rows_of(popover)
    assert list(rows) == ["Line Width", "Line", "Arrowheads", "Opacity"]
    width = rows["Line Width"]
    assert isinstance(width, Adw.ComboRow)
    assert labels_of(width) == ["Thin", "Medium", "3 pt", "Thick"]
    assert width.get_selected() == 2  # Its own width, kept until another is chosen.
    width.set_selected(3)
    heads = rows["Arrowheads"]
    assert isinstance(heads, Adw.ComboRow)
    heads.set_selected(1)
    arrow = annotation(window, Kind.ARROW)
    assert (arrow.style.line_width, arrow.style.line_ends) == (4.0, LineEnds.BOTH)


def test_a_text_box_grows_with_its_letters(annotated_window: "PenfoldWindow") -> None:
    window = annotated_window
    old = annotation(window, Kind.TEXT_BOX)
    popover = open_format(window, 420, 640)
    rows = rows_of(popover)
    assert list(rows) == ["Letter Size", "Background", "Border"]
    size, background = rows["Letter Size"], rows["Background"]
    assert isinstance(size, Adw.ComboRow)
    assert isinstance(background, Adw.ComboRow)
    assert labels_of(background) == ["Faint", "White", "None"]
    assert background.get_selected() == 0  # Faint, as new ones are.
    size.set_selected(3)  # Very large.
    background.set_selected(2)  # None.
    box = annotation(window, Kind.TEXT_BOX)
    assert (box.style.font_size, box.style.background, bool(box.drawing)) == (18.0, Background.NONE, True)
    assert box.rectangle[3] - box.rectangle[1] == pytest.approx(text_height("Old box", 200, 18))  # As its text needs.
    assert box.rectangle[:3] == pytest.approx(old.rectangle[:3])


def test_the_border_of_a_text_box_is_none_solid_or_cloudy(annotated_window: "PenfoldWindow") -> None:
    window = annotated_window
    old = annotation(window, Kind.TEXT_BOX)
    border = rows_of(open_format(window, 420, 640))["Border"]
    assert isinstance(border, Adw.ComboRow)
    assert (labels_of(border), border.get_selected()) == (["None", "Solid", "Cloudy"], 1)
    border.set_selected(2)  # Cloudy: its bumps go round its box, which stays as it was.
    cloudy = annotation(window, Kind.TEXT_BOX)
    assert (cloudy.style.border, cloudy.style.line_style) == (True, LineStyle.CLOUDY)
    assert cloudy.rectangle[:3] == pytest.approx(old.rectangle[:3])
    border.set_selected(0)
    bare = annotation(window, Kind.TEXT_BOX)
    assert (bare.style.border, bare.style.line_style) == (False, LineStyle.SOLID)
    border.set_selected(2)
    assert annotation(window, Kind.TEXT_BOX).style.cloudy


def test_a_cloudy_text_box_shows_its_cloud_while_it_is_written(annotated_window: "PenfoldWindow") -> None:
    window = annotated_window
    popover = open_format(window, 420, 640)
    border = rows_of(popover)["Border"]
    assert isinstance(border, Adw.ComboRow)
    border.set_selected(2)
    popover.popdown()
    process_pending_events()
    cloudy = annotation(window, Kind.TEXT_BOX)
    right_click(window, 420, 640)
    window.activate_action("win.edit-annotation-text")
    process_pending_events()
    view = window.document_view
    editor = view.text_editor
    assert editor is not None
    assert view.preview is not None
    assert (view.preview.text, view.preview.style.cloudy, view.preview.rectangle) == ("", True, cloudy.rectangle)
    editor.text_view.get_buffer().set_text("A new text, long enough to need a few more lines in this box. " * 3)
    assert view.preview.rectangle[3] > cloudy.rectangle[3]  # It follows the box as it grows.
    editor.finish(apply=True)
    process_pending_events()
    assert (view.preview is None, annotation(window, Kind.TEXT_BOX).style.cloudy) == (True, True)


@pytest.fixture
def freehand_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """A page with a freehand drawing of another program near its top: a stroke 3 points wide and a dot."""
    path = make_pdf(tmp_path / "freehand.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        strokes = pikepdf.Array([pikepdf.Array([100, 750, 200, 790, 300, 750]), pikepdf.Array([250, 700])])
        drawn = entry(
            "/Ink", [95, 695, 305, 795], InkList=strokes, BS=pikepdf.Dictionary(W=3), C=pikepdf.Array([0, 0, 1])
        )
        pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(drawn)]))
        pdf.save(path)
    assert open_and_wait(window, path)
    return window


@pytest.fixture
def highlighter_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """A page with the highlighters of another program: a green rectangle, and a yellow stroke 12 points wide."""
    path = make_pdf(tmp_path / "highlighters.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        area = entry(
            "/Square",
            [100, 700, 200, 750],
            IT=pikepdf.Name("/Highlight"),
            IC=pikepdf.Array([0.4, 0.733, 0.416]),
            BS=pikepdf.Dictionary(W=0),
        )
        marker = entry(
            "/Ink",
            [294, 694, 406, 756],
            IT=pikepdf.Name("/InkHighlight"),
            InkList=pikepdf.Array([pikepdf.Array([300, 725, 400, 725])]),
            BS=pikepdf.Dictionary(W=12),
            C=pikepdf.Array([1, 0.933, 0.345]),
        )
        pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(area), pdf.make_indirect(marker)]))
        pdf.save(path)
    assert open_and_wait(window, path)
    return window


def test_highlighters_show_as_highlights_with_the_format_of_their_type(highlighter_window: "PenfoldWindow") -> None:
    from penfold.ui.annotation_icons import shown_kind

    window = highlighter_window
    area, marker = annotation(window, Kind.RECTANGLE), annotation(window, Kind.FREEHAND)
    assert (shown_kind(area), shown_kind(marker)) == (Kind.HIGHLIGHT, Kind.HIGHLIGHT)  # In the panel.
    popover = open_format(window, 150, 725)  # Inside the rectangle: its colour fills it.
    assert list(rows_of(popover)) == ["Opacity"]  # No line: nothing to format but how much it shows.
    popover.popdown()
    process_pending_events()
    popover = open_format(window, 350, 725)  # On the stroke.
    rows = rows_of(popover)
    assert list(rows) == ["Line Width", "Opacity"]  # As a freehand drawing's.
    width = rows["Line Width"]
    assert isinstance(width, Adw.ComboRow)
    assert labels_of(width)[width.get_selected()] == "12 pt"  # Its own.
    popover.activate_action("format.color", GLib.Variant.new_string(GREEN))
    changed = annotation(window, Kind.FREEHAND)
    assert (changed.managed, changed.highlighter, changed.style.line_width) == (True, True, 12.0)  # Still one.


def test_a_freehand_drawing_has_its_width_and_opacity(freehand_window: "PenfoldWindow") -> None:
    window = freehand_window
    assert window.document is not None
    popover = open_format(window, 150, 770)  # On its stroke.
    rows = rows_of(popover)
    assert list(rows) == ["Line Width", "Opacity"]  # No dashes nor fill for a stroke drawn by hand.
    width = rows["Line Width"]
    assert isinstance(width, Adw.ComboRow)
    assert width.get_selected() == 2  # Its own 3 points.
    width.set_selected(0)
    popover.activate_action("format.color", GLib.Variant.new_string(GREEN))
    drawn = annotation(window, Kind.FREEHAND)
    assert (drawn.managed, drawn.style.line_width, color_to_hex(drawn.color or (0, 0, 0))) == (True, 1.0, GREEN)
    assert [item.kind for item in window.document.replaced_annotations] == [Kind.FREEHAND]  # Penfold draws it.
    popover.popdown()
    process_pending_events()
    right_click(window, 250, 700)  # Its dot.
    menu = window.annotation_editing.menu
    assert menu is not None
    assert window.annotation_editing.annotation == drawn
    menu.popdown()
    process_pending_events()
    right_click(window, 200, 720)  # Below its stroke, inside its rectangle: nothing.
    assert window.annotation_editing.menu is None


@pytest.fixture
def polyline_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """A page with a polyline of another program near its top: two stretches, up and down, with an arrowhead.

    It is 2 points wide and dashed, and its arrowhead is at its end.
    """
    path = make_pdf(tmp_path / "polyline.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        drawn = entry(
            "/PolyLine",
            [95, 745, 305, 795],
            Vertices=pikepdf.Array([100, 750, 200, 790, 300, 750]),
            BS=pikepdf.Dictionary(W=2, S=pikepdf.Name.D),
            LE=pikepdf.Array([pikepdf.Name("/None"), pikepdf.Name.OpenArrow]),
            C=pikepdf.Array([0, 0, 1]),
        )
        pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(drawn)]))
        pdf.save(path)
    assert open_and_wait(window, path)
    return window


@pytest.fixture
def polygon_window(window: "PenfoldWindow", tmp_path: Path, request: pytest.FixtureRequest) -> "PenfoldWindow":
    """A page with a polygon of another program near its top: a triangle pointing up, its base at the bottom.

    It is 2 points wide, dashed and blue; filled with Penfold's soft blue, unless the test asks for it empty.
    """
    filled = getattr(request, "param", True)
    path = make_pdf(tmp_path / "polygon.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        drawn = entry(
            "/Polygon",
            [98, 748, 302, 792],
            Vertices=pikepdf.Array([100, 750, 200, 790, 300, 750]),
            BS=pikepdf.Dictionary(W=2, S=pikepdf.Name.D),
            C=pikepdf.Array([0, 0, 1]),
            **({"IC": pikepdf.Array([0.75, 0.75, 1])} if filled else {}),
        )
        pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(drawn)]))
        pdf.save(path)
    assert open_and_wait(window, path)
    return window


def test_a_polygon_has_the_format_of_a_rectangle(polygon_window: "PenfoldWindow") -> None:
    window = polygon_window
    assert window.document is not None
    assert annotation(window, Kind.POLYGON).foreign_look == ()  # Penfold's own fill: nothing would be lost.
    popover = open_format(window, 200, 751)  # On its base.
    rows = rows_of(popover)
    assert list(rows) == ["Line Width", "Line", "Fill", "Opacity"]  # No arrowheads: it is closed.
    width, line, fill = rows["Line Width"], rows["Line"], rows["Fill"]
    assert isinstance(width, Adw.ComboRow)
    assert isinstance(line, Adw.ComboRow)
    assert isinstance(fill, Adw.SwitchRow)
    assert (width.get_selected(), line.get_selected(), fill.get_active()) == (1, 1, True)  # 2 pt, dashed, filled.
    width.set_selected(2)
    fill.set_active(False)
    popover.activate_action("format.color", GLib.Variant.new_string(GREEN))
    drawn = annotation(window, Kind.POLYGON)
    assert (drawn.managed, color_to_hex(drawn.color or (0, 0, 0))) == (True, GREEN)
    assert (drawn.style.line_width, drawn.style.line_style, drawn.style.filled) == (4.0, LineStyle.DASHED, False)
    assert [item.kind for item in window.document.replaced_annotations] == [Kind.POLYGON]  # Penfold draws it.
    popover.popdown()
    process_pending_events()
    right_click(window, 250, 770)  # On its right side.
    menu = window.annotation_editing.menu
    assert menu is not None
    assert window.annotation_editing.annotation == drawn
    menu.popdown()
    process_pending_events()
    right_click(window, 200, 765)  # Inside it, as inside a rectangle: its menu too.
    assert window.annotation_editing.menu is not None
    window.annotation_editing.menu.popdown()
    process_pending_events()
    right_click(window, 120, 785)  # Outside it, inside its rectangle: nothing.
    assert window.annotation_editing.menu is None


@pytest.fixture
def cloud_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """A page with a cloud of another program near its top (show_cloud)."""
    return show_cloud(window, tmp_path)


def show_cloud(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """Show a page with a cloud of another program near its top: a triangle pointing up, its base at the bottom.

    It is 2 points wide, red, with the bigger bumps of the standard (/I 2), and not filled.
    """
    path = make_pdf(tmp_path / "cloud.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        drawn = entry(
            "/Polygon",
            [88, 738, 312, 802],
            Vertices=pikepdf.Array([100, 750, 200, 790, 300, 750]),
            BS=pikepdf.Dictionary(W=2),
            BE=pikepdf.Dictionary(S=pikepdf.Name.C, I=2),
            IT=pikepdf.Name("/PolygonCloud"),
            C=pikepdf.Array([1, 0, 0]),
        )
        pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(drawn)]))
        pdf.save(path)
    assert open_and_wait(window, path)
    return window


def test_a_cloud_has_the_format_of_a_polygon_with_a_cloudy_line(cloud_window: "PenfoldWindow") -> None:
    window = cloud_window
    assert window.document is not None
    assert annotation(window, Kind.POLYGON).foreign_look == ("bump size",)  # It takes Penfold's bumps when changed.
    popover = open_format(window, 200, 751)  # On its base.
    rows = rows_of(popover)
    assert list(rows) == ["Line Width", "Line", "Fill", "Opacity"]
    width, line, fill = rows["Line Width"], rows["Line"], rows["Fill"]
    assert isinstance(width, Adw.ComboRow)
    assert isinstance(line, Adw.ComboRow)
    assert isinstance(fill, Adw.SwitchRow)
    assert (width.get_selected(), line.get_selected(), fill.get_active()) == (1, 2, False)  # 2 pt, cloudy, empty.
    width.set_selected(2)
    fill.set_active(True)
    popover.activate_action("format.color", GLib.Variant.new_string(GREEN))
    drawn = annotation(window, Kind.POLYGON)
    assert (drawn.managed, color_to_hex(drawn.color or (0, 0, 0))) == (True, GREEN)
    assert (drawn.style.line_width, drawn.style.line_style, drawn.style.filled) == (4.0, LineStyle.CLOUDY, True)
    assert [item.kind for item in window.document.replaced_annotations] == [Kind.POLYGON]  # Penfold draws it.
    popover.popdown()
    process_pending_events()
    right_click(window, 200, 742)  # On its bumps, under its base: they are its line.
    assert window.annotation_editing.annotation == drawn
    assert window.annotation_editing.menu is not None
    window.annotation_editing.menu.popdown()
    process_pending_events()
    right_click(window, 110, 790)  # Outside it, inside its rectangle: nothing.
    assert window.annotation_editing.menu is None


def test_its_line_makes_a_polygon_a_cloud_and_back_as_one_edit(polygon_window: "PenfoldWindow") -> None:
    from penfold.ui.annotation_icons import shown_kind

    window = polygon_window
    assert window.document is not None
    original = annotation(window, Kind.POLYGON)
    popover = open_format(window, 200, 751)  # On its base.
    line = rows_of(popover)["Line"]
    assert isinstance(line, Adw.ComboRow)
    assert labels_of(line) == ["Solid", "Dashed", "Cloudy"]
    line.set_selected(2)
    cloud = annotation(window, Kind.POLYGON)
    assert (cloud.style.line_style, shown_kind(cloud)) == (LineStyle.CLOUDY, Kind.CLOUD)  # Named and shown a cloud.
    assert (cloud.vertices, cloud.style.line_width, cloud.style.filled) == (original.vertices, 2.0, True)
    popover.popdown()
    process_pending_events()
    right_click(window, 200, 742)  # On its bumps, under its base: they are its line now.
    assert window.annotation_editing.annotation == cloud
    assert window.annotation_editing.menu is not None
    window.annotation_editing.menu.popdown()
    process_pending_events()
    window.activate_action("win.undo")
    process_pending_events()
    assert annotation(window, Kind.POLYGON) is original
    popover = open_format(window, 200, 751)
    line = rows_of(popover)["Line"]
    assert isinstance(line, Adw.ComboRow)
    line.set_selected(2)
    line.set_selected(0)  # Back to a polygon, solid.
    polygon = annotation(window, Kind.POLYGON)
    assert (polygon.style.line_style, shown_kind(polygon)) == (LineStyle.SOLID, Kind.POLYGON)
    popover.popdown()
    process_pending_events()
    window.activate_action("win.undo")  # Both changes, at once.
    process_pending_events()
    assert annotation(window, Kind.POLYGON) is original


@pytest.fixture
def cloudy_rectangle_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """A page with a cloudy rectangle of another program near its top, as it writes them: its outline 5 points inside.

    Its outline goes from 103 to 297 across and from 743 to 797 up (from the bottom of the page); it is red, not filled.
    """
    path = make_pdf(tmp_path / "cloudy.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        drawn = entry(
            "/Square",
            [98, 738, 302, 802],
            RD=pikepdf.Array([5, 5, 5, 5]),
            BE=pikepdf.Dictionary(S=pikepdf.Name.C, I=1),
            C=pikepdf.Array([1, 0, 0]),
        )
        pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(drawn)]))
        pdf.save(path)
    assert open_and_wait(window, path)
    return window


def test_a_cloudy_rectangle_keeps_its_name_and_its_line_changes_in_its_format(
    cloudy_rectangle_window: "PenfoldWindow",
) -> None:
    from penfold.ui.annotation_icons import shown_kind

    window = cloudy_rectangle_window
    assert window.document is not None
    original = annotation(window, Kind.RECTANGLE)
    assert (shown_kind(original), original.foreign_look) == (Kind.RECTANGLE, ())  # Not a cloud: a rectangle.
    right_click(window, 100, 770)  # On its bumps, left of its outline: they are its line.
    assert window.annotation_editing.annotation is original
    assert window.annotation_editing.menu is not None
    window.annotation_editing.menu.popdown()
    process_pending_events()
    popover = open_format(window, 103, 770)
    rows = rows_of(popover)
    assert list(rows) == ["Line Width", "Line", "Fill", "Opacity"]
    line = rows["Line"]
    assert isinstance(line, Adw.ComboRow)
    assert (labels_of(line), line.get_selected()) == (["Solid", "Dashed", "Cloudy"], 2)
    line.set_selected(0)  # Solid: a plain rectangle round its outline.
    plain = annotation(window, Kind.RECTANGLE)
    assert (plain.managed, plain.style.line_style, plain.rectangle) == (True, LineStyle.SOLID, original.rectangle)
    line.set_selected(2)
    assert annotation(window, Kind.RECTANGLE).style.cloudy


def test_the_line_of_closed_shapes_may_be_cloudy_but_not_that_of_open_ones() -> None:
    from penfold.document.annotations import new_annotation
    from penfold.ui.format_popover import FormatPopover

    shapes = {
        Kind.RECTANGLE: {},
        Kind.CIRCLE: {},
        Kind.POLYGON: {"vertices": ((0.0, 0.0), (10.0, 0.0), (0.0, 10.0))},
        Kind.ARROW: {"line": (0.0, 0.0, 10.0, 10.0)},
        Kind.POLYLINE: {"vertices": ((0.0, 0.0), (10.0, 10.0))},
    }
    lines = {}
    for kind, entries in shapes.items():
        made = new_annotation(kind, 0, (0, 0, 10, 10), (1.0, 0.0, 0.0), "", **entries)  # type: ignore[arg-type]
        line = rows_of(FormatPopover(made, lambda _changed: None))["Line"]
        assert isinstance(line, Adw.ComboRow)
        lines[kind] = labels_of(line)
    cloudy, plain = ["Solid", "Dashed", "Cloudy"], ["Solid", "Dashed"]
    assert lines == {
        Kind.RECTANGLE: cloudy,
        Kind.CIRCLE: cloudy,
        Kind.POLYGON: cloudy,
        Kind.ARROW: plain,
        Kind.POLYLINE: plain,  # The standard gives open lines no cloudy border.
    }


def test_a_polyline_has_the_format_of_an_arrow(polyline_window: "PenfoldWindow") -> None:
    window = polyline_window
    assert window.document is not None
    popover = open_format(window, 150, 770)  # On its first stretch.
    rows = rows_of(popover)
    assert list(rows) == ["Line Width", "Line", "Arrowheads", "Opacity"]  # No fill: it is open.
    width, line, heads = rows["Line Width"], rows["Line"], rows["Arrowheads"]
    assert isinstance(width, Adw.ComboRow)
    assert isinstance(line, Adw.ComboRow)
    assert isinstance(heads, Adw.ComboRow)
    assert (width.get_selected(), line.get_selected(), heads.get_selected()) == (1, 1, 0)  # 2 pt, dashed, at the end.
    width.set_selected(2)
    heads.set_selected(2)
    popover.activate_action("format.color", GLib.Variant.new_string(GREEN))
    drawn = annotation(window, Kind.POLYLINE)
    assert (drawn.managed, color_to_hex(drawn.color or (0, 0, 0))) == (True, GREEN)
    assert (drawn.style.line_width, drawn.style.dashed, drawn.style.line_ends) == (4.0, True, LineEnds.NONE)
    assert [item.kind for item in window.document.replaced_annotations] == [Kind.POLYLINE]  # Penfold draws it.
    popover.popdown()
    process_pending_events()
    right_click(window, 250, 770)  # On its second stretch.
    menu = window.annotation_editing.menu
    assert menu is not None
    assert window.annotation_editing.annotation == drawn
    menu.popdown()
    process_pending_events()
    right_click(window, 200, 760)  # Under its corner, inside its rectangle: nothing.
    assert window.annotation_editing.menu is None


@pytest.fixture
def image_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """A page with an image of another program near its top (a stamp whose drawing is an image)."""
    from tests.test_images import stamp, with_stamps

    path = tmp_path / "image.pdf"
    with_stamps(path, lambda pdf: stamp(pdf, [100, 700, 220, 780]))
    assert open_and_wait(window, path)
    return window


def test_an_image_has_no_colour_but_its_opacity(image_window: "PenfoldWindow") -> None:
    window = image_window
    assert window.document is not None
    right_click(window, 160, 740)
    editing = window.annotation_editing
    assert editing.annotation == annotation(window, Kind.IMAGE)
    actions = {name: window.lookup_action(name) for name in ("annotation-menu-color", "reshape-annotation")}
    assert {name: action.get_enabled() for name, action in actions.items() if action is not None} == {
        "annotation-menu-color": False,  # Greyed out, not hidden.
        "reshape-annotation": True,
    }
    window.activate_action("win.format-annotation")
    process_pending_events()
    popover = editing.format_popover
    assert popover is not None
    assert list(rows_of(popover)) == ["Opacity"]
    content = popover.get_child()
    assert content is not None
    circles = content.get_first_child()  # The row of colours.
    assert circles is not None
    assert [circle.get_sensitive() for circle in _descendants(circles) if circle.get_parent() is circles] == [False] * 6
    opacity = rows_of(popover)["Opacity"]
    scale = next(widget for widget in _descendants(opacity) if isinstance(widget, Gtk.Scale))
    scale.set_value(40)
    changed = annotation(window, Kind.IMAGE)
    assert (changed.managed, changed.style.opacity, changed.color) == (True, 0.4, None)
    assert [item.kind for item in window.document.replaced_annotations] == [Kind.IMAGE]  # Penfold paints it.


def _descendants(widget: Gtk.Widget) -> list[Gtk.Widget]:
    found = []
    child = widget.get_first_child()
    while child is not None:
        found += [child, *_descendants(child)]
        child = child.get_next_sibling()
    return found


@pytest.fixture
def panel_window(annotated_window: "PenfoldWindow") -> "PenfoldWindow":
    """The annotated window with the Annotations view of the panel shown (comments and text boxes listed)."""
    return show_notes_in_panel(annotated_window)


def show_notes_in_panel(window: "PenfoldWindow") -> "PenfoldWindow":
    """Show the Annotations view of the panel with comments and text boxes alone listed."""
    from penfold.ui.sidebar import sidebar as sidebar_views

    window.split_view.set_show_sidebar(True)
    window.sidebar.show_view(sidebar_views.ANNOTATIONS)
    for group in ("text-markups", "shapes", "others"):  # All five are shown by default.
        window.annotations_view.activate_action(f"annotations-filter.{group}", None)
    process_pending_events()
    return window


def select_all_listed(window: "PenfoldWindow") -> list[Annotation]:
    view = window.annotations_view
    view.selection.select_all()
    return view.selected_annotations()


def test_delete_deletes_the_annotations_selected_in_the_panel(panel_window: "PenfoldWindow") -> None:
    window = panel_window
    assert window.document is not None
    selected = select_all_listed(window)
    assert [item.kind for item in selected] == [Kind.COMMENT, Kind.TEXT_BOX]
    assert window.sidebar_control._on_delete_key(window, None)
    assert [item.kind for item in window.document.annotations if item.kind in {Kind.COMMENT, Kind.TEXT_BOX}] == []
    assert window._edit_toast is not None
    toast, _command = window._edit_toast
    assert toast.get_title() == "2 annotations deleted"
    window.activate_action("win.undo")
    assert len(window.annotations_view.shown_annotations()) == 2


def test_esc_clears_the_selection_of_the_panel(panel_window: "PenfoldWindow") -> None:
    window = panel_window
    select_all_listed(window)
    assert window.sidebar_control._unselect_panel_view()
    assert window.annotations_view.selected_annotations() == []
    assert not window.sidebar_control._on_delete_key(window, None)  # Nothing selected: Delete does nothing here.


def test_a_right_click_on_a_row_opens_the_menu_of_its_annotation(panel_window: "PenfoldWindow") -> None:
    window = panel_window
    view = window.annotations_view
    wait_until(lambda: len(view.bound_rows()) == 2)
    row = next(row for row in view.bound_rows() if row.annotation is not None and row.annotation.kind is Kind.TEXT_BOX)
    view._ask_for_menu(row, 10, 10)
    process_pending_events()
    editing = window.annotation_editing
    assert editing.annotation is row.annotation
    assert editing.menu is not None
    assert editing.menu.get_parent() is view
    assert view.selected_annotations() == [row.annotation]  # Selected alone.
    editing.menu.popdown()
    process_pending_events()
    view.selection.unselect_all()
    assert not view._on_key_pressed(None, Gdk.KEY_Menu, 0, Gdk.ModifierType(0))  # type: ignore[arg-type]
    view.selection.select_item(0, True)
    assert view._on_key_pressed(None, Gdk.KEY_F10, 0, Gdk.ModifierType.SHIFT_MASK)  # type: ignore[arg-type]
    process_pending_events()
    assert editing.annotation is view.selected_annotations()[0]


def test_the_headings_count_what_is_left(panel_window: "PenfoldWindow") -> None:
    window = panel_window
    view = window.annotations_view
    window.annotation_editing.delete([annotation(window, Kind.COMMENT)])
    process_pending_events()
    headings = [
        widget.get_label()
        for widget in _descendants(view.list)
        if isinstance(widget, Gtk.Label) and widget.has_css_class("caption-heading")
    ]
    assert headings == ["Text Elements (1)"]


def test_the_menu_key_opens_the_menu_wherever_the_focus_is(panel_window: "PenfoldWindow") -> None:
    window = panel_window
    view = window.annotations_view
    editing = window.annotation_editing
    wait_until(lambda: len(view.bound_rows()) == 2)
    window.document_view.grab_focus()
    assert not window.sidebar_control._on_menu_key(window, None)  # Nothing selected.
    view.selection.select_item(0, True)
    assert window.sidebar_control._on_menu_key(window, None)  # With the focus on the page.
    process_pending_events()
    assert editing.menu is not None
    assert editing.annotation is view.selected_annotations()[0]
    editing.menu.popdown()
    process_pending_events()
    window.split_view.set_show_sidebar(False)
    assert not window.sidebar_control._on_menu_key(window, None)  # Not with the panel hidden.


def test_an_image_turns_a_quarter_from_its_menu(image_window: "PenfoldWindow") -> None:
    from penfold.ui.annotation_editing import _menu_model

    window = image_window
    assert window.document is not None
    model = _menu_model(colored=True, with_text=False, with_format=True, reshape="_Move and Resize", turnable=True)
    section = model.get_item_link(0, "section")
    assert section is not None
    labels = [section.get_item_attribute_value(index, "label", None) for index in range(section.get_n_items())]
    assert [label.get_string() for label in labels if label is not None] == [
        "_Format…",
        "_Move and Resize",
        "Rotate _Left",
        "Rotate _Right",
        "_Lock",
        "_Delete",
    ]
    original = annotation(window, Kind.IMAGE)  # 120 by 80, from 100, 62 on the page as shown.
    right_click(window, 160, 740)
    window.activate_action("win.rotate-annotation-right")
    process_pending_events()
    turned = annotation(window, Kind.IMAGE)
    assert (turned.managed, window.annotation_editing.menu) == (True, None)
    assert turned.rectangle == pytest.approx((120, 42, 200, 162))  # 80 by 120, around the same centre.
    window.activate_action("win.undo")
    assert annotation(window, Kind.IMAGE) == original  # One edit.


@pytest.fixture
def callout_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    """A page with a callout of another program near its top, as Penfold draws them: nothing of its look is lost.

    Its box goes from (300, 740) to (500, 770); its line from its tip (150, 700) to its knee (288, 755) and the middle
    of the box's left side (300, 755).
    """
    path = make_pdf(tmp_path / "callout.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        drawn = entry(
            "/FreeText",
            [149, 699, 500, 770],
            IT=pikepdf.Name("/FreeTextCallout"),
            CL=pikepdf.Array([150, 700, 288, 755, 300, 755]),
            RD=pikepdf.Array([151, 41, 0, 0]),
            LE=pikepdf.Name.OpenArrow,
            Contents=pikepdf.String("Old callout"),
            DA=pikepdf.String("0 g /Helv 11 Tf"),
            C=pikepdf.Array([0.6, 0.757, 0.945]),
            IC=pikepdf.Array([0.944, 0.966, 0.992]),  # Penfold's soft background
        )
        pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(drawn)]))
        pdf.save(path)
    assert open_and_wait(window, path)
    return window


def test_a_callout_has_the_menu_and_the_format_of_a_text_box(callout_window: "PenfoldWindow") -> None:
    from penfold.document.annotations import TEXT_BOXES
    from penfold.ui.annotation_editing import _reshape_label

    window = callout_window
    old = annotation(window, Kind.CALLOUT)
    assert old.foreign_look == ()
    right_click(window, 219, 727.5)  # On its line, halfway.
    assert window.annotation_editing.annotation is old
    assert (old.kind in TEXT_BOXES, _reshape_label(old)) == (True, "_Move and Reshape")
    assert window.annotation_editing.menu is not None
    window.annotation_editing.menu.popdown()
    process_pending_events()
    popover = open_format(window, 400, 755)  # In its box.
    rows = rows_of(popover)
    assert list(rows) == ["Letter Size", "Background", "Border"]
    size = rows["Letter Size"]
    assert isinstance(size, Adw.ComboRow)
    size.set_selected(3)  # Very large: it grows downwards.
    drawn = annotation(window, Kind.CALLOUT)
    assert (drawn.managed, drawn.style.font_size, bool(drawn.drawing)) == (True, 18.0, True)
    left, top, _right, bottom = drawn.rectangle
    assert (left, top) == pytest.approx(old.rectangle[:2])
    assert bottom > old.rectangle[3]
    assert drawn.callout[:2] == old.callout[:2]  # Its tip and its knee stay; its line joins it where it should.
    assert drawn.callout[2] == pytest.approx((left, (top + bottom) / 2))


def test_edit_text_writes_a_callout_with_its_line_shown(callout_window: "PenfoldWindow") -> None:
    window = callout_window
    old = annotation(window, Kind.CALLOUT)
    right_click(window, 400, 755)
    window.activate_action("win.edit-annotation-text")
    process_pending_events()
    view = window.document_view
    editor = view.text_editor
    assert editor is not None
    assert editor.text == "Old callout"
    assert view._hidden is old
    assert view.preview is not None
    shown = view.preview
    # Its line alone: its tip and its knee where they were, joined to the box as tall as its text.
    assert (shown.callout[:2], shown.text) == (old.callout[:2], "")
    assert shown.callout[2][1] == pytest.approx((shown.rectangle[1] + shown.rectangle[3]) / 2)
    editor.text_view.get_buffer().set_text("A new text, long enough to need a few more lines in this box. " * 3)
    assert view.preview.rectangle[3] > shown.rectangle[3]  # It follows the box as it grows.
    editor.finish(apply=True)
    process_pending_events()
    changed = annotation(window, Kind.CALLOUT)
    assert (view._hidden is None, view.preview is None) == (True, True)
    assert changed.text.startswith("A new text")
    assert changed.rectangle[3] > old.rectangle[3]
    assert changed.callout[2][1] == pytest.approx((changed.rectangle[1] + changed.rectangle[3]) / 2)


def test_a_callout_of_another_look_is_changed_without_a_warning(window: "PenfoldWindow", tmp_path: Path) -> None:
    path = make_pdf(tmp_path / "callout.pdf", page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        drawn = entry(
            "/FreeText",
            [149, 699, 500, 770],
            IT=pikepdf.Name("/FreeTextCallout"),
            CL=pikepdf.Array([150, 700, 288, 755, 300, 755]),
            RD=pikepdf.Array([151, 41, 0, 0]),
            LE=pikepdf.Name.OpenArrow,
            DA=pikepdf.String("1 0 0 rg /F2 12 Tf"),  # Red, as the user's other program writes it.
            C=pikepdf.Array([1, 1, 1]),  # A white background.
        )
        pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([pdf.make_indirect(drawn)]))
        pdf.save(path)
    assert open_and_wait(window, path)
    read = annotation(window, Kind.CALLOUT)
    assert (read.color, read.foreign_look) == ((1.0, 0.0, 0.0), ("font",))  # Arial: white is drawn as it is.
    assert not read.only_moved
    right_click(window, 400, 755)
    window.activate_action("win.annotation-menu-color", GLib.Variant.new_string(GREEN))
    process_pending_events()
    assert window.get_visible_dialog() is None  # Nothing asked: Undo gives its look back.
    changed = annotation(window, Kind.CALLOUT)
    assert (changed.managed, color_to_hex(changed.color or (0, 0, 0))) == (True, GREEN)  # In Liberation Sans.
    window.activate_action("win.undo")
    assert annotation(window, Kind.CALLOUT) is read


def test_a_callout_changed_is_as_tall_as_its_text_needs(callout_window: "PenfoldWindow") -> None:
    window = callout_window
    old = annotation(window, Kind.CALLOUT)
    right_click(window, 400, 755)
    window.activate_action("win.annotation-menu-color", GLib.Variant.new_string(GREEN))
    process_pending_events()
    changed = annotation(window, Kind.CALLOUT)
    left, top, right, bottom = changed.rectangle
    assert (left, top, right) == pytest.approx(old.rectangle[:3])
    assert bottom - top == pytest.approx(text_height("Old callout", 200))  # Not as its other program made it.
    assert changed.callout[2] == pytest.approx((left, (top + bottom) / 2))


def make_conversation_pdf(path: Path) -> Path:
    """A comment of another program with a reply, and a reply to it, each icon 5 points lower and to the right."""
    make_pdf(path, page_count=1)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        first = pdf.make_indirect(entry("/Text", [100, 700, 120, 720], Contents=pikepdf.String("First"), F=28))
        reply = pdf.make_indirect(entry("/Text", [105, 695, 125, 715], Contents=pikepdf.String("Reply"), IRT=first))
        answer = pdf.make_indirect(entry("/Text", [110, 690, 130, 710], Contents=pikepdf.String("Answer"), IRT=reply))
        pdf.pages[0].Annots = pdf.make_indirect(pikepdf.Array([first, reply, answer]))
        pdf.save(path)
    return path


@pytest.fixture
def conversation_window(window: "PenfoldWindow", tmp_path: Path) -> "PenfoldWindow":
    assert open_and_wait(window, make_conversation_pdf(tmp_path / "conversation.pdf"))
    return window


def test_a_comment_s_colour_goes_to_its_conversation_as_one_edit(conversation_window: "PenfoldWindow") -> None:
    window = conversation_window
    assert window.document is not None
    right_click(window, 102, 718)  # Only the first is there.
    assert window.annotation_editing.annotation is not None
    assert window.annotation_editing.annotation.text == "First"
    window.activate_action("win.annotation-menu-color", GLib.Variant.new_string(GREEN))
    process_pending_events()
    green = pytest.approx((0x8F / 255, 0xF0 / 255, 0xA4 / 255))
    assert [item.color for item in window.document.annotations] == [green, green, green]
    window.activate_action("win.undo")
    assert not any(item.managed for item in window.document.annotations)


def test_only_the_first_comment_of_a_conversation_shows_and_is_clicked(conversation_window: "PenfoldWindow") -> None:
    window = conversation_window
    assert window.document is not None
    assert window.renderer is not None
    first = annotation(window, Kind.COMMENT)
    assert [item.text for item in window.document.shown_annotations] == ["First"]
    assert {(drawn.subtype, drawn.place) for drawn in window.renderer._hidden[0]} == {
        ("Text", 1),
        ("Text", 2),
    }  # Poppler leaves the replies out.
    right_click(window, 128, 692)  # Where only the last reply would be.
    assert window.annotation_editing.menu is None
    right_click(window, 112, 708)  # Over the first and two replies: the first.
    assert window.annotation_editing.annotation is first


def test_deleting_a_conversation_s_comment_deletes_its_replies(conversation_window: "PenfoldWindow") -> None:
    window = conversation_window
    assert window.document is not None
    right_click(window, 102, 718)
    window.activate_action("win.delete-annotation")
    process_pending_events()
    assert window.document.annotations == []
    assert window._edit_toast is not None
    toast, _command = window._edit_toast
    assert toast.get_title() == "Annotation deleted, with 2 replies"  # The one chosen, and what went with it.
    toast.emit("button-clicked")
    assert sorted(item.text for item in window.document.annotations) == ["Answer", "First", "Reply"]


def lock_in_pdf(path: Path, flags: dict[int, int]) -> Path:
    """Give some annotations of the first page flags (/F), by their place in it."""
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        annotations = pdf.pages[0].obj.Annots
        for index, value in flags.items():
            annotations[index].F = value
        pdf.save(path)
    return path


def enabled(window: "PenfoldWindow", *names: str) -> list[bool]:
    actions = [window.lookup_action(name) for name in names]
    return [action is not None and action.get_enabled() for action in actions]


CHANGES = ("annotation-menu-color", "format-annotation", "reshape-annotation", "delete-annotation")


def test_a_locked_annotation_has_its_menu_greyed_out(window: "PenfoldWindow", tmp_path: Path) -> None:
    path = lock_in_pdf(make_annotated_pdf(tmp_path / "locked.pdf"), {0: 4 | LOCKED_FLAG})
    assert open_and_wait(window, path)
    assert window.document is not None
    right_click(window, 200, 710)
    highlight = annotation(window, Kind.HIGHLIGHT)
    assert window.annotation_editing.annotation is highlight
    assert enabled(window, *CHANGES, "edit-annotation-text") == [False] * 5
    window.activate_action("win.annotation-menu-color", GLib.Variant.new_string(GREEN))
    window.activate_action("win.delete-annotation")
    process_pending_events()
    assert annotation(window, Kind.HIGHLIGHT) is highlight  # Greyed out: nothing happened.
    window.annotation_editing.change_color(GREEN)  # Nor from elsewhere.
    assert annotation(window, Kind.HIGHLIGHT) is highlight
    right_click(window, 420, 640)  # The text box beside it is not locked.
    assert enabled(window, *CHANGES, "edit-annotation-text") == [True] * 5


def test_a_text_box_with_its_text_locked_is_only_kept_from_its_text(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, lock_in_pdf(make_annotated_pdf(tmp_path / "text.pdf"), {4: LOCKED_CONTENTS_FLAG}))
    right_click(window, 420, 640)
    assert window.annotation_editing.annotation is annotation(window, Kind.TEXT_BOX)
    assert enabled(window, *CHANGES, "edit-annotation-text") == [True, True, True, True, False]


def test_a_locked_reply_keeps_its_conversation_in_place(window: "PenfoldWindow", tmp_path: Path) -> None:
    path = lock_in_pdf(make_conversation_pdf(tmp_path / "conversation.pdf"), {2: LOCKED_FLAG})
    assert open_and_wait(window, path)
    right_click(window, 102, 718)
    assert window.annotation_editing.annotation is not None
    assert window.annotation_editing.annotation.text == "First"
    assert enabled(window, "annotation-menu-color", "reshape-annotation", "delete-annotation") == [False] * 3
    assert enabled(window, "open-conversation") == [True]


def test_delete_in_the_panel_keeps_those_locked(
    window: "PenfoldWindow", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert open_and_wait(window, lock_in_pdf(make_annotated_pdf(tmp_path / "locked.pdf"), {3: LOCKED_FLAG}))
    assert window.document is not None
    notices: list[str] = []
    show_toast = window.annotation_editing._show_toast

    def noted(title: str, command: "Command | None", overlay: Adw.ToastOverlay | None) -> None:
        notices.append(title)
        show_toast(title, command, overlay)

    monkeypatch.setattr(window.annotation_editing, "_show_toast", noted)
    show_notes_in_panel(window)
    assert [item.kind for item in select_all_listed(window)] == [Kind.COMMENT, Kind.TEXT_BOX]
    assert window.sidebar_control._on_delete_key(window, None)
    assert [item.kind for item in window.annotations_view.shown_annotations()] == [Kind.COMMENT]
    assert [item.kind for item in select_all_listed(window)] == [Kind.COMMENT]
    assert window.sidebar_control._on_delete_key(window, None)
    assert [item.kind for item in window.annotations_view.shown_annotations()] == [Kind.COMMENT]
    assert notices == ["Annotation deleted; 1 locked one was not", "Locked annotation: not deleted"]
    window.activate_action("win.undo")  # The text box, deleted alone.
    assert len(window.annotations_view.shown_annotations()) == 2


def test_the_rows_of_locked_annotations_have_a_red_lock(window: "PenfoldWindow", tmp_path: Path) -> None:
    assert open_and_wait(window, lock_in_pdf(make_annotated_pdf(tmp_path / "locked.pdf"), {3: LOCKED_FLAG}))
    view = show_notes_in_panel(window).annotations_view
    wait_until(lambda: len(view.bound_rows()) == 2)
    shown = {row.annotation.kind: row.lock.get_visible() for row in view.bound_rows() if row.annotation is not None}
    assert shown == {Kind.COMMENT: True, Kind.TEXT_BOX: False}


def test_a_lock_in_a_reply_shows_on_the_row_of_its_conversation(window: "PenfoldWindow", tmp_path: Path) -> None:
    path = lock_in_pdf(make_conversation_pdf(tmp_path / "conversation.pdf"), {2: LOCKED_CONTENTS_FLAG})
    assert open_and_wait(window, path)
    view = show_notes_in_panel(window).annotations_view
    wait_until(lambda: len(view.bound_rows()) == 1)
    (row,) = view.bound_rows()
    assert row.lock.get_visible()  # Also for a lock of the text alone, which only keeps the text.


def test_lock_and_unlock_are_one_edit_each(annotated_window: "PenfoldWindow") -> None:
    window = annotated_window
    assert window.document is not None
    right_click(window, 420, 640)
    box = annotation(window, Kind.TEXT_BOX)
    window.activate_action("win.lock-annotation")
    process_pending_events()
    locked = annotation(window, Kind.TEXT_BOX)
    assert (locked.locked, locked.text_locked, locked.managed) == (True, True, False)
    assert locked.changed_as_is  # Its own drawing kept.
    assert locked.flags & ~(LOCKED_FLAG | LOCKED_CONTENTS_FLAG) == box.flags
    assert window._edit_toast is None  # No notice.
    right_click(window, 420, 640)
    assert enabled(window, *CHANGES, "lock-annotation") == [False, False, False, False, True]
    window.activate_action("win.lock-annotation")  # Unlock.
    process_pending_events()
    assert annotation(window, Kind.TEXT_BOX).flags == box.flags
    assert not annotation(window, Kind.TEXT_BOX).changed_as_is  # As it was read: Poppler draws it again.
    window.activate_action("win.undo")
    assert annotation(window, Kind.TEXT_BOX).locked
    window.activate_action("win.undo")
    assert annotation(window, Kind.TEXT_BOX) is box


def annots_of(pdf: pikepdf.Pdf) -> list[pikepdf.Dictionary]:
    """The annotations of the first page of a PDF."""
    annots = pdf.pages[0].obj.Annots
    assert isinstance(annots, pikepdf.Array)
    items = [annots[index] for index in range(len(annots))]
    return [item for item in items if isinstance(item, pikepdf.Dictionary)]


def test_a_lock_of_another_program_is_saved_in_its_place(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.document.saving import save

    path = lock_in_pdf(make_annotated_pdf(tmp_path / "locked.pdf"), {3: 4 | LOCKED_FLAG})
    assert open_and_wait(window, path)
    assert window.document is not None
    right_click(window, 530, 790)
    assert window.annotation_editing.annotation is annotation(window, Kind.COMMENT)
    window.activate_action("win.lock-annotation")  # Unlock the comment.
    right_click(window, 420, 640)
    window.activate_action("win.lock-annotation")  # Lock the text box.
    process_pending_events()
    target = tmp_path / "saved.pdf"
    save(window.document.save_plan(target))
    with pikepdf.open(target) as pdf, pikepdf.open(path) as original:
        saved, read = annots_of(pdf), annots_of(original)
        assert len(saved) == len(read)
        assert (int(saved[3].F), int(saved[4].F)) == (4, LOCKED_FLAG | LOCKED_CONTENTS_FLAG)
        for index in (3, 4):  # Changed in their place, not written again by Penfold.
            assert set(saved[index].keys()) - set(read[index].keys()) <= {"/F", "/M"}
            assert str(saved[index].Contents) == str(read[index].Contents)


def test_a_comment_made_in_penfold_is_written_locked(window: "PenfoldWindow", tmp_path: Path) -> None:
    from penfold.document.annotations import new_annotation
    from penfold.document.commands.annotations import AddAnnotations
    from penfold.document.saving import save

    assert open_and_wait(window, make_pdf(tmp_path / "plain.pdf", page_count=1))
    assert window.document is not None
    made = new_annotation(Kind.COMMENT, 0, (100, 100, 120, 120), (1.0, 1.0, 0.0), "Ana", text="Mine")
    window.document.execute(AddAnnotations(window.document, [made]))
    window.annotation_editing._change_lock(made)
    assert annotation(window, Kind.COMMENT).locked
    target = tmp_path / "saved.pdf"
    save(window.document.save_plan(target))
    with pikepdf.open(target) as pdf:
        comment = next(item for item in annots_of(pdf) if item.Subtype == "/Text")
        assert int(comment.F) & (LOCKED_FLAG | LOCKED_CONTENTS_FLAG) == LOCKED_FLAG | LOCKED_CONTENTS_FLAG
