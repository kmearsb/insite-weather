"""Distance, direction and exposure sector for any outline (design §4.5, §4.7)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from shapely import Geometry
from shapely.geometry import Point, Polygon

from .geo import Arc, bearing_deg, bearings_deg, compass8, covering_arc, geometry_bearings
from .params import SiteCheckParams

ORIGIN = Point(0.0, 0.0)


@dataclass(frozen=True)
class OutlineFacts:
    distance_m: float
    bearing_deg: float
    compass: str
    toward: Arc  # bearings from the pin that cover the outline, widened
    sector: Arc  # wind-from directions: `toward` turned around


def _hull_xy(g: Geometry) -> np.ndarray:
    hull = g.convex_hull
    coords = hull.exterior.coords if hasattr(hull, "exterior") else hull.coords
    return np.asarray(coords, dtype=float)[:, :2]


def outline_facts(outline: Geometry, params: SiteCheckParams, site: Geometry | None = None) -> OutlineFacts:
    """Facts measured from the site boundary (local metres), or from the pin when there is none.

    With a boundary, the sector holds every direction that leads from some point of the site
    to some point of the outline. Both shapes are taken as their convex hulls, which can only
    widen the sector (the strict direction).
    """
    if site is not None:
        return _facts_from_site(outline, site, params)
    distance = float(outline.distance(ORIGIN))
    c = outline.centroid
    bearing = bearing_deg(c.x, c.y)
    if outline.covers(ORIGIN):
        toward = Arc(0.0, 360.0)
    else:
        toward = covering_arc(geometry_bearings([outline])).widened(params.sector_widen_deg)
    return OutlineFacts(distance, bearing, compass8(bearing), toward, toward.turned(180.0))


def _facts_from_site(outline: Geometry, site: Geometry, params: SiteCheckParams) -> OutlineFacts:
    distance = float(outline.distance(site))
    a, b = site.centroid, outline.centroid
    bearing = bearing_deg(b.x - a.x, b.y - a.y)
    if distance < 1.0:
        toward = Arc(0.0, 360.0)
    else:
        src, dst = _hull_xy(site), _hull_xy(outline)
        diffs = (dst[None, :, :] - src[:, None, :]).reshape(-1, 2)
        toward = covering_arc(bearings_deg(diffs)).widened(params.sector_widen_deg)
    return OutlineFacts(distance, bearing, compass8(bearing), toward, toward.turned(180.0))


def display_outline(geom: Geometry) -> Polygon:
    """A single polygon for the map: the convex hull of the footprints."""
    hull = geom.convex_hull
    if isinstance(hull, Polygon) and not hull.is_empty:
        return hull
    return hull.buffer(5.0)
