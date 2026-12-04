-- 2026-12-04 · 系统子账(Jazz 12-04:主账户里他在主动交易 —— 「留在主账户,系统按固定额度下单」;12-03 的 $1,567 是主动交易的本金)。
-- `src/data/accounting/system_account.py`:分账日 2026-12-01 起,系统净值 = 11-30 的 USDC 211.25 + 系统袖子的成交 + 快照里系统的现货代币
-- + 系统永续盯市;手动 = 账户 − 系统(只记录)。portfolio_targets.resolve_capital 与 R-v2 的计划从这里取资本。服务端写、不开匿名读(真钱)。
create table if not exists public.system_account_daily (
  d                  date primary key,
  cash_usd           double precision not null,
  tokens_usd         jsonb not null default '{}'::jsonb,
  perp_mark_usd      double precision not null default 0,
  equity_usd         double precision not null,
  nav                double precision,
  ret                double precision,
  account_equity_usd double precision,
  manual_equity_usd  double precision,
  n_fills            integer not null default 0,
  note               text,
  rule               text not null,
  written_at         timestamptz not null default now()
);
alter table public.system_account_daily enable row level security;
revoke all on public.system_account_daily from anon, authenticated;
grant all on public.system_account_daily to service_role;
