"""Rendering pages in the background."""

from collections.abc import Iterator
from pathlib import Path

import cairo
import pikepdf
import pytest
from gi.repository import Gdk, Poppler

from penfold.document.annotations import Kind
from penfold.document.commands.annotations import DeleteAnnotations
from penfold.document.document import OpenDocument
from penfold.document.pages import Page
from penfold.rendering import renderer as renderer_module
from penfold.rendering.poppler_sources import DrawnAnnotation, PopplerSources
from penfold.rendering.renderer import MAX_WHOLE_PAGE_PIXELS, TILE_SIZE, Renderer, TileGrid, TileKey, grid, round_scale
from tests.gtk_helpers import wait_until
from tests.sample_pdfs import make_pdf, make_pdf_with_video, source_spans

A4 = (595.0, 842.0)


def make_black_square_pdf(path: Path) -> Path:
    """One A4 page, white, with a black square in its top left quarter."""
    surface = cairo.PDFSurface(str(path), *A4)
    context = cairo.Context(surface)
    context.rectangle(0, 0, A4[0] / 2, A4[1] / 2)
    context.fill()
    surface.finish()
    return path


@pytest.fixture
def renderer(tmp_path: Path) -> Iterator[Renderer]:
    page_renderer = Renderer(source_spans(make_black_square_pdf(tmp_path / "square.pdf")), worker_count=2)
    yield page_renderer
    page_renderer.close()


def test_small_pages_are_one_tile() -> None:
    page_grid = grid(A4, 1.0)
    assert (page_grid.width, page_grid.height, page_grid.columns, page_grid.rows) == (595, 842, 1, 1)


def test_large_pages_are_cut_in_tiles() -> None:
    page_grid = grid(A4, 8.0)
    assert page_grid.width * page_grid.height > MAX_WHOLE_PAGE_PIXELS
    assert page_grid.tile_size == TILE_SIZE
    assert (page_grid.columns, page_grid.rows) == (5, 7)
    assert page_grid.tile_rectangle(4, 6) == (4096, 6144, 4760 - 4096, 6736 - 6144)


def test_tile_rectangles_cover_the_page_without_overlapping() -> None:
    tiles = TileGrid(2500, 1100, 1024)
    area = sum(
        width * height
        for column in range(tiles.columns)
        for row in range(tiles.rows)
        for _x, _y, width, height in [tiles.tile_rectangle(column, row)]
    )
    assert area == 2500 * 1100


def test_almost_equal_scales_share_their_tiles() -> None:
    assert round_scale(1.234561) == round_scale(1.234559)


def draw(renderer: Renderer, key: TileKey) -> None:
    """Ask for one tile and wait until it is drawn."""
    renderer.request({key: 0})
    wait_until(lambda: renderer.texture(key) is not None)


def test_reads_the_page_sizes(renderer: Renderer) -> None:
    assert renderer.page_sizes == [A4]


def test_draws_the_requested_tile_in_the_background(renderer: Renderer) -> None:
    key = TileKey(0, 0, 0.5)
    rendered: list[int] = []
    renderer.connect("tile-rendered", lambda _renderer, page: rendered.append(page))
    assert renderer.texture(key) is None
    renderer.request({key: 0})
    wait_until(lambda: renderer.texture(key) is not None)
    texture = renderer.texture(key)
    assert texture is not None
    assert (texture.get_width(), texture.get_height()) == (298, 421)
    assert rendered == [0]


def brightness_at_corners(renderer: Renderer, key: TileKey) -> dict[str, bool]:
    """Draw a tile and tell which of its corners are dark."""
    draw(renderer, key)
    texture = renderer.texture(key)
    assert texture is not None
    width, height = texture.get_width(), texture.get_height()
    pixels, stride = Gdk.TextureDownloader.new(texture).download_bytes()
    data = pixels.get_data()
    assert data is not None
    corners = {"top left": (10, 10), "top right": (width - 10, 10), "bottom left": (10, height - 10)}
    return {name: data[y * stride + x * 4] < 20 for name, (x, y) in corners.items()}


def test_draws_the_page_content(renderer: Renderer) -> None:
    assert brightness_at_corners(renderer, TileKey(0, 0, 0.25)) == {
        "top left": True,
        "top right": False,
        "bottom left": False,
    }


