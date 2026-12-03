-- 2026-12-03 · 整体交易升级第 1、2 步(Jazz 12-03「好的,非常好,直接开始吧」)
--
-- state_prob_daily      第 2 步:状态 = 相似态概率(台账 S-962;`src/data/state/state_prob.py`)。
--                       一天 × 标的(资产 / 名册 pod)× 期限(20 / 60 日历天)一行:近邻之后 H 天收益的
--                       P(> 0)(向无条件收缩)/ 均值 / 分位;pod 另报对 ① 的超额。calibration = S-962 的判定,
--                       **failed ⇒ 只作描述,风险台不读**。lane 可读(研究数据)。
-- decision_day          第 1 步:一天一份交易决策记录(`src/data/execution/decision_record.py`):
--                       ⓪ 案卷 + Jazz 生效的 ⓪ 判断 + 状态概率 + 真钱目标与单票数 + 读不到的项。
-- decision_pods_daily   同一天 × 名册里每本 paper 书 / 每条真钱腿一行:层、周期口径、风险台权重与理由、
--                       状态概率、真钱权重与「是谁定的」、预算 / 回撤止损(第 3 步填,之前为空)、一句人话。
--                       两张决策表只给服务端(里面有 Jazz 的 ⓪ 判断),不开匿名读。
-- 判活:select d, count(*) from state_prob_daily group by 1 order by 1 desc limit 3;
--       select d, computed_at, notes from decision_day order by d desc limit 3;
--       loop_attempt 里 _decision_record_loop。

create table if not exists public.state_prob_daily (
  d            date not null,
  target       text not null,
  h            integer not null check (h > 0),
  kind         text not null check (kind in ('asset', 'pod')),
  n            integer not null default 0,
  segs         integer,
  p_pos        double precision,
  p_pos_raw    double precision,
  p_unc        double precision,
  mean         double precision,
  p10          double precision,
  p50          double precision,
  p90          double precision,
  ex_mean      double precision,
  ex_p_pos     double precision,
  nearest      jsonb,
  vector_d     date,
  calibration  text not null check (calibration in ('pending', 'passed', 'failed')),
  code_ref     text not null,
  computed_at  timestamptz not null default now(),
  primary key (d, target, h)
);
alter table public.state_prob_daily enable row level security;

create table if not exists public.decision_day (
  d            date primary key,
  case_file    jsonb,
  zero_call    jsonb,
  state        jsonb,
  real_money   jsonb,
  notes        jsonb not null default '[]'::jsonb,
  code_ref     text not null,
  computed_at  timestamptz not null default now()
);
alter table public.decision_day enable row level security;

create table if not exists public.decision_pods_daily (
  d            date not null,
  pod          text not null,
  kind         text not null check (kind in ('book', 'real_sleeve')),
  layer        text,
  status       text,
  cycle        text,
  desk_weight  double precision,
  desk_reason  text,
  state        jsonb,
  real_weight  double precision,
  rule         text,
  budget       double precision,
  max_dd_stop  double precision,
  why          text not null,
  code_ref     text not null,
  computed_at  timestamptz not null default now(),
  primary key (d, pod)
);
alter table public.decision_pods_daily enable row level security;

revoke all on public.state_prob_daily, public.decision_day, public.decision_pods_daily from anon, authenticated;
grant all on public.state_prob_daily, public.decision_day, public.decision_pods_daily to service_role;
grant select on public.state_prob_daily to anon, authenticated;
drop policy if exists lane_read on public.state_prob_daily;
create policy lane_read on public.state_prob_daily for select to anon using (true);
