-- Core tables the site check depends on (technical design §10, abbreviated).
-- The rest of the core schema (events, messages, compliance entries, ...) follows in later migrations.

create extension if not exists postgis with schema extensions;

create table public.profiles (                         -- one per Supabase auth user
  id uuid primary key references auth.users on delete restrict,
  username text unique,
  phone_e164 text not null unique,
  phone_verified_at timestamptz,
  sms_consent_at timestamptz,
  sms_consent_text_version text,
  sms_consent_ip inet,
  sms_opted_out_at timestamptz,
  created_at timestamptz not null default now()
);

create table public.grid_cells (                       -- cache: latest forecast only, overwritten
  id text primary key,                                 -- e.g. 'LOX/85,105'
  last_modified timestamptz,
  forecast jsonb,
  fetched_at timestamptz
);

create table public.sites (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles,
  name text not null,
  address text,
  location extensions.geography(Point, 4326) not null,
  elevation_m real,
  timezone text not null,
  grid_cell_id text references public.grid_cells,
  station_ids text[],
  operating_days smallint[] not null default '{1,2,3,4,5}',
  operating_hours int4range,
  permit_profile text not null default 'none'
    check (permit_profile in ('epa_cgp', 'ca_cgp', 'ca_igp', 'msgp', 'none')),
  stores_fuel_or_oil boolean not null default false,
  pf_2yr_24h_mm real,
  pf_25yr_24h_mm real,
  pf_source text,
  report_code text unique,
  status text not null default 'active' check (status in ('active', 'paused', 'closed')),
  created_at timestamptz not null default now()
);
create index sites_user_idx on public.sites (user_id);

create table public.site_concerns (
  site_id uuid references public.sites on delete cascade,
  concern text check (concern in ('dust', 'stormwater')),
  sensitivity text not null default 'cautious' check (sensitivity in ('standard', 'cautious')),
  active boolean not null default true,
  primary key (site_id, concern)
);

alter table public.profiles enable row level security;
alter table public.grid_cells enable row level security;
alter table public.sites enable row level security;
alter table public.site_concerns enable row level security;

create policy "own profile" on public.profiles for select to authenticated using (id = auth.uid());
create policy "own sites" on public.sites for select to authenticated using (user_id = auth.uid());
create policy "own site concerns" on public.site_concerns for select to authenticated
  using (exists (select 1 from public.sites s where s.id = site_id and s.user_id = auth.uid()));
