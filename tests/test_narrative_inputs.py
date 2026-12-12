"""S-999:叙事层的两个输入。

日志读得清之后(S-994)看到的:CryptoPanic 的 RSS 已经是 410 Gone,而每个周期每个币各自去撞一次(熔断只认 429);
LDO / INJ / TIA / ONDO 被拿小写符号当 CoinGecko id 去问,四个都是 404,社区数据从来没取到过。
这里钉住:一次失败这一轮只问一次;符号 → id 只有一个出处,查不到就不问。
"""
from __future__ import annotations

import asyncio
import random
import time

import httpx
import pytest

from src.data.cis.cis_provider import ASSETS_CONFIG
from src.data.narrative import narrative_engine as ne
from src.data.narrative import social_collector as sc


class _Feed:
    """假的 RSS 源:按脚本回状态码,数被问了几次。"""

    def __init__(self):
        self.calls, self.status = 0, 410

    async def get(self, url, timeout=None):
        self.calls += 1
        await asyncio.sleep(0)                       # 真的网络请求会让出事件循环;不让出就看不见并发的问题
        req = httpx.Request("GET", url)
        if self.status == 200:
            return httpx.Response(200, text="<rss><title><![CDATA[rally on approval]]></title></rss>", request=req)
        return httpx.Response(self.status, text="gone", request=req)


@pytest.fixture
def feed(monkeypatch):
    f = _Feed()
    clock = {"t": 1_800_000_000.0}
    monkeypatch.setattr(sc, "_get_misc_client", lambda: f)
    monkeypatch.setattr(time, "time", lambda: clock["t"])
    monkeypatch.setattr(sc, "_FEED_CACHE", {"xml": None, "ts": 0.0})
    monkeypatch.setattr(sc, "_FEED_BREAKER", {"until": 0.0})
    monkeypatch.setattr(sc, "_cache", {})
    f.clock = clock
    return f


def test_a_dead_feed_is_asked_once_per_round_not_once_per_asset(feed):
    """12-10 线上:`410 Gone` 每个周期几十行。一个币失败之后,这一轮其余的币共用这一次失败。"""
    coins = [f"coin-{i}" for i in range(58)]
    out = [asyncio.run(sc.fetch_news_sentiment(c)) for c in coins]
    assert feed.calls == 1, f"58 个币问了 {feed.calls} 次同一个已经不存在的地址"
    assert all(o["data_status"] == "feed_unavailable" and o["total_count"] == 0 for o in out), "读不到要说读不到"
    feed.clock["t"] += 3600                                           # 一小时后的下一轮:410 的闸是一天
    sc._cache.clear()
    asyncio.run(sc.fetch_news_sentiment("coin-1"))
    assert feed.calls == 1
    feed.clock["t"] += sc._FEED_GONE_COOLDOWN_S                        # 一天后再问一次,看它回没回来
    sc._cache.clear()
    asyncio.run(sc.fetch_news_sentiment("coin-1"))
    assert feed.calls == 2


@pytest.mark.parametrize("status", [410, 500, 429, 200])
def test_assets_arriving_at_the_same_moment_share_one_request(feed, status):
    """上线后第一轮(12-10 11:07:36)同一秒 16 行 410:叙事那一批是并发的,谁都还没抓完,缓存空、闸没开,各抓各的。
    一个接一个调用的测试看不见这个 —— 我上一版的测试就是那样写的,所以它是绿的而线上不是。"""
    feed.status = status

    async def one_round():
        return await asyncio.gather(*[sc.fetch_news_sentiment(f"coin-{i}") for i in range(58)])
    out = asyncio.run(one_round())
    assert feed.calls == 1, f"58 个同时到的调用发了 {feed.calls} 次请求(状态 {status})"
    if status == 200:
        assert all(o["total_count"] >= 1 for o in out)
    else:
        assert all(o.get("data_status") == "feed_unavailable" for o in out)
    asyncio.run(one_round())                         # 紧接着的下一轮(另一个事件循环):缓存 / 闸还在,一次都不问
    assert feed.calls == 1


