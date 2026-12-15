"""Data shapes shared by the site check steps.

Raw* types are what the readers return, in WGS 84. Everything else is in site-local
metres (see geo.SiteFrame) until the output step converts it back.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

import numpy as np
from shapely import Geometry
from shapely.geometry import LineString, Point, Polygon

from .geo import Arc

Use = Literal["home", "workplace", "school", "medical", "ignore", "unknown"]
FindingKind = Literal[
    "homes", "workplaces", "school", "child_care", "hospital", "care_home", "park", "possibly_on_site"
]
ReceptorKind = Literal["school", "child_care", "hospital", "care_home", "park"]
Status = Literal["unconfirmed", "confirmed", "removed"]
RunStatus = Literal["done", "partial", "failed"]

OCCUPIED_USES: frozenset[str] = frozenset({"home", "workplace", "school", "medical"})
RECEPTOR_KINDS: frozenset[str] = frozenset({"school", "child_care", "hospital", "care_home", "park"})


# ---- reader outputs (WGS 84) -------------------------------------------------------------


@dataclass(frozen=True)
class RawBuilding:
    id: str
    source: Literal["fema", "overture"]
    geometry: Geometry  # Polygon or MultiPolygon, lon/lat
    occupancy: str | None = None  # FEMA OCC_CLS
    subtype: str | None = None  # Overture subtype
    cls: str | None = None  # Overture class
    name: str | None = None


@dataclass(frozen=True)
class RawPlace:
    id: str
    name: str | None
    geometry: Point
    taxonomy_primary: str | None = None
    taxonomy_hierarchy: tuple[str, ...] = ()
    taxonomy_alternates: tuple[str, ...] = ()
    basic_category: str | None = None
    confidence: float | None = None
    operating_status: str | None = None


LandUse = Literal["residential", "commercial", "industrial", "exempt", "mixed", "other"]


@dataclass(frozen=True)
class RawParcel:
    """A tax parcel. owner is kept only for non-residential parcels (it names people otherwise)."""

    id: str
    geometry: Geometry  # Polygon or MultiPolygon, lon/lat
    land_use: LandUse | None = None
    use_desc: str | None = None
    owner: str | None = None
    address: str | None = None


@dataclass(frozen=True)
class RawRoad:
    id: str
    name: str | None
    road_class: str | None
    geometry: LineString


@dataclass(frozen=True)
class RawDivision:
    id: str
    name: str
    subtype: str
    geometry: Geometry


@dataclass(frozen=True)
class WindSeries:
    """Hourly wind at the site: speed (m/s) and the direction it blows FROM (degrees)."""

    speed_ms: np.ndarray
    from_deg: np.ndarray
    source: str
    start: datetime | None = None
    end: datetime | None = None


@dataclass(frozen=True)
class SiteInputs:
    buildings: list[RawBuilding]
    places: list[RawPlace]
    roads: list[RawRoad]
    divisions: list[RawDivision]
    wind: WindSeries | None
    data_versions: dict[str, str] = field(default_factory=dict)
    excluded_areas: list[Geometry] = field(default_factory=list)  # lon/lat; marked "part of the site"
    parcels: list[RawParcel] = field(default_factory=list)
    # The confirmed site boundary (lon/lat). None = measure from the pin (demo and quick looks only).
    boundary: Geometry | None = None


# ---- local working shapes ----------------------------------------------------------------


@dataclass(frozen=True)
class Building:
    id: str
    source: Literal["fema", "overture"]
    footprint: Geometry  # local metres
    use: Use
    inferred: bool = False  # True when an untyped footprint was counted as a home

    @property
    def centroid(self) -> Point:
        return self.footprint.centroid

    @property
    def area(self) -> float:
        return float(self.footprint.area)


@dataclass(frozen=True)
class Receptor:
    kind: ReceptorKind
    name: str | None
    outline: Geometry  # local metres
    source: Literal["places", "fema"]
    place_ids: tuple[str, ...] = ()
    building_ids: tuple[str, ...] = ()
    confidence: float | None = None


@dataclass(frozen=True)
class ExposureSector:
    """Wind-from directions that carry dust from the site toward a finding."""

    finding_id: str
    name: str
    kind: FindingKind
    distance_m: float
    compass: str
    arc: Arc
    status: Status = "unconfirmed"

    @property
    def min_deg(self) -> float:
        return 0.0 if self.arc.is_full else self.arc.start_deg

    @property
    def max_deg(self) -> float:
        return 360.0 if self.arc.is_full else self.arc.end_deg


@dataclass
class Finding:
    id: str
    kind: FindingKind
    name: str
    outline: Polygon  # local metres
    distance_m: float
    bearing_deg: float
    compass: str  # 8-point word for display
    sector: Arc  # wind-from arc
    building_count: int = 0
    home_count: int = 0
    source: str = "fema"
    member_ids: tuple[str, ...] = ()
    exposure_share: float | None = None
    dust_share: float | None = None
    status: Status = "unconfirmed"
    user_added: bool = False

    def to_sector(self) -> ExposureSector:
        return ExposureSector(self.id, self.name, self.kind, self.distance_m, self.compass, self.sector, self.status)


@dataclass
class ExitRoad:
    id: str
    name: str | None
    road_class: str | None
    line: LineString  # local metres
    distance_m: float


@dataclass
class WindRose:
    source: str
    hours: int
    calm_hours: int
    bands_mph: tuple[float, ...]
    counts: list[list[int]]  # 16 sectors (N first, clockwise) × len(bands)+1
    start: datetime | None = None
    end: datetime | None = None


@dataclass
class Assessment:
    status: RunStatus
    params: dict[str, object]
    data_versions: dict[str, str]
    findings: list[Finding]
    exit_roads: list[ExitRoad]
    wind_rose: WindRose | None
    summary: str
    stats: dict[str, int | float]
    warnings: list[str] = field(default_factory=list)

    def sectors(self) -> list[ExposureSector]:
        """What the hourly check uses: every finding that can receive dust and isn't removed."""
        return [f.to_sector() for f in self.findings if f.status != "removed" and f.kind != "possibly_on_site"]
