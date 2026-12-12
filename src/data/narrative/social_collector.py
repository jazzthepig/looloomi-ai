"""
Narrative Data Collectors — Social, Orderflow, Trend
Collects narrative signals from multiple free sources:
  - CoinGecko community_data (Twitter/Reddit/Facebook/GitHub)
  - CryptoPanic RSS news aggregator
  - Binance orderbook depth (already in data_layer.py)

Author: CometCloud Intelligence
"""

import json
import time
import asyncio
import logging
import httpx
from datetime import datetime, timezone, timedelta
from typing import Optional

_logger = logging.getLogger(__name__)

# ── Clients ────────────────────────────────────────────────────────────────────

#: ⚠️ S-895 阶段 5:本文件**不再持有 CG client** —— CoinGecko 的取数收敛到
#: `data_layer.get_cg_coin_payload` 一处(`/coins/{id}` 那一族端点只有一条活路),
#: 本文件只做**消费**(社区数据那一层)。留着 client 就是留着第二条活路。
_misc_client: httpx.AsyncClient | None = None

_POOL_LIMITS = httpx.Limits(max_connections=20, max_keepalive_connections=10)

def _get_misc_client() -> httpx.AsyncClient:
    global _misc_client
    if _misc_client is None or _misc_client.is_closed:
        _misc_client = httpx.AsyncClient(timeout=10, limits=_POOL_LIMITS)
    return _misc_client

# ── Simple in-memory TTL cache ───────────────────────────────────────────────

_cache: dict = {}

def _cache_get(key: str, ttl: int = 300):
    if key in _cache:
        val, ts = _cache[key]
        if time.time() - ts < ttl:
            return val
    return None

def _cache_set(key: str, val):
    _cache[key] = (val, time.time())
    return val


# ── CoinGecko community data ───────────────────────────────────────────────────

async def fetch_cg_community_data(coin_id: str) -> dict:
    """
    Fetch community metrics from CoinGecko.
    Fields: twitter_followers, telegram_channel_users, reddit_subscribers,
            facebook_likes, github_stars, etc.
    Cache TTL: 600s (10 minutes)

    S-895 阶段 5:取数走 `data_layer.get_cg_coin_payload` —— `/coins/{id}`
    这一族端点**只有一条活路**:本文件与「开发者数据」「分类」共用同一份
    响应(并集参数)。⇒ 本文件**不再自己持有 CG client**。
    ⚠ community_data is a FIELD inside /coins/{id}, NOT a /community_data
    sub-route (that 404s on every tier).
    ⚠ CG deprecated the social-media fields (twitter/telegram/facebook = null);
    the LIVE, real signals on this endpoint are developer_data +
    sentiment_votes_up_percentage.
    """
    key = f"cg_community:{coin_id}"
    cached = _cache_get(key, ttl=600)
    if cached:
        return cached

    try:
        from src.data.market.data_layer import get_cg_coin_payload
        data = await get_cg_coin_payload(coin_id)
        cd = data.get("community_data", {}) or {}
        dd = data.get("developer_data", {}) or {}

        result = {
            "coin_id":            coin_id,
            # live developer momentum (the alive signal)
            "github_stars":       dd.get("stars", 0) or 0,
            "github_forks":       dd.get("forks", 0) or 0,
            "github_subscribers": dd.get("subscribers", 0) or 0,
            "commits_4w":         dd.get("commit_count_4_weeks", 0) or 0,
            "total_issues":       dd.get("total_issues", 0) or 0,
            # CG's own community sentiment vote (alive)
            "sentiment_up_pct":   data.get("sentiment_votes_up_percentage") or 50.0,
            # reddit may still carry a signal for some coins; social-media fields mostly null now
            "reddit_subscribers": cd.get("reddit_subscribers", 0) or 0,
            "reddit_active_48h":  cd.get("reddit_accounts_active_48h", 0) or 0,
            "timestamp":          datetime.now(timezone.utc).isoformat(),
        }
        return _cache_set(key, result)

    except Exception as e:
        _logger.warning(f"[social_collector] CG community fetch failed for {coin_id}: {e}")
        return {"coin_id": coin_id, "error": str(e)}


