"""What is drawn behind the welcome page: a marker pen, a pencil, a paper clip and a sheet that come in from its edges.

They must not delay the window when Penfold starts: it is painted first without them, and they appear right after.
"""

import functools
from collections.abc import Iterator
from contextlib import contextmanager
from typing import NamedTuple

from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk

from penfold.ui.view_drawing import rgba

# The drawings are made for a page of this size, in pixels; in another one they grow or shrink with it, up to a point.
PAGE_SIZE = (1280, 815)
SMALLEST, LARGEST = 0.72, 1.7
# What is left for the text at each side of the middle of the page, in pixels. In a narrow window, the drawings go out
# through the edges instead of getting under it.
ROOM_FOR_TEXT = 250

# In light style the paper is white, which would not be seen on the page without its edges. They and the shades are the
# color of the text, this opaque. An edge is two lines (their width and opacity), half of each under the paper.
EDGES = ((5, 0.035), (2, 0.08))
SHADE = 0.06
# In dark style everything is white, this opaque: a little lighter than the page, without edges.
DARK_PAPER, DARK_SHADE = 0.045, 0.035
# The wire of the paper clip: its width, that of its edge at each side, and the opacity of the edge.
WIRE_WIDTH, WIRE_EDGE_WIDTH, WIRE_EDGE = 8, 1.5, 0.1
DARK_WIRE_WIDTH, DARK_WIRE = 9, 0.07


class Cutout(NamedTuple):
    """Something that looks cut out of paper: its outlines and what is shaded on them, as SVG paths."""

    outlines: tuple[str, ...]
    shades: str


def _line_of_text(top: int, end: int) -> str:
    return f"M72,{top} H{end} a10,10 0 0 1 0,20 H72 a10,10 0 0 1 0,-20 Z"


# The pens point to the right, with their tip at 0,0, and are long enough to reach the edge of any window.
MARKER_TIP = "M-40,-24 L-8,-17 Q-1,-15 -3,-8 L-12,16 Q-14,22 -21,22 L-40,24 Z"
MARKER = Cutout(
    outlines=(
        MARKER_TIP,
        "M-46,-32 Q-40,-32 -40,-26 V26 Q-40,32 -46,32 C-76,34 -84,66 -116,66 "
        "H-1600 V-66 H-116 C-84,-66 -76,-34 -46,-32 Z",
    ),
    shades=f"{MARKER_TIP} M-196,-66 V66 H-1600 V-66 Z",
)
PENCIL = Cutout(
    outlines=("M0,0 L-92,-33 H-1600 V33 H-92 Z",),
    shades="M0,0 L-30,-10.8 Q-24,0 -30,10.8 Z M-92,-33 Q-82,-22 -92,-11 Q-80,0 -92,11 Q-82,22 -92,33 H-1600 V-33 Z",
)
# Its top left corner is at 0,0.
SHEET = Cutout(
    outlines=("M26,0 H494 Q520,0 520,26 V760 H0 V26 Q0,0 26,0 Z",),
    shades=" ".join(
        _line_of_text(top, end)
        for top, end in ((72, 230), (146, 440), (206, 440), (266, 350), (370, 440), (430, 440), (490, 300), (580, 440))
    ),
)
# The line its wire follows.
CLIP = "M14,46 V128 A17,17 0 0 0 48,128 V28 A27,27 0 0 0 -6,28 V138 A38,38 0 0 0 70,138 V46"


class WelcomeBackground(Gtk.Widget):
    """The drawings, so faint that they do not take the eye from what the page asks for."""

    __gtype_name__ = "PenfoldWelcomeBackground"

    def __init__(self) -> None:
        """Make the background, empty until the window has been painted once."""
        super().__init__()
        self._window_painted = False

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        """Draw everything, but not the first time: then the window comes first."""
        if not self._window_painted:
            GLib.idle_add(self._on_window_painted)
            return
        manager = Adw.StyleManager.get_default()
        # Whoever asks the system for more contrast wants nothing faint on the screen.
        if not manager.get_high_contrast():
            append_drawings(snapshot, self.get_width(), self.get_height(), self.get_color(), dark=manager.get_dark())

    def _on_window_painted(self) -> bool:
        """Draw from now on, unless the page is on its way out because Penfold was started with a PDF."""
        stack = self.get_ancestor(Gtk.Stack)
        shown = stack.get_visible_child() if isinstance(stack, Gtk.Stack) else None
        if shown is None or self.is_ancestor(shown):
            self._window_painted = True
            self.queue_draw()
        return GLib.SOURCE_REMOVE


