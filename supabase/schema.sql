-- Skema Database PostgreSQL (Supabase) untuk Aplikasi NARA
create table if not exists public.profiles (
  id uuid primary key default gen_random_uuid(),
  full_name text not null,
  nickname text not null,
  username text not null,
  email text unique not null,
  role_category text not null default 'Software Engineer',
  phone_number text,
  age integer,
  city text,
  avatar_path text,
  email_verified_at timestamptz,
  email_change_verified_at timestamptz,
  pending_email text,
  account_deletion_requested_at timestamptz,
  account_deletion_scheduled_for timestamptz,
  created_at timestamptz not null default now()
);

alter table public.profiles
  add column if not exists phone_number text,
  add column if not exists age integer,
  add column if not exists city text,
  add column if not exists username text,
  add column if not exists avatar_path text,
  add column if not exists email_verified_at timestamptz,
  add column if not exists email_change_verified_at timestamptz,
  add column if not exists pending_email text,
  add column if not exists account_deletion_requested_at timestamptz,
  add column if not exists account_deletion_scheduled_for timestamptz;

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

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'profile-avatars',
  'profile-avatars',
  false,
  5242880,
  array['image/jpeg', 'image/png', 'image/webp']
)
on conflict (id) do update
set public = false,
    file_size_limit = excluded.file_size_limit,
    allowed_mime_types = excluded.allowed_mime_types;

do $$
begin
  if not exists (
    select 1
    from pg_constraint
    where conname = 'profiles_auth_user_fkey'
      and conrelid = 'public.profiles'::regclass
  ) then
    alter table public.profiles
      add constraint profiles_auth_user_fkey
      foreign key (id) references auth.users(id) on delete cascade not valid;
  end if;
end
$$;

create table if not exists public.daily_checkins (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  checkin_date date not null,
  sleep_hours numeric(3,1) not null,
  focus_hours numeric(3,1) not null,
  micro_breaks int not null default 0,
  task_load int not null check (task_load between 1 and 5),
  note_text text default '',
  irt_theta numeric(6,3) not null default 0,
  irt_se numeric(6,3) not null default 0.85,
  burnout_score int not null check (burnout_score between 0 and 100),
  depression_score int not null check (depression_score between 0 and 100),
  cognitive_score int not null check (cognitive_score between 0 and 100),
  created_at timestamptz not null default now(),
  unique (user_id, checkin_date) -- Menjamin Check-In hanya 1x per hari
);

create table if not exists public.chat_messages (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.profiles(id) on delete cascade,
  sender text not null check (sender in ('user', 'nara')),
  content text not null,
  updated_burnout int,
  updated_depression int,
  created_at timestamptz not null default now()
);

alter table public.profiles enable row level security;
alter table public.daily_checkins enable row level security;
alter table public.chat_messages enable row level security;

grant usage on schema public to service_role;
grant select, insert, update, delete on public.profiles to service_role;
grant select, insert, update, delete on public.daily_checkins to service_role;
grant select, insert, update, delete on public.chat_messages to service_role;
