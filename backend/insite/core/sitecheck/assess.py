"""The site check from loaded inputs to findings (design §4). Pure: no I/O."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Sequence

import numpy as np
from shapely import Geometry, STRtree, union_all

from .buildings import classify_buildings, merge_buildings, split_on_site
from .cluster import group_buildings
from .corrections import Correction, apply_corrections, carry_over, excluded_areas
from .facts import ORIGIN, display_outline, outline_facts
from .geo import SiteFrame
from .model import (
    Assessment,
    Building,
    ExitRoad,
    Finding,
    FindingKind,
    RawParcel,
    Receptor,
    SiteInputs,
)
from .naming import RoadNamer, cluster_name, division_name, fallback_name, make_unique
from .params import DEFAULT_PARAMS, SiteCheckParams
from .receptors import find_receptors
from .summary import summarize
from .windrose import sector_share, wind_rose

NON_VEHICLE_ROADS = frozenset(
    {
        "footway",
        "path",
        "cycleway",
        "pedestrian",
        "steps",
        "bridleway",
        "corridor",
        "sidewalk",
        "crosswalk",
    }
)


def _finding_id(site_key: str, kind: str, geom: Geometry, members: Sequence[str]) -> str:
    c = geom.centroid
    key = f"{site_key}|{kind}|{round(c.x, -1)}|{round(c.y, -1)}|{','.join(sorted(members)[:8])}"
    return hashlib.sha1(key.encode()).hexdigest()[:16]


def _source(buildings: Sequence[Building]) -> str:
    sources = {b.source for b in buildings}
    return "both" if len(sources) > 1 else (next(iter(sources)) if sources else "places")


def _cluster_findings(
    site_key: str,
    groups: list[list[int]],
    buildings: Sequence[Building],
    namer: RoadNamer,
    divisions: list[tuple[str, str, object]],
    params: SiteCheckParams,
    site: Geometry | None = None,
) -> list[Finding]:
    out: list[Finding] = []
    for g in groups:
        members = [buildings[i] for i in g]
        homes = len(members)  # only homes are clustered (design §4.4)
        kind: FindingKind = "homes"
        footprints = union_all([b.footprint for b in members])
        facts = outline_facts(footprints, params, site)
        centroids = [b.centroid for b in members]
        base = division_name(centroids, divisions, params.division_share) or namer.name_for(centroids)
        out.append(
            Finding(
                id=_finding_id(site_key, kind, footprints, [b.id for b in members]),
                kind=kind,
                name=cluster_name(base, kind, homes, facts.distance_m, facts.compass),
                outline=display_outline(footprints),
                distance_m=facts.distance_m,
                bearing_deg=facts.bearing_deg,
                compass=facts.compass,
                sector=facts.sector,
                building_count=len(members),
                home_count=homes,
                source=_source(members),
                member_ids=tuple(b.id for b in members),
            )
        )
    return out


def _receptor_findings(
    site_key: str, receptors: Sequence[Receptor], params: SiteCheckParams, site: Geometry | None = None
) -> list[Finding]:
    out: list[Finding] = []
    for r in receptors:
        facts = outline_facts(r.outline, params, site)
        name = r.name or fallback_name(r.kind, facts.distance_m, facts.compass)
        out.append(
            Finding(
                id=_finding_id(site_key, r.kind, r.outline, [*r.place_ids, *r.building_ids]),
                kind=r.kind,
                name=name,
                outline=display_outline(r.outline),
                distance_m=facts.distance_m,
                bearing_deg=facts.bearing_deg,
                compass=facts.compass,
                sector=facts.sector,
                building_count=len(r.building_ids),
                source=r.source,
                member_ids=(*r.place_ids, *r.building_ids),
            )
        )
    return out


def _near_pin_findings(site_key: str, near: Sequence[Building], params: SiteCheckParams) -> list[Finding]:
    out: list[Finding] = []
    seen: Counter[str] = Counter()
    for b in sorted(near, key=lambda b: b.centroid.distance(ORIGIN)):
        facts = outline_facts(b.footprint, params)
        # Miles are too coarse this close; feet to the building's centre tell them apart.
        feet = round(b.centroid.distance(ORIGIN) / 0.3048 / 10) * 10
        name = f"Building near the pin, {feet:.0f} ft {facts.compass}"
        seen[name] += 1
        if seen[name] > 1:
            name = f"{name} ({seen[name]})"
        out.append(
            Finding(
                id=_finding_id(site_key, "possibly_on_site", b.footprint, [b.id]),
                kind="possibly_on_site",
                name=name,
                outline=display_outline(b.footprint),
                distance_m=facts.distance_m,
                bearing_deg=facts.bearing_deg,
                compass=facts.compass,
                sector=facts.sector,
                building_count=1,
                home_count=int(b.use == "home"),
                source=b.source,
                member_ids=(b.id,),
            )
        )
    return out


def _untyped_on_business_land(
    buildings: list[Building], parcels: Sequence[RawParcel], frame: SiteFrame
) -> list[Building]:
    """Untyped buildings on commercial or industrial parcels are not homes (design §4.2).

    A building FEMA or Overture calls a house keeps its use: a house on business land is still
    somebody's home. Only buildings with no type, which §4.2 might otherwise count as homes, change.
    """
    business = [frame.to_local(p.geometry) for p in parcels if p.land_use in ("industrial", "commercial")]
    if not business:
        return buildings
    tree = STRtree(business)
    out: list[Building] = []
    for b in buildings:
        if b.use == "unknown" and len(tree.query(b.centroid, predicate="intersects")):
            b = Building(b.id, b.source, b.footprint, "ignore")
        out.append(b)
    return out


def assess(
    site_key: str,
    lat: float,
    lon: float,
    inputs: SiteInputs,
    params: SiteCheckParams = DEFAULT_PARAMS,
    corrections: Sequence[Correction] = (),
) -> Assessment:
    frame = SiteFrame(lat, lon)
    warnings: list[str] = []
    site = frame.to_local(inputs.boundary).buffer(0) if inputs.boundary is not None else None
    search_area = site.buffer(params.radius_m, quad_segs=16) if site is not None else None

    excluded = [frame.to_local(g) for g in inputs.excluded_areas] + excluded_areas(corrections)
    merged = merge_buildings(inputs.buildings, frame, params, excluded, search_area)
    merged = _untyped_on_business_land(merged, inputs.parcels, frame)
    on_site: list[Building] = []
    if site is not None:
        # Buildings mostly inside the confirmed boundary are the site, not neighbors.
        on_site = [b for b in merged if b.footprint.intersection(site).area >= 0.5 * b.area]
        on_ids = {b.id for b in on_site}
        merged = [b for b in merged if b.id not in on_ids]
    buildings = classify_buildings(merged, params)
    near: list[Building] = []
    if site is None:
        # No boundary yet: anything near the pin may be part of the site, whatever its use.
        by_id = {b.id: b for b in buildings}
        near, _ = split_on_site(
            [by_id.get(b.id, b) for b in merged if b.area >= params.on_site_min_area_m2 or b.id in by_id], params
        )
    near_ids = {b.id for b in near}
    rest = [b for b in buildings if b.id not in near_ids]

    receptors = find_receptors(inputs.places, buildings, frame, params, site, search_area)
    receptor_buildings = {bid for r in receptors for bid in r.building_ids}
    # Only homes become neighbor findings; businesses are not mapped (decided 2026-12-17).
    to_cluster = [b for b in rest if b.use == "home" and b.id not in receptor_buildings]
    points = np.array([[b.centroid.x, b.centroid.y] for b in to_cluster]).reshape(-1, 2)
    groups = group_buildings(points, params)

    divisions = [(d.name, d.subtype, frame.to_local(d.geometry)) for d in inputs.divisions]
    namer = RoadNamer(
        [(r.name or "", r.road_class, frame.to_local(r.geometry)) for r in inputs.roads], params.name_road_search_m
    )

    clusters = _cluster_findings(site_key, groups, to_cluster, namer, divisions, params, site)
    receptor_findings = _receptor_findings(site_key, receptors, params, site)
    near_findings = _near_pin_findings(site_key, near, params)

    named = sorted(receptor_findings, key=lambda f: f.distance_m) + sorted(clusters, key=lambda f: f.distance_m)
    unique = make_unique([f.name for f in named], [f.compass for f in named], [f.distance_m for f in named])
    for f, n in zip(named, unique, strict=True):
        f.name = n
    findings = named + near_findings  # near-pin names are already unique

    if corrections:
        findings = apply_corrections(findings, carry_over(corrections, findings), params)

    rose = None
    if inputs.wind is not None and len(inputs.wind.speed_ms) > 0:
        rose = wind_rose(inputs.wind)
        for f in findings:
            f.exposure_share = sector_share(inputs.wind, f.sector, params.boost_min_speed_ms)
            f.dust_share = sector_share(inputs.wind, f.sector, params.dust_speed_ms)
    else:
        warnings.append("No wind history: exposure shares are missing; sectors still apply.")

    exit_roads: list[ExitRoad] = []
    for r in inputs.roads:
        if (r.road_class or "") in NON_VEHICLE_ROADS:
            continue
        line = frame.to_local(r.geometry)
        d = float(line.distance(site if site is not None else ORIGIN))
        if d <= params.exit_road_m:
            exit_roads.append(ExitRoad(r.id, r.name, r.road_class, line, d))
    exit_roads.sort(key=lambda e: e.distance_m)

    stats: dict[str, int | float] = {
        "buildings_used": len(buildings),
        "buildings_inferred_homes": sum(1 for b in buildings if b.inferred),
        "buildings_near_pin": len(near),
        "buildings_on_site": len(on_site),
        "clusters": len(clusters),
        "homes": sum(f.home_count for f in clusters if f.kind == "homes"),
        "receptors": len(receptor_findings),
        "exit_roads": len(exit_roads),
    }
    data_versions = dict(inputs.data_versions)
    if inputs.wind is not None:
        data_versions.setdefault("wind", inputs.wind.source)
    return Assessment(
        status="partial" if rose is None else "done",
        params=params.as_dict(),
        data_versions=data_versions,
        findings=findings,
        exit_roads=exit_roads,
        wind_rose=rose,
        summary=summarize(findings, params.radius_m, from_boundary=site is not None),
        stats=stats,
        warnings=warnings,
    )
