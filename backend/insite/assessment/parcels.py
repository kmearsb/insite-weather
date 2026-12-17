"""Tax parcel readers (design §3, §4.0): parcels for the boundary suggestion and land use.

- MassGisParcels: Massachusetts statewide tax parcels (MassGIS feature service), free.
- ParcelParquet: a local extract written by save_parcels_extract().
Other states need their own reader (county parcel services, or a paid nationwide source).

Owner names and addresses identify people on homes and farms, so readers keep them only on
commercial, industrial and public (exempt) parcels.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import shapely

from insite.core.sitecheck.model import LandUse, RawParcel

Bbox = tuple[float, float, float, float]
MASSGIS_URL = (
    "https://services1.arcgis.com/hGdibHYSPO59RG1h/arcgis/rest/services/"
    "Massachusetts_Property_Tax_Parcels/FeatureServer/0"
)
# Massachusetts DOR property type codes: first digit is the class.
MA_USE_CLASS: dict[str, LandUse] = {
    "0": "mixed",
    "1": "residential",
    "3": "commercial",
    "4": "industrial",
    "9": "exempt",
}


def ma_land_use(code: str | None) -> LandUse | None:
    code = (code or "").strip()
    if not code:
        return None
    return MA_USE_CLASS.get(code[0], "other")


# Owner names and addresses are kept only where the owner is a business or a public body.
# Farms, forest land and anything unclassified can belong to a person, so they are dropped too.
NAMED_LAND_USES = frozenset({"commercial", "industrial", "exempt"})


def _public(owner: str | None, land_use: LandUse | None) -> str | None:
    return owner if land_use in NAMED_LAND_USES else None


@dataclass
class MassGisParcels:
    url: str = MASSGIS_URL
    page_size: int = 2000
    timeout_s: float = 60.0
    retries: int = 3

    @property
    def version(self) -> str:
        return "MassGIS Property Tax Parcels (feature service)"

    def parcels(self, bbox: Bbox) -> list[RawParcel]:
        import httpx

        xmin, ymin, xmax, ymax = bbox
        out: list[RawParcel] = []
        offset = 0
        with httpx.Client(timeout=self.timeout_s, headers={"User-Agent": "insiteweather.com site check"}) as client:
            while True:
                params: dict[str, Any] = {
                    "where": "1=1",
                    "geometry": f"{xmin},{ymin},{xmax},{ymax}",
                    "geometryType": "esriGeometryEnvelope",
                    "inSR": 4326,
                    "spatialRel": "esriSpatialRelIntersects",
                    "outFields": "LOC_ID,USE_CODE,USE_DESC,OWNER1,SITE_ADDR,CITY",
                    "returnGeometry": "true",
                    "outSR": 4326,
                    "orderByFields": "OBJECTID",
                    "f": "geojson",
                    "resultOffset": offset,
                    "resultRecordCount": self.page_size,
                }
                data = self._get(client, params)
                feats = data.get("features", [])
                for f in feats:
                    if not f.get("geometry"):
                        continue
                    p = f.get("properties") or {}
                    use = ma_land_use(p.get("USE_CODE"))
                    addr = ", ".join(x for x in (p.get("SITE_ADDR"), p.get("CITY")) if x) or None
                    out.append(
                        RawParcel(
                            str(p.get("LOC_ID")),
                            shapely.make_valid(shapely.geometry.shape(f["geometry"])),
                            use,
                            p.get("USE_DESC"),
                            _public(p.get("OWNER1"), use),
                            _public(addr, use),
                        )
                    )
                if len(feats) < self.page_size and not data.get("properties", {}).get("exceededTransferLimit"):
                    break
                offset += len(feats)
        return out

    def _get(self, client: Any, params: dict[str, Any]) -> dict[str, Any]:
        """One page, retried: the service drops connections now and then on long pulls."""
        import httpx

        for attempt in range(self.retries + 1):
            try:
                resp = client.get(f"{self.url}/query", params=params)
                if resp.status_code < 500:
                    resp.raise_for_status()
                    data: dict[str, Any] = resp.json()
                    return data
                if attempt == self.retries:
                    resp.raise_for_status()
            except httpx.TransportError:
                if attempt == self.retries:
                    raise
            time.sleep(2.0 * 2**attempt)
        raise AssertionError("unreachable")


@dataclass
class ParcelParquet:
    path: Path

    @property
    def version(self) -> str:
        meta = self.path.with_suffix(".json")
        if meta.exists():
            return f"{json.loads(meta.read_text(encoding='utf-8')).get('source')} (local extract)"
        return f"parcels ({self.path.name})"

    def parcels(self, bbox: Bbox) -> list[RawParcel]:
        import duckdb

        xmin, ymin, xmax, ymax = bbox
        rows = duckdb.execute(
            "SELECT id, land_use, use_desc, owner, address, wkb FROM read_parquet(?) "
            "WHERE xmin <= ? AND xmax >= ? AND ymin <= ? AND ymax >= ?",
            [self.path.as_posix(), xmax, xmin, ymax, ymin],
        ).fetchall()
        return [RawParcel(i, shapely.from_wkb(w), lu, ud, ow, ad) for i, lu, ud, ow, ad, w in rows]


def save_parcels_extract(parcels: list[RawParcel], out: Path, version: str) -> int:
    import duckdb

    out.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(
        "CREATE TABLE p (id VARCHAR, land_use VARCHAR, use_desc VARCHAR, owner VARCHAR, address VARCHAR, "
        "wkb BLOB, xmin DOUBLE, xmax DOUBLE, ymin DOUBLE, ymax DOUBLE)"
    )
    rows = []
    for p in sorted(parcels, key=lambda p: p.id):
        x0, y0, x1, y1 = p.geometry.bounds
        owner, address = _public(p.owner, p.land_use), _public(p.address, p.land_use)
        rows.append((p.id, p.land_use, p.use_desc, owner, address, shapely.to_wkb(p.geometry), x0, x1, y0, y1))
    if rows:
        con.executemany("INSERT INTO p VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    con.execute(f"COPY (SELECT * FROM p ORDER BY ymin, xmin) TO '{out.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    out.with_suffix(".json").write_text(json.dumps({"source": version, "rows": len(rows)}, indent=2), encoding="utf-8")
    return len(rows)
