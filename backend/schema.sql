-- OpenSource Radar Supabase / PostgreSQL Schema
-- Backwards-compatible v1 + v2 schema. Apply in the Supabase SQL Editor before enabling
-- SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY.
-- Pipeline stages (`stage`, `stage_updated_at`) and checklist evidence (`readiness_evidence`,
-- `test_plan`, `risk_notes`, `draft_patch`) live inside the JSONB columns so existing tables
-- require zero breaking column migrations.

create table if not exists public.radar_saved (
  owner text not null,
  issue_id text not null,
  issue jsonb not null,
  saved_at timestamptz default now(),
  primary key (owner, issue_id)
);
alter table public.radar_saved enable row level security;
create index if not exists idx_radar_saved_owner_saved_at
  on public.radar_saved (owner, saved_at desc);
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
create index if not exists idx_radar_plans_owner_updated_at
  on public.radar_plans (owner, updated_at desc);
-- No anonymous access. Backend uses service-role key; never expose it client-side.
