# InSite Weather: Product Requirements

**Status:** Draft v0.9 · **Updated:** 2026-12-28 · **Technical design:** [TECHNICAL_DESIGN.md](./TECHNICAL_DESIGN.md) · **Roadmap:** [ROADMAP.md](./ROADMAP.md)

† = assumption not in the original brief; needs confirmation.

## 1. Summary

InSite Weather texts industrial site operators **before** weather turns into a pollution problem. A user enters a site address, pollution concerns (dust, stormwater), phone and email. The system watches National Weather Service (NWS) forecasts and texts a recommended action ahead of risky conditions. The user replies `WATERED` or `SWEPT`, which stops further alerts for that event and creates a timestamped compliance record.

Longer term, neighbors can report dust or mud they see (§6.8). The system checks each report against the weather, tells the operator right away when it matches, and tightens that site's alerts. The goal is a product that municipalities can require facilities to use.†

## 2. Problem

- Permits require facilities to prevent weather-driven pollution: dust from dry, gusty conditions; sediment and debris in stormwater during heavy rain.
- Nobody on site watches the forecast with pollution in mind, so the response is reactive: complaints, track-out onto roads, dirty runoff, and DEP/EPA citations.
- Usually one person runs the whole site. They want to be proactive but can't watch the sky all day.
- No simple tool turns a forecast into a site-specific "do this by then" text and records the response.
- Dust complaints come from particular neighbors under particular winds, but forecasts and generic thresholds ignore where the neighbors are.

## 3. Users

**Primary user: the site operator** (e.g., quarry operations manager). Sees permit conditions as a drag on efficiency but badly wants to avoid citations. Has low web skills and texts all day. Knows the site completely.

**Channel user: the environmental consultant or QSP**† who already runs many family-owned sites' permits. Comfortable with software and AI; trusted by owners who are not. InSite should let one consultant cover far more sites (§9).

**Later users (§6.8):** neighbors who file community reports, usually from a phone and often only once; and regulators, who get a read-only view of reports, outcomes and responses for facilities in their area.

Design principles:
- **SMS first.** Every core action works by text alone; the web app is for setup and records.
- **Plain language.** "Dry, gusty winds Thu 10am–6pm", not meteorology.
- **Few alerts.** One event per weather system, no nagging. InSite does the watching: it checks conditions every hour and stays quiet unless there is a real risk. It asks for a routine check only where a rule requires one (§6.2).
- **Forgiving replies.** `watered`, `Watered!` and `WATERED 2 trucks` all work.
- **AI stays behind the counter.**† Customers see texts, a printable monthly record and a phone number. AI helps our staff and consultants do the work; customers opt into more only when they want it (§9).
- **Suggest, then confirm.** Anything inferred (a site boundary, a report draft, a photo check) is a suggestion that records who made it (a rule, staff or AI) and waits for a person to confirm. Plain code makes every alert decision.

## 4. Goals and metrics†

| Metric | Target |
|---|---|
| Sign-ups that finish onboarding | ≥ 80% |
| Action alerts answered before the event | ≥ 60% |
| Observed qualifying conditions that were alerted (recall) | ≥ 90% |
| SMS delivery success | ≥ 99% |
| Forecast pull → alert sent | ≤ 15 min |
| Sites retained at 90 days | ≥ 70% |
| Shadow-mode trials that convert to paid (§9) | ≥ 40% |
| **Guardrails:** monthly STOP rate < 5%; ≤ 3 alert texts per site per week on average (required dust checks, §6.2, are counted separately) | |

## 5. Scope

**MVP (must have)**
1. Web sign-up and log-in, with map confirmation of the site location and phone verification.
2. Scheduled NWS forecast and observation ingestion, plus a check of whether each alerted condition actually occurred (see §6.5 for what is kept).
3. SMS alerts on the 72 h / 24 h cadence, including the weekend rule.
4. Two-way SMS: replies stop alerts for the event and create compliance records.
5. STOP/HELP handling and SMS consent capture.

**Should have:** downloadable records (PDF/CSV) via log-in; adjustable sensitivity (high only vs. moderate + high); email copies of alerts; site operating days†; weather map; permit profile with inspection and sampling reminders (§6.2); required dust checks, only for sites whose rules call for them (§6.2); **site assessment v1** (§6.7): automatic map of neighbors and sensitive receptors, wind directions that carry dust toward them, and dust thresholds that tighten for those winds†.