def test_draws_turned_pages(renderer: Renderer) -> None:
    key = TileKey(0, 90, 0.25)
    assert renderer.key_grid(key).width == 211
    assert brightness_at_corners(renderer, key) == {"top left": False, "top right": True, "bottom left": False}
    assert brightness_at_corners(renderer, TileKey(0, 270, 0.25))["bottom left"]


def test_pages_are_asked_for_by_their_position(renderer: Renderer) -> None:
    renderer.set_pages([Page(0, rotation=90)], renderer.sources)
    assert renderer.page_sizes == [(A4[1], A4[0])]
    assert renderer.tile_key(0, 0.5) == TileKey(0, 90, 0.5)


def test_closest_textures_stand_in_while_drawing(renderer: Renderer) -> None:
    renderer.request({TileKey(0, 0, 0.5): 0})
    wait_until(lambda: renderer.texture(TileKey(0, 0, 0.5)) is not None)
    stand_ins = renderer.closest_textures(0, 0.75)
    assert [key for key, _texture in stand_ins] == [TileKey(0, 0, 0.5)]


def test_cache_forgets_the_oldest_tiles(renderer: Renderer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(renderer_module, "CACHE_LIMIT_BYTES", 300 * 430 * 4)
    first, second = TileKey(0, 0, 0.5), TileKey(0, 0, 0.49)
    for key in (first, second):
        draw(renderer, key)
    assert renderer.texture(first) is None
    assert renderer.texture(second) is not None


def test_draws_the_pages_of_a_pdf_added_later(tmp_path: Path) -> None:
    spans = source_spans(make_pdf(tmp_path / "blank.pdf", page_count=2), make_black_square_pdf(tmp_path / "square.pdf"))
    page_renderer = Renderer(spans[:1], worker_count=1)
    try:
        assert len(page_renderer.page_sizes) == 2
        page_renderer.set_pages([Page(2), Page(0)], spans)
        assert page_renderer.sources == spans
        key = page_renderer.tile_key(0, 0.25)
        assert key == TileKey(2, 0, 0.25)
        assert brightness_at_corners(page_renderer, key)["top left"]
        assert not brightness_at_corners(page_renderer, page_renderer.tile_key(1, 0.25))["top left"]
    finally:
        page_renderer.close()


def test_draws_a_merged_document(tmp_path: Path) -> None:
    from penfold.document.document import OpenDocument, PdfToMerge

    paths = [make_black_square_pdf(tmp_path / "square.pdf"), make_pdf(tmp_path / "blank.pdf", page_count=2)]
    document = OpenDocument.merge(
        [PdfToMerge(path) for path in paths],
        tmp_path / "merged.pdf",
        bookmark_per_file=False,
        keep_bookmarks=False,
        respect_permissions=True,
    )
    page_renderer = Renderer(document.sources.spans, worker_count=1)
    try:
        assert len(page_renderer.page_sizes) == 3  # the PDF without pages it is built on adds none
        assert brightness_at_corners(page_renderer, page_renderer.tile_key(0, 0.25))["top left"]
    finally:
        page_renderer.close()
        document.close()


def make_annotated_pdf(path: Path) -> Path:
    """The black square page with annotations, the last a black square at the bottom right.

    Before it, a note and its pop-up window, and a freehand drawing Poppler cannot read (it has no strokes).
    """
    make_black_square_pdf(path)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        note = pdf.make_indirect(
            pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Text, Rect=[0, 0, 1, 1])
        )
        popup = pdf.make_indirect(
            pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Popup, Rect=[0, 0, 1, 1], Parent=note)
        )
        square = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Annot,
                Subtype=pikepdf.Name.Square,
                Rect=[400, 50, 580, 250],
                C=pikepdf.Array([0, 0, 0]),
                IC=pikepdf.Array([0, 0, 0]),
                BS=pikepdf.Dictionary(W=1),
            )
        )
        broken = pdf.make_indirect(
            pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Ink, Rect=[0, 0, 9, 9])
        )
        pdf.pages[0].obj.Annots = pdf.make_indirect(pikepdf.Array([popup, note, broken, square]))
        pdf.save(path)
    return path


