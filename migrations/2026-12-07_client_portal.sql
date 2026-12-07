-- 2026-12-07 · 客户门户 v1(Jazz 12-07「客户登录页 + 客户定制 dashboard」;`src/data/clients/portal.py`)。
-- 只邀请:这张表里有一行 = 能登录。登录 = Supabase Auth 邮箱一次性验证码,由 API 代办(浏览器不直连 Supabase)。
-- 配置由我们按客户设:可见的产品线、模块、语言、基准货币。**按产品线和模块筛,从不按成绩筛** —— 一条线里退役、冻结的账本照样在。
-- 产品线 / 模块的取值与 portal.LINES / portal.MODULES 是同一份清单(tests/test_client_portal.py 对着本文件校验)。
-- 服务端写;不开匿名读。notes 只给内部看,API 从不回给客户。
create table if not exists public.clients (
  id               uuid primary key default gen_random_uuid(),
  email            text not null unique check (email = lower(btrim(email)) and email like '%_@_%'),
  auth_user_id     uuid unique references auth.users(id) on delete set null,
  display_name     text,
  organisation     text,
  kind             text not null default 'prospect' check (kind = any (array['prospect'::text, 'investor'::text, 'internal'::text])),
  status           text not null default 'invited' check (status = any (array['invited'::text, 'active'::text, 'suspended'::text])),
  language         text not null default 'en' check (language = any (array['en'::text, 'zh'::text])),
  base_ccy         text not null default 'USD' check (base_ccy = any (array['USD'::text, 'HKD'::text, 'USDC'::text, 'USDT'::text])),
  product_lines    text[] not null default array['crypto'::text, 'multi_asset'::text]
                   check (product_lines <@ array['crypto'::text, 'multi_asset'::text, 'world50'::text, 'alt_leaders'::text,
                                                 'trend'::text, 'tickets'::text, 'research'::text]),
  modules          text[] not null default array['today'::text, 'curve'::text, 'evidence'::text]
                   check (modules <@ array['today'::text, 'curve'::text, 'pods'::text, 'evidence'::text, 'execution'::text,
                                           'account'::text]),
  wallet_address   text unique,
  wallet_chain     text check (wallet_chain = any (array['solana'::text, 'evm'::text])),
  wallet_linked_at timestamptz,
  notes            text,
  invited_at       timestamptz not null default now(),
  last_login_at    timestamptz,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  check ((wallet_address is null) = (wallet_chain is null))
);

-- 留痕:邀请、发码、登录成功 / 失败、配置改动、看板被打开(每客户每 30 分钟最多一条)、绑钱包。只追加。
create table if not exists public.client_events (
  id        bigint generated always as identity primary key,
  client_id uuid not null references public.clients(id) on delete cascade,
  at        timestamptz not null default now(),
  kind      text not null check (kind = any (array['invited'::text, 'code_sent'::text, 'code_send_failed'::text,
                                                   'login_ok'::text, 'login_failed'::text, 'logout'::text,
                                                   'config_changed'::text, 'view'::text, 'wallet_linked'::text,
                                                   'wallet_unlinked'::text])),
  detail    jsonb not null default '{}'::jsonb
);
create index if not exists client_events_client_at on public.client_events (client_id, at desc);

-- 表编辑器里改一行也会更新 updated_at(配置是在那里改的概率不小)
create or replace function public.clients_touch_updated_at() returns trigger
language plpgsql set search_path = '' as $$
begin
  new.updated_at := now();
  return new;
end $$;
drop trigger if exists clients_touch_updated_at on public.clients;
create trigger clients_touch_updated_at before update on public.clients
  for each row execute function public.clients_touch_updated_at();

alter table public.clients enable row level security;
alter table public.client_events enable row level security;
revoke all on public.clients, public.client_events from anon, authenticated;
grant all on public.clients, public.client_events to service_role;
revoke all on function public.clients_touch_updated_at() from public, anon, authenticated;
