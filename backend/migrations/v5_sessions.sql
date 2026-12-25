-- OpenSource Radar V5 Additive Idempotent Migration: Server-Side Persistent Sessions
-- Safe to run on an existing live Supabase PostgreSQL database.
-- Leaves public.radar_saved, public.radar_plans, public.radar_users, and public.radar_auth_tokens untouched.
-- Note: Supabase Authentication > Users stays empty by design because Radar authenticates via
-- custom Google OIDC + Argon2id accounts stored in public.radar_users.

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

-- Strict least privilege: backend connects with service_role only; zero anon/authenticated grants.
revoke all on table public.radar_sessions from public, anon, authenticated;
grant all on table public.radar_sessions to service_role;
