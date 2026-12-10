"""The initial view: read from the PDF, changed as an edit and written on saving, only where it was changed."""

import dataclasses
from collections.abc import Callable
from pathlib import Path

import pikepdf
import pytest

from penfold.document.commands.pages import DeletePages, MovePages
from penfold.document.commands.protection import ChangeProtectionAndView
from penfold.document.document import OpenDocument, PdfToMerge
from penfold.document.history import Change
from penfold.document.initial_view import InitialView, Layout, Opening, Panel, Zoom, read_initial_view, read_opening
from penfold.document.saving import save
from tests.sample_pdfs import make_pdf

PAGE_COUNT = 4


def make_viewed_pdf(path: Path, change: Callable[[pikepdf.Pdf], None]) -> Path:
    """A PDF of four pages, with its initial view set by a function."""
    make_pdf(path, PAGE_COUNT)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        change(pdf)
        pdf.save(path)
    return path


def read_back(path: Path) -> InitialView:
    with pikepdf.open(path) as pdf:
        return read_initial_view(pdf)


def save_over(document: OpenDocument, target: Path | None = None) -> pikepdf.Pdf:
    plan = document.save_plan(target)
    save(plan)
    document.mark_saved(plan)
    return pikepdf.open(plan.target)


def opening_page(pdf: pikepdf.Pdf) -> int:
    """The position of the page the PDF opens at."""
    target = pdf.Root.OpenAction[0]
    return next(index for index, page in enumerate(pdf.pages) if page.obj.objgen == target.objgen)


def test_a_pdf_without_one_asks_for_nothing(tmp_path: Path) -> None:
    assert read_back(make_pdf(tmp_path / "plain.pdf")) == InitialView()


def test_reads_everything_penfold_shows(tmp_path: Path) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.PageMode = pikepdf.Name.UseThumbs
        pdf.Root.PageLayout = pikepdf.Name.TwoColumnRight
        pdf.Root.OpenAction = pikepdf.Array([pdf.pages[2].obj, pikepdf.Name.XYZ, None, None, 1.25])
        pdf.Root.ViewerPreferences = pikepdf.Dictionary(
            HideToolbar=True, HideMenubar=True, HideWindowUI=True, DisplayDocTitle=True
        )

    assert read_back(make_viewed_pdf(tmp_path / "viewed.pdf", ask)) == InitialView(
        panel=Panel.THUMBNAILS,
        page=2,
        zoom=Zoom.PERCENTAGE,
        percentage=125,
        layout=Layout.TWO_PAGES_CONTINUOUS,
        separate_cover=True,
        hide_reader_controls=True,
        show_title=True,
    )


def test_full_screen_keeps_its_panel_apart(tmp_path: Path) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.PageMode = pikepdf.Name.FullScreen
        pdf.Root.ViewerPreferences = pikepdf.Dictionary(NonFullScreenPageMode=pikepdf.Name.UseOutlines)

    view = read_back(make_viewed_pdf(tmp_path / "full.pdf", ask))
    assert (view.full_screen, view.panel) == (True, Panel.BOOKMARKS)


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        (lambda page: [page, pikepdf.Name.Fit], (1, Zoom.WHOLE_PAGE)),
        (lambda page: [page, pikepdf.Name.FitB], (1, Zoom.WHOLE_PAGE)),
        (lambda page: [page, pikepdf.Name.FitH, 700], (1, Zoom.FIT_WIDTH)),
        (lambda page: [page, pikepdf.Name.FitBH, None], (1, Zoom.FIT_WIDTH)),
        (lambda page: [page, pikepdf.Name.FitV, None], (1, Zoom.NOT_SET)),
        (lambda page: [page, pikepdf.Name.XYZ, 0, 800, 0], (1, Zoom.NOT_SET)),
        (
            lambda page: pikepdf.Dictionary(S=pikepdf.Name.GoTo, D=pikepdf.Array([page, pikepdf.Name.Fit])),
            (1, Zoom.WHOLE_PAGE),
        ),
        (lambda _page: pikepdf.String("chapter"), (None, Zoom.NOT_SET)),
    ],
)
def test_reads_the_page_and_zoom_it_opens_at(
    tmp_path: Path, action: Callable[[pikepdf.Object], object], expected: tuple[int | None, Zoom]
) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        made = action(pdf.pages[1].obj)
        pdf.Root.OpenAction = pikepdf.Array(made) if isinstance(made, list) else made

    view = read_back(make_viewed_pdf(tmp_path / "opening.pdf", ask))
    assert (view.page, view.zoom) == expected


