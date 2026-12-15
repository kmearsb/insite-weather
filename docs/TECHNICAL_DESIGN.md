# InSite Weather: Technical Design

**Status:** Draft v0.3 · **Updated:** 2026-12-14 · **Implements:** [PRD.md](./PRD.md) v0.5

This document describes how the MVP is built. Decisions marked **Proposed** should be confirmed and then recorded as ADRs in `docs/adr/`.

**Changes in v0.3:** the dust and stormwater rules follow the [threshold research](./research/ALERT_THRESHOLDS.md). A dry-ground clock and rain holds replace the 48-hour and humidity gates, stormwater high uses 6-hour blocks, and track-out is part of stormwater. New sections cover the site assessment (§8) and community reports (§9). They add PostGIS, open map data read with DuckDB, and NOAA's gridded wind analyses.

## 1. Goals and non-goals

**Goals**
- Never miss an alert because of a system failure. The hourly check is idempotent, retried, and watched by an external heartbeat.
- Keep the decision logic (rules, dry-ground clock, event grouping, alert timing, reply parsing, report scoring) in pure, well-tested Python, separate from I/O.
- Store state, not weather. Keep the inputs behind every alert that was sent, so its compliance record can be reproduced; don't keep weather history behind decisions *not* to alert (§10.1).
- Make every decision explainable. AI may draft findings, check photos and write wording. Plain code makes every weather, distance, direction and threshold decision and records what it used.
- Keep the moving parts few: two scheduled jobs, one web API, and two on-demand jobs (site assessment, report check).

**Non-goals (MVP):** on-site station calibration, multi-site accounts, payments, a secondary forecast provider, site assessment v2 (§8.6).

**Phasing:** site assessment v1 is a PRD "should have" and ships with the web app. Community reports and the regulator view ship after the pilot (§18).

## 2. Architecture

```mermaid
flowchart LR
    subgraph Vercel
      WEB[Next.js website<br/>TypeScript]
      PUB[Public report pages<br/>/r/code]
    end
    subgraph Supabase
      AUTH[Auth]
      DB[(Postgres + PostGIS<br/>row-level security)]
      STO[(Storage:<br/>report photos)]
    end
    subgraph Modal [Modal · Python]
      HOURLY[hourly_check<br/>scheduled]
      CELL[check_grid_cell<br/>one per grid square]
      DAILY[daily_maintenance<br/>scheduled]
      API[web API<br/>FastAPI]
      ASSESS[site_assessment<br/>on site confirm]
      CHECK[check_report<br/>per report]
      VOL[(Volumes: record export,<br/>building data)]
    end
    NWS[api.weather.gov]
    NOAA[NOAA RTMA and URMA<br/>open data on S3]
    GEO[Overture maps<br/>open data on S3]
    TW[Twilio SMS + Verify]
    MAIL[Resend email]
    LLM[Claude API]
    HB[Heartbeat monitor]

    WEB --> AUTH
    WEB -- reads own rows --> DB
    WEB -- writes, outlook, records --> API
    PUB -- report, verify, status --> API
    HOURLY --> CELL
    HOURLY -- URMA re-checks --> CHECK
    HOURLY --> HB
    CELL --> NWS
    CELL --> DB
    CELL --> TW
    CELL --> MAIL
    DAILY --> DB
    DAILY --> VOL
    API --> DB
    API --> NWS
    API --> TW
    API --> STO
    API -- spawn --> ASSESS
    API -- spawn --> CHECK
    ASSESS --> GEO
    ASSESS --> NOAA
    ASSESS --> VOL
    ASSESS --> DB
    CHECK --> NOAA
    CHECK --> NWS
    CHECK --> LLM
    CHECK --> DB
    CHECK --> TW
    TW -- replies, reports, delivery status --> API
```

### 2.1 Key decisions

| # | Decision | Choice | Status |
|---|---|---|---|
| D1 | Database | **Supabase Postgres** (same project as Auth). Row-level security (RLS) lets the website read a user's own rows directly. | Accepted |
| D2 | Back end | **Python 3.12 on Modal**: scheduled functions, built-in retries, and one FastAPI web app. Modal functions can only be defined in Python; the website stays TypeScript. | Accepted |
| D3 | Ingestion | **One hourly check** that fetches, evaluates, sends and forgets. No ingestion pipeline, queues or weather tables. | Accepted |
| D4 | Website data access | Reads go straight to Supabase under RLS. **All writes and anything touching NWS, Twilio or the rules go through the Modal API.** | Proposed |
| D5 | Token verification | The Modal API verifies Supabase access tokens with PyJWT against the project's JWKS endpoint (`<issuer>/.well-known/jwks.json`), using Supabase's asymmetric signing keys. | Proposed |
| D6 | SMS | **Twilio** Programmable Messaging (Messaging Service with built-in STOP/HELP handling), status callbacks, and **Twilio Verify** for codes. Texts come from a **verified toll-free (8XX) number**: Twilio reviews verification within about 3 business days, with no brand or campaign registration and no monthly campaign fee. Chosen over 10DLC, whose reviews currently take 1–3 weeks. | Accepted |
| D7 | Email | **Resend**, also configured as Supabase Auth's custom SMTP. | Proposed |
| D8 | Database access from Python | **psycopg 3** through Supabase's connection pooler (real transactions for the reply flow), with SQL kept in `insite/db/`. Schema managed by **Supabase CLI migrations**. | Proposed |
| D9 | Maps | **MapLibre GL JS** with a hosted tile and geocoding provider (MapTiler or Stadia; pick on price). | Proposed |
| D10 | Log-in identifier | Email + password in Supabase. A username, if the PRD keeps it, is resolved to the email by the API at log-in. | Proposed |
| D11 | Spatial data | **PostGIS** in the same Supabase project (`create extension postgis with schema extensions`). `geography` columns in WGS 84 for sites, receptor clusters, reports and agency areas. | Proposed |
| D12 | Open map data | Read in place with **DuckDB** (spatial + httpfs), filtered by bounding box, never copied whole. Overture places, buildings, roads and divisions from `s3://overturemaps-us-west-2`, pinned to one release per run. FEMA USA Structures (footprints with occupancy type) for pilot states, converted once to GeoParquet on a Modal Volume. Postgres stores only the derived findings. | Proposed |
| D13 | Gridded wind | **History:** NOAA's hourly URMA analysis (2.5 km) from dynamical.org's Icechunk Zarr copy (`s3://dynamical-noaa-urma`, CC BY 4.0), which returns a multi-year point series in a few chunk reads. **Latest:** NOAA RTMA GRIB2 from `s3://noaa-rtma-pds`, reading only the 10 m wind fields through the `.idx` byte ranges. | Proposed |
| D14 | AI | **Claude API** with JSON-schema output, called only from `insite/ai`. Used for photo checks, plain-language summaries, parsing past-problem text and (v2) the imagery sketch. Its output is stored as a suggestion or a corroboration score; it never sets a threshold or an outcome. | Proposed |
| D15 | Reporter line | A **second verified toll-free number** for community reports, so neighbors' texts, STOP and HELP never mix with operator alerts. | Proposed |
| D16 | Reporter identity | Kept in a `private` schema that the Supabase API doesn't expose. The phone is encrypted in the app, with a keyed hash for rate limits. Facilities read reports only through a view that shows distance and direction. | Proposed |

