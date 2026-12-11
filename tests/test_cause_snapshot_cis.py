"""S-1005:「因」的快照要带上写下那一刻的 CIS 三列。两个写函数一直支持,两个调用点从来没传 —— 3,411 行全空。"""
from __future__ import annotations

import asyncio
import inspect

import src.api.main as M
import src.data.cis.cause_persistence as CP

UNIVERSE = [{"symbol": "AAA", "cis_score": 61.5, "signal": "OUTPERFORM", "macro_regime": "RISK_OFF"},
            {"symbol": "bbb", "cis_score": 40.0, "signal": "UNDERPERFORM", "macro_regime": "RISK_OFF"}]


def _capture(monkeypatch):
    got: list[dict] = []

    async def post(table, rows, on_conflict=None):
        assert table == "cause_snapshots_daily" and on_conflict == "snapshot_date,symbol"
        got.extend(rows)
        return len(rows)

    monkeypatch.setattr(CP, "_post_table", post)
    return got


def test_both_writers_carry_the_cis_columns_when_given_the_universe(monkeypatch):
    got = _capture(monkeypatch)
    asyncio.run(CP.persist_forward_supply_daily({"AAA": {"forward_supply_risk": 0.7}, "BBB": {"forward_supply_risk": 0.1}, "ZZZ": {}}, UNIVERSE))
    asyncio.run(CP.persist_positioning_daily({"AAA": {"positioning_pressure": 0.2}}, UNIVERSE))
    by = {(r["symbol"], "forward_supply_risk" in r): r for r in got}
    assert by[("AAA", True)]["cis_score"] == 61.5 and by[("AAA", True)]["signal"] == "OUTPERFORM" and by[("AAA", True)]["macro_regime"] == "RISK_OFF"
    assert by[("BBB", True)]["cis_score"] == 40.0, "宇宙里的符号大小写不该挡住对上"
    assert by[("ZZZ", True)]["cis_score"] is None, "宇宙里没有的币:留空,不编"
    assert by[("AAA", False)]["cis_score"] == 61.5, "两个写函数落在同一行上 —— 只有一个带,后写的会把它抹成空"


def test_without_the_universe_the_columns_stay_empty_rather_than_invented(monkeypatch):
    got = _capture(monkeypatch)
    asyncio.run(CP.persist_forward_supply_daily({"AAA": {"forward_supply_risk": 0.7}}))
    assert got and got[0]["cis_score"] is None and got[0]["signal"] is None


def test_both_call_sites_pass_the_universe():
    src = inspect.getsource(M)
    assert src.count("persist_forward_supply_daily(m, await _cause_cis_universe())") == 1
    assert src.count("persist_positioning_daily(m, await _cause_cis_universe())") == 1
    assert "persist_forward_supply_daily(m)" not in src and "persist_positioning_daily(m)" not in src


def test_an_unreadable_universe_does_not_stop_the_snapshot(monkeypatch):
    import src.api.routers.cis as cis_router

    async def boom(*a, **k):
        raise RuntimeError("universe down")

    monkeypatch.setattr(cis_router, "get_cis_universe", boom)
    assert asyncio.run(M._cause_cis_universe()) is None


def test_the_narrative_snapshot_carries_the_regime(monkeypatch):
    """narrative_snapshots.macro_regime 2,664 行全空:写函数有 regime 参数,调用点没传(S-1005)。"""
    got: list[dict] = []

    async def post(table, rows, on_conflict=None):
        assert table == "narrative_snapshots"
        got.extend(rows)
        return len(rows)

    monkeypatch.setattr(CP, "_post_table", post)
    asyncio.run(CP.persist_narrative_daily({"BTC": {"nma": 0.4}}, regime="RISK_OFF"))
    assert got and got[0]["macro_regime"] == "RISK_OFF"
    src = inspect.getsource(M)
    assert src.count("persist_narrative_daily(_nmap, regime=await _official_regime())") == 1


def test_an_unreadable_regime_is_none_not_a_guess(monkeypatch):
    import src.api.routers.cis as cis_router

    async def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(cis_router, "get_cis_universe", boom)
    assert asyncio.run(M._official_regime()) is None