def test_no_panel_is_told_apart_from_a_panel_not_set(tmp_path: Path) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.PageMode = pikepdf.Name.UseNone

    assert read_back(make_viewed_pdf(tmp_path / "none.pdf", ask)).panel is Panel.NONE
    assert read_back(make_pdf(tmp_path / "plain.pdf")).panel is Panel.NOT_SET


def test_no_panel_is_written_and_a_panel_not_set_is_not(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf"))
    document.execute(ChangeProtectionAndView(document, view=InitialView(panel=Panel.NONE)))
    with save_over(document) as pdf:
        assert pdf.Root.PageMode == pikepdf.Name.UseNone
    document.execute(ChangeProtectionAndView(document, view=InitialView(panel=Panel.NOT_SET)))
    with save_over(document) as pdf:
        assert "/PageMode" not in pdf.Root


def test_the_panel_of_layers_is_read_as_not_set_and_kept(tmp_path: Path) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.PageMode = pikepdf.Name.UseOC

    document = OpenDocument.open(make_viewed_pdf(tmp_path / "layers.pdf", ask))
    assert document.initial_view.panel is Panel.NOT_SET
    chosen = dataclasses.replace(document.initial_view, layout=Layout.CONTINUOUS)
    document.execute(ChangeProtectionAndView(document, view=chosen))
    with save_over(document) as pdf:
        assert pdf.Root.PageMode == pikepdf.Name.UseOC


def name_chapter(pdf: pikepdf.Pdf, destination: list[object]) -> None:
    """Give a destination the name "chapter", in the names of the PDF."""
    pdf.Root.Names = pikepdf.Dictionary(Dests=pikepdf.Dictionary(Names=pikepdf.Array(["chapter", destination])))


def test_a_named_destination_to_open_at_shows_its_page(tmp_path: Path) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        name_chapter(pdf, [pdf.pages[2].obj, pikepdf.Name.FitH, 500])
        pdf.Root.OpenAction = pikepdf.Dictionary(S=pikepdf.Name.GoTo, D=pikepdf.String("chapter"))

    view = read_back(make_viewed_pdf(tmp_path / "named.pdf", ask))
    assert (view.page, view.zoom) == (2, Zoom.FIT_WIDTH)


def read_opening_of(path: Path) -> Opening | None:
    with pikepdf.open(path) as pdf:
        return read_opening(pdf)


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        (lambda pdf: [pdf.pages[1].obj, pikepdf.Name.Fit], Opening(1, None, Zoom.WHOLE_PAGE)),
        (lambda pdf: [pdf.pages[1].obj, pikepdf.Name.FitV, 20], Opening(1, None, Zoom.WHOLE_PAGE)),
        (lambda pdf: [pdf.pages[1].obj, pikepdf.Name.FitBV, None], Opening(1, None, Zoom.WHOLE_PAGE)),
        (lambda pdf: [pdf.pages[1].obj, pikepdf.Name.FitH, 692], Opening(1, 150, Zoom.FIT_WIDTH)),
        (lambda pdf: [pdf.pages[2].obj, pikepdf.Name.XYZ, 0, 592, 1.5], Opening(2, 250, Zoom.PERCENTAGE, 150)),
        (lambda pdf: [pdf.pages[2].obj, pikepdf.Name.XYZ, None, None, None], Opening(2, None, Zoom.NOT_SET)),
        (lambda pdf: [pdf.pages[3].obj, pikepdf.Name.FitR, 10, 300, 200, 492], Opening(3, 350, Zoom.NOT_SET)),
        (
            lambda pdf: pikepdf.Dictionary(S=pikepdf.Name.GoTo, D=pikepdf.Array([pdf.pages[1].obj, pikepdf.Name.Fit])),
            Opening(1, None, Zoom.WHOLE_PAGE),
        ),
        (lambda _pdf: pikepdf.Dictionary(S=pikepdf.Name.JavaScript, JS=pikepdf.String("app.alert(1)")), None),
        (lambda _pdf: pikepdf.String("missing"), None),
        (lambda _pdf: [pikepdf.Dictionary(Type=pikepdf.Name.Page), pikepdf.Name.Fit], None),
    ],
)
def test_reads_where_to_open_as_penfold_shows_it(
    tmp_path: Path, action: Callable[[pikepdf.Pdf], object], expected: Opening | None
) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        made = action(pdf)
        pdf.Root.OpenAction = pikepdf.Array(made) if isinstance(made, list) else made

    assert read_opening_of(make_viewed_pdf(tmp_path / "opening.pdf", ask)) == expected


