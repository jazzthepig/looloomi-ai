"""供给拆分 + 新币(11-06):缺总量不编、锁仓钱包数与异常、新币时间戳、宇宙只取最近还有市值的、404 记住不再问、第一次看见的时间不被覆盖。"""
from __future__ import annotations

import asyncio
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.market import cg_supply as cs  # noqa: E402

UNI = {"id": "uniswap", "supply_data": {"total_supply": 894.0, "circulating_supply": 622.0, "non_circulating_supply": 272.0,
                                        "last_updated": "2026-06-15T04:23:07Z"},
       "non_circulating_wallets": [{"address": "0x1", "balance": 272.0, "anomaly": False}, {"address": "0x2", "anomaly": True}]}


def test_supply_row():
    r = cs.supply_row(UNI, "2026-11-06", "t")
    assert r["n_wallets"] == 2 and r["anomaly"] is True and r["non_circulating_supply"] == 272.0 and set(r) == set(cs.WRITES_COLUMNS[cs.SUPPLY_TABLE])
    assert cs.supply_row({"id": "x", "supply_data": {}}, "d", "t") is None and cs.supply_row(None, "d", "t") is None


def test_new_coin_rows():
    rows = cs.new_coin_rows([{"id": "cat", "symbol": "c", "name": "Cat", "activated_at": 1778737128}, {"id": "bad", "activated_at": "x"}], "t")
    assert len(rows) == 1 and rows[0]["activated_at"].startswith("2026-05-14") and set(rows[0]) == set(cs.WRITES_COLUMNS[cs.NEW_TABLE])


def test_pick_and_run_once(monkeypatch):
    today = dt.date(2026, 11, 6)
    uni = [{"coin_id": "uniswap", "last_d": "2026-11-05", "last_mcap": 5}, {"coin_id": "dead", "last_d": "2026-01-01", "last_mcap": 9},
           {"coin_id": "nob", "last_d": "2026-11-05", "last_mcap": 1}]
    cs._NO_BREAKDOWN.clear()
    assert cs.pick(uni, today) == ["uniswap", "nob"]

    async def fetch(path, params=None):
        if path == "/coins/list/new":
            return [{"id": "cat", "symbol": "c", "name": "Cat", "activated_at": 1778737128}, {"id": "old", "activated_at": 1778737000}]
        return UNI if "uniswap" in path else None

    async def read(t, params):
        return uni if t == cs.UNIVERSE_VIEW else [{"coin_id": "old"}]

    out: dict = {}

    async def upsert(t, rows, on_conflict=None):
        out.setdefault(t, []).extend(rows)
        return True

    r = asyncio.run(cs.run_once(now=dt.datetime(2026, 11, 6, tzinfo=dt.timezone.utc), fetch=fetch, read=read, upsert=upsert))
    assert r["ok"] and r["supply_rows"] == 1 and r["no_breakdown"] == 1
    assert [x["coin_id"] for x in out[cs.NEW_TABLE]] == ["cat"], "已见过的新币不重写 first_seen_at"
    assert "nob" in cs._NO_BREAKDOWN and cs.pick(uni, today) == ["uniswap"]


def test_wiring():
    assert "async def _cg_supply_loop" in (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    mig = (ROOT / "migrations/2026-11-06_cg_supply.sql").read_text(encoding="utf-8")
    assert all(c in mig for t in cs.WRITES_TABLES for c in cs.WRITES_COLUMNS[t])


def test_categories_snapshot():
    from src.data.market import cg_categories as cc
    rows = cc.rows_from([{"id": "layer-1", "name": "Layer 1 (L1)", "market_cap": 2.1e12, "market_cap_change_24h": -0.5, "volume_24h": 4e10,
                          "top_3_coins_id": ["bitcoin", "ethereum", "binancecoin"]},
                         {"id": "tiny", "market_cap": 10}, {"id": None, "market_cap": 1e9}], "2026-11-06", "t")
    assert len(rows) == 1 and rows[0]["top3"] == ["bitcoin", "ethereum", "binancecoin"] and set(rows[0]) == set(cc.WRITES_COLUMNS[cc.TABLE])
    mig = (ROOT / "migrations/2026-11-06_cg_supply.sql").read_text(encoding="utf-8")
    assert all(c in mig for c in cc.WRITES_COLUMNS[cc.TABLE])


def test_property_one_snapshot_per_coin_per_day():
    """**性质** (S-979):同一天第二轮不再问任何已经有快照的币;调用次数 = 还没有快照的币数 + 1(新币列表)。

    起因:每一轮把 300 个币重问一遍、覆盖当天那行,而循环每次重启都重跑 ⇒ 12-08 成功 6 轮 ≈ 1,800 次调用换 301 行,
    当天那行记下的是哪一刻还取决于重启了几次。
    """
    import random
    rng = random.Random(979)
    now = dt.datetime(2026, 12, 9, 10, tzinfo=dt.timezone.utc)
    for _ in range(60):
        cs._NO_BREAKDOWN.clear()
        ids = [f"c{i}" for i in range(rng.randint(1, 40))]
        uni = [{"coin_id": c, "last_d": "2026-12-08", "last_mcap": rng.random()} for c in ids]
        nob = set(rng.sample(ids, rng.randint(0, len(ids) // 3)))            # 没有拆分的(404)
        stored: dict = {}
        asked: list = []

        async def fetch(path, params=None):
            if path == "/coins/list/new":
                return []
            c = path.split("/")[2]
            asked.append(c)
            return None if c in nob else {"id": c, "supply_data": {"total_supply": 10.0, "circulating_supply": 6.0, "non_circulating_supply": 4.0}}

        async def read(t, params):
            if t == cs.UNIVERSE_VIEW:
                return uni
            if t == cs.SUPPLY_TABLE:
                return [{"coin_id": c} for (d, c) in stored if params["d"] == f"eq.{d}"]
            return []

        async def upsert(t, rows, on_conflict=None):
            for r in rows:
                if t == cs.SUPPLY_TABLE:
                    stored[(r["d"], r["coin_id"])] = r
            return True

        r1 = asyncio.run(cs.run_once(now=now, fetch=fetch, read=read, upsert=upsert))
        assert sorted(asked) == sorted(ids) and r1["supply_rows"] == len(ids) - len(nob)
        asked.clear()
        cs._NO_BREAKDOWN.clear()                                              # 重启:本进程的记忆没了
        r2 = asyncio.run(cs.run_once(now=now + dt.timedelta(hours=2), fetch=fetch, read=read, upsert=upsert))
        assert sorted(asked) == sorted(nob), "重启后只会再问没有拆分的那几个(库里没有它们的行)"
        assert r2["supply_rows"] == 0 and (r2["ok"] or len(nob) == len(ids))
        snap = dict(stored)
        asked.clear()
        r3 = asyncio.run(cs.run_once(now=now + dt.timedelta(hours=4), fetch=fetch, read=read, upsert=upsert))
        assert asked == [] or set(asked) <= nob
        assert stored == snap, "当天的快照不被后来的轮次改写"
        asked.clear()
        cs._NO_BREAKDOWN.clear()
        asyncio.run(cs.run_once(now=now + dt.timedelta(days=1), fetch=fetch, read=read, upsert=upsert))
        assert sorted(asked) == sorted(ids), "过了零点,每个币重新问一次"
    cs._NO_BREAKDOWN.clear()

