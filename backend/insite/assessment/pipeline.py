"""Load a site's data and run the site check (design §2, §4)."""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from insite.core.sitecheck.assess import assess
from insite.core.sitecheck.corrections import Correction
from insite.core.sitecheck.geo import SiteFrame
from insite.core.sitecheck.model import Assessment, RawBuilding, SiteInputs, WindSeries
from insite.core.sitecheck.params import DEFAULT_PARAMS, SiteCheckParams

from .overture import OvertureSource

log = logging.getLogger(__name__)
Bbox = tuple[float, float, float, float]


class BuildingReader(Protocol):
    @property
    def version(self) -> str: ...

    def buildings(self, bbox: Bbox) -> list[RawBuilding]: ...


class WindReader(Protocol):
    def series(self, lat: float, lon: float, years: int = 3) -> WindSeries: ...


@dataclass
class Sources:
    overture: OvertureSource | None = None
    fema: BuildingReader | None = None
    wind: WindReader | None = None


@dataclass
class LoadReport:
    timings_s: dict[str, float] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def load_inputs(
    lat: float, lon: float, sources: Sources, params: SiteCheckParams = DEFAULT_PARAMS, report: LoadReport | None = None
) -> SiteInputs:
    report = report or LoadReport()
    bbox = SiteFrame(lat, lon).lonlat_bbox(params.radius_m)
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
    return SiteInputs(buildings, places, roads, divisions, wind, versions)


def run_site_check(
    site_key: str,
    lat: float,
    lon: float,
    sources: Sources,
    params: SiteCheckParams = DEFAULT_PARAMS,
    corrections: Sequence[Correction] = (),
    inputs: SiteInputs | None = None,
) -> Assessment:
    report = LoadReport()
    inputs = inputs if inputs is not None else load_inputs(lat, lon, sources, params, report)
    t = time.perf_counter()
    result = assess(site_key, lat, lon, inputs, params, corrections)
    report.timings_s["assess"] = round(time.perf_counter() - t, 2)
    result.warnings = report.warnings + result.warnings
    result.stats.update({f"seconds_{k}": v for k, v in report.timings_s.items()})
    return result
