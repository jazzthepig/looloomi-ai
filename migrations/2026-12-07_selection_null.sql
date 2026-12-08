-- 2026-12-07 · ② 的随机倾斜本底(台账 S-975;T-069 第一次接线;`signals/cis_tilt.random_tilt_null`)。
-- 每周一行 × 账本 × 窗口:实测(倾斜 − ①)总收益差在「同一个 K、同一个底、同一个节奏,只把当天信号在币之间打乱」的
-- 随机分布里的分位,及随机的 p05 / p50 / p95。回放 = 2023 起同规则模拟;前向 = 开账起。服务端写;不开匿名读(对外经证据面)。
create table if not exists public.selection_null_weekly (
  d             date not null,
  book          text not null,
  "window"      text not null check ("window" = any (array['replay'::text, 'forward'::text])),
  pct_vs_random double precision check (pct_vs_random is null or (pct_vs_random >= 0 and pct_vs_random <= 1)),
  random_p05    double precision,
  random_p50    double precision,
  random_p95    double precision,
  actual_excess double precision,
  core_total    double precision,
  book_total    double precision,
  n             integer not null,
  n_rebal       integer,
  window_start  date,
  window_end    date,
  code_ref      text not null,
  computed_at   timestamptz not null default now(),
  primary key (d, book, "window")
);
alter table public.selection_null_weekly enable row level security;
revoke all on public.selection_null_weekly from anon, authenticated;
grant all on public.selection_null_weekly to service_role;
