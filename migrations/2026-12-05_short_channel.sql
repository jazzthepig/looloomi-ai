-- 2026-12-05 · T-370 做空通道(Jazz 12-05「好」;12-03 / 04 BTC 两天 −23%,系统的空头形态 11-14 就触发了,却没有一段代码能开空单)。
-- ⓪ 判断多一个状态 short(Jazz 选币、签名;档位 = conviction 1 / 2 / 3 ⇒ 空单合计名义 10 / 20 / 30%,均分到各币);
-- J 票加方向(long / short)、名义占比、被破那一档(20 日低)—— 空票按 T-370 v1:认错线 = 20 日低 × 1.01 且离进场 ≤ 8%,
-- 一次进满、28 天到期、不提前止盈;⓪ 不再是 short ⇒ 次日开盘平(call_ended)。主机先空跑(EXECUTOR_SHORT_MODE 默认 dry_run)。
alter table public.regime_calls drop constraint if exists regime_calls_state_check;
alter table public.regime_calls add constraint regime_calls_state_check
  check (state = any (array['on'::text, 'off'::text, 'flat'::text, 'short'::text]));
alter table public.j_tickets add column if not exists side text not null default 'long';
alter table public.j_tickets drop constraint if exists j_tickets_side_check;
alter table public.j_tickets add constraint j_tickets_side_check check (side = any (array['long'::text, 'short'::text]));
alter table public.j_tickets add column if not exists notional_frac double precision;
alter table public.j_tickets add column if not exists lo20 double precision;
alter table public.j_tickets drop constraint if exists j_tickets_exit_reason_check;
alter table public.j_tickets add constraint j_tickets_exit_reason_check
  check (exit_reason = any (array['stop'::text, 'sma20'::text, 'time'::text, 'human'::text, 'flat'::text, 'no_data'::text,
                                  'expiry'::text, 'call_ended'::text]));
