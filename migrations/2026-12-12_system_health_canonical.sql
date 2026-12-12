-- 2026-12-12(UTC)· 体检加一节 canonical(台账 S-1008 补):`ohlcv_daily_canonical` 的最新日与基表的最新日、近 14 天 asset_class 为空的行数。
-- 这是 S-361 那条门内检查(tests/test_canonical_keeps_up_with_base.py)量的后果;匿名读库关了之后,门不能再拿 publishable key 直读,
-- 改经 `GET /internal/system-health`(INTERNAL_TOKEN)读这一节。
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
    -- 12-12:S-361 的后果检查(canonical 视图不许落后基表、asset_class 不许空)原来在门里拿 publishable key 直读;
    -- 匿名读关了之后改由这里量,门经 /internal/system-health 读这一节。窗口 14 天:视图在窗口里没有行 = 落后超过窗口。
    'canonical', (select jsonb_build_object(
        'base_last', (select max(trade_date) from ohlcv_daily where trade_date >= current_date - 14),
        'canonical_last', max(c.trade_date),
        'null_asset_class_14d', count(*) filter (where c.asset_class is null))
      from ohlcv_daily_canonical c where c.trade_date >= current_date - 14),
    'lane_reads_24h', (select coalesce(jsonb_object_agg(reader || ':' || status, n), '{}'::jsonb) from (
        select reader, status, count(*) as n from data_access_log where at > now() - interval '24 hours' group by 1, 2) q)
  );
$$;

revoke all on function public.system_health() from public, anon, authenticated;
grant execute on function public.system_health() to service_role;
