"""Where the pages of the document view go, for its zoom, its width and its layout; and the zoom that fits them.

The pages one under the other (Continuous) or one page or pair at a time, alone or in pairs (Two pages). Measures are
in logical pixels unless they say "points" (PDF units).
"""

import enum
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from penfold.ui.document_view import DocumentView

# Zoom limits: from 30 % to 400 %.
MIN_ZOOM = 0.3
MAX_ZOOM = 4.0
# Space around and between pages.
SIDE_MARGIN = 20
TOP_MARGIN = 15
PAGE_GAP = 12
PAIR_GAP = 14
PAIR_TOP_MARGIN = 24
# The pages shown side by side: one, or a pair (left, right) in Two pages, where a page alone leaves the other place
# empty (None).
Spread = tuple[int | None, ...]


class Fit(enum.Enum):
    """How the zoom follows the width of the viewer."""

    WIDTH = "width"
    PAGE = "page"
    MANUAL = "manual"


@dataclass(frozen=True)
class PageBox:
    """Where a page is drawn in the view, in logical pixels from the top left corner of the content."""

    page: int
    x: float
    y: float
    width: float
    height: float

    @property
    def bottom(self) -> float:
        """Lower edge."""
        return self.y + self.height


def clamp_zoom(zoom: float) -> float:
    """Keep a zoom between the limits."""
    return min(MAX_ZOOM, max(MIN_ZOOM, zoom))


class PagePlacement:
    """Where each page of a document view goes; the view asks it again when its zoom, its width or its layout change."""

    def __init__(self, view: "DocumentView") -> None:
        """No pages placed until the view has a document."""
        self._view = view
        self.boxes: list[PageBox] = []
        self.content_width = 0.0
        self.content_height = 0.0

    @property
    def _side_margin(self) -> int:
        """Room at the sides of the pages; the slides fill the screen."""
        return 0 if self._view.presenting else SIDE_MARGIN

    @property
    def _alone_margin(self) -> int:
        """Room above and below a page or pair shown alone; the slides fill the screen."""
        return 0 if self._view.presenting else PAIR_TOP_MARGIN

    @property
    def _cover_apart(self) -> bool:
        """Whether the first page is shown alone: only with two pages."""
        return self._view.two_pages and self._view.first_alone

    def spread_index(self, page: int) -> int:
        """The number of the spread a page is shown in."""
        return (page + self._cover_apart) // 2 if self._view.two_pages else page

    def spread(self, index: int) -> Spread:
        """The pages of a spread: one, or the left and right ones of a pair (None where there is none)."""
        if not self._view.two_pages:
            return (index,)
        left = 2 * index - self._cover_apart
        return tuple(page if 0 <= page < self._view.page_count else None for page in (left, left + 1))

    @property
    def _spreads(self) -> list[Spread]:
        count = self.spread_index(self._view.page_count - 1) + 1 if self._view.page_count else 0
        return [self.spread(index) for index in range(count)]

    def _shown_pages(self) -> list[int]:
        """Pages that the fitting zoom has to make room for: those of the current page's spread."""
        return [page for page in self.spread(self.spread_index(self._view.current_page)) if page is not None]

    def _slot_widths(self, spread: Spread) -> list[float]:
        """The width, in points, of each place of a spread: an empty one is as wide as the page beside it."""
        assert self._view.renderer is not None
        sizes = self._view.renderer.page_sizes
        present = next(sizes[page][0] for page in spread if page is not None)
        return [present if page is None else sizes[page][0] for page in spread]

    def fitting_zoom(self, fit: Fit) -> float:
        """Zoom that fits the current page or pair to the width, or whole, in the viewer."""
        if self._view.renderer is None:
            return self._view.zoom
        spread = self.spread(self.spread_index(self._view.current_page))
        total_width = sum(self._slot_widths(spread))
        tallest = max(self._view.renderer.page_sizes[page][1] for page in spread if page is not None)
        width = self._view.get_width() - 2 * self._side_margin - PAIR_GAP * (len(spread) - 1)
        height = self._view.get_height() - 2 * (TOP_MARGIN if self._view.continuous else self._alone_margin)
        fit_width = width / total_width
        zoom = fit_width if fit is Fit.WIDTH else min(fit_width, height / tallest)
        return clamp_zoom(zoom)

    def box(self, page: int) -> PageBox | None:
        """Where a page is placed; None if it is not (one page or pair at a time, only those shown are)."""
        return next((box for box in self.boxes if box.page == page), None)

    def layout(self) -> None:
        """Place the pages for the current zoom and width: all the spreads one under the other, or the current one."""
        if self._view.renderer is None or not self._view.page_count:
            self.boxes, self.content_width, self.content_height = [], 0.0, 0.0
            return
        if self._view.continuous:
            self._layout_spreads(self._spreads, alone=False)
        else:
            self._layout_spreads([self.spread(self.spread_index(self._view.current_page))], alone=True)

    def _layout_spreads(self, spreads: list[Spread], alone: bool) -> None:
        """Place spreads one under the other, each centred; a spread alone, also centred in the height of the viewer.

        In a pair, a page alone keeps its place, left or right, and both pages are aligned at the top.
        """
        assert self._view.renderer is not None
        sizes = self._view.renderer.page_sizes
        slots = [[width * self._view.zoom for width in self._slot_widths(spread)] for spread in spreads]
        rows = [sum(widths) + PAIR_GAP * (len(widths) - 1) for widths in slots]
        heights = [max(sizes[page][1] * self._view.zoom for page in spread if page is not None) for spread in spreads]
        self.content_width = max(self._view.get_width(), max(rows) + 2 * self._side_margin)
        if alone:
            self.content_height = max(self._view.get_height(), heights[0] + 2 * self._alone_margin)
            y = max(self._alone_margin, (self.content_height - heights[0]) / 2)
        else:
            y = float(TOP_MARGIN)
        boxes = []
        for spread, widths, row, height in zip(spreads, slots, rows, heights, strict=True):
            x = round((self.content_width - row) / 2)
            for page, width in zip(spread, widths, strict=True):
                if page is not None:
                    boxes.append(PageBox(page, x, round(y), width, sizes[page][1] * self._view.zoom))
                x += round(width + PAIR_GAP)
            y += height + PAGE_GAP
        self.boxes = boxes
        if not alone:
            self.content_height = y - PAGE_GAP + TOP_MARGIN
