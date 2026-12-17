"""The site boundary (design §4.0): parcels, the suggestion, and measuring from the boundary."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
import shapely
from shapely import Geometry
from shapely.geometry import Point, box

from insite.assessment.cli import main as cli_main
from insite.assessment.fixtures import DEMO_LAT, DEMO_LON, demo_inputs
from insite.assessment.output import sector_area, to_geojson, wedge
from insite.assessment.pipeline import Sources, run_site_check
from insite.core.sitecheck import assess
from insite.core.sitecheck.boundary import boundary_from_parcels, owner_key, same_owner, suggest_boundary
from insite.core.sitecheck.facts import outline_facts
from insite.core.sitecheck.geo import Arc, SiteFrame
from insite.core.sitecheck.model import RawBuilding, RawParcel
from insite.core.sitecheck.params import DEFAULT_PARAMS

FRAME = SiteFrame(DEMO_LAT, DEMO_LON)


def parcel(pid: str, geom, land_use="industrial", owner=None, address=None) -> RawParcel:  # type: ignore[no-untyped-def]
    return RawParcel(pid, FRAME.to_wgs84(geom), land_use, None, owner, address)


# --- owners -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("T.L. Edwards, Inc.", ("TL", "EDWARDS")),
        ("TL EDWARDS INC", ("TL", "EDWARDS")),
        ("The Smith Family Trust", ("SMITH", "FAMILY")),
        ("", ()),
        (None, ()),
    ],
)
def test_owner_key(name: str | None, key: tuple[str, ...]) -> None:
    assert owner_key(name) == key


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("TL EDWARDS INC", "T.L. Edwards, Inc.", True),
        ("TL EDWARDS INC", "TL EDWARDS FAMILY LLC", True),  # one name extends the other
        ("TL EDWARDS INC", "EDWARDS ACQUISITION LLC", False),  # the dealership: not the same owner
        ("TL EDWARDS INC", None, False),
        ("INC", "LLC", False),  # nothing left after the suffixes
    ],
)
def test_same_owner(a: str | None, b: str | None, same: bool) -> None:
    assert same_owner(a, b) is same


# --- the suggestion -----------------------------------------------------------------------


def test_suggests_only_the_parcel_under_the_pin() -> None:
    parcels = [
        parcel("quarry", box(-200, -200, 200, 200), owner="TL EDWARDS INC", address="360 Cherry St"),
        parcel("strip", box(200, -50, 260, 50), owner="T.L. Edwards, Inc."),  # touches
        parcel("far", box(800, 0, 900, 100), owner="TL Edwards Inc"),  # 600 m east
        parcel("dealer", box(-300, -50, -200, 50), land_use="commercial", owner="EDWARDS ACQUISITION LLC"),
        parcel("house", box(0, 300, 30, 330), land_use="residential"),  # no owner kept
        parcel("other_town", box(5000, 0, 5100, 100), owner="TL EDWARDS INC"),  # beyond the search
    ]
    s = suggest_boundary(parcels, DEMO_LAT, DEMO_LON, search_m=2000)
    assert [p.id for p in s.parcels] == ["quarry"]
    assert [(c.parcel.id, c.touches, c.compass) for c in s.candidates] == [("strip", True, "E"), ("far", False, "E")]
    assert s.candidates[1].distance_m == pytest.approx(600, abs=2)
    assert "360 Cherry St" in s.note and "2 other parcel(s)" in s.note
    assert s.geometry is not None and s.geometry.equals(parcels[0].geometry)


def test_stacked_parcels_take_the_largest() -> None:
    s = suggest_boundary(
        [parcel("unit", box(-10, -10, 10, 10)), parcel("lot", box(-100, -100, 100, 100))], DEMO_LAT, DEMO_LON
    )
    assert [p.id for p in s.parcels] == ["lot"]


def test_pin_outside_every_parcel_asks_for_a_drawn_boundary() -> None:
    s = suggest_boundary([parcel("a", box(100, 100, 200, 200))], DEMO_LAT, DEMO_LON)
    assert not s.parcels and s.geometry is None and "Draw the boundary" in s.note


def test_boundary_from_parcels() -> None:
    parcels = [parcel("a", box(0, 0, 100, 100)), parcel("b", box(100, 0, 200, 100))]
    g = FRAME.to_local(boundary_from_parcels(parcels, ["a", "b"]))
    assert g.area == pytest.approx(20_000, rel=1e-3)
    with pytest.raises(KeyError, match="nope"):
        boundary_from_parcels(parcels, ["a", "nope"])


# --- measuring from the boundary ----------------------------------------------------------


def test_facts_from_the_site_edge() -> None:
    site = box(-500, -100, 500, 100)  # a long site, east–west
    homes = box(-20, 600, 20, 640)  # due north of the middle
    from_site = outline_facts(homes, DEFAULT_PARAMS, site)
    from_pin = outline_facts(homes, DEFAULT_PARAMS)
    assert from_site.distance_m == pytest.approx(500)
    assert from_pin.distance_m == pytest.approx(600)
    assert from_site.compass == "N"
    # Wind from anywhere along the site's 1 km edge can reach the homes: a far wider sector.
    assert from_site.sector.width_deg > 2 * from_pin.sector.width_deg
    for frm in (180.0 - 35.0, 180.0, 180.0 + 35.0):  # SSW, S and SSE winds all carry dust north
        assert from_site.sector.contains(frm)


def test_touching_outline_gets_every_direction() -> None:
    f = outline_facts(box(100, 0, 150, 50), DEFAULT_PARAMS, box(0, 0, 100, 50))
    assert f.distance_m == 0 and f.sector.is_full


def test_sector_area_sweeps_along_the_site() -> None:
    arc = Arc(-20.0, 40.0)  # toward N ±20°
    site = box(-500, -50, 500, 50)
    swept = sector_area(arc, 800, site)
    assert swept.contains(Point(-480, 600)) and swept.contains(Point(480, 600))
    assert not wedge(arc, 800).contains(Point(-480, 600))
    assert not swept.contains(Point(0, -400))
    assert sector_area(Arc(0.0, 360.0), 300, site).contains(Point(0, -300))


# --- the run with a boundary --------------------------------------------------------------


def _boundary_lonlat() -> Geometry:
    # The quarry: the office and scale house are inside; the Ridge Rd homes 0.3 mi W are not.
    return FRAME.to_wgs84(box(-150, -150, 150, 150))


def test_run_with_boundary_measures_from_its_edge() -> None:
    pin = assess("demo", DEMO_LAT, DEMO_LON, demo_inputs())
    inputs = replace(demo_inputs(), boundary=_boundary_lonlat())
    site = assess("demo", DEMO_LAT, DEMO_LON, inputs)

    # The office and scale house are the site: not neighbors, not "possibly part of the site".
    assert site.stats["buildings_on_site"] == 2 and site.stats["buildings_near_pin"] == 0
    assert not [f for f in site.findings if f.kind == "possibly_on_site"]
    assert "of the site" in site.summary

    by_pin = {f.name: f for f in pin.findings}
    for f in site.findings:
        if f.name in by_pin:  # every distance shrinks by up to the boundary's reach
            assert by_pin[f.name].distance_m - 150 * 2**0.5 - 1 <= f.distance_m <= by_pin[f.name].distance_m
    maple = next(f for f in site.findings if f.name.startswith("Maple Ridge"))
    assert maple.distance_m == pytest.approx(by_pin["Maple Ridge homes"].distance_m - 150, abs=1)


@pytest.mark.parametrize("land_use", ["industrial", "commercial"])
def test_untyped_buildings_on_business_parcels_are_not_homes(land_use: str) -> None:
    # An untyped footprint beside the Ridge Rd homes would count as a home FEMA missed...
    shed = RawBuilding("ovt-x", "overture", FRAME.to_wgs84(box(-455, 30, -441, 42)))
    base = replace(demo_inputs(), buildings=[*demo_inputs().buildings, shed])
    without = assess("demo", DEMO_LAT, DEMO_LON, base)
    # ...unless it stands on business land. The FEMA houses there are still homes.
    industrial = replace(base, parcels=[parcel("ridge_rd", box(-500, -100, -400, 100), land_use=land_use)])
    with_parcels = assess("demo", DEMO_LAT, DEMO_LON, industrial)
    plain = assess("demo", DEMO_LAT, DEMO_LON, demo_inputs())
    assert without.stats["homes"] == plain.stats["homes"] + 1
    assert with_parcels.stats["homes"] == plain.stats["homes"]


def test_geojson_carries_the_boundary_and_swept_sectors() -> None:
    boundary = _boundary_lonlat()
    inputs = replace(demo_inputs(), boundary=boundary)
    result = assess("demo", DEMO_LAT, DEMO_LON, inputs)
    gj = to_geojson(result, DEMO_LAT, DEMO_LON, "Demo", boundary)
    layers = [f["properties"]["layer"] for f in gj["features"]]
    assert layers.count("boundary") == 1
    maple = next(f for f in result.findings if f.name.startswith("Maple Ridge"))
    sector = next(
        f for f in gj["features"] if f["properties"]["layer"] == "sector" and f["properties"]["finding_id"] == maple.id
    )
    local = FRAME.to_local(shapely.geometry.shape(sector["geometry"]))
    assert local.contains(Point(-140, 140)) and local.contains(Point(140, 140))  # starts along the site's edge


# --- parcel extract and the CLI -----------------------------------------------------------


def _parcels_extract(tmp_path: Path) -> Path:
    from insite.assessment.parcels import save_parcels_extract

    path = tmp_path / "parcels.parquet"
    save_parcels_extract(
        [
            parcel("quarry", box(-150, -150, 150, 150), owner="CEDAR RIDGE ROCK INC", address="1 Quarry Rd"),
            parcel("pit", box(150, -150, 400, 150), owner="Cedar Ridge Rock, Inc."),
            # A reader should already have dropped these; the extract drops them again.
            parcel("house", box(-460, -20, -440, 0), land_use="residential", owner="JANE DOE", address="9 Ridge Rd"),
            parcel("farm", box(-900, 500, -700, 700), land_use="other", owner="JOHN ROE", address="2 Bog Rd"),
        ],
        path,
        "test parcels",
    )
    return path


def test_parcel_extract_never_keeps_names_on_homes(tmp_path: Path) -> None:
    pytest.importorskip("duckdb")
    from insite.assessment.parcels import ParcelParquet, ma_land_use

    reader = ParcelParquet(_parcels_extract(tmp_path))
    got = {p.id: p for p in reader.parcels((-180, -90, 180, 90))}
    assert got["house"].owner is None and got["house"].address is None
    assert got["farm"].owner is None and got["farm"].address is None  # a farm can belong to a person
    assert got["quarry"].owner == "CEDAR RIDGE ROCK INC"
    assert reader.version == "test parcels (local extract)"
    assert [ma_land_use(c) for c in ("101", "410", "013", "340", "903", "720", "", None)] == [
        "residential",
        "industrial",
        "mixed",
        "commercial",
        "exempt",
        "other",
        None,
        None,
    ]


def test_cli_asks_for_a_boundary_first(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli_main(["--lat", str(DEMO_LAT), "--lon", str(DEMO_LON)]) == 2
    assert "Confirm the site boundary first" in capsys.readouterr().err
    assert cli_main(["--lat", str(DEMO_LAT), "--lon", str(DEMO_LON), "--suggest-boundary"]) == 2


def test_cli_suggest_then_confirm(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("duckdb")
    extract = _parcels_extract(tmp_path)
    where = ["--lat", str(DEMO_LAT), "--lon", str(DEMO_LON), "--parcels", str(extract)]

    assert cli_main([*where, "--suggest-boundary", "--out", str(tmp_path / "s")]) == 0
    out = capsys.readouterr().out
    assert "suggested  quarry" in out and "candidate  pit" in out and "touches" in out
    assert "--boundary-parcels quarry" in out
    suggested = json.loads((tmp_path / "s" / "boundary.geojson").read_text(encoding="utf-8"))
    assert [f["properties"]["parcel_id"] for f in suggested["features"]] == ["quarry"]

    assert cli_main([*where, "--boundary-parcels", "quarry,pit", "--out", str(tmp_path / "r")]) == 0
    assert "from the site edge" in capsys.readouterr().out
    run = json.loads((tmp_path / "r" / "run.json").read_text(encoding="utf-8"))
    assert run["distances_from"] == "boundary"
    assert shapely.geometry.shape(run["boundary"]).area == pytest.approx(
        shapely.geometry.shape(FRAME.to_wgs84(box(-150, -150, 400, 150))).area, rel=1e-6
    )

    # The confirmed file works the same as the ids.
    assert cli_main([*where, "--boundary", str(tmp_path / "s" / "boundary.geojson"), "--out", str(tmp_path / "f")]) == 0


def test_pipeline_passes_the_boundary() -> None:
    result = run_site_check("demo", DEMO_LAT, DEMO_LON, Sources(), inputs=demo_inputs(), boundary=_boundary_lonlat())
    assert result.stats["buildings_on_site"] == 2
