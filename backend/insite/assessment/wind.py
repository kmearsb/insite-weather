"""Wind history readers (design §3, §4.8).

- UrmaZarr: NOAA URMA hourly analysis from dynamical.org's Icechunk Zarr copy. Production.
  The repository prefix and variable names come from dynamical.org's catalog and must be
  confirmed (design open question 2), so they are parameters, not guesses baked in.
- IemAsos: hourly observations from the nearest airport station via the Iowa Environmental
  Mesonet archive. Development fallback; the run records it as station-based.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from insite.core.sitecheck.model import WindSeries
from insite.core.sitecheck.windrose import from_uv

KNOT = 0.514444


def last_complete_months(years: int, now: datetime | None = None) -> tuple[datetime, datetime]:
    """[start, end) covering `years` whole years that end at the start of the current month."""
    now = now or datetime.now(UTC)
    end = datetime(now.year, now.month, 1, tzinfo=UTC)
    return end.replace(year=end.year - years), end


@dataclass
class UrmaZarr:
    prefix: str  # path of the Icechunk repository inside the bucket
    bucket: str = "dynamical-noaa-urma"
    region: str = "us-west-2"
    u_var: str = "wind_u_10m"
    v_var: str = "wind_v_10m"

    def series(self, lat: float, lon: float, years: int = 3) -> WindSeries:
        import icechunk
        import xarray as xr

        storage = icechunk.s3_storage(bucket=self.bucket, prefix=self.prefix, region=self.region, anonymous=True)
        repo = icechunk.Repository.open(storage)
        ds = xr.open_zarr(repo.readonly_session(branch="main").store, consolidated=False, chunks=None)
        point = _nearest_point(ds, lat, lon)
        start, end = last_complete_months(years)
        time_dim = "time" if "time" in point.dims else next(iter(point.dims))
        point = point.sel(
            {
                time_dim: slice(
                    np.datetime64(start.replace(tzinfo=None)),
                    np.datetime64((end - timedelta(hours=1)).replace(tzinfo=None)),
                )
            }
        )
        u = np.asarray(point[self.u_var].values, dtype=float)
        v = np.asarray(point[self.v_var].values, dtype=float)
        speed, frm = from_uv(u, v)
        return WindSeries(speed, frm, f"NOAA URMA via dynamical.org ({self.prefix})", start, end)


def _nearest_point(ds, lat: float, lon: float):  # type: ignore[no-untyped-def]
    lat_name = "latitude" if "latitude" in ds.coords else "lat"
    lon_name = "longitude" if "longitude" in ds.coords else "lon"
    lats, lons = ds[lat_name], ds[lon_name]
    if lats.ndim == 1:
        lon_q = lon % 360 if float(lons.max()) > 180 else lon
        return ds.sel({lat_name: lat, lon_name: lon_q}, method="nearest")
    lon_arr = np.asarray(lons.values, dtype=float)
    lon_arr = np.where(lon_arr > 180, lon_arr - 360, lon_arr)
    d2 = (np.asarray(lats.values) - lat) ** 2 + ((lon_arr - lon) * np.cos(np.radians(lat))) ** 2
    idx = np.unravel_index(int(np.nanargmin(d2)), d2.shape)
    return ds.isel(dict(zip(lats.dims, idx, strict=True)))


@dataclass
class IemAsos:
    station: str  # e.g. "SMX" (Santa Maria), without the leading K
    base_url: str = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
    timeout_s: float = 120.0

    def series(self, lat: float, lon: float, years: int = 3) -> WindSeries:
        import httpx

        start, end = last_complete_months(years)
        params: list[tuple[str, str | int | float | bool | None]] = [
            ("station", self.station),
            ("data", "sknt"),
            ("data", "drct"),
            ("year1", start.year),
            ("month1", start.month),
            ("day1", 1),
            ("year2", end.year),
            ("month2", end.month),
            ("day2", 1),
            ("tz", "Etc/UTC"),
            ("format", "onlycomma"),
            ("latlon", "no"),
            ("elev", "no"),
            ("missing", "M"),
            ("trace", "T"),
            ("direct", "no"),
            ("report_type", "3"),
        ]
        resp = httpx.get(
            self.base_url, params=params, timeout=self.timeout_s, headers={"User-Agent": "insiteweather.com site check"}
        )
        resp.raise_for_status()
        speed, frm = parse_iem_csv(resp.text)
        return WindSeries(speed, frm, f"ASOS station K{self.station} via Iowa Environmental Mesonet", start, end)


def parse_iem_csv(text: str) -> tuple[np.ndarray, np.ndarray]:
    """One reading per clock hour (the first), knots → m/s; 'M' → NaN; calm stays 0."""
    seen: set[str] = set()
    speeds: list[float] = []
    dirs: list[float] = []
    for row in csv.DictReader(io.StringIO(text)):
        valid = (row.get("valid") or "")[:13]  # 'YYYY-MM-DD HH'
        if not valid or valid in seen:
            continue
        seen.add(valid)

        speeds.append(_num(row, "sknt") * KNOT)
        dirs.append(_num(row, "drct"))
    return np.array(speeds), np.array(dirs)


def _num(row: dict[str, str], key: str) -> float:
    v = (row.get(key) or "M").strip()
    return float(v) if v not in ("M", "") else float("nan")


def save_wind(series: WindSeries, path: Path) -> None:
    """Freeze a wind series (float32, compressed) so a run can be repeated offline."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as fh:
        np.savez_compressed(
            fh,
            speed_ms=series.speed_ms.astype(np.float32),
            from_deg=series.from_deg.astype(np.float32),
            source=np.array(series.source),
            start=np.array(series.start.isoformat() if series.start else ""),
            end=np.array(series.end.isoformat() if series.end else ""),
        )


@dataclass
class WindFile:
    """A wind series saved by save_wind()."""

    path: Path

    def series(self, lat: float, lon: float, years: int = 3) -> WindSeries:
        with np.load(self.path) as z:
            start, end = str(z["start"]), str(z["end"])
            return WindSeries(
                z["speed_ms"].astype(float),
                z["from_deg"].astype(float),
                f"{z['source']} (saved {self.path.name})",
                datetime.fromisoformat(start) if start else None,
                datetime.fromisoformat(end) if end else None,
            )
