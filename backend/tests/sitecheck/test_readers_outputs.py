"""Readers and outputs, offline. Remote reads need network and are exercised by real runs."""

import json
from pathlib import Path

import duckdb
import pytest
import shapely

from insite.assessment.cli import main as cli_main
from insite.assessment.fema import FemaParquet
from insite.assessment.fixtures import DEMO_LAT, DEMO_LON, demo_inputs
from insite.assessment.output import to_geojson, wedge, write_outputs
from insite.assessment.overture import OvertureSource
from insite.assessment.pipeline import Sources, run_site_check
from insite.assessment.wind import last_complete_months, parse_iem_csv
from insite.core.sitecheck.geo import Arc, SiteFrame


def _write_extract(folder: Path) -> None:
    """Write the demo inputs in the flat layout OvertureSource.extract() produces."""
    inp = demo_inputs(wind=False)
    con = duckdb.connect()

    def bb(g):  # type: ignore[no-untyped-def]
        x0, y0, x1, y1 = g.bounds
        return x0, x1, y0, y1

    tables = {
        "buildings": (
            "id VARCHAR, subtype VARCHAR, class VARCHAR, name VARCHAR",
            [
                (b.id.removeprefix("ovt-"), b.subtype, b.cls, b.name, b.geometry)
                for b in inp.buildings
                if b.source == "overture"
            ],
        ),
        "places": (
            "id VARCHAR, name VARCHAR, tax_primary VARCHAR, tax_hierarchy VARCHAR[], tax_alternates VARCHAR[], "
            "basic_category VARCHAR, confidence DOUBLE, operating_status VARCHAR",
            [
                (
                    p.id,
                    p.name,
                    p.taxonomy_primary,
                    list(p.taxonomy_hierarchy),
                    list(p.taxonomy_alternates),
                    p.basic_category,
                    p.confidence,
                    p.operating_status,
                    p.geometry,
                )
                for p in inp.places
            ],
        ),
        "roads": (
            "id VARCHAR, name VARCHAR, class VARCHAR",
            [(r.id, r.name, r.road_class, r.geometry) for r in inp.roads],
        ),
        "divisions": (
            "id VARCHAR, name VARCHAR, subtype VARCHAR",
            [(d.id, d.name, d.subtype, d.geometry) for d in inp.divisions if d.subtype == "neighborhood"],
        ),
    }
    for kind, (cols, rows) in tables.items():
        con.execute(f"CREATE TABLE t ({cols}, wkb BLOB, xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE)")
        for r in rows:
            *vals, geom = r
            con.execute(
                f"INSERT INTO t VALUES ({', '.join('?' * (len(vals) + 5))})", [*vals, shapely.to_wkb(geom), *bb(geom)]
            )
        con.execute(f"COPY t TO '{folder / (kind + '.parquet')}' (FORMAT PARQUET)")
        con.execute("DROP TABLE t")
    fema_rows = [(b.id.removeprefix("fema-"), b.occupancy, b.geometry) for b in inp.buildings if b.source == "fema"]
    con.execute(
        "CREATE TABLE f (build_id VARCHAR, occ_cls VARCHAR, wkb BLOB, "
        "xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE)"
    )
    for bid, occ, geom in fema_rows:
        con.execute("INSERT INTO f VALUES (?, ?, ?, ?, ?, ?, ?)", [bid, occ, shapely.to_wkb(geom), *bb(geom)])
    con.execute(f"COPY f TO '{folder / 'fema.parquet'}' (FORMAT PARQUET)")


def test_local_extract_and_fema_parquet_reproduce_the_demo(tmp_path: Path) -> None:
    _write_extract(tmp_path)
    sources = Sources(
        overture=OvertureSource("2026-09-23.1", str(tmp_path), con=duckdb.connect()),
        fema=FemaParquet(tmp_path / "fema.parquet"),
    )
    result = run_site_check("demo", DEMO_LAT, DEMO_LON, sources)
    names = {f.name for f in result.findings}
    assert {"Maple Ridge homes", "Elm St homes", "Ridgeview Elementary", "Ridge Rd homes"} <= names
    assert result.status == "partial"  # no wind source given
    assert result.data_versions["overture"].startswith("2026-09-23.1 (local extract")
    assert "seconds_assess" in result.stats


def test_remote_sql_filters_by_bbox_and_pins_release() -> None:
    src = OvertureSource("2026-09-23.1", con=duckdb.connect())
    sql = src._remote_sql("roads", (-120.46, 34.93, -120.41, 34.97))
    assert "release/2026-09-23.1/theme=transportation/type=segment/*" in sql
    assert "bbox.xmin <= -120.41" in sql and "bbox.ymax >= 34.93" in sql
    assert "subtype = 'road'" in sql


def test_parse_iem_csv_one_reading_per_hour() -> None:
    text = (
        "station,valid,sknt,drct\n"
        "SMX,2025-01-01 00:56,10.00,290.00\n"
        "SMX,2025-01-01 00:59,12.00,300.00\n"  # second reading in the same hour: skipped
        "SMX,2025-01-01 01:56,M,M\n"
        "SMX,2025-01-01 02:56,0.00,0.00\n"
    )
    speed, frm = parse_iem_csv(text)
    assert speed.size == 3
    assert speed[0] == pytest.approx(5.14444) and frm[0] == 290
    assert speed[1] != speed[1]  # NaN
    assert speed[2] == 0


def test_last_complete_months() -> None:
    from datetime import UTC, datetime

    start, end = last_complete_months(3, datetime(2026, 12, 14, 19, tzinfo=UTC))
    assert (start.isoformat(), end.isoformat()) == ("2023-12-01T00:00:00+00:00", "2026-12-01T00:00:00+00:00")


def test_wedge_covers_arc() -> None:
    w = wedge(Arc(80, 20), 1000)
    assert w.contains(shapely.Point(990 * 0.995, 50)) and not w.contains(shapely.Point(0, 500))


def test_outputs_and_geojson_round_trip(tmp_path: Path) -> None:
    result = run_site_check("demo", DEMO_LAT, DEMO_LON, Sources(), inputs=demo_inputs())
    paths = write_outputs(result, DEMO_LAT, DEMO_LON, "Demo", tmp_path)
    gj = json.loads(paths["findings"].read_text(encoding="utf-8"))
    layers = {f["properties"]["layer"] for f in gj["features"]}
    assert layers == {"site", "finding", "sector", "exit_road"}
    maple = next(f for f in gj["features"] if f["properties"].get("name") == "Maple Ridge homes")
    # Back in lon/lat, the outline sits north of the pin.
    assert shapely.geometry.shape(maple["geometry"]).centroid.y > DEMO_LAT
    run = json.loads(paths["run"].read_text(encoding="utf-8"))
    assert run["status"] == "done" and run["wind_rose"]["hours"] == 3 * 8760
    page = paths["map"].read_text(encoding="utf-8")
    assert "Maple Ridge homes" in page and "leaflet" in page and "</script>" in page
    # Sector wedges point toward the finding, not the wind source.
    sector = next(
        f
        for f in to_geojson(result, DEMO_LAT, DEMO_LON, "Demo")["features"]
        if f["properties"]["layer"] == "sector" and f["properties"]["finding_id"] == maple["properties"]["id"]
    )
    local = SiteFrame(DEMO_LAT, DEMO_LON).to_local(shapely.geometry.shape(sector["geometry"]))
    assert local.centroid.y > 0


def test_cli_demo(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli_main(["--demo", "--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "We found 61 homes" in out and (tmp_path / "map.html").exists()


def test_cli_requires_lon() -> None:
    assert cli_main(["--lat", "34.9"]) == 2
