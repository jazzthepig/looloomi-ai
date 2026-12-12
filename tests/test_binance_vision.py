"""T-133 Binance 公开历史档 → 持仓结构日度特征:按列名解析、缺列明说、只收当天的点、缺档记 0 不重取、
最近两天的缺档不落(可能只是还没上传)、回补计划先新后旧并按名字轮转。"""
import asyncio
import datetime as dt
import io
import zipfile

import pytest

from src.data.market import binance_vision as bv

HEADER = ("create_time,symbol,sum_open_interest,sum_open_interest_value,count_toptrader_long_short_ratio,"
          "sum_toptrader_long_short_ratio,count_long_short_ratio,sum_taker_long_short_vol_ratio")


def _zip(lines, header=HEADER):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("BTCUSDT-metrics-2026-10-15.csv", "\n".join([header, *lines]))
    return buf.getvalue()


def test_features_come_from_named_columns_and_only_that_utc_day():
    blob = _zip(["2026-10-14 23:55:00,BTCUSDT,1,1,9,9,9,9",
                 "2026-10-15 00:00:00,BTCUSDT,100,8000000,1.8,1.5,1.7,0.6",
                 "2026-10-15 21:00:00,BTCUSDT,110,8800000,1.9,1.3,1.6,1.4",
                 "2026-10-15 23:55:00,BTCUSDT,120,9600000,2.0,1.1,1.5,1.0"])
    f = bv.daily_features("BTC", "2026-10-15", bv.parse_metrics_zip(blob))
    assert f["n_points"] == 3, "前一天 23:55 那一行不算"
    assert f["oi_close"] == 120 and f["oi_value_close"] == 9_600_000
    assert f["top_pos_ratio_close"] == 1.1 and abs(f["top_pos_ratio_mean"] - (1.5 + 1.3 + 1.1) / 3) < 1e-9
    assert f["top_acct_ratio_close"] == 2.0 and f["global_acct_ratio_close"] == 1.5
    assert abs(f["taker_ratio_mean"] - 1.0) < 1e-9 and abs(f["taker_ratio_last4h"] - 1.2) < 1e-9


def test_a_renamed_column_is_an_error_that_names_it():
    with pytest.raises(ValueError, match="sum_taker_long_short_vol_ratio"):
        bv.parse_metrics_zip(_zip([], header=HEADER.replace("sum_taker_long_short_vol_ratio", "taker_ratio")))


def test_plan_fills_recent_gaps_first_then_backfills_round_robin():
    today = dt.date(2026, 10, 19)
    cov = [{"symbol": "BTC", "target_start": "2020-09-01", "last_d": "2026-10-19", "min_d": "2026-10-10", "max_d": "2026-10-16"},
           {"symbol": "ARB", "target_start": "2023-03-23", "last_d": "2026-10-19", "min_d": None, "max_d": None},
           {"symbol": "OLD", "target_start": "2020-09-01", "last_d": "2021-01-05", "min_d": "2020-09-01", "max_d": "2021-01-05"}]
    p = bv.plan(cov, today, budget=50, chunk=5)
    assert p[:2] == [("BTC", "2026-10-18"), ("BTC", "2026-10-17")], "先补最近缺的,今天(未收完)不取"
    assert ("ARB", "2026-10-18") in p and ("BTC", "2026-10-09") in p, "两名都在往回补"
    assert not any(s == "OLD" for s, _ in p), "已下架且补齐的名字不再取"
    assert len(p) == 50
    full = bv.plan(cov, today, budget=10_000, chunk=5)
    assert ("ARB", "2023-03-23") in full and ("ARB", "2023-03-22") not in full, "不早于上市日"


def test_missing_files_are_recorded_only_when_final(monkeypatch):
    import src.data.market.data_layer as dl

    async def none(kind, pair, day):
        return None
    monkeypatch.setattr(dl, "get_binance_vision_um_daily", none)
    today = dt.date(2026, 10, 19)
    sem = asyncio.Semaphore(1)
    old, _ = asyncio.run(bv._fetch_one("ARB", "2023-03-01", today, sem))
    recent, _ = asyncio.run(bv._fetch_one("BTC", "2026-10-18", today, sem))
    assert old["n_points"] == 0 and old["oi_close"] is None, "早就该有的日子没有文件 ⇒ 记下来,不再重取"
    assert recent is None, "最近两天可能只是还没上传 ⇒ 不落行,下一轮重试"

    async def boom(kind, pair, day):
        raise RuntimeError("HTTP 451")
    monkeypatch.setattr(dl, "get_binance_vision_um_daily", boom)
    row, err = asyncio.run(bv._fetch_one("BTC", "2024-01-01", today, sem))
    assert row is None and "451" in err, "读不到 ≠ 没有"


def test_property_frontier_is_held_only_when_the_directory_says_it_is_not_there():
    """**性质** (S-979):目录里没有昨天的日档 ⇒ 昨天那一天的日档任务全部拿掉,**别的一个都不动**;
    目录里有、或目录没读到 ⇒ 任务原样。

    起因:日档次日 08–10 点 UTC 才传;在那之前每小时把 ~900 个合约的那一天各问一遍(12-09 九轮 × 899 个请求,写 0 行)。
    """
    import random
    from src.data.market.perp_bv_daily import hold_frontier
    rng = random.Random(979)
    yday = "2026-12-08"
    for _ in range(300):
        tasks = []
        for i in range(rng.randint(0, 60)):
            kind = rng.choice(("yday", "older", "month"))
            if kind == "yday":
                tasks.append((f"P{i}USDT", yday, False))
            elif kind == "older":
                tasks.append((f"P{i}USDT", f"2026-12-{rng.randint(1, 7):02d}", False))
            else:
                tasks.append((f"P{i}USDT", "2026-11", True))
        same, waiting = hold_frontier(list(tasks), yday, ["2026-12-07", yday])
        assert same == tasks and waiting is False                       # 目录里有 ⇒ 原样
        same, waiting = hold_frontier(list(tasks), yday, None)
        assert same == tasks and waiting is False                       # 目录没读到 ⇒ 原样(照常取)
        kept, waiting = hold_frontier(list(tasks), yday, ["2026-12-07"])
        assert kept == [t for t in tasks if t[1] != yday]               # 只拿掉昨天的日档,顺序不变
        assert waiting == any(t[1] == yday for t in tasks)
        assert all(t in tasks for t in kept)


def test_run_once_asks_the_directory_once_before_asking_every_pair():
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "src" / "data" / "market" / "perp_bv_daily.py").read_text(encoding="utf-8")
    body = src[src.index("async def run_once"):]
    assert body.index("hold_frontier(tasks, yday") < body.index("asyncio.gather(*[_fetch(")
    assert '"frontier_waiting"' in body

