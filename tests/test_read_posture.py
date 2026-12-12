"""读权限姿态的常设检查(S-983):清单与库对不上当天就红;读不到不是通过;迁移与代码说同一件事。"""
import asyncio
import random
from pathlib import Path

from src.data.ops import read_posture as rp

ROOT = Path(__file__).resolve().parents[1]


def _rows(rng, n=40):
    out = []
    for i in range(n):
        kind = rng.choice(["r", "r", "r", "v", "m", "p"])
        rls = True if kind in ("v", "m") else rng.random() > 0.1
        out.append({"name": f"t{i}", "kind": kind, "rls": False if kind in ("v", "m") else rls,
                    "anon_readable": rng.random() > 0.5})
    return out


def test_property_ok_iff_nothing_is_open_beyond_the_list():
    """**性质**:ok ⇔(没有不开 RLS 的表)且(匿名读得到的 ⊆ 清单 ∪ 例外)且(每个例外都还读得到)。
    视图 / 物化视图不开 RLS 不算缺口;清单里有而库里读不到的只列出、不算问题。读不到(None / 空)永远不 ok。"""
    rng = random.Random(983)
    for bad in (None, [], {}, "x"):
        assert rp.judge(bad, frozenset())["ok"] is False
    for _ in range(400):
        rows = _rows(rng, rng.randint(1, 60))
        names = [r["name"] for r in rows]
        allow = frozenset(rng.sample(names, rng.randint(0, len(names))) + ["only_in_list"])
        exc = {n: "why" for n in rng.sample(names, rng.randint(0, min(2, len(names))))}
        r = rp.judge(rows, allow, exc, closed=False)
        no_rls = sorted(x["name"] for x in rows if x["kind"] in ("r", "p") and not x["rls"])
        readable = {x["name"] for x in rows if x["anon_readable"]}
        extra = sorted(readable - allow - set(exc))
        stale = sorted(set(exc) - readable)
        assert r["ok"] == (not no_rls and not extra and not stale), (r, no_rls, extra, stale)
        assert r["no_rls"] == no_rls[:rp.MAX_LISTED] and r["readable_not_in_allowlist"] == extra[:rp.MAX_LISTED]
        assert r["stale_exceptions"] == stale and r["allowlist_only"] == sorted(allow - readable)[:rp.MAX_LISTED]
        if not r["ok"]:
            assert all(n in r["why"] for n in (no_rls[:1] + extra[:1] + stale[:1]))


def test_the_shape_that_started_it_is_caught():
    """11-03 → 12-09 的那个形状:一张表没开 RLS、匿名读得到、不在清单里。"""
    rows = [{"name": "ohlcv_daily", "kind": "r", "rls": True, "anon_readable": True},
            {"name": "weekly_letters", "kind": "r", "rls": False, "anon_readable": True},
            {"name": "clients", "kind": "r", "rls": True, "anon_readable": False}]
    r = rp.judge(rows, frozenset({"ohlcv_daily"}), {}, closed=False)
    assert not r["ok"] and r["no_rls"] == ["weekly_letters"] and r["readable_not_in_allowlist"] == ["weekly_letters"]
    assert "weekly_letters" in r["why"]
    assert rp.judge(rows[:1] + rows[2:], frozenset({"ohlcv_daily"}), {}, closed=False)["ok"]


def test_property_after_close_anything_anon_can_read_is_a_problem():
    """12-12(S-1008)关掉匿名读之后的性质:ok ⇔(没有不开 RLS 的表)且(匿名读得到的 ⊆ 例外)且(例外都还读得到)。
    清单不再算放行 —— 清单里的对象匿名读得到,同样是问题。"""
    rng = random.Random(1008)
    for _ in range(400):
        rows = _rows(rng, rng.randint(1, 60))
        names = [r["name"] for r in rows]
        allow = frozenset(rng.sample(names, rng.randint(0, len(names))))
        exc = {n: "why" for n in rng.sample(names, rng.randint(0, min(2, len(names))))}
        r = rp.judge(rows, allow, exc, closed=True)
        no_rls = [x["name"] for x in rows if x["kind"] in ("r", "p") and not x["rls"]]
        readable = {x["name"] for x in rows if x["anon_readable"]}
        assert r["ok"] == (not no_rls and readable <= set(exc) and set(exc) <= readable)
    assert rp.ANON_CLOSED is True and rp.DB_ONLY == {}, "关了就不留例外"
    open_row = [{"name": "ohlcv_daily", "kind": "r", "rls": True, "anon_readable": True}]
    assert not rp.judge(open_row, frozenset({"ohlcv_daily"}), {})["ok"], "清单里的也不许匿名读"


def test_the_allowlist_is_the_one_the_lane_route_serves_and_exceptions_have_reasons():
    from src.api.routers import lane_read as lr
    assert rp.allowlist() == lr.ALLOW
    assert all(isinstance(v, str) and len(v) > 10 for v in rp.DB_ONLY.values())
    assert not (set(rp.DB_ONLY) & lr.ALLOW), "例外 = 清单之外的;进了清单就从例外里撤掉"
    assert "weekly_letters" not in lr.ALLOW and "webhook_subscriptions" not in lr.ALLOW


def test_migrations_close_the_gap_and_define_the_function():
    a = (ROOT / "migrations" / "2026-12-09_weekly_letters_rls.sql").read_text(encoding="utf-8")
    assert "alter table public.weekly_letters enable row level security" in a
    assert "revoke all on public.weekly_letters from anon, authenticated" in a
    b = (ROOT / "migrations" / "2026-12-09_read_posture.sql").read_text(encoding="utf-8")
    assert "create or replace function public.read_posture()" in b and "<> 'false'" in b, "恒假的策略不算读得到"
    assert "from public, anon, authenticated" in b and "to service_role" in b


def test_run_once_and_the_loop(monkeypatch):
    import src.api.store as store
    import src.data.vector.market_state_writer as msw

    async def rpc(fn, payload=None):
        assert fn == "read_posture"
        return [{"name": n, "kind": "r", "rls": True, "anon_readable": False} for n in sorted(rp.allowlist())[:5]] + \
               [{"name": "funding_daily", "kind": "r", "rls": True, "anon_readable": False}]

    class _RD:
        ok, rows, reason = True, [], None

    async def sb_get(table, params):
        assert table == "data_access_log"
        return _RD()

    monkeypatch.setattr(store, "supabase_rpc", rpc)
    monkeypatch.setattr(msw, "_sb_get", sb_get)
    r = asyncio.run(rp.run_once())
    assert r["ok"] and r["named_reads_7d"] is False

    async def rpc_none(fn, payload=None):
        return None
    monkeypatch.setattr(store, "supabase_rpc", rpc_none)
    assert asyncio.run(rp.run_once())["ok"] is False

    main = (ROOT / "src" / "api" / "main.py").read_text(encoding="utf-8")
    assert "async def _read_posture_loop" in main and "_asyncio.create_task(_read_posture_loop())" in main
    seg = main[main.index("async def _read_posture_loop"):]
    seg = seg[:seg.index("@app.on_event")]
    assert "_record_loop_attempt" in seg and "readable_not_in_allowlist" in seg and "_beat(" in seg
