-- Adds the "legwear" category (tights, pantyhose, stockings, knee socks).
-- Run once in Supabase: SQL Editor -> New query -> paste -> Run.
alter table public.items drop constraint if exists items_category_check;
alter table public.items add constraint items_category_check
  check (category in ('top','bottom','dress','outerwear','shoes','legwear','accessory'));
