-- 2026-12-03 · 风险台 l3-v4(整体交易升级第 4 步,台账 S-964):1 − 敞口 那一份不再是零收益现金,而是现金袖
-- (资金费套息 carry_b;没止损、前向没被证明输给稳定币借贷 —— Jazz 12-03「套息……如果在 bear market 我认为是可以的」;
-- 否则稳定币借贷 stable_lend;两条都读不到才是零收益)。这一列记当天现金袖放在哪(carry / lend / 空 = 零收益或没有闲置)。
alter table public.allocation_nav_daily add column if not exists cash_sleeve text check (cash_sleeve in ('carry', 'lend'));
