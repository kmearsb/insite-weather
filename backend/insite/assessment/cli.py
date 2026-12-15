"""insite-sitecheck: run the site check for one site and write its outputs (design §9)."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from insite.core.sitecheck.geo import SiteFrame
from insite.core.sitecheck.params import DEFAULT_PARAMS

from .fixtures import DEMO_LAT, DEMO_LON, DEMO_NAME, demo_inputs
from .output import write_outputs
from .pipeline import Sources, run_site_check


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="insite-sitecheck", description=__doc__)
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--demo", action="store_true", help="Offline run on the synthetic neighborhood")
    where.add_argument("--lat", type=float, help="Site pin latitude (requires --lon)")
    p.add_argument("--lon", type=float, help="Site pin longitude")
    p.add_argument("--name", default=None, help="Site name for the outputs")
    p.add_argument("--out", type=Path, default=Path("out/sitecheck"), help="Output folder")
    fema = p.add_mutually_exclusive_group()
    fema.add_argument("--fema", type=Path, help="FEMA GeoParquet built with geo-build")
    fema.add_argument("--fema-service", action="store_true", help="Query FEMA's feature service (development)")
    p.add_argument("--overture-release", help="Overture release to read, e.g. 2026-09-23.1")
    p.add_argument("--overture-base", default=None, help="Local extract folder instead of Overture's S3 bucket")
    p.add_argument(
        "--extract",
        type=Path,
        default=None,
        help="Save the Overture rows, FEMA buildings and wind near the site to this folder, then run from it."
        " Re-run offline with --overture-base DIR --fema DIR/fema.parquet --wind file:DIR/wind.npz",
    )
    p.add_argument(
        "--wind",
        default="none",
        help="none | demo | iem:<STATION> (e.g. iem:SMX) | file:<wind.npz> | urma (needs --urma-prefix)",
    )
    p.add_argument("--urma-prefix", default=None, help="Icechunk repository prefix in dynamical.org's URMA bucket")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def _extract_fema_and_wind(sources: Sources, lat: float, lon: float, dest: Path) -> None:
    """Save FEMA buildings and the wind series beside the Overture extract, then read them from there."""
    bbox = SiteFrame(lat, lon).lonlat_bbox(DEFAULT_PARAMS.radius_m)
    if sources.fema is not None:
        from .fema import FemaParquet, save_fema_extract

        n = save_fema_extract(sources.fema.buildings(bbox), dest / "fema.parquet", sources.fema.version)
        print(f"Saved FEMA extract: {n:,} buildings")
        sources.fema = FemaParquet(dest / "fema.parquet")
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


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")  # names and "≥" on Windows consoles
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(message)s")

    if args.demo:
        lat, lon, name = DEMO_LAT, DEMO_LON, args.name or DEMO_NAME
        result = run_site_check(
            "demo", lat, lon, Sources(), inputs=demo_inputs(lat, lon, wind=args.wind in ("none", "demo"))
        )
    else:
        if args.lon is None:
            print("--lat needs --lon", file=sys.stderr)
            return 2
        lat, lon, name = args.lat, args.lon, args.name or f"Site at {args.lat:.4f}, {args.lon:.4f}"
        sources = Sources()
        if args.fema:
            from .fema import FemaParquet

            sources.fema = FemaParquet(args.fema)
        elif args.fema_service:
            from .fema import FemaFeatureService

            sources.fema = FemaFeatureService()
        if args.overture_release or args.overture_base:
            from .overture import S3_BASE, OvertureSource

            ov = OvertureSource(args.overture_release or "local", args.overture_base or S3_BASE)
            if args.extract:
                bbox = SiteFrame(lat, lon).lonlat_bbox(DEFAULT_PARAMS.radius_m)
                counts = ov.extract(bbox, args.extract)
                print("Saved Overture extract:", ", ".join(f"{k} {v:,}" for k, v in counts.items()))
                ov = OvertureSource(ov.release, str(args.extract))
            sources.overture = ov
        if args.wind.startswith("iem:"):
            from .wind import IemAsos

            sources.wind = IemAsos(args.wind.split(":", 1)[1].upper().removeprefix("K"))
        elif args.wind == "urma":
            if not args.urma_prefix:
                print("--wind urma needs --urma-prefix (see dynamical.org's catalog)", file=sys.stderr)
                return 2
            from .wind import UrmaZarr

            sources.wind = UrmaZarr(args.urma_prefix)
        elif args.wind.startswith("file:"):
            from .wind import WindFile

            sources.wind = WindFile(Path(args.wind.split(":", 1)[1]))
        if args.extract:
            _extract_fema_and_wind(sources, lat, lon, args.extract)
        result = run_site_check(f"{lat:.5f},{lon:.5f}", lat, lon, sources)

    paths = write_outputs(result, lat, lon, name, args.out)
    print(f"{name}: {result.status}")
    print(result.summary)
    for w in result.warnings:
        print("warning:", w)
    print()
    for f in result.findings:
        share = "" if f.exposure_share is None else f"  wind toward it {100 * f.exposure_share:4.1f}%"
        count = f"{f.home_count} homes" if f.kind == "homes" else f"{f.building_count} bldg"
        print(f"  {f.kind:<16} {f.name:<32} {f.distance_m / 1609.344:4.1f} mi {f.compass:<2}  {count:<9}{share}")
    print()
    for k, path in paths.items():
        print(f"{k:>9}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
