"""End to end on the synthetic neighborhood (insite.assessment.fixtures)."""

from datetime import UTC, datetime

import pytest
from shapely.geometry import box

from insite.assessment.fixtures import DEMO_SITE, demo_inputs
from insite.core.sitecheck import Correction, assess, receptor_boost

LAT, LON = DEMO_SITE["lat"], DEMO_SITE["lon"]


@pytest.fixture(scope="module")
def result():  # type: ignore[no-untyped-def]
    return assess("demo", LAT, LON, demo_inputs())


def by_name(result, name: str):  # type: ignore[no-untyped-def]
    return next(f for f in result.findings if f.name == name)


def test_findings_match_the_design_story(result) -> None:  # type: ignore[no-untyped-def]
    names = {f.name: f for f in result.findings}
    assert {
        "Maple Ridge homes",
        "Elm St homes",
        "Ridgeview Elementary",
        "Ridge Rd homes",
    } <= set(names)

    maple = names["Maple Ridge homes"]
    assert (maple.kind, maple.home_count, maple.compass) == ("homes", 46, "N")
    assert maple.distance_m == pytest.approx(634, abs=2)
    assert maple.sector.contains(180) and not maple.sector.contains(0)

    elm = names["Elm St homes"]
    assert (elm.home_count, elm.compass, elm.source) == (12, "NE", "both")
    assert elm.sector.contains(225)

    school = names["Ridgeview Elementary"]
    assert school.kind == "school" and school.compass == "E"
    assert 1600 <= school.distance_m <= 1620
    assert school.sector.contains(270) and school.building_count == 2

    rr = names["Ridge Rd homes"]
    assert (rr.home_count, rr.compass) == (3, "W")
    assert rr.sector.contains(90)

    # Businesses are not mapped: the Ridge Rd shops make no finding.
    assert not any("businesses" in n for n in names)
    assert {f.kind for f in result.findings} <= {"homes", "school", "possibly_on_site"}


def test_buildings_near_pin_are_held_back(result) -> None:  # type: ignore[no-untyped-def]
    near = [f for f in result.findings if f.kind == "possibly_on_site"]
    assert len(near) == 2
    assert {s.kind for s in result.sectors()}.isdisjoint({"possibly_on_site"})


def test_excluded_cases(result) -> None:  # type: ignore[no-untyped-def]
    names = " ".join(f.name for f in result.findings)
    for bad in ("Driving", "Park & Ride", "Little Sprouts", "Unnamed green"):
        assert bad not in names
    assert result.stats["buildings_inferred_homes"] == 2
    assert result.stats["homes"] == 61
    assert sorted(e.name for e in result.exit_roads) == ["Quarry Access Road", "Ridge Road"]


def test_wind_shares_and_rose(result) -> None:  # type: ignore[no-untyped-def]
    assert result.status == "done"
    assert result.wind_rose.hours == 3 * 8760
    school = by_name(result, "Ridgeview Elementary")
    rr = by_name(result, "Ridge Rd homes")
    # The synthetic wind is mostly from the WNW, so the school (east) is downwind far more often.
    assert school.exposure_share > 3 * rr.exposure_share
    assert all(0 <= f.dust_share <= f.exposure_share <= 1 for f in result.findings)


def test_summary(result) -> None:  # type: ignore[no-untyped-def]
    assert result.summary.startswith("We found 61 homes in 3 groups within 1.2 mi.")
    assert "Ridgeview Elementary, 1.0 mi E" in result.summary


def test_without_wind_is_partial_but_has_sectors() -> None:
    r = assess("demo", LAT, LON, demo_inputs(wind=False))
    assert r.status == "partial" and r.wind_rose is None and r.warnings
    assert all(f.exposure_share is None for f in r.findings)
    assert len(r.sectors()) == 4  # Maple Ridge, Elm St, Ridge Rd homes, Ridgeview Elementary


def test_deterministic_ids() -> None:
    a = assess("demo", LAT, LON, demo_inputs(wind=False))
    b = assess("demo", LAT, LON, demo_inputs(wind=False))
    assert [f.id for f in a.findings] == [f.id for f in b.findings]


def test_corrections_carry_over_and_feed_boost(result) -> None:  # type: ignore[no-untyped-def]
    maple = by_name(result, "Maple Ridge homes")
    office = next(f for f in result.findings if f.kind == "possibly_on_site" and f.compass == "SE")
    t = datetime(2026, 12, 14, tzinfo=UTC)
    corrections = [
        Correction("rename", t, maple.id, maple.outline, {"name": "Maple Ridge"}),
        Correction("remove", t, by_name(result, "Elm St homes").id, by_name(result, "Elm St homes").outline),
        Correction("on_site", t, office.id, office.outline),
        Correction(
            "add",
            t,
            value={
                "kind": "homes",
                "name": "New subdivision",
                "outline": box(-380, -380, -300, -300),
                "home_count": 20,
            },
        ),
    ]
    # A re-run with the same data: ids line up through the outline snapshots.
    r = assess("demo", LAT, LON, demo_inputs(), corrections=corrections)
    names = {f.name: f for f in r.findings}
    assert names["Maple Ridge"].status == "confirmed"
    assert names["Elm St homes"].status == "removed"
    assert names["New subdivision"].user_added and names["New subdivision"].compass == "SW"
    # The office was marked part of the site, so it is gone from the run entirely.
    assert sum(1 for f in r.findings if f.kind == "possibly_on_site") == 1
    sectors = r.sectors()
    assert "Elm St homes" not in {s.name for s in sectors}
    # Wind from the NE now blows toward the user-added subdivision to the SW.
    boost = receptor_boost("moderate", 5.0, 35.0, sectors)
    assert boost.boosted and boost.sector is not None and boost.sector.name == "New subdivision"
    # Maple Ridge (about 0.4 mi N) is beyond 500 m, so wind toward it does not raise the tier.
    assert names["Maple Ridge"].distance_m > 500
    assert not receptor_boost("moderate", 5.0, 180.0, sectors).boosted
    assert names["New subdivision"].exposure_share is not None
