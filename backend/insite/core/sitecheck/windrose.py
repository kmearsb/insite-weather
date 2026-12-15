"""Wind rose and the share of hours that blow toward each finding (design §4.8)."""

from __future__ import annotations

import numpy as np

from .geo import Arc
from .model import WindRose, WindSeries
from .params import MPH

BANDS_MPH = (8.0, 15.0, 20.0)
CALM_MS = 0.5


def _valid(series: WindSeries) -> tuple[np.ndarray, np.ndarray]:
    s = np.asarray(series.speed_ms, dtype=float)
    d = np.asarray(series.from_deg, dtype=float) % 360.0
    ok = np.isfinite(s) & np.isfinite(d)
    return s[ok], d[ok]


def wind_rose(series: WindSeries, bands_mph: tuple[float, ...] = BANDS_MPH) -> WindRose:
    s, d = _valid(series)
    calm = s < CALM_MS
    sector = (((d + 11.25) // 22.5) % 16).astype(int)
    band = np.digitize(s / MPH, bands_mph)  # 0 = below the first band edge
    counts = np.zeros((16, len(bands_mph) + 1), dtype=int)
    np.add.at(counts, (sector[~calm], band[~calm]), 1)
    return WindRose(series.source, int(s.size), int(calm.sum()), bands_mph, counts.tolist(), series.start, series.end)


def sector_share(series: WindSeries, arc: Arc, min_speed_ms: float) -> float:
    """Share of all valid hours with wind ≥ min_speed_ms coming from inside the arc."""
    s, d = _valid(series)
    if s.size == 0:
        return 0.0
    if arc.is_full:
        inside = np.ones_like(d, dtype=bool)
    else:
        inside = ((d - arc.start_deg) % 360.0) <= arc.width_deg + 1e-9
    return float(np.count_nonzero(inside & (s >= min_speed_ms)) / s.size)


def from_uv(u: np.ndarray, v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Speed (m/s) and the direction the wind blows FROM, from eastward/northward components."""
    speed = np.hypot(u, v)
    from_deg = (np.degrees(np.arctan2(-u, -v)) + 360.0) % 360.0
    return speed, from_deg
