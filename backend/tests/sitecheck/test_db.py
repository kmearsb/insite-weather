"""Migrations and the save/load path against a throwaway local Postgres + PostGIS.

Skipped unless PostgreSQL 16 server binaries and PostGIS are installed. A stub `auth` schema
stands in for Supabase's.
"""

import os
import shutil
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

psycopg = pytest.importorskip("psycopg")

from insite.assessment.fixtures import DEMO_LAT, DEMO_LON, demo_inputs  # noqa: E402
from insite.core.sitecheck import assess  # noqa: E402
from insite.db.sitecheck import add_correction, load_corrections, save_assessment  # noqa: E402

PG_BIN = Path("/usr/lib/postgresql/16/bin")
MIGRATIONS = Path(__file__).resolve().parents[3] / "supabase" / "migrations"
HAVE_PG = (PG_BIN / "initdb").exists() and Path("/usr/share/postgresql/16/extension/postgis.control").exists()
pytestmark = pytest.mark.skipif(not HAVE_PG, reason="local PostgreSQL 16 with PostGIS not installed")

AUTH_STUB = """
create schema auth;
create table auth.users (id uuid primary key);
create function auth.uid() returns uuid language sql stable as
  $$ select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
create role authenticated;
create schema if not exists extensions;
"""


def _as_postgres(cmd: list[str]) -> list[str]:
    return ["runuser", "-u", "postgres", "--", *cmd] if os.geteuid() == 0 else cmd


@pytest.fixture(scope="module")
def dsn():  # type: ignore[no-untyped-def]
    tmp = Path(tempfile.mkdtemp(prefix="insite-pg-"))
    os.chmod(tmp, 0o777)
    data, sock = tmp / "data", tmp
    subprocess.run(
        _as_postgres([str(PG_BIN / "initdb"), "-D", str(data), "-A", "trust", "-U", "postgres"]),
        check=True,
        capture_output=True,
    )
    proc = subprocess.Popen(
        _as_postgres(
            [str(PG_BIN / "postgres"), "-D", str(data), "-k", str(sock), "-c", "listen_addresses=", "-p", "55432"]
        ),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"postgresql://postgres@/postgres?host={sock}&port=55432"
    for _ in range(50):
        try:
            psycopg.connect(url).close()
            break
        except psycopg.OperationalError:
            time.sleep(0.2)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(AUTH_STUB)
        for f in sorted(MIGRATIONS.glob("*.sql")):
            conn.execute(f.read_text(encoding="utf-8"))
    yield url
    proc.terminate()
    proc.wait(timeout=10)
    shutil.rmtree(tmp, ignore_errors=True)


@pytest.fixture
def site(dsn):  # type: ignore[no-untyped-def]
    uid, sid = uuid4(), uuid4()
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("insert into auth.users values (%s)", (uid,))
        conn.execute("insert into public.profiles (id, phone_e164) values (%s, %s)", (uid, f"+1805555{str(uid)[:4]}"))
        conn.execute(
            """insert into public.sites (id, user_id, name, location, timezone)
               values (%s, %s, 'Cedar Ridge Quarry', extensions.st_geogfromtext(%s), 'America/Los_Angeles')""",
            (sid, uid, f"POINT({DEMO_LON} {DEMO_LAT})"),
        )
    return uid, sid


def sectors(conn, sid):  # type: ignore[no-untyped-def]
    rows = conn.execute(
        "select name, kind, status, sector_min_deg, sector_max_deg from public.exposure_sectors where site_id = %s "
        "order by distance_m",
        (sid,),
    ).fetchall()
    return {r[0]: r[1:] for r in rows}


def test_save_run_and_read_exposure_sectors(dsn, site) -> None:  # type: ignore[no-untyped-def]
    _, sid = site
    result = assess(str(sid), DEMO_LAT, DEMO_LON, demo_inputs())
    with psycopg.connect(dsn) as conn:
        save_assessment(conn, sid, DEMO_LAT, DEMO_LON, "onboarding", result, datetime.now(UTC))
        got = sectors(conn, sid)
    assert set(got) == {
        "Ridgeview Elementary",
        "Ridge Rd homes",
        "Maple Ridge homes",
        "Ridge Rd businesses",
        "Elm St homes",
    }  # buildings near the pin are held back
    kind, status, lo, hi = got["Maple Ridge homes"]
    assert (kind, status) == ("homes", "unconfirmed") and lo < 180 < hi


def test_corrections_after_the_run_apply_in_the_view_and_carry_into_the_next_run(dsn, site) -> None:  # type: ignore[no-untyped-def]
    uid, sid = site
    with psycopg.connect(dsn) as conn:
        save_assessment(
            conn,
            sid,
            DEMO_LAT,
            DEMO_LON,
            "onboarding",
            assess(str(sid), DEMO_LAT, DEMO_LON, demo_inputs()),
            datetime.now(UTC),
        )
        ids = dict(conn.execute("select name, id from public.receptor_clusters where site_id = %s", (sid,)).fetchall())
        add_correction(conn, sid, DEMO_LAT, DEMO_LON, "rename", ids["Maple Ridge homes"], {"name": "Maple Ridge"}, uid)
        add_correction(conn, sid, DEMO_LAT, DEMO_LON, "remove", ids["Ridge Rd businesses"], user_id=uid)
        add_correction(
            conn,
            sid,
            DEMO_LAT,
            DEMO_LON,
            "add",
            value={
                "kind": "homes",
                "name": "New subdivision",
                "outline": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [-120.4440, 34.9465],
                            [-120.4420, 34.9465],
                            [-120.4420, 34.9480],
                            [-120.4440, 34.9480],
                            [-120.4440, 34.9465],
                        ]
                    ],
                },
            },
            user_id=uid,
        )
        got = sectors(conn, sid)
        assert got["Maple Ridge"][1] == "confirmed"
        assert "Ridge Rd businesses" not in got
        assert got["New subdivision"][0] == "homes"

        # The next run re-applies every correction itself, from the outline snapshots.
        corrections = load_corrections(conn, sid, DEMO_LAT, DEMO_LON)
        rerun = assess(str(sid), DEMO_LAT, DEMO_LON, demo_inputs(), corrections=corrections)
        save_assessment(conn, sid, DEMO_LAT, DEMO_LON, "rerun", rerun, datetime.now(UTC))
        got2 = sectors(conn, sid)
    assert got2.keys() == got.keys()
    assert got2["Maple Ridge"][1] == "confirmed" and got2["New subdivision"][1] == "confirmed"


