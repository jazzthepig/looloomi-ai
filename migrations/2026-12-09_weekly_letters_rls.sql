-- 2026-12-09 · weekly_letters:建表迁移(2026-11-03)漏了 RLS —— 公开 schema 里唯一一张没开 RLS 的表(Supabase 安全顾问 rls_disabled_in_public)。
-- 11-13 的可读清单已经把它拿掉(不给 lane 读),但库里 anon 仍有 SELECT 且没有 RLS ⇒ 持 publishable key 可以直接读。此刻 0 行。
-- 写入与读取都走服务端(src/data/ops/weekly_letter.py、/internal/weekly-letter),service_role 不受影响。
alter table public.weekly_letters enable row level security;
revoke all on public.weekly_letters from anon, authenticated;
grant all on public.weekly_letters to service_role;
