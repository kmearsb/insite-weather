"""Load a site's data and run the site check (design §2, §4)."""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Protocol

from shapely import Geometry

from insite.core.sitecheck.assess import assess
from insite.core.sitecheck.corrections import Correction
from insite.core.sitecheck.geo import SiteFrame
from insite.core.sitecheck.model import Assessment, RawBuilding, RawParcel, SiteInputs, WindSeries
from insite.core.sitecheck.params import DEFAULT_PARAMS, SiteCheckParams

from .overture import OvertureSource

log = logging.getLogger(__name__)
Bbox = tuple[float, float, float, float]


class BuildingReader(Protocol):
    @property
    def version(self) -> str: ...

    def buildings(self, bbox: Bbox) -> list[RawBuilding]: ...


class ParcelReader(Protocol):
    @property
    def version(self) -> str: ...

    def parcels(self, bbox: Bbox) -> list[RawParcel]: ...


class WindReader(Protocol):
    def series(self, lat: float, lon: float, years: int = 3) -> WindSeries: ...


@dataclass
class Sources:
    overture: OvertureSource | None = None
    fema: BuildingReader | None = None
    wind: WindReader | None = None
    parcels: ParcelReader | None = None


@dataclass
class LoadReport:
    timings_s: dict[str, float] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def search_bbox(lat: float, lon: float, params: SiteCheckParams, boundary: Geometry | None = None) -> Bbox:
    """radius_m around the pin, or around the whole boundary when there is one (lon/lat)."""
    frame = SiteFrame(lat, lon)
    if boundary is None:
        return frame.lonlat_bbox(params.radius_m)
    area = frame.to_wgs84(frame.to_local(boundary).buffer(params.radius_m, quad_segs=8))
    x0, y0, x1, y1 = area.bounds
    return (x0, y0, x1, y1)


def load_inputs(
    lat: float,
    lon: float,
    sources: Sources,
    params: SiteCheckParams = DEFAULT_PARAMS,
    report: LoadReport | None = None,
    boundary: Geometry | None = None,
) -> SiteInputs:
    report = report or LoadReport()
    bbox = search_bbox(lat, lon, params, boundary)
    versions: dict[str, str] = {}

    def timed(name: str, fn):  # type: ignore[no-untyped-def]
        t = time.perf_counter()
        out = fn()
        report.timings_s[name] = round(time.perf_counter() - t, 2)
        return out

    buildings: list[RawBuilding] = []
    if sources.fema is not None:
        buildings += timed("fema", lambda: sources.fema.buildings(bbox))
        versions["fema"] = sources.fema.version
    places, roads, divisions = [], [], []
    if sources.overture is not None:
        ov = sources.overture
        buildings += timed("overture_buildings", lambda: ov.buildings(bbox))
        places = timed("overture_places", lambda: ov.places(bbox))
        roads = timed("overture_roads", lambda: ov.roads(bbox))
        divisions = timed("overture_divisions", lambda: ov.divisions(bbox))
        versions["overture"] = ov.release + (f" (local extract {ov.base})" if ov.is_local else "")
    parcels: list[RawParcel] = []
    if sources.parcels is not None:
        pr = sources.parcels
        parcels = timed("parcels", lambda: pr.parcels(bbox))
        versions["parcels"] = pr.version
    if not buildings:
        report.warnings.append("No building data was loaded: no FEMA source and no Overture source.")

    wind = None
    if sources.wind is not None:
        try:
            wind = timed("wind", lambda: sources.wind.series(lat, lon, params.wind_years))
            versions["wind"] = wind.source
            if wind.start and wind.end:
                versions["wind_period"] = f"{wind.start:%Y-%m-%d} to {wind.end:%Y-%m-%d}"
        except Exception as exc:  # the run still finishes, marked partial
            log.warning("wind history failed: %s", exc)
            report.warnings.append(f"Wind history failed: {exc}")
    return SiteInputs(buildings, places, roads, divisions, wind, versions, parcels=parcels, boundary=boundary)


def run_site_check(
    site_key: str,
    lat: float,
    lon: float,
    sources: Sources,
    params: SiteCheckParams = DEFAULT_PARAMS,
    corrections: Sequence[Correction] = (),
    inputs: SiteInputs | None = None,
    boundary: Geometry | None = None,
) -> Assessment:
    """Run the check. In production `boundary` is the site's confirmed boundary (lon/lat)."""
    report = LoadReport()
    inputs = inputs if inputs is not None else load_inputs(lat, lon, sources, params, report, boundary)
    if boundary is not None and inputs.boundary is None:
        inputs = replace(inputs, boundary=boundary)
    t = time.perf_counter()
    result = assess(site_key, lat, lon, inputs, params, corrections)
    report.timings_s["assess"] = round(time.perf_counter() - t, 2)
    result.warnings = report.warnings + result.warnings
    result.stats.update({f"seconds_{k}": v for k, v in report.timings_s.items()})
    return result
