"""匿名读关了就保持关着(2026-12-12 UTC,Jazz「好的 关掉」;台账 S-1008)。

库里的门由 `read_posture` 循环每天对一次(匿名读得到任何东西 = 红),体检 `system_health()->'anon_exposure'` 三个数应当都是 0。
这里守文件:**关门之后写的迁移,不许再给 anon / authenticated 开读、开执行** —— 12-12 之前的 125 条 `lane_read ... to anon`
就是一条一条迁移加出来的,每条都有理由,加在一起就是整个库对 publishable key 敞开。研究读者走 `/lane` 具名入口(服务端代读)。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLOSE = "2026-12-12_close_anon_read.sql"
_OPEN_TO = re.compile(r"\bto\s+(?:[a-z_]+\s*,\s*)*(anon|authenticated|public)\b", re.I)


def _statements(sql: str) -> list[str]:
    sql = re.sub(r"--[^\n]*", "", sql)
    return [s.strip() for s in sql.split(";") if s.strip()]


def opens_to_anon(sql: str) -> list[str]:
    """纯函数。一份迁移里给 anon / authenticated / public 开门的语句(建策略、授权)。"""
    bad = []
    for st in _statements(sql):
        low = " ".join(st.lower().split())
        if low.startswith("create policy") and (_OPEN_TO.search(low) or " to " not in low):
            bad.append(st[:120])        # 不写 TO = 给 PUBLIC(Postgres 默认,常被记错)
        elif low.startswith("grant ") and _OPEN_TO.search(low):
            bad.append(st[:120])
    return bad


def test_the_detector_itself():
    assert opens_to_anon("create policy lane_read on public.x for select to anon using (true);")
    assert opens_to_anon("create policy p on public.x for select using (true);"), "没写 TO 就是 PUBLIC"
    assert opens_to_anon("grant select on public.x to anon, authenticated;")
    assert opens_to_anon("grant execute on function public.f() to public;")
    assert not opens_to_anon("grant execute on function public.f() to service_role;")
    assert not opens_to_anon("revoke all on public.x from anon, authenticated;")
    assert not opens_to_anon("create policy svc on public.x for all to service_role using (true);")
    assert not opens_to_anon("-- create policy lane_read on public.x for select to anon using (true);")


def test_no_migration_after_the_close_reopens_anon():
    files = sorted(p for p in (ROOT / "migrations").glob("*.sql") if p.name[:10] >= CLOSE[:10] and p.name != CLOSE)
    bad = {p.name: opens_to_anon(p.read_text(encoding="utf-8")) for p in files}
    bad = {k: v for k, v in bad.items() if v}
    assert not bad, f"关门之后的迁移又给匿名开了门:{bad}"


def test_the_close_migration_does_the_three_things():
    sql = (ROOT / "migrations" / CLOSE).read_text(encoding="utf-8").lower()
    assert "drop policy" in sql and "revoke all on all tables in schema public from anon, authenticated" in sql
    assert "revoke execute on routine" in sql and "from public, anon, authenticated" in sql
    assert "alter default privileges" in sql and "'anon_exposure'" in sql
    from src.data.ops import read_posture as rp
    assert rp.ANON_CLOSED is True and rp.DB_ONLY == {}
