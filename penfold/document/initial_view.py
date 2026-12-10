"""The initial view: how a PDF asks to be shown when it is opened (ISO 32000-2, 12.2 and 12.3.2).

The panel, the page and zoom to open at, how the pages are laid out and what the reader shows of itself. Penfold reads
it to show it in "Protection and Initial View", and writes what is chosen there; read_opening gives where to open the
PDF, for when Penfold follows it.

What a PDF asks may be more than Penfold can show: a zoom that fits the height or a rectangle, some of the reader's
controls hidden and not others. Each part is written only if it was chosen differently from what the PDF had, so what
is not changed stays exactly as it was.
"""

import enum
from dataclasses import dataclass

import pikepdf

from penfold.document.destinations import DESTINATION_LENGTH, destination_top, explicit_destination
from penfold.document.pdf_values import name, number

# The zoom the dialogue shows when none is asked, and the one a page at 100 % is written with (a factor of 1).
DEFAULT_PERCENTAGE = 100
# The zooms that can be chosen, as a percentage: most readers allow up to 6400 %.
PERCENTAGE_RANGE = (10, 6400)
PERCENT = 100
# The reader's toolbars, menus and window controls, hidden all together (12.2, Table 147).
HIDE_KEYS = ("/HideToolbar", "/HideMenubar", "/HideWindowUI")
DISPLAY_TITLE_KEY = "/DisplayDocTitle"
# The panel shown when leaving full screen.
NON_FULL_SCREEN_KEY = "/NonFullScreenPageMode"
FULL_SCREEN = "FullScreen"
# Where the zoom is in an /XYZ destination: [page /XYZ left top zoom].
XYZ_ZOOM = 4


class Panel(enum.Enum):
    """The panel shown with the pages; its value is the PDF's name for it (/PageMode).

    Not set, the PDF asks for none: the reader's own is shown. The panel of layers, which Penfold does not have, is read
    as not set (and kept if not changed).
    """

    NOT_SET = ""
    NONE = "UseNone"
    BOOKMARKS = "UseOutlines"
    THUMBNAILS = "UseThumbs"
    ATTACHMENTS = "UseAttachments"


class Zoom(enum.Enum):
    """The zoom to open at."""

    NOT_SET = enum.auto()
    """The reader's own."""
    WHOLE_PAGE = enum.auto()
    FIT_WIDTH = enum.auto()
    PERCENTAGE = enum.auto()


class Layout(enum.Enum):
    """How the pages are laid out (/PageLayout)."""

    NOT_SET = enum.auto()
    SINGLE_PAGE = enum.auto()
    CONTINUOUS = enum.auto()
    TWO_PAGES = enum.auto()
    TWO_PAGES_CONTINUOUS = enum.auto()


TWO_PAGE_LAYOUTS = frozenset({Layout.TWO_PAGES, Layout.TWO_PAGES_CONTINUOUS})
# Each /PageLayout as a layout and whether the cover goes apart (the first page alone, on the right).
PAGE_LAYOUTS = {
    "SinglePage": (Layout.SINGLE_PAGE, False),
    "OneColumn": (Layout.CONTINUOUS, False),
    "TwoPageLeft": (Layout.TWO_PAGES, False),
    "TwoPageRight": (Layout.TWO_PAGES, True),
    "TwoColumnLeft": (Layout.TWO_PAGES_CONTINUOUS, False),
    "TwoColumnRight": (Layout.TWO_PAGES_CONTINUOUS, True),
}
# The destinations that show a whole page, or the whole width of a page, at the zoom that fits it.
WHOLE_PAGE_FITS = frozenset({"Fit", "FitB"})
WIDTH_FITS = frozenset({"FitH", "FitBH"})
# Those that fit the height of a page, which Penfold opens showing the whole page, the closest it has.
HEIGHT_FITS = frozenset({"FitV", "FitBV"})


@dataclass(frozen=True)
class InitialView:
    """What a PDF asks a reader to show when it is opened.

    Attributes:
        panel: the panel shown with the pages (out of full screen, if full_screen).
        full_screen: open in full screen.
        page: the page to open at, by its source index (sources.py); None for the first page.
        zoom: the zoom to open at.
        percentage: the zoom as a percentage, when zoom is PERCENTAGE.
        layout: how the pages are laid out.
        separate_cover: with two pages side by side, the first one alone, as a cover.
        hide_reader_controls: hide the reader's toolbars, menus and window controls.
        show_title: show the document's title instead of its file name.
    """

    panel: Panel = Panel.NOT_SET
    full_screen: bool = False
    page: int | None = None
    zoom: Zoom = Zoom.NOT_SET
    percentage: int = DEFAULT_PERCENTAGE
    layout: Layout = Layout.NOT_SET
    separate_cover: bool = False
    hide_reader_controls: bool = False
    show_title: bool = False

    @property
    def page_mode(self) -> tuple[Panel, bool]:
        """The panel and full screen: written together, as /PageMode and /NonFullScreenPageMode."""
        return self.panel, self.full_screen

    @property
    def opening(self) -> tuple[int | None, Zoom, int | None]:
        """The page and the zoom: written together, as the /OpenAction destination."""
        return self.page, self.zoom, self.percentage if self.zoom is Zoom.PERCENTAGE else None

    @property
    def page_layout(self) -> str | None:
        """The /PageLayout name of the layout, with or without its cover apart; None when not set."""
        for layout_name, (layout, cover) in PAGE_LAYOUTS.items():
            if layout is self.layout and cover == (self.separate_cover and layout in TWO_PAGE_LAYOUTS):
                return layout_name
        return None