## 3. Repository layout

```
apps/web/                Next.js (App Router) on Vercel · TypeScript, pnpm
backend/                 Python project (uv), deployed to Modal
  insite/core/           rules, dry-ground clock, QPE blocks, event grouping, alert planning,
                         reply parsing, exposure sectors, report scoring (pure, no I/O)
  insite/weather/        NWS client, RTMA/URMA readers, ET0, unit conversion, interval → hourly expansion
  insite/assessment/     DuckDB readers for building and place data, clustering, naming, wind rose
  insite/reports/        report intake, evidence gathering for checks, photo handling
  insite/ai/             Claude API client, prompts and JSON schemas
  insite/messaging/      Twilio + Resend adapters, message templates
  insite/db/             SQL queries and transactions
  insite/api/            FastAPI app: onboarding, outlook, records, settings, assessment, reports,
                         agency, Twilio webhooks
  insite/jobs/           hourly_check, check_grid_cell, daily_maintenance, site_assessment, check_report
  modal_app.py           Modal app: images, secrets, schedules, volumes, web endpoint
  tests/
supabase/                migrations, RLS policies, seed data, config
docs/                    PRD, technical design, roadmap, research, ADRs
```

Tooling: `uv`, `ruff`, `mypy` and `pytest` for Python; `pnpm`, ESLint and Vitest for the website. Website types are generated from the database with `supabase gen types`.

Rule: `insite/core` imports nothing that does I/O. Everything that decides *whether* and *when* to alert, and how a report scores, lives there and is tested with recorded fixtures.

## 4. Weather and map data

### 4.1 NWS endpoints

| Use | Endpoint |
|---|---|
| Site → grid square, nearby stations, elevation (at sign-up and when the pin moves) | `GET /points/{lat},{lon}` |
| Forecast, about 7 days, hourly-or-coarser intervals | `GET /gridpoints/{wfo}/{x},{y}` (raw grid data) |
| Station readings | `GET /stations/{id}/observations?start=…` |
| Active advisories, for the dust cross-check | `GET /alerts/active?point={lat},{lon}` |

All requests send `User-Agent: (insiteweather.com, ops@insiteweather.com)`. Gridpoint requests send `If-Modified-Since` with the stored `Last-Modified` value, so an unchanged forecast costs one empty response.

**Gridpoint layers used:** `windSpeed`, `windGust`, `windDirection`, `quantitativePrecipitation`, `probabilityOfPrecipitation`, `temperature`, `dewpoint`, `skyCover`, `maxTemperature`, `minTemperature`, and `relativeHumidity` (logged, not a trigger). Interval values (e.g. `2026-11-15T18:00:00+00:00/PT3H`) are expanded to hourly points and converted to SI units in `insite/weather`. Some layers have null intervals; a null in a layer a rule needs makes that hour `indeterminate`, never dry or calm.

### 4.2 Other sources

| Data | Used for | Source | How it's read |
|---|---|---|---|
| URMA hourly analysis, 2.5 km | Wind rose and exposure shares (3 years); report re-checks about 6 h later | dynamical.org Zarr (`dynamical-noaa-urma`); NOAA `noaa-urma-pds` GRIB2 as fallback | xarray + icechunk, one grid point |
| RTMA hourly analysis, 2.5 km | Wind at a report's time and place | NOAA `noaa-rtma-pds` GRIB2 | Byte ranges of the 10 m wind fields |
| Precipitation frequency (NOAA Atlas 14) | Each site's 2-year and 25-year, 24-hour depths (severe tier) | NOAA Precipitation Frequency Data Server, point query | Once per site; value and source stored |
| Overture places, buildings, roads, divisions | Receptors, extra footprints, exit roads, cluster names | `s3://overturemaps-us-west-2/release/<release>/` | DuckDB, bounding box filter |
| FEMA USA Structures | Footprints with occupancy type | FEMA state downloads → GeoParquet on the `geo` Volume | DuckDB |

NOAA Atlas 15 Volume 1 will supersede Atlas 14 when it is published. Storing the source with each depth lets a site switch without changing what past alerts used.

### 4.3 What is stored

- **`grid_cells`:** one row per grid square in use, with its `Last-Modified` time and the **latest** parsed forecast, overwritten when it changes. It lets the hourly check skip unchanged forecasts and lets the dashboard show the outlook without waiting on the NWS.
- **`ground_state`:** one row per site for the dry-ground clock (§6.2). This is state, not history.
- **Station readings** are never stored. The hourly check fetches the hours since the clock last advanced, and verification fetches an event's window. At sign-up the clock is seeded from the last 72 h.
- **Assessment** stores derived findings (clusters, sectors, wind-rose counts), never the source footprints or the hourly URMA series.
- **Pilot only:** with `ARCHIVE_FORECASTS=true`, each changed forecast is also appended to `forecast_archive` for threshold tuning. This is switched off and the table emptied when the pilot ends (§10.1).

## 5. The hourly check

```python
@app.function(schedule=modal.Cron("7 * * * *"), timeout=900)
def hourly_check(): ...

@app.function(retries=modal.Retries(max_retries=3, initial_delay=30.0), timeout=300)
def check_grid_cell(cell_id: str): ...
```

1. **`hourly_check`** lists grid squares that have at least one active site and runs `check_grid_cell.map(cells)`, one call per square. It also spawns `check_report(id, "urma")` for reports whose URMA re-check is due (§9.2). When every call has finished, it pings the heartbeat monitor. A square that still fails after its retries is logged and reported, but doesn't block the others.
2. **`check_grid_cell`**:
   1. Conditional GET of the gridpoint forecast. On `304 Not Modified`, use the cached forecast from `grid_cells`.
   2. Fetch active NWS advisories for the square.
   3. For each site in the square: fetch station readings since `ground_state.as_of` (cached in memory per station for this run) and advance the dry-ground clock (§6.2).
   4. Run the rules (§6) for each active concern, with the site's exposure sectors and rule overrides, and reconcile the results with the site's open events.
   5. Plan due messages (§7) and send them.
   6. Verify events that ended 6–72 hours ago and have no outcome yet: fetch the station readings for the window, record observed / not observed / indeterminate, add a `verified` compliance entry for alerted events, and plan any post-storm reminder (§7.3).
3. The run is **self-healing**: every run recomputes from the current forecast and the current time, and the clock catches up hours a skipped run missed. A one-hour delay is harmless for 72-, 24- and 6-hour warnings.

**Scheduled at minute 7** to stay off the top of the hour. The NWS asks clients not to request the same point more than about twice an hour; hourly is well inside that.

