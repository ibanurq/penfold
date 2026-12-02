"""The bumps of a cloud: round its vertices, outside it, as big as its line says."""

import math
from itertools import pairwise

import pytest

from penfold.document.clouds import (
    BUMP_RADIUS,
    LEAST_SWEEP,
    Bump,
    bump_spacing,
    cloud_bumps,
    cloud_reach,
    ellipse_bumps,
)

Point = tuple[float, float]
# A polygon with four corners, none square, and sides of different lengths; and one with an inward corner.
SHAPE = ((100.0, 100.0), (220.0, 110.0), (200.0, 190.0), (110.0, 170.0))
NOTCHED = ((100.0, 100.0), (200.0, 100.0), (200.0, 180.0), (150.0, 120.0), (100.0, 180.0))


def inside(vertices: tuple[Point, ...], point: Point) -> bool:
    """Whether a point is inside a polygon (even-odd: none of these cross themselves)."""
    x, y = point
    crossings = 0
    for (first_x, first_y), (second_x, second_y) in pairwise((*vertices, vertices[0])):
        if (first_y > y) != (second_y > y) and x < first_x + (y - first_y) * (second_x - first_x) / (
            second_y - first_y
        ):
            crossings += 1
    return crossings % 2 == 1


def distance_to_outline(vertices: tuple[Point, ...], point: Point) -> float:
    found = math.inf
    for (start_x, start_y), (end_x, end_y) in pairwise((*vertices, vertices[0])):
        length = (end_x - start_x) ** 2 + (end_y - start_y) ** 2
        along = ((point[0] - start_x) * (end_x - start_x) + (point[1] - start_y) * (end_y - start_y)) / length
        along = min(1.0, max(0.0, along))
        found = min(found, math.dist(point, (start_x + along * (end_x - start_x), start_y + along * (end_y - start_y))))
    return found


def points_of(bump: Bump, count: int = 12) -> list[Point]:
    return [bump.point(bump.start + bump.sweep * step / count) for step in range(count + 1)]


def test_the_bumps_go_round_one_after_another() -> None:
    bumps = cloud_bumps(SHAPE, 1.0)
    for before, after in pairwise((*bumps, bumps[0])):
        assert after.point(after.start) == pytest.approx(before.point(before.end))  # They meet in a point.
    assert all(bump.radius == pytest.approx(bump_spacing(1.0) * BUMP_RADIUS) for bump in bumps)


def test_they_are_outside_the_polygon_and_no_farther_than_its_reach() -> None:
    for vertices in (SHAPE, SHAPE[::-1], NOTCHED, NOTCHED[::-1]):  # Whichever way it goes round.
        for bump in cloud_bumps(vertices, 1.0):
            for point in points_of(bump):
                assert not inside(vertices, point) or distance_to_outline(vertices, point) < 1e-6
                assert distance_to_outline(vertices, point) <= cloud_reach(1.0) - 0.5 + 1e-6  # Half the line too.


def test_measured_from_the_top_they_are_the_same_turned_upside_down() -> None:
    upside_down = tuple((x, -y) for x, y in SHAPE)
    bumps, turned = cloud_bumps(SHAPE, 1.0), cloud_bumps(upside_down, 1.0)
    flipped = [value for x, y in (bump.centre for bump in bumps) for value in (x, -y)]
    assert flipped == pytest.approx([value for bump in turned for value in bump.centre])
    assert [-bump.sweep for bump in bumps] == pytest.approx([bump.sweep for bump in turned])


def test_each_vertex_has_a_bump_and_each_side_a_whole_number_evenly_spaced() -> None:
    centres = [bump.centre for bump in cloud_bumps(SHAPE, 1.0)]
    for vertex in SHAPE:
        assert any(math.dist(vertex, centre) < 1e-9 for centre in centres)
    second_vertex = next(index for index, centre in enumerate(centres) if math.dist(centre, SHAPE[1]) < 1e-9)
    gaps = [math.dist(first, second) for first, second in pairwise(centres[: second_vertex + 1])]  # The first side.
    assert gaps == pytest.approx([gaps[0]] * len(gaps))
    assert gaps[0] == pytest.approx(bump_spacing(1.0), rel=0.1)


def test_they_grow_with_the_line_twice_as_big_with_the_thickest() -> None:
    assert bump_spacing(1.0) == pytest.approx(6.9)
    assert bump_spacing(4.0) == pytest.approx(13.8)
    assert len(cloud_bumps(SHAPE, 4.0)) < len(cloud_bumps(SHAPE, 1.0))


def test_on_a_short_side_neighbours_still_overlap() -> None:
    # A side of 1.45 times the spacing: one bump would leave a gap between the circles; it has two.
    side = bump_spacing(1.0) * 1.45
    bumps = cloud_bumps(((0.0, 0.0), (side, 0.0), (side, 40.0), (0.0, 40.0)), 1.0)
    for before, after in pairwise((*bumps, bumps[0])):
        assert math.dist(before.centre, after.centre) < 2 * before.radius


def test_at_an_inward_corner_none_goes_backwards_or_hides() -> None:
    bumps = cloud_bumps(NOTCHED, 1.0)
    assert all(abs(bump.sweep) >= LEAST_SWEEP for bump in bumps)
    assert not any(math.dist(bump.centre, (150.0, 120.0)) < 1e-9 for bump in bumps)  # Hidden by its neighbours.
    for before, after in pairwise((*bumps, bumps[0])):
        assert after.point(after.start) == pytest.approx(before.point(before.end), abs=1.0)


def test_repeated_vertices_count_once_and_a_point_has_none() -> None:
    repeated = (SHAPE[0], SHAPE[0], *SHAPE[1:], SHAPE[0])
    assert cloud_bumps(repeated, 1.0) == cloud_bumps(SHAPE, 1.0)
    assert cloud_bumps(((5.0, 5.0), (5.0, 5.0), (5.0, 5.0)), 1.0) == ()


def test_round_an_ellipse_the_bumps_are_evenly_spaced_along_it_and_outside_it() -> None:
    corners = (100.0, 100.0, 300.0, 200.0)  # 200 wide and 100 tall, round (200, 150).
    for width in (1.0, 4.0):
        bumps = ellipse_bumps(corners, width)
        centres = [bump.centre for bump in bumps]
        assert all(math.hypot((x - 200) / 100, (y - 150) / 50) == pytest.approx(1, abs=1e-3) for x, y in centres)
        gaps = [math.dist(first, second) for first, second in pairwise((*centres, centres[0]))]
        assert max(gaps) - min(gaps) < 0.02 * min(
            gaps
        )  # Evenly along it (straight across, a little less where it bends most).
        assert sum(gaps) / len(gaps) == pytest.approx(bump_spacing(width), rel=0.05)
        for before, after in pairwise((*bumps, bumps[0])):
            assert after.point(after.start) == pytest.approx(before.point(before.end))  # They meet in a point.
        for bump in bumps:
            for x, y in points_of(bump):
                assert math.hypot((x - 200) / 100, (y - 150) / 50) >= 1 - 1e-6  # Outside it.
                assert math.hypot((x - 200) / (100 + cloud_reach(width)), (y - 150) / (50 + cloud_reach(width))) <= 1
    assert len(ellipse_bumps((10.0, 10.0, 12.0, 11.0), 1.0)) >= 3  # Even round a tiny one, a few.
    assert ellipse_bumps((10.0, 10.0, 10.0, 10.0), 1.0) == ()  # Nothing to go round.