@dataclass(frozen=True)
class Opening:
    """Where a PDF asks to be opened, as Penfold shows it ("Respect Initial View").

    Attributes:
        page: the page, by its source index (sources.py).
        top: the height to show, in points from the top of the unturned page; None for the start of the page.
        zoom: the zoom; one that fits the height of the page is shown as the whole page.
        percentage: the zoom as a percentage, when zoom is PERCENTAGE.
    """

    page: int
    top: float | None = None
    zoom: Zoom = Zoom.NOT_SET
    percentage: int = DEFAULT_PERCENTAGE


def read_opening(pdf: pikepdf.Pdf) -> Opening | None:
    """Where the PDF asks to be opened: a destination, also by name or in a go-to action; None if it asks nowhere.

    Never an action of any other kind (a script, say): Penfold does not run them.
    """
    destination = _requested_destination(pdf)
    page = None if destination is None else _page_index(pdf, destination[0])
    if destination is None or page is None:
        return None
    zoom, percentage = _zoom(destination, WHOLE_PAGE_FITS | HEIGHT_FITS)
    return Opening(page=page, top=destination_top(pdf, destination, page), zoom=zoom, percentage=percentage)


def read_initial_view(pdf: pikepdf.Pdf) -> InitialView:
    """Read the initial view a PDF asks for; what Penfold cannot show is read as not set."""
    root = pdf.Root
    preferences = _preferences(pdf)
    mode = name(root.get("/PageMode"))
    full_screen = mode == FULL_SCREEN
    panel_name = name(preferences.get(NON_FULL_SCREEN_KEY)) if full_screen else mode
    layout, cover = PAGE_LAYOUTS.get(name(root.get("/PageLayout")), (Layout.NOT_SET, False))
    page, zoom, percentage = _read_opening(pdf)
    return InitialView(
        panel=next((panel for panel in Panel if panel.value == panel_name), Panel.NOT_SET),
        full_screen=full_screen,
        page=page,
        zoom=zoom,
        percentage=percentage,
        layout=layout,
        separate_cover=cover,
        hide_reader_controls=all(_is_true(preferences.get(key)) for key in HIDE_KEYS),
        show_title=_is_true(preferences.get(DISPLAY_TITLE_KEY)),
    )


def _is_true(value: object) -> bool:
    """Whether a PDF value is the boolean true (pikepdf reads booleans as Python's)."""
    return value is True


def _preferences(pdf: pikepdf.Pdf) -> pikepdf.Dictionary:
    preferences = pdf.Root.get("/ViewerPreferences")
    return preferences if isinstance(preferences, pikepdf.Dictionary) else pikepdf.Dictionary()


def _read_opening(pdf: pikepdf.Pdf) -> tuple[int | None, Zoom, int]:
    """The page (its index in the PDF) and the zoom the PDF opens at; a zoom Penfold cannot show is read as not set."""
    destination = _requested_destination(pdf)
    if destination is None:
        return None, Zoom.NOT_SET, DEFAULT_PERCENTAGE
    return _page_index(pdf, destination[0]), *_zoom(destination, WHOLE_PAGE_FITS)


def _zoom(destination: pikepdf.Array, whole_page_fits: frozenset[str]) -> tuple[Zoom, int]:
    """The zoom of a destination, and its percentage; whole_page_fits are the kinds shown as the whole page."""
    kind = name(destination[1])
    if kind in whole_page_fits:
        return Zoom.WHOLE_PAGE, DEFAULT_PERCENTAGE
    if kind in WIDTH_FITS:
        return Zoom.FIT_WIDTH, DEFAULT_PERCENTAGE
    factor = number(destination[XYZ_ZOOM]) if kind == "XYZ" and len(destination) > XYZ_ZOOM else None
    if factor is not None and factor > 0:
        return Zoom.PERCENTAGE, round(factor * PERCENT)
    return Zoom.NOT_SET, DEFAULT_PERCENTAGE


def _page_index(pdf: pikepdf.Pdf, target: object) -> int | None:
    """The index of the page a destination leads to; None if it is not a page of the PDF."""
    return next((index for index, page in enumerate(pdf.pages) if _same_object(page.obj, target)), None)


def _open_action(pdf: pikepdf.Pdf) -> object:
    """What the PDF does when it is opened, taken out of a go-to action: a destination, if it is one."""
    action = pdf.Root.get("/OpenAction")
    if isinstance(action, pikepdf.Dictionary) and name(action.get("/S")) == "GoTo":
        return action.get("/D")
    return action


