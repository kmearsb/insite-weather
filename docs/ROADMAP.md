# InSite Weather: Roadmap

See [PRD.md](./PRD.md) for requirements and [TECHNICAL_DESIGN.md](./TECHNICAL_DESIGN.md) for the build design. Durations are estimates for a small team and will change as the open questions in PRD §10 are resolved.

## Market stages†

The build phases below serve four market stages ([PRD §9](./PRD.md)). Customers see as little AI as they choose; the foundations for more are built in from the start.

| Stage | Build phases | Customers | AI level |
|---|---|---|---|
| 1. Pilot | 0–4 | A few family-owned Bay Area sites (to be chosen†) | 0: internal only |
| 2. Consultant channel | Next | Consultants and their clients | 1: drafts signed by a person |
| 3. Opt-in automation | Next | Willing sites, large operators | 2: photo checks, auto-logging, sensors |
| 4. Platform | Later | National operators, municipalities, regulators | 3: API and agents |

## Phase 0: Foundations (1–2 weeks)

- [ ] Repo scaffold: `apps/web` (pnpm, TypeScript), `backend` (uv, ruff, mypy, pytest), `supabase` (CLI migrations); CI on GitHub Actions
- [ ] Supabase dev and prod projects (database + Auth + PostGIS), with row-level security on from the first migration
- [ ] Modal dev and prod environments, with secrets
- [ ] Vercel project for `apps/web`
- [ ] Buy the Twilio toll-free number and **submit toll-free verification on day one** (texts can't be sent until it's approved; Twilio reviews within about 3 business days)
- [ ] Record the architecture decisions (Supabase, Modal, hourly check, PostGIS, open map data) as ADRs

## Phase 1: Weather data and rules engine (3–4 weeks)

- [ ] `insite/weather`: NWS client (point lookup, conditional gridpoint fetch with dewpoint and sky cover, station readings, active advisories), unit conversion, interval-to-hourly expansion
- [ ] Confirm how far back NWS station readings go and whether pilot stations report hourly rain
- [ ] `insite/core`: rules v2 (dust tiers, stormwater 6-hour QPE blocks), dry-ground clock and rain holds, window merging, event reconciliation
- [ ] `hourly_check` and `check_grid_cell` on Modal (evaluate and record events, no sending yet)
- [ ] Post-event verification (observed / not observed / indeterminate)
- [ ] Outcome record for every alert: what was done, when, how it was confirmed, and what followed (complaints, inspections), kept with the alert's compliance record
- [ ] Backtesting CLI against NOAA historical data for pilot locations: alerts per month (target ≤ 4 per site), and the clock compared with the old 48-hour gate
- [ ] Consultant review of the threshold defaults; confirm each pilot site's permit type and which Bay Area Air District dust rules apply (Regulation 6-1, trackout Rule 6-6)

## Phase 2: Messaging (2–3 weeks)

- [ ] `insite/messaging`: Twilio and Resend adapters, templates with context lines (loose material, cold-weather dust control, first storm, receptor names), segment-length tests
- [ ] Permit profile reminders (EPA CGP, California CGP and IGP)
- [ ] Alert planning and exactly-once sending inside the hourly check, with delivery receipts
- [ ] Inbound SMS webhook: keyword parsing, event matching, confirmations
- [ ] One evidence format for every way an action is confirmed (text now; photo, call, equipment and sensor later)
- [ ] Phone-call fallback for operators who won't text†
- [ ] STOP / START / HELP handling and consent records
- [ ] Email fallback and transactional email
- [ ] `daily_maintenance`: accuracy roll-up, purge, nightly compliance export
- [ ] External heartbeat monitor and `system_health` checks

## Phase 3: Web app (3–4 weeks)

- [ ] Onboarding: address, concerns, contact details and consent, map confirmation, phone verification, password
- [ ] Dashboard with 5-day risk outlook
- [ ] Records page with PDF and CSV export; monthly PDF sent by email, ready to print for the binder
- [ ] Settings: concerns, sensitivity, operating days and hours, permit profile, pause alerts, AI level (default 0)
- [ ] Organizations own sites; a consultant role can manage several client organizations
- [ ] Suggest-then-confirm records (who suggested: rule, staff or AI; who confirmed), starting with the site boundary
- [ ] Shadow mode: run a site for 30 days without sending, then show what it would have received†
- [ ] Weather map overlays
- [ ] Site assessment v1: FEMA and Overture building data, receptor clusters, exposure directions, URMA wind rose, Site page review, receptor-aware dust rule
- [ ] Modal web API: onboarding, outlook, records, settings, assessment; documented, so agent access later is a thin layer
- [ ] Internal admin view

## Phase 4: Pilot (6–8 weeks)

- [ ] Interview 10 operators and 5 consultants: will consultants recommend or resell it, and does shadow mode convince owners?†
- [ ] Onboard 3–10 facilities, including family-owned sites, starting with shadow-mode trials
- [ ] Track PRD §4 metrics weekly
- [ ] Tune thresholds, the dry-ground clock and message copy

## Phase 5: Launch (2–3 weeks)

- [ ] Stripe subscriptions and trials
- [ ] Public sign-up, help center, terms, privacy policy, SMS terms
- [ ] Launch checklist

## Next

- **Consultant channel (stage 2):** consultant dashboard across client sites, white-label option†, AI-drafted reports a consultant signs (level 1)
- **Opt-in automation (stage 3):** photo replies checked by a vision model with a person deciding unclear cases; automatic logging from water-truck telematics and sprinkler controllers; on-site dust sensors and rain gauge (level 2)
- **Community reports and regulator view** (PRD §6.8): reporter line and public pages, automatic check, rule overrides, read-only agency access; piloted with one municipality
- **Severe stormwater tier:** forecast rain at or above the site's 2-year, 24-hour storm; sediment basin and containment warnings
- **Fire risk to combustible stockpiles:** NWS Red Flag Warnings for recycling, compost, landfill and quarry sites
- **Site assessment v2** (PRD §6.7): site boundary from parcel data, AI sketch of on-site dust sources from aerial imagery, stormwater path, past-problems replay, satellite change checks

## Later

- **On-site weather station calibration:** ingest data from an installed on-site station, compare it with area forecasts and nearest-station observations over time, learn site-specific biases (terrain, waterbodies, etc.), and apply them to produce a site-adjusted forecast that reduces both missed events and false alarms. Statistical modeling likely runs as Python on Modal.
- Multiple sites per account; multiple alert recipients per site
- **Platform (stage 4):** portfolio view for multi-site operators; agent access to the API (MCP) for customers' own tools (level 3)
- More weather-driven events ([threshold research](./research/ALERT_THRESHOLDS.md) §4): snowmelt runoff, odor, ozone action days, tropical storms, spray drift
- Secondary forecast sources (e.g., HRRR, GFS, ECMWF)
