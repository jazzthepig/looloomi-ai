-- 2026-12-01 · R-v2 v4(纸面前向):去掉单币 200 日线、只留大币 200 日线红旗(台账 S-960;Jazz 12-01「好的没问题」)。
--
-- 生产 r_tickets_scan(真钱的票源)一个字不动。这里另起一套同构的表与函数,只改一处:
--   开票信号去掉 `c > sma200`(单币自己的 200 日线);大币 PIT 市值指数在 200 日线下 ⇒ 记 blocked、不开(红旗挡,原样)。
-- 其余(宇宙 = binance_hist 符号 ∩ 加密永续、含 1000x;序列 perp_bv_daily;深跌 + 放量突破;2.5×ATR14 止损;
-- 破 SMA20 次日开盘出 / 120 根 / 停更 10 天;同名不重叠;R 含 0.4% 来回)与 2026-12-01 线上 r_tickets_scan
-- (md5 2caf66a56660229e45691fc55ffd2e22)逐字相同,只换表名、锁名、临时表名。
-- 前向起点:第一次调用处理 p_to 那一天(之前一行不写 —— 那段不是事前记录)。钱曲线 = 同一个只读内核 r_tickets_nav,
-- 起点 2026-12-01。判活:`select last_d from r_tickets_state_v4` ≥ 前天;`loop_attempt` 里 `_r_tickets_v4_scan`。
-- 已通过 Supabase MCP 施加(migration name: r_tickets_v4_paper)。

create table if not exists public.r_tickets_paper_v4 (like public.r_tickets_paper including all);
alter table public.r_tickets_paper_v4 alter column rule_version set default 'r_v4_k2.5_redflag200';
alter table public.r_tickets_paper_v4 enable row level security;

create table if not exists public.r_tickets_state_v4 (like public.r_tickets_state including all);
alter table public.r_tickets_state_v4 enable row level security;

create table if not exists public.r_money_daily_v4 (like public.r_money_daily including all);
alter table public.r_money_daily_v4 enable row level security;

-- 读写权限与 v2 那三张相同:service_role 全权;anon / authenticated 只读(lane_read 策略,lane 复核要读)
revoke all on public.r_tickets_paper_v4, public.r_tickets_state_v4, public.r_money_daily_v4 from anon, authenticated;
grant select on public.r_tickets_paper_v4, public.r_tickets_state_v4, public.r_money_daily_v4 to anon, authenticated;
grant all on public.r_tickets_paper_v4, public.r_tickets_state_v4, public.r_money_daily_v4 to service_role;
create policy lane_read on public.r_tickets_paper_v4 for select to anon using (true);
create policy lane_read on public.r_tickets_state_v4 for select to anon using (true);
create policy lane_read on public.r_money_daily_v4 for select to anon using (true);

create or replace function public.r_tickets_scan_v4(p_to date, p_from date default null)
returns jsonb
language plpgsql
security invoker
set search_path = public
as $fn$
declare
  v_from date;
  v_d date;
  v_last_done date;
  v_n_bars int;
  v_prev_bars int;
  v_gate_known boolean;
  v_new int := 0; v_blocked int := 0; v_filled int := 0; v_void int := 0; v_closed int := 0; v_k int; v_k2 int;
  v_stop_reason text := null;
