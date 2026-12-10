"""S-993:信号流在数据源降级时 —— 读不到的读数不出信号、不当成 0,整个接口更不能 500。

12-09 23:07 UTC(Railway 的请求日志):`GET /api/v1/signals` 连着两次 500,`market.py` 第 889 行 `if defi_ratio >= 8`。
当时 CoinGecko 当日额度用完,全局数据来自 CMC 兜底,其中 `defi_to_total_ratio` 固定是 None;`.get(k, 0)` 只在键缺失时给默认值。
于是主数据源一停,对外的信号流跟着停。同一段里还有反过来的毛病:键真的缺失时默认 0,`0 <= 45` 成立,凭空出一条「山寨季」。
"""
from __future__ import annotations

import asyncio
import math
import random
import re

import pytest
from fastapi import BackgroundTasks, Response

from src.api.routers import market

FETCHERS = ("get_fear_greed", "get_top_gainers_losers", "get_defi_overview", "get_stablecoin_overview", "get_top_yields",
            "_official_cis_universe", "_fetch_macro_signals", "get_cg_global", "get_cg_trending", "get_gecko_terminal_pools",
            "get_cg_derivatives")
#: 12-09 23:07 那份:CMC 兜底的形状(`data_layer` 里 source = coinmarketcap 的那个返回)
CMC_FALLBACK = {"data_as_of": None, "btc_dominance": 53.79, "eth_dominance": None, "total_market_cap_usd": 1.86e12,
                "mcap_change_pct_24h": 5.2, "volume_24h_usd": 9.1e10, "defi_market_cap": None, "defi_to_total_ratio": None,
                "active_cryptocurrencies": None, "markets": None, "source": "coinmarketcap"}


def _ids(monkeypatch, **answers) -> set[str]:
    """跑真的 get_signals:点了名的数据源回给定的东西,其余全部读不到。"""
    def stub(name):
        async def f(*a, **k):
            if name not in answers:
                raise RuntimeError("这个数据源这一轮读不到")
            return answers[name]
        return f
    for name in FETCHERS:
        assert hasattr(market, name), f"get_signals 的数据源改名了:{name}"
        monkeypatch.setattr(market, name, stub(name))
    out = asyncio.run(market.get_signals(BackgroundTasks(), Response()))
    assert not any(re.search(r"\b(None|nan|NaN)\b", str(s.get("description")) + str(s.get("logic"))) for s in out["signals"]), "信号文字里出现了没读到的值"
    return {s["id"] for s in out["signals"]}


def test_the_feed_answers_when_coingecko_is_out_and_the_fallback_has_no_defi_share(monkeypatch):
    ids = _ids(monkeypatch, get_cg_global=CMC_FALLBACK)
    assert "cg_mcap_surge" in ids, "兜底里有的读数照常出信号"
    assert "cg_defi_ratio" not in ids and "cg_btc_dom_low" not in ids and "cg_btc_dom_high" not in ids
    assert _ids(monkeypatch) == set(), "所有数据源都读不到 ⇒ 空的信号流,不是 500"


def test_property_a_reading_gives_a_signal_only_when_it_is_a_number_past_its_threshold(monkeypatch):
    rng = random.Random(993)
    rules = {"btc_dominance": (("cg_btc_dom_high", lambda v: v >= 58), ("cg_btc_dom_low", lambda v: v <= 45)),
             "mcap_change_pct_24h": (("cg_mcap_surge", lambda v: v >= 4), ("cg_mcap_crash", lambda v: v <= -4)),
             "defi_to_total_ratio": (("cg_defi_ratio", lambda v: v >= 8),)}
    seen = {"absent": 0, "none": 0, "nan": 0, "number": 0}
    for _ in range(300):
        payload, want = {"source": "x"}, set()
        for key, checks in rules.items():
            kind = rng.choice(["absent", "none", "nan", "number", "number", "number"])
            seen[kind] += 1
            if kind == "absent":
                continue
            v = None if kind == "none" else float("nan") if kind == "nan" else rng.choice([rng.uniform(-10, 70), 0, 4, -4, 8, 45, 58])
            payload[key] = v if kind != "number" or rng.random() < 0.8 else str(v)        # 偶尔是数字字符串
            if kind == "number":
                want |= {sid for sid, ok in checks if ok(float(v))}
        assert _ids(monkeypatch, get_cg_global=payload) == want, payload
    assert min(seen.values()) >= 20


@pytest.mark.parametrize("value, n", [(None, 0), ("abc", 0), (float("nan"), 0), (12, 1), (50, 1), (91, 1), ("35", 1), (35.5, 1)])
def test_fear_and_greed_without_a_reading_emits_nothing(monkeypatch, value, n):
    """读不到 ⇒ 不出;原来拿 50 顶替,落在「中性」档,会出一条编出来的信号。是数(哪怕源头给的是数字字符串)⇒ 正好一条。"""
    cur = {"update_time": "2026-12-10T00:00:00Z"}
    if value is not None:
        cur["value"] = value
    ids = _ids(monkeypatch, get_fear_greed={"current": cur})
    assert len([i for i in ids if i.startswith("fng")]) == n
    assert _ids(monkeypatch, get_fear_greed={"current": {}}) == set() and _ids(monkeypatch, get_fear_greed={}) == set()


def test_a_trending_coin_without_a_rank_is_skipped(monkeypatch):
    sym = sorted(market._STATIC_UNIVERSE)[0]
    coins = [{"symbol": sym, "score": None, "price_change_24h": 3.0}, {"symbol": sym, "price_change_24h": 3.0}]
    assert not any(i.startswith("cg_trend_") for i in _ids(monkeypatch, get_cg_trending=coins))
    ids = _ids(monkeypatch, get_cg_trending=[{"symbol": sym, "score": 0, "price_change_24h": 3.0, "market_cap_rank": 5}])
    assert f"cg_trend_{sym}" in ids


def test_reading_is_none_for_anything_that_is_not_a_finite_number():
    assert [market._reading(x) for x in (None, "", "x", float("nan"), float("inf"), True, [], {})] == [None] * 8
    assert market._reading(3) == 3.0 and market._reading("4.5") == 4.5 and market._reading(-0.0) == 0.0
    assert all(math.isfinite(market._reading(x)) for x in (0, 1e308, -1e-308))
