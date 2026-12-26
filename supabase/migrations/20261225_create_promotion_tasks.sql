-- Durable task queue for Irina Promotion Agent.
-- Run in Supabase SQL Editor. Keep service-role credentials only in GitHub Secrets.
create table if not exists public.promotion_tasks (
    task_id text primary key,
    platform text not null check (platform in ('Instagram', 'VK', 'Telegram', 'MAX')),
    post_url text not null,
    status text not null check (status in ('pending_approval', 'approved', 'completed', 'rejected', 'failed')),
    payload jsonb not null,
    updated_at timestamptz not null default now()
);

create index if not exists promotion_tasks_status_updated_idx
    on public.promotion_tasks (status, updated_at desc);
create index if not exists promotion_tasks_platform_status_idx
    on public.promotion_tasks (platform, status);

alter table public.promotion_tasks enable row level security;

-- No anon/authenticated policies are intentionally created.
-- GitHub Actions accesses this table only through the service-role key.

-- Supabase SQL Editor creates tables without grants for service_role in some projects.
-- The GitHub Actions queue uses only the service-role key; anon/authenticated get nothing.
grant usage on schema public to service_role;
grant select, insert, update, delete on table public.promotion_tasks to service_role;