# ── CryptoPanic RSS news sentiment ────────────────────────────────────────────

CRYPTO_PANIC_RSS = "https://cryptopanic.com/news/rss/"

# Known crypto news keywords for basic sentiment scoring
_POSITIVE_KW = [
    "bullish", "breakout", "surge", "rally", "all-time", "new high",
    "adoption", "upgrade", "partnership", "approve", "approval", "launch",
    "record", "soar", "gain",
]
_NEGATIVE_KW = [
    "crash", "plunge", "selloff", "bearish", "drop", "warn", "probe",
    "hack", "exploit", "scam", "fraud", "ban", "regulation", "investigation",
    "hack", "warning", "risk", "correction",
]

# ── ONE feed, fetched ONCE (2026-08-12, S-145) ───────────────────────────────
# CryptoPanic's RSS is a single GLOBAL feed — it has no per-coin variant. But
# `fetch_news_sentiment` was called once per asset and cached under
# `news_sentiment:{coin_id}`, so 25 assets produced 25 identical GETs of the same
# URL within about two seconds. Measured in the Mac-side log: roughly half came
# back 429, and the ones that succeeded made the next ones more likely to fail.
#
# The per-coin cache is not wrong — the SENTIMENT differs per coin because the
# keyword filter differs. What was wrong is that the cache sat downstream of the
# fetch, so it only ever deduplicated the parsing, never the network call.
#
# Two separate caches now: the FEED (global, one key) and the SENTIMENT (per
# coin). And a breaker, because a 429 answered by an immediate retry from the
# next asset in the loop is how a rate limit becomes an outage.
_FEED_CACHE: dict = {"xml": None, "ts": 0.0}
_FEED_TTL_S = 300.0
_FEED_BREAKER: dict = {"until": 0.0}
_FEED_COOLDOWN_S = 600.0
#: 12-10(S-999):源头回 404 / 410 = 这个地址没了(CryptoPanic 的 RSS 现在就是 410 Gone)⇒ 一天问一次,看它回没回来。
_FEED_GONE_COOLDOWN_S = 24 * 3600.0


#: 12-10(S-999 补注 1):同一时刻只让一个调用者去抓。叙事那一批是 `asyncio.gather` 并发的 —— 二十几个币同时进来,
#: 谁都还没抓完,缓存是空的、闸也没开,于是各抓各的(上线后第一轮实测 16 行同样的 410)。S-145 说的「全体共用一次抓取」
#: 与我上一版的「任何失败都开闸」都只在一个接一个调用时成立。锁跟着当前的事件循环走(每个 asyncio.run 是一个新循环)。
_FEED_LOCK: dict = {"loop": None, "lock": None}


def _feed_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    if _FEED_LOCK["loop"] is not loop:
        _FEED_LOCK["loop"], _FEED_LOCK["lock"] = loop, asyncio.Lock()
    return _FEED_LOCK["lock"]


def _feed_ready(now: float) -> tuple[bool, str | None]:
    """不用去抓就能回答吗:缓存还新 ⇒ (True, 正文);闸开着 ⇒ (True, None);否则 (False, None)。"""
    if _FEED_CACHE["xml"] is not None and (now - _FEED_CACHE["ts"]) < _FEED_TTL_S:
        return True, _FEED_CACHE["xml"]
    if now < _FEED_BREAKER["until"]:
        return True, None                 # cooling down; do not add load
    return False, None


async def _cryptopanic_feed() -> str | None:
    """The RSS body, fetched at most once per TTL across ALL callers — concurrent ones included."""
    import time as _t
    done, body = _feed_ready(_t.time())
    if done:
        return body
    async with _feed_lock():
        return await _cryptopanic_fetch_locked()


