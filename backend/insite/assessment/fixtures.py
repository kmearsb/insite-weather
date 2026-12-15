"""A synthetic neighborhood for offline runs and tests.

It mirrors the design story for the fictional Cedar Ridge Quarry: the Maple Ridge homes
0.4 mi N, the Elm St homes 0.6 mi NE, Ridgeview Elementary 1.0 mi E, and three homes on
Ridge Rd 0.3 mi W. It also carries the awkward cases the pipeline must handle: Overture
duplicates of FEMA buildings, untyped Overture footprints, industrial buildings, buildings
near the pin, places that must not count as receptors, and a footpath.

Everything is laid out in metres around the pin, then converted to lon/lat so the full
projection path is exercised. Nothing here is real data.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
from shapely import Geometry
from shapely.geometry import LineString, Point, Polygon, box

from insite.core.sitecheck.geo import SiteFrame
from insite.core.sitecheck.model import RawBuilding, RawDivision, RawPlace, RawRoad, SiteInputs, WindSeries

DEMO_NAME = "Cedar Ridge Quarry (synthetic)"
DEMO_LAT = 34.9530
DEMO_LON = -120.4357
DEMO_SITE = {"name": DEMO_NAME, "lat": DEMO_LAT, "lon": DEMO_LON}


def _rect(cx: float, cy: float, w: float = 14.0, h: float = 12.0, angle_deg: float = 0.0) -> Polygon:
    from shapely import affinity

    r = box(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
    return affinity.rotate(r, angle_deg, origin=(cx, cy)) if angle_deg else r


def demo_inputs(lat: float = DEMO_LAT, lon: float = DEMO_LON, *, wind: bool = True) -> SiteInputs:
    frame = SiteFrame(lat, lon)

    def ll(g: Geometry) -> Geometry:
        return frame.to_wgs84(g)

    buildings: list[RawBuilding] = []

    def fema(bid: str, geom: Polygon, occ: str) -> None:
        buildings.append(RawBuilding(f"fema-{bid}", "fema", ll(geom), occupancy=occ))

    def ovt(bid: str, geom: Polygon, subtype: str | None = None, cls: str | None = None) -> None:
        buildings.append(RawBuilding(f"ovt-{bid}", "overture", ll(geom), subtype=subtype, cls=cls))

    # Maple Ridge: 46 homes in a 6 × 8 grid (two lots empty), nearest edge ≈ 634 m north.
    n = 0
    for row in range(8):
        for col in range(6):
            if (row, col) in ((7, 0), (7, 5)):
                continue
            x, y = -87.5 + 35 * col, 640 + 35 * row
            fema(f"mr{n}", _rect(x, y), "Residential")
            if n % 7 == 0:  # Overture copy of the same house: must be dropped by the merge
                ovt(f"mr{n}", _rect(x + 1, y + 1), subtype="residential")
            n += 1

    # Elm St: 10 FEMA homes + 2 untyped Overture footprints, two rows along a NW–SE street ≈ 1 km NE.
    centre = np.array([707.0, 707.0])
    along = np.array([-0.7071, 0.7071])
    across = np.array([0.7071, 0.7071])
    k = 0
    for side in (-1, 1):
        for i in range(6):
            p = centre + along * (35 * (i - 2.5)) + across * (20 * side)
            geom = _rect(float(p[0]), float(p[1]), angle_deg=45)
            if (side, i) in ((1, 0), (1, 5)):
                ovt(f"elm{k}", geom)  # no subtype, 168 m² → counted as a home
            else:
                fema(f"elm{k}", geom, "Residential")
            k += 1

    # Ridgeview Elementary: main building ≈ 1.0 mi east, plus a portable classroom.
    fema("school-main", _rect(1650, 0, 80, 50), "Education")
    fema("school-portable", _rect(1720, 45, 12, 10), "Education")

    # Three homes on Ridge Rd ≈ 0.3 mi west, too far apart to chain into a cluster.
    for i, (x, y) in enumerate([(-420, 75), (-450, -5), (-480, -80)]):
        fema(f"rr{i}", _rect(x, y, 16, 12), "Residential")

    # Shops along Ridge Rd ≈ 0.6 mi west.
    for i in range(4):
        fema(f"shop{i}", _rect(-900 - 40 * i, -30, 25, 20), "Commercial")

    # Near the pin: the site office and scale house.
    fema("office", _rect(40, -40, 20, 12), "Commercial")
    fema("scale", _rect(-50, 60, 10, 8), "Commercial")

    # Ignored: industrial plant, an outbuilding, an untyped warehouse too big to be a house.
    fema("plant1", _rect(250, -300, 60, 40), "Industrial")
    fema("plant2", _rect(330, -320, 40, 30), "Industrial")
    ovt("shed", _rect(-200, -400, 6, 5), subtype="outbuilding")
    ovt("warehouse", _rect(600, -600, 60, 40))

    def place(
        pid: str,
        name: str,
        x: float,
        y: float,
        primary: str,
        conf: float = 0.9,
        status: str = "open",
        alternates: tuple[str, ...] = (),
    ) -> RawPlace:
        return RawPlace(
            pid,
            name,
            ll(Point(x, y)),
            taxonomy_primary=primary,
            taxonomy_hierarchy=("education", primary),
            taxonomy_alternates=alternates,
            basic_category=None,
            confidence=conf,
            operating_status=status,
        )

    places = [
        place("p-school", "Ridgeview Elementary", 1650, 5, "elementary_school", 0.92),
        place("p-school-dup", "Ridgeview Elementary School", 1630, 30, "school", 0.61),
        place("p-driving", "Valley Driving School", -300, 300, "driving_school"),
        place("p-parkride", "Ridge Rd Park & Ride", 100, 200, "parking"),
        place("p-closed", "Little Sprouts Daycare", 500, 500, "child_care_and_day_care", status="permanently_closed"),
        place("p-weakpark", "Unnamed green", -700, 700, "park", conf=0.3),
    ]

    divisions = [
        RawDivision("d-maple", "Maple Ridge", "neighborhood", ll(box(-200, 600, 200, 950))),
        RawDivision("d-city", "Santa Maria", "locality", ll(box(-5000, -5000, 5000, 5000))),
    ]

    roads = [
        RawRoad("r-ridge", "Ridge Road", "secondary", ll(LineString([(-2100, 0), (2100, 0)]))),
        RawRoad(
            "r-elm",
            "Elm Street",
            "residential",
            ll(LineString([tuple(centre - along * 220), tuple(centre + along * 220)])),
        ),
        RawRoad("r-access", "Quarry Access Road", "service", ll(LineString([(0, 0), (0, -250)]))),
        RawRoad("r-path", "Creek Trail", "footway", ll(LineString([(-100, -100), (100, -150)]))),
        RawRoad("r-maple", "Maple Ridge Drive", "residential", ll(LineString([(-150, 620), (150, 620)]))),
    ]

    return SiteInputs(
        buildings=buildings,
        places=places,
        roads=roads,
        divisions=divisions,
        wind=demo_wind() if wind else None,
        data_versions={
            "buildings": "synthetic fixture v1",
            "places": "synthetic fixture v1",
            "roads": "synthetic fixture v1",
            "divisions": "synthetic fixture v1",
        },
    )


def demo_wind(years: int = 3, seed: int = 7) -> WindSeries:
    """Hourly wind shaped like a coastal valley: mostly WNW sea breeze, some S and SW, little E."""
    rng = np.random.default_rng(seed)
    hours = years * 8760
    # (centre°, spread°, weight, mean speed m/s)
    parts = [(292, 14, 0.42, 5.2), (180, 12, 0.12, 4.6), (225, 10, 0.08, 4.4), (90, 12, 0.04, 3.9), (0, 20, 0.10, 3.0)]
    choice = rng.choice(len(parts) + 1, size=hours, p=[p[2] for p in parts] + [1 - sum(p[2] for p in parts)])
    speed = np.empty(hours)
    direction = np.empty(hours)
    for i, (c, s, _, m) in enumerate(parts):
        sel = choice == i
        direction[sel] = rng.normal(c, s, sel.sum()) % 360
        speed[sel] = rng.gamma(4.0, m / 4.0, sel.sum())
    calm = choice == len(parts)
    direction[calm] = rng.uniform(0, 360, calm.sum())
    speed[calm] = rng.uniform(0, 1.5, calm.sum())
    start = datetime(2023, 12, 1, tzinfo=UTC)
    return WindSeries(speed, direction, "synthetic", start, start + timedelta(hours=hours - 1))