def dark_at(renderer: Renderer, key: TileKey, point: tuple[int, int]) -> bool:
    texture = renderer.texture(key)
    assert texture is not None
    pixels, stride = Gdk.TextureDownloader.new(texture).download_bytes()
    data = pixels.get_data()
    assert data is not None
    return data[point[1] * stride + point[0] * 4] < 20


def test_annotations_penfold_draws_instead_are_left_out(tmp_path: Path) -> None:
    document = OpenDocument.open(make_annotated_pdf(tmp_path / "annotated.pdf"))
    square = next(annotation for annotation in document.annotations if annotation.kind is Kind.RECTANGLE)
    assert square.drawn_place == 0  # The first square: the broken drawing, which Poppler skips, does not count.
    page_renderer = Renderer(document.sources.spans, worker_count=2)
    key, bottom_right = TileKey(0, 0, 0.5), (245, 340)
    try:
        draw(page_renderer, key)
        assert dark_at(page_renderer, key, bottom_right)
        document.execute(DeleteAnnotations(document, [square]))
        page_renderer.hide_annotations(document.replaced_annotations)
        assert page_renderer.texture(key) is None
        assert page_renderer.closest_textures(0, 0.5)  # The old drawing stands in meanwhile.
        draw(page_renderer, key)
        assert not dark_at(page_renderer, key, bottom_right)
        document.undo()
        page_renderer.hide_annotations(document.replaced_annotations)
        draw(page_renderer, key)
        assert dark_at(page_renderer, key, bottom_right)
    finally:
        page_renderer.close()


def grey_at(renderer: Renderer, key: TileKey, point: tuple[int, int]) -> bool:
    texture = renderer.texture(key)
    assert texture is not None
    pixels, stride = Gdk.TextureDownloader.new(texture).download_bytes()
    data = pixels.get_data()
    assert data is not None
    return data[point[1] * stride + point[0] * 4] < 200


def test_an_annotation_poppler_has_no_type_for_is_left_out(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf_with_video(tmp_path / "video.pdf"))
    video = document.annotations[0]
    assert (video.name, video.pdf_rect) == ("", (100.0, 500.0, 300.0, 600.0))
    page_renderer = Renderer(document.sources.spans, worker_count=2)
    key, inside = TileKey(0, 0, 0.5), (100, 146)  # Its picture is grey.
    try:
        draw(page_renderer, key)
        assert grey_at(page_renderer, key, inside)
        document.execute(DeleteAnnotations(document, [video]))
        page_renderer.hide_annotations(document.replaced_annotations)
        draw(page_renderer, key)
        assert not grey_at(page_renderer, key, inside)  # Found by its rectangle: Poppler does not know rich media.
        document.undo()
        page_renderer.hide_annotations(document.replaced_annotations)
        draw(page_renderer, key)
        assert grey_at(page_renderer, key, inside)
    finally:
        page_renderer.close()


def make_alike_annotations_pdf(path: Path) -> Path:
    """A page cut 50 points from its left and 30 from its bottom, with annotations hard to tell apart.

    Two squares with the same name, at (10, 10) and (20, 20); and two circles and a square without one, all three at
    (300, 300); each 10 points wide, with its own colour (red, green, blue, black and grey).
    """
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=A4)
    pdf.pages[0].obj.CropBox = pikepdf.Array([50, 30, 550, 800])

    def annotation(subtype: str, corner: int, color: list[float], name: str = "") -> pikepdf.Dictionary:
        found = pikepdf.Dictionary(
            Type=pikepdf.Name.Annot,
            Subtype=pikepdf.Name(f"/{subtype}"),
            Rect=pikepdf.Array([corner + 10, corner + 10, corner, corner]),
            C=pikepdf.Array(color),
        )
        if name:
            found.NM = pikepdf.String(name)
        return pdf.make_indirect(found)

    pdf.pages[0].obj.Annots = pdf.make_indirect(
        pikepdf.Array(
            [
                annotation("Square", 10, [1, 0, 0], "twin"),
                annotation("Square", 20, [0, 1, 0], "twin"),
                annotation("Circle", 300, [0, 0, 1]),
                annotation("Square", 300, [0, 0, 0]),
                annotation("Circle", 300, [0.5, 0.5, 0.5]),
            ]
        )
    )
    pdf.save(path)
    return path