**Daily maintenance** (`daily_maintenance`, `modal.Cron("30 1 * * *", timezone="America/Los_Angeles")`):
- Accuracy roll-up: for each site and concern, compare the previous day's station readings with the rules and write `accuracy_daily` (alerted and observed, alerted and not observed, missed, indeterminate).
- Purge per §10.1, including reporter phone numbers past 12 months.
- Export compliance tables (gzipped JSON Lines) to a Modal Volume, as a second copy outside Supabase.

## 6. Rules engine (`insite/core`)

### 6.1 Rule format

Rules and model parameters are versioned JSON in the `rules` table, keyed by name: `dust.moderate`, `dust.high`, `stormwater.moderate`, `stormwater.high`, `stormwater.severe`, `dry_ground`, `receptor_boost` and `report_check`. They are seeded from `backend/insite/core/rules/*.json` and loaded into Pydantic models. Every alert and report check records the versions it used.

```python
Metric = Literal["windSpeed", "windGust", "pop", "precip"]

class PrecipWindow(BaseModel):
    kind: Literal["rolling", "block_6h"]
    hours: int                          # rolling: sum over N hours; block_6h: N/6 blocks
    side: Literal["before", "ahead"] = "ahead"
    start_pop: float | None = None      # block_6h: a block with PoP ≥ this can start an event
    extend_value: float | None = None   # block_6h: each later 24 h with QPF ≥ this extends it

class Condition(BaseModel):
    metric: Metric
    op: Literal[">=", "<=", "<"]
    value: float | Literal["site.pf_2yr_24h_mm"]   # severe compares with the site's own depth
    window: PrecipWindow | None = None

class Rule(BaseModel):
    concern: Literal["dust", "stormwater"]
    tier: Literal["moderate", "high", "severe"]
    version: int
    gate: Literal["dry_ground"] | None = None      # dust: only hours the clock allows
    all: list[Condition] = []                      # every condition must hold
    any: list[Condition] = []                      # and at least one of these
```

| Rule (v2) | Conditions, SI units |
|---|---|
| `dust.moderate` | Gate `dry_ground`; any of windSpeed ≥ 6.71 m/s (15 mph), windGust ≥ 8.94 m/s (20 mph) |
| `dust.high` | Gate `dry_ground`; any of windSpeed ≥ 8.94 m/s (20 mph), windGust ≥ 11.18 m/s (25 mph) |
| `stormwater.moderate` | Rolling 24 h QPF ahead ≥ 2.54 mm (0.10 in) and PoP ≥ 50 |
| `stormwater.high` | `block_6h`: 24 h from a block with PoP ≥ 50 sums to ≥ 12.7 mm (0.50 in); extended by each later 24 h ≥ 6.35 mm (0.25 in) |
| `stormwater.severe` (next) | Rolling 24 h QPF ahead ≥ `site.pf_2yr_24h_mm` |

```json
{ "concern": "dust", "tier": "high", "version": 2, "gate": "dry_ground",
  "any": [ { "metric": "windSpeed", "op": ">=", "value": 8.94 },
           { "metric": "windGust",  "op": ">=", "value": 11.18 } ] }
```

**QPE blocks** (`insite/core/qpe.py`) follow the California CGP's qualifying precipitation event. Blocks are the NWS 6-hour QPF periods starting at 00, 06, 12 and 18 UTC. A block's PoP is the highest hourly PoP inside it. A block with PoP ≥ 50% that isn't already inside an event starts one if it and the next three blocks sum to ≥ 12.7 mm. The event runs to the end of the last 24 h that keeps QPF ≥ 6.35 mm. The record stores the block sums, so the alert can be shown to be "CGP-consistent".

### 6.2 Dry-ground clock (`insite/core/ground.py`)

State per site (`ground_state`): `moisture_mm`, `as_of` (the last hour processed), `rain_24h_mm` (the last 24 hourly amounts) and `last_measurable_rain_at`.

For each hour:
1. **Wet:** add the hour's rain, capping moisture at 6.35 mm (0.25 in). Observed hours use station precipitation and forecast hours use QPF. Both are liquid-equivalent, so snow already counts as water.
2. **Dry:** if the temperature is above 0 °C, subtract K × ET0, flooring at 0. ET0 is the ASCE standardized Penman–Monteith hourly reference, computed with the `refet` library from temperature, dewpoint, 10 m wind (converted to 2 m by `refet`) and solar radiation. Radiation = FAO-56 clear-sky radiation × (1 − 0.75 c^3.4), where c is sky cover (Kasten–Czeplak).
3. **Hold:** 24 h after the last rainy hour of any 24 h with ≥ 2.54 mm; otherwise 6 h after the last hour with ≥ 0.254 mm (0.01 in).
4. **Allowed:** dust is allowed in an hour only when moisture is 0 and the hold has passed.

Each run advances the stored state through the observed hours since `as_of`. A missing station hour falls back to the cached forecast for that hour and is marked `estimated`. The run then projects a copy through the next 120 forecast hours without saving it. The projection returns `allowed` per hour for the dust gate, plus a trace (moisture, hold, estimated hours) that goes into the alert's compliance entry.

`dry_ground` v1 parameters: cap 6.35 mm; K = 1.0; holds 24 h (≥ 2.54 mm in 24 h) and 6 h (≥ 0.254 mm); no drying at ≤ 0 °C. The scenarios in [`drying_examples.py`](./research/drying_examples.py) are the clock's unit-test fixtures.

### 6.3 Evaluation

```python
def evaluate(forecast: list[HourlyPoint], ground: GroundProjection, rules: list[Rule],
             site: SiteContext, sensitivity: Literal["standard", "cautious"]) -> list[CandidateWindow]: ...
```

`forecast` = the next 120 h, hourly, SI units. Observed weather enters through `ground`. `SiteContext` carries exposure sectors (§8.4), active rule overrides (§9.4), active advisories, the permit profile and the site's frequency depths.

1. For each forecast hour, find the highest tier whose rule holds. Dust also needs `ground.allowed`.
2. **Receptor boost** (`receptor_boost` v1): a dust hour at moderate becomes high when the wind is ≥ 3.58 m/s (8 mph) and its direction falls inside an exposure sector or an override sector. The hour records which cluster or report caused the boost and whether that finding is confirmed. Boosts never lower a tier.
3. **NWS cross-check:** a dust hour at moderate inside an active Blowing Dust Advisory, Wind Advisory or High Wind Warning becomes high. It never creates a dust hour the gate blocked.
4. Drop hours below the site's alerting tier (`standard` → high and severe; `cautious` → all tiers).
5. Merge qualifying hours into windows when the gap is ≤ 6 h.
6. Return `start`, `end`, `peak_tier`, `peak_values` and `reasons` (boosts, holds, block sums) per window.

The same function serves the dashboard's 5-day outlook (§11), so alerts and the outlook can never disagree.

### 6.4 Matching windows to events