def append_drawings(snapshot: Gtk.Snapshot, width: int, height: int, text_color: Gdk.RGBA, *, dark: bool) -> None:
    """Draw everything around the middle of a page of this size."""
    scale = min(max(min(width / PAGE_SIZE[0], height / PAGE_SIZE[1]), SMALLEST), LARGEST)
    left = min(0.215 * width, width / 2 - ROOM_FOR_TEXT)
    right = max(0.7 * width, width / 2 + ROOM_FOR_TEXT)
    placed = functools.partial(_placed, snapshot, scale)
    with placed(left, 0.25 * height, turned=-18):
        _append_cutout(snapshot, MARKER, text_color, dark=dark)
    with placed(left - 40 * scale, 0.53 * height, turned=-56):
        _append_cutout(snapshot, PENCIL, text_color, dark=dark)
    with placed(right, 0.7 * height, turned=-38):
        _append_cutout(snapshot, SHEET, text_color, dark=dark)
    with placed(max(0.8 * width, width / 2 + ROOM_FOR_TEXT + 40), 0.1 * height, turned=38):
        _append_clip(snapshot, text_color, dark=dark)


@contextmanager
def _placed(snapshot: Gtk.Snapshot, scale: float, x: float, y: float, *, turned: float) -> Iterator[None]:
    """Draw with 0,0 at a point of the page, turned these degrees and at this scale."""
    snapshot.save()
    snapshot.translate(Graphene.Point().init(x, y))
    snapshot.rotate(turned)
    snapshot.scale(scale, scale)
    yield
    snapshot.restore()


def _append_cutout(snapshot: Gtk.Snapshot, cutout: Cutout, text_color: Gdk.RGBA, *, dark: bool) -> None:
    for outline in cutout.outlines:
        if not dark:
            for width, opacity in EDGES:
                snapshot.append_stroke(_path(outline), _line(width), _faint(text_color, opacity))
        snapshot.append_fill(_path(outline), Gsk.FillRule.WINDING, _white(DARK_PAPER if dark else 1))
    shade = _white(DARK_SHADE) if dark else _faint(text_color, SHADE)
    snapshot.append_fill(_path(cutout.shades), Gsk.FillRule.WINDING, shade)


def _append_clip(snapshot: Gtk.Snapshot, text_color: Gdk.RGBA, *, dark: bool) -> None:
    if dark:
        snapshot.append_stroke(_path(CLIP), _line(DARK_WIRE_WIDTH), _white(DARK_WIRE))
    else:
        snapshot.append_stroke(_path(CLIP), _line(WIRE_WIDTH + 2 * WIRE_EDGE_WIDTH), _faint(text_color, WIRE_EDGE))
        snapshot.append_stroke(_path(CLIP), _line(WIRE_WIDTH), _white(1))


@functools.cache
def _path(text: str) -> Gsk.Path:
    path = Gsk.Path.parse(text)
    assert path is not None
    return path


@functools.cache
def _line(width: float) -> Gsk.Stroke:
    line = Gsk.Stroke.new(width)
    line.set_line_cap(Gsk.LineCap.ROUND)
    line.set_line_join(Gsk.LineJoin.ROUND)
    return line


def _white(opacity: float) -> Gdk.RGBA:
    return rgba((1, 1, 1, opacity))


def _faint(color: Gdk.RGBA, opacity: float) -> Gdk.RGBA:
    return rgba((color.red, color.green, color.blue, opacity))
