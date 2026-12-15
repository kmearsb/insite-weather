"""FEMA USA Structures readers (design §3).

Production reads a GeoParquet file per state, built once with `geo-build` from FEMA's
state download (a zipped File Geodatabase). Development can query FEMA's feature service
instead, which needs no download.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import shapely

from insite.core.sitecheck.model import RawBuilding

Bbox = tuple[float, float, float, float]
FEATURE_SERVICE_URL = (
    "https://services2.arcgis.com/FiaPA4ga0iQKduv3/ArcGIS/rest/services/USA_Structures_View/FeatureServer/0"
)


@dataclass
class FemaParquet:
    """A GeoParquet file written by geo_build(): build_id, occ_cls, wkb, xmin, xmax, ymin, ymax."""

    path: Path

    @property
    def version(self) -> str:
        meta = self.path.with_suffix(".json")
        if meta.exists():
            info = json.loads(meta.read_text(encoding="utf-8"))
            if info.get("source_date") == "extract":
                return f"{info.get('source')} (local extract {self.path.parent.as_posix()})"
            return f"FEMA USA Structures {info.get('state', '')} ({info.get('source_date', 'unknown date')})"
        return f"FEMA USA Structures ({self.path.name})"

    def buildings(self, bbox: Bbox) -> list[RawBuilding]:
        import duckdb

        xmin, ymin, xmax, ymax = bbox
        rows = duckdb.execute(
            f"SELECT build_id, occ_cls, wkb FROM read_parquet('{self.path.as_posix()}') "
            f"WHERE xmin <= {xmax} AND xmax >= {xmin} AND ymin <= {ymax} AND ymax >= {ymin}"
        ).fetchall()
        return [RawBuilding(f"fema-{bid}", "fema", shapely.from_wkb(wkb), occupancy=occ) for bid, occ, wkb in rows]


@dataclass
class FemaFeatureService:
    """FEMA's public feature service, paged by envelope. For development; production uses FemaParquet."""

    url: str = FEATURE_SERVICE_URL
    page_size: int = 2000
    timeout_s: float = 60.0

    @property
    def version(self) -> str:
        return f"FEMA USA Structures feature service ({self.url})"

    def buildings(self, bbox: Bbox) -> list[RawBuilding]:
        import httpx

        xmin, ymin, xmax, ymax = bbox
        out: list[RawBuilding] = []
        offset = 0
        with httpx.Client(timeout=self.timeout_s, headers={"User-Agent": "insiteweather.com site check"}) as client:
            while True:
                params: dict[str, Any] = {
                    "where": "1=1",
                    "geometry": f"{xmin},{ymin},{xmax},{ymax}",
                    "geometryType": "esriGeometryEnvelope",
                    "inSR": 4326,
                    "spatialRel": "esriSpatialRelIntersects",
                    "outFields": "BUILD_ID,OCC_CLS",
                    "returnGeometry": "true",
                    "outSR": 4326,
                    "f": "geojson",
                    "resultOffset": offset,
                    "resultRecordCount": self.page_size,
                }
                resp = client.get(f"{self.url}/query", params=params)
                resp.raise_for_status()
                data = resp.json()
                feats = data.get("features", [])
                for f in feats:
                    props = f.get("properties") or {}
                    geom = shapely.geometry.shape(f["geometry"])
                    out.append(
                        RawBuilding(f"fema-{props.get('BUILD_ID')}", "fema", geom, occupancy=props.get("OCC_CLS"))
                    )
                if len(feats) < self.page_size and not data.get("properties", {}).get("exceededTransferLimit"):
                    break
                offset += len(feats)
        return out


def save_fema_extract(buildings: list[RawBuilding], out: Path, version: str) -> int:
    """Write FEMA buildings (e.g. from the feature service) in the format FemaParquet reads."""
    import duckdb

    out.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE f (build_id VARCHAR, occ_cls VARCHAR, wkb BLOB, "
        "xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE)"
    )
    rows = []
    for b in sorted(buildings, key=lambda b: b.id):
        xmin, ymin, xmax, ymax = b.geometry.bounds
        rows.append((b.id.removeprefix("fema-"), b.occupancy, shapely.to_wkb(b.geometry), xmin, xmax, ymin, ymax))
    if rows:
        con.executemany("INSERT INTO f VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    con.execute(f"COPY (SELECT * FROM f ORDER BY ymin, xmin) TO '{out.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    out.with_suffix(".json").write_text(
        json.dumps({"state": "", "source": version, "source_date": "extract", "rows": len(rows)}, indent=2),
        encoding="utf-8",
    )
    return len(rows)


def geo_build(source: str, out: Path, state: str = "", source_date: str = "", layer: str | None = None) -> int:
    """Convert a FEMA state File Geodatabase (path or .zip) to the GeoParquet FemaParquet reads."""
    import duckdb

    con = duckdb.connect()
    con.execute("INSTALL spatial")
    con.execute("LOAD spatial")
    src = f"/vsizip/{source}" if source.endswith(".zip") else source
    layer_arg = f", layer='{layer}'" if layer else ""
    out.parent.mkdir(parents=True, exist_ok=True)
    con.execute(
        f"""COPY (
              SELECT CAST(BUILD_ID AS VARCHAR) AS build_id, OCC_CLS AS occ_cls, ST_AsWKB(geom) AS wkb,
                     ST_XMin(geom) AS xmin, ST_XMax(geom) AS xmax, ST_YMin(geom) AS ymin, ST_YMax(geom) AS ymax
              FROM ST_Read('{src}'{layer_arg})
              ORDER BY ymin, xmin
            ) TO '{out}' (FORMAT PARQUET, ROW_GROUP_SIZE 20000)"""
    )
    n = int(con.execute(f"SELECT count(*) FROM read_parquet('{out}')").fetchone()[0])  # type: ignore[index]
    out.with_suffix(".json").write_text(
        json.dumps({"state": state, "source": source, "source_date": source_date, "rows": n}, indent=2),
        encoding="utf-8",
    )
    return n


def geo_build_main() -> None:
    p = argparse.ArgumentParser(description="Convert a FEMA USA Structures state download to GeoParquet.")
    p.add_argument("--source", required=True, help="Path to the state .gdb or .gdb.zip")
    p.add_argument("--out", required=True, type=Path, help="Output .parquet path")
    p.add_argument("--state", default="", help="State code, recorded with the file (e.g. CA)")
    p.add_argument("--source-date", default="", help="FEMA's publication date, recorded with the file")
    p.add_argument("--layer", default=None, help="Layer name inside the geodatabase, if more than one")
    a = p.parse_args()
    n = geo_build(a.source, a.out, a.state, a.source_date, a.layer)
    print(f"Wrote {n:,} buildings to {a.out}")