@pytest.mark.parametrize(
    ("drawn", "color"),
    [
        (DrawnAnnotation("Square", 1, "twin", (20.0, 20.0, 30.0, 30.0)), (0.0, 1.0, 0.0)),  # The name is not unique.
        (DrawnAnnotation("Square", 0, "", (300.0, 300.0, 310.0, 310.0)), (0.0, 0.0, 0.0)),  # The only square there.
        (DrawnAnnotation("Circle", 1, "", (300.0, 300.0, 310.0, 310.0)), (0.5, 0.5, 0.5)),  # The second circle there.
        (DrawnAnnotation("Circle", 0, "", None), (0.0, 0.0, 1.0)),  # Without a rectangle, the first circle.
        (DrawnAnnotation("Square", 0, "", (0.0, 0.0, 1.0, 1.0)), (1.0, 0.0, 0.0)),  # No rectangle like it.
    ],
)
def test_annotations_are_found_by_name_then_rectangle_then_place(
    tmp_path: Path, drawn: DrawnAnnotation, color: tuple[float, float, float]
) -> None:
    spans = source_spans(make_alike_annotations_pdf(tmp_path / "alike.pdf"))  # Written once, before Poppler opens it.
    sources = PopplerSources(lambda: spans)
    sources.hide_annotations(0, [drawn])
    annotations = [mapping.annot for mapping in sources.page(0).get_annot_mapping()]
    hidden = [annotation for annotation in annotations if annotation.get_flags() & Poppler.AnnotFlag.HIDDEN]
    assert len(hidden) == 1
    found = hidden[0].get_color()
    assert found is not None
    assert (found.red / 65535, found.green / 65535, found.blue / 65535) == pytest.approx(color, abs=0.01)


RED, BLUE, GREEN = (255, 0, 0), (0, 0, 255), (0, 255, 0)
FIRST, SECOND, THIRD = (50, 700, 250, 780), (50, 500, 250, 580), (50, 300, 250, 380)


def make_form_drawn(path: Path, *widgets: tuple[str, tuple[int, ...]], rotate: int = 0) -> Path:
    """A page with the widgets of a form, each with its drawing: a field in red, a signature in blue, a button in green.

    Each is told by what it is ("field", "signature" or "button") and its rectangle.
    """
    kinds = {
        "field": (pikepdf.Name.Tx, RED),
        "signature": (pikepdf.Name.Sig, BLUE),
        "button": (pikepdf.Name.Btn, GREEN),
    }
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=A4)
    made = []
    for number, (what, rect) in enumerate(widgets):
        kind, color = kinds[what]
        paint = b"%d %d %d rg 0 0 200 80 re f" % tuple(part // 255 for part in color)
        drawing = pdf.make_stream(paint, Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Form, BBox=[0, 0, 200, 80])
        entries = pikepdf.Dictionary(
            Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget, FT=kind, F=4, Rect=pikepdf.Array(rect)
        )
        entries.T, entries.AP = pikepdf.String(f"{what}{number}"), pikepdf.Dictionary(N=drawing)
        if what == "button":
            entries.Ff = 1 << 16
        made.append(pdf.make_indirect(entries))
    page = pdf.pages[0].obj
    page.Annots, page.Rotate = pikepdf.Array(made), rotate
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=pikepdf.Array(made))
    pdf.save(path)
    return path


def colors_drawn(renderer: Renderer, key: TileKey) -> set[tuple[int, int, int]]:
    """Draw a tile and return which of the three colours it has."""
    draw(renderer, key)
    texture = renderer.texture(key)
    assert texture is not None
    pixels, _stride = Gdk.TextureDownloader.new(texture).download_bytes()
    data = pixels.get_data()
    assert data is not None
    found = {data[place : place + 3] for place in range(0, len(data), 4)}
    return {color for color in (RED, BLUE, GREEN) if bytes(reversed(color)) in found}