def test_an_ordinary_failure_cools_down_for_minutes_and_a_success_is_cached(feed):
    feed.status = 500
    for c in ("a", "b", "c"):
        asyncio.run(sc.fetch_news_sentiment(c))
    assert feed.calls == 1
    feed.clock["t"] += sc._FEED_COOLDOWN_S + 1
    feed.status = 200
    sc._cache.clear()
    got = [asyncio.run(sc.fetch_news_sentiment(c)) for c in ("a", "b", "c")]
    assert feed.calls == 2 and all(g["total_count"] >= 1 and "data_status" not in g for g in got), "恢复之后全体共用一次成功的抓取"
    feed.status = 429
    feed.clock["t"] += sc._FEED_TTL_S + 1
    sc._cache.clear()
    asyncio.run(sc.fetch_news_sentiment("a"))
    asyncio.run(sc.fetch_news_sentiment("b"))
    assert feed.calls == 3, "429 仍然只问一次(S-145)"


def test_property_however_the_feed_behaves_it_is_asked_at_most_once_per_window(feed):
    rng = random.Random(999)
    for _ in range(200):
        feed.status = rng.choice([200, 410, 404, 500, 429, 503])
        before, t0 = feed.calls, feed.clock["t"]
        until_before = sc._FEED_BREAKER["until"]
        fresh = sc._FEED_CACHE["xml"] is not None and (t0 - sc._FEED_CACHE["ts"]) < sc._FEED_TTL_S
        for c in range(rng.randint(1, 30)):
            sc._cache.clear()
            asyncio.run(sc.fetch_news_sentiment(f"c{c}"))
        asked = feed.calls - before
        assert asked <= 1, f"同一时刻的一轮问了 {asked} 次(状态 {feed.status})"
        if fresh or t0 < until_before:
            assert asked == 0, "缓存还新、或闸还没到点 ⇒ 一次都不问"
        feed.clock["t"] += rng.choice([1, 60, 301, 601, 3600, 86401])


def test_every_symbol_resolves_through_the_one_asset_configuration():
    with_id = {s: c["coingecko"] for s, c in ASSETS_CONFIG.items() if c.get("coingecko")}
    assert len(with_id) >= 20
    for sym, cid in with_id.items():
        assert sc.cg_id(sym) == cid and sc.cg_id(sym.lower()) == cid, sym
    assert (sc.cg_id("LDO"), sc.cg_id("INJ"), sc.cg_id("TIA"), sc.cg_id("ONDO")) == ("lido-dao", "injective-protocol", "celestia", "ondo-finance")
    assert sc.cg_id("MKR") == "maker", "已下架的符号只认旧表里写明的"
    assert sc.cg_id("NOT_A_COIN") is None and sc.cg_id("") is None and sc.cg_id("SPY") is None, "查不到就是 None,不拿小写的符号去猜"


def test_the_narrative_batch_asks_with_the_canonical_ids_and_skips_what_it_cannot_name():
    asked: list[str] = []

    class Social:
        @staticmethod
        async def get_social_signals(coin_id):
            asked.append(coin_id)
            return {"coin_id": coin_id, "social_score": 60.0, "twitter_score": 40.0, "reddit_score": 30.0, "news_sentiment": 50.0}

        @staticmethod
        async def get_google_trend_score(keyword, days=7):
            return {"trend_score": 55.0}

    class Orderflow:
        @staticmethod
        async def batch_orderflow(symbols):
            return {s: {"bid_imbalance": 0.1, "divergence_pct": 0.0} for s in symbols}

    out = asyncio.run(ne.batch_narrative_signals(["LDO", "INJ", "TIA", "ONDO", "BTC", "NOT_A_COIN"], Social, Orderflow))
    assert sorted(asked) == sorted(["lido-dao", "injective-protocol", "celestia", "ondo-finance", "bitcoin"]), asked
    assert sorted(out) == ["BTC", "INJ", "LDO", "ONDO", "TIA"], "没有 id 的符号这一轮不算,也不去问"
    src = (__import__("pathlib").Path(ne.__file__)).read_text(encoding="utf-8")
    assert ".lower()" not in src[src.index("async def batch_narrative_signals"):src.index("signals = {}", src.index("async def batch_narrative_signals"))], "批量入口里不许再有「小写符号当 id」"
