-- 2026-12-12 · 体检里「从没有值的列」改成实查(台账 S-1005 补注;docs/ACCEPTANCE.md 第二层)。
-- 原来只看 pg_stats.null_frac = 1:统计是抽样、并且到下一次 analyze 才更新。12-12 实测:资产流预测 35 行已结算,
-- 而 x30 / settled_at 仍被列成「从没有值」(那张表上一次 analyze 是 12-01,结算是 12-11 写的)。
-- 现在:统计只用来挑候选,每个候选再用 exists 实查一次(候选都在 3 MB 以下的表上)。只读;只给服务端。
create or replace function public.col_ever_written(p_table text, p_col text)
returns boolean
language plpgsql
stable
security invoker
set search_path = public
as $f$
declare
  hit boolean;
begin
  execute format('select exists (select 1 from public.%I where %I is not null)', p_table, p_col) into hit;
  return hit;
end;
$f$;

revoke all on function public.col_ever_written(text, text) from public, anon, authenticated;
grant execute on function public.col_ever_written(text, text) to service_role;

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
    'lane_reads_24h', (select coalesce(jsonb_object_agg(reader || ':' || status, n), '{}'::jsonb) from (
        select reader, status, count(*) as n from data_access_log where at > now() - interval '24 hours' group by 1, 2) q)
  );
$$;

revoke all on function public.system_health() from public, anon, authenticated;
grant execute on function public.system_health() to service_role;
