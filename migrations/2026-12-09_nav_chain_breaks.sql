-- 2026-12-09 · 账本连续性的常设检查(S-979;`src/data/accounting/chain_check.py`,循环 `_nav_chain_loop`)。
-- 每一本逐日账的不变量:nav_t = nav_{t-1} × (1 + ret_t) × (1 − cost_t)。cost 只有 beta_core_nav 有:它的 daily_return 是扣成本前的,
-- 调仓日 nav 多乘一个 (1 − cost)(11-11 → 12-06 八个调仓日逐一对上,差 < 0.01bp);其余表 cost = 0。
-- 12-09 的一次性清查在五张表里找到 25 处接缝(重放段与前向段各自成链、中间没接上),此前没有任何东西每天看这一条。
-- 返回 p_since 起每一处不成立的行。kind:chain = 链断 · day_gap = 逐日账缺了日子 · null_ret / bad_nav = 字段本身不成立。
-- 「ret 为空且 nav = 1」是一段新记录的起点(live_account_daily 12-04:入金后重新起算),不是断链。
-- forward_book_nav 的 ret 口径在 a88e19ab 改成「相对库里上一行」,此前的行不追溯 ⇒ 这张表从 2026-12-09 那一行起查。
-- 不查:已冻结的 ④ 账本(*_paper_nav / *_book_nav / beta_core_nav_q / _size);world50_book_nav、forward_book_nav 与三本账户表不查缺日(不是逐日日历)。
-- 表清单与 chain_check.CHAIN_TABLES 是同一份(tests/test_chain_check.py 对着本文件校验)。
create or replace function public.nav_chain_breaks(p_since date default (current_date - 7),
                                                   p_tol double precision default 5e-6)
returns table(tbl text, key text, d date, kind text, nav double precision, prev_nav double precision,
              ret double precision, cost double precision, gap_bp double precision, prev_d date)
language sql stable set search_path = '' as $$
  with u as (
    select 'beta_core_nav'::text t, inception_id::text k, mark_date d, nav::float8 nav, daily_return::float8 ret,
           coalesce(cost, 0)::float8 cost, true daily, null::date chk_from
      from public.beta_core_nav where void_reason is null
    union all select 'beta_plus_daily', arm || '|' || coalesce(inception::text, ''), d, nav, ret, 0, true, null from public.beta_plus_daily
    union all select 'carry_hl_daily', arm || '|' || coalesce(inception::text, ''), d, nav, ret, 0, true, null from public.carry_hl_daily
    union all select 'cis_tilt_daily', arm || '|' || coalesce(inception::text, ''), d, nav, ret, 0, true, null from public.cis_tilt_daily
    union all select 'core_cap_daily', arm || '|' || coalesce(inception::text, ''), d, nav, ret, 0, true, null from public.core_cap_daily
    union all select 'core_variants_daily', arm || '|' || coalesce(inception::text, ''), d, nav, ret, 0, true, null from public.core_variants_daily
    union all select 'feature_arms_daily', arm || '|' || coalesce(inception::text, ''), d, nav, ret, 0, true, null from public.feature_arms_daily
    union all select 'meta_allocator_daily', arm || '|' || coalesce(inception::text, ''), d, nav, ret, 0, true, null from public.meta_allocator_daily
    union all select 'multiplier_daily', arm || '|' || coalesce(inception::text, ''), d, nav, ret, 0, true, null from public.multiplier_daily
    union all select 'portfolio_layer_daily', arm || '|' || coalesce(inception::text, ''), d, nav, ret, 0, true, null from public.portfolio_layer_daily
    union all select 'tokenization_tilt_daily', arm || '|' || coalesce(inception::text, ''), d, nav, ret, 0, true, null from public.tokenization_tilt_daily
    union all select 'treatment_tilt_daily', arm || '|' || coalesce(inception::text, ''), d, nav, ret, 0, true, null from public.treatment_tilt_daily
    union all select 'short_paper_money', arm || '|' || coalesce(inception::text, ''), d, nav, ret, 0, true, null from public.short_paper_money
    union all select 'allocation_nav_daily', '', d, nav, ret, 0, true, null from public.allocation_nav_daily
    union all select 'r_money_daily', coalesce(inception::text, ''), d, nav, ret, 0, true, null from public.r_money_daily
    union all select 'r_money_daily_v4', coalesce(inception::text, ''), d, nav, ret, 0, true, null from public.r_money_daily_v4
    union all select 'forward_book_nav', book || '/' || arm, d, nav, ret, 0, false, date '2026-12-09' from public.forward_book_nav
    union all select 'world50_book_nav', arm, d, nav, ret, 0, false, null from public.world50_book_nav
    union all select 'system_account_daily', '', d, nav, ret, 0, false, null from public.system_account_daily
    union all select 'spec_account_daily', '', d, nav, ret, 0, false, null from public.spec_account_daily
    union all select 'live_account_daily', '', d, nav, ret, 0, false, null from public.live_account_daily
  ), w as (
    select t, k, d, nav, ret, cost, daily, chk_from,
           lag(nav) over (partition by t, k order by d) pnav,
           lag(d)   over (partition by t, k order by d) pd
      from u
  ), x as (
    select t, k, d, nav, pnav, ret, cost, pd,
           case when nav is null or nav <= 0 then 'bad_nav'
                when pnav is not null and ret is null and nav = 1 then null
                when pnav is not null and ret is null then 'null_ret'
                when pnav is not null and abs(nav - pnav * (1 + ret) * (1 - cost)) > p_tol * greatest(1, abs(nav)) then 'chain'
                when daily and pd is not null and d - pd > 1 then 'day_gap'
           end kind
      from w where d >= p_since and (chk_from is null or d >= chk_from)
  )
  select t, k, d, kind, nav, pnav, ret, cost,
         case when pnav is not null and pnav <> 0 and ret is not null
              then round(((nav / pnav - 1) - ((1 + ret) * (1 - cost) - 1))::numeric * 10000, 3)::float8 end,
         pd
    from x where kind is not null order by d desc, t, k
$$;
revoke all on function public.nav_chain_breaks(date, double precision) from public, anon, authenticated;
grant execute on function public.nav_chain_breaks(date, double precision) to service_role;
