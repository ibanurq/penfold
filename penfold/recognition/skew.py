"""How crooked a scanned page is: the small turn that leaves its lines of text level, to straighten it before reading.

The page is drawn as it will be read and its ink is turned by small angles, one after another: the angle that leaves the
lines of text level is the one whose rows of pixels are most unlike their neighbours (full of ink along a line, empty
between two). First roughly, on a small picture, and then more finely, on a larger one.

A page without clear lines of text (a photo, a blank page, a page with a word or two, a page on its side) is not
straightened: turning it would only make it crooked.
"""

import itertools
import statistics

import cairo
from PIL import Image, ImageOps

# How crooked a page may be, at most, in degrees either way (a page of a book scanned open was 7.6°).
LIMIT = 15.0
# How crooked a page has to be to straighten it, in degrees: the measure is good to a few hundredths.
LEAST = 0.1
# The rough measure: on a picture this many pixels at most across and down, every this many degrees.
ROUGH_SIDE = 500
ROUGH_STEP = 0.5
# The fine measures: on a picture this many pixels at most across and down, this many steps of each size either way.
FINE_SIDE = 1200
FINE_STEPS = (0.1, 0.02)
STEPS_EITHER_WAY = 5
# How much better the best rough angle has to be than most for the page to have clear lines of text. Measured
# 2026-12-15: pages of text, 30 to 130; a page on its side, 2.9; two words, 4.1; a photo, 1.3.
CLEAR_LINES = 10.0
# The grey below which a pixel is ink, once the picture spans from black to white.
INK = 128


def straightening_angle(surface: cairo.ImageSurface) -> float:
    """How many degrees counterclockwise to turn a scanned page, drawn (RGB24), to straighten it; 0 to leave it."""
    pixels = surface.get_width(), surface.get_height()
    picture = Image.frombuffer("RGB", pixels, bytes(surface.get_data()), "raw", "BGRX", surface.get_stride())
    grey = ImageOps.grayscale(picture)
    rough = _ink(grey, ROUGH_SIDE)
    steps = round(LIMIT / ROUGH_STEP)
    scores = {step * ROUGH_STEP: _level(rough, step * ROUGH_STEP) for step in range(-steps, steps + 1)}
    best = max(scores, key=lambda angle: scores[angle])
    if scores[best] < CLEAR_LINES * statistics.median(scores.values()) or not scores[best]:
        return 0.0
    fine = _ink(grey, FINE_SIDE)
    for size in FINE_STEPS:
        tried = [best + step * size for step in range(-STEPS_EITHER_WAY, STEPS_EITHER_WAY + 1)]
        best = max((angle for angle in tried if abs(angle) <= LIMIT), key=lambda angle: _level(fine, angle))
    return round(best, 2) if abs(best) >= LEAST else 0.0


def _ink(grey: Image.Image, side: int) -> Image.Image:
    """The ink of a picture, white on black, made at most side pixels across and down."""
    small = grey.copy()
    small.thumbnail((side, side))
    return ImageOps.autocontrast(small).point(lambda value: 255 if value < INK else 0)


def _level(ink: Image.Image, angle: float) -> int:
    """How level the lines are with the ink turned some degrees counterclockwise: the more unlike its rows, the more."""
    turned = ink.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=0)
    rows = turned.resize((1, turned.height), Image.Resampling.BOX).tobytes()
    return sum((above - below) ** 2 for above, below in itertools.pairwise(rows))
