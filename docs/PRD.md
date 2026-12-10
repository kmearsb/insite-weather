# InSite Weather: Product Requirements

**Status:** Draft v0.3 · **Updated:** 2026-12-10 · **Technical design:** [TECHNICAL_DESIGN.md](./TECHNICAL_DESIGN.md) · **Roadmap:** [ROADMAP.md](./ROADMAP.md)

† = assumption not in the original brief; needs confirmation.

## 1. Summary

InSite Weather texts industrial site operators **before** weather turns into a pollution problem. A user enters a site address, pollution concerns (dust, stormwater), phone and email. The system watches National Weather Service (NWS) forecasts and texts a recommended action ahead of risky conditions. The user replies `WATERED` or `SWEPT`, which stops further alerts for that event and creates a timestamped compliance record.

## 2. Problem

- Permits require facilities to prevent weather-driven pollution: dust from dry, gusty conditions; sediment and debris in stormwater during heavy rain.
- Nobody on site watches the forecast with pollution in mind, so the response is reactive: complaints, track-out onto roads, dirty runoff, and DEP/EPA citations.
- Usually one person runs the whole site. They want to be proactive but can't watch the sky all day.
- No simple tool turns a forecast into a site-specific "do this by then" text and records the response.
- Dust complaints come from particular neighbors under particular winds, but forecasts and generic thresholds ignore where the neighbors are.

## 3. Users

**Primary user: the site operator** (e.g., quarry operations manager). Sees permit conditions as a drag on efficiency but badly wants to avoid citations. Has low web skills and texts all day. Knows the site completely.

Design principles:
- **SMS first.** Every core action works by text alone; the web app is for setup and records.
- **Plain language.** "Dry, gusty winds Thu 10am–6pm", not meteorology.
- **Few alerts.** One event per weather system, no nagging.
- **Forgiving replies.** `watered`, `Watered!` and `WATERED 2 trucks` all work.

## 4. Goals and metrics†

| Metric | Target |
|---|---|
| Sign-ups that finish onboarding | ≥ 80% |
| Action alerts answered before the event | ≥ 60% |
| Observed qualifying conditions that were alerted (recall) | ≥ 90% |
| SMS delivery success | ≥ 99% |
| Forecast pull → alert sent | ≤ 15 min |
| Sites retained at 90 days | ≥ 70% |
| **Guardrails:** monthly STOP rate < 5%; ≤ 3 alert texts per site per week on average | |

## 5. Scope

**MVP (must have)**
1. Web sign-up and log-in, with map confirmation of the site location and phone verification.
2. Scheduled NWS forecast and observation ingestion, plus a check of whether each alerted condition actually occurred (see §6.5 for what is kept).
3. SMS alerts on the 72 h / 24 h cadence, including the weekend rule.
4. Two-way SMS: replies stop alerts for the event and create compliance records.
5. STOP/HELP handling and SMS consent capture.

**Should have:** downloadable records (PDF/CSV) via log-in; adjustable sensitivity (high only vs. moderate + high); email copies of alerts; site operating days†; weather map; **site assessment v1** (§6.7): automatic map of neighbors and sensitive receptors, wind directions that carry dust toward them, and dust thresholds that tighten for those winds†.

**Later:** payments and subscriptions; **on-site weather station calibration** (learn how site conditions differ from the area forecast because of terrain, waterbodies and so on, then adjust alerts per site); **site assessment v2** (§6.7): site boundary from parcel records, AI sketch of haul roads and stockpiles from aerial imagery, complaint replay, change checks; multiple sites and recipients; more concerns.

**Out of scope:** permit interpretation, sampling or inspection tracking, non-US sites, native apps.

## 6. Requirements

### 6.1 Onboarding

1. Enter address (with autocomplete) → choose concerns → enter mobile number and email, and tick the SMS consent box → **Create account**.
2. Confirm the site on a map; drag the pin if needed. The confirmed point is what gets monitored. The site assessment (§6.7) then starts in the background; reviewing it is optional and never blocks sign-up or monitoring.
3. Enter the 6-digit code texted to the phone.
4. Create a username and password ("used to access your compliance records").
5. Welcome text and email are sent, and monitoring starts. No alerts are sent before the phone is verified.

The whole flow should take under 3 minutes on a phone.†

### 6.2 Concerns and draft triggers†

Thresholds are starting points for subject-matter review, not final values.

| Concern | Action / reply | Moderate | High |
|---|---|---|---|
| **Dust** | Water roads and stockpiles / `WATERED` | Wind ≥ 15 mph or gusts ≥ 25 mph, RH ≤ 45%, < 0.10 in rain in prior 48 h | Wind ≥ 20 mph or gusts ≥ 30 mph, RH ≤ 35%, < 0.10 in rain in prior 48 h |
| **Stormwater** | Sweep, clean up, check BMPs / `SWEPT` | ≥ 0.10 in in 24 h, PoP ≥ 50% | ≥ 0.50 in in 24 h or ≥ 0.25 in in 6 h, PoP ≥ 60% |
| **Track-out** (open question) | Sweep exits / `SWEPT` | ≥ 0.10 in during operating hours | — |

