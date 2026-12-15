import math

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from shapely.geometry import Point

from insite.core.sitecheck.geo import (
    Arc,
    SiteFrame,
    bearing_deg,
    compass8,
    compass16,
    covering_arc,
    miles_label,
)


@pytest.mark.parametrize(
    ("x", "y", "expected"),
    [(0, 1, 0.0), (1, 0, 90.0), (0, -1, 180.0), (-1, 0, 270.0), (1, 1, 45.0), (-1, 1, 315.0)],
)
def test_bearing(x: float, y: float, expected: float) -> None:
    assert bearing_deg(x, y) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("deg", "c16", "c8"),
    [(0, "N", "N"), (11.2, "N", "N"), (11.3, "NNE", "N"), (44, "NE", "NE"), (359, "N", "N"), (200, "SSW", "S")],
)
def test_compass(deg: float, c16: str, c8: str) -> None:
    assert compass16(deg) == c16
    assert compass8(deg) == c8


def test_miles_label_never_below_tenth() -> None:
    assert miles_label(20) == "0.1 mi"
    assert miles_label(644) == "0.4 mi"
    assert miles_label(1609.344) == "1.0 mi"


def test_site_frame_distances_and_bearings_are_true() -> None:
    frame = SiteFrame(34.95, -120.44)
    north_1km = frame.to_wgs84(Point(0, 1000))
    back = frame.to_local(north_1km)
    assert back.x == pytest.approx(0, abs=1e-6)
    assert back.y == pytest.approx(1000, abs=1e-6)
    # 1 km north is about 0.009 degrees of latitude
    assert north_1km.y - 34.95 == pytest.approx(1000 / 110_950, rel=0.01)


def test_lonlat_bbox_contains_circle() -> None:
    frame = SiteFrame(34.95, -120.44)
    xmin, ymin, xmax, ymax = frame.lonlat_bbox(2000)
    for ang in range(0, 360, 15):
        p = frame.to_wgs84(Point(2000 * math.sin(math.radians(ang)), 2000 * math.cos(math.radians(ang))))
        assert xmin <= p.x <= xmax and ymin <= p.y <= ymax


def test_covering_arc_simple() -> None:
    arc = covering_arc([10, 20, 30])
    assert arc.start_deg == pytest.approx(10)
    assert arc.width_deg == pytest.approx(20)


def test_covering_arc_crosses_north() -> None:
    arc = covering_arc([350, 355, 5, 10])
    assert arc.start_deg == pytest.approx(350)
    assert arc.width_deg == pytest.approx(20)
    assert arc.contains(0) and arc.contains(358) and not arc.contains(20)


def test_widen_and_turn() -> None:
    arc = Arc(350, 20).widened(15)
    assert arc.start_deg == pytest.approx(335)
    assert arc.width_deg == pytest.approx(50)
    turned = arc.turned()
    assert turned.start_deg == pytest.approx(155)
    assert turned.contains(180) and not turned.contains(0)


def test_widen_to_full_circle() -> None:
    arc = Arc(0, 340).widened(15)
    assert arc.is_full and arc.contains(123)
    assert arc.turned().is_full


@given(st.lists(st.floats(0, 359.999), min_size=1, max_size=40))
def test_covering_arc_contains_every_bearing(bearings: list[float]) -> None:
    arc = covering_arc(bearings)
    assert all(arc.contains(b) for b in bearings)
    assert 0 <= arc.width_deg < 360


@given(st.floats(0, 359.999), st.floats(0, 179), st.floats(0, 360))
def test_turned_arc_contains_opposite(start: float, width: float, probe: float) -> None:
    arc = Arc(start, width)
    assert arc.contains(probe) == arc.turned().contains((probe + 180) % 360)


def test_bearings_vectorised_matches_scalar() -> None:
    from insite.core.sitecheck.geo import bearings_deg

    pts = np.array([[1.0, 0.0], [0.0, -2.0], [-3.0, 3.0]])
    assert bearings_deg(pts) == pytest.approx([90.0, 180.0, 315.0])
