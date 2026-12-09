"""上游通道序列:分类按关键词发现、加总不补缺、时间戳语义。"""
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from src.data.channels import cg_channels as c


def test_discover_routes_category_ids_by_keyword_once():
    ids = {"stablecoins", "usd-stablecoin", "tokenized-gold", "tokenized-treasury-bills",
           "real-world-assets-rwa", "layer-1", "meme-token"}
    f = c.discover(ids)
    assert f["stablecoin"] == ["stablecoins", "usd-stablecoin"]
    assert f["tokenized"] == ["tokenized-gold", "tokenized-treasury-bills"]
    assert f["rwa"] == ["real-world-assets-rwa"]
    assert sum(len(v) for v in f.values()) == 5


def test_aggregate_sums_members_counts_once_and_never_fills():
    idx = pd.date_range("2026-01-01", periods=3, freq="D")
    mc = pd.DataFrame({"usdt": [100.0, 110.0, np.nan], "usdc": [50.0, np.nan, np.nan]}, index=idx)
    rows = c.aggregate(mc, {"stablecoin/*": ["usdt", "usdc", "usdt"]})
    assert [(r["d"], r["mcap"], r["n_members"]) for r in rows] == [
        ("2026-01-01", 150.0, 2), ("2026-01-02", 110.0, 1)]          # 第三天全缺 ⇒ 不出行,不是 0


def test_global_points_near_midnight_map_to_the_previous_day():
    ms = lambda y, m, d, hh=0, mm=0: int(datetime(y, m, d, hh, mm, tzinfo=timezone.utc).timestamp() * 1000)
    pts = [[ms(2026, 9, 29, 0, 5), 1.0], [ms(2026, 9, 29, 0, 30), 2.0], [ms(2026, 9, 29, 13), 3.0]]
    assert c.daily_points(pts) == {"2026-09-28": 1.0}


def test_run_once_end_to_end_with_fakes(monkeypatch):
    import asyncio
    import src.api.store as store
    import src.data.market.data_layer as dl
    import src.data.style.header as sh
    import src.data.vector.market_state_writer as msw
    ms = lambda d: int(datetime(2026, 9, d, tzinfo=timezone.utc).timestamp() * 1000)

    async def cat_ids():
        return {"stablecoins", "tokenized-treasury-bills", "layer-1"}
    async def cat_markets(cid, n):
        return [{"id": "tether"}, {"id": "usd-coin"}] if cid == "stablecoins" else [{"id": "buidl"}]
    async def chart(coin, a, b, interval=None):
        return {"available": True, "prices": [[ms(1), 1.0], [ms(2), 1.0]], "market_caps": [[ms(1), 10.0], [ms(2), 11.0]]}
    async def gchart(days):
        return {"market_cap": [[ms(1), 3e12], [ms(2), 3.1e12]], "volume": [[ms(1), 1e11]]}
    store_rows = {}
    async def upsert(table, rows, on_conflict=None):
        store_rows.setdefault(table, []).extend(rows)
        class R: ok = True; why = None
        return R()
    class SB:
        def __init__(self, rows): self.ok, self.rows, self.reason = True, rows, None
    async def sb_get(table, params):
        return SB([])
    async def read_all(table, params):
        return [r for r in store_rows.get("cg_coin_mcap_daily", [])]
    monkeypatch.setattr(dl, "get_cg_category_ids", cat_ids)
    monkeypatch.setattr(dl, "get_cg_category_markets", cat_markets)
    monkeypatch.setattr(dl, "get_cg_market_chart_range", chart)
    monkeypatch.setattr(dl, "get_cg_global_market_cap_chart", gchart)
    monkeypatch.setattr(store, "supabase_upsert_table", upsert)
    monkeypatch.setattr(msw, "_sb_get", sb_get)
    monkeypatch.setattr(sh, "_read_all", read_all)
    async def no_sleep(*a, **k):
        return None
    monkeypatch.setattr(c.asyncio, "sleep", no_sleep)
    r = asyncio.run(c.run_once())
    assert r["ok"], r
    ser = store_rows["channel_series_daily"]
    st = [x for x in ser if x["channel"] == "stablecoin" and x["category_id"] == "*"]
    assert {x["d"]: x["mcap"] for x in st} == {"2026-08-31": 20.0, "2026-09-01": 22.0}
    assert any(x["channel"] == "global" and x["category_id"] == "market_cap" for x in ser)