async def _cryptopanic_fetch_locked() -> str | None:
    """持锁之后:先再看一遍(等锁的这段时间里,前一个调用者可能已经抓到了,或者撞上失败开了闸),还不行才真的去抓。"""
    import time as _t
    now = _t.time()
    done, body = _feed_ready(now)
    if done:
        return body
    try:
        client = _get_misc_client()
        r = await client.get(CRYPTO_PANIC_RSS, timeout=15)
        if r.status_code == 429:
            _FEED_BREAKER["until"] = now + _FEED_COOLDOWN_S
            _logger.warning("[social_collector] CryptoPanic 429 — breaker open for "
                            "%.0fs (a 429 retried by the next asset in the loop is "
                            "how a rate limit becomes an outage)", _FEED_COOLDOWN_S)
            return _FEED_CACHE["xml"]     # serve the last good body if we have one
        r.raise_for_status()
        _FEED_CACHE["xml"], _FEED_CACHE["ts"] = r.text, now
        return r.text
    except Exception as e:
        # 12-10(S-999):原来只有 429 开闸。别的失败不开闸 ⇒ 这一轮剩下的每个币各自再撞一次同一个地址:
        # RSS 变成 410 Gone 之后,每个周期几十次请求、几十行同样的日志。现在任何失败都开闸,这一轮其余的币共用这一次失败。
        status = getattr(getattr(e, "response", None), "status_code", None)
        cool = _FEED_GONE_COOLDOWN_S if status in (404, 410) else _FEED_COOLDOWN_S
        _FEED_BREAKER["until"] = now + cool
        _logger.warning("[social_collector] CryptoPanic fetch failed: %s — 之后 %.0f 秒不再问(新闻这一腿读不到,不是中性)", e, cool)
        return _FEED_CACHE["xml"]


async def fetch_news_sentiment(coin_id: str = None, min_posts: int = 5) -> dict:
    """
    Fetch recent news from CryptoPanic RSS and compute basic sentiment score.
    Returns: {sentiment_score (0-100), positive_count, negative_count, total_count}
    Cache TTL: 300s (5 minutes)
    """
    key = f"news_sentiment:{coin_id or 'all'}"
    cached = _cache_get(key, ttl=300)
    if cached:
        return cached

    try:
        xml_text = await _cryptopanic_feed()
        if xml_text is None:
            return _cache_set(key, {
                "coin_id": coin_id, "sentiment_score": 50,
                "positive_count": 0, "negative_count": 0, "total_count": 0,
                "data_status": "feed_unavailable",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })

        # Parse basic RSS — just look for <title>...</title>
        import re
        titles = re.findall(r"<title><!\[CDATA\[(.*?)\]\]></title>", xml_text)
        if not titles:
            titles = re.findall(r"<title>(.*?)</title>", xml_text)

        if not titles:
            return _cache_set(key, {
                "coin_id": coin_id,
                "sentiment_score": 50,
                "positive_count": 0,
                "negative_count": 0,
                "total_count": 0,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })

        positive = sum(1 for t in titles if any(kw in t.lower() for kw in _POSITIVE_KW))
        negative = sum(1 for t in titles if any(kw in t.lower() for kw in _NEGATIVE_KW))
        total    = len(titles)

        # Sentiment score: 50 neutral, 100 all positive, 0 all negative
        sentiment_score = 50 + 50 * (positive - negative) / max(total, 1)

        result = {
            "coin_id":         coin_id,
            "sentiment_score": round(sentiment_score, 1),
            "positive_count": positive,
            "negative_count": negative,
            "total_count":    total,
            "recent_titles":  titles[:5],
            "timestamp":      datetime.now(timezone.utc).isoformat(),
        }
        return _cache_set(key, result)

    except Exception as e:
        _logger.warning(f"[social_collector] CryptoPanic fetch failed: {e}")
        return {
            "coin_id": coin_id,
            "sentiment_score": 50,
            "error": str(e),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }


# ── Social score aggregation ───────────────────────────────────────────────────

