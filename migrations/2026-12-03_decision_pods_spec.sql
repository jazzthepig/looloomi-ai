-- 2026-12-03 · 整体交易升级第 3 步(Jazz 12-03「继续」):决策记录里每个 pod 带上规格与每日检查(`accounting/pods.py`,台账 S-963)
--   role         core / source(读因)/ execution(只读反射 ⇒ ① 的执行细节,问题 0b)/ control
--   ruler        excess = 对 ① 的超额曲线 Π(1 + r_pod − r_①)(多头倾斜与叠加);own = 自己的 NAV(④ 套息、单票钱曲线 ——
--                它们对 ① 的「超额」主要是 ① 自己的涨跌,RULEBOOK:对冲 / 套息按整个账户看)
--   stop_state   ok / review(到复查线或前向上界 < 0)/ stopped(回撤过止损)/ unreadable / n/a
--   pod_dd       按 ruler 的曲线离高点的回撤(负数)
--   pod_uw_days  当前这一段水下的日历天数
--   review_days  复查线(同规则回放 / 模拟里最长水下;没有 = 默认)
--   pod_spec     规格全文(读什么、假设、止损依据、回放事实、退场条件)+ 当天检查 + 配置层同口径证据
-- 只记录:风险台第 4 步才读止损。判活同 decision_pods_daily(下一份记录起有值)。
-- (施加时分两步:先加 excess_dd / excess_uw_days,写第一行之前改名为 pod_dd / pod_uw_days 并加 ruler;这里是终态。)
alter table public.decision_pods_daily add column if not exists role text check (role in ('core', 'source', 'execution', 'control'));
alter table public.decision_pods_daily add column if not exists ruler text check (ruler in ('excess', 'own'));
alter table public.decision_pods_daily add column if not exists stop_state text check (stop_state in ('ok', 'review', 'stopped', 'unreadable', 'n/a'));
alter table public.decision_pods_daily add column if not exists pod_dd double precision;
alter table public.decision_pods_daily add column if not exists pod_uw_days integer;
alter table public.decision_pods_daily add column if not exists review_days integer;
alter table public.decision_pods_daily add column if not exists pod_spec jsonb;
