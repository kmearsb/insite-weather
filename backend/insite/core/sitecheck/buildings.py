"""Building use, the FEMA-first merge, untyped footprints and possibly-on-site (design §4.2–4.3)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from shapely import Geometry, STRtree
from shapely.geometry import Point

from .geo import SiteFrame
from .model import Building, RawBuilding, Use
from .params import SiteCheckParams

FEMA_USE: dict[str, Use] = {
    "residential": "home",
    "commercial": "workplace",
    "government": "workplace",
    "assembly": "workplace",
    "religion": "workplace",
    "education": "school",
    "industrial": "ignore",
    "agriculture": "ignore",
    "unclassified": "unknown",
}

OVERTURE_SUBTYPE_USE: dict[str, Use] = {
    "residential": "home",
    "commercial": "workplace",
    "civic": "workplace",
    "religious": "workplace",
    "service": "workplace",
    "entertainment": "workplace",
    "education": "school",
    "medical": "medical",
    "industrial": "ignore",
    "agricultural": "ignore",
    "outbuilding": "ignore",
    "transportation": "ignore",
    "military": "ignore",
}

# Overture `class` values (from OSM building tags) that settle an untyped footprint's use.
OVERTURE_CLASS_USE: dict[str, Use] = {
    "house": "home",
    "detached": "home",
    "residential": "home",
    "apartments": "home",
    "semidetached_house": "home",
    "terrace": "home",
    "bungalow": "home",
    "dormitory": "home",
    "static_caravan": "home",
    "cabin": "home",
    "farm": "home",
    "school": "school",
    "kindergarten": "school",
    "hospital": "medical",
    "garage": "ignore",
    "garages": "ignore",
    "shed": "ignore",
    "carport": "ignore",
    "barn": "ignore",
    "industrial": "ignore",
    "warehouse": "ignore",
    "roof": "ignore",
    "greenhouse": "ignore",
}


def use_of(raw: RawBuilding) -> Use:
    if raw.source == "fema":
        return FEMA_USE.get((raw.occupancy or "unclassified").strip().lower(), "unknown")
    if raw.subtype:
        return OVERTURE_SUBTYPE_USE.get(raw.subtype.strip().lower(), "unknown")
    if raw.cls:
        return OVERTURE_CLASS_USE.get(raw.cls.strip().lower(), "unknown")
    return "unknown"


def prepare_buildings(
    raw: Iterable[RawBuilding], frame: SiteFrame, params: SiteCheckParams, excluded_local: Sequence[Geometry] = ()
) -> list[Building]:
    """Project, classify and merge FEMA and Overture footprints inside the search radius.

    FEMA wins: an Overture footprint is kept only if it touches no FEMA footprint.
    Untyped footprints of house size count as homes (the safe direction); others are dropped.
    Buildings inside an area the user marked as part of the site are dropped.
    """
    radius = Point(0.0, 0.0).buffer(params.radius_m, quad_segs=32)
    fema: list[Building] = []
    overture: list[Building] = []
    for r in raw:
        fp = frame.to_local(r.geometry)
        if fp.is_empty or not fp.intersects(radius):
            continue
        if not fp.is_valid:
            fp = fp.buffer(0)
        b = Building(r.id, r.source, fp, use_of(r))
        (fema if r.source == "fema" else overture).append(b)

    merged = list(fema)
    if fema:
        tree = STRtree([b.footprint for b in fema])
        merged.extend(b for b in overture if len(tree.query(b.footprint, predicate="intersects")) == 0)
    else:
        merged.extend(overture)

    out: list[Building] = []
    for b in merged:
        if b.use == "unknown":
            if params.unknown_home_min_area_m2 <= b.area <= params.unknown_home_max_area_m2:
                b = Building(b.id, b.source, b.footprint, "home", inferred=True)
            else:
                continue
        if b.use == "ignore":
            continue
        if any(b.footprint.intersects(area) for area in excluded_local):
            continue
        out.append(b)
    return out


def split_on_site(buildings: Sequence[Building], params: SiteCheckParams) -> tuple[list[Building], list[Building]]:
    """(near the pin, the rest): centroids within on_site_radius_m may be part of the site."""
    near: list[Building] = []
    rest: list[Building] = []
    for b in buildings:
        (near if b.centroid.distance(Point(0.0, 0.0)) <= params.on_site_radius_m else rest).append(b)
    return near, rest