begin
  if p_to >= (now() at time zone 'utc')::date then
    raise exception 'r_tickets_scan_v4: p_to % is not a completed UTC day', p_to;
  end if;
  if not pg_try_advisory_xact_lock(hashtext('r_tickets_scan_v4')) then
    return jsonb_build_object('ok', false, 'busy', true, 'reason', 'another r_tickets_scan_v4 is running');
  end if;
  v_from := coalesce(p_from, (select last_d + 1 from r_tickets_state_v4 where id = 1), p_to);
  if v_from > p_to then
    return jsonb_build_object('ok', true, 'reason', 'up to date', 'last_d', p_to);
  end if;

  drop table if exists _rt4_bars;
  drop table if exists _rt4_gate;
  create temp table _rt4_bars on commit drop as
  with uni as (
    select p.symbol from perp_bv_pairs p
    where (p.kind = 'coin' or (p.kind is null and p.dead_from is not null))
      and (p.symbol in (select distinct o.symbol from ohlcv_daily o where o.source = 'binance_hist')
           or (p.symbol like '1000%' and substr(p.symbol, 5) in (select distinct o.symbol from ohlcv_daily o where o.source = 'binance_hist')))
  ), pre as (
    select symbol, count(*) n_before from perp_bv_daily
    where symbol in (select symbol from uni) and symbol not in ('USDC','BTCDOM','DEFI') and d < v_from - 560
    group by symbol
  ), b0 as (
    select x.symbol, x.d d, x.o o, x.h h, x.l l, x.c c, x.qv dv,
           row_number() over w + coalesce(p.n_before, 0) rn, lag(x.c) over w pc
    from perp_bv_daily x left join pre p on p.symbol = x.symbol
    where x.symbol in (select symbol from uni) and x.symbol not in ('USDC','BTCDOM','DEFI') and x.c > 0
      and x.d between v_from - 560 and p_to
    window w as (partition by x.symbol order by x.d)
  ), f as (
    select *,
      avg(c) over (partition by symbol order by rn rows between 19 preceding and current row) sma20,
      avg(greatest(h-l, abs(h-coalesce(pc,c)), abs(l-coalesce(pc,c)))) over (partition by symbol order by rn rows between 13 preceding and current row) atr14,
      avg(dv) over (partition by symbol order by rn rows between 29 preceding and current row) adv30,
      avg(dv) over (partition by symbol order by rn rows between 40 preceding and 1 preceding) adv40p,
      max(h) over (partition by symbol order by rn rows between 40 preceding and 1 preceding) hh40,
      min(l) over (partition by symbol order by rn rows between 40 preceding and 1 preceding) ll40,
      c / max(c) over (partition by symbol order by rn rows between 365 preceding and current row) dd
    from b0
  ), f2 as (
    select f.*, min(dd) over (partition by symbol order by rn rows between 120 preceding and current row) mindd120 from f
  )
  -- v4:单币 `c > sma200` 去掉(S-960);其余逐字同 r_tickets_scan
  select symbol, d, o, h, l, c, coalesce(sma20, c) sma20, atr14,
         (rn >= 220 and adv30 >= 5e6 and mindd120 <= 0.5 and (hh40 - ll40) / nullif(hh40, 0) <= 0.40
          and c > hh40 and dv >= 2 * adv40p) sig
  from f2 where d >= v_from - 15;
  create index on _rt4_bars (d, symbol);
  create index on _rt4_bars (symbol, d);
  analyze _rt4_bars;

  create temp table _rt4_gate on commit drop as
  select d, (n < 200 or lvl > sma) gate_open from (
    select d, lvl, avg(lvl) over (order by d rows between 199 preceding and current row) sma,
           count(*) over (order by d rows between 199 preceding and current row) n
    from (select d, exp(sum(ln(1 + ret)) over (order by d)) lvl
          from style_index_pit_daily where style = 'majors' and weighting = 'cap' and ret > -0.95 and d <= p_to) z
  ) g where d >= v_from - 15;

  v_last_done := v_from - 1;
  for v_d in select generate_series(v_from, p_to, interval '1 day')::date loop
    select count(*) into v_n_bars from _rt4_bars where d = v_d;
    select count(*) into v_prev_bars from _rt4_bars where d = v_d - 1;
    select exists (select 1 from _rt4_gate where d = v_d) into v_gate_known;
    if v_n_bars < greatest(20, 0.8 * v_prev_bars) then
      v_stop_reason := format('only %s bars on %s (previous day %s)', v_n_bars, v_d, v_prev_bars); exit;
    end if;
    if not v_gate_known and v_d > '2020-07-18' then v_stop_reason := format('majors index missing on %s', v_d); exit; end if;

    with x as (
      update r_tickets_paper_v4 t set status = 'closed', exit_d = v_d, exit_px = b.o, exit_reason = 'sma20',
             r_mult = (b.o - t.entry_px) / (t.entry_px - t.stop_px) - 0.004 * t.entry_px / (t.entry_px - t.stop_px), updated_at = now()
      from _rt4_bars b where t.status = 'open' and t.exit_flag and b.symbol = t.symbol and b.d = v_d returning 1)
    select count(*) into v_k from x; v_closed := v_closed + v_k;

    with x as (
      update r_tickets_paper_v4 t set status = case when b.o - 2.5 * t.atr14 > 0 then 'open' else 'void' end,
             entry_d = v_d, entry_px = b.o, stop_px = b.o - 2.5 * t.atr14, updated_at = now()
      from _rt4_bars b where t.status = 'pending' and b.symbol = t.symbol and b.d = v_d returning t.status)
    select count(*) filter (where status = 'open'), count(*) filter (where status = 'void') into v_k, v_k2 from x;
    v_filled := v_filled + v_k; v_void := v_void + v_k2;

    update r_tickets_paper_v4 t set bars_held = t.bars_held + 1
      from _rt4_bars b where t.status = 'open' and not t.exit_flag and b.symbol = t.symbol and b.d = v_d;
    with x as (
      update r_tickets_paper_v4 t set status = 'closed', exit_d = v_d, exit_reason = 'stop',
             exit_px = case when v_d > t.entry_d and b.o <= t.stop_px then b.o else t.stop_px end,
             r_mult = ((case when v_d > t.entry_d and b.o <= t.stop_px then b.o else t.stop_px end) - t.entry_px) / (t.entry_px - t.stop_px)
                      - 0.004 * t.entry_px / (t.entry_px - t.stop_px), updated_at = now()
      from _rt4_bars b where t.status = 'open' and not t.exit_flag and b.symbol = t.symbol and b.d = v_d and b.l <= t.stop_px returning 1)
    select count(*) into v_k from x; v_closed := v_closed + v_k;
    update r_tickets_paper_v4 t set exit_flag = true, updated_at = now()
      from _rt4_bars b where t.status = 'open' and not t.exit_flag and b.symbol = t.symbol and b.d = v_d and b.c < b.sma20;
    with x as (
      update r_tickets_paper_v4 t set status = 'closed', exit_d = v_d, exit_px = b.c, exit_reason = 'time',
             r_mult = (b.c - t.entry_px) / (t.entry_px - t.stop_px) - 0.004 * t.entry_px / (t.entry_px - t.stop_px), updated_at = now()
      from _rt4_bars b where t.status = 'open' and not t.exit_flag and b.symbol = t.symbol and b.d = v_d and t.bars_held >= 120 returning 1)
    select count(*) into v_k from x; v_closed := v_closed + v_k;

    with lastbar as (
      select t.ticket_id, lb.d, lb.c from r_tickets_paper_v4 t
      cross join lateral (select d, c from _rt4_bars b where b.symbol = t.symbol and b.d <= v_d order by d desc limit 1) lb
      where t.status = 'open' and lb.d < v_d - 9
    ), x as (
      update r_tickets_paper_v4 t set status = 'closed', exit_d = l.d, exit_px = l.c, exit_reason = 'no_data',
             r_mult = (l.c - t.entry_px) / (t.entry_px - t.stop_px) - 0.004 * t.entry_px / (t.entry_px - t.stop_px), updated_at = now()
      from lastbar l where t.ticket_id = l.ticket_id returning 1)
    select count(*) into v_k from x; v_closed := v_closed + v_k;

    with x as (
      insert into r_tickets_paper_v4 (ticket_id, symbol, signal_d, gate_open, atr14, status)
      select b.symbol || ':' || v_d, b.symbol, v_d, coalesce(g.gate_open, true), b.atr14,
             case when coalesce(g.gate_open, true) then 'pending' else 'blocked' end
      from _rt4_bars b left join _rt4_gate g on g.d = v_d
      where b.d = v_d and b.sig and b.atr14 > 0
        and not exists (select 1 from r_tickets_paper_v4 t where t.symbol = b.symbol and t.status in ('pending','open'))
      on conflict (ticket_id) do nothing
      returning status)
    select count(*) filter (where status = 'pending'), count(*) filter (where status = 'blocked') into v_k, v_k2
      from x;
    v_new := v_new + v_k; v_blocked := v_blocked + v_k2;
    v_last_done := v_d;
  end loop;

  drop table if exists _rt4_bars;
  drop table if exists _rt4_gate;
  if v_last_done >= v_from then
    insert into r_tickets_state_v4 (id, last_d, last_run_at) values (1, v_last_done, now())
      on conflict (id) do update set last_d = excluded.last_d, last_run_at = excluded.last_run_at;
  end if;
  return jsonb_build_object(
    'ok', v_stop_reason is null, 'from', v_from, 'to', p_to, 'last_done', v_last_done, 'stopped', v_stop_reason,
    'new_pending', v_new, 'blocked', v_blocked, 'filled', v_filled, 'closed', v_closed, 'void', v_void,
    'open_now', (select count(*) from r_tickets_paper_v4 where status = 'open'),
    'pending_now', (select count(*) from r_tickets_paper_v4 where status = 'pending'));
