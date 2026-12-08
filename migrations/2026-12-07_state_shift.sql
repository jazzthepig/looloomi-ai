-- 2026-12-07 · 状态跳档(台账 S-974;`src/data/state/state_shift.py`):高维场的移动速度(全空间 / 因子空间 / 反射子空间)与当天的换档、过线事件。
-- 一天一行。首轮把历史整段写成 basis = 'replay'(事后算的);之后每天只写最新一天、写一次(basis = 'forward'),不回头改。
-- 只描述:不进规则、不动钱、不进风险台。服务端写;不开匿名读(对外经 `GET /api/v1/state/shifts` 与 ⓪ 案卷)。
create table if not exists public.state_shift_daily (
  d             date primary key,
  state         text check (state = any (array['calm'::text, 'moving'::text, 'jolt'::text])),
  cause_state   text check (cause_state = any (array['calm'::text, 'moving'::text, 'jolt'::text])),
  reflect_state text check (reflect_state = any (array['calm'::text, 'moving'::text, 'jolt'::text])),
  v5            double precision,
  p5            double precision check (p5 is null or (p5 >= 0 and p5 <= 1)),
  pc5           double precision check (pc5 is null or (pc5 >= 0 and pc5 <= 1)),
  pr5           double precision check (pr5 is null or (pr5 >= 0 and pr5 <= 1)),
  n_keys        integer,
  speeds        jsonb not null default '{}'::jsonb,
  movers        jsonb not null default '[]'::jsonb,
  events        jsonb not null default '[]'::jsonb,
  basis         text not null check (basis = any (array['replay'::text, 'forward'::text])),
  code_ref      text not null,
  computed_at   timestamptz not null default now()
);
alter table public.state_shift_daily enable row level security;
revoke all on public.state_shift_daily from anon, authenticated;
grant all on public.state_shift_daily to service_role;
