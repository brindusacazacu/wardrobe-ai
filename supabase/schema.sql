-- Run once in Supabase: Dashboard -> SQL Editor -> New query -> paste -> Run.

create extension if not exists "pgcrypto";

create table if not exists public.items (
  id               uuid primary key default gen_random_uuid(),
  created_at       timestamptz not null default now(),
  image_path       text not null,
  cutout_path      text,
  category         text not null check (category in ('top','bottom','dress','outerwear','shoes','legwear','accessory')),
  subcategory      text not null default '',
  color            text not null default '',
  pattern          text not null default 'solid',
  warmth_level     int  not null default 3 check (warmth_level between 1 and 5),
  styles           text[] not null default '{casual}',
  waterproof       boolean not null default false,
  notes            text not null default '',
  is_clean         boolean not null default true,
  wears_since_wash int  not null default 0,
  wash_after       int  not null default 2
);

create table if not exists public.outfits (
  id              uuid primary key default gen_random_uuid(),
  created_at      timestamptz not null default now(),
  date            date not null default current_date,
  name            text not null default '',
  item_ids        uuid[] not null default '{}',
  explanation     text not null default '',
  weather_summary text not null default '',
  itinerary       text not null default '',
  worn            boolean not null default false,
  tryon_path      text
);

create index if not exists outfits_worn_date on public.outfits (worn, date desc);

-- The server uses the secret (service-role) key, so nothing is exposed to the public anon key.
alter table public.items   enable row level security;
alter table public.outfits enable row level security;

-- Newer Supabase projects don't grant table access automatically: give it to the server role only.
grant select, insert, update, delete on public.items, public.outfits to service_role;

-- Private storage bucket for photos (served through short-lived signed URLs).
insert into storage.buckets (id, name, public)
values ('wardrobe', 'wardrobe', false)
on conflict (id) do nothing;