async def get_social_signals(coin_id: str) -> dict:
    """
    Aggregate CoinGecko community_data + CryptoPanic news sentiment.
    Returns composite social_score (0-100) and sub-scores.

    Sub-scores:
      twitter_score: 30% weight
      reddit_score: 30% weight
      news_sentiment: 40% weight
    """
    key = f"social_signal:{coin_id}"
    cached = _cache_get(key, ttl=300)
    if cached:
        return cached

    cg_data = await fetch_cg_community_data(coin_id)
    news    = await fetch_news_sentiment(coin_id)

    if "error" in cg_data and "error" in news:
        return {
            "coin_id": coin_id,
            "social_score": 50.0,
            "twitter_score": 50.0,
            "reddit_score": 50.0,
            "news_sentiment": 50.0,
            "error": "both sources failed",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    # LIVE signals (CG social-media fields are deprecated/null — see fetch above):
    # 1) developer momentum — commits over 4 weeks (real dev activity)
    commits = cg_data.get("commits_4w", 0) or 0
    dev_score = min(100, round(100 * (1 - 1 / (1 + commits / 50.0)), 1)) if commits else 25.0
    # 2) CoinGecko community sentiment vote (alive, 0-100)
    sentiment_vote = float(cg_data.get("sentiment_up_pct", 50.0) or 50.0)
    # 3) reddit activity if present (many coins now 0)
    reddit_raw  = cg_data.get("reddit_subscribers", 0) or 0
    reddit_score = min(100, round(100 * (1 - 1 / (1 + reddit_raw / 500_000)), 1)) if reddit_raw else 25.0
    # 4) news sentiment (CryptoPanic, already 0-100)
    news_sentiment = news.get("sentiment_score", 50.0) or 50.0

    # Weighted composite — news + community vote + developer momentum are the live drivers
    social_score = round(
        news_sentiment * 0.40 +
        sentiment_vote * 0.35 +
        dev_score      * 0.20 +
        reddit_score   * 0.05,
        1,
    )

    result = {
        "coin_id":        coin_id,
        "social_score":   social_score,
        # kept keys (twitter/reddit) for schema stability; twitter is retired → dev momentum
        "twitter_score":  dev_score,          # repurposed: developer-momentum score
        "reddit_score":   reddit_score,
        "news_sentiment": news_sentiment,
        "sentiment_vote": sentiment_vote,
        "dev_commits_4w": commits,
        "news_total":     news.get("total_count", 0),
        "timestamp":      datetime.now(timezone.utc).isoformat(),
    }
    return _cache_set(key, result)


# ── Attention / trend heat (Binance volume+price momentum — replaces dead pytrends) ──

_BINANCE_FAPI = "https://fapi.binance.com/fapi/v1"
_TREND_SYMBOL_MAP = {
    "BTC": "BTCUSDT", "ETH": "ETHUSDT", "SOL": "SOLUSDT", "BNB": "BNBUSDT",
    "XRP": "XRPUSDT", "DOGE": "DOGEUSDT", "ADA": "ADAUSDT", "AVAX": "AVAXUSDT",
    "LINK": "LINKUSDT", "HYPE": "HYPEUSDT", "SUI": "SUIUSDT", "APT": "APTUSDT",
    "ARB": "ARBUSDT", "OP": "OPUSDT", "UNI": "UNIUSDT", "AAVE": "AAVEUSDT",
}


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


async def get_google_trend_score(keyword: str, days: int = 7) -> dict:
    """Attention/trend heat from REAL market data (Binance volume + price momentum) —
    the actual footprint of narrative heat. Replaces Google Trends/pytrends, which
    rate-limits (429) and returned a flat 50 for everything. Name kept for call-site
    compatibility; `keyword` is the asset symbol (e.g. "BTC").

    trend_score 0-100: 50 = neutral; rising = volume surge + positive price momentum
    (attention building), falling = quiet + negative momentum. Cache TTL 1800s.
    """
    sym = (keyword or "").upper()
    ticker = _TREND_SYMBOL_MAP.get(sym, f"{sym}USDT")
    key = f"attention:{ticker}"
    cached = _cache_get(key, ttl=1800)
    if cached:
        return cached

    try:
        client = _get_misc_client()
        r = await client.get(f"{_BINANCE_FAPI}/klines",
                             params={"symbol": ticker, "interval": "1d", "limit": 40})
        r.raise_for_status()
        kl = r.json()
        if not kl or len(kl) < 15:
            raise ValueError("insufficient klines")

        close = [float(k[4]) for k in kl]
        qvol  = [float(k[7]) for k in kl]          # quote (USD) volume

        base = qvol[:-3]
        import statistics
        vmean = statistics.mean(base); vstd = statistics.pstdev(base) or 1e-9
        vol_z = (statistics.mean(qvol[-3:]) - vmean) / vstd     # recent 3d vs baseline
        price_mom_7d = (close[-1] - close[-8]) / close[-8] if len(close) >= 8 else 0.0

        # attention rises with volume surge AND positive momentum; both directions matter
        trend_score = round(_clamp(50 + 12.0 * _clamp(vol_z, -3, 3) + 60.0 * _clamp(price_mom_7d, -0.5, 0.5), 0, 100), 1)

        result = {
            "keyword":      sym,
            "trend_score":  trend_score,
            "volume_z":     round(vol_z, 2),
            "price_mom_7d": round(price_mom_7d * 100, 1),
            "source":       "binance_vol_price_momentum",
            "days":         days,
            "timestamp":    datetime.now(timezone.utc).isoformat(),
        }
        return _cache_set(key, result)

    except Exception as e:
        _logger.warning(f"[social_collector] attention/trend fetch failed for '{keyword}': {e}")
        return {
            "keyword": keyword,
            "trend_score": 50.0,
            "error": str(e),
            "days": days,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }


# ── Batch social signals for multiple assets ───────────────────────────────────

COINGECKO_IDS = {
    "BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana",
    "BNB": "binancecoin", "XRP": "ripple", "ADA": "cardano",
    "AVAX": "avalanche-2", "DOT": "polkadot", "NEAR": "near",
    "SUI": "sui", "APT": "aptos", "HYPE": "hyperliquid",
    "ARB": "arbitrum", "OP": "optimism", "LINK": "chainlink",
    "UNI": "uniswap", "AAVE": "aave", "MKR": "maker",
}


def cg_id(symbol: str):
    """符号 → CoinGecko 的币 id(12-10,S-999)。**只有一个出处**:CIS 的资产配置 `cis_provider.ASSETS_CONFIG[符号]["coingecko"]`;
    配置里没有的,只认上面那张旧表写明的(已下架的符号,如 MKR);两边都没有 ⇒ None,调用方不去问。
    不拿小写的符号去猜:LDO / INJ / TIA / ONDO 就是这样被问成了 `ldo` / `inj` / `tia` / `ondo`,四个都是 404,社区数据从来没取到过。"""
    sym = (symbol or "").upper()
    try:
        try:
            from src.data.cis.cis_provider import ASSETS_CONFIG
        except ImportError:
            from data.cis.cis_provider import ASSETS_CONFIG
        got = (ASSETS_CONFIG.get(sym) or {}).get("coingecko")
        if got:
            return got
    except Exception:                                        # noqa: BLE001 —— 配置读不到就只剩旧表
        pass
    return COINGECKO_IDS.get(sym)


async def batch_social_signals(symbols: list[str] = None) -> dict[str, dict]:
    """
    Fetch social signals for multiple assets in parallel.
    Returns: {symbol: social_signal_dict}
    """
    targets = symbols or list(COINGECKO_IDS.keys())
    coin_ids = {s: cg_id(s) for s in targets}
    targets = [s for s in targets if coin_ids[s]]

    async def _one(sym):
        return sym, await get_social_signals(coin_ids[sym])

    results = {}
    for sym, sig in await asyncio.gather(*[_one(s) for s in targets]):
        results[sym] = sig
    return results


if __name__ == "__main__":
    async def _test():
        logging.basicConfig(level=logging.INFO)
        print("=== Social Signals (BTC) ===")
        print(await get_social_signals("bitcoin"))
        print("\n=== News Sentiment ===")
        print(await fetch_news_sentiment())
        print("\n=== Google Trends (bitcoin, 7d) ===")
        print(await get_google_trend_score("bitcoin", days=7))
        print("\n=== Batch (BTC, ETH, SOL) ===")
        print(await batch_social_signals(["BTC", "ETH", "SOL"]))

    asyncio.run(_test())