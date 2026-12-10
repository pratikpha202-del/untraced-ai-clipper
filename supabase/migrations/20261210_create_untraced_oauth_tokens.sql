-- Run once in the Supabase SQL Editor for UNTRACED.
-- The app uses its server-side service-role key; do not create client policies.
create table if not exists public.untraced_oauth_tokens (
    user_hash text not null check (user_hash ~ '^[a-f0-9]{64}$'),
    provider text not null check (provider in ('google_drive')),
    ciphertext text not null,
    updated_at timestamptz not null default now(),
    primary key (user_hash, provider)
);

alter table public.untraced_oauth_tokens enable row level security;
revoke all on table public.untraced_oauth_tokens from anon, authenticated;
grant all on table public.untraced_oauth_tokens to service_role;

-- No anon/authenticated policies are intentionally defined.
-- Only the server-side service-role key can access this table.
