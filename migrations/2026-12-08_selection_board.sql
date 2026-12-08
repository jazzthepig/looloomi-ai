-- 2026-12-08 · ② 的挑选力看板(台账 S-977;`src/data/evaluation/selection_board.py`)。
-- 每天一行 × 来源 × 窗口:扣掉「山寨对 BTC」之后,来源在同日等权加密面板之上的 30 天超额(三分位顶 − 底 / 方向 × 超额),
-- 正的天数占比,固定置换本底的分位。只描述,不进敞口;服务端写,不开匿名读。
create table if not exists public.selection_board_daily (
  d            date not null,
  source       text not null,
  "window"     text not null check ("window" = any (array['recent'::text, 'all'::text])),
  kind         text not null check (kind = any (array['continuous'::text, 'directional'::text])),
  n_days       integer not null,
  n_obs        integer not null,
  spread_mean  double precision not null,
  pos_share    double precision,
  null_pct     double precision check (null_pct is null or (null_pct >= 0 and null_pct <= 1)),
  null_p50     double precision,
  null_p95     double precision,
  first_d      date,
  last_d       date,
  code_ref     text not null,
  computed_at  timestamptz not null default now(),
  primary key (d, source, "window")
);
alter table public.selection_board_daily enable row level security;
revoke all on public.selection_board_daily from anon, authenticated;
grant all on public.selection_board_daily to service_role;
