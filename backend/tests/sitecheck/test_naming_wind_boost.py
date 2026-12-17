from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from shapely.geometry import LineString, Point, box

from insite.core.sitecheck.boost import receptor_boost
from insite.core.sitecheck.geo import Arc
from insite.core.sitecheck.model import ExposureSector, WindSeries
from insite.core.sitecheck.naming import RoadNamer, cluster_name, division_name, make_unique, short_road
from insite.core.sitecheck.windrose import from_uv, sector_share, wind_rose


@pytest.mark.parametrize(
    ("name", "short"),
    [
        ("Elm Street", "Elm St"),
        ("Ridge Road", "Ridge Rd"),
        ("Main", "Main"),
        ("Old Mill Lane", "Old Mill Ln"),
        ("Avenue of the Giants", "Avenue of the Giants"),
    ],
)
def test_short_road(name: str, short: str) -> None:
    assert short_road(name) == short


def test_division_beats_road_and_most_specific_wins() -> None:
    pts = [Point(x, 700) for x in range(-50, 60, 10)]
    divisions = [
        ("Big Area", "macrohood", box(-1000, 0, 1000, 2000)),
        ("Maple Ridge", "neighborhood", box(-200, 600, 200, 950)),
        ("Santa Maria", "locality", box(-5000, -5000, 5000, 5000)),
    ]
    assert division_name(pts, divisions, 0.6) == "Maple Ridge"
    assert division_name(pts, [divisions[2]], 0.6) is None


def test_division_needs_majority() -> None:
    pts = [Point(0, 700), Point(0, 710), Point(500, 700)]
    assert division_name(pts, [("Half", "neighborhood", box(-50, 650, 50, 750))], 0.7) is None


def test_road_namer_votes_and_ignores_footpaths() -> None:
    roads = [
        ("Elm Street", "residential", LineString([(0, 0), (0, 300)])),
        ("Creek Trail", "footway", LineString([(5, 0), (5, 300)])),
        ("Far Road", "residential", LineString([(500, 0), (500, 300)])),
    ]
    namer = RoadNamer(roads, 100)
    assert namer.name_for([Point(10, 50), Point(20, 100), Point(30, 150)]) == "Elm St"
    assert namer.name_for([Point(250, 50)]) is None


def test_cluster_name_and_fallback() -> None:
    assert cluster_name("Elm St", "homes", 12, 970, "NE") == "Elm St homes"
    assert cluster_name("Elm St", "homes", 1, 970, "NE") == "Elm St home"
    assert cluster_name("Ridge Rd", "workplaces", 4, 900, "W") == "Ridge Rd businesses"
    assert cluster_name(None, "homes", 3, 966, "NE") == "Homes 0.6 mi NE"


def test_make_unique() -> None:
    names = make_unique(["Elm St homes", "Elm St homes", "Oak homes"], ["N", "S", "E"], [100, 900, 50])
    assert names == ["Elm St homes, north", "Elm St homes, south", "Oak homes"]
    twice = make_unique(["A", "A"], ["N", "N"], [600, 1300])
    assert len(set(twice)) == 2


def series(speeds: list[float], dirs: list[float]) -> WindSeries:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    return WindSeries(np.array(speeds), np.array(dirs), "test", start, start + timedelta(hours=len(speeds) - 1))


def test_wind_rose_counts_and_calm() -> None:
    s = series([0.2, 4.0, 4.0, 7.0, 10.0, float("nan")], [0, 0, 359, 180, 90, 90])
    rose = wind_rose(s)
    assert rose.hours == 5 and rose.calm_hours == 1
    assert rose.counts[0][1] == 2  # N, 8–15 mph (4 m/s ≈ 9 mph)
    assert rose.counts[8][2] == 1  # S, 15–20 mph (7 m/s ≈ 15.7 mph)
    assert rose.counts[4][3] == 1  # E, ≥ 20 mph (10 m/s ≈ 22 mph)
    assert sum(map(sum, rose.counts)) == 4