- **Overlaps an open event** → update its window, tier and trigger values (`revision += 1`; the previous values go to `event_revisions`).
- **No overlap** → create a new event.
- **Open event with no matching window** and a start still in the future → mark `cancelled`.

Event codes are readable per concern, e.g. `D-1042` and `S-0311`.

## 7. Alerts

### 7.1 Planning (pure function)

```python
def plan_alerts(event: Event, site: Site, sent: list[SentMessage], now: datetime) -> list[PlannedMessage]: ...
```

| Message | Due (site local time) | Condition |
|---|---|---|
| `heads_up` | `start − 72h` (or now, if detected later) | Not weekend rule; start > now + 24h |
| `action` | `start − 24h` (or now, if detected later) | Still open at alerting tier |
| `action` (weekend rule) | Instead of heads-up: Friday 2 pm before a Sat/Sun event, or `start − 72h` if later | Event starts on Sat/Sun |
| `reminder` | `start − 6h` | Action sent, no reply |
| `escalation` | now | Tier rose to high after a heads-up |
| `cancel` | now | Cancelled after any alert was sent |
| `post_storm` | now | Verification found ≥ 6.35 mm in 24 h and the permit profile asks for a post-storm inspection |

A message is sent by the first hourly run at or after its due time. Quiet hours (20:00–06:00 local) push it to 06:00, unless that is less than 2 h before the event starts; then it goes at the last run before 20:00.

### 7.2 Sending

- **Exactly once:** `INSERT INTO messages … ON CONFLICT (event_id, type, channel) DO NOTHING RETURNING id` before calling Twilio. No row back means it was already sent. A retried `check_grid_cell` therefore never double-texts.
- Twilio is called with a `StatusCallback` URL; delivery status updates `messages.status`. A `failed` or `undelivered` text is retried once by the next hourly run, then the email copy goes out and ops is notified.
- Users who texted STOP (`profiles.sms_opted_out_at`) get email only.
- When the **first** message for an event is sent, an `alert_opened` compliance entry stores a copy of everything the decision used: trigger values, forecast grid and NWS issue time, rule versions and definitions, the dry-ground trace, any receptor boost or override, advisory IDs, the permit profile and the site's sensitivity. Records never depend on weather data that isn't kept.

### 7.3 Message content

Templates live in `insite/messaging/templates.py`; permit reminders come from `insite/core/permits.py`. Lines are added by context:

| Context | Line |
|---|---|
| Dust high | "Secure tarps and loose material." |
| Dust window at or below 0 °C | "Use your cold-weather dust control" replaces "Water…" |
| Receptor boost | Names the cluster: "blow toward the Maple Ridge homes, 0.4 mi N" |
| Any stormwater alert | "Sweep site exits and check the tracking pad." |
| First storm (no measurable rain for ≥ 30 days, from `ground_state`) | "First storm in a while: expect dirtier runoff; check BMPs first." |
| Permit `ca_cgp`, high event | "Pre-storm inspection due before Thu 3 pm." |
| Permit `epa_cgp`, `post_storm` | "0.31 in fell at KSMX. If your permit requires a post-storm inspection, it's due by Fri 9 am." |
| Permit `ca_igp`, moderate or higher inside operating hours | "Have the sampling crew ready." |

A test renders every template with worst-case values and asserts GSM-7 encoding and ≤ 306 characters (2 segments). If the extra lines don't fit, they are dropped from the text in a fixed order (permit, first storm, loose material) and kept in the email copy.

## 8. Site assessment

The detailed design, with every parameter and algorithm, is in [SITE_CHECK_DESIGN.md](./SITE_CHECK_DESIGN.md). This section is the summary.

### 8.1 When it runs

- After the pin is confirmed in onboarding, and whenever it moves: the API calls `site_assessment.spawn(site_id, reason)`.
- When the user taps "Check again" on the Site page, at most once a day per site.
- (v2) When new NAIP imagery comes out for the state, or a change check flags the site.

It never blocks onboarding or alerts. Until the first run finishes, the site has no exposure sectors and dust rules apply unboosted.

```python
@app.function(image=geo_image, volumes={"/geo": geo_volume}, memory=4096, timeout=900,
              retries=modal.Retries(max_retries=2, initial_delay=60.0))
def site_assessment(site_id: str, reason: str): ...
```

### 8.2 Steps (v1)

