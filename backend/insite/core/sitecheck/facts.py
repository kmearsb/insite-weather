"""Distance, direction and exposure sector for any outline (design §4.5, §4.7)."""

from __future__ import annotations

from dataclasses import dataclass

from shapely import Geometry
from shapely.geometry import Point, Polygon

from .geo import Arc, bearing_deg, compass8, covering_arc, geometry_bearings
from .params import SiteCheckParams

ORIGIN = Point(0.0, 0.0)


@dataclass(frozen=True)
class OutlineFacts:
    distance_m: float
    bearing_deg: float
    compass: str
    toward: Arc  # bearings from the pin that cover the outline, widened
    sector: Arc  # wind-from directions: `toward` turned around


def outline_facts(outline: Geometry, params: SiteCheckParams) -> OutlineFacts:
    distance = float(outline.distance(ORIGIN))
    c = outline.centroid
    bearing = bearing_deg(c.x, c.y)
    if outline.covers(ORIGIN):
        toward = Arc(0.0, 360.0)
    else:
        toward = covering_arc(geometry_bearings([outline])).widened(params.sector_widen_deg)
    return OutlineFacts(distance, bearing, compass8(bearing), toward, toward.turned(180.0))


def display_outline(geom: Geometry) -> Polygon:
    """A single polygon for the map: the convex hull of the footprints."""
    hull = geom.convex_hull
    if isinstance(hull, Polygon) and not hull.is_empty:
        return hull
    return hull.buffer(5.0)