end
$fn$;

create or replace function public.r_tickets_nav_paper_v4(p_f double precision, p_cap integer default 10, p_from date default '2026-12-01'::date)
returns table(d date, equity double precision, realized double precision, unrealized double precision, open_n integer,
              gross double precision, taken integer, skipped integer, closed integer)
language sql
set search_path to 'public'
as $function$
  select * from r_tickets_nav(
    (select coalesce(jsonb_agg(jsonb_build_object(
        'id', t.ticket_id, 'symbol', t.symbol, 'signal_d', t.signal_d, 'entry_d', t.entry_d, 'exit_d', t.exit_d,
        'entry_px', t.entry_px, 'stop_px', t.stop_px, 'exit_px', t.exit_px)), '[]'::jsonb)
     from r_tickets_paper_v4 t where t.status in ('open', 'closed') and t.entry_d is not null),
    p_f, p_cap, p_from,
    (select last_d from r_tickets_state_v4 where id = 1),
    true, 1.0)
$function$;

revoke all on function public.r_tickets_scan_v4(date, date) from public, anon, authenticated;
revoke all on function public.r_tickets_nav_paper_v4(double precision, integer, date) from public, anon, authenticated;
grant execute on function public.r_tickets_scan_v4(date, date) to service_role;
grant execute on function public.r_tickets_nav_paper_v4(double precision, integer, date) to service_role;
