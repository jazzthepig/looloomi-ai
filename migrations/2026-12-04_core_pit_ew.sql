-- 2026-12-04 · S-967(Jazz 12-04「等权指数来做 benchmark」):对外基准 = 按时点前 24 的等权指数。
-- 成员 = core_pit_members(与 ① 历史段 cap_pit24 同一条名单规则);月初等权、月内随价格漂移、每月重选成员并回到等权;
-- 价格 = asset_mcap_daily 日收盘,某天没价沿用最后一个价(月内一直沿用 —— 一个币月中断价,它的价值冻结到月底,
-- 月内成员集合不变,F 不会因为有人缺价而跳);月初基准价 = 上月最后一天(或之前 10 天内最近)的价;
-- 没有基准价的成员这个月不进。不扣成本(指数,不是账本)。
-- 日收益 = F(d) / F(d−1) − 1,F(d) = 当月成员的「当天价 / 基准价」的平均;每月第一天 F(d−1) = 1。
create or replace function public.core_pit_ew_daily(p_start date, p_end date, p_n int default 24)
returns table(d date, ret double precision, n int)
language sql stable set search_path = public, pg_temp as $$
  with mem as materialized (select m, symbol from core_pit_members(p_start, p_end, p_n)),
  base as materialized (
    select mem.m, mem.symbol, b.price base_px
    from mem
    cross join lateral (select a.price from asset_mcap_daily a
                        where a.symbol = mem.symbol and a.d <= mem.m - 1 and a.d >= mem.m - 11 and a.price > 0
                        order by a.d desc limit 1) b),
  days as (select g::date d, date_trunc('month', g)::date m from generate_series(p_start, p_end, interval '1 day') g),
  grid as materialized (
    select dd.d, dd.m, base.symbol, base.base_px, px.price
    from days dd
    join base on base.m = dd.m
    left join lateral (select a.price from asset_mcap_daily a
                       where a.symbol = base.symbol and a.d <= dd.d and a.d >= dd.m - 11 and a.price > 0
                       order by a.d desc limit 1) px on true),
  f as (
    select d, m, avg(price / base_px) fv, count(*) filter (where price is not null)::int n
    from grid where price is not null group by d, m)
  select f.d,
         case when f.d = f.m then f.fv - 1 else f.fv / lag(f.fv) over (partition by f.m order by f.d) - 1 end ret,
         f.n
  from f order by f.d
$$;
revoke all on function public.core_pit_ew_daily(date, date, int) from public, anon, authenticated;
