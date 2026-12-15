# Site check (neighborhood mapping): Technical Design

**Status:** Draft v0.2 (first real-data run) · **Updated:** 2026-12-14 · **Implements:** [PRD](./PRD.md) §6.7, v1 layers · **Parent:** [TECHNICAL_DESIGN.md](./TECHNICAL_DESIGN.md) §8

The site check maps what is around a site and turns it into rules the hourly check can use. From the confirmed site pin it finds the homes and occupied buildings within 2 km, groups them into named clusters, finds schools, hospitals, child care, care homes and parks, works out which wind directions carry dust toward each, and measures how often that wind blows. This document is the detailed design for that feature; where it is more specific than the parent design, it wins.

## 1. Scope

**v1 (this design):** neighbor clusters, sensitive receptors, exposure sectors, wind history and wind rose, buildings that may be part of the site, exit roads (for the later mud check), user corrections, and the receptor boost used by the dust rule.

**Not in v1:** site boundary from parcels, the AI sketch of on-site sources, the stormwater path, past-problems replay and satellite change checks (parent §8.6). Until the boundary exists, every distance and direction is measured from the confirmed pin.

**Done means:**
- A run for one site finishes in under 3 minutes and never blocks onboarding or alerts.
- Every number in a finding can be reproduced from the run's recorded inputs (data versions and parameters).
- The site's alerts only ever get stricter because of the site check, never looser.

## 2. How it fits

```mermaid
flowchart LR
    PIN[Site pin confirmed<br/>or moved] --> RUN[site_assessment<br/>Modal function]
    FEMA[(FEMA buildings<br/>GeoParquet)] --> RUN
    OVT[(Overture buildings, places,<br/>roads, divisions)] --> RUN
    WIND[(URMA hourly wind,<br/>3 years)] --> RUN
    RUN --> DB[(assessment_runs,<br/>receptor_clusters)]
    COR[User corrections] --> DB
    DB --> VIEW[exposure_sectors view]
    VIEW --> HOURLY[Hourly check:<br/>receptor boost]
    DB --> SITE[Site page]
```

The run writes findings; corrections are stored beside them; the `exposure_sectors` view joins the two, and the hourly check reads that view. Alerts copy the cluster they used into their compliance entry.

## 3. Data sources