**Later:** payments and subscriptions; **on-site weather station calibration** (learn how site conditions differ from the area forecast because of terrain, waterbodies and so on, then adjust alerts per site); **site assessment v2** (§6.7): site boundary from parcel records, AI sketch of haul roads and stockpiles from aerial imagery, replay of past problem dates, change checks; **community reports** (§6.8) and a read-only regulator view; multiple sites and recipients; severe stormwater tier and other weather-driven events (§6.2).

**Out of scope:** permit interpretation; recording inspection or sampling results (except required dust checks, §6.2); non-US sites; native apps.

## 6. Requirements

### 6.1 Onboarding

1. Enter address (with autocomplete) → choose concerns → enter mobile number and email, and tick the SMS consent box → **Create account**.
2. Confirm the site on a map; drag the pin if needed. The confirmed point is what gets monitored. The site assessment (§6.7) then starts in the background; reviewing it is optional and never blocks sign-up or monitoring.
3. Enter the 6-digit code texted to the phone.
4. Create a username and password ("used to access your compliance records").
5. Welcome text and email are sent, and monitoring starts. No alerts are sent before the phone is verified.

The whole flow should take under 3 minutes on a phone.†

### 6.2 Concerns and triggers†

Defaults come from air-district dust rules, the EPA and California stormwater permits, and NWS practice ([threshold research](./research/ALERT_THRESHOLDS.md)). A site's own permit and air-district rules win over them. They still need review by an environmental consultant and a backtest (§10).

