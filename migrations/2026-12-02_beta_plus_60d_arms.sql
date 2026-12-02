-- 2026-12-02 · S-961(Jazz 12-02「整体升级」):β+ 账本加四条 60 日臂(14 / 28 / 56 日 + 60 日高点;起点 2026-12-02 收盘)。
-- 只放宽 arm 的取值,老四臂一行不动。必须先于代码上线施加,否则整本 upsert 会被 check 挡下。
-- 已通过 Supabase MCP 施加(migration name: beta_plus_60d_arms)。
alter table public.beta_plus_daily drop constraint if exists beta_plus_daily_arm_check;
alter table public.beta_plus_daily add constraint beta_plus_daily_arm_check check (arm = any (array[
  'panel_hold_w', 'momentum_52w_w', 'panel_hold_m', 'momentum_52w_m',
  'panel_hold_60_w', 'momentum_60d_w', 'panel_hold_60_m', 'momentum_60d_m']::text[]));
