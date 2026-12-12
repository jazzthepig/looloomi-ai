-- 2026-12-09 · 读权限姿态的常设检查(`src/data/ops/read_posture.py`,循环 `_read_posture_loop`)。
-- 公开 schema 里每个关系一行:有没有开 RLS、匿名(publishable key)实际上读不读得到。
-- 「实际读得到」= anon 有 SELECT 权限,并且:是视图 / 物化视图,或没开 RLS,或有一条对 anon / public 生效、条件不是恒假的 SELECT 策略。
-- 起因:weekly_letters 的建表迁移(11-03)漏了 RLS,11-13 的可读清单把它拿掉了而库里一直开着 —— 五个星期没人看见,
-- 是 12-09 翻 Supabase 安全顾问翻出来的。清单(src/api/lane_read_allowlist.json)与库必须说同一件事。
create or replace function public.read_posture()
returns table(name text, kind text, rls boolean, anon_readable boolean)
language sql stable set search_path = '' as $$
  select c.relname::text, c.relkind::text, c.relrowsecurity,
         (has_table_privilege('anon', c.oid, 'SELECT')
          and (c.relkind in ('v', 'm') or not c.relrowsecurity
               or exists (select 1 from pg_catalog.pg_policy p
                           where p.polrelid = c.oid and p.polpermissive and p.polcmd in ('r', '*')
                             and (p.polroles = '{0}' or 'anon'::regrole = any (p.polroles))
                             and coalesce(pg_catalog.pg_get_expr(p.polqual, p.polrelid), 'true') <> 'false')))
    from pg_catalog.pg_class c
   where c.relnamespace = 'public'::regnamespace and c.relkind in ('r', 'p', 'v', 'm')
   order by 1
$$;
revoke all on function public.read_posture() from public, anon, authenticated;
grant execute on function public.read_posture() to service_role;
