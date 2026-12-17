"""Saving site check runs and reading corrections (design §5, §7). psycopg 3, SQL kept here."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg
from shapely import Geometry, from_geojson, to_geojson
from shapely.geometry import mapping

from insite.core.sitecheck.corrections import Correction
from insite.core.sitecheck.facts import display_outline, outline_facts
from insite.core.sitecheck.geo import SiteFrame
from insite.core.sitecheck.model import Assessment
from insite.core.sitecheck.params import DEFAULT_PARAMS, SiteCheckParams


def _rose_json(result: Assessment) -> str | None:
    r = result.wind_rose
    if r is None:
        return None
    return json.dumps(
        {
            "source": r.source,
            "hours": r.hours,
            "calm_hours": r.calm_hours,
            "bands_mph": list(r.bands_mph),
            "counts": r.counts,
            "start": r.start.isoformat() if r.start else None,
            "end": r.end.isoformat() if r.end else None,
        }
    )


def save_assessment(
    conn: psycopg.Connection[Any],
    site_id: UUID,
    lat: float,
    lon: float,
    reason: str,
    result: Assessment,
    started_at: datetime,
    boundary: Geometry | None = None,
) -> UUID:
    """Write one run and its findings in a single transaction; returns the run id.

    `boundary` is the confirmed site boundary the run measured from (lon/lat), or None for the pin.
    """
    frame = SiteFrame(lat, lon)
    exit_roads = [
        {
            "name": e.name,
            "class": e.road_class,
            "distance_m": round(e.distance_m, 1),
            "geometry": mapping(frame.to_wgs84(e.line)),
        }
        for e in result.exit_roads
    ]
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """insert into public.assessment_runs
                 (site_id, reason, status, params_version, params, data_versions, wind_rose, exit_roads,
                  summary, stats, warnings, started_at, finished_at, boundary)
               values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now(),
                       extensions.st_setsrid(
                         extensions.st_multi(extensions.st_geomfromgeojson(%s)), 4326
                       )::extensions.geography)
               returning id""",
            (
                site_id,
                reason,
                result.status,
                result.params["version"],
                json.dumps(result.params),
                json.dumps(result.data_versions),
                _rose_json(result),
                json.dumps(exit_roads),
                result.summary,
                json.dumps(result.stats),
                result.warnings,
                started_at,
                None if boundary is None else json.dumps(mapping(boundary)),
            ),
        )
        run_id: UUID = cur.fetchone()[0]  # type: ignore[index]
        for f in result.findings:
            area = frame.to_wgs84(f.outline)
            centroid = frame.to_wgs84(f.outline.centroid)
            cur.execute(
                """insert into public.receptor_clusters
                     (run_id, site_id, finding_key, kind, name, status, user_added, building_count, home_count,
                      area, centroid, distance_m, bearing_deg, compass, sector_min_deg, sector_max_deg,
                      exposure_share, dust_share, source)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s,
                           extensions.st_geogfromtext(%s), extensions.st_geogfromtext(%s),
                           %s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    run_id,
                    site_id,
                    f.id,
                    f.kind,
                    f.name,
                    f.status,
                    f.user_added,
                    f.building_count,
                    f.home_count,
                    area.wkt,
                    centroid.wkt,
                    f.distance_m,
                    f.bearing_deg % 360.0,
                    f.compass,
                    0.0 if f.sector.is_full else f.sector.start_deg,
                    360.0 if f.sector.is_full else f.sector.end_deg,
                    f.exposure_share,
                    f.dust_share,
                    f.source,
                ),
            )
    return run_id


def add_correction(
    conn: psycopg.Connection[Any],
    site_id: UUID,
    lat: float,
    lon: float,
    action: str,
    target_id: UUID | None = None,
    value: dict[str, Any] | None = None,
    user_id: UUID | None = None,
    params: SiteCheckParams = DEFAULT_PARAMS,
) -> UUID:
    """Append a correction. Snapshots the target's outline; an added finding gets its facts computed now."""
    value = dict(value or {})
    frame = SiteFrame(lat, lon)
    with conn.transaction(), conn.cursor() as cur:
        if target_id is not None and "target_outline" not in value:
            cur.execute(
                "select extensions.st_asgeojson(area) from public.receptor_clusters where id = %s", (target_id,)
            )
            row = cur.fetchone()
            if row:
                value["target_outline"] = json.loads(row[0])
        if action == "add":
            outline = display_outline(frame.to_local(from_geojson(json.dumps(value["outline"]))))
            facts = outline_facts(outline, params)
            value.update(
                {
                    "distance_m": round(facts.distance_m, 1),
                    "compass": facts.compass,
                    "sector_min_deg": 0.0 if facts.sector.is_full else round(facts.sector.start_deg, 2),
                    "sector_max_deg": 360.0 if facts.sector.is_full else round(facts.sector.end_deg, 2),
                }
            )
        cur.execute(
            """insert into public.assessment_corrections (site_id, target_id, action, value, user_id)
               values (%s, %s, %s, %s, %s) returning id""",
            (site_id, target_id, action, json.dumps(value), user_id),
        )
        return cur.fetchone()[0]  # type: ignore[index, no-any-return]


def load_corrections(conn: psycopg.Connection[Any], site_id: UUID, lat: float, lon: float) -> list[Correction]:
    """Every correction for a site, in site-local metres, ready for assess(corrections=...)."""
    frame = SiteFrame(lat, lon)
    out: list[Correction] = []
    with conn.cursor() as cur:
        cur.execute(
            """select action, created_at, target_id, value from public.assessment_corrections
                       where site_id = %s order by created_at""",
            (site_id,),
        )
        for action, created_at, target_id, value in cur.fetchall():
            value = dict(value)
            snap = value.pop("target_outline", None)
            target_outline = frame.to_local(from_geojson(json.dumps(snap))) if snap else None
            if "outline" in value:
                value["outline"] = frame.to_local(from_geojson(json.dumps(value["outline"])))
            out.append(Correction(action, created_at, str(target_id) if target_id else None, target_outline, value))
    return out


def geojson_of(geom: Any) -> dict[str, Any]:
    return json.loads(to_geojson(geom))  # type: ignore[no-any-return]
