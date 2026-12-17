"""insite-sitecheck: run the site check for one site and write its outputs (design §9).

Two steps, as in the product: first suggest the site boundary from tax parcels
(--suggest-boundary), then, once it is confirmed, map the neighbors around it
(--boundary FILE or --boundary-parcels IDS). --pin-only skips the boundary for a quick look.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from shapely import Geometry

from insite.core.sitecheck.params import DEFAULT_PARAMS

from .fixtures import DEMO_LAT, DEMO_LON, DEMO_NAME, demo_inputs
from .output import read_boundary, write_boundary_suggestion, write_outputs
from .pipeline import Bbox, Sources, run_site_check, search_bbox


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="insite-sitecheck", description=__doc__)
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--demo", action="store_true", help="Offline run on the synthetic neighborhood")
    where.add_argument("--lat", type=float, help="Site pin latitude (requires --lon)")
    p.add_argument("--lon", type=float, help="Site pin longitude")
    p.add_argument("--name", default=None, help="Site name for the outputs")
    p.add_argument("--out", type=Path, default=Path("out/sitecheck"), help="Output folder")

    step = p.add_mutually_exclusive_group()
    step.add_argument("--suggest-boundary", action="store_true", help="Step 1: suggest a boundary from parcels")
    step.add_argument("--boundary", type=Path, help="Step 2: the confirmed boundary (GeoJSON)")
    step.add_argument("--boundary-parcels", help="Step 2: the confirmed boundary as parcel ids, comma separated")
    step.add_argument("--pin-only", action="store_true", help="Measure from the pin, without a boundary")

    p.add_argument("--parcels", default=None, help="massgis (Massachusetts) | <parcels.parquet> from an extract")
    fema = p.add_mutually_exclusive_group()
    fema.add_argument("--fema", type=Path, help="FEMA GeoParquet built with geo-build, or from an extract")
    fema.add_argument("--fema-service", action="store_true", help="Query FEMA's feature service (development)")
    p.add_argument("--overture-release", help="Overture release to read, e.g. 2026-11-18.0")
    p.add_argument("--overture-base", default=None, help="Local extract folder instead of Overture's S3 bucket")
    p.add_argument(
        "--extract",
        type=Path,
        default=None,
        help="Save every input near the site (Overture, FEMA, parcels, wind) to this folder, then run from it."
        " Re-run offline with --overture-base DIR --fema DIR/fema.parquet --parcels DIR/parcels.parquet"
        " --wind file:DIR/wind.npz",
    )
    p.add_argument(
        "--wind",
        default="none",
        help="none | demo | iem:<STATION> (e.g. iem:SMX) | file:<wind.npz> | urma (needs --urma-prefix)",
    )
    p.add_argument("--urma-prefix", default=None, help="Icechunk repository prefix in dynamical.org's URMA bucket")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def _sources(args: argparse.Namespace) -> Sources:
    sources = Sources()
    if args.fema:
        from .fema import FemaParquet

        sources.fema = FemaParquet(args.fema)
    elif args.fema_service:
        from .fema import FemaFeatureService

        sources.fema = FemaFeatureService()
    if args.overture_release or args.overture_base:
        from .overture import S3_BASE, OvertureSource

        sources.overture = OvertureSource(args.overture_release or "local", args.overture_base or S3_BASE)
    if args.parcels == "massgis":
        from .parcels import MassGisParcels

        sources.parcels = MassGisParcels()
    elif args.parcels:
        from .parcels import ParcelParquet

        sources.parcels = ParcelParquet(Path(args.parcels))
    if args.wind.startswith("iem:"):
        from .wind import IemAsos

        sources.wind = IemAsos(args.wind.split(":", 1)[1].upper().removeprefix("K"))
    elif args.wind == "urma":
        from .wind import UrmaZarr

        sources.wind = UrmaZarr(args.urma_prefix)
    elif args.wind.startswith("file:"):
        from .wind import WindFile

        sources.wind = WindFile(Path(args.wind.split(":", 1)[1]))
    return sources


def _extract(sources: Sources, lat: float, lon: float, bbox: Bbox, dest: Path) -> None:
    """Save every input near the site to dest, then point the sources at the saved copies."""
    if sources.overture is not None:
        from .overture import OvertureSource

        counts = sources.overture.extract(bbox, dest)
        print("Saved Overture extract:", ", ".join(f"{k} {v:,}" for k, v in counts.items()))
        sources.overture = OvertureSource(sources.overture.release, str(dest))
    if sources.fema is not None:
        from .fema import FemaParquet, save_fema_extract

        n = save_fema_extract(sources.fema.buildings(bbox), dest / "fema.parquet", sources.fema.version)
        print(f"Saved FEMA extract: {n:,} buildings")
        sources.fema = FemaParquet(dest / "fema.parquet")
    if sources.parcels is not None:
        from .parcels import ParcelParquet, save_parcels_extract

        n = save_parcels_extract(sources.parcels.parcels(bbox), dest / "parcels.parquet", sources.parcels.version)
        print(f"Saved parcels: {n:,} (owner names and addresses kept only for business and public parcels)")
        sources.parcels = ParcelParquet(dest / "parcels.parquet")
    if sources.wind is not None:
        from .wind import WindFile, save_wind

        try:
            series = sources.wind.series(lat, lon, DEFAULT_PARAMS.wind_years)
        except Exception as exc:  # the run reports it again, and finishes as partial
            print(f"Wind not saved: {exc}", file=sys.stderr)
            return
        save_wind(series, dest / "wind.npz")
        print(f"Saved wind: {len(series.speed_ms):,} hours")
        sources.wind = WindFile(dest / "wind.npz")


def _suggest(args: argparse.Namespace, sources: Sources, lat: float, lon: float, name: str) -> int:
    from insite.core.sitecheck.boundary import suggest_boundary

    if sources.parcels is None:
        print("--suggest-boundary needs --parcels (massgis, or a parcels.parquet extract)", file=sys.stderr)
        return 2
    parcels = sources.parcels.parcels(search_bbox(lat, lon, DEFAULT_PARAMS))
    s = suggest_boundary(parcels, lat, lon, DEFAULT_PARAMS.radius_m)
    paths = write_boundary_suggestion(s, lat, lon, name, args.out)
    print(f"{name}: boundary suggestion")
    print(s.note)
    for p in s.parcels:
        print(f"  suggested  {p.id:<20} {p.address or '':<28} {p.use_desc or ''}  ({p.owner or 'owner not shown'})")
    for c in s.candidates:
        where = "touches" if c.touches else f"{c.distance_m:,.0f} m {c.compass}"
        print(f"  candidate  {c.parcel.id:<20} {c.parcel.address or '':<28} {c.parcel.use_desc or ''}  [{where}]")
    print()
    for k, path in paths.items():
        print(f"{k:>9}: {path}")
    ids = ",".join(p.id for p in s.parcels)
    if ids:
        print(f"\nOnce confirmed (add candidate ids as needed): --boundary-parcels {ids}")
    return 0


def _boundary(args: argparse.Namespace, sources: Sources, lat: float, lon: float) -> Geometry:
    if args.boundary:
        return read_boundary(args.boundary)
    from insite.core.sitecheck.boundary import boundary_from_parcels

    if sources.parcels is None:
        raise SystemExit("--boundary-parcels needs --parcels")
    ids = [i.strip() for i in args.boundary_parcels.split(",") if i.strip()]
    return boundary_from_parcels(sources.parcels.parcels(search_bbox(lat, lon, DEFAULT_PARAMS)), ids)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")  # names and "≥" on Windows consoles
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(message)s")

    boundary: Geometry | None = None
    if args.demo:
        lat, lon, name = DEMO_LAT, DEMO_LON, args.name or DEMO_NAME
        result = run_site_check(
            "demo", lat, lon, Sources(), inputs=demo_inputs(lat, lon, wind=args.wind in ("none", "demo"))
        )
    else:
        if args.lon is None:
            print("--lat needs --lon", file=sys.stderr)
            return 2
        if args.wind == "urma" and not args.urma_prefix:
            print("--wind urma needs --urma-prefix (see dynamical.org's catalog)", file=sys.stderr)
            return 2
        lat, lon, name = args.lat, args.lon, args.name or f"Site at {args.lat:.4f}, {args.lon:.4f}"
        sources = _sources(args)
        if args.suggest_boundary:
            return _suggest(args, sources, lat, lon, name)
        if not (args.boundary or args.boundary_parcels or args.pin_only):
            print(
                "Confirm the site boundary first: run with --suggest-boundary, then --boundary FILE or "
                "--boundary-parcels IDS. (--pin-only measures from the pin, for a quick look.)",
                file=sys.stderr,
            )
            return 2
        if not args.pin_only:
            boundary = _boundary(args, sources, lat, lon)
        if args.extract:
            _extract(sources, lat, lon, search_bbox(lat, lon, DEFAULT_PARAMS, boundary), args.extract)
            if boundary is not None:
                args.extract.mkdir(parents=True, exist_ok=True)
                (args.extract / "boundary.geojson").write_text(
                    json.dumps({"type": "Feature", "properties": {}, "geometry": boundary.__geo_interface__}),
                    encoding="utf-8",
                )
        result = run_site_check(f"{lat:.5f},{lon:.5f}", lat, lon, sources, boundary=boundary)

    paths = write_outputs(result, lat, lon, name, args.out, boundary)
    print(f"{name}: {result.status}")
    print(result.summary)
    for w in result.warnings:
        print("warning:", w)
    print()
    origin = "site edge" if boundary is not None else "pin"
    print(f"  (distances from the {origin})")
    for f in result.findings:
        share = "" if f.exposure_share is None else f"  wind toward it {100 * f.exposure_share:4.1f}%"
        count = f"{f.home_count} homes" if f.kind == "homes" else f"{f.building_count} bldg"
        print(f"  {f.kind:<16} {f.name:<32} {f.distance_m / 1609.344:4.2f} mi {f.compass:<2}  {count:<9}{share}")
    print()
    for k, path in paths.items():
        print(f"{k:>9}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
