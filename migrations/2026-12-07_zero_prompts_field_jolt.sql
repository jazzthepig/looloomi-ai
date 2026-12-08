-- 2026-12-07 · ⓪ 提醒加一类 `field_jolt`(S-974 → S-971):整个场或因子维的 5 天速度 ≥ 自己历史的 95 分位,一段剧烈只发一次。
-- 只放宽 kind 的取值,不动别的列。代码上线之前先跑(否则那一批提醒整批写不进)。
alter table public.zero_prompts drop constraint if exists zero_prompts_kind_check;
alter table public.zero_prompts add constraint zero_prompts_kind_check
  check (kind = any (array['checklist_diverge'::text, 't370_trigger'::text, 'narrative_cause'::text, 'call_expiring'::text,
                           'field_jolt'::text]));