def test_sector_share_respects_speed_and_wraps_north() -> None:
    s = series([5, 5, 5, 2, 5], [350, 10, 90, 0, 180])
    assert sector_share(s, Arc(340, 40), 3.58) == pytest.approx(2 / 5)
    assert sector_share(s, Arc(0, 360), 3.58) == pytest.approx(4 / 5)


def test_from_uv() -> None:
    speed, frm = from_uv(np.array([0.0, -5.0]), np.array([-5.0, 0.0]))
    assert speed == pytest.approx([5, 5])
    assert frm == pytest.approx([0.0, 90.0])  # blowing south = from north; blowing west = from east


SECTORS = [
    ExposureSector("a", "Maple Ridge homes", "homes", 434, "N", Arc(156, 47)),
    ExposureSector("b", "Ridgeview Elementary", "school", 480, "E", Arc(254, 32), status="confirmed"),
    ExposureSector("c", "Removed homes", "homes", 300, "S", Arc(0, 40), status="removed"),
    ExposureSector("d", "Elm St homes", "homes", 650, "NE", Arc(210, 30)),  # beyond 500 m
    ExposureSector("e", "Ridge Rd businesses", "workplaces", 100, "W", Arc(60, 40)),  # e.g. user-added: never counts
]


def test_boost_moderate_to_high_toward_receptor() -> None:
    r = receptor_boost("moderate", 6.0, 180, SECTORS)
    assert r.tier == "high" and r.boosted and r.sector is not None and r.sector.finding_id == "a"
    assert r.reason == "wind toward Maple Ridge homes (unconfirmed)"


def test_boost_needs_8_mph_and_never_lowers_or_touches_high() -> None:
    assert receptor_boost("moderate", 3.0, 180, SECTORS).tier == "moderate"
    assert receptor_boost("high", 9.0, 90, SECTORS).tier == "high"
    assert receptor_boost("none", 9.0, 180, SECTORS).tier == "none"
    assert receptor_boost("moderate", 9.0, 90, SECTORS).tier == "moderate"  # away from everyone


def test_boost_ignores_removed_findings() -> None:
    assert not receptor_boost("moderate", 9.0, 20, SECTORS).boosted


def test_boost_only_counts_homes_and_sensitive_places_within_500_m() -> None:
    assert not receptor_boost("moderate", 9.0, 225, SECTORS).boosted  # Elm St homes, 650 m away
    assert not receptor_boost("moderate", 9.0, 80, SECTORS).boosted  # businesses, 100 m away
    assert receptor_boost("moderate", 9.0, 260, SECTORS).sector.name == "Ridgeview Elementary"  # type: ignore[union-attr]
    assert receptor_boost("moderate", 9.0, 225, SECTORS, max_distance_m=700).boosted


def test_community_report_overrides_apply_at_any_distance() -> None:
    report = ExposureSector("r", "Dust report on Elm St", "homes", 1500, "NE", Arc(210, 30), status="confirmed")
    r = receptor_boost("moderate", 9.0, 225, SECTORS, overrides=[report])
    assert r.boosted and r.sector is not None and r.sector.finding_id == "r"


def _finding(name: str, kind: str, distance_m: float, compass: str, homes: int = 0):  # type: ignore[no-untyped-def]
    from shapely.geometry import box

    from insite.core.sitecheck.model import Finding

    return Finding("x", kind, name, box(0, 0, 1, 1), distance_m, 0.0, compass, Arc(0, 30), home_count=homes)  # type: ignore[arg-type]


def test_summary_does_not_repeat_where_a_name_already_says_it() -> None:
    from insite.core.sitecheck.summary import summarize

    text = summarize(
        [
            _finding("Homes 0.1 mi SE", "homes", 200, "SE", homes=3),
            _finding("Elm St homes", "homes", 900, "N", homes=40),
            _finding("Ridgeview Elementary", "school", 1610, "E"),
            _finding("School 0.6 mi SE", "school", 1000, "SE"),
        ],
        2000,
    )
    assert "The closest are homes 0.1 mi SE." in text
    assert "Sensitive places nearby: School 0.6 mi SE and Ridgeview Elementary, 1.0 mi E." in text
