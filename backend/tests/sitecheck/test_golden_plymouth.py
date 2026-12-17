"""Golden run on real data: 300 Cherry St, Plymouth MA, an industrial yard by Route 3.

The site boundary is the owner's two quarry parcels, as confirmed in the 2026-12-17 review:
F_870480_2812272 (360 Cherry St, under the pin, 38.6 acres) and F_871765_2812179
(224-228 Cherry St, 31 m east, 12.7 acres). Distances run from the boundary's edge.

Inputs are frozen in tests/data/plymouth (Overture 2026-11-18.0 rows, FEMA USA Structures
from the feature service, MassGIS tax parcels, and 3 years of KPYM wind from the IEM archive,
all pulled on 2026-12-17 with `insite-sitecheck --boundary-parcels
F_870480_2812272,F_871765_2812179 --extract`).
The run needs no network.

expected.json is the reviewed output. After an intended change, regenerate it with
    INSITE_UPDATE_GOLDEN=1 uv run pytest tests/sitecheck/test_golden_plymouth.py
and review the diff before committing it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

pytest.importorskip("duckdb")

from insite.assessment.fema import FemaParquet
from insite.assessment.output import read_boundary
from insite.assessment.overture import OvertureSource
from insite.assessment.parcels import ParcelParquet
from insite.assessment.pipeline import Sources, run_site_check
from insite.assessment.wind import WindFile
from insite.core.sitecheck.model import RECEPTOR_KINDS

DATA = Path(__file__).parents[1] / "data" / "plymouth"
EXPECTED = DATA / "expected.json"
LAT, LON = 41.9628728, -70.7103621  # MassGIS address point for 300 Cherry St


@pytest.fixture(scope="module")
def result():  # type: ignore[no-untyped-def]
    sources = Sources(
        overture=OvertureSource("2026-11-18.0", str(DATA)),
        fema=FemaParquet(DATA / "fema.parquet"),
        wind=WindFile(DATA / "wind.npz"),
        parcels=ParcelParquet(DATA / "parcels.parquet"),
    )
    return run_site_check("plymouth-golden", LAT, LON, sources, boundary=read_boundary(DATA / "boundary.geojson"))


def snapshot(result) -> dict[str, object]:  # type: ignore[no-untyped-def]
    return {
        "summary": result.summary,
        "stats": {k: v for k, v in result.stats.items() if not k.startswith("seconds_")},
        "findings": [
            {
                "kind": f.kind,
                "name": f.name,
                "distance_m": round(f.distance_m),
                "compass": f.compass,
                "sector": [round(f.sector.start_deg, 1), round(f.sector.width_deg, 1)],
                "buildings": f.building_count,
                "homes": f.home_count,
                "exposure_share": round(f.exposure_share, 4),
            }
            for f in result.findings
        ],
    }


def test_matches_reviewed_output(result) -> None:  # type: ignore[no-untyped-def]
    got = snapshot(result)
    if os.environ.get("INSITE_UPDATE_GOLDEN"):
        EXPECTED.write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    assert got["summary"] == expected["summary"]
    assert got["stats"] == expected["stats"]
    assert got["findings"] == expected["findings"]


def test_review_conclusions(result) -> None:  # type: ignore[no-untyped-def]
    """What the 2026-12-14 to 2026-12-17 reviews settled, stated so a regression names itself."""
    by_name = {f.name: f for f in result.findings}
    assert result.status == "done"

    # No fake homes in the industrial park. The closest homes are real houses on single-family
    # parcels: two on Industrial Park Rd east of the second quarry parcel, then Plymouth Rock Ter
    # NE (790 m from the pin; the 200 m once reported was to a separate vacant parcel).
    homes = sorted((f for f in result.findings if f.kind == "homes"), key=lambda f: f.distance_m)
    assert homes[0].name == "Industrial Park Rd homes" and homes[0].home_count == 2
    assert 330 < homes[0].distance_m < 410
    assert 440 < by_name["Plymouth Rock Ter homes"].distance_m < 500  # to the nearest house
    # Only homes and sensitive places are mapped: no businesses (decided 2026-12-17).
    assert {f.kind for f in result.findings} <= {"homes", *RECEPTOR_KINDS}
    assert 500 < by_name["Smelt Pond Rd home"].distance_m < 600

    # The yard's own buildings are the site: nothing is left "possibly part of the site".
    assert result.stats["buildings_on_site"] >= 5
    assert not [f for f in result.findings if f.kind == "possibly_on_site"]
    assert "of the site" in result.summary

    receptors = {(f.kind, f.name) for f in result.findings if f.kind in RECEPTOR_KINDS}
    assert ("school", "Starboard Academy") in receptors
    assert ("child_care", "Boys & Girls Club Of Plymouth") in receptors
    assert any(k == "park" and n.startswith("West Soccer Fields") for k, n in receptors)
    assert not any("Spa Tech" in n for _, n in receptors)  # a beauty school, not a school
    assert not any(k == "hospital" and n == "Plymouth, MA" for k, n in receptors)  # a vet clinic

    # Wind shares: SW–S winds dominate at KPYM, so homes to the NE (downwind) get more than those to the W.
    assert by_name["Cherry St homes"].exposure_share > 5 * by_name["Smelt Pond Rd homes"].exposure_share
