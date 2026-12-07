-- 2026-12-07 · ⓪ 提醒(`src/data/execution/zero_prompt.py`,S-971):系统的 ⓪ 读数与 Jazz 生效的判断对不上时发给他的提醒,
-- 每条一行(去重 + 留痕:提醒过什么、什么时候、发出去没有)。只发提醒,不动钱。服务端写;不开匿名读。
create table if not exists public.zero_prompts (
  d          date not null,
  kind       text not null check (kind = any (array['checklist_diverge'::text, 't370_trigger'::text, 'narrative_cause'::text,
                                                   'call_expiring'::text])),
  key        text not null,
  text       text not null,
  sent       boolean not null default false,
  created_at timestamptz not null default now(),
  primary key (d, kind, key)
);
alter table public.zero_prompts enable row level security;
revoke all on public.zero_prompts from anon, authenticated;
grant all on public.zero_prompts to service_role;