| Source | Fields used | Access | License |
|---|---|---|---|
| [FEMA USA Structures](https://gis-fema.hub.arcgis.com/pages/usa-structures) | Footprint, `BUILD_ID`, `OCC_CLS` (Residential, Commercial, Industrial, Agriculture, Government, Education, Assembly, Religion, Utility and Misc, Unclassified) | State download converted once to GeoParquet on the `geo` Volume (`geo-build`); FEMA's feature service is a development fallback | US government work |
| Overture buildings | Footprint, `subtype`, `class`, `names.primary` | DuckDB over `s3://overturemaps-us-west-2/release/<release>/theme=buildings/type=building/*`, bbox filter | ODbL (includes OSM) |
| Overture places | Point, `names.primary`, `taxonomy.primary`, `taxonomy.hierarchy`, `taxonomy.alternates`, `basic_category`, `confidence`, `operating_status` | Same, `theme=places/type=place` | CDLA Permissive 2.0 / Apache 2.0 |
| Overture divisions | `division_area` polygons with subtype `macrohood`, `neighborhood`, `microhood`; `names.primary` | Same, `theme=divisions/type=division_area` | ODbL (includes OSM) |
| Overture transportation | Road `segment` lines, `class`, `names.primary` | Same, `theme=transportation/type=segment` | ODbL (includes OSM) |
| NOAA URMA (hourly 2.5 km analysis) | 10 m wind u/v (or speed and direction) at the site's grid point | dynamical.org Icechunk Zarr (`s3://dynamical-noaa-urma`); NOAA `noaa-urma-pds` GRIB2 as fallback | CC BY 4.0 (dynamical.org copy) |
| Nearest ASOS station (development fallback only) | Hourly wind speed and direction | Iowa Environmental Mesonet ASOS archive | Public |

Notes:
- Overture place categories changed in the September 2026 release (`categories` was replaced by `taxonomy`). Category matching (§4.6) uses keyword rules over the place's own labels, so it survives small renames.
- Most Overture footprints carry no `subtype` (97% in Plymouth). §4.2 says how they are treated.
- A station-based wind rose is clearly labelled as such in the run record; production uses URMA.
- **Checked on real data (Plymouth MA, 2026-12-14, Overture 2026-11-18.0):** FEMA's feature service and its `BUILD_ID` and `OCC_CLS` fields work as written; Overture road classes and building subtypes match the values used here; the IEM ASOS query (`report_type=3`) returns about 25,600 of 26,300 hours for 3 years. Plymouth has no Overture neighborhood polygons, so every name there comes from roads. Still unconfirmed: the dynamical.org URMA prefix and variable names.
- The Census geocoder has no match for some industrial addresses (300 Cherry St, Plymouth); Overture's address points (from MassGIS) did. Onboarding uses the pin the user confirms, so this only matters for test runs.

## 4. Pipeline

All steps after loading are pure functions in `insite/core/sitecheck/`. Every tunable number lives in one versioned parameter set (`sitecheck` v2) that each run records.

| Parameter | v1 value | Used in |
|---|---|---|
| `radius_m` | 2000 | §4.2 search radius |
| `on_site_radius_m` | 150 | §4.3 nearest edge of a building |
| `on_site_min_area_m2` | 50 | §4.3 smaller footprints near the pin are not listed |
| `cluster_eps_m` | 75 | §4.4 neighbor distance between building centroids |
| `cluster_min_buildings` | 3 | §4.4 |
| `max_arc_deg` | 45 | §4.4 split clusters wider than this, seen from the pin |
| `max_depth_m` | 1000 | §4.4 split clusters deeper than this |
| `home_share` | 0.6 | §4.5 a cluster is "homes" at or above this share |
| `unknown_home_area_m2` | 50–500 | §4.2 untyped footprints in this range can count as homes |
| `unknown_home_context_m` | 100 | §4.2 …if a known home is this close |
| `accessory_gap_m` | 15 | §4.2 …but not this close (a garage or shed) |
| `place_min_confidence` | 0.5 | §4.6 |
| `place_dedupe_m` | 100 | §4.6 |
| `sector_widen_deg` | 15 | §4.7 added to each side of a cluster's arc |
| `name_road_search_m` | 100 | §4.9 |
| `exit_road_m` | 300 | §4.10 |
| `boost_min_speed_ms` | 3.58 (8 mph) | §4.8, §6 |
| `dust_speed_ms` | 6.71 (15 mph) | §4.8 |
| `wind_years` | 3 | §4.8 |

### 4.1 Coordinates

Everything is projected to an **azimuthal equidistant projection centred on the pin**. In it, a point's distance from the origin is its true distance from the site and its angle is its true bearing, so distances, bearings and arcs need no further correction. Results are stored back in WGS 84.

### 4.2 Buildings

1. Load FEMA and Overture footprints that intersect the 2 km circle.
2. Give each a **use**:

| Use | FEMA `OCC_CLS` | Overture `subtype` |
|---|---|---|
| `home` | Residential | residential |
| `workplace` | Commercial, Government, Assembly, Religion | commercial, civic, religious, service, entertainment |
| `school` | Education | education |
| `medical` | — | medical |
| `ignore` | Industrial, Agriculture, Utility and Misc | industrial, agricultural, outbuilding, transportation, military |
| `unknown` | Unclassified | none |

3. **Merge:** keep every FEMA footprint; add an Overture footprint only if it touches no FEMA footprint. FEMA wins because it carries occupancy for every US building over 450 sq ft.
4. **Untyped footprints:** an Overture footprint with no subtype is first classed from its OSM `class` where it has one (house, apartments → home; school → school; garage, shed, barn → ignore). A building still `unknown` (including FEMA Unclassified) counts as a home only if its footprint is 50–500 m² and, when FEMA data is loaded, a known home lies 15–100 m from it. Otherwise it is dropped.
   - Why: FEMA lists every building over 450 sq ft, so an extra footprint is usually a garage or shed beside a house (closer than 15 m), or a canopy or store in a business area (no home within 100 m). In Plymouth, counting all of them made 208 extra "homes", including fake homes 0.1 mi from the site. A new house FEMA missed still counts, because it sits among other homes.
   - Without FEMA data there is no context, so size alone decides.

### 4.3 Possibly part of the site

Buildings with any part within 150 m of the pin are listed as `possibly_on_site` and left out of clusters, whatever their use: a site's own plant and sheds are usually industrial, which §4.2 would otherwise drop. Footprints under 50 m² are not listed. Each is named by its distance in feet and direction ("Building near the pin, 430 ft NE"). The user confirms or rejects them on the Site page (§5).

### 4.4 Clusters

Occupied buildings (`home`, `workplace`, `school`, `medical`) are clustered on their centroids:
1. **Density clustering** (DBSCAN): buildings within 75 m of each other chain together; a cluster needs at least 3 buildings. Implemented with a grid index, so 20,000 buildings take well under a second.
2. **Scattered buildings** that join no cluster are grouped by 16-point compass sector and distance band (0–500 m, 500–1000 m, 1000–2000 m), so rural homes still form findings ("3 homes 0.3 mi W").
3. **Split wide clusters:** seen from the pin, a cluster spanning more than 45° is split along the 16-point sector lines (22.5° each); one deeper than 1000 m is split at the distance bands. A piece with fewer than 3 buildings joins the largest neighbouring piece of the same cluster. This keeps each finding narrow enough to have a meaningful wind direction.

### 4.5 Cluster facts

For each cluster:
- **Kind:** `homes` if at least 60% of its buildings are homes, otherwise `workplaces`.
- **Distance:** to its nearest building edge, since that is where dust arrives first.
- **Direction:** bearing to its centroid, reported as a 16-point compass word.
- **Outline:** convex hull of its footprints, for the map.
- **Counts:** buildings and homes.

### 4.6 Sensitive receptors

From Overture places within 2 km, keeping `operating_status` not permanently closed and `confidence` ≥ 0.5. Matching looks at the place's most specific labels (taxonomy primary first, then `basic_category` and alternates) and stops at the first that decides; parent labels in the hierarchy are ignored, since "education" would also match a driving school.

| Kind | A label matches when it contains |
|---|---|
| `school` | `school`, `preschool`, `kindergarten`, or ends in `_school` (not `driving_school`, `music_school`, or anything under `specialty_school`, such as beauty and trade schools) |
| `child_care` | `child_care`, `day_care`, `youth_organization` (Boys & Girls Clubs) |
| `hospital` | `hospital` (not `animal_hospital`) |
| `care_home` | `nursing_home`, `assisted_living`, `retirement`, `senior_living`, `memory_care`, `adult_day_care`, `hospice` |
| `park` | `park`, `playground`, sports fields (`sport_field`, `soccer_field`, `baseball_field`…) (not `parking`, `amusement_park`, `mobile_home_park`) |

- Places of the same kind within 100 m are one receptor (the highest-confidence name wins).
- A receptor's outline is the footprint that contains its point (or the nearest within 50 m); otherwise a 50 m circle, or 100 m for parks.
- Other school buildings within 150 m of a named school (portables, a gym) join its campus outline; hospitals do the same with medical buildings.
- FEMA Education buildings with 500 m² or more of floor area between them and no school place nearby become an unnamed school receptor.
- Each receptor is its own finding, kept out of the neighbor clusters, so "Ridgeview Elementary" is never folded into "Elm St homes".

### 4.7 Exposure sectors

For each finding, the bearings from the pin to every vertex of its footprints are collected. The **smallest arc that covers them all** is found (sort the bearings and drop the largest gap). It is widened by 15° on each side, then turned around by 180°, because wind direction is named for where the wind comes from. The result is stored as `sector_min_deg` and `sector_max_deg`, read clockwise, and may cross north (e.g. 350° → 20°).

### 4.8 Wind history

1. Read 3 complete years of hourly URMA 10 m wind at the site's grid point; derive speed (m/s) and the direction the wind comes from.
2. **Wind rose:** hours counted in 16 sectors × 4 speed bands (< 8, 8–15, 15–20, ≥ 20 mph).
3. **Per finding:** `exposure_share` = share of all hours with wind ≥ 8 mph from inside its sector ("S winds 9% of the time"); `dust_share` = the same at ≥ 15 mph.
4. If the wind read fails, the run still finishes with sectors but no shares, and is marked `partial`. Sectors alone are enough for the rules.

### 4.9 Names

Tried in order, first match wins:
1. A neighborhood, microhood or macrohood polygon that contains at least 60% of the cluster's buildings: "Maple Ridge homes".
2. The road name nearest to the most of its buildings, within 100 m, from road classes people live on (residential, living street, unclassified, tertiary, secondary, primary): "Elm St homes". Suffixes are shortened (Street → St, Road → Rd, Avenue → Ave, Drive → Dr, Lane → Ln, Court → Ct, Boulevard → Blvd, Place → Pl, Circle → Cir, Highway → Hwy).
3. A fallback from the facts: "Homes 0.6 mi NE".

Workplace clusters end in "businesses" instead of "homes". Receptors use the place name, or "School 1.0 mi E" without one. Two findings with the same name get their compass word added ("Elm St homes, north").

### 4.10 Exit roads

Road segments for vehicles with any point within 300 m of the pin are stored with their names. The community report check uses them later to decide whether a mud report sits on a road leading from the site.

### 4.11 Summary sentence

Built from a template, so every number comes from code: "We found 61 homes in 4 groups within 1.2 mi. The closest are the Ridge Rd homes, 0.3 mi W. Sensitive places nearby: Ridgeview Elementary, 1.0 mi E." A name that already gives distance and direction ("Homes 0.6 mi NE") is not followed by them again. An LLM may rephrase it later; numbers are re-inserted after it returns.

### 4.12 Run record

Each run stores its status (`running`, `done`, `partial`, `failed`), parameter version, data versions (Overture release, FEMA file date, wind source and period), timings and counts, so a finding can always be traced to what produced it.

## 5. Corrections

The user can **confirm**, **rename**, **remove** or **add** a finding, or mark a building as **part of the site**. Corrections are append-only rows; the current view is the latest run with corrections applied in order.

- A finding with no correction is `unconfirmed` and still used.
- A re-run carries a correction over when its target overlaps a new finding by at least 50% of the smaller outline, or, for receptors, lies within 50 m.
- A removed finding never feeds the rules. A building marked as part of the site is excluded from every later run.
- An added finding is drawn by the user (a point or outline plus a kind); its sector is computed the same way as any other.

## 6. Use in alerts

The `exposure_sectors` view lists, for each active site, the current findings that are not removed, with their sector, name, distance, direction and status. The hourly check passes them to one pure function:

```python
def receptor_boost(tier: Tier, wind_speed_ms: float, wind_from_deg: float,
                   sectors: list[ExposureSector], min_speed_ms: float = 3.58) -> BoostResult: ...
```

- A **moderate** dust hour becomes **high** when the wind is at least 8 mph and comes from inside any sector. The result names the finding (closest first) and whether it is confirmed.
- It never lowers a tier and never touches stormwater.
- Community report overrides (parent §9.4) are passed in as extra sectors and use the same function.

## 7. Data model

Same tables as the parent design (§10), with these columns made explicit:

The migration is `supabase/migrations/20261215000100_site_check.sql` (it builds on `20261215000000_core_sites.sql`). In outline:

| Table or view | Holds |
|---|---|
| `assessment_runs` | One row per run: status, parameter version and values, data versions, wind rose, exit roads, summary, stats, warnings, start and finish times |
| `receptor_clusters` | One row per finding of a run: kind, name, status (with corrections up to that run applied), `user_added`, counts, outline and centroid (`geography`), distance, bearing, compass word, sector, exposure and dust shares, source, and the run's stable `finding_key` |
| `assessment_corrections` | Append-only (a trigger refuses updates and deletes). `value` keeps a GeoJSON snapshot of the target's outline, so the next run can find it again; an added finding also stores its computed distance and sector |
| `exposure_sectors` (view) | The current run's findings that can receive dust, minus anything removed, with names and statuses from corrections made since that run, plus findings added since. `security_invoker`, so row-level security on the tables applies |

Corrections made before a run are applied by the run itself (`assess(corrections=...)`); the view only has to apply the ones made after it. The source buildings, places and hourly wind series are never stored.

## 8. Code layout

```
backend/insite/core/sitecheck/     pure, no I/O
  params.py        the versioned parameter set
  geo.py           site projection, bearings, compass words, arcs
  buildings.py     use mapping, merge, untyped footprints, possibly-on-site
  cluster.py       grid DBSCAN, scattered buildings, splitting
  receptors.py     place matching, dedupe, outlines
  naming.py        division, road and fallback names; suffixes; de-duplication
  windrose.py      rose and per-sector shares
  corrections.py   apply corrections, carry them across runs
  facts.py         distance, direction and sector for any outline
  boost.py         receptor_boost
  summary.py       summary sentence
  assess.py        the whole check, from loaded inputs to findings
  model.py         dataclasses shared by the above
backend/insite/assessment/        I/O
  overture.py      DuckDB queries against a pinned Overture release
  fema.py          GeoParquet reader; feature-service reader for development
  wind.py          URMA Zarr reader; ASOS station reader (development)
  fixtures.py      synthetic neighborhood for offline runs and tests
  pipeline.py      run_site_check(site, sources) → AssessmentResult
  output.py        GeoJSON, run JSON and HTML map preview
  cli.py           insite-sitecheck command
backend/insite/db/sitecheck.py    save a run, append a correction, load corrections for a re-run
supabase/migrations/              core sites tables and the site check tables
```

## 9. Running locally

```
cd backend
uv sync
uv run insite-sitecheck --demo --out out/demo                      # offline, synthetic neighborhood
uv run insite-sitecheck --lat 34.9530 --lon -120.4357 --out out/smx \
    --fema data/fema_CA.parquet --overture-release 2026-09-23.1 --wind iem:SMX \
    --extract data/extracts/smx
```

Each run writes `findings.geojson`, `run.json`, `summary.txt` and `map.html` (a preview that opens in a browser). Real-data runs need network access to the hosts in §3, plus DuckDB's `spatial` and `httpfs` extensions, which DuckDB downloads on first use. The FEMA file comes from `uv run geo-build --source <state .gdb.zip> --out data/fema_CA.parquet --state CA`. `--extract DIR` saves everything the run read (Overture rows, FEMA buildings, the wind series) to DIR, so later runs and golden tests work offline:

```
uv run insite-sitecheck --lat 41.96287 --lon -70.71036 --overture-release 2026-11-18.0 --overture-base DIR \
    --fema DIR/fema.parquet --wind file:DIR/wind.npz --out out/rerun
```

Use a current Overture release (list `s3://overturemaps-us-west-2/release/`); 2026-09-23.1 is the first with the `taxonomy` place categories.

## 10. Testing

| Layer | Approach |
|---|---|
| Geometry | Bearings and compass words at known points; arcs that cross north; widening and turning sectors around |
| Clustering | Synthetic grids: separate neighborhoods stay apart, a ring of houses around the pin splits by sector, scattered rural homes group by sector and band |
| Buildings and receptors | Use mapping, the FEMA-first merge, untyped footprints, place matching and its exclusions, dedupe |
| Names | Division beats road; road suffixes; fallback; duplicate names |
| Wind | Rose counts and shares on a hand-built series, including calm hours and directions on sector edges |
| Corrections and boost | Carry-over by overlap; removed findings ignored; boost only moderate → high and only above 8 mph |
| Pipeline | The synthetic neighborhood end to end, compared with expected findings |
| Real data | Golden runs from frozen extracts in `backend/tests/data/`. Done: Plymouth MA (an industrial yard by Route 3, about 900 KB). To do: the 3 pilot sites |

## 11. Cost and performance

A 2 km Overture query reads only the row groups that overlap the site (a few MB). The URMA read is one grid point over 3 years (about 26,000 hours). The pure steps take under a second for 20,000 buildings. Expected run time is under a minute on Modal, within the Starter plan's credit.

## 12. Open questions

1. Overture labels: confirmed for schools, preschools, hospitals, assisted living, hospice, dog parks and sports fields in Plymouth. Not yet seen in real data: `child_care`/`day_care`, `nursing_home`, `playground`. Known mislabels: Overture calls some clinics `hospital` ("Medical Center At The Park"); users can remove them (§5).
2. Confirm the dynamical.org URMA variable names, archive start and update lag.
3. Is 75 m the right chaining distance for pilot neighborhoods, and is 45° the right split? Tune on the 3 pilot sites.
4. Should workplaces (offices, shops) count toward the receptor boost, or only homes and sensitive receptors? v1 counts both.
5. FEMA state files on the Volume, or the feature service per site (parent open question 8)?
6. **The boost needs a distance limit.** In Plymouth, homes and receptors within 2 km surround the site: their sectors cover 97% of the compass, so the boost would turn 98% of windy moderate hours into high, which is the same as alerting on high every time. Limited to findings within 800 m (0.5 mi), it applies in 16% of windy hours (73% if workplaces count); within 1,200 m, 60% (95%). Proposal: keep mapping to 2 km for the Site page, but boost only for findings within a set distance, and decide question 4 at the same time.

## 13. Build plan

1. **Done (branch `site-check`):** pure logic with tests, the offline demo on a synthetic neighborhood, the Overture/FEMA/wind readers, the command line with GeoJSON and map outputs, the migrations, and saving runs and corrections (tested against local Postgres with PostGIS).
2. **Real readers:** first run done on a test site (Plymouth MA, 2026-12-14): readers confirmed, untyped-footprint and near-pin rules fixed, receptor labels tuned, golden test frozen. Still to do: the Santa Maria pilot site, and the boost distance limit (question 6).
3. **Modal and API:** the `site_assessment` function and API routes for findings, corrections and re-runs.
4. **Site page:** map, findings list, corrections (design boards 6.1–6.4).
5. **Hourly check:** the receptor boost wired into dust evaluation.
