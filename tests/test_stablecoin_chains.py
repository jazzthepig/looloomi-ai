"""稳定币按链(11-06;12-03 S-966 扩到 20 条):图表 / 快照解析、只留登记的链、每轮最多回填 6 条链、当天快照覆盖图表点。"""
from __future__ import annotations

import asyncio
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.market import stablecoin_chains as sc  # noqa: E402

NOW = dt.datetime(2026, 11, 6, 12, tzinfo=dt.timezone.utc)
TS = int(dt.datetime(2026, 11, 6, tzinfo=dt.timezone.utc).timestamp())


def test_parsers():
    assert sc.chart_rows([{"date": TS, "totalCirculatingUSD": {"peggedUSD": 5.0}}, {"date": "x"}], "Tron")[0]["chain"] == "Tron"
    snap = sc.snapshot_rows([{"name": "Tron", "totalCirculatingUSD": {"peggedUSD": 9e10}}, {"name": "Monad", "totalCirculatingUSD": {"peggedUSD": 1}}], "2026-11-06")
    assert [r["chain"] for r in snap] == ["Tron"]


def test_backfill_at_most_six_chains_per_run_and_snapshot_wins_same_day():
    """S-966 扩到 20 条链:免费源每轮最多回填 6 条链的历史(BULK_THRESHOLD),缺的下一轮再补;快照一次请求覆盖全部登记的链。"""
    calls, out = [], []

    def get(url):
        calls.append(url)
        if url == sc.SNAPSHOT_API:
            return [{"name": c, "totalCirculatingUSD": {"peggedUSD": 2.0}} for c in sc.CHAINS]
        return [{"date": TS, "totalCirculatingUSD": {"peggedUSD": 1.0}}]

    async def up(t, rows, on_conflict=None):
        out.extend(rows)
        return True

    async def empty(t, p):
        assert p.get("d") == f"eq.{sc.HISTORY_PROBE_D}"
        return []

    r = asyncio.run(sc.run_once(now=NOW, get=get, read=empty, upsert=up))
    assert r["ok"] and len(calls) == sc.BACKFILL_PER_RUN + 1 and len(out) == len(sc.CHAINS)
    assert r["history_missing"] == len(sc.CHAINS) - sc.BACKFILL_PER_RUN and sc.BACKFILL_PER_RUN <= 6
    assert all(x["circulating_usd"] == 2.0 for x in out), "当天快照覆盖图表点"
    calls.clear()

    async def full(t, p):
        return [{"chain": c} for c in sc.CHAINS]

    r = asyncio.run(sc.run_once(now=NOW, get=get, read=full, upsert=up))
    assert calls == [sc.SNAPSHOT_API] and r["history_missing"] == 0, "历史都在 ⇒ 只取快照(一次请求)"
    calls.clear()

    async def most(t, p):
        return [{"chain": c} for c in sc.CHAINS if c not in ("OP Mainnet", "Hyperliquid L1")]

    asyncio.run(sc.run_once(now=NOW, get=get, read=most, upsert=up))
    assert sc.CHART_API.format(chain="OP%20Mainnet") in calls and sc.CHART_API.format(chain="Hyperliquid%20L1") in calls


def test_universe_matches_the_s966_registration():
    assert len(sc.CHAINS) == 20 and set(sc.NATIVE_TOKEN) == set(sc.CHAINS) - {"Base"}
    assert sc.NATIVE_TOKEN["OP Mainnet"] == "OP" and sc.NATIVE_TOKEN["Hyperliquid L1"] == "HYPE"


def test_wiring():
    assert "async def _stablecoin_chains_loop" in (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    mig = (ROOT / "migrations/2026-11-06_stablecoin_chain_daily.sql").read_text(encoding="utf-8")
    assert all(c in mig for c in sc.WRITES_COLUMNS[sc.TABLE])
