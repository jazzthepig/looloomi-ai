-- 2026-11-30 · cg_coin_mcap_daily 往前补(`src/data/market/coin_mcap_deepen.py`)用:每个 coin_id 的第一天与行数(一次聚合,代替分页读全表)。
-- 同 2026-10-30_mcap_first_days.sql 的形状;只给服务端 key。
create or replace function public.coin_mcap_first_days()
returns table(coin_id text, first_d date, n bigint)
language sql stable set search_path = public, pg_temp as $$
  select coin_id, min(d), count(*) from cg_coin_mcap_daily group by 1
$$;
-- 注意:只 revoke anon / authenticated 不够 —— 函数默认对 PUBLIC 有 EXECUTE(mcap_first_days 的 ACL 里就还挂着 `=X`)。
revoke all on function public.coin_mcap_first_days() from public, anon, authenticated;
grant execute on function public.coin_mcap_first_days() to service_role;
