-- Site boundary (docs/SITE_CHECK_DESIGN.md §4.0, §7).
-- Suggested from tax parcels, confirmed by the user. The site check maps nothing until it is confirmed.

alter table public.sites
  add column boundary extensions.geography(MultiPolygon, 4326),
  add column boundary_source text check (boundary_source in ('parcels', 'drawn')),
  add column boundary_parcel_ids text[],                  -- parcel ids from the parcel source, when from parcels
  add column boundary_confirmed_at timestamptz,
  add column boundary_confirmed_by uuid references public.profiles,
  add constraint sites_boundary_confirmed check (
    boundary is null or (boundary_source is not null and boundary_confirmed_at is not null)
  );

-- Each run keeps the boundary it measured from, so its distances can be reproduced after the
-- site's boundary changes. Null means the run measured from the pin.
alter table public.assessment_runs
  add column boundary extensions.geography(MultiPolygon, 4326);
