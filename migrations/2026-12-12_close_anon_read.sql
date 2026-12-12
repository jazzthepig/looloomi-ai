-- 2026-12-12(UTC)· 关掉匿名读(Jazz「好的 关掉」;台账 S-1008)。
--
-- 先量读者(台账 S-1007 ④ + 12-12 的 Supabase 边缘日志):12-09 门不再往外连之后,用 publishable key 读库的只剩
--   ① 我们自己的门:两条真实数据测试(12-12 起读一次落本机副本)与 `/internal/` 路由守卫(处理函数读库 —— 用一把
--      无效的 publishable key 实测过:库回 401 时这条守卫照样通过);
--   ② Minimax 一个每天 23:00 UTC 的旧脚本(cometcloud-local/signal_outcome_tracker.py,读 signal_journal 找待结算的信号;
--      这件事早已由 Railway 上的 outcome_tracker / prediction_resolver 做,它读不到只会什么都不做)。
-- 研究读者(lane-a/b/c、每周脚本)走 `/lane` 具名入口,服务端用自己的 key 代读,记在 data_access_log —— 不受影响。
-- 后端(Railway)用服务端 key —— 不受影响。前端不直接连库(dashboard 里没有 supabase 客户端)。门户登录走 /auth/v1 —— 不受影响。
--
-- 三件事:
--   1. 删掉对 anon / authenticated 恒真的 SELECT 策略(125 条,逐条名单在本机 _reports/anon_close_rollback_2026-12-12.sql,不进仓);
--   2. 收回 anon / authenticated 对 public 下全部表、视图、物化视图、序列的权限 —— 视图与物化视图不走 RLS,删策略关不住它们
--      (12-12 量到 15 个视图、3 个物化视图匿名可读);
--   3. 收回 public / anon / authenticated 对自建函数的执行权(83 个,其中 9 个 security definer 绕过 RLS;
--      service_role 对 83 个都有显式授权,核过)。扩展自带的函数不动。
-- 以后新建的表 / 序列 / 函数默认不给 anon / authenticated。体检多一节 anon_exposure:三个数都应当是 0。
do $$
declare r record; n int := 0;
begin
  for r in select schemaname, tablename, policyname from pg_policies
           where schemaname = 'public' and cmd = 'SELECT' and coalesce(qual, 'true') = 'true'
             and (roles @> array['anon']::name[] or roles @> array['authenticated']::name[] or roles @> array['public']::name[])
  loop
    execute format('drop policy %I on %I.%I', r.policyname, r.schemaname, r.tablename);
    n := n + 1;
  end loop;
  raise notice 'close_anon_read: dropped % select policies', n;
end $$;

revoke all on all tables in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;

do $$
declare r record; n int := 0;
begin
  for r in select p.oid::regprocedure as sig from pg_proc p
           left join pg_depend d on d.objid = p.oid and d.deptype = 'e'
           where p.pronamespace = 'public'::regnamespace and d.objid is null and p.prokind in ('f', 'p')
  loop
    execute format('revoke execute on routine %s from public, anon, authenticated', r.sig);
    n := n + 1;
  end loop;
  raise notice 'close_anon_read: revoked execute on % routines', n;
end $$;

alter default privileges for role postgres in schema public revoke all on tables from anon, authenticated;
alter default privileges for role postgres in schema public revoke all on sequences from anon, authenticated;
alter default privileges for role postgres in schema public revoke execute on routines from public, anon, authenticated;