def _requested_destination(pdf: pikepdf.Pdf) -> pikepdf.Array | None:
    """The destination the PDF opens at, alone or in a go-to action, given as such or by its name."""
    return explicit_destination(pdf, _open_action(pdf))


def _opening_destination(pdf: pikepdf.Pdf) -> pikepdf.Array | None:
    """The explicit destination the PDF opens at, alone or in a go-to action: a page and how to show it.

    None for anything else (no destination, a named one, another action): a named one belongs to the PDF's names,
    which other destinations share.
    """
    action = _open_action(pdf)
    return action if isinstance(action, pikepdf.Array) and len(action) >= DESTINATION_LENGTH else None


def _same_object(first: object, second: object) -> bool:
    """Whether two objects are the same indirect object of the PDF (a page, for example)."""
    return (
        isinstance(first, pikepdf.Object)
        and isinstance(second, pikepdf.Object)
        and first.is_indirect
        and second.is_indirect
        and first.objgen == second.objgen
    )


def keep_opening_page(pdf: pikepdf.Pdf) -> None:
    """Point the destination the PDF opens at to its first page if its page is no longer in the PDF (deleted)."""
    destination = _opening_destination(pdf)
    if destination is None or not isinstance(destination[0], pikepdf.Dictionary) or not len(pdf.pages):
        return
    if not any(_same_object(page.obj, destination[0]) for page in pdf.pages):
        destination[0] = pdf.pages[0].obj


def write_initial_view(
    pdf: pikepdf.Pdf, read: InitialView, chosen: InitialView, pages: dict[int, pikepdf.Page]
) -> None:
    """Write in a PDF the parts of the initial view chosen differently from what was read.

    Args:
        pdf: the PDF being saved, with its pages already in place.
        read: the initial view as it was read from the PDF opened.
        chosen: the initial view chosen.
        pages: the pages of the PDF by their source index, to find the page to open at.
    """
    if chosen.page_mode != read.page_mode:
        _write_page_mode(pdf, chosen)
    if chosen.opening != read.opening:
        _write_opening(pdf, chosen, pages)
    if chosen.page_layout != read.page_layout:
        _set_or_remove(
            pdf.Root, "/PageLayout", None if chosen.page_layout is None else pikepdf.Name("/" + chosen.page_layout)
        )
    if chosen.hide_reader_controls != read.hide_reader_controls:
        for key in HIDE_KEYS:
            _set_preference(pdf, key, True if chosen.hide_reader_controls else None)
    if chosen.show_title != read.show_title:
        _set_preference(pdf, DISPLAY_TITLE_KEY, True if chosen.show_title else None)


def _write_page_mode(pdf: pikepdf.Pdf, view: InitialView) -> None:
    """Write the panel and full screen; a panel not set is written as nothing."""
    panel = None if view.panel is Panel.NOT_SET else pikepdf.Name("/" + view.panel.value)
    if view.full_screen:
        pdf.Root.PageMode = pikepdf.Name("/" + FULL_SCREEN)
        # The norm leaves attachments out of this one; a reader that does not know it shows no panel.
        _set_preference(pdf, NON_FULL_SCREEN_KEY, panel)
    else:
        _set_or_remove(pdf.Root, "/PageMode", panel)
        _set_preference(pdf, NON_FULL_SCREEN_KEY, None)


def _write_opening(pdf: pikepdf.Pdf, view: InitialView, pages: dict[int, pikepdf.Page]) -> None:
    """Write the destination to open at; with neither a page nor a zoom, none: the first page at the reader's zoom."""
    if view.page is None and view.zoom is Zoom.NOT_SET:
        _set_or_remove(pdf.Root, "/OpenAction", None)
        return
    page = pages.get(view.page) if view.page is not None else None
    target = (pdf.pages[0] if page is None else page).obj
    destination: list[object]
    if view.zoom is Zoom.WHOLE_PAGE:
        destination = [target, pikepdf.Name.Fit]
    elif view.zoom is Zoom.FIT_WIDTH:
        destination = [target, pikepdf.Name.FitH, None]
    else:
        factor = view.percentage / PERCENT if view.zoom is Zoom.PERCENTAGE else None
        destination = [target, pikepdf.Name.XYZ, None, None, factor]
    pdf.Root.OpenAction = pikepdf.Array(destination)


def _set_preference(pdf: pikepdf.Pdf, key: str, value: object) -> None:
    """Set or remove a viewer preference, removing the preferences once none is left."""
    preferences = pdf.Root.get("/ViewerPreferences")
    if not isinstance(preferences, pikepdf.Dictionary):
        if value is None:
            return
        pdf.Root.ViewerPreferences = pikepdf.Dictionary()
        preferences = pdf.Root.ViewerPreferences
    _set_or_remove(preferences, key, value)
    if not len(preferences.keys()):
        del pdf.Root.ViewerPreferences


def _set_or_remove(dictionary: pikepdf.Object, key: str, value: object) -> None:
    if value is None:
        if key in dictionary:
            del dictionary[key]
    else:
        dictionary[key] = value