1. **Buildings within 2 km of the pin:** FEMA footprints with occupancy type, plus Overture footprints that don't overlap a FEMA one. Residential and other occupied classes are kept. Buildings within 150 m of the pin are listed as "possibly part of the site" and left out of clusters until the user decides.
2. **Clusters:** DBSCAN on footprint centroids (75 m chaining distance, at least 3 buildings), with scattered homes grouped by direction and distance, and clusters wider than 45° seen from the pin split by compass sector. Each cluster gets a hull, a building count, its distance and 16-point direction from the pin, and a name. The name is the Overture neighborhood or locality that contains it, else the most common nearby road name ("Elm St homes").
3. **Sensitive receptors:** Overture places within 2 km whose taxonomy is a school, hospital, child care, nursing or assisted living, or park or playground. Places below a confidence floor (0.5 to start; Overture's score is a relative filter) are dropped. Each receptor becomes its own cluster.
4. **Exposure sectors:** for each cluster, the bearings from the pin to its buildings, widened by ±15°, give the range of wind directions that carry dust toward it. Wind direction is where wind comes from, so the sector is bearing + 180°. Ranges that cross north are handled.
5. **Wind history:** 3 years of hourly URMA 10 m wind at the site's grid point give a 16-sector wind rose and, for each cluster, the share of hours with wind ≥ 8 mph inside its sector ("S winds 9% of the time").
6. **Exit roads:** Overture road segments that start within 300 m of the pin, used by the mud check (§9.2).
7. **Summary:** an LLM may phrase the summary sentence; code fills in every number after it returns.
8. **Write** one `assessment_runs` row with the data versions used (Overture release, FEMA file date, URMA period), plus its clusters, in one transaction. The new run becomes current; earlier runs are kept for 90 days.

### 8.3 Review and corrections

Corrections are append-only rows in `assessment_corrections`: confirm, rename, remove, add, or mark as part of the site. The current view is the latest run with corrections applied. A re-run keeps a correction when its target overlaps the new finding (≥ 50% area overlap, or within 50 m for points). Unreviewed findings are used and marked `unconfirmed` in alert records. Corrections also feed a review of the detection settings.

### 8.4 Use in rules

The `exposure_sectors` view (current clusters and their sectors, minus removed findings) feeds `SiteContext` on every hourly check (§6.3). Alerts copy the cluster's name, distance, direction and status into their compliance entry, so a record never depends on a later run.

### 8.5 Licenses and constraints

- FEMA USA Structures is a US government work.
- Overture places are CDLA Permissive 2.0 or Apache 2.0 and contain no OpenStreetMap data. Overture buildings include OSM data and are ODbL, and joining places with OSM-derived data may make the result ODbL. Derived findings stay internal until the terms are checked (PRD §6.7).
- URMA from dynamical.org is CC BY 4.0: attribution goes on the Site page and in the records PDF.
- No parcel owner names are stored (v2). No AI runs on Google imagery.

### 8.6 v2 components

| Component | Approach |
|---|---|
| Site boundary | Regrid parcel API: the parcel at the pin plus adjoining parcels with the same owner, compared in memory; owner names dropped before storing. MSHA mine ID and commodity for quarries. Distances then measure from the boundary. |
| On-site sources | A vision model drafts haul roads, stockpiles, bare ground and the exit from NAIP 60 cm imagery and 3DEP elevation. Results are stored as `ai_sketch` findings for review. |
| Stormwater path | Flow direction on the 3DEP 10 m DEM to the nearest NHD stream; EPA ATTAINS for impaired status. |
| Past-problems replay | The LLM turns the user's text into dates and places (JSON schema). URMA replays those hours, and matching sectors become suggested overrides the user accepts. |
| Change checks | A monthly Sentinel-2 comparison within 1 km flags new bare ground or housing for a re-run. |

## 9. Community reports

### 9.1 Intake

| Channel | Flow |
|---|---|
| QR code or short link `insiteweather.com/r/{code}` | Public Next.js pages: what you see → when → where (map pin) → phone code (Twilio Verify) → optional name and photo → receipt with a status link |
| Text to the reporter line | Reply with a one-tap link to the same form, carrying a signed token for the texting number, so no code is needed |
| Operator `REPORT` keyword | Logged with source `operator` and the note. The operator gets a link to drop the reporter's approximate location; until then path checks return "not enough data" |

On submit, in one transaction: a `community_reports` row, a `report_received` compliance entry, and the reporter's receipt message. Then the API calls `check_report.spawn(id, "initial")`.

**Abuse limits** (values Proposed): 3 reports per phone per site per day; a report from the same phone, site and type within 60 minutes merges into the first one as an update; public routes are rate-limited per IP and per phone hash.

### 9.2 The check

```python
@app.function(retries=modal.Retries(max_retries=2, initial_delay=10.0), timeout=120)
def check_report(report_id: str, pass_: Literal["initial", "urma"]): ...
```

1. **Gather evidence** (`insite/reports/evidence.py`):
   - Wind over the report window (the hour before submission, or the reported time ± 30 min): RTMA at the site's and the reporter's grid points, and the nearest station's readings. The `urma` pass uses URMA instead of RTMA.
   - The dry-ground state and rain in the prior 24 h (§6.2); operating hours, open alerts, and any `WATERED` or `SWEPT` logged.
   - Geometry: distance and bearing between site and reporter; exit roads (§8.2); the downhill path in v2.
   - Other sources upwind of the reporter (quarries, construction, unpaved roads) from the assessment's place data; other reports within 1 km and 60 minutes.
   - Photo: the LLM returns what it shows (dust, mud, muddy water, unclear) with a confidence. This counts as corroboration only.
2. **Score** (`insite/core/report_check.py`, pure; `report_check` rules): each row of the PRD §6.8 table earns points, and the total maps to *matches site conditions*, *partly matches*, *doesn't match* or *not enough data*.
   - **Dust path:** in some sample in the window, the wind came from within ±30° of the direction from the reporter to the site, at ≥ 3.58 m/s (8 mph).
   - **Dust conditions:** the clock allowed dust in that hour; full points at the moderate wind tier.
   - **Mud path:** the reporter is within 50 m of an exit road (v1) or downhill (v2).
   - **Mud conditions:** ≥ 0.254 mm of rain in the prior 24 h.
3. **Write** a `report_checks` row (inputs, scores, outcome, rule version, data sources) and a compliance entry. The `urma` pass always writes a new row; a changed outcome is a new entry, never an edit.
4. **Act:**
   - A match that is still happening (filed within 60 minutes of the dust or mud) texts the operator at once (`report_match`), outside the weekly limit. Outside operating hours it waits for 06:00.
   - A match creates a rule override (§9.4).
   - The reporter gets a text with the status link once the outcome exists.

**Timing:** submit → outcome within 5 minutes; the check doesn't wait for the hourly run. The newest RTMA hour may not be published yet, so the first pass uses the newest analysis plus station readings and records which it used. `hourly_check` spawns the `urma` pass once a report is 7 hours old.

### 9.3 Responses

Operators add response notes in the app (`report_responses`, append-only). A `WATERED` or `SWEPT` reply within 3 h of a matched report is linked to it. Response time is measured from submission to the first logged action.

### 9.4 Rule overrides

- A match creates a `rule_overrides` row: the matched wind direction ±30°, effect `boost_one_tier`, expiring after 60 days.
- When matched reports from at least two different phones overlap the same sector within 12 months, a new permanent row (`expires_at` null) is added. This caps how much one person can change a rule.
- Reports that don't match never create overrides. Three or more "doesn't match" reports near a site within 30 days raise a review flag for InSite staff.
- The operator is texted what changed and why; the regulator view lists every override.

### 9.5 Regulator view

- `agencies` hold a name, a service area polygon and the official complaint channel; `agency_members` link users to agencies.
- An agency sees a site when the site lies inside its area and is enrolled in `agency_sites` (by the facility's consent or the agency's requirement).
- RLS lets agency members `SELECT` reports (through the agency view), checks, responses, overrides and response times for those sites. They can't write.
- `GET /v1/agency/reports?from&to&format=csv` exports the same view.
- The agency's complaint channel appears on every reporter page for sites in its area.

### 9.6 Privacy and audit

- Reporter identity (`private.reporters`: encrypted phone, keyed phone hash, optional name) lives in a schema the Supabase API doesn't expose. The encryption and hash keys live in Modal Secrets.
- Facilities read reports only through `site_reports`, a view that checks site ownership and returns the report ID, type, time, outcome, distance rounded to 0.1 mi and 8-point direction. It never returns the name, phone, exact point or photo.
- Photos go to a private Supabase Storage bucket with EXIF metadata stripped on upload, and are served through short-lived signed URLs.
- No role, including InSite staff and the back end, can `UPDATE` or `DELETE` reports, checks, responses or overrides. Corrections are new rows.
- `audit_log` (append-only) records every insert into those tables and every staff read of reporter identity.

## 10. Data model

Supabase Postgres with PostGIS, all timestamps `timestamptz` (UTC). Abbreviated DDL:

```sql
create extension if not exists postgis with schema extensions;

create table profiles (                      -- one per Supabase auth user
  id uuid primary key references auth.users on delete restrict,
  username text unique, phone_e164 text not null unique, phone_verified_at timestamptz,
  sms_consent_at timestamptz, sms_consent_text_version text, sms_consent_ip inet,
  sms_opted_out_at timestamptz, created_at timestamptz default now()
);

create table grid_cells (                    -- cache: latest forecast only, overwritten
  id text primary key,                       -- e.g. 'MTR/85,105'
  last_modified timestamptz, forecast jsonb, fetched_at timestamptz
);

create table sites (
  id uuid primary key, user_id uuid not null references profiles,
  name text not null, address text, location geography(Point, 4326) not null, elevation_m real,
  timezone text not null, grid_cell_id text references grid_cells, station_ids text[],
  operating_days smallint[] default '{1,2,3,4,5}', operating_hours int4range,  -- local hours, e.g. [6,18)
  permit_profile text default 'none',        -- epa_cgp|ca_cgp|ca_igp|msgp|none
  stores_fuel_or_oil boolean default false,
  pf_2yr_24h_mm real, pf_25yr_24h_mm real, pf_source text,
  report_code text unique,                   -- short link and QR code
  status text default 'active', created_at timestamptz default now()
);

create table site_concerns (
  site_id uuid references sites, concern text, sensitivity text default 'cautious',
  active boolean default true, primary key (site_id, concern)
);

create table ground_state (                  -- dry-ground clock; state, not history
  site_id uuid primary key references sites, moisture_mm real not null default 0,
  as_of timestamptz not null, rain_24h_mm real[] not null, last_measurable_rain_at timestamptz
);

create table rules (name text, version int, definition jsonb not null,
  effective_from timestamptz not null, primary key (name, version));

create table events (
  id uuid primary key, code text unique not null, site_id uuid references sites,
  concern text, window_start timestamptz, window_end timestamptz, peak_tier text,
  status text,               -- forecasted|heads_up_sent|action_sent|acknowledged|no_action|cancelled
  trigger_values jsonb, rule_version int, forecast_issued_at timestamptz, revision int default 1,
  outcome text, outcome_values jsonb,        -- observed|not_observed|indeterminate
  created_at timestamptz default now(), updated_at timestamptz default now()
);
create table event_revisions (event_id uuid references events on delete cascade, revision int,
  snapshot jsonb, created_at timestamptz default now(), primary key (event_id, revision));

create table messages (
  id uuid primary key, event_id uuid references events, report_id uuid, user_id uuid references profiles,
  channel text, type text, body text, provider_id text, status text,
  sent_at timestamptz, delivered_at timestamptz,
  unique (event_id, type, channel),          -- exactly-once guard for alerts
  unique (report_id, type, channel)          -- and for report messages
);

create table inbound_messages (id uuid primary key, from_e164 text, to_e164 text, body text,
  provider_id text unique, received_at timestamptz, user_id uuid, parsed jsonb);
create table responses (id uuid primary key, event_id uuid references events,
  inbound_id uuid references inbound_messages, keyword text, note text, received_at timestamptz);

create table compliance_entries (            -- alerted events and community reports; append-only
  id uuid primary key, site_id uuid references sites, event_id uuid references events,
  report_id uuid, entry_type text, payload jsonb not null,
  supersedes_id uuid references compliance_entries, created_at timestamptz default now()
);

create table accuracy_daily (site_id uuid references sites, concern text, local_date date,
  alerted_observed int, alerted_not_observed int, missed int, indeterminate int,
  primary key (site_id, concern, local_date));

create table forecast_archive (              -- pilot only (ARCHIVE_FORECASTS)
  grid_cell_id text, nws_issued_at timestamptz, forecast jsonb, primary key (grid_cell_id, nws_issued_at));

-- Site assessment (§8)
create table assessment_runs (
  id uuid primary key, site_id uuid references sites, reason text,
  status text,                               -- running|done|failed
  data_versions jsonb, wind_rose jsonb, summary text,
  started_at timestamptz, finished_at timestamptz
);
create table receptor_clusters (
  id uuid primary key, run_id uuid references assessment_runs on delete cascade,
  site_id uuid references sites,
  kind text,          -- homes|school|hospital|child_care|care_home|park|possibly_on_site
  name text, building_count int, area geography(Polygon, 4326),
  distance_m real, bearing_deg real, sector_min_deg real, sector_max_deg real,
  exposure_share real, source text           -- fema|overture|both
);
create table assessment_corrections (        -- append-only
  id uuid primary key, site_id uuid references sites, target_id uuid,
  action text,                               -- confirm|rename|remove|add|on_site
  value jsonb, user_id uuid references profiles, created_at timestamptz default now()
);

-- Community reports (§9)
create schema private;                       -- not exposed by the Supabase API
create table private.reporters (
  id uuid primary key, phone_hash bytea unique not null, phone_ciphertext bytea, name text,
  verified_at timestamptz, phone_removed_at timestamptz
);
create table community_reports (             -- append-only
  id uuid primary key, code text unique not null,   -- e.g. 'CR-0318'
  site_id uuid references sites, reporter_id uuid references private.reporters,
  source text,                               -- web|sms|operator
  kind text,                                 -- dust_air|dust_settling|mud_road|muddy_water
  observed_at timestamptz, ongoing boolean, location geography(Point, 4326),
  note text, photo_path text, merged_into uuid references community_reports,
  created_at timestamptz default now()
);
create table report_checks (                 -- append-only; one row per pass
  id uuid primary key, report_id uuid references community_reports,
  pass text,                                 -- initial|urma
  rule_version int, inputs jsonb, scores jsonb, outcome text, created_at timestamptz default now()
);
create table report_responses (id uuid primary key, report_id uuid references community_reports,
  user_id uuid references profiles, response_id uuid references responses, note text,
  created_at timestamptz default now());
create table rule_overrides (                -- append-only
  id uuid primary key, site_id uuid references sites, sector_min_deg real, sector_max_deg real,
  effect text default 'boost_one_tier', source_report_ids uuid[],
  created_at timestamptz default now(), expires_at timestamptz   -- null = permanent
);

create table agencies (id uuid primary key, name text, area geography(MultiPolygon, 4326),
  complaint_channel text);
create table agency_members (agency_id uuid references agencies, user_id uuid references auth.users,
  role text, primary key (agency_id, user_id));
create table agency_sites (agency_id uuid references agencies, site_id uuid references sites,
  basis text, created_at timestamptz default now(), primary key (agency_id, site_id));

create table audit_log (id bigint generated always as identity primary key, actor text,
  action text, table_name text, row_id uuid, detail jsonb, at timestamptz default now());
```

**Row-level security:** enabled on every table. Signed-in users may `SELECT` their own `profiles`, `sites`, `site_concerns`, `events`, `messages`, `responses`, `compliance_entries`, `assessment_runs`, `receptor_clusters`, `assessment_corrections` and `rule_overrides` (joined through `sites.user_id = auth.uid()`). Community reports reach facilities only through `site_reports` (§9.6) and agencies only through their view (§9.5). Users have no `INSERT`, `UPDATE` or `DELETE` rights; all writes come from the Modal back end using a dedicated database role.

**Append-only records:** the back-end role has only `INSERT, SELECT` on `compliance_entries`, `community_reports`, `report_checks`, `report_responses`, `rule_overrides`, `assessment_corrections` and `audit_log`. Corrections are new rows that point at the original.

### 10.1 Data retention

| Data | Pilot | After the pilot | Mechanism |
|---|---|---|---|
| Latest forecast per grid square (`grid_cells`) | Overwritten hourly | Overwritten hourly | No history kept |
| Dry-ground state (`ground_state`) | Overwritten hourly | Overwritten hourly | One row per site |
| Forecast history (`forecast_archive`) | Kept for tuning | Not collected; table emptied | `ARCHIVE_FORECASTS` flag |
| Station readings, URMA/RTMA series, source map data | Not stored | Not stored | Read when needed |
| Events that never produced a message (and revisions) | Kept | Deleted 5 days after the window ends | `daily_maintenance` |
| Alerted events, their messages, replies and compliance entries | Permanent | Permanent | Never purged; append-only |
| Community reports, checks, responses and overrides | Permanent | Permanent | Compliance entries; append-only |
| Reporter phone number | 12 months | 12 months, then removed; the keyed hash stays for abuse limits | `daily_maintenance` |
| Assessment runs | Current run + 90 days | Current run + 90 days | Alerts copy what they used |
| Alert accuracy | Daily counts | Daily counts | `accuracy_daily` |

After the pilot, no raw weather history exists at all, which is less than the 5-day limit allows.

### 10.2 Backups

Supabase Pro includes daily backups kept for 7 days. Because compliance records are permanent, `daily_maintenance` also writes a gzipped export of `compliance_entries`, `events` (alerted), `messages`, `responses`, `community_reports`, `report_checks`, `report_responses` and `rule_overrides` to a Modal Volume. Reporter identities are not exported. Point-in-time recovery is not used during the pilot.

## 11. Web API (Modal, FastAPI)

One ASGI app deployed with `@modal.asgi_app()` at `api.insiteweather.com`. Routes under `/v1` require a Supabase access token (verified per D5), except onboarding routes, which use a signed, short-lived onboarding token in an `httpOnly` cookie, and `/v1/public` routes, which use the report's own signed token.

| Method & path | Purpose |
|---|---|
| `POST /v1/onboarding` | Address, concerns, phone, email, consent → onboarding ID + geocode result |
| `PUT /v1/onboarding/{id}/location` | Confirmed lat/lon → NWS grid square, stations, frequency depths; seeds the clock; spawns the assessment |
| `POST /v1/onboarding/{id}/verify` | Send Twilio Verify code |
| `POST /v1/onboarding/{id}/verify/check` | Check the code |
| `POST /v1/onboarding/{id}/complete` | Username + password → create Supabase user (admin API), profile and site; send welcome |
| `PATCH /v1/sites/{id}` | Name, pin (re-resolves the grid square and re-runs the assessment), concerns, sensitivity, operating days and hours, permit profile, fuel or oil storage, pause |
| `PUT /v1/me/contact` | Change phone or email (re-verification required) |
| `GET /v1/sites/{id}/outlook` | 5-day risk by concern: cached forecast + clock + rules (§6.3), computed on request |
| `GET /v1/sites/{id}/weather` | Hourly forecast series + nearest station, for the map |
| `GET /v1/sites/{id}/records?from&to&format=csv\|pdf` | Compliance records, generated on request and streamed back (nothing stored) |
| `GET /v1/sites/{id}/assessment` | Current findings as GeoJSON, wind rose and run status |
| `POST /v1/sites/{id}/assessment/corrections` | Confirm, rename, remove, add, or mark as part of the site |
| `POST /v1/sites/{id}/assessment/rerun` | "Check again" (once a day) |
| `GET /v1/sites/{id}/reports` | Reports from `site_reports`, with checks and responses |
| `POST /v1/reports/{id}/responses` | Operator response note |
| `POST /v1/public/reports`, `…/{id}/verify`, `…/{id}/verify/check`, `…/{id}/photo`, `…/{id}/submit` | Reporter flow (§9.1); the photo route returns a signed upload URL |
| `GET /v1/public/reports/{id}/status` | Reporter's status page data |
| `GET /v1/agency/reports?from&to&format=csv` | Regulator export (§9.5) |
| `POST /twilio/inbound`, `POST /twilio/reporter-inbound`, `POST /twilio/status` | Twilio webhooks (signature-verified) |

**Inbound replies** (`/twilio/inbound`):
1. Validate `X-Twilio-Signature`; reject otherwise.
2. Store the raw message in `inbound_messages`, even if unmatched.
3. Look up the user by `From`. Unknown number → "not recognized" reply.
4. `parse_reply(body)` (pure): first word = keyword, rest = note. Keywords: `WATERED`, `SWEPT`, `DONE`, `NOTNEEDED`, `REPORT`, `RECORDS`, `HELP`. STOP/START are handled by Twilio; the webhook mirrors opt-out state into `profiles`.
5. `match_reply(keyword, open_events)` (pure): `WATERED` → dust, `SWEPT` → stormwater, `DONE` → the only open event. Pick the soonest matching open event, or return an ambiguity or no-match result. `REPORT` creates an operator report (§9.1) instead.
6. In one transaction: insert `responses`, mark the event `acknowledged`, insert a compliance entry, insert the confirmation `messages` row; then send the confirmation.

**Records PDF:** generated in Python (WeasyPrint from an HTML template). Every PDF carries the PRD's disclaimer and the data attributions (NOAA, dynamical.org).

## 12. Website (`apps/web`)

- Next.js App Router on Vercel; sessions via `@supabase/ssr`.
- Pages: `/` (landing + start onboarding), `/start/*` (onboarding steps), `/login`, `/dashboard`, `/site` (assessment map and review), `/reports`, `/records`, `/settings`, `/agency` (regulator view), and the public `/r/[code]/*` reporter pages (no log-in).
- Reads (sites, events, records list, assessment findings) go straight to Supabase under RLS. The outlook, map data, record downloads, the assessment GeoJSON and every change go through the Modal API.
- Map: MapLibre with the site pin (draggable during onboarding); wind arrows and precipitation from `/weather`, with a time slider. The Site page adds cluster outlines, receptor icons, exposure wedges and the wind rose. Reports show at their rounded distance and direction.
- Mobile-first with large touch targets. Playwright covers onboarding and the reporter flow end to end against the dev environment.

## 13. Environments and deployment

| | dev | prod |
|---|---|---|
| Supabase | Own project | Own project |
| Modal | `dev` environment | `prod` environment |
| Vercel | Preview deployments | Production |
| Twilio | Test credentials and magic numbers; team phones only | Verified toll-free numbers: alerts and reporter line |

**CI/CD (GitHub Actions):**
- On pull request: `ruff`, `mypy`, `pytest`; website lint, typecheck and tests; Vercel preview.
- On merge to `main`: `supabase db push` and `modal deploy` to dev.
- On release tag: manual approval, then the same against prod.

**Building data:** `uv run geo-build --state CA` converts FEMA's state file to GeoParquet on the `geo` Volume. It is re-run when FEMA publishes an update or a new state is added.

Secrets (Twilio, Supabase service key and database URL, Resend, heartbeat URL, Claude API key, reporter encryption and hash keys) live in **Modal Secrets** for the back end and Vercel environment variables for the website (public Supabase keys only). Overture, FEMA, RTMA and URMA need no credentials.

## 14. Monitoring

| Check | Fires when | Where |
|---|---|---|
| Heartbeat | `hourly_check` hasn't checked in for 75 minutes | External heartbeat monitor → ops email/SMS |
| Stale forecast | Any active grid square's `fetched_at` older than 3 h | `system_health` view, checked by `hourly_check` |
| Grid square failing | A `check_grid_cell` call fails after all retries | Reported by `hourly_check` |
| Text failures | > 2% of texts failed in the last hour | `system_health` view |
| Unrecognized replies | > 5 per day | `system_health` view |
| Clock running on estimates | > 3 estimated hours in a site's last 24 h (station gaps) | `system_health` view |
| Slow report check | Submit → outcome > 5 minutes | `system_health` view |
| Assessment failing | A run fails after its retries | Ops email |
| Stale wind analysis | Newest RTMA hour > 2 h old at check time | Logged with the check; ops email if > 6 h |

`hourly_check` reads `system_health` at the end of each run and emails ops about anything outside its threshold. The external heartbeat covers the case where Modal or the job itself isn't running at all. Logs are structured JSON with `site_id`, `event_id`, `report_id` and `message_id`, viewable in the Modal dashboard.

## 15. Security and privacy

- RLS on every table; the website only ever holds the user's own token and the public Supabase key.
- The Supabase service key and database credentials exist only in Modal Secrets.
- Twilio webhooks are signature-checked. Onboarding, verify and public report routes are rate-limited per IP and per phone hash.
- Phone numbers are stored in E.164 format and masked to the last 4 digits in logs.
- Consent records store the timestamp, IP and consent text version for toll-free verification and TCPA purposes.
- Reporter identities, exact locations and photos never reach facilities (§9.6). Status links carry a signed token, not the reporter's phone.

## 16. Testing

| Layer | Approach |
|---|---|
| `insite/core` | Unit tests (95%+ coverage target) for rules, window merging, event reconciliation, `plan_alerts` (weekend, quiet hours, late detection, hourly granularity), `parse_reply` / `match_reply`; property-based tests with Hypothesis for timing edge cases |
| Dry-ground clock and QPE | The `drying_examples.py` scenarios as fixtures (hold and clock hours per case); QPE edge cases: PoP start, a failed first block, extension, a block that straddles midnight local time |
| Report scoring and sectors | Unit tests per check row; Hypothesis for bearings that cross north and ±30° edges; the design's stories as fixtures (CR-0318 matches, CR-0316 doesn't match after 0.35 in of rain) |
| `insite/weather` | Recorded NWS responses from several regions and seasons; interval expansion, unit conversion, `304` handling, null intervals; recorded RTMA and URMA reads |
| Site assessment | Golden tests on 3 pilot sites with frozen extracts of FEMA, Overture and URMA: cluster counts, names and sectors within tolerance |
| Backtesting | `uv run backtest --site <lat,lon> --from --to` replays historical weather from NOAA's public archives through the clock and rules, and reports alerts per week, precision and recall. It also compares the clock with the old 48-hour gate |
| Integration | `check_grid_cell` and `check_report` against the dev Supabase project with fake NWS and NOAA servers and Twilio test credentials; run twice to prove no double texts |
| End to end | Playwright: onboarding → simulated forecast → alert → reply → record; report → check → operator text → status page |