Sensitivity setting: **Standard** alerts on high only; **Cautious** alerts on moderate and high (default†).

### 6.3 Alert cadence

1. **~72 h out:** heads-up only, no action needed.
2. **Weekend rule:** if the event starts on a Saturday or Sunday (later also non-operating days†), the first message asks for precautionary action before the weekend.
3. **~24 h out**, if still forecast: action alert asking the user to act and reply when done.
4. **Late detection:** if first detected under 24 h out, send the action alert immediately.
5. **Reminder†:** one reminder 6 h before the event if there's no reply.
6. **Cancellation†:** a short "no longer expected" text if the event drops out of the forecast after an alert.
7. **Quiet hours†:** nothing between 8 pm and 6 am site time.
8. Every message names the site, the risk, the time window, the action and deadline, and the reply keyword. Keep it to 2 SMS segments or fewer.

### 6.4 Replies

- The first word is the keyword; anything after it is saved as a note.
- `WATERED` → dust; `SWEPT` → stormwater/track-out; `DONE` → the only open event.
- A valid reply logs the action, stops alerts for that event and sends a confirmation with a record ID.
- If the reply is ambiguous or doesn't match an open event, answer with the open events and valid keywords.
- `STOP` / `START` / `HELP` follow carrier rules. `RECORDS` texts back a secure link.†
- `COMPLAINT` (any time, with an optional note) logs a dust complaint with its time and the site's weather at that time (§6.7).†

### 6.5 Compliance records

- Each entry holds: site, concern, event window, the triggering forecast values and their source time, any receptor rule that applied (§6.7), alerts sent, the reply (keyword, note, time), and the observed outcome (observed / not observed / indeterminate).
- Complaints logged with `COMPLAINT` are entries too, with the weather at the time.
- Records are append-only (corrections are new entries), stored in UTC and shown in site time.
- Compliance records exist only for events that triggered an alert. They are kept permanently, including after cancellation.
- Inputs to decisions *not* to alert are temporary. During the pilot all data is kept; after the pilot, raw weather data is kept for 5 days, and alert accuracy is kept only as daily totals.
- Downloads include a disclaimer that the record does not by itself prove permit compliance.

### 6.6 Weather data

Pull for each site, at least hourly, covering at least 5 days ahead: wind speed, gust and direction; precipitation amount and probability; max/min temperature; relative humidity. Pull the same parameters as current observations and as **observed daily summaries** from the nearest NWS station. The data drives alerts, post-event verification and the map. The forecast and observed values behind each alert are copied into its compliance record, so raw data can be deleted on schedule (§6.5). For the site assessment (§6.7), also pull the site's hourly wind history from NOAA's URMA analysis, to build its wind rose and to replay complaint dates.

### 6.7 Site assessment and site-specific thresholds

