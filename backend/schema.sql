-- OpenSource Radar Supabase / PostgreSQL Schema
-- Apply in the Supabase SQL Editor before enabling SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY.

create table if not exists public.radar_saved (
  owner text not null,
  issue_id text not null,
  issue jsonb not null,
  saved_at timestamptz default now(),
  primary key (owner, issue_id)
);
alter table public.radar_saved enable row level security;
-- No anonymous access. Backend uses service-role key; never expose it client-side.

create table if not exists public.radar_plans (
  owner text not null,
  repo text not null,
  number integer not null,
  plan_data jsonb not null,
  updated_at timestamptz default now(),
  primary key (owner, repo, number)
);
alter table public.radar_plans enable row level security;
-- No anonymous access. Backend uses service-role key; never expose it client-side.