## 17. Running cost (pilot estimate, ~10 sites)

| Item | Monthly |
|---|---|
| Vercel Pro (1 seat) | $20 |
| Supabase Pro (prod, Micro compute included; photo storage within the plan) | $25 |
| Supabase dev project (Micro compute) | ~$10 |
| Modal (Starter plan; assessments and checks are minutes of compute, within the $30 monthly credit) | ~$0 |
| Twilio toll-free number + ~400 text segments | ~$7–10 |
| Second toll-free number for reports + texts (after the pilot) | ~$3–5 |
| Claude API (photo checks, summaries) | ~$5–10 |
| Maps (Stadia or MapTiler commercial plan) | $20–30 |
| Resend (free plan: 3,000 emails/month) | $0 |
| Heartbeat monitor (free tier) and domain | ~$2 |
| **Total** | **~$92–112** |

Prices checked November 2026; the reporter-line and Claude API rows are estimates to confirm. Each additional site adds roughly $0.50 a month in texts. Regrid parcel lookups (v2) are priced separately.

## 18. Delivery plan

Maps to the PRD milestones:

1. **Phase 0:** repo scaffold (`apps/web`, `backend`, `supabase`), CI, Supabase dev + prod projects with PostGIS, Modal environments, Vercel project; Twilio toll-free number bought and verification submitted on day one (about 3 business days; nothing can be texted until it is approved).
2. **Phase 1:** `insite/weather` (including dewpoint, sky cover and advisories), the dry-ground clock, QPE blocks, rules v2, evaluation and event reconciliation, `hourly_check` (without sending), backtest CLI. Confirm how far back NWS station readings go and whether pilot stations report hourly rain.
3. **Phase 2:** `insite/messaging` with context lines and permit reminders, alert planning and sending, Twilio webhooks, `daily_maintenance`, heartbeat.
4. **Phase 3:** website, onboarding and settings API, outlook, records export; site assessment v1 (`geo` Volume, `site_assessment`, Site page, receptor boost).
5. **After the pilot:** community reports (reporter line, public pages, `check_report`, overrides, regulator view) and the severe tier; then assessment v2.