Without asking the user anything, the system maps what matters around the site: its dust sources, its neighbors and sensitive receptors, and the wind directions that carry dust toward them. It uses that map to make alerts site-specific. This is the main way InSite differs from existing tools, whose weather triggers are rain-only (see the [research doc](https://claude.ai/artifact/XjNWwudtVxdr4giszQbwX5)).

**What runs automatically after the site is confirmed**

| Layer | What the system finds | Data (cost) | Version |
|---|---|---|---|
| Neighbors | Homes and other occupied buildings within 2 km†, grouped into named clusters ("Maple Ridge homes, 0.4 mi N") | [FEMA USA Structures](https://gis-fema.hub.arcgis.com/pages/usa-structures) footprints with occupancy type (free); [Overture](https://docs.overturemaps.org/) buildings (free) | v1 |
| Sensitive receptors | Schools, hospitals, child care, nursing homes, parks | [Overture Places](https://docs.overturemaps.org/guides/places) (free); archived HIFLD layers (free, no longer updated) | v1 |
| Exposure directions | For each cluster, the range of wind directions that carries dust from the site toward it, and how often that wind blows | Geometry, plus the site's wind history from NOAA [URMA](https://registry.opendata.aws/noaa-rtma/) (free) | v1 |
| Site boundary | The parcel at the address plus adjoining parcels with the same owner; for quarries, the mine ID and commodity | Parcel API, e.g. [Regrid](https://regrid.com/api) (paid per lookup); [MSHA Mines](https://www.msha.gov/mines-data-set) (free) | v2 |
| Dust sources on site | Unpaved haul roads, stockpiles, bare ground, and the exit onto the public road | [NAIP](https://registry.opendata.aws/naip/) 60 cm aerial imagery, refreshed every 2–3 years (free); USGS 3DEP elevation (free) | v2 |
| Stormwater path | Downhill direction, nearest stream, and whether it is an impaired water | USGS 3DEP elevation, NHD streams, EPA impaired-waters data (free) | v2 |

In v1, before the site boundary and on-site sources are mapped, distances and directions are measured from the confirmed site point.

**Review, not input**
1. The user sees the findings on a map, in plain words ("We found 46 homes within 1 km to the north and a school 1.6 km east. Is this right?"), and can confirm, edit or ignore them.
2. Findings the user hasn't reviewed are still used, and records mark them "unconfirmed".†
3. Each correction is saved and used to improve detection.

**How it changes alerts**
- Dust thresholds tighten by one tier when the forecast wind blows toward a receptor cluster: a moderate forecast is treated as high.† The exact adjustment is an open question.
- In v1, thresholds are never loosened when wind blows away from receptors.
- Wind direction only counts when the forecast wind is at least 8 mph†, because direction is unreliable in light winds.
- Alerts name the receptor and, once on-site sources are mapped, where to act: "Dry, gusty south winds Thu 10am–6pm blow toward the Maple Ridge homes, 0.4 mi N. Water the north haul road by 9am. Reply WATERED."
- v2: sites that drain to a nearby stream or an impaired water get stormwater alerts at the moderate tier by default.†

**Complaints and feedback**
- `COMPLAINT` texts are logged with the time and the site's weather at that time (§6.4).
- On the web app, the user can describe past complaints in plain words ("complaints on June 3 and 17 from the houses on Elm"). The system turns that into dates and places, replays the site's weather for those times, and suggests rule changes for the user to accept. (v2)
- After a high-tier dust event toward a receptor, at most one follow-up text asks whether dust left the site. It counts toward the weekly text limit (§4).†
- Later: check nearby public air sensors (e.g., PurpleAir) for downwind spikes. These sensors undercount coarse dust, so treat a spike as supporting evidence only.

**Where AI is used**
- **AI:** reading aerial imagery to draft the on-site sketch; turning the user's description of complaints into dates and places; writing findings and alert wording in plain language.
- **Plain code:** every weather pull, distance, direction and threshold decision, so each alert can be explained and reproduced from its record.

**Keeping it current:** re-run the assessment when new NAIP imagery comes out for the state. In v2, a monthly check of free Sentinel-2 satellite images flags new bare ground or new housing for review.†

**Constraints**
- Don't store parcel owner names; keep land use only.
- Don't run AI on Google Maps imagery. Google's terms forbid image analysis, object detection and AI training on it. Use NAIP, Sentinel-2 or licensed imagery.
- Overture's buildings layer is under a share-alike license (ODbL): fine for internal analysis, but check its terms before exporting derived data.
- A possible later output: a draft dust control plan (receptor table, wind rose, controls) generated from the assessment.

## 7. Non-functional requirements

- **Reliability:** a missed alert is the worst possible failure. The pipeline must be idempotent, retried and alarmed, and stale data (> 3 h†) pages the team.
- **SMS compliance:** a verified toll-free sending number before launch; consent stored with timestamp and wording version.
- **Security and privacy:** phone and email encrypted at rest; signed webhooks; secrets in a managed store.
- **Usability:** mobile-first; WCAG 2.1 AA; US units; English only.

## 8. Technology

One GitHub repository. A Next.js (TypeScript) website on Vercel; a Python back end on Modal that runs one hourly forecast check and the web API; Supabase for the database and logins; Twilio texting from a verified toll-free number. Details are in [TECHNICAL_DESIGN.md](./TECHNICAL_DESIGN.md).

## 9. Rollout†

Internal alpha (founder's test sites) → closed pilot with 3–10 facilities from the founder's consulting network, free in exchange for feedback → public launch with per-site subscriptions.

## 10. Risks and open questions

**Top risks:** false alarms cause users to opt out; missed alerts damage trust; toll-free verification is rejected or slow; the nearest station doesn't represent the site. Mitigations are sensitivity tiers, pipeline alarms, submitting toll-free verification on day one, and on-site calibration later. For the site assessment: building footprints come from 2011–2021 imagery and aerial photos are up to 3 years old, so new homes or moved haul roads can be missed. Mitigations are the user review and change checks (§6.7).

**Open product questions**
1. Final name and domain (`insiteweather.com`)?
2. Final trigger thresholds per concern and tier?
3. Is track-out its own concern in the MVP?
4. Log in with username, email, or both?
5. Should a `NOTNEEDED` reply count as a compliance entry?
6. One site per account for the MVP?
7. How much should wind toward receptors tighten dust thresholds, and what distance counts as a neighbor (1 km or 2 km)?
8. Which parcel data vendor, and is per-lookup pricing affordable at pilot scale?

## 11. Milestones†

| Phase | Outcome | Est. |
|---|---|---|
| 0. Foundations | Repo, CI, Supabase and Modal environments; toll-free verification submitted | 1–2 wks |
| 1. Weather + rules | Events generated and checked against historical data | 3–4 wks |
| 2. Messaging | Alert → reply → record works end to end | 2–3 wks |
| 3. Web app | Onboarding, records, settings | 3–4 wks |
| 4. Pilot | Metrics tracked for 6+ weeks | 6–8 wks |
| 5. Launch | Payments, public sign-up | 2–3 wks |
