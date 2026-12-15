"""Site-centred coordinates, bearings, compass words and arcs (design §4.1, §4.7).

Geometry is projected to an azimuthal equidistant projection centred on the site pin.
In that frame a point's distance from (0, 0) is its true distance from the site and
atan2(x, y) is its true bearing, so no further correction is needed.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import cached_property

import numpy as np
from pyproj import CRS, Transformer
from shapely import Geometry
from shapely import transform as shapely_transform
from shapely.geometry import Point

COMPASS_16 = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")
COMPASS_8 = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
COMPASS_WORDS = {
    "N": "north",
    "NE": "northeast",
    "E": "east",
    "SE": "southeast",
    "S": "south",
    "SW": "southwest",
    "W": "west",
    "NW": "northwest",
}
METRES_PER_MILE = 1609.344


@dataclass(frozen=True)
class SiteFrame:
    """Projection to and from metres around a site pin."""

    lat: float
    lon: float

    @cached_property
    def _crs(self) -> CRS:
        return CRS.from_proj4(
            f"+proj=aeqd +lat_0={self.lat} +lon_0={self.lon} +x_0=0 +y_0=0 +ellps=WGS84 +units=m +no_defs"
        )

    @cached_property
    def _fwd(self) -> Transformer:
        return Transformer.from_crs("EPSG:4326", self._crs, always_xy=True)

    @cached_property
    def _inv(self) -> Transformer:
        return Transformer.from_crs(self._crs, "EPSG:4326", always_xy=True)

    def to_local(self, geom: Geometry) -> Geometry:
        """WGS 84 (lon, lat) → metres east/north of the pin."""
        return shapely_transform(geom, self._fwd.transform, interleaved=False)

    def to_wgs84(self, geom: Geometry) -> Geometry:
        """Metres east/north of the pin → WGS 84 (lon, lat)."""
        return shapely_transform(geom, self._inv.transform, interleaved=False)

    def lonlat_bbox(self, radius_m: float) -> tuple[float, float, float, float]:
        """(xmin, ymin, xmax, ymax) in degrees that contains the circle of radius_m."""
        r = radius_m * 1.02
        corners = [self.to_wgs84(Point(x, y)) for x in (-r, r) for y in (-r, r)]
        xs = [float(c.x) for c in corners]
        ys = [float(c.y) for c in corners]
        return min(xs), min(ys), max(xs), max(ys)


def bearing_deg(x: float, y: float) -> float:
    """Bearing from the pin to a local point, degrees clockwise from north, in [0, 360)."""
    return math.degrees(math.atan2(x, y)) % 360.0


def bearings_deg(xy: np.ndarray) -> np.ndarray:
    """Vectorised bearing for an (n, 2) array of local points."""
    out: np.ndarray = np.degrees(np.arctan2(xy[:, 0], xy[:, 1])) % 360.0
    return out


def compass16_index(deg: float) -> int:
    return int(((deg % 360.0) + 11.25) // 22.5) % 16


def compass16(deg: float) -> str:
    return COMPASS_16[compass16_index(deg)]


def compass8(deg: float) -> str:
    return COMPASS_8[int(((deg % 360.0) + 22.5) // 45.0) % 8]


def miles_label(metres: float) -> str:
    """'0.4 mi'; never below 0.1."""
    return f"{max(0.1, round(metres / METRES_PER_MILE, 1)):.1f} mi"


@dataclass(frozen=True)
class Arc:
    """A clockwise arc of bearings from start_deg, width_deg wide. width ≥ 360 = all directions."""

    start_deg: float
    width_deg: float

    @property
    def is_full(self) -> bool:
        return self.width_deg >= 360.0

    @property
    def end_deg(self) -> float:
        return (self.start_deg + min(self.width_deg, 360.0)) % 360.0

    def contains(self, deg: float) -> bool:
        if self.is_full:
            return True
        delta = (deg - self.start_deg) % 360.0
        if delta > 360.0 - 1e-9:  # just below start, by rounding
            delta = 0.0
        return delta <= self.width_deg + 1e-9

    def widened(self, by_deg: float) -> Arc:
        w = self.width_deg + 2 * by_deg
        if w >= 360.0:
            return Arc(0.0, 360.0)
        return Arc((self.start_deg - by_deg) % 360.0, w)

    def turned(self, by_deg: float = 180.0) -> Arc:
        if self.is_full:
            return self
        return Arc((self.start_deg + by_deg) % 360.0, self.width_deg)


def covering_arc(bearings: Iterable[float]) -> Arc:
    """Smallest clockwise arc that contains every bearing (drop the largest gap)."""
    b = np.sort(np.asarray(list(bearings), dtype=float) % 360.0)
    if b.size == 0:
        raise ValueError("covering_arc needs at least one bearing")
    if b.size == 1:
        return Arc(float(b[0]), 0.0)
    gaps = np.diff(np.concatenate([b, [b[0] + 360.0]]))
    i = int(np.argmax(gaps))
    largest = float(gaps[i])
    start = float(b[(i + 1) % b.size])
    return Arc(start, max(0.0, 360.0 - largest))


def geometry_bearings(geoms: Sequence[Geometry]) -> list[float]:
    """Bearings from the pin to every vertex of the given local geometries."""
    out: list[float] = []
    for g in geoms:
        parts = getattr(g, "geoms", [g])
        for p in parts:
            coords = p.exterior.coords if hasattr(p, "exterior") else p.coords
            out.extend(bearing_deg(x, y) for x, y, *_ in coords)
    return out
