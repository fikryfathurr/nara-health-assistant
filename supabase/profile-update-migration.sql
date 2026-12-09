-- Run this in Supabase SQL Editor if profile updates fail because profile
-- columns or the username index are missing. Safe to run more than once.
begin;

alter table public.profiles
  add column if not exists username text,
  add column if not exists phone_number text,
  add column if not exists age integer,
  add column if not exists city text;

update public.profiles
set username =
  coalesce(
    nullif(
      left(
        trim(both '_' from regexp_replace(lower(split_part(email, '@', 1)), '[^a-z0-9_]+', '_', 'g')),
        13
      ),
      ''
    ),
    'user'
  )
  || '_' || substr(replace(id::text, '-', ''), 1, 16)
where username is null or btrim(username) = '';

alter table public.profiles
  alter column username set not null;

create unique index if not exists profiles_username_lower_idx
  on public.profiles (lower(username));

grant select, insert, update, delete on public.profiles to service_role;

commit;
