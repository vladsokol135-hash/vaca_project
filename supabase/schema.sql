-- Схема базы. Скрипт можно запускать повторно.

create table if not exists public.vacancies (
  id bigint generated always as identity primary key,
  source text not null,
  external_id text not null,
  url text not null,
  title text not null,
  company text,
  area text,
  salary_from integer,
  salary_to integer,
  currency text,
  salary_gross boolean,
  experience text,
  work_formats text[] not null default '{}',
  key_skills text[] not null default '{}',
  description text,
  responsibilities text[] not null default '{}',
  requirements text[] not null default '{}',
  nice_to_have text[] not null default '{}',
  conditions text[] not null default '{}',
  tech_stack text[] not null default '{}',
  queries text[] not null default '{}',
  status text not null default 'found' check (status in ('found', 'fetched', 'parsed', 'gone', 'skipped')),
  text_hash text,
  llm_attempts integer not null default 0,
  published_at timestamptz,
  found_at timestamptz not null default now(),
  fetched_at timestamptz,
  parsed_at timestamptz,
  unique (source, external_id)
);
create index if not exists vacancies_queries on public.vacancies using gin (queries);
create index if not exists vacancies_status on public.vacancies (status, published_at desc);
create index if not exists vacancies_hash on public.vacancies (text_hash);

-- Telegram-каналы, общие для всех пользователей. Курсор last_post_id двигает сборщик.
create table if not exists public.channels (
  id bigint generated always as identity primary key,
  name text not null unique check (name ~ '^[a-z][a-z0-9_]{3,31}$'),
  enabled boolean not null default true,
  first_days integer not null default 14 check (first_days between 1 and 90),
  last_post_id bigint not null default 0,
  last_post_at timestamptz,
  checked_at timestamptz,
  error text,
  created_at timestamptz not null default now()
);

create table if not exists public.resumes (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  name text not null check (length(name) between 1 and 100),
  data jsonb not null default '{}' check (length(data::text) <= 60000),
  created_at timestamptz not null default now()
);
create index if not exists resumes_user on public.resumes (user_id);

create table if not exists public.profiles (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  name text not null check (length(name) between 1 and 100),
  queries text[] not null default '{}' check (cardinality(queries) <= 10),
  resume_id uuid references public.resumes (id) on delete set null,
  letter_prompt text not null default '' check (length(letter_prompt) <= 10000),
  created_at timestamptz not null default now()
);
create index if not exists profiles_user on public.profiles (user_id);

create table if not exists public.marks (
  profile_id uuid not null references public.profiles (id) on delete cascade,
  vacancy_id bigint not null references public.vacancies (id) on delete cascade,
  status text not null default 'new'
    check (status in ('new', 'fit', 'no', 'applied', 'interview', 'offer', 'refused')),
  letter text not null default '',
  updated_at timestamptz not null default now(),
  primary key (profile_id, vacancy_id)
);

create table if not exists public.runs (
  id bigint generated always as identity primary key,
  finished_at timestamptz not null default now(),
  stats jsonb not null
);

alter table public.vacancies enable row level security;
alter table public.channels enable row level security;
alter table public.resumes enable row level security;
alter table public.profiles enable row level security;
alter table public.marks enable row level security;
alter table public.runs enable row level security;

-- Без входа недоступно ничего. Вошедший читает разобранные вакансии и ведёт только своё.
revoke all on public.vacancies, public.channels, public.resumes, public.profiles, public.marks, public.runs from anon, authenticated;
grant select on public.vacancies, public.channels, public.runs to authenticated;
grant insert (name, first_days), update (enabled), delete on public.channels to authenticated;
grant select, insert, update, delete on public.resumes, public.profiles, public.marks to authenticated;
grant all on public.vacancies, public.channels, public.resumes, public.profiles, public.marks, public.runs to service_role;

drop policy if exists read_parsed on public.vacancies;
create policy read_parsed on public.vacancies for select to authenticated using (status = 'parsed');

drop policy if exists shared on public.channels;
create policy shared on public.channels for all to authenticated using (true) with check (true);

drop policy if exists read_log on public.runs;
create policy read_log on public.runs for select to authenticated using (true);

drop policy if exists own on public.resumes;
create policy own on public.resumes for all to authenticated
  using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));

drop policy if exists own on public.profiles;
create policy own on public.profiles for all to authenticated
  using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));

drop policy if exists own on public.marks;
create policy own on public.marks for all to authenticated
  using (profile_id in (select id from public.profiles where user_id = (select auth.uid())))
  with check (profile_id in (select id from public.profiles where user_id = (select auth.uid())));

-- Добавляет найденные ссылки без дублей, возвращает число новых.
create or replace function public.add_found(p_source text, p_query text, p_items jsonb)
returns integer language sql set search_path = '' as $$
  with rows as (
    insert into public.vacancies as v (source, external_id, url, title, company, published_at, queries)
    select distinct on (i.external_id)
      p_source, i.external_id, i.url, i.title, i.company, i.published_at, array[p_query]
    from jsonb_to_recordset(p_items)
      as i(external_id text, url text, title text, company text, published_at timestamptz)
    on conflict (source, external_id) do update
      set queries = case when p_query = any (v.queries) then v.queries else v.queries || p_query end
    returning xmax = 0 as is_new
  )
  select count(*) filter (where is_new)::integer from rows
$$;
revoke all on function public.add_found(text, text, jsonb) from public, anon, authenticated;
grant execute on function public.add_found(text, text, jsonb) to service_role;

-- Добавляет посты каналов. Повторы того же текста из других каналов пропускает.
create or replace function public.add_posts(p_source text, p_items jsonb)
returns integer language sql set search_path = '' as $$
  with rows as (
    insert into public.vacancies (source, external_id, url, title, description, text_hash, published_at, status, fetched_at)
    select distinct on (i.text_hash)
      p_source, i.external_id, i.url, i.title, i.description, i.text_hash, i.published_at, 'fetched', now()
    from jsonb_to_recordset(p_items)
      as i(external_id text, url text, title text, description text, text_hash text, published_at timestamptz)
    where not exists (select 1 from public.vacancies v where v.text_hash = i.text_hash)
    order by i.text_hash, i.published_at
    on conflict (source, external_id) do nothing
    returning 1
  )
  select count(*)::integer from rows
$$;
revoke all on function public.add_posts(text, jsonb) from public, anon, authenticated;
grant execute on function public.add_posts(text, jsonb) to service_role;
