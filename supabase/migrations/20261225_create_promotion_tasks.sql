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