create or replace function public.system_health()
returns jsonb
language sql
stable
security invoker
set search_path = public
as $$
  with last_loop as (
    select distinct on (loop_name) loop_name, outcome, at, left(coalesce(reason, ''), 160) as reason
    from loop_attempt
    where at > now() - interval '26 hours'
    order by loop_name, at desc
  ),
  src_last as (
    select s.source, (select max(o.trade_date) from ohlcv_daily o where o.source = s.source) as last_d
    from (values ('binance_hist'), ('coingecko_pro_ohlc'), ('eodhd')) as s(source)
  ),
  empty_cols as (
    select st.tablename, st.attname, c.reltuples::bigint as n
    from pg_stats st
    join pg_class c on c.relname = st.tablename and c.relkind = 'r'
    join pg_namespace ns on ns.oid = c.relnamespace and ns.nspname = 'public'
    where st.schemaname = 'public' and st.null_frac = 1 and c.reltuples >= 30
      and not public.col_ever_written(st.tablename, st.attname)   -- 统计是抽样 + 会过期:逐列再实查一次
  )
  select jsonb_build_object(
    'at', now(),
    'loops', jsonb_build_object(
      'n', (select count(*) from last_loop),
      'by_outcome', (select jsonb_object_agg(outcome, n) from (select outcome, count(*) as n from last_loop group by outcome) q),
      'not_ok', (select coalesce(jsonb_agg(jsonb_build_object('loop', loop_name, 'outcome', outcome, 'at', at, 'reason', reason) order by outcome, loop_name), '[]'::jsonb)
                 from last_loop where outcome <> 'ok')),
    'prices', (select jsonb_object_agg(s.source, jsonb_build_object(
                 'last_d', s.last_d,
                 'symbols_on_last_d', (select count(distinct o.symbol) from ohlcv_daily o where o.source = s.source and o.trade_date = s.last_d)))
               from src_last s),
    'records', jsonb_build_object(
      'cis_official_daily', (select max(d) from cis_official_daily),
      'forward_anchor_daily', (select max(d) from forward_anchor_daily),
      'allocation_nav_daily', (select max(d) from allocation_nav_daily),
      'market_state_vectors', (select jsonb_build_object('d', d, 'measured_dims', measured_dims) from market_state_vectors order by d desc limit 1),
      'exposure_decision_daily', (select jsonb_build_object('d', max(d), 'last_posted', max(posted_at)) from exposure_decision_daily),
      'live_account_daily', (select jsonb_build_object('d', max(d), 'last_heartbeat', max(heartbeat_at)) from live_account_daily),
      'weekly_letters', (select max(week_end) from weekly_letters)),
    'forward', jsonb_build_object(
      'scenario_due_unscored', (select jsonb_object_agg(kind, n) from (
          select case when l.variable = 'manual' then 'manual' else 'machine' end as kind, count(*) as n
          from scenario_ledger l left join scenario_scores s on s.id = l.id
          where l.horizon_d < current_date - 1 and s.id is null group by 1) q),
      'scenario_scored_7d', (select count(*) from scenario_scores where scored_at > now() - interval '7 days'),
      'prediction_resolved_7d', (select count(*) from prediction_outcomes where resolved_at > now() - interval '7 days'),
      'asset_flow_forecast', (select jsonb_build_object('rows', count(*), 'settled', count(x30), 'due_unsettled', count(*) filter (where x30 is null and d < current_date - 31))
                              from asset_flow_forecast_daily)),
    'feed', jsonb_build_object(
      'news_last_posted', (select max(posted_at) from feed_items),
      'news_posted_24h', (select count(*) from feed_items where posted_at > now() - interval '24 hours')),
    'empty_columns', jsonb_build_object(
      'n', (select count(*) from empty_cols),
      'list', (select coalesce(jsonb_agg(tablename || '.' || attname order by n desc), '[]'::jsonb) from empty_cols)),
    -- 12-12:匿名(publishable key)还能读到 / 调到什么 —— 关掉之后三个数都应当是 0
    'anon_exposure', jsonb_build_object(
      'select_policies', (select count(*) from pg_policies where schemaname = 'public' and cmd in ('SELECT', 'ALL')
                            and (roles @> array['anon']::name[] or roles @> array['authenticated']::name[] or roles @> array['public']::name[])
                            and coalesce(qual, 'true') not in ('false', '(auth.role() = ''service_role''::text)')),
      'readable_objects', (select count(*) from pg_class c where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p', 'v', 'm')
                             and (has_table_privilege('anon', c.oid, 'select') or has_table_privilege('authenticated', c.oid, 'select'))),
      'executable_functions', (select count(*) from pg_proc p left join pg_depend d on d.objid = p.oid and d.deptype = 'e'
                                 where p.pronamespace = 'public'::regnamespace and d.objid is null and p.prokind in ('f', 'p')
                                   and (has_function_privilege('anon', p.oid, 'execute') or has_function_privilege('authenticated', p.oid, 'execute')))),
    'lane_reads_24h', (select coalesce(jsonb_object_agg(reader || ':' || status, n), '{}'::jsonb) from (
        select reader, status, count(*) as n from data_access_log where at > now() - interval '24 hours' group by 1, 2) q)
  );
$$;

revoke all on function public.system_health() from public, anon, authenticated;
grant execute on function public.system_health() to service_role;
