# InSite Weather back end

Python 3.12+, managed with [uv](https://docs.astral.sh/uv/). Deployed to Modal (not set up yet).

## Site check (neighborhood mapping)

Design: [../docs/SITE_CHECK_DESIGN.md](../docs/SITE_CHECK_DESIGN.md).

```
uv sync --all-extras
uv run pytest            # database tests run only if PostgreSQL 16 + PostGIS are installed locally
uv run insite-sitecheck --demo --out out/demo        # offline, synthetic neighborhood
open out/demo/map.html
```

Real data (needs network access to Overture's S3 bucket, and FEMA or the IEM station archive):

```
uv run geo-build --source /path/to/CA_Structures.gdb.zip --out data/fema_CA.parquet
uv run insite-sitecheck --lat 34.9530 --lon -120.4357 --name "Cedar Ridge Quarry" \
    --fema data/fema_CA.parquet --overture-release 2026-11-18.0 --wind iem:SMX --out out/smx
```

Freeze a run's inputs with `--extract DIR`, then re-run offline from them (see the design doc §9).
`tests/data/plymouth/` is such an extract, used by the golden test.

Layout: `insite/core/sitecheck/` holds the pure logic (no I/O, fully unit-tested);
`insite/assessment/` holds the data readers, the pipeline and the command line.
