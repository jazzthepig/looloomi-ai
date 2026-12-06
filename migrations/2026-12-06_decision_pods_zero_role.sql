-- 2026-12-06 · S-968 的 ⓪ pod(role = zero,ruler = zero)写不进决策记录:decision_pods_daily 的 check 只认四种角色、两把尺。
-- 12-05 00:41 起 `_decision_record_loop` 每小时 400(23514),12-04 / 12-05 两天的决策记录都没落。加上 zero。
alter table public.decision_pods_daily drop constraint if exists decision_pods_daily_role_check;
alter table public.decision_pods_daily add constraint decision_pods_daily_role_check
  check (role = any (array['core'::text, 'source'::text, 'execution'::text, 'control'::text, 'zero'::text]));
alter table public.decision_pods_daily drop constraint if exists decision_pods_daily_ruler_check;
alter table public.decision_pods_daily add constraint decision_pods_daily_ruler_check
  check (ruler = any (array['excess'::text, 'own'::text, 'zero'::text]));
