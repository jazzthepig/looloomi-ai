"""多资产候选腿(11-30,S-940 – S-943):链上有代币化版本的 ETF 纳入每周 2015 起的复权重取 —— 不和别的组撞 key,也真的进了待办。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def test_multi_asset_legs_are_fetched_from_2015_and_do_not_collide():
    from src.data.market.tradfi_history import START, default_todo
    from src.data.universe.world50 import BENCHMARKS, CANDIDATES, MULTI_ASSET, RAIL_EQUITIES
    keys = [c.key for c in MULTI_ASSET]
    assert len(keys) == len(set(keys)) and {"TLT", "TIP", "EEM"} <= set(keys)
    taken = {c.key for c in CANDIDATES} | {c.key for c in BENCHMARKS} | {c.key for c in RAIL_EQUITIES}
    assert not taken & set(keys), taken & set(keys)
    todo = {c.key for c in default_todo()}
    assert set(keys) <= todo
    assert START <= "2015-01-01"
    assert all(c.price_source == "eodhd" and c.code.endswith(".US") for c in MULTI_ASSET)


def test_the_prices_part_reruns_after_the_universe_grew():
    """加了腿就要让 `_world50_history_loop` 的 prices 段重跑一次,否则要等 6 天。"""
    from src.data.universe.world50_data import PART_VERSIONS
    assert PART_VERSIONS["prices"] >= 7
