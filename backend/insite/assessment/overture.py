"""Overture Maps readers (design §3): buildings, places, roads and divisions around a site.

Reads Overture's GeoParquet in place with DuckDB, filtered by bounding box, so only the
row groups near the site are fetched. A run pins one release. `extract()` saves the
same rows to local files, so a run can be repeated offline and frozen for golden tests.

Network: needs access to s3://overturemaps-us-west-2 (anonymous, us-west-2).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import shapely

from insite.core.sitecheck.model import RawBuilding, RawDivision, RawPlace, RawRoad

S3_BASE = "s3://overturemaps-us-west-2/release"
DIVISION_SUBTYPES = ("macrohood", "neighborhood", "microhood")

# Each query returns flat columns (id, ..., wkb, xmin, xmax, ymin, ymax) so a local extract
# can store exactly what the reader needs.
_BBOX = "bbox.xmin AS xmin, bbox.xmax AS xmax, bbox.ymin AS ymin, bbox.ymax AS ymax"
QUERIES: dict[str, tuple[str, str, str]] = {
    # name: (theme, type, select list)
    "buildings": (
        "buildings",
        "building",
        f"id, subtype, class, names.primary AS name, ST_AsWKB(geometry) AS wkb, {_BBOX}",
    ),
    "places": (
        "places",
        "place",
        "id, names.primary AS name, taxonomy.primary AS tax_primary, taxonomy.hierarchy AS tax_hierarchy, "
        "taxonomy.alternates AS tax_alternates, basic_category, confidence, operating_status, "
        f"ST_AsWKB(geometry) AS wkb, {_BBOX}",
    ),
    "roads": ("transportation", "segment", f"id, names.primary AS name, class, ST_AsWKB(geometry) AS wkb, {_BBOX}"),
    "divisions": (
        "divisions",
        "division_area",
        f"id, names.primary AS name, subtype, ST_AsWKB(geometry) AS wkb, {_BBOX}",
    ),
}
# Releases before September 2026 have `categories` instead of `taxonomy`.
LEGACY_PLACES_SELECT = (
    "id, names.primary AS name, categories.primary AS tax_primary, [] AS tax_hierarchy, "
    "categories.alternate AS tax_alternates, NULL AS basic_category, confidence, NULL AS operating_status, "
    f"ST_AsWKB(geometry) AS wkb, {_BBOX}"
)
WHERE_EXTRA = {
    "roads": "AND subtype = 'road'",
    "divisions": "AND subtype IN ('macrohood', 'neighborhood', 'microhood')",
}

Bbox = tuple[float, float, float, float]


def connect(remote: bool = True) -> duckdb.DuckDBPyConnection:
    """A DuckDB connection; for S3 it loads the spatial and httpfs extensions (downloaded on first use)."""
    con = duckdb.connect()
    if remote:
        for stmt in ("INSTALL spatial", "LOAD spatial", "INSTALL httpfs", "LOAD httpfs", "SET s3_region='us-west-2'"):
            con.execute(stmt)
    return con


@dataclass
class OvertureSource:
    """A pinned Overture release on S3, or a local extract folder written by extract()."""

    release: str
    base: str = S3_BASE
    con: duckdb.DuckDBPyConnection | None = field(default=None, repr=False)

    def _db(self) -> duckdb.DuckDBPyConnection:
        """Local extracts need no extensions, so offline runs and tests never touch the network."""
        if self.con is None:
            self.con = connect(remote=not self.is_local)
        return self.con

    @property
    def is_local(self) -> bool:
        return not self.base.startswith(("s3://", "https://", "http://"))

    def _remote_sql(self, kind: str, bbox: Bbox, legacy: bool = False) -> str:
        theme, type_, select = QUERIES[kind]
        if kind == "places" and legacy:
            select = LEGACY_PLACES_SELECT
        path = f"{self.base}/{self.release}/theme={theme}/type={type_}/*"
        xmin, ymin, xmax, ymax = bbox
        return (
            f"SELECT {select} FROM read_parquet('{path}', hive_partitioning=1) "
            f"WHERE bbox.xmin <= {xmax} AND bbox.xmax >= {xmin} AND bbox.ymin <= {ymax} AND bbox.ymax >= {ymin} "
            f"{WHERE_EXTRA.get(kind, '')}"
        )

    def _rows(self, kind: str, bbox: Bbox) -> list[dict[str, Any]]:
        if self.is_local:
            xmin, ymin, xmax, ymax = bbox
            sql = (
                f"SELECT * FROM read_parquet('{(Path(self.base) / (kind + '.parquet')).as_posix()}') "
                f"WHERE xmin <= {xmax} AND xmax >= {xmin} AND ymin <= {ymax} AND ymax >= {ymin}"
            )
        else:
            sql = self._remote_sql(kind, bbox)
        try:
            rel = self._db().execute(sql)
        except duckdb.BinderException:
            if kind != "places" or self.is_local:
                raise
            rel = self._db().execute(self._remote_sql(kind, bbox, legacy=True))
        cols = [d[0] for d in rel.description]
        return [dict(zip(cols, row, strict=True)) for row in rel.fetchall()]

    def buildings(self, bbox: Bbox) -> list[RawBuilding]:
        return [
            RawBuilding(
                f"ovt-{r['id']}",
                "overture",
                shapely.from_wkb(r["wkb"]),
                subtype=r["subtype"],
                cls=r["class"],
                name=r["name"],
            )
            for r in self._rows("buildings", bbox)
        ]

    def places(self, bbox: Bbox) -> list[RawPlace]:
        return [
            RawPlace(
                r["id"],
                r["name"],
                shapely.from_wkb(r["wkb"]),
                taxonomy_primary=r["tax_primary"],
                taxonomy_hierarchy=tuple(r["tax_hierarchy"] or ()),
                taxonomy_alternates=tuple(r["tax_alternates"] or ()),
                basic_category=r["basic_category"],
                confidence=r["confidence"],
                operating_status=r["operating_status"],
            )
            for r in self._rows("places", bbox)
        ]

    def roads(self, bbox: Bbox) -> list[RawRoad]:
        return [RawRoad(r["id"], r["name"], r["class"], shapely.from_wkb(r["wkb"])) for r in self._rows("roads", bbox)]

    def divisions(self, bbox: Bbox) -> list[RawDivision]:
        return [
            RawDivision(r["id"], r["name"], r["subtype"], shapely.from_wkb(r["wkb"]))
            for r in self._rows("divisions", bbox)
            if r["name"]
        ]

    def extract(self, bbox: Bbox, dest: Path, kinds: Sequence[str] = tuple(QUERIES)) -> dict[str, int]:
        """Save the rows near a site to dest/<kind>.parquet; returns row counts."""
        dest.mkdir(parents=True, exist_ok=True)
        counts: dict[str, int] = {}
        for kind in kinds:
            out = dest / f"{kind}.parquet"
            sql = self._remote_sql(kind, bbox)
            self._db().execute(f"COPY ({sql} ORDER BY id) TO '{out.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)")
            row = self._db().execute(f"SELECT count(*) FROM read_parquet('{out.as_posix()}')").fetchone()
            counts[kind] = int(row[0]) if row else 0
        (dest / "RELEASE").write_text(self.release + "\n", encoding="utf-8")
        return counts
