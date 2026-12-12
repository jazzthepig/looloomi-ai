"""情景台账按收盘结算:下架的币只在 coingecko_pro_ohlc 里有日线 —— 前两个源没有时用它;前两个源有时优先级不变。"""
from __future__ import annotations

import asyncio

import src.data.evaluation.scenario_ledger as SL
import src.data.style.header as hdr


def _with(monkeypatch, have: dict):
    seen = []

    async def read_all(table, params):
        assert table == "ohlcv_daily"
        src = params["source"][3:]
        seen.append(src)
        v = have.get(src)
        return [{"close": v}] if v is not None else []

    monkeypatch.setattr(hdr, "_read_all", read_all)
    return seen


def test_a_delisted_coin_settles_from_the_source_that_still_has_it(monkeypatch):
    seen = _with(monkeypatch, {"coingecko_pro_ohlc": 0.00962707})
    assert asyncio.run(SL._value("close", "BOND", "2026-12-08")) == 0.00962707
    assert seen == ["binance_hist", "eodhd", "coingecko_pro_ohlc"]


def test_the_first_sources_keep_priority(monkeypatch):
    seen = _with(monkeypatch, {"binance_hist": 100.0, "coingecko_pro_ohlc": 101.0})
    assert asyncio.run(SL._value("close", "BTC", "2026-12-08")) == 100.0 and seen == ["binance_hist"]
    seen = _with(monkeypatch, {"eodhd": 50.0, "coingecko_pro_ohlc": 51.0})
    assert asyncio.run(SL._value("close", "QQQ", "2026-12-08")) == 50.0 and seen == ["binance_hist", "eodhd"]


def test_nowhere_is_still_none(monkeypatch):
    _with(monkeypatch, {})
    assert asyncio.run(SL._value("close", "NOPE", "2026-12-08")) is None