def test_property_a_run_makes_the_rest_of_the_day_free():
    """**性质** (S-979):一轮写完之后,同一天再跑不问任何「已到最后收盘日」的币;过了零点每个币恰好落后一天。

    起因:循环 24 小时一轮,但每次重启都重跑,而每轮把约 685 个成员各问一次、不看库里有什么
    ⇒ 12-08 八次重启 ≈ 5,500 次调用,日额度的三分之一。
    """
    import random
    from datetime import date, timedelta
    rng = random.Random(979)
    for _ in range(200):
        today = date(2026, 1, 1) + timedelta(days=rng.randint(0, 900))
        closed = c.last_closed_day(today)
        assert closed == today - timedelta(days=1)
        coins = [f"coin-{i}" for i in range(rng.randint(1, 60))]
        before = {k: rng.choice([None, closed.isoformat(),
                                 (closed - timedelta(days=rng.randint(1, 40))).isoformat()]) for k in coins}
        due = c.due_coins(before, today)
        assert due == sorted(due) and set(due) <= set(coins)
        assert all(k in due for k in coins if before[k] is None)                       # 没历史 ⇒ 一定问
        assert all(k not in due for k in coins if before[k] == closed.isoformat())     # 已到收盘日 ⇒ 不问
        assert all(k in due for k in coins                                             # 落后 1..3 天 ⇒ 一定问
                   if before[k] and 1 <= (closed - date.fromisoformat(before[k])).days <= c.STALE_AFTER_D)
        # 一轮写完(厂商能给的就是到 closed)⇒ 当天再跑:0 个
        after = {k: closed.isoformat() for k in coins}
        assert c.due_coins(after, today) == []
        # 过了零点 ⇒ 每个币恰好落后一天 ⇒ 全部要问(判据跟着墙上时钟走,不会冻结)
        assert c.due_coins(after, today + timedelta(days=1)) == sorted(coins)


def test_property_a_long_dark_coin_is_asked_once_per_rota_not_never():
    """断更很久的币:任意连续 STALE_REPROBE_EVERY_D 天里**恰好**轮到一次 —— 不是每轮都问,也不是再也不问。"""
    from datetime import date, timedelta
    for i in range(300):
        coin = f"dark-{i}"
        last = "2026-01-01"
        start = date(2026, 3, 1) + timedelta(days=i % 11)
        hits = [bool(c.due_coins({coin: last}, start + timedelta(days=k))) for k in range(c.STALE_REPROBE_EVERY_D)]
        assert sum(hits) == 1, (coin, hits)


def test_run_once_asks_only_the_coins_that_are_behind(monkeypatch):
    """端到端:库里已到最后收盘日的币,这一轮一次 market_chart 都不打;落后的照打。"""
    import asyncio
    from datetime import timedelta
    import src.api.store as store
    import src.data.market.data_layer as dl
    import src.data.style.header as sh
    import src.data.vector.market_state_writer as msw
    today = datetime.now(timezone.utc).date()
    closed = (today - timedelta(days=1)).isoformat()
    behind = (today - timedelta(days=2)).isoformat()
    last = {"tether": closed, "usd-coin": behind, "buidl": closed}
    asked: list[str] = []

    async def cat_ids():
        return {"stablecoins", "tokenized-treasury-bills"}
    async def cat_markets(cid, n):
        return [{"id": "tether"}, {"id": "usd-coin"}] if cid == "stablecoins" else [{"id": "buidl"}]
    async def chart(coin, a, b, interval=None):
        asked.append(coin)
        t0 = int(datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).timestamp() * 1000)
        return {"available": True, "prices": [[t0, 1.0]], "market_caps": [[t0, 5.0]]}
    async def gchart(days):
        return {"market_cap": [], "volume": []}
    async def upsert(table, rows, on_conflict=None):
        class R: ok = True; why = None
        return R()
    class SB:
        def __init__(self, rows): self.ok, self.rows, self.reason = True, rows, None
    reads: list[dict] = []
    async def sb_get(table, params):
        reads.append(params)
        if "d" in params:                                        # 批量:谁已经有最后收盘日那一行
            ids = params["coin_id"][4:-1].split(",")
            return SB([{"coin_id": k} for k in ids if last.get(k) == params["d"][3:]])
        k = params["coin_id"][3:]
        return SB([{"d": last[k]}] if last.get(k) else [])
    async def read_all(table, params):
        return [{"coin_id": k, "d": v, "mcap": 5.0} for k, v in last.items()]
    monkeypatch.setattr(dl, "get_cg_category_ids", cat_ids)
    monkeypatch.setattr(dl, "get_cg_category_markets", cat_markets)
    monkeypatch.setattr(dl, "get_cg_market_chart_range", chart)
    monkeypatch.setattr(dl, "get_cg_global_market_cap_chart", gchart)
    monkeypatch.setattr(store, "supabase_upsert_table", upsert)
    monkeypatch.setattr(msw, "_sb_get", sb_get)
    monkeypatch.setattr(sh, "_read_all", read_all)
    async def no_sleep(*a, **k):
        return None
    monkeypatch.setattr(c.asyncio, "sleep", no_sleep)
    r = asyncio.run(c.run_once())
    assert r["ok"], r
    assert asked == ["usd-coin"], asked
    assert r["asked"] == 1 and r["up_to_date"] == 2 and r["judged_through"] == closed
    # 逐个读「最后一行」只为没到收盘日的那一个 —— 不是三个都读
    assert sum(1 for p in reads if "d" not in p) == 1, reads