## 19. Open technical questions

1. Is Micro compute enough for the prod Supabase project after measuring load?
2. MapTiler or Stadia for tiles and geocoding (cost at expected volume)?
3. How far back do NWS station readings go, and do pilot stations report hourly rain? If not, should the clock use MRMS radar rainfall for observed hours?
4. Is a Modal Volume a sufficient second copy of compliance records, or should the nightly export go to a separate object store?
5. Do the Modal Starter plan's limits on scheduled functions and web endpoints fit (this design uses 2 schedules, 1 web app and 2 on-demand functions), or is a paid plan needed for production?
6. Should outcomes also be cross-checked against official NOAA climate records, which arrive a day or more later?
7. The on-site calibration phase needs months of forecast-versus-measured history. It will need its own retention rule, for example keeping only the calibration statistics.
8. FEMA building data: keep state files on the Volume (current plan) or query FEMA's feature service per site?
9. Does the dynamical.org URMA archive cover at least 3 years, and how far behind real time is it? If not, read NOAA's URMA GRIB2 for the wind rose.
10. Is the latest RTMA hour usually published within 5 minutes, or should the first check lean on RTMA's 15-minute rapid-update product or station data?
11. Confirm the precipitation frequency server's point-query terms, and plan the switch to NOAA Atlas 15 Volume 1.
12. Should facilities ever see report photos, and how precise should locations be in the regulator view?