def test_corrections_are_append_only(dsn, site) -> None:  # type: ignore[no-untyped-def]
    uid, sid = site
    with psycopg.connect(dsn) as conn:
        cid = add_correction(conn, sid, DEMO_LAT, DEMO_LON, "confirm", None, {}, uid)
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("update public.assessment_corrections set action = 'remove' where id = %s", (cid,))
        conn.rollback()
        with pytest.raises(psycopg.errors.RaiseException):
            conn.execute("delete from public.assessment_corrections where id = %s", (cid,))


def test_row_level_security_hides_other_users_sites(dsn, site) -> None:  # type: ignore[no-untyped-def]
    uid, sid = site
    with psycopg.connect(dsn) as conn:
        save_assessment(
            conn,
            sid,
            DEMO_LAT,
            DEMO_LON,
            "onboarding",
            assess(str(sid), DEMO_LAT, DEMO_LON, demo_inputs(wind=False)),
            datetime.now(UTC),
        )
        conn.execute("grant usage on schema public, extensions to authenticated")
        conn.execute("grant select on all tables in schema public to authenticated")
        conn.commit()
        for who, expected in ((uid, True), (uuid4(), False)):
            with conn.transaction():
                conn.execute("set local role authenticated")
                conn.execute("select set_config('request.jwt.claim.sub', %s, true)", (str(who),))
                n = conn.execute("select count(*) from public.exposure_sectors where site_id = %s", (sid,)).fetchone()[
                    0
                ]
                assert (n > 0) is expected
