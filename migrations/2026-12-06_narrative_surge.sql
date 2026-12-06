-- 2026-12-06 · ⓪ 案卷的叙事维(`src/data/state/narrative_surge.py`):每个已收盘 UTC 日、每个主题一行 —— 标题条数、份额、
-- 对此前 21 天的份额 z、是否暴增。只描述,不进规则(领先性另立预注册 S-970)。服务端写;不开匿名读(内部表,含标题原文)。
create table if not exists public.narrative_surge_daily (
  d             date not null,
  theme         text not null,
  kind          text not null check (kind = any (array['cause'::text, 'reflection'::text])),
  n             integer not null,
  total         integer not null,
  share         double precision not null,
  z             double precision,
  baseline_days integer not null,
  surge         boolean not null default false,
  titles        jsonb not null default '[]'::jsonb,
  code_ref      text not null,
  computed_at   timestamptz not null default now(),
  primary key (d, theme)
);
alter table public.narrative_surge_daily enable row level security;
revoke all on public.narrative_surge_daily from anon, authenticated;
grant all on public.narrative_surge_daily to service_role;