@pytest.mark.parametrize("rotate", [0, 90])
@pytest.mark.parametrize("turn", [0, 180])
def test_signatures_and_buttons_are_drawn_and_the_fields_to_fill_in_are_not(
    tmp_path: Path, rotate: int, turn: int
) -> None:
    path = make_form_drawn(
        tmp_path / "form.pdf", ("field", FIRST), ("signature", SECOND), ("button", THIRD), rotate=rotate
    )
    document = OpenDocument.open(path)
    page_renderer = Renderer(document.sources.spans, worker_count=2)
    key = TileKey(0, turn, 0.25)
    try:
        assert [field.name for field in document.form_fields] == ["field0"]
        assert colors_drawn(page_renderer, key) == {RED, BLUE, GREEN}
        page_renderer.hide_fields(document.form_fields)
        assert page_renderer.texture(key) is None
        assert colors_drawn(page_renderer, key) == {BLUE, GREEN}
        # Hiding other annotations does not bring the fields back.
        page_renderer.hide_annotations([])
        page_renderer.hide_annotations(document.annotations)
        assert colors_drawn(page_renderer, key) == {BLUE, GREEN}
    finally:
        page_renderer.close()
        document.close()


@pytest.mark.parametrize(
    "widgets",
    [
        [("field", FIRST), ("signature", FIRST)],
        [("signature", FIRST), ("field", FIRST)],
        [("signature", (0, 0)), ("signature", FIRST), ("field", FIRST)],  # The first is broken: Poppler skips it.
    ],
    ids=["field first", "signature first", "after a broken one"],
)
def test_a_field_in_the_very_place_of_a_signature_is_told_from_it(
    widgets: list[tuple[str, tuple[int, ...]]], tmp_path: Path
) -> None:
    document = OpenDocument.open(make_form_drawn(tmp_path / "form.pdf", *widgets))
    page_renderer = Renderer(document.sources.spans, worker_count=1)
    try:
        page_renderer.hide_fields(document.form_fields)
        assert colors_drawn(page_renderer, TileKey(0, 0, 0.25)) == {BLUE}
    finally:
        page_renderer.close()
        document.close()


def test_a_source_read_from_a_new_version_is_drawn_again(tmp_path: Path) -> None:
    blank = source_spans(make_pdf(tmp_path / "blank.pdf", page_count=1))
    square = source_spans(make_black_square_pdf(tmp_path / "square.pdf"))
    page_renderer = Renderer(blank, worker_count=1)
    key = TileKey(0, 0, 0.25)
    try:
        assert not brightness_at_corners(page_renderer, key)["top left"]
        page_renderer.set_pages([Page(0)], square)
        assert page_renderer.sources == square
        assert page_renderer.texture(key) is None
        assert page_renderer.closest_textures(0, 0.25)  # The old drawing stands in meanwhile.
        assert brightness_at_corners(page_renderer, key)["top left"]
    finally:
        page_renderer.close()


def test_the_pages_of_a_new_version_are_measured_again(tmp_path: Path) -> None:
    # A page read turned has the turn as its own in its new version (text_layers.py): it is shown wider than it was.
    turned = make_pdf(tmp_path / "turned.pdf", page_count=1)
    with pikepdf.open(turned, allow_overwriting_input=True) as pdf:
        pdf.pages[0].Rotate = 90
        pdf.save(turned)
    page_renderer = Renderer(source_spans(make_pdf(tmp_path / "page.pdf", page_count=1)), worker_count=1)
    try:
        width, height = page_renderer.page_sizes[0]
        page_renderer.set_pages([Page(0)], source_spans(turned))
        assert page_renderer.page_sizes == [(height, width)]
        assert page_renderer.key_grid(TileKey(0, 0, 1.0)) == grid((height, width), 1.0)
    finally:
        page_renderer.close()


def test_poppler_opens_a_new_version_and_leaves_out_its_annotations_again(tmp_path: Path) -> None:
    first = make_annotated_pdf(tmp_path / "first.pdf")
    second = make_annotated_pdf(tmp_path / "second.pdf")
    spans = source_spans(first)
    sources = PopplerSources(lambda: spans)
    document = OpenDocument.open(first)
    try:
        square = next(annotation for annotation in document.annotations if annotation.kind is Kind.RECTANGLE)
        drawn = DrawnAnnotation(square.subtype, 0, square.name, square.pdf_rect)
        sources.hide_annotations(0, [drawn])
        before = sources.document(0)[0]
        spans = source_spans(second)
        sources.hide_annotations(0, [drawn])
        after = sources.document(0)[0]
        assert after is not before
        hidden = [
            mapping.annot
            for mapping in after.get_page(0).get_annot_mapping()
            if mapping.annot.get_flags() & Poppler.AnnotFlag.HIDDEN
        ]
        assert len(hidden) == 1
    finally:
        document.close()
