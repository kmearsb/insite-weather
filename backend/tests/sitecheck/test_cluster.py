import math

import numpy as np

from insite.core.sitecheck.cluster import band_index, dbscan, group_buildings
from insite.core.sitecheck.geo import covering_arc
from insite.core.sitecheck.params import DEFAULT_PARAMS, SiteCheckParams


def grid(cx: float, cy: float, nx: int, ny: int, step: float = 35.0) -> list[tuple[float, float]]:
    return [(cx + step * i, cy + step * j) for i in range(nx) for j in range(ny)]


def test_dbscan_keeps_separate_neighborhoods_apart() -> None:
    pts = np.array(grid(0, 600, 4, 4) + grid(800, 600, 3, 3))
    labels = dbscan(pts, 75, 3)
    assert set(labels.tolist()) == {0, 1}
    assert (labels[:16] == labels[0]).all() and (labels[16:] == labels[16]).all()


def test_dbscan_noise_for_isolated_points() -> None:
    pts = np.array([[0, 0], [200, 0], [400, 0]])
    assert (dbscan(pts, 75, 3) == -1).all()


def test_dbscan_empty() -> None:
    assert dbscan(np.zeros((0, 2)), 75, 3).size == 0


def test_band_index() -> None:
    assert [band_index(d, (500, 1000)) for d in (0, 499, 500, 999, 1000, 1999)] == [0, 0, 1, 1, 2, 2]


def test_ring_around_pin_splits_by_sector() -> None:
    # Houses every 30 m on a 600 m ring: one chained cluster that wraps all the way round.
    n = int(2 * math.pi * 600 / 30)
    pts = np.array([[600 * math.sin(2 * math.pi * k / n), 600 * math.cos(2 * math.pi * k / n)] for k in range(n)])
    groups = group_buildings(pts, DEFAULT_PARAMS)
    assert len(groups) == 16
    assert sum(len(g) for g in groups) == n
    for g in groups:
        b = np.degrees(np.arctan2(pts[g, 0], pts[g, 1])) % 360
        assert covering_arc(b).width_deg <= 22.5 + 1e-6


def test_scattered_homes_group_by_sector_and_band() -> None:
    pts = np.array(
        [
            [-420, 75],
            [-450, -5],
            [-480, -80],  # west, under 500 m
            [-700, 0],
        ]
    )  # west, next band
    groups = group_buildings(pts, DEFAULT_PARAMS)
    sizes = sorted(len(g) for g in groups)
    assert sizes == [1, 3]


def test_deep_cluster_splits_at_distance_bands() -> None:
    # A 1.2 km-long street running away from the pin, houses every 30 m.
    pts = np.array([[0.0, 300 + 30 * k] for k in range(41)])
    groups = group_buildings(pts, DEFAULT_PARAMS)
    assert len(groups) == 3
    for g in groups:
        d = np.hypot(pts[g, 0], pts[g, 1])
        assert d.max() - d.min() < 500


def test_small_pieces_rejoin_neighbour() -> None:
    params = SiteCheckParams(max_arc_deg=10)
    # A short arc of 10 houses straddling a sector line: no piece may be under 3 buildings.
    pts = np.array([[600 * math.sin(math.radians(a)), 600 * math.cos(math.radians(a))] for a in np.linspace(5, 17, 10)])
    groups = group_buildings(pts, params)
    assert all(len(g) >= 3 for g in groups)
    assert sum(len(g) for g in groups) == 10
