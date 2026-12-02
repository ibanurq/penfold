"""Clouds: shapes whose line is a row of bumps (a cloudy border effect, /BE << /S /C /I 1 >>, 12.5.4).

The standard does not say how the bumps are drawn: Penfold draws them as another program does. Along each side of the
polygon, circles of the same size have their centres on the outline: one on each vertex, and as many between as fit
the side at about the bump spacing, so that each side has a whole number of them, evenly spaced. Each circle overlaps
its two neighbours; each bump is the part of its circle outside them, from where it crosses the one before to where
it crosses the one after, on the outside of the polygon. The bumps meet there, in a point (cloud_bumps).

The bumps are as small as those of the other program with a line of 1 point, and grow with the line: twice as big with
the thickest of Penfold's lines (bump_spacing). Bumps that would go backwards or hardly forwards (at an inward corner,
where the circles before and after cover this one) are left out, and their neighbours meet instead.

A rectangle's go round its four corners (rectangle_bumps). An ellipse has no vertices: the centres of its bumps are
evenly spaced along it, by length, at about the bump spacing (ellipse_bumps), each taken as a vertex of a polygon round
which the bumps go as round any other.

Points are in points of the page, as those of the annotations: the same whether the page is measured from its top or
its bottom, since the outside of the polygon is found from the way it goes round.
"""

import math
from dataclasses import dataclass
from itertools import pairwise

Point = tuple[float, float]
# What PDF 2.0 says a polygon drawn as a cloud is (/IT), and the size of the bumps Penfold writes (/I in /BE): the
# small ones (1; 2 is bigger).
CLOUD_INTENT = "PolygonCloud"
CLOUD_INTENSITY = 1
# The distance between the centres of the bumps with a line of 1 point, in points, and how much more for each point
# wider, as a share of it: with a line of 4 points, the thickest, twice as far.
BUMP_SPACING = 6.9
BUMP_GROWTH = 1 / 3
# The radius of the bumps' circles, as a share of their spacing: more than half, so that neighbours overlap.
BUMP_RADIUS = 1 / 1.6
# How much the spacing may stretch on a short side, to keep a whole number of bumps on it: less than twice the radius,
# so that neighbours still overlap.
MOST_STRETCH = 1.2
# A bump that turns less than this, in radians, is almost hidden by its neighbours (at an inward corner): it is left
# out, or they would reach up to it in a thin stalk.
LEAST_SWEEP = math.radians(45)
# Vertices closer than this, in points, are one: a side needs a length to go along.
SAME_POINT = 1e-6
FULL_TURN = 2 * math.pi
# How many points an ellipse is measured by, to space its bumps evenly along it; and the fewest bumps round one.
ELLIPSE_STEPS = 720
FEWEST_ELLIPSE_BUMPS = 3


@dataclass(frozen=True)
class Bump:
    """An arc of a circle: its centre, its radius, the angle it starts at and how far it turns (negative: backwards).

    Angles are in radians from the x axis towards the y axis, as the points are measured.
    """

    centre: Point
    radius: float
    start: float
    sweep: float

    @property
    def end(self) -> float:
        """The angle it ends at."""
        return self.start + self.sweep

    def point(self, angle: float) -> Point:
        """The point of its circle at an angle."""
        x, y = self.centre
        return x + self.radius * math.cos(angle), y + self.radius * math.sin(angle)


def bump_spacing(line_width: float) -> float:
    """The distance between the centres of the bumps of a cloud with a line this wide."""
    return BUMP_SPACING * (1 + (line_width - 1) * BUMP_GROWTH)


def cloud_reach(line_width: float) -> float:
    """How far outside its outline a cloud with a line this wide draws, at most: its bumps and half its line."""
    return bump_spacing(line_width) * BUMP_RADIUS + line_width / 2


def cloud_bumps(vertices: tuple[Point, ...], line_width: float) -> tuple[Bump, ...]:
    """The bumps of a cloud through its vertices, in order round it, each from where the one before ends.

    None if its vertices are all in one point (nothing to go round).
    """
    corners = _distinct(vertices)
    if len(corners) < 2:  # noqa: PLR2004 (a side needs two ends)
        return ()
    spacing = bump_spacing(line_width)
    turn = 1 if _signed_area(corners) >= 0 else -1
    sides = list(pairwise((*corners, corners[0])))
    normals = [_outward(start, end, turn) for start, end in sides]
    centres: list[Point] = []
    outwards: list[float] = []  # The way out of the polygon from each centre, as an angle.
    for index, (start, end) in enumerate(sides):
        along = _along(start, end, spacing)
        centres += along
        outwards.append(_corner_outward(normals[index - 1], normals[index], sides[index - 1]))
        outwards += [math.atan2(normals[index][1], normals[index][0])] * (len(along) - 1)
    radius = spacing * BUMP_RADIUS
    while True:
        crossings = [_crossing(first, second, radius, turn) for first, second in pairwise((*centres, centres[0]))]
        bumps = [
            _bump(centre, radius, outward, (crossings[index - 1], crossings[index]), turn)
            for index, (centre, outward) in enumerate(zip(centres, outwards, strict=True))
        ]
        kept = [index for index, bump in enumerate(bumps) if bump is not None]
        if len(kept) == len(bumps) or len(kept) < 2:  # noqa: PLR2004 (two bumps still go round)
            return tuple(bump for bump in bumps if bump is not None)
        # Those that would go backwards, or hardly forwards, are left out, and their neighbours meet instead.
        centres, outwards = [centres[index] for index in kept], [outwards[index] for index in kept]


