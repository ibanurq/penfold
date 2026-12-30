"""A picture of an area of a page as it is seen, to copy it or to save it: a PNG of 300 dots per inch.

The page is written alone, as saving would write it: with its turn, its annotations and the values of its form fields.
Then Poppler draws the area, in the colours of the page, whatever the night mode shows. The PNG says its resolution, so
that it has the size of the area where it is pasted.

It takes a moment: a page is written and drawn in a worker thread.
"""

import io
import math

import cairo
from gi.repository import GLib, Poppler
from PIL import Image

from penfold.document.geometry import Rectangle
from penfold.document.saving import SavePlan, save
from penfold.rendering.renderer import draw_area

# Dots per inch, as a scan or a page to print; and points per inch.
RESOLUTION = 300
POINTS_PER_INCH = 72
# The largest picture, for the area of a poster or of a drawing: over it, the resolution goes down. A side longer than
# this one, cairo cannot draw.
MAX_PIXELS = 64_000_000
MAX_SIDE = 32_767


def area_picture(plan: SavePlan, area: Rectangle) -> bytes:
    """Write a page alone (OpenDocument.page_plan) and return the PNG of an area of it, in points of it as shown.

    The file written stays, in the target of the plan: whoever asks for the picture removes it.

    Raises:
        SaveError: the page cannot be written.
        GLib.Error: Poppler cannot open what was written.
    """
    save(plan)
    uri = GLib.filename_to_uri(str(plan.target.resolve()), None)
    # It keeps the password of the PDF opened.
    document = Poppler.Document.new_from_file(uri, plan.sources[0].password or None)
    resolution = resolution_for(area)
    return _png(draw_area(document.get_page(0), area, resolution / POINTS_PER_INCH), resolution)


def resolution_for(area: Rectangle) -> float:
    """The dots per inch of the picture of an area, in points: fewer if it is very large."""
    left, top, right, bottom = area
    width, height = ((side / POINTS_PER_INCH) * RESOLUTION for side in (right - left, bottom - top))
    smaller = min(1.0, math.sqrt(MAX_PIXELS / max(width * height, 1.0)), MAX_SIDE / max(width, height, 1.0))
    return RESOLUTION * smaller


def _png(surface: cairo.ImageSurface, resolution: float) -> bytes:
    size = surface.get_width(), surface.get_height()
    picture = Image.frombuffer("RGB", size, bytes(surface.get_data()), "raw", "BGRX", surface.get_stride())
    written = io.BytesIO()
    picture.save(written, "PNG", dpi=(resolution, resolution))
    return written.getvalue()


def as_bmp(picture: bytes) -> bytes:
    """The PNG of an area as a BMP, with its resolution too."""
    written = io.BytesIO()
    with Image.open(io.BytesIO(picture), formats=["PNG"]) as opened:
        opened.save(written, "BMP", dpi=opened.info["dpi"])
    return written.getvalue()
