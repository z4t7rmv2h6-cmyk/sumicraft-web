-- Run in a dedicated Supabase project. No user data is committed to Git.
begin;
create table if not exists public.oshi_saves (
  user_id uuid primary key references auth.users(id) on delete cascade,
  revision bigint not null check (revision > 0),
  payload jsonb not null check (jsonb_typeof(payload) = 'object' and octet_length(payload::text) <= 8000000),
  updated_at timestamptz not null default now()
);
alter table public.oshi_saves enable row level security;
alter table public.oshi_saves force row level security;
revoke all on public.oshi_saves from public, anon, authenticated;
grant select, insert, update on public.oshi_saves to authenticated;
create policy "own save read" on public.oshi_saves for select to authenticated using ((select auth.uid()) = user_id);
create policy "own save insert" on public.oshi_saves for insert to authenticated with check ((select auth.uid()) = user_id);
create policy "own save update" on public.oshi_saves for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
commit;
-- Create the owner's account in Auth, disable public signup, and set only
-- OSHI_SUPABASE_URL and OSHI_SUPABASE_PUBLISHABLE_KEY in Render.
-- Never use a service-role or secret key in the browser.
