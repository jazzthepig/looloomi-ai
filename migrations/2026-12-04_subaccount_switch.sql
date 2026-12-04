-- 2026-12-04 · Jazz:「我现在已经开了 sub account 了(to-infininity),可以把实盘策略在那里跑了」。
-- live_account_daily 记执行账户:account_fp = 地址 sha256 前 10 位(只用来认出换账户;地址不进表)、subaccount = 心跳里的子账户标记;
-- 换账户那天这本账从 1 重新起算。system_account_daily:flows_usd = 记给系统的出入金(子账户之后 = 子账户的出入金;
-- 换账户那天的转入算系统搬家、记 0)、source = main_split(主账户里拆出来的)/ subaccount(整个子账户)。
alter table public.live_account_daily add column if not exists account_fp text;
alter table public.live_account_daily add column if not exists subaccount boolean;
alter table public.system_account_daily add column if not exists flows_usd double precision;
alter table public.system_account_daily add column if not exists source text check (source in ('main_split', 'subaccount'));
update public.system_account_daily set source = 'main_split', flows_usd = 0 where source is null;
