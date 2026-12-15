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
    "utility and misc": "ignore",  # seen in Massachusetts data (2026-12)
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


def merge_buildings(
    raw: Iterable[RawBuilding],
    frame: SiteFrame,
    params: SiteCheckParams,
    excluded_local: Sequence[Geometry] = (),
    search_area: Geometry | None = None,
) -> list[Building]:
    """Project, classify and merge FEMA and Overture footprints inside the search area, keeping every use.

    The search area is radius_m around the confirmed boundary, or around the pin without one.

    FEMA wins: an Overture footprint is kept only if it touches no FEMA footprint.
    Buildings inside an area the user marked as part of the site are dropped.
    """
    radius = search_area if search_area is not None else Point(0.0, 0.0).buffer(params.radius_m, quad_segs=32)
    fema: list[Building] = []
    overture: list[Building] = []
    for r in raw:
        fp = frame.to_local(r.geometry)
        if fp.is_empty or not fp.intersects(radius):
            continue
        if not fp.is_valid:
            fp = fp.buffer(0)
        if any(fp.intersects(area) for area in excluded_local):
            continue
        b = Building(r.id, r.source, fp, use_of(r))
        (fema if r.source == "fema" else overture).append(b)

    merged = list(fema)
    if fema:
        tree = STRtree([b.footprint for b in fema])
        merged.extend(b for b in overture if len(tree.query(b.footprint, predicate="intersects")) == 0)
    else:
        merged.extend(overture)
    return merged


def classify_buildings(merged: Sequence[Building], params: SiteCheckParams) -> list[Building]:
    """Settle untyped footprints and drop the ones nobody lives or works in.

    An untyped footprint of house size counts as a home. When FEMA data is loaded (it lists
    every US building over 450 sq ft), it must also sit among homes: within
    unknown_home_context_m of a known home, but not within accessory_gap_m of one, where it
    is most likely a garage or shed. Without FEMA there is no context, so size alone decides.
    """
    has_fema = any(b.source == "fema" for b in merged)
    known_homes = [b.footprint for b in merged if b.use == "home"]
    tree = STRtree(known_homes) if known_homes else None

    def among_homes(b: Building) -> bool:
        if not has_fema:
            return True
        if tree is None:
            return False
        gap = float(b.footprint.distance(known_homes[int(tree.nearest(b.footprint))]))
        return params.accessory_gap_m < gap <= params.unknown_home_context_m

    out: list[Building] = []
    for b in merged:
        if b.use == "unknown":
            if params.unknown_home_min_area_m2 <= b.area <= params.unknown_home_max_area_m2 and among_homes(b):
                b = Building(b.id, b.source, b.footprint, "home", inferred=True)
            else:
                continue
        if b.use == "ignore":
            continue
        out.append(b)
    return out


def prepare_buildings(
    raw: Iterable[RawBuilding], frame: SiteFrame, params: SiteCheckParams, excluded_local: Sequence[Geometry] = ()
) -> list[Building]:
    """The occupied buildings (homes, workplaces, schools, medical) inside the search radius."""
    return classify_buildings(merge_buildings(raw, frame, params, excluded_local), params)


def split_on_site(buildings: Sequence[Building], params: SiteCheckParams) -> tuple[list[Building], list[Building]]:
    """(near the pin, the rest): buildings with any part within on_site_radius_m may be part of the site.

    Call it with every merged footprint, not only occupied ones: a site's own sheds and
    plants are usually industrial, and the user needs to see them to mark them.
    """
    near: list[Building] = []
    rest: list[Building] = []
    for b in buildings:
        (near if b.footprint.distance(Point(0.0, 0.0)) <= params.on_site_radius_m else rest).append(b)
    return near, rest
