-- Site check (neighborhood mapping): docs/SITE_CHECK_DESIGN.md §7.

create table public.assessment_runs (
  id uuid primary key default gen_random_uuid(),
  site_id uuid not null references public.sites on delete cascade,
  reason text not null,                                -- onboarding|pin_moved|rerun|...
  status text not null check (status in ('running', 'done', 'partial', 'failed')),
  params_version int not null,
  params jsonb not null,
  data_versions jsonb not null default '{}',
  wind_rose jsonb,
  exit_roads jsonb,
  summary text,
  stats jsonb,
  warnings text[] not null default '{}',
  started_at timestamptz not null default now(),
  finished_at timestamptz
);
create index assessment_runs_site_idx on public.assessment_runs (site_id, finished_at desc);

create table public.receptor_clusters (
  id uuid primary key default gen_random_uuid(),
  run_id uuid not null references public.assessment_runs on delete cascade,
  site_id uuid not null references public.sites on delete cascade,
  finding_key text not null,                           -- stable key from the run (insite.core.sitecheck)
  kind text not null check (kind in ('homes', 'workplaces', 'school', 'child_care', 'hospital',
                                     'care_home', 'park', 'possibly_on_site')),
  name text not null,
  status text not null default 'unconfirmed' check (status in ('unconfirmed', 'confirmed', 'removed')),
  user_added boolean not null default false,
  building_count int not null default 0,
  home_count int not null default 0,
  area extensions.geography(Polygon, 4326) not null,
  centroid extensions.geography(Point, 4326) not null,
  distance_m real not null,
  bearing_deg real not null check (bearing_deg >= 0 and bearing_deg < 360),
  compass text not null,
  sector_min_deg real not null check (sector_min_deg >= 0 and sector_min_deg <= 360),
  sector_max_deg real not null check (sector_max_deg >= 0 and sector_max_deg <= 360),
  exposure_share real check (exposure_share between 0 and 1),
  dust_share real check (dust_share between 0 and 1),
  source text not null,
  unique (run_id, finding_key)
);
create index receptor_clusters_run_idx on public.receptor_clusters (run_id);
create index receptor_clusters_site_idx on public.receptor_clusters (site_id);
create index receptor_clusters_area_idx on public.receptor_clusters using gist (area);

create table public.assessment_corrections (           -- append-only
  id uuid primary key default gen_random_uuid(),
  site_id uuid not null references public.sites on delete cascade,
  target_id uuid,                                      -- receptor_clusters.id it was made against
  action text not null check (action in ('confirm', 'rename', 'remove', 'add', 'on_site')),
  value jsonb not null default '{}',                   -- includes the target outline snapshot (GeoJSON)
  user_id uuid references public.profiles,
  created_at timestamptz not null default now()
);
create index assessment_corrections_site_idx on public.assessment_corrections (site_id, created_at);

create function public.forbid_change() returns trigger language plpgsql as $$
begin
  raise exception '% is append-only', tg_table_name;
end $$;
create trigger assessment_corrections_append_only
  before update or delete on public.assessment_corrections
  for each row execute function public.forbid_change();

-- What the hourly check reads: the current run's findings that can receive dust, with corrections
-- made since that run applied. Corrections made before the run were applied by the run itself.
create view public.exposure_sectors with (security_invoker = true) as
with current_run as (
  select distinct on (site_id) id, site_id, started_at
  from public.assessment_runs
  where status in ('done', 'partial')
  order by site_id, finished_at desc nulls last
),
later as (
  select c.* from public.assessment_corrections c
  join current_run r on r.site_id = c.site_id
  where c.created_at > r.started_at
)
select k.site_id, k.id as finding_id, coalesce(rn.name, k.name) as name, k.kind, k.distance_m, k.compass,
       k.sector_min_deg, k.sector_max_deg,
       case when k.status = 'confirmed' or rn.name is not null
                 or exists (select 1 from later l where l.target_id = k.id and l.action = 'confirm')
            then 'confirmed' else 'unconfirmed' end as status
from public.receptor_clusters k
join current_run r on r.id = k.run_id
left join lateral (
  select l.value ->> 'name' as name from later l
  where l.target_id = k.id and l.action = 'rename' order by l.created_at desc limit 1
) rn on true
where k.kind <> 'possibly_on_site'
  and k.status <> 'removed'
  and not exists (select 1 from later l where l.target_id = k.id and l.action in ('remove', 'on_site'))
union all
select a.site_id, a.id, a.value ->> 'name', a.value ->> 'kind', (a.value ->> 'distance_m')::real,
       a.value ->> 'compass', (a.value ->> 'sector_min_deg')::real, (a.value ->> 'sector_max_deg')::real,
       'confirmed'
from later a
where a.action = 'add';

alter table public.assessment_runs enable row level security;
alter table public.receptor_clusters enable row level security;
alter table public.assessment_corrections enable row level security;

create policy "own assessment runs" on public.assessment_runs for select to authenticated
  using (exists (select 1 from public.sites s where s.id = site_id and s.user_id = auth.uid()));
create policy "own findings" on public.receptor_clusters for select to authenticated
  using (exists (select 1 from public.sites s where s.id = site_id and s.user_id = auth.uid()));
create policy "own corrections" on public.assessment_corrections for select to authenticated
  using (exists (select 1 from public.sites s where s.id = site_id and s.user_id = auth.uid()));
