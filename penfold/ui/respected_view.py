"""What Penfold does with the initial view of a PDF it opens when "Respect Initial View" is on (Preferences).

It does what the PDF asks and Penfold can show, and passes over the rest, doing as always: never an action on opening
(a script, say), nor hiding its own controls, moving or sizing its window, or reading from right to left. What the PDF
does not ask is the reader's choice, as with the preference off. The window does it (window.py); this says what.
"""

from penfold.document.document import OpenDocument
from penfold.document.initial_view import Layout, Opening, Panel, Zoom
from penfold.rendering.layout import PageLayout
from penfold.ui.document_view import Destination, Fit, LayoutTicks, clamp_zoom
from penfold.ui.sidebar import sidebar as sidebar_views

# A PDF at 100 % shows its pages at their size on a screen of 96 dots per inch, as other readers do; Penfold's zoom
# counts a dot per point (72 per inch).
ZOOM_AT_100_PERCENT = 96 / 72
PERCENT = 100
# The panel hidden, when the PDF asks for none.
NO_PANEL = ""
FITS = {Zoom.WHOLE_PAGE: Fit.PAGE, Zoom.FIT_WIDTH: Fit.WIDTH, Zoom.PERCENTAGE: Fit.MANUAL}
# Each layout as the ticks Continuous and Two Pages.
LAYOUT_TICKS = {
    Layout.SINGLE_PAGE: (False, False),
    Layout.CONTINUOUS: (True, False),
    Layout.TWO_PAGES: (False, True),
    Layout.TWO_PAGES_CONTINUOUS: (True, True),
}


def requested_layout(layout: Layout, first_alone: bool, reader: LayoutTicks) -> LayoutTicks:
    """The ticks of the layout a PDF asks for (with its first page alone or not); the reader's if it asks none.

    One page at a time or continuous, without two pages, leaves the reader's First Page Alone as it was.
    """
    ticks = LAYOUT_TICKS.get(layout)
    if ticks is None:
        return reader
    continuous, two_pages = ticks
    return continuous, two_pages, first_alone if two_pages else reader[2]


def requested_panel(panel: Panel, document: OpenDocument) -> str | None:
    """The view of the panel a PDF asks for, NO_PANEL to hide the panel, or None for the usual one.

    The usual one also when the view asked would be empty: a panel that only says there is nothing does not help.
    """
    if panel is Panel.NONE:
        return NO_PANEL
    if panel is Panel.BOOKMARKS and document.bookmarks:
        return sidebar_views.BOOKMARKS
    if panel is Panel.THUMBNAILS:
        return sidebar_views.PAGES
    if panel is Panel.ATTACHMENTS and (document.attachments or document.page_attachments):
        return sidebar_views.ATTACHMENTS
    return None


def requested_destination(opening: Opening | None, layout: PageLayout) -> Destination | None:
    """Where to open a PDF as it asks, with its pages as shown; None if it asks nowhere or its page is not shown."""
    place = None if opening is None else layout.place(opening.page, opening.top)
    if opening is None or place is None:
        return None
    page, top = place
    zoom = clamp_zoom(opening.percentage / PERCENT * ZOOM_AT_100_PERCENT)
    return Destination(page, top, FITS.get(opening.zoom), zoom)