| Concern | Action / reply | Moderate | High |
|---|---|---|---|
| **Dust** | Water haul roads and stockpiles; at high, also secure tarps and loose material / `WATERED` | Sustained wind ≥ 15 mph or gusts ≥ 20 mph | Sustained wind ≥ 20 mph or gusts ≥ 25 mph |
| **Stormwater** | Sweep site exits, check the tracking pad and BMPs / `SWEPT` | ≥ 0.10 in forecast in 24 h, PoP ≥ 50% | ≥ 0.50 in forecast over 24 h, counted from the first 6-hour NWS period with PoP ≥ 50% (California's "qualifying precipitation event") |

Sensitivity setting: **Standard** alerts on high only; **Cautious** alerts on moderate and high (default†).

**Dust needs dry ground.** Dust alerts are allowed only once the ground has dried after rain:
- A **dry-ground clock** tracks surface moisture at each site. Rain adds to it, up to 0.25 in. Each hour it dries by an amount set by temperature, humidity, wind and sunshine. Nothing dries at or below 32°F.
- **Holds:** no dust alert within 24 h of ≥ 0.10 in of rain in any 24 h, or within 6 h of lighter measurable rain. The clock can make the wait longer, never shorter.
- In dry weather alerts can return 24 h after a soaking rain; in cool, cloudy weather it can take 5–5½ days, or until a thaw.
- Relative humidity is logged but is not a trigger.
- If the alert window is at or below 32°F, the text says "use your cold-weather dust control" instead of "water".

**Track-out** is covered by stormwater alerts. Mud tracks off a site in wet weather; dry-weather track-out is dust, which the dust alert covers.

**Add-ons**
- **First storm:** when a moderate or high stormwater event follows ≥ 30 days without measurable rain, the alert adds "First storm in a while: expect dirtier runoff; check BMPs first."†
- **Permit profile** (should have): EPA CGP, California CGP, California IGP, federal or state MSGP, or none. It adds the matching reminder, e.g. "Pre-storm inspection due by Thu 3 pm" or "0.31 in fell at KOAK; post-storm inspection due within 24 h." Reminders based on station data never claim to satisfy the permit.
- **Required dust checks** (should have): only for sites whose rules require routine dust checks. See below.
- **NWS cross-check:** an active Blowing Dust Advisory, Wind Advisory or High Wind Warning for the site raises an existing dust event to high.†
- **Severe stormwater** (next): forecast 24-hour rain at or above the site's 2-year, 24-hour storm (NOAA precipitation frequency data). The alert warns that sediment basins may overflow and, at sites that store fuel or oil, asks for a containment check.

**Required dust checks**

Off by default. For most sites InSite's hourly watch is enough, and nobody is asked to do a routine check. The feature turns on only when a site's rules require checks, which is asked at setup and confirmed by the user. Each rule is a set of settings: how many checks, when, and how long records are kept.

The first is the Bay Area Air District's [Regulation 6-1-506](https://www.baaqmd.gov/~/media/dotgov/files/rules/archive-2018-regulation-6-rule-1/documents/rg0601-pdf.pdf?la=en) (2018 text; confirm it is current†). It covers sites that handle more than 10 tons of bulk material a year and hold an Air District permit for it. It requires:
- a look at every dust source at least once each workday;
- at least two looks at any source within 1,000 ft of the property line when the wind blows from it toward that line;
- checks when dust is most likely, because of wind or site activity;
- a record of the sources checked, kept for two years.

What InSite does:
- **Decides how many checks the day needs** from the wind forecast, the site boundary and the site's dust sources. Until those are mapped, or if the wind direction is unclear, it asks for two.
- **Picks the time** when dust is most likely, within working hours.
- **Sends one short text per check** on operating days only, naming the sources to look at: "Dust check due by 2pm: wind is toward your east fence. Look at the stockpiles and haul road. Reply CLEAR, or what you did (e.g. WATERED)."† If a dust alert is due at the same time, they go out as one text.
- **Logs the reply** with its time, the sources named and the wind. If there was dust, the operator replies with the action taken, and the log records that action. InSite never asks "was there dust?" and never records `CLEAR` unless the operator sent it.

**A person still has to look.** The rule calls for observing each source, so a forecast does not count as the check, and InSite never says it does. A camera on the main dust sources might be accepted later; that needs the Air District's agreement.†

Other weather-driven events are on the [roadmap](./ROADMAP.md): fire risk to combustible stockpiles, snowmelt, odor, ozone action days and tropical storms.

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
- `WATERED` → dust; `SWEPT` → stormwater; `DONE` → the only open event.
- A valid reply logs the action, stops alerts for that event and sends a confirmation with a record ID.
- If the reply is ambiguous or doesn't match an open event, answer with the open events and valid keywords.
- `CLEAR`, or an action such as `WATERED` → completes an open required dust check (§6.2), only at sites that have them. If a dust alert is also open, an action completes both; `CLEAR` completes only the check.
- `STOP` / `START` / `HELP` follow carrier rules. `RECORDS` texts back a secure link.†
- `REPORT` (any time, with an optional note) logs a community report the operator received by phone or in person. It goes through the same check as reports neighbors file themselves (§6.8).†

### 6.5 Compliance records

- Each entry holds: site, concern, event window, the triggering forecast values and their source time, any receptor rule that applied (§6.7), alerts sent, the reply (keyword, note, time), and the observed outcome (observed / not observed / indeterminate).
- Community reports (§6.8) are entries too, with their check, outcome and any operator response. The facility can't delete them or change their outcome.
- Records are append-only (corrections are new entries), stored in UTC and shown in site time.
- Compliance records exist only for events that triggered an alert. They are kept permanently, including after cancellation.
- **Exception:** required dust checks (§6.2) are logged even on days with no alert, and kept for as long as the rule requires (two years in the Bay Area).
- Inputs to decisions *not* to alert are temporary. During the pilot all data is kept; after the pilot, raw weather data is kept for 5 days, and alert accuracy is kept only as daily totals.
- Downloads include a disclaimer that the record does not by itself prove permit compliance.

### 6.6 Weather data

Pull for each site, at least hourly, covering at least 5 days ahead: wind speed, gust and direction; precipitation amount and probability; temperature and max/min temperature; dewpoint and relative humidity; sky cover; and active NWS advisories. Pull the same parameters as current observations and as **observed daily summaries** from the nearest NWS station. Hourly observed temperature, dewpoint, wind and rain also feed the dry-ground clock (§6.2). Once per site, fetch its 2-year and 25-year, 24-hour rainfall depths from NOAA's precipitation frequency data for the severe tier. The data drives alerts, post-event verification and the map. The forecast and observed values behind each alert are copied into its compliance record, so raw data can be deleted on schedule (§6.5). For the site assessment (§6.7), also pull the site's hourly wind history from NOAA's URMA analysis, to build its wind rose and to replay past problem dates. Community reports (§6.8) also need the current wind from NOAA's real-time analysis (RTMA) and the nearest station.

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
- Dust thresholds tighten by one tier when the forecast wind blows toward a receptor cluster: a moderate forecast is treated as high.† The dry-ground rule still applies. The exact adjustment is an open question.
- In v1, thresholds are never loosened when wind blows away from receptors.
- Wind direction only counts when the forecast wind is at least 8 mph†, because direction is unreliable in light winds.
- Alerts name the receptor and, once on-site sources are mapped, where to act: "Dry, gusty south winds Thu 10am–6pm blow toward the Maple Ridge homes, 0.4 mi N. Water the north haul road by 9am. Reply WATERED."
- v2: sites that drain to a nearby stream or an impaired water get stormwater alerts at the moderate tier by default.†

**Community reports and feedback**
- Reports from neighbors (§6.8), and those the operator logs with `REPORT` (§6.4), feed this section's rules.
- On the web app, the user can describe past problems in plain words ("neighbors on Elm called about dust on June 3 and 17"). The system turns that into dates and places, replays the site's weather for those times, and suggests rule changes for the user to accept. (v2)
- After a high-tier dust event toward a receptor, at most one follow-up text asks whether dust left the site. It counts toward the weekly text limit (§4).†
- Later: check nearby public air sensors (e.g., PurpleAir) for downwind spikes. These sensors undercount coarse dust, so treat a spike as supporting evidence only.

**Where AI is used**
- **AI:** reading aerial imagery to draft the on-site sketch; turning the user's description of past problems into dates and places; checking report photos (§6.8); writing findings and alert wording in plain language.
- **Plain code:** every weather pull, distance, direction and threshold decision, so each alert can be explained and reproduced from its record.

**Keeping it current:** re-run the assessment when new NAIP imagery comes out for the state. In v2, a monthly check of free Sentinel-2 satellite images flags new bare ground or new housing for review.†

**Constraints**
- Don't store parcel owner names; keep land use only.
- Don't run AI on Google Maps imagery. Google's terms forbid image analysis, object detection and AI training on it. Use NAIP, Sentinel-2 or licensed imagery.
- Overture's buildings layer is under a share-alike license (ODbL): fine for internal analysis, but check its terms before exporting derived data.
- A possible later output: a draft dust control plan (receptor table, wind rose, controls) generated from the assessment.

### 6.8 Community reports†

Neighbors can tell InSite when they see dust or mud coming from a site. The system checks each report against the weather and the reporter's position relative to the site. When the report matches, it tells the operator at once and uses it to tune that site's alerts. This is the feature that could let a municipality require InSite: neighbors get a way to be heard, the regulator gets a record, and the facility gets a fair, consistent check.

**Naming.** The product calls these "community reports", and the public button reads "Report dust or mud". Never use "complaint", "confirmed", "legitimate" or "rejected".

**Filing a report**
1. Entry points: a QR code and short link on the site's entrance sign, a text number, and a web form. Where rules already require an entrance sign (e.g., Maricopa County Rule 310 for dust-permit sites of 5 acres or more), the code goes on that sign.
2. The reporter picks what they see: dust in the air, dust settling on property, mud or debris on the road, or muddy water leaving the site. They say whether it's happening now or when it happened, confirm their location on a map, and can add a photo.
3. The reporter's phone number is verified to stop spam. A name is optional.
4. The reporter gets a receipt right away, then the outcome: what the check found, when the operator was told, and any action the operator logged.

**Automatic check (within 5 minutes†)**

| Check | Dust | Mud, debris or runoff |
|---|---|---|
| Path | Wind blew from the site toward the reporter at some point in the previous 60 minutes: direction within ±30° and speed at least 8 mph† | Reporter is downhill or downstream of the site, or on a road leading from the site exit |
| Conditions | Wind strong enough to lift dust; dry ground by the dry-ground clock and holds (§6.2)† | Rain at the site in the prior 24 h, or within operating hours (track-out) |
| Site activity | Operating hours, any open dust alert, and whether `WATERED` was logged | Any open stormwater alert, and whether `SWEPT` was logged |
| Other sources | Other mines, construction sites, unpaved roads or fields upwind of the reporter (§6.7 data) | Other sites that drain or exit toward the reporter |
| Corroboration | Other reports nearby within 60 minutes; AI check of the photo; downwind air sensors; site camera (later) | Other reports; AI check of the photo |

Wind comes from NOAA's real-time analysis (RTMA) and the nearest station. The check is re-run when the later analysis (URMA) arrives about 6 hours afterward, and any changed outcome is logged as a new entry.

**Outcomes:** *matches site conditions*, *partly matches*, *doesn't match*, or *not enough data*. Points per check follow a published scoring method. "Doesn't match" is not a judgment on the reporter: the dust or mud may have come from somewhere else.

**What happens next**
- **Matches and still happening:** the operator gets a text at once: "A neighbor 0.4 mi N reported dust at 2:15 pm. Winds are S 18 mph now. Water the north haul road. Reply WATERED." This responds to something observed, so it doesn't count toward the weekly alert limit (§4).†
- **Every report** and its check go into the compliance record (§6.5). The operator can add a response note but can't delete a report or change its outcome.

**How reports change alerts**
- A matched report tightens the dust rule for that wind direction (§6.7) for 60 days.† It can also move alerts earlier in the day or name the on-site area to treat.
- Two or more matched reports from the same direction within 12 months make the change permanent.†
- The operator is told what changed and why, and the regulator view shows it.
- Reports that don't match never change rules. A cluster of them is flagged for review, since it may point to a missed source or a wrong site assessment.

**Regulator view:** read-only access for an agency to all reports, outcomes, response times and rule changes for facilities in its area, with export.

**Trust and privacy rules**
- The method is published and applied the same way at every site.
- The facility sees only the reporter's distance and direction ("0.4 mi N"), never their name, phone number or exact address.
- Reports, checks and notes are append-only with an audit log. InSite staff can't edit outcomes either.
- Every reporter page also shows the official complaint channel (e.g., the county air-quality line). InSite adds to it rather than replacing it, unless an agency chooses to receive reports directly.
- Data held for a municipality may be subject to public records requests.
- Abuse limits: a per-phone rate limit, merging of duplicate reports, and a cap on how much one person's reports can change a rule.

## 7. Non-functional requirements

- **Reliability:** a missed alert is the worst possible failure. The pipeline must be idempotent, retried and alarmed, and stale data (> 3 h†) pages the team.
- **SMS compliance:** a verified toll-free sending number before launch; consent stored with timestamp and wording version.
- **Security and privacy:** phone and email encrypted at rest; signed webhooks; secrets in a managed store. Community reporters' identities and exact locations are never shown to facilities (§6.8).
- **Usability:** mobile-first; WCAG 2.1 AA; US units; English only.

## 8. Technology

One GitHub repository. A Next.js (TypeScript) website on Vercel; a Python back end on Modal that runs one hourly forecast check and the web API; Supabase for the database and logins; Twilio texting from a verified toll-free number. Details are in [TECHNICAL_DESIGN.md](./TECHNICAL_DESIGN.md).

## 9. Positioning and rollout†

Many sites are small, family-owned and wary of new technology, especially anything sold as AI. So InSite sells an outcome, not AI: **fewer fines, passed inspections, fewer neighbor complaints**. In sales and in the product it is "weather alerts and automatic records".

**How we reach them**
- **Through people they trust.** Their environmental consultant or QSP first; trade associations, insurers and water-truck dealers to test. Consultants can offer InSite under their own name.
- **At moments of pain.** After a violation notice or a neighbor complaint, at permit renewal, after a failed inspection, before the first storm of the season.
- **Effortless to use.** Text only, no app or password; a monthly PDF for the binder; a phone number for anyone who won't text; setup done for them by phone; flat, month-to-month pricing.
- **Shadow mode.** A free 30-day trial that sends nothing, then shows the alerts the site would have received and the records it would have had on the days that mattered.
- **Large multi-site operators second,** directly, with a portfolio view and an API.

**AI levels per site** (the customer chooses; the default is 0):

| Level | What the customer gets | AI's part |
|---|---|---|
| 0 | Alerts and records | Internal only: site check, setup, drafting for staff |
| 1 | Reports drafted for them, signed by a person | Drafts |
| 2 | Photo replies, automatic logging from water trucks and sprinklers, on-site sensors | Checks evidence and flags problems |
| 3 | Their own tools and agents connect through our API | Automation the customer sets up |

**Stages**

| Stage | Who | What they see |
|---|---|---|
| 1. Pilot | A few family-owned Bay Area sites (to be chosen†), free for feedback | Texts and a monthly PDF (level 0) |
| 2. Consultant channel | Consultants and their clients | Consultant dashboard, signed reports (level 1) |
| 3. Opt-in automation | Willing sites and large operators | Photo replies, auto-logging, sensors (level 2) |
| 4. Platform | National operators, municipalities, regulators | Portfolio view, API, community reports and regulator view (level 3, §6.8) |

Each stage is built so the next one is a setting, not a rebuild: suggestions with confirmation, one evidence format for every channel (text, photo, call, equipment, sensor), a full record of each alert's outcome, sites owned by organizations with a consultant role, and every write through the documented API ([TECHNICAL_DESIGN.md](./TECHNICAL_DESIGN.md)).

## 10. Risks and open questions

**Top risks:** false alarms cause users to opt out; missed alerts damage trust; toll-free verification is rejected or slow; the nearest station doesn't represent the site. Mitigations are sensitivity tiers, pipeline alarms, submitting toll-free verification on day one, and on-site calibration later. For the site assessment: building footprints come from 2011–2021 imagery and aerial photos are up to 3 years old, so new homes or moved haul roads can be missed. Mitigations are the user review and change checks (§6.7).

**Community reports (§6.8):** a "matches" outcome could be used as evidence of a nuisance, so facilities may resist the feature until a municipality requires it; the wording and method need legal review. Other risks are coordinated or repeated false reports, and gridded wind data that misses local terrain effects.

**Competitors:** Envirosuite (EVS Omnis, which absorbed Odotech's OdoWatch), Scentroid (SIMS3 and the OdorMap app) and Olfasense (Ortelium) already check community reports against wind data. They target larger odour sources such as landfills, wastewater plants and mines, and usually rely on on-site sensors.

**Patents to review with an attorney:**
- Trimble, US 10,429,547: radar rainfall total at a site triggers an inspector alert.
- Rain Event LLC, application US 2022/0251817: a qualifying rain event generates action items and collects compliance activity.
- SunCoke, US 11,508,230 and US 12,190,701: on-site chemical and wind sensors predict an event, such as a community complaint, and generate a remedial action.
- Odotech (now Envirosuite), application WO 2014/138901 (CA 2,941,914): storing an odour observation with its location and the weather at the time. Current status not confirmed.

**Open product questions**
1. Final name and domain (`insiteweather.com`)?
2. Which §6.2 defaults should change after consultant review and a backtest against 2–3 years of data from the stations nearest the Bay Area pilot sites (target: ≤ 4 alerts a month per site)? The dry-ground clock's holds, 0.25 in cap and drying rate need the same check.
3. Should severe stormwater be a third tier or a line added to a high alert?
4. Log in with username, email, or both?
5. Should a `NOTNEEDED` reply count as a compliance entry?
6. One site per account for the MVP?
7. How much should wind toward receptors tighten dust thresholds, and what distance counts as a neighbor (1 km or 2 km)?
8. Which parcel data vendor, and is per-lookup pricing affordable at pilot scale?
9. When a municipality requires InSite, who is the customer (facility or municipality), and who owns the community report data?
10. Should matched reports be forwarded to the agency automatically, or only shown in the regulator view?
11. How far from a site can someone file a report (e.g., 3 km)?
12. Will consultants recommend or resell InSite, and on what terms (referral, white label, wholesale)? Test with 5 consultant interviews before building the consultant dashboard.
13. Does shadow mode convince skeptical owners? Test with 10 operator interviews and the first trials.
14. Keeping each alert's outcome (what was done, how it was confirmed, what followed) is needed to tune alerts later. Confirm it fits the retention rule as part of the alert's compliance record.
15. Is a required dust check log complete if it shows the sources checked and any action taken, but not whether dust was seen? The Bay Area rule asks for the sources and operations monitored. An action reply may still imply there was dust. Needs legal review before any operator turns checks on.

## 11. Milestones†

| Phase | Outcome | Est. |
|---|---|---|
| 0. Foundations | Repo, CI, Supabase and Modal environments; toll-free verification submitted | 1–2 wks |
| 1. Weather + rules | Events generated and checked against historical data | 3–4 wks |
| 2. Messaging | Alert → reply → record works end to end | 2–3 wks |
| 3. Web app | Onboarding, records, settings | 3–4 wks |
| 4. Pilot | Metrics tracked for 6+ weeks | 6–8 wks |
| 5. Launch | Payments, public sign-up | 2–3 wks |