def test_reads_a_named_destination_to_open_at(tmp_path: Path) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        name_chapter(pdf, [pdf.pages[3].obj, pikepdf.Name.XYZ, None, 692, 2])
        pdf.Root.OpenAction = pikepdf.Name("/chapter")

    assert read_opening_of(make_viewed_pdf(tmp_path / "named.pdf", ask)) == Opening(3, 150, Zoom.PERCENTAGE, 200)


def test_a_pdf_that_asks_nowhere_has_no_opening(tmp_path: Path) -> None:
    assert read_opening_of(make_pdf(tmp_path / "plain.pdf")) is None


def test_controls_partly_hidden_are_read_as_shown(tmp_path: Path) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.ViewerPreferences = pikepdf.Dictionary(HideToolbar=True)

    assert not read_back(make_viewed_pdf(tmp_path / "partly.pdf", ask)).hide_reader_controls


def test_changing_it_is_an_edit_that_can_be_undone(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf"))
    changes: list[Change] = []
    document.add_listener(changes.append)
    chosen = InitialView(panel=Panel.BOOKMARKS)
    document.execute(ChangeProtectionAndView(document, view=chosen))
    assert document.initial_view == chosen
    assert document.is_modified
    assert changes == [Change.INITIAL_VIEW]
    document.undo()
    assert document.initial_view == InitialView()
    assert not document.is_modified


def test_everything_chosen_is_written_and_read_back(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf", PAGE_COUNT))
    chosen = InitialView(
        panel=Panel.ATTACHMENTS,
        page=3,
        zoom=Zoom.PERCENTAGE,
        percentage=150,
        layout=Layout.TWO_PAGES,
        separate_cover=True,
        hide_reader_controls=True,
        show_title=True,
    )
    document.execute(ChangeProtectionAndView(document, view=chosen))
    save_over(document).close()
    assert read_back(document.path) == chosen


@pytest.mark.parametrize(
    ("zoom", "written"),
    [
        (Zoom.WHOLE_PAGE, ["/Fit"]),
        (Zoom.FIT_WIDTH, ["/FitH", None]),
        (Zoom.NOT_SET, ["/XYZ", None, None, None]),
    ],
)
def test_each_zoom_is_written_as_its_destination(tmp_path: Path, zoom: Zoom, written: list[object]) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf", PAGE_COUNT))
    document.execute(ChangeProtectionAndView(document, view=InitialView(page=2, zoom=zoom)))
    with save_over(document) as pdf:
        destination = pdf.Root.OpenAction
        assert [str(destination[1]), *[destination[index] for index in range(2, len(destination))]] == written
        assert opening_page(pdf) == 2


def test_full_screen_writes_its_panel_for_when_it_is_left(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf"))
    document.execute(ChangeProtectionAndView(document, view=InitialView(panel=Panel.THUMBNAILS, full_screen=True)))
    with save_over(document) as pdf:
        assert pdf.Root.PageMode == pikepdf.Name.FullScreen
        assert pdf.Root.ViewerPreferences.NonFullScreenPageMode == pikepdf.Name.UseThumbs


def test_setting_everything_back_leaves_nothing_behind(tmp_path: Path) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.PageMode = pikepdf.Name.FullScreen
        pdf.Root.PageLayout = pikepdf.Name.SinglePage
        pdf.Root.OpenAction = pikepdf.Array([pdf.pages[1].obj, pikepdf.Name.Fit])
        pdf.Root.ViewerPreferences = pikepdf.Dictionary(
            NonFullScreenPageMode=pikepdf.Name.UseOutlines,
            HideToolbar=True,
            HideMenubar=True,
            HideWindowUI=True,
            DisplayDocTitle=True,
        )

    document = OpenDocument.open(make_viewed_pdf(tmp_path / "viewed.pdf", ask))
    document.execute(ChangeProtectionAndView(document, view=InitialView()))
    with save_over(document) as pdf:
        for key in ("/PageMode", "/PageLayout", "/OpenAction", "/ViewerPreferences"):
            assert key not in pdf.Root


def test_what_was_not_changed_is_kept_exactly(tmp_path: Path) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.OpenAction = pikepdf.Array([pdf.pages[1].obj, pikepdf.Name.FitV, 20])
        pdf.Root.ViewerPreferences = pikepdf.Dictionary(HideToolbar=True, Direction=pikepdf.Name.R2L)

    document = OpenDocument.open(make_viewed_pdf(tmp_path / "odd.pdf", ask))
    chosen = dataclasses.replace(document.initial_view, layout=Layout.CONTINUOUS, show_title=True)
    document.execute(ChangeProtectionAndView(document, view=chosen))
    with save_over(document) as pdf:
        assert pdf.Root.PageLayout == pikepdf.Name.OneColumn
        assert [pdf.Root.OpenAction[1], pdf.Root.OpenAction[2]] == [pikepdf.Name.FitV, 20]
        assert opening_page(pdf) == 1
        preferences = pdf.Root.ViewerPreferences
        assert preferences.Direction == pikepdf.Name.R2L
        assert [bool(preferences.HideToolbar), bool(preferences.DisplayDocTitle)] == [True, True]
        assert "/HideMenubar" not in preferences


def test_the_page_to_open_at_follows_its_page(tmp_path: Path) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.OpenAction = pikepdf.Array([pdf.pages[1].obj, pikepdf.Name.Fit])

    document = OpenDocument.open(make_viewed_pdf(tmp_path / "viewed.pdf", ask))
    document.execute(MovePages(document, [1], PAGE_COUNT))
    with save_over(document) as pdf:
        assert opening_page(pdf) == PAGE_COUNT - 1


def test_a_deleted_page_to_open_at_gives_way_to_the_first_page(tmp_path: Path) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.OpenAction = pikepdf.Array([pdf.pages[1].obj, pikepdf.Name.Fit])

    document = OpenDocument.open(make_viewed_pdf(tmp_path / "viewed.pdf", ask))
    document.execute(DeletePages(document, [1]))
    with save_over(document) as pdf:
        assert opening_page(pdf) == 0
        assert pdf.Root.OpenAction[1] == pikepdf.Name.Fit
        assert len(pdf.pages) == PAGE_COUNT - 1


def test_a_chosen_page_that_was_deleted_gives_way_to_the_first_page(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf", PAGE_COUNT))
    document.execute(ChangeProtectionAndView(document, view=InitialView(page=2, zoom=Zoom.WHOLE_PAGE)))
    document.execute(DeletePages(document, [2]))
    with save_over(document) as pdf:
        assert opening_page(pdf) == 0


def test_extracted_pages_take_the_initial_view(tmp_path: Path) -> None:
    document = OpenDocument.open(make_pdf(tmp_path / "plain.pdf", PAGE_COUNT))
    document.execute(
        ChangeProtectionAndView(document, view=InitialView(panel=Panel.THUMBNAILS, page=3, zoom=Zoom.FIT_WIDTH))
    )
    plan = document.extract_plan([2, 3], tmp_path / "extracted.pdf")
    save(plan)
    with pikepdf.open(plan.target) as pdf:
        assert pdf.Root.PageMode == pikepdf.Name.UseThumbs
        assert opening_page(pdf) == 1


def test_a_merged_document_asks_for_nothing_until_chosen(tmp_path: Path) -> None:
    def ask(pdf: pikepdf.Pdf) -> None:
        pdf.Root.PageMode = pikepdf.Name.UseThumbs

    viewed = make_viewed_pdf(tmp_path / "viewed.pdf", ask)
    document = OpenDocument.merge(
        [PdfToMerge(viewed)],
        tmp_path / "merged.pdf",
        bookmark_per_file=False,
        keep_bookmarks=False,
        respect_permissions=True,
    )
    assert document.initial_view == InitialView()
    with save_over(document) as pdf:
        assert "/PageMode" not in pdf.Root
