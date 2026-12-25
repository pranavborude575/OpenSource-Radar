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

-- V4 backwards-compatible user accounts and hashed single-use auth tokens.
create table if not exists public.radar_users (
  id text primary key,
  storage_owner text not null unique,
  email text not null,
  full_name text not null default '',
  password_hash text,
  email_verified boolean not null default false,
  google_sub text unique,
  picture text,
  created_at timestamptz default now(),
  updated_at timestamptz default now()
);
alter table public.radar_users enable row level security;
create unique index if not exists idx_radar_users_email_lower
  on public.radar_users (lower(email))
  where email <> '';

create table if not exists public.radar_auth_tokens (
  token_hash text primary key,
  user_id text not null,
  token_type text not null,
  expires_at double precision not null,
  used_at double precision,
  created_at timestamptz default now()
);
alter table public.radar_auth_tokens enable row level security;
create index if not exists idx_radar_auth_tokens_user_type
  on public.radar_auth_tokens (user_id, token_type);
revoke all on table public.radar_auth_tokens from public, anon, authenticated;
grant all on table public.radar_auth_tokens to service_role;

-- V5 persistent server-side sessions (hashed SIDs, encrypted optional GitHub tokens).
create table if not exists public.radar_sessions (
  sid_hash text primary key,
  user_id text not null,
  storage_owner text not null,
  provider text not null,
  github_connected boolean not null default false,
  github_data jsonb,
  github_token_enc text,
  expires_at double precision not null,
  revoked_at double precision,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
alter table public.radar_sessions enable row level security;
create index if not exists idx_radar_sessions_user_id
  on public.radar_sessions (user_id);
create index if not exists idx_radar_sessions_expires_at
  on public.radar_sessions (expires_at);
revoke all on table public.radar_sessions from public, anon, authenticated;
grant all on table public.radar_sessions to service_role;