def rectangle_bumps(corners: tuple[float, float, float, float], line_width: float) -> tuple[Bump, ...]:
    """The bumps of a cloudy rectangle (x and y of a corner, then of the opposite one), from the first corner.

    They go round it as round a polygon of its four corners, first along the side from the first corner to the second's
    x, as a rectangle's line is drawn (from its bottom left corner, going right).
    """
    first_x, first_y, second_x, second_y = corners
    return cloud_bumps(((first_x, first_y), (second_x, first_y), (second_x, second_y), (first_x, second_y)), line_width)


def ellipse_bumps(corners: tuple[float, float, float, float], line_width: float) -> tuple[Bump, ...]:
    """The bumps of a cloudy ellipse, the one a rectangle holds (x and y of a corner, then of the opposite one).

    Their centres are evenly spaced along it, by length, as near the bump spacing as a whole number of them allows.
    None if it has no length to go round.
    """
    return cloud_bumps(_along_ellipse(corners, bump_spacing(line_width)), line_width)


def _along_ellipse(corners: tuple[float, float, float, float], spacing: float) -> tuple[Point, ...]:
    """Points evenly spaced along an ellipse, by length, about spacing apart, from its point on the x axis's side."""
    first_x, first_y, second_x, second_y = corners
    centre_x, centre_y = (first_x + second_x) / 2, (first_y + second_y) / 2
    radius_x, radius_y = abs(second_x - first_x) / 2, abs(second_y - first_y) / 2
    points = [
        (centre_x + radius_x * math.cos(angle), centre_y + radius_y * math.sin(angle))
        for angle in (FULL_TURN * step / ELLIPSE_STEPS for step in range(ELLIPSE_STEPS))
    ]
    lengths = [math.dist(first, second) for first, second in pairwise((*points, points[0]))]
    total = sum(lengths)
    if total <= SAME_POINT:
        return ()
    count = max(FEWEST_ELLIPSE_BUMPS, round(total / spacing))
    spaced: list[Point] = []
    index, walked = 0, 0.0
    for step in range(count):
        wanted = total * step / count
        while index < ELLIPSE_STEPS - 1 and walked + lengths[index] < wanted:
            walked += lengths[index]
            index += 1
        (start_x, start_y), (end_x, end_y) = points[index], points[(index + 1) % ELLIPSE_STEPS]
        share = (wanted - walked) / lengths[index] if lengths[index] > SAME_POINT else 0.0
        spaced.append((start_x + (end_x - start_x) * share, start_y + (end_y - start_y) * share))
    return tuple(spaced)


def _bump(centre: Point, radius: float, outward: float, crossings: tuple[Point, Point], turn: int) -> Bump | None:
    """The bump of a circle from where it crosses the one before to where it crosses the one after, on the outside.

    None if it would go backwards (the crossing after is behind the one before, round from the way out, outward) or
    hardly forwards (LEAST_SWEEP).
    """
    start = _angle(centre, crossings[0])
    behind = _wrapped(start - outward) * turn
    ahead = _wrapped(_angle(centre, crossings[1]) - outward) * turn
    return Bump(centre, radius, start, (ahead - behind) * turn) if ahead - behind >= LEAST_SWEEP else None


def _distinct(vertices: tuple[Point, ...]) -> tuple[Point, ...]:
    """The vertices without those in the same point as the one before (the last, as the first)."""
    kept: list[Point] = []
    for vertex in vertices:
        if not kept or math.dist(vertex, kept[-1]) > SAME_POINT:
            kept.append(vertex)
    while len(kept) > 1 and math.dist(kept[-1], kept[0]) <= SAME_POINT:
        kept.pop()
    return tuple(kept)


def _along(start: Point, end: Point, spacing: float) -> list[Point]:
    """The centres of the bumps of a side, from its start (included) to its end (left for the next side)."""
    length = math.dist(start, end)
    count = max(1, round(length / spacing), math.ceil(length / (spacing * MOST_STRETCH)))
    (start_x, start_y), (end_x, end_y) = start, end
    return [
        (start_x + (end_x - start_x) * step / count, start_y + (end_y - start_y) * step / count)
        for step in range(count)
    ]


def _signed_area(corners: tuple[Point, ...]) -> float:
    """Twice the area of a polygon, positive if it goes round from the x axis towards the y axis."""
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in pairwise((*corners, corners[0])))


def _outward(start: Point, end: Point, turn: int) -> Point:
    """Across the way from a point to another, to the outside of a polygon that goes round as turn says: 1 long."""
    (start_x, start_y), (end_x, end_y) = start, end
    length = math.dist(start, end)
    return (end_y - start_y) / length * turn, -(end_x - start_x) / length * turn


def _corner_outward(before: Point, after: Point, side_before: tuple[Point, Point]) -> float:
    """The way out of a polygon at a vertex, as an angle: between those of its two sides.

    Where the polygon turns right back (the tip of a spike), the way the side before was going.
    """
    x, y = before[0] + after[0], before[1] + after[1]
    if math.hypot(x, y) <= SAME_POINT:
        (start_x, start_y), (end_x, end_y) = side_before
        x, y = end_x - start_x, end_y - start_y
    return math.atan2(y, x)


def _crossing(first: Point, second: Point, radius: float, turn: int) -> Point:
    """Where the circles of two neighbouring bumps cross, on the outside of a polygon that goes round as turn says."""
    distance = math.dist(first, second)
    height = math.sqrt(max(0.0, radius * radius - (distance / 2) ** 2))
    across_x, across_y = _outward(first, second, turn)
    return (first[0] + second[0]) / 2 + across_x * height, (first[1] + second[1]) / 2 + across_y * height


def _angle(centre: Point, point: Point) -> float:
    return math.atan2(point[1] - centre[1], point[0] - centre[0])


def _wrapped(angle: float) -> float:
    """An angle as the same turn between minus half a turn and half a turn."""
    return (angle + math.pi) % FULL_TURN - math.pi
