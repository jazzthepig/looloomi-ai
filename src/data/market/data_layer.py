"""
Looloomi AI — Unified Data Layer v1.0
Phase 1: Binance (prices) + DeFiLlama (DeFi/TVL) + Alternative.me (F&G) + Moralis (wallets)

All sources are free. No paid API keys required for core functionality.
Moralis requires a free key from moralis.io
Etherscan requires a free key from etherscan.io/myapikey
"""

import os
import json
import time
import httpx
import asyncio
import logging
from typing import Any, Optional
from datetime import datetime, timezone, timedelta
from dotenv import load_dotenv

_logger = logging.getLogger(__name__)

load_dotenv()

# ── API Keys (set in Railway environment variables) ───────────────────────────
MORALIS_KEY   = os.getenv("MORALIS_API_KEY", "")
ETHERSCAN_KEY = os.getenv("ETHERSCAN_API_KEY", "")
HELIUS_KEY    = os.getenv("HELIUS_API_KEY", "")
EODHD_KEY     = os.getenv("EODHD_API_KEY", "")
CRYPTORANK_KEY = os.getenv("CRYPTORANK_API_KEY", "")

# ── Persistent HTTP clients — one per API domain ──────────────────────────────
# Reused across requests: eliminates TCP connect + TLS handshake overhead per call.
# ~50–100ms saved per cold connection, multiplied across 20 concurrent signal-feed fetches.

_redis_http_client: httpx.AsyncClient | None = None
_binance_client:    httpx.AsyncClient | None = None
_llama_client:      httpx.AsyncClient | None = None
_cg_client:         httpx.AsyncClient | None = None
_misc_client:       httpx.AsyncClient | None = None

_POOL_LIMITS = httpx.Limits(max_connections=30, max_keepalive_connections=15)

def _get_redis_client() -> httpx.AsyncClient:
    global _redis_http_client
    if _redis_http_client is None or _redis_http_client.is_closed:
        _redis_http_client = httpx.AsyncClient(timeout=5, limits=httpx.Limits(max_connections=20))
    return _redis_http_client

def _get_binance_client() -> httpx.AsyncClient:
    """Persistent client for data-api.binance.vision"""
    global _binance_client
    if _binance_client is None or _binance_client.is_closed:
        _binance_client = httpx.AsyncClient(timeout=10, limits=_POOL_LIMITS)
    return _binance_client

def _get_llama_client() -> httpx.AsyncClient:
    """Persistent client for api.llama.fi / coins.llama.fi / yields.llama.fi"""
    global _llama_client
    if _llama_client is None or _llama_client.is_closed:
        _llama_client = httpx.AsyncClient(
            timeout=20, limits=_POOL_LIMITS,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; CometCloud/1.0; +https://looloomi.ai)",
                "Accept": "application/json",
            },
        )
    return _llama_client

def _get_cg_client() -> httpx.AsyncClient:
    """Persistent client for pro-api.coingecko.com / api.coingecko.com.

    ⚠️ S-894:这个 client **必须**是 `GuardedCGClient` —— CoinGecko 的超额计费
    打开之后,每一次外部调用都要花钱,而闸门(预算 + 熔断 + 计数)是唯一的收口点。
    换成裸 `httpx.AsyncClient` 就等于把闸门拆了。**新增 CG client 时照抄这里。**
    """
    global _cg_client
    if _cg_client is None or _cg_client.is_closed:
        from src.data.market.cg_guard import GuardedCGClient
        _cg_client = GuardedCGClient(timeout=12, limits=_POOL_LIMITS)
    return _cg_client

def _get_misc_client() -> httpx.AsyncClient:
    """Persistent client for alternative.me, etherscan, and other misc APIs"""
    global _misc_client
    if _misc_client is None or _misc_client.is_closed:
        _misc_client = httpx.AsyncClient(timeout=10, limits=_POOL_LIMITS)
    return _misc_client

# ── Simple TTL Cache ──────────────────────────────────────────────────────────
_cache: dict = {}

def _cache_get(key: str, ttl: int = 30):
    if key in _cache:
        val, ts = _cache[key]
        if time.time() - ts < ttl:
            return val
    return None

def _cache_set(key: str, val):
    _cache[key] = (val, time.time())
    return val


# ── Negative-cache TTL (2026-08-07, S-104) ───────────────────────────────────
# How long a FAILED provider call is remembered. Deliberately short: long enough
# that one universe build's worth of retries collapses to a single attempt, short
# enough that recovery is picked up within minutes without a deploy. The failure
# mode this exists for: a provider that is slow-failing, a cache that only stores
# successes, and a caller that retries the full fan-out every build.
_NEG_TTL_S = int(os.getenv("PROVIDER_NEGATIVE_CACHE_TTL_S", "600"))   # 10 min


# ── Upstash Redis L2 Cache (shared across workers, survives deploys) ──────────
_UPSTASH_URL   = os.getenv("UPSTASH_REDIS_REST_URL", "")
_UPSTASH_TOKEN = os.getenv("UPSTASH_REDIS_REST_TOKEN", "")

async def _redis_get(key: str):
    """Read from Upstash. Returns None on miss or if not configured."""
    if not _UPSTASH_URL:
        return None
    try:
        client = _get_redis_client()
        r = await client.get(
            f"{_UPSTASH_URL}/get/{key}",
            headers={"Authorization": f"Bearer {_UPSTASH_TOKEN}"},
        )
        if r.status_code == 200:
            raw = r.json().get("result")
            return json.loads(raw) if raw else None
    except Exception:
        pass
    return None

async def _redis_set(key: str, val, ttl: int) -> bool:
    """Write to Upstash with TTL. Fire-and-forget style (non-blocking on failure).

    ttl <= 0 means PERSIST WITHOUT EXPIRY: we must OMIT the EX param, because Redis/
    Upstash rejects `EX 0` as an invalid expire → the SET silently fails. This bug froze
    the causal_paper book (state written with ttl=0 never persisted → every daily mark
    re-inceptioned at NAV 1.0). Any long-lived state key (not a cache) relies on this.
    """
    if not _UPSTASH_URL:
        return False
    try:
        client = _get_redis_client()
        params = {"EX": ttl} if ttl and ttl > 0 else None
        r = await client.post(
            f"{_UPSTASH_URL}/set/{key}",
            content=json.dumps(val),
            headers={
                "Authorization": f"Bearer {_UPSTASH_TOKEN}",
                "Content-Type": "application/json",
            },
            params=params,
        )
        return r.status_code == 200
    except Exception:
        return False


# ══════════════════════════════════════════════════════════════════════════════
# BINANCE — Real-time prices, OHLCV, 24h stats
# No API key needed. 6000 weight/min free.
# ══════════════════════════════════════════════════════════════════════════════
BINANCE_BASE = "https://data-api.binance.vision/api/v3"

SYMBOL_MAP = {
    "BTC": "BTCUSDT", "ETH": "ETHUSDT", "SOL": "SOLUSDT",
    "BNB": "BNBUSDT", "AVAX": "AVAXUSDT", "ARB": "ARBUSDT",
    "OP":  "OPUSDT",  "MATIC": "MATICUSDT", "LINK": "LINKUSDT",
    "UNI": "UNIUSDT", "AAVE": "AAVEUSDT",  "DOT": "DOTUSDT",
}

async def get_price(symbol: str) -> Optional[dict]:
    """Get current price for a single symbol."""
    key = f"price:{symbol}"
    cached = _cache_get(key, ttl=10)
    if cached:
        return cached

    ticker = SYMBOL_MAP.get(symbol.upper(), f"{symbol.upper()}USDT")
    try:
        client = _get_binance_client()
        r = await client.get(f"{BINANCE_BASE}/ticker/24hr", params={"symbol": ticker})
        r.raise_for_status()
        d = r.json()
        result = {
            "symbol": symbol.upper(),
            "price": float(d["lastPrice"]),
            "change_24h": float(d["priceChangePercent"]),
            "high_24h": float(d["highPrice"]),
            "low_24h": float(d["lowPrice"]),
            "volume_24h_usdt": float(d["quoteVolume"]),
            "source": "binance",
        }
        return _cache_set(key, result)
    except Exception as e:
        return {"symbol": symbol, "error": str(e), "source": "binance"}


async def get_prices_multi(symbols: list[str]) -> list[dict]:
    """Get prices for multiple symbols concurrently."""
    key = f"prices:{','.join(sorted(symbols))}"
    cached = _cache_get(key, ttl=15)
    if cached:
        return cached

    results = await asyncio.gather(*[get_price(s) for s in symbols])
    return _cache_set(key, [r for r in results if r])


async def get_ohlcv(symbol: str, interval: str = "1h", limit: int = 100) -> list[dict]:
    """
    Get OHLCV candles from Binance.
    intervals: 1m, 3m, 5m, 15m, 30m, 1h, 2h, 4h, 6h, 8h, 12h, 1d, 3d, 1w, 1M
    """
    key = f"ohlcv:{symbol}:{interval}:{limit}"
    cached = _cache_get(key, ttl=60)
    if cached:
        return cached

    ticker = SYMBOL_MAP.get(symbol.upper(), f"{symbol.upper()}USDT")
    try:
        client = _get_binance_client()
        r = await client.get(f"{BINANCE_BASE}/klines",
                             params={"symbol": ticker, "interval": interval, "limit": limit})
        r.raise_for_status()
        raw = r.json()
        if not isinstance(raw, list):
            return [{"error": f"Binance returned non-list response: {str(raw)[:100]}"}]
        candles = []
        for c in raw:
            candles.append({
                "time":   datetime.fromtimestamp(c[0]/1000, tz=timezone.utc).isoformat(),
                "open":   float(c[1]),
                "high":   float(c[2]),
                "low":    float(c[3]),
                "close":  float(c[4]),
                "volume": float(c[5]),
            })
        return _cache_set(key, candles)
    except Exception as e:
        return [{"error": str(e)}]


async def get_orderbook_imbalance(symbol: str, limit: int = 20) -> dict:
    """
    Compute orderbook depth imbalance for a symbol.
    bid_imbalance = (bid_vol - ask_vol) / (bid_vol + ask_vol)
    Range: -1.0 (all asks) to +1.0 (all bids).

    Data source: Binance Vision /api/v3/depth
    Cache TTL: 300s (5 minutes)
    """
    key = f"ob_imbalance:{symbol.upper()}:{limit}"
    cached = _cache_get(key, ttl=300)
    if cached:
        return cached

    ticker = SYMBOL_MAP.get(symbol.upper(), f"{symbol.upper()}USDT")
    try:
        client = _get_binance_client()
        r = await client.get(
            f"{BINANCE_BASE}/depth",
            params={"symbol": ticker, "limit": limit},
        )
        r.raise_for_status()
        data = r.json()

        bids = data.get("bids", [])
        asks = data.get("asks", [])

        bid_vol = sum(float(b[1]) for b in bids)
        ask_vol = sum(float(a[1]) for a in asks)
        total   = bid_vol + ask_vol

        if total == 0:
            imbalance = 0.0
        else:
            imbalance = (bid_vol - ask_vol) / total

        result = {
            "symbol":       symbol.upper(),
            "bid_imbalance": round(imbalance, 4),
            "bid_vol":      round(bid_vol, 2),
            "ask_vol":      round(ask_vol, 2),
            "total_vol":    round(total, 2),
            "best_bid":     float(bids[0][0]) if bids else None,
            "best_ask":     float(asks[0][0]) if asks else None,
            "spread":       round(float(asks[0][0]) - float(bids[0][0]), 8) if (bids and asks) else None,
            "n_levels":     limit,
            "timestamp":    datetime.now(timezone.utc).isoformat(),
        }
        return _cache_set(key, result)

    except Exception as e:
        return {"symbol": symbol.upper(), "error": str(e)}


async def get_top_gainers_losers() -> dict:
    """Get top 5 gainers and losers from Binance USDT pairs."""
    key = "gainers_losers"
    cached = _cache_get(key, ttl=60)
    if cached:
        return cached

    try:
        client = _get_binance_client()
        r = await client.get(f"{BINANCE_BASE}/ticker/24hr")
        all_tickers = [t for t in r.json() if t["symbol"].endswith("USDT")]
        sorted_t = sorted(all_tickers, key=lambda x: float(x["priceChangePercent"]))
        result = {
            "gainers": [{
                "symbol":  t["symbol"].replace("USDT", ""),
                "change":  float(t["priceChangePercent"]),
                "price":   float(t["lastPrice"]),
                "volume":  float(t["quoteVolume"]),
            } for t in sorted_t[-5:][::-1]],
            "losers": [{
                "symbol":  t["symbol"].replace("USDT", ""),
                "change":  float(t["priceChangePercent"]),
                "price":   float(t["lastPrice"]),
                "volume":  float(t["quoteVolume"]),
            } for t in sorted_t[:5]],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        return _cache_set(key, result)
    except Exception as e:
        return {"error": str(e)}


# ══════════════════════════════════════════════════════════════════════════════
# DEFI LLAMA — TVL, Protocol data, Token prices, Stablecoins, Yields
# Completely free, no API key, no rate limits published.
# ══════════════════════════════════════════════════════════════════════════════
LLAMA_BASE  = "https://api.llama.fi"
LLAMA_COINS = "https://coins.llama.fi"
LLAMA_YIELDS = "https://yields.llama.fi"
LLAMA_STABLES = "https://stablecoins.llama.fi"

async def get_defi_overview() -> dict:
    """
    Global DeFi TVL, 24h change, L2 TVL breakdown, and top protocols.
    TTL: 5 min in-memory, 5 min Redis.
    """
    key = "defi_overview_v2"
    cached = _cache_get(key, ttl=300)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    try:
        client = _get_llama_client()
        hist_r, proto_r, chains_r = await asyncio.gather(
            client.get(f"{LLAMA_BASE}/v2/historicalChainTvl"),
            client.get(f"{LLAMA_BASE}/protocols"),
            client.get(f"{LLAMA_BASE}/v2/chains"),
            return_exceptions=True,
        )

        # ── Total TVL + 24h change ────────────────────────────────────────────
        current_tvl = 0
        defi_change_24h = 0.0
        if not isinstance(hist_r, Exception) and hist_r.status_code == 200:
            hist = hist_r.json()
            if hist:
                current_tvl = hist[-1].get("tvl", 0)
                if len(hist) >= 2 and hist[-2].get("tvl", 0):
                    prev = hist[-2]["tvl"]
                    defi_change_24h = round((current_tvl - prev) / prev * 100, 2)

        # ── L2 TVL (Arbitrum, Optimism, Base, zkSync, Scroll, Starknet, Linea, Mantle) ──
        L2_CHAINS = {
            "arbitrum", "optimism", "op mainnet", "base", "zksync era", "zksync",
            "scroll", "starknet", "linea", "mantle", "blast", "mode", "manta", "taiko",
            "unichain", "polygon zkevm", "metis", "loopring", "immutablex",
        }
        l2_tvl = 0.0
        chains_data = []
        if not isinstance(chains_r, Exception) and chains_r.status_code == 200:
            chains_data = chains_r.json()
            for ch in chains_data:
                if (ch.get("name") or "").lower() in L2_CHAINS:
                    l2_tvl += ch.get("tvl") or 0

        # ── L1 TVL (major non-L2 chains by TVL) ──────────────────────────────
        L1_CHAINS = {
            "ethereum", "tron", "bsc", "solana", "avalanche", "sui",
            "near", "aptos", "cardano", "ton", "polkadot",
        }
        l1_tvl = 0.0
        for ch in chains_data:
            if (ch.get("name") or "").lower() in L1_CHAINS:
                l1_tvl += ch.get("tvl") or 0

        # ── Top protocols ─────────────────────────────────────────────────────
        protocols = []
        all_protos = []
        if not isinstance(proto_r, Exception) and proto_r.status_code == 200:
            all_protos = proto_r.json()
            protocols  = all_protos[:20]

        def _sector_tvl_change(cat_names: set) -> tuple[float, float]:
            """Return (total_tvl, avg_change_1d) for protocols matching category names."""
            matched = [p for p in all_protos if (p.get("category") or "").lower() in cat_names]
            tvl = sum(p.get("tvl") or 0 for p in matched)
            changes = [p.get("change_1d") for p in matched if p.get("change_1d") is not None]
            change = round(sum(changes) / len(changes), 2) if changes else 0.0
            return tvl, change

        def _l2_change(proto_list: list) -> float:
            """L2 24h change: average change_1d of protocols primarily on L2 chains."""
            l2_protos = [
                p for p in proto_list
                if any(c.lower() in L2_CHAINS for c in (p.get("chains") or []))
                and (p.get("tvl") or 0) > 1_000_000  # ignore micro-protocols
            ]
            changes = [p.get("change_1d") for p in l2_protos if p.get("change_1d") is not None]
            return round(sum(changes) / len(changes), 2) if changes else 0.0

        def _l1_change(proto_list: list) -> float:
            """L1 24h change: average change_1d of protocols primarily on L1 chains.
            S-395b (2026-09-21): replaced hardcoded 0.0 with the analogous pattern
            to _l2_change(). Verified 2026-09-21: 604 L1-primary protocols with
            change_1d, mean 3.33% that day. JAZZ correctly pushed back on
            'data unavailable' — chain-level /v2/chains lacks change, but
            protocol-level /protocols has it, so we compute from there.
            """
            l1_protos = [
                p for p in proto_list
                if any(c.lower() in L1_CHAINS for c in (p.get("chains") or []))
                and (p.get("tvl") or 0) > 1_000_000  # ignore micro-protocols
            ]
            changes = [p.get("change_1d") for p in l1_protos if p.get("change_1d") is not None]
            return round(sum(changes) / len(changes), 2) if changes else 0.0

        # ── Sector breakdowns ─────────────────────────────────────────────────
        # S-395b (2026-09-21, JAZZ pushback): L1 24h change IS computable from
        # /protocols (604 L1-primary protocols, mean change_1d available). Oracle
        # 24h change IS computable too (14 Oracle-category protocols have
        # change_1d); only the Oracle TVL is structurally $0 because DeFiLlama
        # classifies oracles as services, not capital pools. Render change +
        # '—' TVL so the cell shows direction with honest size notional.
        rwa_tvl, rwa_change_24h    = _sector_tvl_change({"rwa"})
        staking_tvl, staking_change = _sector_tvl_change({
            "liquid staking", "staking", "lst",
            "staking pool", "staking pools",
            "restaking", "liquid restaking",
        })
        oracle_tvl, oracle_change   = _sector_tvl_change({"oracle"})   # tvl=0 by def, change=mean of change_1d
        gaming_tvl, gaming_change   = _sector_tvl_change({"gaming", "gamefi", "nft marketplace"})
        dex_tvl, dex_change         = _sector_tvl_change({
            "dexs", "dex", "amm",
            "dex aggregator", "dex aggregators",
            "aggregator",
            "yield aggregator", "yield aggregators",
        })
        lending_tvl, lending_change = _sector_tvl_change({"lending", "cdp"})

        l2_change_24h = _l2_change(all_protos) if all_protos else 0.0

        result = {
            "total_tvl_usd":          current_tvl,
            "total_tvl":              current_tvl,   # alias
            "total_tvl_formatted":    f"${current_tvl/1e9:.1f}B",
            "defi_change_24h":        defi_change_24h,
            # Sector TVL + 24h change
            "l1_tvl":                 l1_tvl,
            "l1_change_24h":          _l1_change(all_protos) if all_protos else 0.0,
            "l2_tvl":                 l2_tvl,
            "l2_change_24h":          l2_change_24h,
            "rwa_tvl":                rwa_tvl,
            "rwa_change_24h":         rwa_change_24h,
            "staking_tvl":            staking_tvl,
            "staking_change_24h":     staking_change,
            "oracle_tvl":             oracle_tvl,
            "oracle_change_24h":      oracle_change,
            "gaming_tvl":             gaming_tvl,
            "gaming_change_24h":      gaming_change,
            "dex_tvl":                dex_tvl,
            "dex_change_24h":         dex_change,
            "lending_tvl":            lending_tvl,
            "lending_change_24h":     lending_change,
            "top_protocols": [{
                "name":      p.get("name"),
                "tvl":       p.get("tvl", 0),
                "change_1d": p.get("change_1d", 0),
                "change_7d": p.get("change_7d", 0),
                "category":  p.get("category"),
                "chains":    p.get("chains", [])[:3],
            } for p in protocols if p.get("tvl", 0) > 0],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        await _redis_set(key, result, ttl=300)
        return _cache_set(key, result)
    except Exception as e:
        return {"error": str(e)}


async def get_defi_protocols_curated() -> list:
    """
    Returns real TVL + 7d change for CometCloud's curated DeFi protocol library.
    Fetches DeFiLlama /protocols (full list) and filters to our approved set.
    TTL: 30 min Redis (DeFiLlama updates ~hourly, no need to hammer it).
    """
    key = "defi_protocols_curated_v2"
    cached = _cache_get(key, ttl=1800)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    # Curated protocol names (DeFiLlama name field — case-insensitive match)
    CURATED = {
        # Lending
        "aave v3", "aave", "morpho", "spark", "compound v3", "compound",
        "venus", "kamino lending", "marginfi",
        # DEX
        "uniswap", "curve dex", "curve", "balancer", "aerodrome",
        "raydium", "orca", "pancakeswap",
        # Liquid Staking
        "lido", "rocket pool", "frax ether", "mantle staking",
        "stader", "binance staking", "jito",
        # CDP / Stablecoin
        "sky", "makerdao", "liquity", "abracadabra",
        # Yield
        "convex finance", "yearn", "beefy", "pendle",
        # RWA
        "ondo finance", "maple finance", "goldfinch",
        # Restaking
        "eigenlayer", "karak network", "symbiotic",
        # Bridge
        "across protocol", "stargate", "hop protocol",
    }

    try:
        client = _get_llama_client()
        r = await client.get(f"{LLAMA_BASE}/protocols")
        r.raise_for_status()
        all_protos = r.json()

        result = []
        for p in all_protos:
            name_lower = (p.get("name") or "").lower()
            if name_lower in CURATED:
                tvl = p.get("tvl") or 0
                result.append({
                    "name":          p.get("name"),
                    "slug":          p.get("slug") or p.get("id") or "",
                    "category":      p.get("category") or "DeFi",
                    "chains":        (p.get("chains") or [])[:4],
                    "tvl":           tvl,
                    "change_1d":     round(p.get("change_1d") or 0, 2),
                    "change_7d":     round(p.get("change_7d") or 0, 2),
                    "logo":          p.get("logo") or "",
                    "url":           p.get("url") or "",
                })
        # Sort by TVL descending
        result.sort(key=lambda x: x["tvl"], reverse=True)
        await _redis_set(key, result, ttl=1800)
        return _cache_set(key, result)
    except Exception as e:
        _logger.warning(f"[DEFI_PROTOCOLS] Error: {e}")
        return []


async def get_protocol(protocol_slug: str) -> dict:
    """
    Get detailed data for a specific protocol.
    Examples: 'uniswap', 'aave', 'compound', 'lido', 'makerdao'
    """
    key = f"protocol:{protocol_slug}"
    cached = _cache_get(key, ttl=300)
    if cached:
        return cached

    try:
        client = _get_llama_client()
        r = await client.get(f"{LLAMA_BASE}/protocol/{protocol_slug}")
        d = r.json()
        result = {
            "name":        d.get("name"),
            "tvl":         d.get("currentChainTvls", {}),
            "total_tvl":   d.get("tvl", [{}])[-1].get("totalLiquidityUSD", 0),
            "description": d.get("description"),
            "category":    d.get("category"),
            "chains":      d.get("chains", []),
            "raises":      d.get("raises", []),  # funding rounds (free!)
            "audits":      len(d.get("audits", [])),
            "url":         d.get("url"),
            "twitter":     d.get("twitter"),
        }
        return _cache_set(key, result)
    except Exception as e:
        return {"error": str(e)}


async def get_token_price_llama(coin_id: str) -> Optional[float]:
    """
    Get token price from DeFiLlama coins API.
    coin_id format: 'coingecko:bitcoin' or 'ethereum:0x...' (contract address)
    """
    try:
        client = _get_llama_client()
        r = await client.get(f"{LLAMA_COINS}/prices/current/{coin_id}")
        coins = r.json().get("coins", {})
        if coins:
            return list(coins.values())[0].get("price")
    except Exception:
        pass
    return None


async def get_stablecoin_overview() -> dict:
    """Top stablecoins by market cap with chain breakdown."""
    key = "stablecoins"
    cached = _cache_get(key, ttl=600)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    try:
        client = _get_llama_client()
        r = await client.get(f"{LLAMA_STABLES}/stablecoins?includePrices=true")
        stables = r.json().get("peggedAssets", [])[:10]
        result = {
            "stablecoins": [{
                "name":        s.get("name"),
                "symbol":      s.get("symbol"),
                "peg_type":    s.get("pegType"),
                "circulating": s.get("circulating", {}).get("peggedUSD", 0),
                "chains":      list(s.get("chainCirculating", {}).keys())[:5],
            } for s in stables],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        await _redis_set(key, result, ttl=600)
        return _cache_set(key, result)
    except Exception as e:
        return {"error": str(e)}


async def get_top_yields(min_tvl: float = 1_000_000, limit: int = 20) -> list[dict]:
    """Top yield farming opportunities filtered by TVL. TTL: 10 min Redis."""
    key = f"yields:{min_tvl}:{limit}"
    cached = _cache_get(key, ttl=600)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    try:
        client = _get_llama_client()
        r = await client.get(f"{LLAMA_YIELDS}/pools")
        pools = r.json().get("data", [])
        filtered = [p for p in pools
                    if (p.get("tvlUsd", 0) >= min_tvl and
                        p.get("apy", 0) > 0 and
                        p.get("apy", 0) < 1000)]  # filter out obviously broken pools
        filtered.sort(key=lambda x: x.get("apy", 0), reverse=True)
        result = [{
            "project":    p.get("project"),
            "chain":      p.get("chain"),
            "symbol":     p.get("symbol"),
            "tvl_usd":    p.get("tvlUsd", 0),
            "apy":        round(p.get("apy", 0), 2),
            "apy_base":   round(p.get("apyBase", 0) or 0, 2),
            "apy_reward": round(p.get("apyReward", 0) or 0, 2),
            "pool_id":    p.get("pool"),
        } for p in filtered[:limit]]
        await _redis_set(key, result, ttl=600)
        return _cache_set(key, result)
    except Exception as e:
        return [{"error": str(e)}]


async def get_llama_pools_raw() -> list[dict]:
    """DeFiLlama yields `/pools` 全表(一次请求)。非 200 抛错 —— 读不到 ≠ 没有池子(S-513)。"""
    r = await _get_llama_client().get(f"{LLAMA_YIELDS}/pools", timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"DeFiLlama /pools HTTP {r.status_code}")
    return (r.json() or {}).get("data") or []


async def get_llama_pool_chart(pool_id: str) -> list[dict]:
    """DeFiLlama yields `/chart/{pool}`:日度 [{timestamp, tvlUsd, apy, apyBase, apyReward}]。非 200 抛错(S-513)。"""
    r = await _get_llama_client().get(f"{LLAMA_YIELDS}/chart/{pool_id}", timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"DeFiLlama /chart/{pool_id} HTTP {r.status_code}")
    return (r.json() or {}).get("data") or []


async def get_llama_chains_raw() -> list[dict]:
    """DeFiLlama `/v2/chains`:[{name, gecko_id, tokenSymbol, tvl, ...}]。非 200 抛错(T-076 / S-526)。"""
    r = await _get_llama_client().get(f"{LLAMA_BASE}/v2/chains", timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"DeFiLlama /v2/chains HTTP {r.status_code}")
    return r.json() or []


async def get_llama_chain_tvl(chain: str) -> list[list]:
    """DeFiLlama `/v2/historicalChainTvl/{chain}` → [[unix_ts, tvl_usd], ...]。非 200 抛错(T-076 / S-526)。"""
    from urllib.parse import quote
    r = await _get_llama_client().get(f"{LLAMA_BASE}/v2/historicalChainTvl/{quote(chain)}", timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"DeFiLlama historicalChainTvl/{chain} HTTP {r.status_code}")
    return [[x.get("date"), x.get("tvl")] for x in (r.json() or [])]


async def get_llama_chain_overview(kind: str, chain: str) -> list[list]:
    """DeFiLlama `/overview/{fees|dexs}/{chain}` 的 totalDataChart → [[unix_ts, usd], ...]。
    404 = 这条链没有该类数据 → 空列表;其他非 200 抛错(T-076 / S-526)。"""
    from urllib.parse import quote
    if kind not in ("fees", "dexs"):
        raise ValueError(kind)
    q = "excludeTotalDataChartBreakdown=true" + ("&dataType=dailyFees" if kind == "fees" else "")
    r = await _get_llama_client().get(f"{LLAMA_BASE}/overview/{kind}/{quote(chain)}?{q}", timeout=60)
    if r.status_code in (404, 400):
        return []
    if r.status_code != 200:
        raise RuntimeError(f"DeFiLlama overview/{kind}/{chain} HTTP {r.status_code}")
    return (r.json() or {}).get("totalDataChart") or []


async def get_llama_protocol_tvl(slug: str) -> list[list]:
    """DeFiLlama `/protocol/{slug}` 的 tvl 序列 → [[unix_ts, tvl_usd], ...]。非 200 抛错(T-079 / S-531)。"""
    from urllib.parse import quote
    r = await _get_llama_client().get(f"{LLAMA_BASE}/protocol/{quote(slug)}", timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"DeFiLlama /protocol/{slug} HTTP {r.status_code}")
    return [[x.get("date"), x.get("totalLiquidityUSD")] for x in ((r.json() or {}).get("tvl") or [])]


async def get_fng_history() -> list[dict]:
    """alternative.me 恐惧贪婪全历史(limit=0)→ [{timestamp, value}]。非 200 或空抛错 —— 读不到 ≠ 没有(T-079)。"""
    r = await _get_misc_client().get("https://api.alternative.me/fng/", params={"limit": 0, "format": "json"}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"alternative.me fng HTTP {r.status_code}")
    data = (r.json() or {}).get("data") or []
    if not data:
        raise RuntimeError("alternative.me fng 返回空")
    return data


async def get_coinmetrics_btc(metrics: list[str], start: str, max_pages: int = 20) -> list[dict]:
    """Coin Metrics 社区 API(免密钥)BTC 日度链上指标 → [{time, <metric>: str}]。翻页跟 next_page_url;
    非 200 / 空抛错 —— 读不到 ≠ 没有。11-11 Jazz「MVRV / 恐惧贪婪 / 挖矿收益是中长线择时指标」:MVRV、发行美元价值(Puell 的分子)、算力。"""
    url = "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
    params = {"assets": "btc", "metrics": ",".join(metrics), "start_time": start, "page_size": 10000, "frequency": "1d"}
    out: list[dict] = []
    client = _get_misc_client()
    for _ in range(max_pages):
        r = await client.get(url, params=params, timeout=60)
        if r.status_code != 200:
            raise RuntimeError(f"coinmetrics {','.join(metrics)} HTTP {r.status_code}")
        j = r.json() or {}
        out += j.get("data") or []
        nxt = j.get("next_page_url")
        if not nxt:
            break
        url, params = nxt, None
    if not out:
        raise RuntimeError("coinmetrics 返回空")
    return out


async def get_fred_series(series_id: str, start: str) -> list[tuple[str, float]]:
    """FRED 公开 CSV(免密钥:fredgraph.csv)→ [(observation_date, value)]。缺值('.')跳过;非 200 / 空抛错(T-135)。
    一次只取一条序列(多条 id 会返回 zip)。"""
    r = await _get_misc_client().get("https://fred.stlouisfed.org/graph/fredgraph.csv",
                                     params={"id": series_id, "cosd": start}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"FRED {series_id} HTTP {r.status_code}")
    out: list[tuple[str, float]] = []
    for line in r.text.strip().splitlines()[1:]:
        parts = line.split(",")
        if len(parts) != 2 or parts[1].strip() in ("", "."):
            continue
        try:
            out.append((parts[0].strip(), float(parts[1])))
        except ValueError:
            continue
    if not out:
        raise RuntimeError(f"FRED {series_id} 返回空")
    return out


TFTC_ETF_FLOWS_URL = "https://www.tftc.io/bitcoin-etf-flows/data.json"


async def get_btc_etf_flows() -> list[dict]:
    """美国现货比特币 ETF 的每日净流入(TFTC「The Commoner Bitcoin ETF Tracker」,免密钥 JSON,CC BY 4.0 —— 用到的地方要署名
    「The Commoner Bitcoin ETF Tracker by TFTC, tftc.io/bitcoin-etf-flows」)。2024-01-11 上市日起,每个交易日一条:
    {date, netFlowUsd, totalNetAssetsUsd, btcCloseUsd, perEtfUsd}。非 200 / 没有 days 抛错 —— 读不到 ≠ 0 流入。"""
    r = await _get_misc_client().get(TFTC_ETF_FLOWS_URL, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"TFTC ETF flows HTTP {r.status_code}")
    days = (r.json() or {}).get("days")
    if not isinstance(days, list) or not days:
        raise RuntimeError("TFTC ETF flows 返回里没有 days")
    return days


COINBASE_CANDLES_URL = "https://api.exchange.coinbase.com/products/{product}/candles"


async def get_coinbase_daily(product: str, start: str, end: str) -> list[tuple[str, float]]:
    """Coinbase Exchange 公开日线(免密钥)→ [(UTC 日期, 收盘)],按日期升序。一次最多 300 根,所以区间要 ≤ 300 天。
    返回的每根是 [time, low, high, open, close, volume];非 200 / 不是列表抛错 —— 读不到 ≠ 没有成交。"""
    r = await _get_misc_client().get(COINBASE_CANDLES_URL.format(product=product),
                                     params={"granularity": 86400, "start": f"{start}T00:00:00Z", "end": f"{end}T00:00:00Z"}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"Coinbase {product} HTTP {r.status_code}")
    rows = r.json()
    if not isinstance(rows, list):
        raise RuntimeError(f"Coinbase {product} 返回不是列表")
    out = []
    for c in rows:
        try:
            out.append((datetime.fromtimestamp(int(c[0]), tz=timezone.utc).date().isoformat(), float(c[4])))
        except (TypeError, ValueError, IndexError):
            continue
    return sorted(out)


SHARPE_V1_BASE = "https://www.sharpe.ai/api/v1"
SANTIMENT_GQL = "https://api.santiment.net/graphql"

#: 两家免费档都有月配额(Santiment 约 1,000 次 / 月,Sharpe 10,000 次 / 月);每次调用后记下响应头里的剩余量,
#: 入库循环把它写进 loop_attempt.detail —— 配额快用完时在库里看得见,而不是等 429。
QUOTA_SEEN: dict[str, dict[str, str]] = {"santiment": {}, "sharpe": {}}


def _note_limits(into: dict[str, str], headers: Any, names: tuple[str, ...]) -> None:
    for n in names:
        v = headers.get(n) if headers is not None else None
        if v is not None:
            into[n] = str(v)


async def get_sharpe_v1(path: str, params: dict | None = None) -> dict:
    """Sharpe AI 认证 API(`/api/v1/{path}`,Bearer = 环境变量 SHARPE_AI_KEY,Jazz 10-20 放在 Railway)。
    返回整个 JSON(v1 外层是 {data, meta})。没有 key / 非 200 抛错;错误里不带 key。"""
    key = os.getenv("SHARPE_AI_KEY", "")
    if not key:
        raise RuntimeError("SHARPE_AI_KEY 不在进程环境里")
    r = await _get_misc_client().get(f"{SHARPE_V1_BASE}/{path.lstrip('/')}", params=params or {},
                                     headers={"Authorization": f"Bearer {key}"}, timeout=60)
    _note_limits(QUOTA_SEEN["sharpe"], r.headers, ("x-quota-remaining", "x-quota-limit", "x-ratelimit-remaining"))
    if r.status_code != 200:
        raise RuntimeError(f"Sharpe {path} HTTP {r.status_code}: {r.text[:160]}")
    return r.json()


async def get_santiment_gql(query: str, variables: dict | None = None) -> dict:
    """Santiment GraphQL(POST,`Authorization: Apikey` = 环境变量 SANTIMENT_KEY)。返回 `data`;
    GraphQL 的 errors 或非 200 抛错(错误里不带 key)。免费档:受限指标只给约 1–2 年、且不含最近 30 天。"""
    key = os.getenv("SANTIMENT_KEY", "")
    if not key:
        raise RuntimeError("SANTIMENT_KEY 不在进程环境里")
    r = await _get_misc_client().post(SANTIMENT_GQL, json={"query": query, "variables": variables or {}},
                                      headers={"Authorization": f"Apikey {key}"}, timeout=60)
    _note_limits(QUOTA_SEEN["santiment"], r.headers,
                 ("x-ratelimit-remaining-month", "x-ratelimit-limit-month", "x-ratelimit-remaining-minute"))
    if r.status_code != 200:
        raise RuntimeError(f"Santiment HTTP {r.status_code}: {r.text[:160]}")
    body = r.json()
    if body.get("errors"):
        raise RuntimeError(f"Santiment errors: {str(body['errors'])[:240]}")
    return body.get("data") or {}


async def get_eodhd_eod_range(ticker: str, exchange: str, frm: str) -> list[dict]:
    """EODHD `/eod/{ticker}.{exchange}` 从 frm 起的日线原始行 [{date, open, high, low, close, adjusted_close, volume}]。
    没有 key / 非 200 抛错(T-079)。"""
    if not EODHD_KEY:
        raise RuntimeError("EODHD_API_KEY 不在进程环境里")
    r = await _get_misc_client().get(f"{EODHD_BASE}/eod/{ticker}.{exchange}",
                                     params={"fmt": "json", "api_token": EODHD_KEY, "period": "d", "from": frm},
                                     timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"EODHD eod {ticker}.{exchange} HTTP {r.status_code}")
    rows = r.json()
    if not isinstance(rows, list):
        raise RuntimeError(f"EODHD eod {ticker}.{exchange} 返回的不是列表")
    return rows


#: SEC 要求自报身份的 User-Agent(「机构名 联系邮箱」),不报会被 403(10-15 首跑实测)。
#: 真值只放 Railway 环境变量 SEC_USER_AGENT —— 仓库是公开的,邮箱不进代码(Jazz 10-15)。


def _sec_headers() -> dict:
    ua = (os.environ.get("SEC_USER_AGENT") or "").strip()
    if not ua:
        raise RuntimeError("SEC_USER_AGENT 不在进程环境里(Railway 设「机构名 联系邮箱」,SEC 要求)")
    return {"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}


async def get_sec_ticker_ciks() -> dict[str, int]:
    """SEC `company_tickers.json` → {代码: CIK}(T-098)。一次调用。读不到抛异常。
    EODHD 的基本面我们的套餐没有(403,S-531),美国申报公司的股本走 SEC EDGAR(Jazz 10-14)。"""
    r = await _get_misc_client().get("https://www.sec.gov/files/company_tickers.json", headers=_sec_headers(), timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"SEC company_tickers HTTP {r.status_code}(403 多半是 User-Agent:设 SEC_USER_AGENT)")
    j = r.json() or {}
    rows = j.values() if isinstance(j, dict) else j
    return {str(x["ticker"]).upper(): int(x["cik_str"]) for x in rows if isinstance(x, dict) and x.get("ticker")}


async def get_sec_concept(cik: int, taxonomy: str, tag: str) -> Optional[dict]:
    """SEC XBRL `companyconcept/CIK##########/{taxonomy}/{tag}.json`。
    **404 = 这家公司没报这个概念(多股类公司的分类别事实不在这个接口里),返回 None —— 不是错误**;其他非 200 抛异常。"""
    r = await _get_misc_client().get(
        f"https://data.sec.gov/api/xbrl/companyconcept/CIK{int(cik):010d}/{taxonomy}/{tag}.json",
        headers=_sec_headers(), timeout=30)
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise RuntimeError(f"SEC companyconcept {cik} {tag} HTTP {r.status_code}")
    j = r.json()
    return j if isinstance(j, dict) else None


async def get_sec_frame(taxonomy: str, tag: str, unit: str, ccp: str) -> Optional[dict]:
    """SEC XBRL `frames/{taxonomy}/{tag}/{unit}/{ccp}.json`:**一个期间里所有申报公司**的同一个事实(每家一个点)。
    T-434 ⑤(S-915):`dei/EntityPublicFloat/USD/CY2015Q2I` = 2015 年所有 10-K 申报公司的公众流通市值,含后来退市的。
    404 = 这个期间还没有(或从来没有)这个事实,返回 None;其他非 200 抛异常。"""
    r = await _get_misc_client().get(f"https://data.sec.gov/api/xbrl/frames/{taxonomy}/{tag}/{unit}/{ccp}.json",
                                     headers=_sec_headers(), timeout=60)
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise RuntimeError(f"SEC frames {tag} {ccp} HTTP {r.status_code}")
    j = r.json()
    return j if isinstance(j, dict) else None


async def get_sec_submissions(cik: int) -> Optional[dict]:
    """SEC `submissions/CIK##########.json`:公司名、SIC、现用代码与交易所、注册地、曾用名(S-915)。404 返回 None。"""
    r = await _get_misc_client().get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json",
                                     headers=_sec_headers(), timeout=30)
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise RuntimeError(f"SEC submissions {cik} HTTP {r.status_code}")
    j = r.json()
    return j if isinstance(j, dict) else None


async def get_eodhd_quarterly_history(ticker: str, exchange: str = "US") -> dict:
    """EODHD 基本面里的**历史**部分:每季 EPS(含公布日)与季度利润表(含报送日)。
    返回 {"Earnings": {"History": {...}}, "Financials": {"Income_Statement": {"quarterly": {...}}}} 的原样子树。
    没有 key / 非 200 抛错(T-079:美股 F 支柱按披露日复原 PE 与营收增速)。"""
    if not EODHD_KEY:
        raise RuntimeError("EODHD_API_KEY 不在进程环境里")
    r = await _get_misc_client().get(
        f"{EODHD_BASE}/fundamentals/{ticker}.{exchange}",
        params={"api_token": EODHD_KEY, "fmt": "json",
                "filter": "Earnings::History,Financials::Income_Statement::quarterly"},
        timeout=45)
    if r.status_code != 200:
        body = (r.text or "")[:80].replace(EODHD_KEY, "***") if EODHD_KEY else (r.text or "")[:80]
        raise RuntimeError(f"EODHD fundamentals {ticker}.{exchange} HTTP {r.status_code}: {body}")
    j = r.json()
    if not isinstance(j, dict):
        raise RuntimeError(f"EODHD fundamentals {ticker}.{exchange} 返回的不是对象")
    return j


async def get_github_participation(repo: str) -> list[int]:
    """GitHub `/repos/{repo}/stats/participation` 的 `all`:最近 52 周每周提交数(旧 → 新,最后一个是本周)。
    202(GitHub 还在算)与其他非 200 一律抛错 —— 读不到 ≠ 没有提交(T-079)。"""
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    r = await _get_misc_client().get(f"https://api.github.com/repos/{repo}/stats/participation", headers=headers,
                                     timeout=20, follow_redirects=True)   # 仓库改名会 301(10-11 lido-dao)
    if r.status_code != 200:
        raise RuntimeError(f"GitHub participation {repo} HTTP {r.status_code}"
                           + (" (GitHub 还在计算,下一轮再取)" if r.status_code == 202 else ""))
    weeks = (r.json() or {}).get("all") or []
    if not isinstance(weeks, list) or not weeks:
        raise RuntimeError(f"GitHub participation {repo} 返回空")
    return [int(x) for x in weeks]


async def get_dex_volumes() -> dict:
    """Top DEX volumes from DeFiLlama. TTL: 5 min Redis."""
    key = "dex_volumes"
    cached = _cache_get(key, ttl=300)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    try:
        client = _get_llama_client()
        r = await client.get(f"{LLAMA_BASE}/overview/dexs?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true&dataType=dailyVolume")
        d = r.json()
        protocols = d.get("protocols", [])[:10]
        result = {
            "total_24h": d.get("total24h", 0),
            "total_7d":  d.get("total7d", 0),
            "top_dexs": [{
                "name":        p.get("name"),
                "volume_24h":  p.get("total24h", 0),
                "volume_7d":   p.get("total7d", 0),
                "chains":      p.get("chains", [])[:3],
                "change_1d":   p.get("change_1d", 0),
            } for p in protocols],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        await _redis_set(key, result, ttl=300)
        return _cache_set(key, result)
    except Exception as e:
        return {"error": str(e)}


async def get_protocol_revenues() -> dict:
    """Top protocol fees and revenues (protocol earnings). TTL: 10 min Redis."""
    key = "revenues"
    cached = _cache_get(key, ttl=600)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    try:
        client = _get_llama_client()
        r = await client.get(f"{LLAMA_BASE}/overview/fees?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true&dataType=dailyFees")
        d = r.json()
        protocols = d.get("protocols", [])[:10]
        result = {
            "total_fees_24h": d.get("total24h", 0),
            "top_protocols": [{
                "name":      p.get("name"),
                "fees_24h":  p.get("total24h", 0),
                "fees_7d":   p.get("total7d", 0),
                "category":  p.get("category"),
            } for p in protocols],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        await _redis_set(key, result, ttl=600)
        return _cache_set(key, result)
    except Exception as e:
        return {"error": str(e)}


async def get_vc_raises(limit: int = 100) -> list[dict]:
    """
    VC funding rounds from multiple free sources.
    Priority: 1) DeFiLlama /raises (if available) 2) RSS headline extraction 3) CoinGecko recently added
    Returns up to `limit` rounds sorted by date desc, last 180 days.
    Amount is returned in USD.
    TTL: 1h in-memory + 1h Redis.
    """
    import re as _re
    import xml.etree.ElementTree as _ET

    key = f"vc_raises_v5:{limit}"
    cached = _cache_get(key, ttl=3600)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    raises: list[dict] = []
    cutoff = datetime.now(timezone.utc).timestamp() - 180 * 86400

    # ── Source 0: CryptoRank v2 (primary — DeFiLlama /raises paywalled 2026-06) ─
    # Structured funding-round API. Gated on CRYPTORANK_API_KEY; no-ops cleanly
    # (returns []) when the key is absent so RSS still carries the panel.
    async def _fetch_cryptorank() -> list:
        if not CRYPTORANK_KEY:
            return []
        try:
            client = _get_misc_client()
            resp = await client.get(
                # Correct v2 path. NOTE: gated to paid tiers — free tier returns 403
                # ("not available in your tariff plan"); handled below → RSS fallback.
                # Activates automatically once the CryptoRank plan is upgraded.
                "https://api.cryptorank.io/v2/currencies/funding-rounds",
                headers={"X-Api-Key": CRYPTORANK_KEY},
                params={"limit": min(limit, 100), "sortBy": "announcementDate", "sortDirection": "DESC"},
                timeout=15,
            )
            if resp.status_code != 200:
                _logger.info(f"[VC_RAISES] CryptoRank HTTP {resp.status_code} "
                             f"({'tariff-gated — upgrade plan' if resp.status_code == 403 else 'unavailable'})")
                return []
            payload = resp.json()
            rows = payload.get("data") if isinstance(payload, dict) else payload
            if not isinstance(rows, list):
                return []
            items = []
            for r in rows:
                # Project name — CryptoRank nests it under a few possible keys
                name = (
                    r.get("name")
                    or (r.get("project") or {}).get("name")
                    or (r.get("keysData") or {}).get("name")
                    or (r.get("coin") or {}).get("name")
                    or "Unknown"
                )
                # Date — ISO string → epoch
                date_ts = 0
                adate = r.get("announcementDate") or r.get("date")
                if adate:
                    try:
                        date_ts = int(datetime.fromisoformat(str(adate).replace("Z", "+00:00")).timestamp())
                    except Exception:
                        date_ts = 0
                if date_ts and date_ts < cutoff:
                    continue
                amount_usd = _safe_float(r.get("raise")) or 0
                funds = r.get("funds") or []
                lead = [f.get("name") for f in funds if f.get("isLead") and f.get("name")]
                allf = [f.get("name") for f in funds if f.get("name")]
                cat = r.get("category") or (r.get("project") or {}).get("category") or "Crypto"
                items.append({
                    "name":             name,
                    "amount":           int(amount_usd),
                    "amount_disclosed": amount_usd > 0,
                    "round":            r.get("stage") or r.get("type") or "—",
                    "date":             date_ts,
                    "category":         cat,
                    "categoryGroup":    cat,
                    "sector":           cat,
                    "chains":           [],
                    "leadInvestors":    lead,
                    "investors":        allf,
                    "valuation":        _safe_float(r.get("valuation")),
                    "description":      "",
                    "link":             r.get("announcementLink") or "",
                    "source":           "cryptorank",
                })
            return items
        except Exception as e:
            _logger.warning(f"[VC_RAISES] CryptoRank error: {e}")
            return []

    # ── Source 1: DeFiLlama /raises (may be paywalled — best-effort) ─────────
    async def _fetch_defillama() -> list:
        try:
            client = _get_llama_client()
            resp = await client.get("https://api.llama.fi/raises", timeout=15)
            if resp.status_code != 200:
                _logger.info(f"[VC_RAISES] DeFiLlama /raises HTTP {resp.status_code} (likely paywalled)")
                return []
            data = resp.json()
            if isinstance(data, str) and "upgrade" in data.lower():
                _logger.info("[VC_RAISES] DeFiLlama /raises is paywalled")
                return []
            raw = data.get("raises") or data.get("data") or []
            if not raw:
                return []

            items = []
            for r in raw:
                raw_amount = r.get("amount")
                date_ts    = r.get("date") or 0
                if date_ts < cutoff:
                    continue
                lead  = r.get("leadInvestors") or []
                other = r.get("otherInvestors") or []
                items.append({
                    "name":          r.get("name") or r.get("project") or "Unknown",
                    "amount":        int((raw_amount or 0) * 1_000_000),
                    "amount_disclosed": raw_amount is not None and raw_amount > 0,
                    "round":         r.get("round") or r.get("roundType") or "—",
                    "date":          date_ts,
                    "category":      r.get("category") or "DeFi",
                    "categoryGroup": r.get("category") or "DeFi",
                    "sector":        r.get("sector") or r.get("category") or "DeFi",
                    "chains":        (r.get("chains") or [])[:3],
                    "leadInvestors": lead,
                    "investors":     lead + other,
                    "description":   (r.get("description") or "")[:200],
                    "source":        "defillama",
                })
            return items
        except Exception as e:
            _logger.warning(f"[VC_RAISES] DeFiLlama error: {e}")
            return []

    # ── Source 2: RSS feeds — extract structured funding data from headlines ──
    _FUNDING_RSS = [
        {"url": "https://www.theblock.co/rss.xml",      "source": "The Block"},
        {"url": "https://blockworks.co/feed",            "source": "Blockworks"},
        {"url": "https://cryptoslate.com/feed/",         "source": "CryptoSlate"},
        {"url": "https://bitcoinmagazine.com/feed",      "source": "Bitcoin Magazine"},
        {"url": "https://cointelegraph.com/rss",         "source": "CoinTelegraph"},
        {"url": "https://www.coindesk.com/arc/outboundfeeds/rss/", "source": "CoinDesk"},
        {"url": "https://thedefiant.io/feed",            "source": "The Defiant"},
        {"url": "https://www.dlnews.com/arc/outboundfeeds/rss/", "source": "DL News"},
    ]

    # Regex patterns for extracting funding data from headlines
    _AMOUNT_PAT = _re.compile(
        r"\$\s*([\d,.]+)\s*(million|mln|m(?:il)?|billion|bln|b)\b",
        _re.IGNORECASE,
    )
    _ROUND_PAT = _re.compile(
        r"(seed|pre-seed|series\s*[a-f]|strategic|private|extension|bridge|token\s*sale|ido|ieo)",
        _re.IGNORECASE,
    )
    _RAISE_PAT = _re.compile(
        r"(raise[sd]?|secures?|closes?|bags?|lands?|nabs?|snags?|completes?|announces?)\s+\$",
        _re.IGNORECASE,
    )
    _INVESTOR_PAT = _re.compile(
        r"(?:led\s+by|from|backed\s+by|with\s+participation\s+from)\s+([A-Z][\w\s&',]+?)(?:\s+and\s+|,|\.|$)",
        _re.IGNORECASE,
    )

    def _parse_amount(text: str) -> int:
        """Extract USD amount from text. Returns 0 if not found."""
        m = _AMOUNT_PAT.search(text)
        if not m:
            return 0
        num = float(m.group(1).replace(",", ""))
        unit = m.group(2).lower()
        if unit.startswith("b"):
            return int(num * 1_000_000_000)
        return int(num * 1_000_000)

    # Generic aggregate terms that are NOT real company names — block these
    _GENERIC_NAME_BLOCKLIST = {
        "crypto companies", "crypto firms", "crypto startups", "crypto projects",
        "web3 companies", "web3 firms", "web3 startups", "web3 projects",
        "blockchain companies", "blockchain firms", "blockchain startups",
        "defi projects", "defi protocols", "defi companies",
        "nft projects", "nft companies", "metaverse projects",
        "bitcoin companies", "ethereum companies", "solana projects",
        "tech companies", "tech startups", "fintech companies",
        "ai companies", "ai startups", "artificial intelligence companies",
        "gaming companies", "gaming startups",
        "investment firm", "venture capital", "crypto funds",
        "report", "analysis", "weekly", "monthly", "quarterly", "annual",
        "the report", "a report", "new report",
    }

    def _parse_project_name(title: str) -> str:
        """Extract project name from a funding headline."""
        # Common patterns: "ProjectName raises $X", "ProjectName secures $X"
        for pat in [
            r"^([A-Z][\w.]+(?:\s+\w+){0,3}?)\s+(?:raise|secure|close|bag|land|nab|snag|complete|announce)",
            r"^([A-Z][\w.]+(?:\s+\w+){0,2}?)\s+(?:gets?|nets?|receives?)",
        ]:
            m = _re.match(pat, title, _re.IGNORECASE)
            if m:
                name = m.group(1).strip()
                # Clean up trailing conjunctions/prepositions
                name = _re.sub(r"\s+(has|have|to|in|for|the)\s*$", "", name, flags=_re.IGNORECASE)
                # Reject generic aggregate names (industry-level headlines, not company rounds)
                if name.lower() in _GENERIC_NAME_BLOCKLIST:
                    return ""
                if len(name) > 2 and len(name) < 60:
                    return name
        return ""

    # Loose pre-filter: only items that plausibly mention funding get sent to the LLM.
    _FUND_HINT = _re.compile(
        r"\b(raise[sd]?|funding|round|seed|series\s*[a-f]|million|billion|backed|"
        r"investment|secures?|closes?|strategic|venture)\b", _re.IGNORECASE)

    async def _rss_llm_extract() -> list | None:
        """LLM extraction over raw RSS items. None ⇒ unavailable → regex fallback."""
        try:
            from src.data.market.llm_extract import llm_extract_rounds, llm_configured
        except ImportError:
            from data.market.llm_extract import llm_extract_rounds, llm_configured
        if not llm_configured():
            return None
        candidates = []
        cid = 0
        try:
            async with httpx.AsyncClient(
                headers={"User-Agent": "CometCloud/1.0 vc-tracker"}, timeout=8,
            ) as client:
                tasks = [client.get(f["url"], follow_redirects=True) for f in _FUNDING_RSS]
                results = await asyncio.gather(*tasks, return_exceptions=True)
                for feed_info, result in zip(_FUNDING_RSS, results):
                    if isinstance(result, Exception) or result.status_code != 200:
                        continue
                    try:
                        root = _ET.fromstring(result.text)
                    except Exception:
                        continue
                    channel = root.find("channel")
                    if channel is None:
                        continue
                    for item in channel.findall("item")[:25]:
                        title = (item.findtext("title") or "").strip()
                        desc = _re.sub(r"<[^>]+>", " ", item.findtext("description") or "")
                        desc = _re.sub(r"\s+", " ", desc).strip()[:250]
                        if not _FUND_HINT.search(title + " " + desc):
                            continue
                        date_ts = 0
                        pub_date = (item.findtext("pubDate") or "").strip()
                        if pub_date:
                            try:
                                from email.utils import parsedate_to_datetime
                                date_ts = int(parsedate_to_datetime(pub_date).timestamp())
                            except Exception:
                                pass
                        if date_ts and date_ts < cutoff:
                            continue
                        cid += 1
                        candidates.append({"id": cid, "title": title, "summary": desc,
                                           "source": feed_info["source"], "date_ts": date_ts})
        except Exception as e:
            _logger.warning(f"[VC_RAISES] RSS raw fetch error: {e}")
            return None
        if not candidates:
            return []
        return await llm_extract_rounds(candidates[:60], cutoff)

    async def _fetch_rss_raises() -> list:
        # Prefer LLM extraction (robust to phrasing); fall back to regex below.
        llm_rows = await _rss_llm_extract()
        if llm_rows is not None:
            return llm_rows

        items = []
        try:
            async with httpx.AsyncClient(
                headers={"User-Agent": "CometCloud/1.0 vc-tracker"},
                timeout=8,
            ) as client:
                tasks = [client.get(f["url"], follow_redirects=True) for f in _FUNDING_RSS]
                results = await asyncio.gather(*tasks, return_exceptions=True)

                for feed_info, result in zip(_FUNDING_RSS, results):
                    if isinstance(result, Exception) or result.status_code != 200:
                        continue
                    try:
                        root = _ET.fromstring(result.text)
                    except Exception:
                        continue

                    channel = root.find("channel")
                    if channel is None:
                        continue

                    for item in channel.findall("item")[:20]:
                        title = (item.findtext("title") or "").strip()
                        desc  = (item.findtext("description") or "").strip()
                        # Strip HTML from description
                        desc = _re.sub(r"<[^>]+>", " ", desc)
                        desc = _re.sub(r"\s+", " ", desc).strip()[:250]

                        # Must look like a funding headline
                        if not _RAISE_PAT.search(title + " " + desc):
                            continue

                        amount = _parse_amount(title + " " + desc)
                        project = _parse_project_name(title)
                        if not project:
                            continue

                        # Parse round type
                        round_m = _ROUND_PAT.search(title + " " + desc)
                        round_type = round_m.group(1).strip().title() if round_m else "Funding"

                        # Parse investors
                        investors = []
                        inv_m = _INVESTOR_PAT.search(title + " " + desc)
                        if inv_m:
                            inv_str = inv_m.group(1).strip()
                            investors = [v.strip() for v in _re.split(r",\s*|\s+and\s+", inv_str) if v.strip()][:5]

                        # Parse date
                        pub_date = (item.findtext("pubDate") or "").strip()
                        date_ts = 0
                        if pub_date:
                            try:
                                from email.utils import parsedate_to_datetime
                                date_ts = int(parsedate_to_datetime(pub_date).timestamp())
                            except Exception:
                                pass

                        if date_ts and date_ts < cutoff:
                            continue

                        # Classify category
                        text_lower = (title + " " + desc).lower()
                        if any(k in text_lower for k in ["rwa", "real world", "tokeniz"]):
                            category = "RWA"
                        elif any(k in text_lower for k in ["defi", "dex", "lending", "yield", "amm"]):
                            category = "DeFi"
                        elif any(k in text_lower for k in ["l1", "l2", "layer", "chain", "rollup"]):
                            category = "Infrastructure"
                        elif any(k in text_lower for k in ["ai", "machine learning", "llm"]):
                            category = "AI"
                        elif any(k in text_lower for k in ["game", "gaming", "metaverse", "nft"]):
                            category = "Gaming"
                        elif any(k in text_lower for k in ["bitcoin", "btc", "mining"]):
                            category = "Bitcoin"
                        else:
                            category = "DeFi"

                        items.append({
                            "name":          project,
                            "amount":        amount,
                            "amount_disclosed": amount > 0,
                            "round":         round_type,
                            "date":          date_ts or int(datetime.now(timezone.utc).timestamp()),
                            "category":      category,
                            "categoryGroup": category,
                            "sector":        category,
                            "chains":        [],
                            "leadInvestors": investors,
                            "investors":     investors,
                            "description":   desc[:200] if desc else title[:200],
                            "source":        feed_info["source"],
                        })
        except Exception as e:
            _logger.warning(f"[VC_RAISES] RSS extraction error: {e}")
        return items

    # ── Source 3: CoinGecko recently added coins (proxy for funded projects) ──
    async def _fetch_cg_recent() -> list:
        if not CG_API_KEY:
            return []
        items = []
        try:
            client = _get_cg_client()
            resp = await client.get(
                f"{CG_PRO_BASE}/coins/markets",
                headers=_cg_headers(),
                params={
                    "vs_currency": "usd",
                    "order": "id_asc",
                    "per_page": 30,
                    "page": 1,
                    "sparkline": "false",
                    "price_change_percentage": "7d",
                    "category": "recently-added",
                },
                timeout=15,
            )
            if resp.status_code != 200:
                return []
            coins = resp.json()
            for coin in coins:
                mcap = coin.get("market_cap") or 0
                if mcap < 100_000:
                    continue  # skip dust
                items.append({
                    "name":          coin.get("name") or "Unknown",
                    "amount":        0,
                    "amount_disclosed": False,
                    "round":         "Token Launch",
                    "date":          int(datetime.now(timezone.utc).timestamp()),
                    "category":      "DeFi",
                    "categoryGroup": "DeFi",
                    "sector":        "DeFi",
                    "chains":        [],
                    "leadInvestors": [],
                    "investors":     [],
                    "description":   f"Recently listed · Market cap ${mcap / 1e6:.1f}M" if mcap > 0 else "Recently listed on CoinGecko",
                    "source":        "coingecko",
                })
        except Exception as e:
            _logger.warning(f"[VC_RAISES] CoinGecko recent error: {e}")
        return items

    # ── Fetch all sources concurrently ───────────────────────────────────────
    try:
        cr_data, llama_data, rss_data, cg_data = await asyncio.gather(
            _fetch_cryptorank(),
            _fetch_defillama(),
            _fetch_rss_raises(),
            _fetch_cg_recent(),
            return_exceptions=True,
        )
        # Merge — priority: CryptoRank > DeFiLlama > RSS > CoinGecko
        for src in [cr_data, llama_data, rss_data, cg_data]:
            if isinstance(src, list):
                raises.extend(src)

        # Deduplicate by normalised project name
        seen: set = set()
        deduped = []
        for r in raises:
            norm = (r["name"] or "").lower().strip().replace(" ", "")[:30]
            if norm and norm not in seen:
                seen.add(norm)
                deduped.append(r)

        deduped.sort(key=lambda x: x.get("date", 0) or 0, reverse=True)
        result = deduped[:limit]

        sources = set()
        for r in result:
            sources.add(r.get("source", ""))
        _logger.info(f"[VC_RAISES] {len(result)} raises from {sources}")

        if result:
            await _redis_set(key, result, ttl=3600)
            await _redis_set(f"{key}:stale", result, ttl=86400)
            return _cache_set(key, result)

        stale = await _redis_get(f"{key}:stale")
        return stale or []
    except Exception as e:
        _logger.warning(f"[VC_RAISES] Error: {e}")
        stale = await _redis_get(f"{key}:stale")
        return stale or []


async def get_token_unlocks(days_ahead: int = 30) -> list[dict]:
    """
    Upcoming token unlocks from DeFiLlama /emissions endpoint.
    Note: DeFiLlama paywalled /emissions as of ~May 2026.
    Returns [] gracefully — never returns mock/fabricated data.
    TTL: 2h in-memory + 2h Redis.
    """
    key = f"token_unlocks_v1:{days_ahead}"
    cached = _cache_get(key, ttl=7200)
    if cached is not None:
        return cached
    r_cached = await _redis_get(key)
    if r_cached is not None:
        return _cache_set(key, r_cached)

    try:
        client = _get_llama_client()
        resp = await client.get("https://api.llama.fi/emissions", timeout=15)
        if resp.status_code != 200:
            _logger.info(f"[TOKEN_UNLOCKS] DeFiLlama /emissions HTTP {resp.status_code} (likely paywalled)")
            return _cache_set(key, [])

        # Check for paywall response
        text = resp.text.strip()
        if "upgrade" in text.lower() or "paid" in text.lower():
            _logger.info("[TOKEN_UNLOCKS] DeFiLlama /emissions is paywalled")
            return _cache_set(key, [])

        data = resp.json()
        now_ts = datetime.now(timezone.utc).timestamp()
        cutoff_ts = now_ts + days_ahead * 86400

        unlocks: list[dict] = []
        protocols = data if isinstance(data, list) else data.get("protocols", [])
        for proto in protocols:
            name = proto.get("name") or proto.get("protocol") or "Unknown"
            events = proto.get("events") or proto.get("upcomingEvent") or []
            if not isinstance(events, list):
                events = [events] if events else []
            for ev in events:
                ts = ev.get("timestamp") or ev.get("ts") or 0
                if not ts or ts < now_ts or ts > cutoff_ts:
                    continue
                amount_usd = ev.get("value") or ev.get("amount_usd") or 0
                days_until = int((ts - now_ts) / 86400)
                unlocks.append({
                    "protocol":   name,
                    "date":       datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(),
                    "timestamp":  int(ts),
                    "amount_usd": amount_usd,
                    "type":       ev.get("type") or ev.get("category") or "unlock",
                    "days_until": days_until,
                })

        unlocks.sort(key=lambda x: x["timestamp"])
        result = unlocks[:50]
        await _redis_set(key, result, ttl=7200)
        return _cache_set(key, result)
    except Exception as e:
        _logger.warning(f"[TOKEN_UNLOCKS] Error: {e}")
        return _cache_set(key, [])


# ══════════════════════════════════════════════════════════════════════════════
# ALTERNATIVE.ME — Fear & Greed Index (free, no key, full history)
# ══════════════════════════════════════════════════════════════════════════════

async def get_fear_greed(limit: int = 30) -> dict:
    """Crypto Fear & Greed Index. limit=1 for current, limit=30 for history. TTL: 1 hr Redis."""
    key = f"fng:{limit}"
    cached = _cache_get(key, ttl=3600)  # updates daily
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    try:
        client = _get_misc_client()
        r = await client.get(f"https://api.alternative.me/fng/?limit={limit}")
        data = r.json().get("data", [])
        result = {
            "current": {
                "value":     int(data[0]["value"]),
                "label":     data[0]["value_classification"],
                "timestamp": data[0]["timestamp"],
            } if data else {},
            "history": [{
                "value":     int(d["value"]),
                "label":     d["value_classification"],
                "timestamp": d["timestamp"],
                "date":      datetime.fromtimestamp(int(d["timestamp"]), tz=timezone.utc).strftime("%Y-%m-%d"),
            } for d in data],
            "source": "alternative.me",
        }
        await _redis_set(key, result, ttl=3600)
        return _cache_set(key, result)
    except Exception as e:
        return {"error": str(e)}


# ══════════════════════════════════════════════════════════════════════════════
# COINGECKO PRO — Market global, trending, GeckoTerminal on-chain, derivatives
# Requires COINGECKO_API_KEY in Railway env vars.
# Pro base: https://pro-api.coingecko.com/api/v3
# GeckoTerminal on-chain data accessible via /onchain/* (included in Pro plan).
# Rate limit: up to 500 calls/min on Pro tier.
# ══════════════════════════════════════════════════════════════════════════════

CG_PRO_BASE = "https://pro-api.coingecko.com/api/v3"
CG_API_KEY  = os.getenv("COINGECKO_API_KEY", "")

def _cg_headers() -> dict:
    """Attach Pro API key header. Falls back gracefully if key absent."""
    return {"x-cg-pro-api-key": CG_API_KEY} if CG_API_KEY else {}


async def get_cg_top_holders(address: str, network: str = "eth", holders: int = 50) -> dict:
    """CoinGecko Analyst 档的链上前 N 大持有人(`/onchain/networks/{network}/tokens/{address}/top_holders`,
    非 Solana 最多 50,Solana 最多 40;Beta,缓存 60 秒)。T-004:持币集中度改走这里(S-268 早已登记,
    Moralis 的 key 08-31 起没了)。返回 {holders, last_updated_at} 或 {error} —— 读不到写明原因,不返回空列表冒充「没有持有人」。"""
    if not CG_API_KEY:
        return {"error": "COINGECKO_API_KEY not set"}
    try:
        client = _get_cg_client()
        r = await client.get(f"{CG_PRO_BASE}/onchain/networks/{network}/tokens/{address}/top_holders",
                             headers=_cg_headers(), params={"holders": str(holders)})
        if r.status_code != 200:
            return {"error": f"HTTP {r.status_code}: {r.text[:200]}"}
        attrs = ((r.json() or {}).get("data") or {}).get("attributes") or {}
        hs = attrs.get("holders")
        if not isinstance(hs, list):
            return {"error": "响应里没有 holders 列表"}
        return {"holders": hs, "last_updated_at": attrs.get("last_updated_at")}
    except Exception as e:                                    # noqa: BLE001
        return {"error": f"{type(e).__name__}: {str(e)[:200]}"}


async def _cmc_global_fallback() -> dict | None:
    """CoinGecko `/global` 拿不到时的 CMC 免费档兜底(S-894)。

    **必须标来源**:两家的市值口径不同(纳入的币种集合、算法都不一样)。
    换了源却不标,数字看着一样、其实不是一回事 —— 那比没有数据更难发现
    (S-262/S-396 家族)。

    ETH 占比、DeFi 市值这里**没接** ⇒ 那两个字段是 **None,不是 0**(CMC 的回包里其实有 `eth_dominance` /
    `defi_market_cap`,但快照表没存这两列;只在活取那条路上给会让同一个接口时有时无,所以两条路都不给)。
    「没有数据」塌成「0」会把「读不到」变成「真的没有」。
    """
    # S-908(2026-11-23):先读 `market_snapshot`(后台每 30 分钟落一份),不够新才打活的。
    # 以前这里每次缓存过期都打一笔 CMC ⇒ 自设的日预算几小时就打光,打光以后这个面就暗了。
    _as_of = None
    try:
        from src.data.market.market_snapshot import cmc_latest_shaped
        _snap = await cmc_latest_shaped()
        m = _snap.get("global") or {}
        _as_of = _snap.get("as_of") if m else None
    except Exception:
        m = {}
    if not m:
        try:
            from src.data.market.cmc_provider import cmc_global_metrics
            m = await cmc_global_metrics()
        except Exception:
            return None
    if not m:
        return None
    return {
        "data_as_of":          _as_of,          # 来自快照时 = 快照时刻;活取 = None(就是现在)
        "btc_dominance":       m.get("btc_dominance_pct"),
        "eth_dominance":       None,
        "total_market_cap_usd": m.get("total_market_cap_usd"),
        "mcap_change_pct_24h": m.get("total_market_cap_change_24h_pct"),
        "volume_24h_usd":      m.get("total_volume_24h_usd"),
        "defi_market_cap":     None,
        "defi_to_total_ratio": None,
        "active_cryptocurrencies": m.get("active_cryptocurrencies"),
        "markets":             m.get("markets"),
        "source":              "coinmarketcap",
    }


async def get_cg_global_raw() -> dict | None:
    """CoinGecko `/global` 的**原始** `data` 段 —— 仓库里**唯一**打这个端点的地方。

    **为什么要有这一层(S-895 阶段 2)。** 收口前仓库里有**四个** `/global`
    实现:`get_cg_global()`、`get_macro_pulse()` 内嵌的那一份、
    `cis_provider.fetch_cg_global()`、`global_history.fetch_today()`。
    四个实现 ⇒ 四个额度池、四种降级语义、四个缓存键
    ⇒ 「今天 `/global` 打了几次」没人答得上来(`/internal/cg-quota` 只能报总数,
    分不出是哪一条路打的)。

    这一层是**唯一**的 HTTP 实现,带 180s 缓存(与 `get_cg_global()` 同口径);
    上面的人各自按自己的形状去用 —— **形状不同不是重复,机制相同才是**
    (`SPINE.md:188-191`「不能给出不同答案 ⇒ 是重复」)。

    **永不换源。** 换源(CMC 兜底)是 `get_cg_global()` 的决定,不是取数层的:
    轨迹类消费者(`global_history`)要的是**同源可比**的序列,换一次源就污染一次
    (`DATA_ARCHITECTURE.md:70`「source 是键,不是备注」)。

    返回 None = 没拿到(闸门拒了 / 上游 5xx / 响应里没有 `data`)。
    """
    key = "cg_global_raw"
    cached = _cache_get(key, ttl=180)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)
    base = CG_PRO_BASE if CG_API_KEY else "https://api.coingecko.com/api/v3"
    try:
        client = _get_cg_client()
        r = await client.get(f"{base}/global", headers=_cg_headers())
        r.raise_for_status()
        data = (r.json() or {}).get("data") or {}
        if not data:
            return None
        await _redis_set(key, data, ttl=180)
        return _cache_set(key, data)
    except Exception as e:                                    # noqa: BLE001
        _logger.warning("[CG_GLOBAL] raw /global failed: %s", e)
        return None


async def get_cg_global() -> dict:
    """
    CoinGecko global market data.
    Returns: btc_dominance, btc_dom_change_24h (approx), total_market_cap,
             mcap_change_pct_24h, defi_market_cap, defi_to_total_ratio,
             volume_24h, active_cryptocurrencies.
    TTL: 3 min.

    S-894:CG 失败(额度用尽 / 熔断 / 上游 5xx)时换 CMC 免费档兜底,结果带
    `source` 标明是哪一家。**兜底不是替换** —— 正常路径仍是 CoinGecko,
    口径不变。

    S-895 阶段 2:HTTP 由 `get_cg_global_raw()`(唯一实现)承担;本函数只做两件事 ——
    **形状适配** 与 **换源决定**。
    """
    key = "cg_global"
    cached = _cache_get(key, ttl=180)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)
    if not CG_API_KEY:
        return {"error": "COINGECKO_API_KEY not set"}
    d = await get_cg_global_raw()
    if d:
        btc_dom  = d.get("market_cap_percentage", {}).get("btc", 0)
        eth_dom  = d.get("market_cap_percentage", {}).get("eth", 0)
        mcaps    = d.get("total_market_cap", {})
        total_usd = mcaps.get("usd", 0)
        defi_mcap = d.get("total_market_cap_defi_usd") or d.get("defi_market_cap", 0) or 0
        result = {
            "btc_dominance":       round(btc_dom, 2),
            "eth_dominance":       round(eth_dom, 2),
            "total_market_cap_usd": total_usd,
            "mcap_change_pct_24h": round(d.get("market_cap_change_percentage_24h_usd", 0), 2),
            "volume_24h_usd":      d.get("total_volume", {}).get("usd", 0),
            "defi_market_cap":     defi_mcap,
            "defi_to_total_ratio": round(defi_mcap / total_usd * 100, 2) if total_usd else 0,
            "active_cryptocurrencies": d.get("active_cryptocurrencies", 0),
            "markets":             d.get("markets", 0),
            "source":              "coingecko",
        }
        await _redis_set(key, result, ttl=180)
        return _cache_set(key, result)
    # CG 拿不到(闸门拒了 / 上游 5xx)⇒ CMC 免费档兜底
    _cmc = await _cmc_global_fallback()
    if _cmc:
        await _redis_set(key, _cmc, ttl=180)
        return _cache_set(key, _cmc)
    # ⚠ 失败形态要列全(2026-11-21 补):原来只写「闸门拒了 / 上游 5xx」,
    # **漏了「授权被拒(401/403)」** —— 而那正是这次整片暗的真成因(订阅被停)。
    # 一个连自己可能怎么失败都没列全的分类,下游就不会为那种失败做特别处理。
    return {"error": "CoinGecko /global unavailable "
                     "(gate denied, auth rejected 401/403, upstream 5xx, or empty data)"}


async def get_cg_trending_payload(ttl: int = 300) -> list:
    """`/search/trending` 的**唯一**取数口(S-895 阶段 5)。

    返回 raw `coins` 列表(按热度排序)。**读不到返回空列表** —— 与两个消费方
    原来的降级语义一致(前端那栏显示空的,不是 500)。

    ⚠ **为什么原来有两条活路**:前端那栏(`get_cg_trending`,top-7 带明细)与
    CIS 的 S-pillar(`get_trending_map`,top-15 的 symbol→名次)**问的是同一个
    端点、同一组参数(端点不接受参数)** —— 却各打各的、各存各的缓存 ⇒ 同一个
    5 分钟窗口里可能打两次。现在取数收敛到这一处,两个消费方各自派生。
    """
    key = "cg_trending_payload"
    cached = _cache_get(key, ttl=ttl)
    if cached is not None:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)
    if not CG_API_KEY:
        return []
    try:
        client = _get_cg_client()
        _count_external("/search/trending")
        r = await client.get(f"{CG_PRO_BASE}/search/trending", headers=_cg_headers())
        r.raise_for_status()
        coins = (r.json() or {}).get("coins") or []
        if not isinstance(coins, list):
            return []
        await _redis_set(key, coins, ttl=ttl)
        return _cache_set(key, coins)
    except Exception as e:                                    # noqa: BLE001
        _logger.warning(f"[CG_TRENDING] {type(e).__name__}: {e}")
        return []


async def get_cg_trending() -> list:
    """
    CoinGecko trending coins (top 7 in 24h by search volume).
    Each entry: symbol, name, market_cap_rank, price_change_24h, score.
    TTL: 5 min.

    S-895 阶段 5:取数走 `get_cg_trending_payload`(与 CIS 的 trending map 共用)。
    """
    key = "cg_trending"
    cached = _cache_get(key, ttl=300)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)
    coins = await get_cg_trending_payload()
    result = []
    for c in coins[:7]:
        item  = c.get("item", {})
        pdata = item.get("data", {})
        result.append({
            "symbol":         item.get("symbol", "").upper(),
            "name":           item.get("name", ""),
            "market_cap_rank": item.get("market_cap_rank"),
            "score":          item.get("score", 0),          # 0=highest
            "price_change_24h": pdata.get("price_change_percentage_24h", {}).get("usd", 0),
            "sparkline":      pdata.get("sparkline"),
        })
    await _redis_set(key, result, ttl=300)
    return _cache_set(key, result)


async def get_trending_map() -> dict[str, int]:
    """
    Returns {SYMBOL: trending_rank} for top-15 CoinGecko trending coins.
    Rank 1 = highest search volume. Used by cis_provider S-pillar scoring.
    Cached 5 min.

    S-895 阶段 5:取数走 `get_cg_trending_payload` —— 与前端那栏共用一次取数。
    """
    key = "cg_trending_map"
    r_cached = await _redis_get(key)
    if r_cached and isinstance(r_cached, dict):
        return r_cached
    # Extend to top-15 for wider coverage
    coins = await get_cg_trending_payload()
    trend_map = {}
    for i, c in enumerate(coins[:15]):
        sym = c.get("item", {}).get("symbol", "").upper()
        if sym:
            trend_map[sym] = i + 1   # rank 1-based
    await _redis_set(key, trend_map, ttl=300)
    return trend_map


async def get_gecko_terminal_pools(network: str = "eth", limit: int = 10) -> list:
    """
    GeckoTerminal trending DEX pools for a network (via CoinGecko Pro /onchain).
    Returns top pools with price_change_24h, volume_24h_usd, reserve_in_usd (TVL),
    base_token_symbol, pool_address.
    Supported networks: eth, solana, bsc, arbitrum, base, polygon_pos, optimism.
    TTL: 2 min.
    """
    key = f"gt_pools:{network}"
    cached = _cache_get(key, ttl=120)
    if cached:
        return cached
    if not CG_API_KEY:
        return []
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)
    try:
        client = _get_cg_client()
        url = f"{CG_PRO_BASE}/onchain/networks/{network}/trending_pools"
        r   = await client.get(url, headers=_cg_headers(),
                               params={"include": "base_token,quote_token", "page": 1})
        r.raise_for_status()
        pools = r.json().get("data", [])[:limit]
        result = []
        for p in pools:
            attrs = p.get("attributes", {})
            base  = (p.get("relationships", {})
                       .get("base_token", {}).get("data", {}).get("id", "")) or ""
            # Extract base symbol from included or attributes
            sym = attrs.get("base_token_price_usd") and attrs.get("name", "").split("/")[0].strip()
            result.append({
                "pool_address":       p.get("id", "").split("_")[-1] if "_" in p.get("id","") else p.get("id",""),
                "name":               attrs.get("name", ""),
                "base_token":         attrs.get("name", "").split("/")[0].strip().upper(),
                "network":            network,
                "price_change_5m":    float(attrs.get("price_change_percentage", {}).get("m5", 0) or 0),
                "price_change_1h":    float(attrs.get("price_change_percentage", {}).get("h1", 0) or 0),
                "price_change_24h":   float(attrs.get("price_change_percentage", {}).get("h24", 0) or 0),
                "volume_24h_usd":     float(attrs.get("volume_usd", {}).get("h24", 0) or 0),
                "reserve_usd":        float(attrs.get("reserve_in_usd", 0) or 0),
                "transactions_24h":   (attrs.get("transactions", {}).get("h24", {}).get("buys", 0) or 0) +
                                      (attrs.get("transactions", {}).get("h24", {}).get("sells", 0) or 0),
                "fdv_usd":            float(attrs.get("fdv_usd", 0) or 0),
            })
        await _redis_set(key, result, ttl=120)
        return _cache_set(key, result)
    except Exception as e:
        return []


async def get_cg_markets_raw(ids: list[str], *, sparkline: bool = True,
                             timeout: float | None = None) -> list | None:
    """CoinGecko `/coins/markets`(**按 id 取**这个形状)的**唯一** HTTP 实现。

    **为什么要有这一层(S-895 阶段 2)。** `/coins/markets` 曾有两个**同形状**
    实现:`get_cg_markets()`(前端路由用)与 `cis_provider.fetch_cg_markets()`
    (CIS 扇出用)—— 参数集几乎一样、两个额度池、两种降级语义。
    现在这一个形状只有一处实现。

    ⚠️ **口径说明(别把它读成「仓库里只有一个 `/coins/markets`」)。**
    同一端点还有**别的查询形状**,它们**问的不是同一个问题**,所以不合并:
      ① `get_cg_markets_strict()` —— 无缓存 + **读不到抛异常**(S-690 真钱过滤:
         把「没读到」当成「没有市值」是最贵的错)。参数是本函数的子集。
      ② `get_cg_category_markets()` —— `?category=<id>` 按分类取成员。
      ③ `_fetch_cg_recent()` —— `?category=recently-added` 按 id 升序取新上架的。
    判据是 `SPINE.md:188-191`「**不能给出不同答案 ⇒ 是重复**」——
    ①的失败答案不同(抛 vs 空),②③问的是不同的问题。
    这三处都登记在 `tests/test_cg_call_sites.py` 的覆盖表里。

    `sparkline` 是**唯一**允许不同的参数:免费档不要 sparkline(响应小得多,
    免费档对重端点的惩罚更狠),Pro 档要(7 日收益用 168 点小时线自己算更准)。
    **这是两种预算下的两种请求,不是两条活路** —— 打的地方只有这一处。

    `timeout` = 单次请求超时覆盖(秒)。共享 client 的缺省是 12s
    (`_get_cg_client()`);`cis_provider` 的 CIS 扇出原本是 30s ⇒ 它显式传 30,
    **不静默把一条在跑的路径的超时改短**(重活 200 币 + sparkline)。

    返回 None = 没拿到(闸门拒了 / 上游 5xx)。**这一层自己不缓存** ——
    缓存由各调用方按自己的新鲜度口径决定(前端那条 120s,CIS 扇出那条 300s/1800s)。

    ⚠️ **已知口径违例(本轮只登记,不改 —— 计划 §风险 1「本轮只登记」):**
    `cis_provider.fetch_cg_markets` 在**全部批次失败**时会把**空结果**写进它的
    300s 内存 / 1800s Redis 缓存 ⇒ 闸门一关,那个形状要在缓存里躺 30 分钟
    (「未测量」塌成「没有数据」,`DATA_ARCHITECTURE.md:109` I1 家族)。
    `get_cg_markets()`(前端那条)**是对的**:只在真的拿到数据时才写缓存,
    失败回落 stale Redis。**同一份数据、两种缓存纪律** —— 下一轮统一。
    """
    if not ids:
        return []
    ids_str = ",".join(sorted(ids))
    base = CG_PRO_BASE if CG_API_KEY else "https://api.coingecko.com/api/v3"
    try:
        client = _get_cg_client()
        r = await client.get(
            f"{base}/coins/markets",
            headers=_cg_headers(),
            params={
                "vs_currency": "usd",
                "ids": ids_str,
                "order": "market_cap_desc",
                "sparkline": "true" if sparkline else "false",
                "price_change_percentage": "30d,7d,1y",
                "per_page": 250,
                "page": 1,
            },
            **({"timeout": timeout} if timeout else {}),
        )
        r.raise_for_status()
        return r.json() or []
    except Exception as e:                                    # noqa: BLE001
        _logger.warning(f"[CG_MARKETS] Error: {e}")
        return None


async def get_cg_markets(ids: list[str]) -> list:
    """
    CoinGecko coins/markets — full market data for a list of coin IDs.
    Returns the raw CoinGecko response list (same schema the frontend expects):
      current_price, market_cap, total_volume, price_change_percentage_24h,
      price_change_percentage_7d_in_currency, sparkline_in_7d.price, etc.
    Uses the Pro endpoint + API key to avoid browser-side rate limits.
    TTL: 5 min 内存 (S-895 阶段 4:120s → 300s —— 原来的 120s 恰好等于前端轮询
    间隔(2 分钟),于是**每次轮询都踩在过期线上**,一次不落)。
    ⚠️ 11-21 复核,三件别记错:
      ① **这一层是内存层,这一条路径没有 Redis 层** —— 本函数只 `_cache_get` /
         `_cache_set`,**从不 `_redis_set`** ⇒ `:1967` 与 `:1976` 那两次 `_redis_get`
         永远是 miss ⇒「出错时回落旧 L2」是**死代码** ⇒ 上游一挂这里返回 `[]`
         (「未测量塌成空」;计划 §风险 1 已登记「本轮只登记」)⇒ 跨 worker 也不共享。
      ② **新鲜窗口 = 这一层的 300s**(访客看到的数字最多老 ~5 分钟;原来 ~2–4 分钟);
         ASGI 那一层只决定 handler 多久跑一次,不决定数据有多老。
      ③ 访客可见的新鲜度上限 120s → 300s,Jazz 已点头。

    S-895 阶段 2:HTTP 由 `get_cg_markets_raw()`(唯一实现)承担;本函数保留
    **自己那层缓存**(键 = id 集合的 md5 —— 不同调用方要的 id 集合不同,
    缓存不共享;每个调用方各自决定自己的新鲜度)。
    单行例外:成功写入时按 `id` 再放一份 `cg_market_row:{id}`(同一 300s)。
    宏观脉冲要的比特币价、24h、7d 就在这一行里 —— 官网首页用这一次
    `/coins/markets` 带出整张表,不再为比特币另打 `/simple/price`。
    """
    if not ids:
        return []
    ids_str = ",".join(sorted(ids))  # sort for consistent cache key
    import hashlib
    ids_hash = hashlib.md5(ids_str.encode()).hexdigest()[:12]
    key = f"cg_markets_{ids_hash}_{len(ids)}"  # hash-based key, no truncation collision
    cached = _cache_get(key, ttl=300)
    if cached is not None:
        return cached
    r2 = await _redis_get(key)
    if r2:
        _cache_set(key, r2)
        _remember_market_rows(r2)
        return r2
    result = await get_cg_markets_raw(ids)
    if result is not None:
        _cache_set(key, result)
        _remember_market_rows(result)
        return result
    # Return stale L2 cache on error
    r2 = await _redis_get(key)
    return r2 or []


def _remember_market_rows(rows) -> None:
    """把 `/coins/markets` 的每一行按币种放下,给只需要一行的调用方用。"""
    if not isinstance(rows, list):
        return
    for row in rows:
        if isinstance(row, dict) and row.get("id"):
            _cache_set(f"cg_market_row:{row['id']}", row)


def btc_quote_from_market_row(row) -> dict | None:
    """`/coins/markets` 的比特币行 → 宏观脉冲原来从 `/simple/price` 读的三个字段。

    缺涨跌就留 None,不写成 0。价格不是正数就当没读到。
    """
    if not isinstance(row, dict) or row.get("id") != "bitcoin":
        return None
    try:
        px = float(row.get("current_price"))
    except (TypeError, ValueError):
        return None
    if px <= 0:
        return None

    def _chg(key: str):
        v = row.get(key)
        if v is None:
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    return {
        "usd": px,
        "usd_24h_change": _chg("price_change_percentage_24h"),
        "usd_7d_change": _chg("price_change_percentage_7d_in_currency"),
    }


async def get_cg_derivatives() -> list:
    """
    CoinGecko derivatives tickers — funding rates and open interest.
    Expanded to full CIS universe (all perpetual-listed assets).
    Returns list of {symbol, funding_rate, open_interest_usd, ...}.
    TTL: 5 min (300s Redis).
    """
    key = "cg_derivatives"
    cached = _cache_get(key, ttl=300)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)
    if not CG_API_KEY:
        return []
    try:
        client = _get_cg_client()
        r = await client.get(
            f"{CG_PRO_BASE}/derivatives",
            headers=_cg_headers(),
            params={"include_tickers": "unexpired"},
        )
        r.raise_for_status()
        tickers = r.json()

        # All symbols in CIS universe that trade perpetuals
        _CIS_PERPS = {
            "BTC","ETH","SOL","BNB","XRP","ADA","AVAX","DOT","LINK",
            "UNI","AAVE","MKR","CRV","COMP","LDO","ARB","OP","MATIC",
            "POL","STX","NEAR","APT","SUI","INJ","PENDLE","ONDO","JTO",
            "WLD","FET","RENDER","TAO","LTC","DOGE","ATOM",
            # TradFi derivatives (CME futures via CG)
            "SPY","GLD","SLV",
        }

        # Aggregate per symbol: weighted avg funding rate (by OI), sum OI
        _agg: dict[str, dict] = {}
        # 2026-10-26:这里从 03-22 起一直读 `base` —— /derivatives 的行里没有这个字段(那是
        # /derivatives/exchanges/{id} 的),于是每次解析出 0 个资产:funding 工具回空、O 支柱的衍生品项
        # 全写「N/A」,而 positioning(按 index_id 解析)同一时刻报 NEAR 20 亿 OI。实测 10-26 一次 27,229 行,
        # 0 行带 base。字段是 index_id;funding_rate 是**百分数**、按各场所自己的结算周期(Binance 8h、
        # Hyperliquid 1h …)—— 换成小数(÷100)以对上下面按小数写的阈值,周期不统一的事写进 funding_units。
        for t in tickers:
            sym = (t.get("index_id") or t.get("base") or "").upper()
            if sym not in _CIS_PERPS:
                continue
            if (t.get("contract_type") or "perpetual") != "perpetual":
                continue
            fr = t.get("funding_rate")
            oi = float(t.get("open_interest_usd") or t.get("open_interest") or 0)
            if fr is None:
                continue
            try:
                fr = float(fr) / 100.0
            except (TypeError, ValueError):
                continue
            if sym not in _agg:
                _agg[sym] = {
                    "symbol":       sym,
                    "markets":      [],
                    "_fr_oi_sum":   0.0,   # Σ(fr × oi) for weighted avg
                    "_oi_sum":      0.0,
                    "price":        float(t.get("price") or t.get("last") or 0),
                    "price_change_pct": float(t.get("price_percentage_change_24h") or 0),
                }
            _agg[sym]["markets"].append(t.get("market", ""))
            _agg[sym]["_oi_sum"]    += oi
            _agg[sym]["_fr_oi_sum"] += fr * oi if oi > 0 else fr

        result = []
        for sym, d in _agg.items():
            oi_sum = d["_oi_sum"]
            # Weighted avg funding rate by OI
            if oi_sum > 0:
                avg_fr = d["_fr_oi_sum"] / oi_sum
            else:
                avg_fr = d["_fr_oi_sum"] / max(len(d["markets"]), 1)

            # Funding rate signal interpretation
            if avg_fr > 0.0005:         # > 0.05% per 8h = overleveraged longs
                fr_signal = "overleveraged_long"
            elif avg_fr > 0.0001:       # 0.01%-0.05% = healthy bullish
                fr_signal = "bullish_basis"
            elif avg_fr > -0.0001:      # near zero = balanced
                fr_signal = "neutral"
            elif avg_fr > -0.0005:      # negative = shorts dominant
                fr_signal = "bearish_basis"
            else:                        # very negative = extreme short squeeze risk
                fr_signal = "extreme_short"

            result.append({
                "symbol":              sym,
                "funding_rate":        round(avg_fr, 6),
                "funding_rate_8h_pct": round(avg_fr * 100, 4),
                "funding_signal":      fr_signal,
                "open_interest_usd":   round(oi_sum, 0),
                "markets_count":       len(d["markets"]),
                "price":               d["price"],
                "price_change_pct":    d["price_change_pct"],
                "source":              "coingecko_aggregate",      # = cis_provider.CG_AGG_SOURCE:只展示不计分
                "funding_units":       ("decimal per venue settlement interval (CoinGecko percent ÷ 100), "
                                        "OI-weighted across venues; intervals differ (1h / 4h / 8h)"),
            })

        # Sort by OI descending
        result.sort(key=lambda x: -x["open_interest_usd"])
        await _redis_set(key, result, ttl=300)
        return _cache_set(key, result)
    except Exception as e:
        return []


async def get_derivatives_map() -> dict[str, dict]:
    """
    Returns {symbol: {funding_rate, open_interest_usd, funding_signal}} for O-pillar integration.
    Used by cis_provider to compute O-pillar adjustments and LAS.
    Cached in Redis 5 min.
    """
    key = "cg_derivatives_map"
    r_cached = await _redis_get(key)
    if r_cached and isinstance(r_cached, dict):
        return r_cached
    tickers = await get_cg_derivatives()
    deriv_map = {t["symbol"]: t for t in tickers}
    await _redis_set(key, deriv_map, ttl=300)
    return deriv_map


# ── VC Portfolio categories tracked ───────────────────────────────────────────
_VC_CATS = [
    {"id": "andreessen-horowitz-a16z-portfolio", "short": "a16z",           "tier": 1},
    {"id": "paradigm-portfolio",                 "short": "Paradigm",        "tier": 1},
    {"id": "coinbase-ventures-portfolio",        "short": "Coinbase Ventures","tier": 1},
    {"id": "pantera-capital-portfolio",          "short": "Pantera",         "tier": 1},
    {"id": "polychain-capital-portfolio",        "short": "Polychain",       "tier": 1},
    {"id": "multicoin-capital-portfolio",        "short": "Multicoin",       "tier": 1},
    {"id": "galaxy-digital-portfolio",           "short": "Galaxy Digital",  "tier": 1},
    {"id": "dragonfly-capital-portfolio",        "short": "Dragonfly",       "tier": 2},
    {"id": "sequoia-capital-portfolio",          "short": "Sequoia",         "tier": 2},
    {"id": "delphi-ventures-portfolio",          "short": "Delphi",          "tier": 2},
    {"id": "okx-ventures-portfolio",             "short": "OKX Ventures",    "tier": 2},
    {"id": "yzi-labs-portfolio",                 "short": "YZi Labs (ex-Binance Labs)", "tier": 2},
    {"id": "animoca-brands",                     "short": "Animoca",         "tier": 2},
    {"id": "blockchain-capital-portfolio",       "short": "Blockchain Capital", "tier": 2},
    {"id": "dwf-labs-portfolio",                 "short": "DWF Labs",        "tier": 2},
    {"id": "circle-ventures-portfolio",          "short": "Circle Ventures", "tier": 2},
]


def _is_stable(c: dict) -> bool:
    sym = str(c.get("symbol") or "").lower()
    try:
        px = float(c.get("current_price") or 0)
    except (TypeError, ValueError):
        px = 0.0
    return ("usd" in sym or sym in {"dai", "frax", "gho", "eurc"}) and abs(px - 1.0) < 0.03
_VC_CAT_IDS = {c["id"] for c in _VC_CATS}
_VC_SHORT    = {c["id"]: c["short"] for c in _VC_CATS}
_VC_TIER     = {c["id"]: c["tier"]  for c in _VC_CATS}


async def get_cg_vc_portfolios() -> list[dict]:
    """
    CoinGecko /coins/categories filtered to major VC portfolio buckets.
    Returns ~16 firms with: name, market_cap, change_24h, volume_24h, top_3_coins, tier.
    Sorted by market_cap desc. TTL: 10 min.
    """
    key = "cg_vc_portfolios_v2"
    cached = _cache_get(key, ttl=1800)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)
    # A fresh build makes ~15 sequential CoinGecko calls (≈ 60–90 s); never make a visitor wait for it.
    # Serve the last build (kept 24 h) and refresh in the background.
    stale = await _redis_get(f"{key}:stale")
    if stale and not _VC_PORT_REFRESHING.get("on"):
        _VC_PORT_REFRESHING["on"] = True

        async def _bg():
            try:
                await _build_cg_vc_portfolios(key)
            finally:
                _VC_PORT_REFRESHING["on"] = False
        asyncio.create_task(_bg())
        return stale
    if stale:
        return stale
    return await _build_cg_vc_portfolios(key)


_VC_PORT_REFRESHING: dict = {"on": False}


async def _build_cg_vc_portfolios(key: str) -> list[dict]:
    if not CG_API_KEY:
        return []

    try:
        # S-895 阶段 5:取数走 `get_cg_categories_payload`(与分类快照写入端共用)。
        all_cats = await get_cg_categories_payload()

        result = []
        for cat in all_cats:
            cid = cat.get("id", "")
            # Match VC portfolio buckets resiliently: the curated whitelist OR any
            # category whose id ends in "-portfolio" (CoinGecko's naming for VC
            # holdings). The whitelist alone rotted as CG renamed/removed ids
            # (animoca-brands-portfolio → animoca-brands, binance-labs gone), which
            # silently emptied this panel. Suffix-match auto-includes new firms.
            if cid not in _VC_CAT_IDS and not cid.endswith("-portfolio"):
                continue
            mcap   = cat.get("market_cap") or 0
            chg24  = cat.get("market_cap_change_24h") or 0
            vol24  = cat.get("volume_24h") or 0
            top3   = cat.get("top_3_coins_id") or cat.get("top_3_coins") or []
            # Quality floor — the "-portfolio" suffix auto-includes CoinGecko JOKE categories
            # (Pump Fund Portfolio = $0 mcap, scam holdings like CLAWPUMP). Require a real
            # portfolio (whitelisted firms bypass the floor) and block meme/pump buckets.
            if cid not in _VC_CAT_IDS:
                # world-liberty-financial-portfolio is a token treasury dominated by ETH/USDT/USDC ($590B+), not a VC book
                if mcap < 25_000_000 or any(b in cid for b in ("pump", "meme", "sample", "test", "airdrop", "world-liberty")):
                    continue
            result.append({
                "id":          cid,
                "name":        _VC_SHORT.get(cid, cat.get("name", cid)),
                "full_name":   cat.get("name", cid),
                "tier":        _VC_TIER.get(cid, 2),
                "market_cap":  mcap,
                "change_24h":  round(chg24, 2),
                "volume_24h":  vol24,
                "top_coins":   top3[:3],
                "updated_at":  cat.get("updated_at", ""),
            })

        # 2026-10-28: /coins/categories (with market data) now carries only 3 of CoinGecko's ~25 "-portfolio"
        # categories, so the panel showed two firms. For each tracked firm missing there, aggregate its
        # constituents from /coins/markets?category= (top 100 by market cap, stablecoins excluded).
        have = {r["id"] for r in result}
        for c in _VC_CATS:
            if c["id"] in have:
                continue
            try:
                rows = [x for x in (await get_cg_category_markets(c["id"], per_page=100)) if not _is_stable(x)]
            except Exception as e:
                _logger.info(f"[CG_VC_PORTFOLIOS] {c['id']}: {e}")
                continue
            mc = sum(float(x.get("market_cap") or 0) for x in rows)
            if mc < 25_000_000:
                continue
            chg = sum(float(x.get("market_cap") or 0) * float(x.get("price_change_percentage_24h") or 0) for x in rows) / mc
            top = sorted(rows, key=lambda x: -(x.get("market_cap") or 0))[:3]
            result.append({
                "id": c["id"], "name": c["short"], "full_name": c["short"], "tier": c["tier"],
                "market_cap": mc, "change_24h": round(chg, 2),
                "volume_24h": sum(float(x.get("total_volume") or 0) for x in rows),
                "top_coins": [x.get("id") for x in top], "updated_at": "",
                "basis": "constituents_top100_ex_stablecoins", "n_constituents": len(rows),
            })
            await asyncio.sleep(0.4)
        result.sort(key=lambda x: -(x["market_cap"] or 0))
        await _redis_set(key, result, ttl=1800)
        await _redis_set(f"{key}:stale", result, ttl=86400)
        return _cache_set(key, result)
    except Exception as e:
        _logger.warning(f"[CG_VC_PORTFOLIOS] Error: {e}")
        return []


async def get_macro_pulse() -> dict:
    """
    Combined macro snapshot for the MacroPulse widget.
    Fetches CG global market data + Fear & Greed + BTC price in parallel.
    Uses Pro key when available; falls back to free CoinGecko endpoints.
    Response mirrors the field paths MacroPulse.jsx expects:
      .data.market_cap_percentage.btc
      .data.market_cap_change_percentage_24h_usd
      .fng.value / .fng.value_classification
      .btc.usd / .btc.usd_24h_change / .btc.usd_7d_change
    TTL: 5 min Redis, 5 min in-memory (S-895 阶段 4:内存层 120s → 300s,
    与 Redis 层、ASGI `max-age=300` 对齐 —— 原来内存层 120s < Redis 300s,
    于是**进程内那层永远是短的那一层**)。
    ⚠️ 11-21 复核:**新鲜窗口 = 内层 300s**(访客看到的数字最多老 ~5 分钟);
    ASGI 那一层只决定 handler 多久跑一次(前端每 300s 轮询 ⇒ 从「每轮询一次」
    变成「每 ~600s 一次」);**旧值兜底上限 = max_age*12 = 3600s**(中间件不采纳
    路由里声明的 `stale-while-revalidate` —— 那个数是给下游共享缓存的)。
    ⇒ 早先写的「预热间隔 240s」本轮已删:阶段 4 之后**这条路径不再被预热**
    (它归 EXTERNAL —— 它会穿透外网;预热是缓存维护职责,不是采集职责)。
    """
    key = "macro_pulse"
    cached = _cache_get(key, ttl=300)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    try:
        msc  = _get_misc_client()
        # 比特币价不另打一次。官网首页用同一次 `/coins/markets` 带出价格、
        # 24h 和 7d;那一行若已在 300s 内写过,这里直接读,不再发请求。
        # `/global` 仍走 `get_cg_global_raw()`(180s,全仓库唯一实现)。
        btc_cached = btc_quote_from_market_row(
            _cache_get("cg_market_row:bitcoin", ttl=300))
        if btc_cached is None:
            global_raw, fng_r, markets, defi_ov = await asyncio.gather(
                get_cg_global_raw(),
                msc.get("https://api.alternative.me/fng/?limit=1"),
                get_cg_markets(["bitcoin"]),
                get_defi_overview(),
                return_exceptions=True,
            )
        else:
            global_raw, fng_r, defi_ov = await asyncio.gather(
                get_cg_global_raw(),
                msc.get("https://api.alternative.me/fng/?limit=1"),
                get_defi_overview(),
                return_exceptions=True,
            )
            markets = None

        # ── S-894:CG 拿不到的两块(全局 / BTC 价)→ CMC 免费档兜底 ──────────────
        #
        # 什么时候发生:CG 额度用尽(闸门直接短路)、熔断中、或上游 5xx。
        # 这三件事以前的表现是「空数据」,而现在每一次重试都是一次付费调用 ——
        # 所以兜底不只是「让面板好看」,它是**让闸门敢于关门**的前提。
        _cg_global_ok = (not isinstance(global_raw, Exception)
                         and bool(global_raw))
        if btc_cached is not None:
            _btc_quote = btc_cached
        elif isinstance(markets, list):
            _btc_quote = next(
                (q for row in markets
                 if (q := btc_quote_from_market_row(row))),
                None,
            )
        else:
            _btc_quote = None
        _cg_btc_ok = _btc_quote is not None
        _cmc_global: dict = {}
        _cmc_btc: dict = {}
        _cmc_as_of = None
        if (not _cg_global_ok) or (not _cg_btc_ok):
            # S-908:先读库里的行情快照(≤ 90 分钟),缺哪块才活取哪块 —— 请求路径不再是 CMC 额度的主要花销
            try:
                from src.data.market.market_snapshot import cmc_latest_shaped
                _snap = await cmc_latest_shaped()
                if not _cg_global_ok:
                    _cmc_global = _snap.get("global") or {}
                if not _cg_btc_ok:
                    _cmc_btc = (_snap.get("quotes") or {}).get("BTC") or {}
                if _cmc_global or _cmc_btc:
                    _cmc_as_of = _snap.get("as_of")
            except Exception:
                pass
            try:
                from src.data.market.cmc_provider import cmc_global_metrics, cmc_quotes
                if not _cg_global_ok and not _cmc_global:
                    _cmc_global = await cmc_global_metrics() or {}
                if not _cg_btc_ok and not _cmc_btc:
                    _cmc_btc = (await cmc_quotes(["BTC"]) or {}).get("BTC") or {}
            except Exception:
                pass

        # ── Parse global ──────────────────────────────────────────────────────
        cg_data: dict = {}
        if _cg_global_ok:
            # `global_raw` **已经是** `data` 段(`get_cg_global_raw()` 返回的
            # 就是响应里的 `data`),不再 `.json().get("data")` —— 那样会拿到
            # 一个 NameError 或一层多余的壳。
            cg_data = global_raw

        # ── Parse FNG ─────────────────────────────────────────────────────────
        fng_entry: dict = {}
        if not isinstance(fng_r, Exception) and fng_r.status_code == 200:
            fng_list = fng_r.json().get("data", [])
            if fng_list:
                fng_entry = fng_list[0]

        # ── Parse BTC ─────────────────────────────────────────────────────────
        btc_entry: dict = {}
        if _cg_btc_ok:
            btc_entry = _btc_quote
        elif _cmc_btc:
            btc_entry = {
                "usd": _cmc_btc.get("price"),
                "usd_24h_change": _cmc_btc.get("percent_change_24h"),
                "usd_7d_change": _cmc_btc.get("percent_change_7d"),
            }

        # ── Parse DeFi overview (only need total_tvl_usd) ─────────────────────
        _defi_tvl = 0
        if not isinstance(defi_ov, Exception) and isinstance(defi_ov, dict):
            _defi_tvl = defi_ov.get("total_tvl_usd", 0)

        # S-396 (2026-09-21, JAZZ audit): never default missing CG/FNG fields to
        # 0 or 50 — these collapse "data unavailable" into a real-looking
        # number on the dashboard. Use None so MacroPulse renders "—" (S-262
        # family discipline, same root cause as S-395/S-395b SectorHeatmap).
        _btc_dom = cg_data.get("market_cap_percentage", {}).get("btc")
        _fg_val  = int(fng_entry["value"]) if fng_entry.get("value") is not None else None
        _fg_lbl  = fng_entry.get("value_classification") or "Neutral"
        _btc_px  = btc_entry.get("usd")  # may be None; frontend handles
        _mc_usd  = cg_data.get("total_market_cap", {}).get("usd")

        # ── S-894:CG 的两块空缺 → CMC 的对应值 ───────────────────────────────
        _mcap_pct = cg_data.get("market_cap_percentage", {})
        _mcap_chg = cg_data.get("market_cap_change_percentage_24h_usd")
        if _cmc_global:
            if not _mcap_pct:
                _mcap_pct = {"btc": _cmc_global.get("btc_dominance_pct")}
            if _mcap_chg is None:
                _mcap_chg = _cmc_global.get("total_market_cap_change_24h_pct")
        if _btc_dom is None and _cmc_global:
            _btc_dom = _cmc_global.get("btc_dominance_pct")
        if _mc_usd is None and _cmc_global:
            _mc_usd = _cmc_global.get("total_market_cap_usd")

        # 来源标签:换过源就要说。**不标 = 数字看着一样、其实不是一回事**。
        if _cmc_global and _cmc_btc:
            _src = "coinmarketcap"
        elif _cmc_global or _cmc_btc:
            _src = "coingecko+coinmarketcap"
        else:
            _src = "coingecko"

        result = {
            # ── nested structure (MacroPulse.jsx compat) ──────────────────────
            "data": {
                "market_cap_percentage": _mcap_pct,
                "market_cap_change_percentage_24h_usd": _mcap_chg,
                # None when CG returned no global — render "—", not +0.00%
            },
            "fng": {
                # S-396: keep None as JSON null, not str(None)="None" —
                # otherwise MacroPulse parseInt("None") = NaN.
                "value": None if _fg_val is None else str(_fg_val),
                "value_classification": _fg_lbl,
            },
            "btc": btc_entry,  # {usd, usd_24h_change, usd_7d_change}
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data_source": _src,   # S-894:哪一家给的
            "data_as_of": _cmc_as_of,   # S-908:CMC 那部分取自库里的快照时 = 快照时刻;否则 None
            # ── flat fields (MCP agent compat) ────────────────────────────────
            "btc_price":             _btc_px,
            "btc_dominance":         _btc_dom,
            "fear_greed_index":      _fg_val,
            "fear_greed_value":     _fg_val,  # alias for backward compat
            "fear_greed_label":     _fg_lbl,
            "total_market_cap_usd":  _mc_usd,
            "defi_tvl_usd":          _defi_tvl,
            "macro_regime":          "UNKNOWN",  # set by Mac Mini push via Redis; see below
        }

        # ── EODHD regime fallback — use when Mac Mini hasn't pushed a regime ──
        # Check Redis for Mac Mini regime first; if UNKNOWN, derive from EODHD.
        try:
            mm_regime = await _redis_get("cis:local_scores")
            if mm_regime and isinstance(mm_regime, dict):
                # Mac Mini stores nested {"macro": {"regime": "RISK_ON"}}; flat "macro_regime" key is fallback
                pushed_regime = (
                    (mm_regime.get("macro") or {}).get("regime")
                    or mm_regime.get("macro_regime")
                    or "UNKNOWN"
                )
            else:
                pushed_regime = "UNKNOWN"

            if pushed_regime != "UNKNOWN":
                result["macro_regime"] = pushed_regime
                result["regime_source"] = "engine"                 # 11-14(Jazz):公开响应里不出现设备名
            elif EODHD_KEY:
                # Derive from economic indicators (cached 4h separately)
                us_macro = await get_eodhd_macro_indicators("usa")
                derived  = us_macro.get("derived_regime", "UNKNOWN")
                if derived != "UNKNOWN":
                    result["macro_regime"]   = derived
                    result["regime_source"]  = "eodhd_derived"
                    result["regime_inputs"]  = us_macro.get("regime_inputs", {})
                else:
                    # EODHD failed or missing — try FRED
                    fred_data = await _get_fred_macro_indicators("usa")
                    fred_regime = fred_data.get("derived_regime")
                    if fred_regime and fred_regime != "UNKNOWN":
                        result["macro_regime"]   = fred_regime
                        result["regime_source"] = "fred_derived"
                        result["regime_inputs"] = fred_data.get("regime_inputs", {})
                # 10-29 静态检查:这里原来调用 `_apply_unified_regime(...)` —— 全仓库从没定义过(git log -S 查无),
                # 每次 NameError 被下面的 `except: pass` 吞掉,于是后面写 `cis:regime` 的那段也从没执行过。
                # 删掉两者 = 行为不变,只是拆掉一颗哑雷;状态的权威在正式 CIS(cis_official_daily)。
            else:
                # No EODHD key — try FRED directly (free, no API key needed)
                fred_data = await _get_fred_macro_indicators("usa")
                fred_regime = fred_data.get("derived_regime")
                if fred_regime and fred_regime != "UNKNOWN":
                    result["macro_regime"]   = fred_regime
                    result["regime_source"] = "fred_derived"
                    result["regime_inputs"] = fred_data.get("regime_inputs", {})
                # 10-29 静态检查:这里原来调用 `_apply_unified_regime(...)` —— 全仓库从没定义过(git log -S 查无),
                # 每次 NameError 被下面的 `except: pass` 吞掉,于是后面写 `cis:regime` 的那段也从没执行过。
                # 删掉两者 = 行为不变,只是拆掉一颗哑雷;状态的权威在正式 CIS(cis_official_daily)。
        except Exception:
            pass  # regime stays UNKNOWN — non-blocking

        # ONE SPELLING ON THE WIRE (S-243, 2026-08-26). Every branch above can
        # land a different dialect here: the Mac push sends `Tightening`, the
        # EODHD/FRED derivations send their own, and the initial value is the
        # literal "UNKNOWN". This endpoint is one of two public regime surfaces
        # (the other is /api/v1/cis/universe) and they must agree character for
        # character — every regime lookup table in this codebase and in
        # dashboard/src is keyed UPPER_SNAKE, so a title-case label does not
        # error, it just misses and takes a default nobody chose.
        # "UNKNOWN" collapses to None here for the same reason it does on the
        # write path: a placeholder that reads like a reading is worse than an
        # honest absence (S-120).
        from src.data.cis.cis_provider import canonical_regime_strict
        result["macro_regime"] = canonical_regime_strict(result.get("macro_regime"))

        await _redis_set(key, result, ttl=300)
        return _cache_set(key, result)
    except Exception as e:
        return {"error": str(e)}


# ══════════════════════════════════════════════════════════════════════════════
# MORALIS — Multi-chain wallet analysis (free tier: 10M req/month)
# Requires free API key from moralis.io
# ══════════════════════════════════════════════════════════════════════════════
MORALIS_BASE = "https://deep-index.moralis.io/api/v2.2"

async def get_wallet_portfolio(address: str, chain: str = "eth") -> dict:
    """
    Full wallet portfolio: tokens + DeFi positions + net worth.
    chain: eth, bsc, polygon, arbitrum, optimism, base, avalanche
    """
    if not MORALIS_KEY:
        return {"error": "MORALIS_API_KEY not set. Get free key at moralis.io"}

    key = f"wallet:{address}:{chain}"
    cached = _cache_get(key, ttl=120)
    if cached:
        return cached

    headers = {"X-API-Key": MORALIS_KEY}
    try:
        client = _get_misc_client()
        # Net worth across all chains
        r_worth = await client.get(
            f"{MORALIS_BASE}/wallets/{address}/net-worth",
            headers=headers,
            params={"chains": [chain], "exclude_spam": "true", "exclude_unverified_contracts": "true"}
        )
        # Token balances with prices
        r_tokens = await client.get(
            f"{MORALIS_BASE}/wallets/{address}/tokens",
            headers=headers,
            params={"chain": chain, "exclude_spam": "true"}
        )
        # Recent transactions
        r_txs = await client.get(
            f"{MORALIS_BASE}/wallets/{address}/history",
            headers=headers,
            params={"chain": chain, "limit": 10}
        )

        worth_data   = r_worth.json()
        tokens_data  = r_tokens.json()
        txs_data     = r_txs.json()

        tokens = tokens_data.get("result", [])[:15]
        txs    = txs_data.get("result", [])[:10]

        result = {
            "address": address,
            "chain":   chain,
            "net_worth_usd": float(worth_data.get("total_networth_usd", 0)),
            "holdings": [{
                "symbol":      t.get("symbol"),
                "name":        t.get("name"),
                "balance":     float(t.get("balance_formatted", 0)),
                "price_usd":   float(t.get("usd_price", 0) or 0),
                "value_usd":   float(t.get("usd_value", 0) or 0),
                "pct_change":  float(t.get("usd_price_24hr_percent_change", 0) or 0),
                "thumbnail":   t.get("thumbnail"),
            } for t in tokens if float(t.get("usd_value", 0) or 0) > 0.01],
            "recent_txs": [{
                "hash":     tx.get("hash"),
                "type":     tx.get("category", "transfer"),
                "value_usd": float(tx.get("value_usd", 0) or 0),
                "timestamp": tx.get("block_timestamp"),
                "summary":  tx.get("summary"),
            } for tx in txs],
            "source": "moralis",
        }
        return _cache_set(key, result)
    except Exception as e:
        return {"address": address, "error": str(e), "source": "moralis"}


async def get_wallet_defi_positions(address: str, chain: str = "eth") -> dict:
    """Get active DeFi positions (Uniswap LP, Aave lending, etc.)"""
    if not MORALIS_KEY:
        return {"error": "MORALIS_API_KEY not set"}

    key = f"defi:{address}:{chain}"
    cached = _cache_get(key, ttl=180)
    if cached:
        return cached

    headers = {"X-API-Key": MORALIS_KEY}
    try:
        client = _get_misc_client()
        r = await client.get(
            f"{MORALIS_BASE}/wallets/{address}/defi/positions",
            headers=headers,
            params={"chain": chain}
        )
        positions = r.json()
        result = {
            "address":  address,
            "chain":    chain,
            "positions": positions if isinstance(positions, list) else positions.get("result", []),
            "source":   "moralis",
        }
        return _cache_set(key, result)
    except Exception as e:
        return {"error": str(e)}


async def get_token_holders(token_address: str, chain: str = "eth", limit: int = 20) -> dict:
    """Top token holders — useful for whale identification."""
    if not MORALIS_KEY:
        return {"error": "MORALIS_API_KEY not set"}

    key = f"holders:{token_address}:{chain}"
    cached = _cache_get(key, ttl=600)
    if cached:
        return cached

    headers = {"X-API-Key": MORALIS_KEY}
    try:
        client = _get_misc_client()
        r = await client.get(
            f"{MORALIS_BASE}/erc20/{token_address}/owners",
            headers=headers,
            params={"chain": chain, "limit": limit, "order": "DESC"}
        )
        data = r.json()
        result = {
            "token_address": token_address,
            "holders": data.get("result", []),
            "source": "moralis",
        }
        return _cache_set(key, result)
    except Exception as e:
        return {"error": str(e)}


# ══════════════════════════════════════════════════════════════════════════════
# ETHERSCAN — Ethereum deep data (free: 3 req/s, 100K/day)
# Requires free key from etherscan.io/myapikey
# ══════════════════════════════════════════════════════════════════════════════
ETHERSCAN_BASE = "https://api.etherscan.io/v2/api"

async def etherscan_request(module: str, action: str, **params) -> dict:
    """Generic Etherscan V2 request wrapper."""
    if not ETHERSCAN_KEY:
        return {"error": "ETHERSCAN_API_KEY not set. Get free key at etherscan.io/myapikey"}

    try:
        client = _get_misc_client()
        r = await client.get(ETHERSCAN_BASE, params={
            "chainid": 1,
            "module":  module,
            "action":  action,
            "apikey":  ETHERSCAN_KEY,
            **params
        })
        data = r.json()
        if data.get("status") == "1":
            return {"result": data.get("result"), "source": "etherscan"}
        else:
            return {"error": data.get("message", "Unknown error"), "source": "etherscan"}
    except Exception as e:
        return {"error": str(e), "source": "etherscan"}


async def get_eth_balance(address: str) -> dict:
    """ETH balance for an address."""
    result = await etherscan_request("account", "balance", address=address, tag="latest")
    if "result" in result:
        wei = int(result["result"])
        return {"address": address, "eth": wei / 1e18, "wei": wei}
    return result


async def get_eth_transactions(address: str, limit: int = 20) -> dict:
    """Recent normal transactions for an address."""
    return await etherscan_request(
        "account", "txlist",
        address=address, startblock=0, endblock=99999999,
        page=1, offset=limit, sort="desc"
    )


async def get_token_transfers(address: str, limit: int = 20) -> dict:
    """ERC-20 token transfers for an address."""
    return await etherscan_request(
        "account", "tokentx",
        address=address, page=1, offset=limit, sort="desc"
    )


async def get_top_token_holders(token_address: str) -> dict:
    """Top 10 holders of an ERC-20 token (good for whale tracking)."""
    return await etherscan_request("token", "tokenholderlist",
                                    contractaddress=token_address, page=1, offset=10)


async def get_eth_gas() -> dict:
    """Current ETH gas prices."""
    key = "gas"
    cached = _cache_get(key, ttl=30)
    if cached:
        return cached

    result = await etherscan_request("gastracker", "gasoracle")
    return _cache_set(key, result) if "result" in result else result


# ══════════════════════════════════════════════════════════════════════════════
# COMPOSITE MMI — Market Mood Index combining all free sources
# ══════════════════════════════════════════════════════════════════════════════

async def calculate_mmi(token: str = "BTC") -> dict:
    """
    Composite Market Mood Index using:
    - Fear & Greed (25%) — Alternative.me, free
    - Price momentum (25%) — Binance/CoinGecko, free
    - DeFi TVL trend (20%) — DeFiLlama 24h change, free
    - DEX volume trend (15%) — DeFiLlama, free
    - Stablecoin dominance (15%) — CoinGecko global, free
    """
    key = f"mmi:{token}"
    cached = _cache_get(key, ttl=300)
    if cached:
        return cached

    try:
        fg_data, price_data, tvl_data, dex_data, cg_global = await asyncio.gather(
            get_fear_greed(limit=7),
            get_price(token),
            get_defi_overview(),
            get_dex_volumes(),
            get_cg_global(),
        )

        # Component 1: Fear & Greed (0-100)
        fg_score = fg_data.get("current", {}).get("value", 50)

        # Component 2: Price momentum (24h change → 0-100)
        price_change = price_data.get("change_24h", 0) if price_data else 0
        momentum_score = min(100, max(0, 50 + price_change * 2.5))

        # Component 3: DeFi TVL trend — live 24h change from DeFiLlama
        # +2% TVL day = strong confidence (score 60); -2% = low (score 40)
        defi_change = tvl_data.get("defi_change_24h", 0) if not tvl_data.get("error") else 0
        tvl_score = min(100, max(0, 50 + defi_change * 5))

        # Component 4: DEX volume relative to $3B/day baseline
        dex_volume = dex_data.get("total_24h", 0)
        dex_score = min(100, max(20, 40 + (dex_volume / 1e9) * 2)) if dex_volume else 50

        # Component 5: BTC dominance — rising dominance = capital rotating to safety = risk-off
        # BTC dom 60% = neutral (50); 70% = strong risk-off (30); 50% = risk-on (70)
        # Falls back to neutral (50) if CG global unavailable (no Pro key)
        btc_dom = 60.0  # neutral baseline
        if isinstance(cg_global, dict) and not cg_global.get("error"):
            btc_dom = float(cg_global.get("btc_dominance") or 60)
        stable_score = min(100, max(0, 50 - (btc_dom - 60) * 2))

        # Weighted composite
        mmi_score = round(
            fg_score       * 0.25 +
            momentum_score * 0.25 +
            tvl_score      * 0.20 +
            dex_score      * 0.15 +
            stable_score   * 0.15,
            1
        )

        signal = (
            "STRONG OUTPERFORM"  if mmi_score >= 75 else
            "OUTPERFORM"         if mmi_score >= 60 else
            "NEUTRAL"            if mmi_score >= 40 else
            "UNDERPERFORM"       if mmi_score >= 25 else
            "UNDERWEIGHT"
        )

        result = {
            "token":     token,
            "mmi_score": mmi_score,
            "signal":    signal,
            "components": {
                "fear_greed":    round(fg_score, 1),
                "momentum":      round(momentum_score, 1),
                "defi_tvl":      round(tvl_score, 1),
                "dex_volume":    round(dex_score, 1),
                "btc_dominance": round(stable_score, 1),
            },
            "btc_dominance":    round(btc_dom, 2),
            "fear_greed_label": fg_data.get("current", {}).get("label", ""),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "sources": ["alternative.me", "coingecko", "defillama"],
        }
        return _cache_set(key, result)
    except Exception as e:
        return {"token": token, "mmi_score": 50, "signal": "NEUTRAL", "error": str(e)}


# ══════════════════════════════════════════════════════════════════════════════
# HISTORICAL KLINES FOR BACKTEST (Binance + OKX)
# ══════════════════════════════════════════════════════════════════════════════

# Binance API (public, no key needed for klines)
BINANCE_KLINES_URL = "https://data-api.binance.vision/api/v3/klines"  # geo-accessible mirror (api.binance.com blocked on Railway US)

# OKX API (public, no key needed for public candles)
OKX_KLINES_URL = "https://www.okx.com/api/v5/market/history-candles"


async def get_klines_binance(symbol: str, interval: str = "1d", months: int = 6) -> list[dict]:
    """
    Fetch historical klines from Binance.

    Args:
        symbol: e.g., "BTCUSDT", "ETHUSDT"
        interval: "1d", "1h", "4h", etc.
        months: number of months of history (default 6, max ~6 months limit)

    Returns:
        List of kline dicts: [{"time": ts, "open":, "high":, "low":, "close":, "volume":}, ...]
    """
    import httpx

    # Binance limit is 1000 candles max per request
    limit = min(months * 30, 1000)

    params = {
        "symbol": symbol.upper(),
        "interval": interval,
        "limit": limit,
        "startTime": int((datetime.now(timezone.utc) - timedelta(days=months * 30)).timestamp() * 1000)
    }

    try:
        client = _get_binance_client()
        resp = await client.get(BINANCE_KLINES_URL, params=params, timeout=30)
        if resp.status_code != 200:
            return []
        data = resp.json()
        return [
            {
                "time": int(k[0]),
                "open": float(k[1]),
                "high": float(k[2]),
                "low": float(k[3]),
                "close": float(k[4]),
                "volume": float(k[5]),
                "timestamp": datetime.fromtimestamp(int(k[0]) / 1000, tz=timezone.utc).isoformat(),
            }
            for k in data
        ]
    except Exception as e:
        _logger.warning(f"[BINANCE] klines error for {symbol}: {e}")
        return []


BINANCE_FUNDING_URL = "https://fapi.binance.com/fapi/v1/fundingRate"   # Railway 可达(07-13 起,fusion / causal 在用)


async def get_binance_hourly_page(symbol: str, start_ms: int, limit: int = 1000) -> list:
    """S-509:一页 1h klines 的**原始数组**(从 start_ms 起,含该根)。

    与 get_klines_binance 分开,因为那个只留 OHLCV,而小时线续接要 quote volume / trades /
    taker buy base(k[7] / k[8] / k[9])。非 200 ⇒ 抛错:调用方要把它记成失败,**空页和故障是两件事**。
    放在这里而不是写入端自己发请求:取数入口只减不增(tests/test_sense_entrypoints.py)。
    """
    resp = await _get_binance_client().get(
        BINANCE_KLINES_URL, timeout=30,
        params={"symbol": symbol.upper(), "interval": "1h", "startTime": int(start_ms), "limit": int(limit)})
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} data-api.binance.vision")
    return resp.json()


#: T-133:Binance 公开历史档(静态文件,不是 API —— 与 data-api.binance.vision 同族)。只放行下列数据集。
BINANCE_VISION_UM_DAILY = "https://data.binance.vision/data/futures/um/daily"
BINANCE_VISION_UM_MONTHLY = "https://data.binance.vision/data/futures/um/monthly"
#: S-683:日线 klines(只取 1d)日档 + 月档,做空纸面臂的全宇宙日线(perp_bv_daily)。
BINANCE_VISION_KINDS = frozenset({"metrics", "klines"})
#: S-638 后续:资金费率只有月档(没有日档)。
BINANCE_VISION_MONTHLY_KINDS = frozenset({"fundingRate", "klines"})
#: 同一个桶的目录(S3 列表):发现新合约、查某合约第一份日档。只读、无 key。
BINANCE_VISION_INDEX = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"


def _bv_path(kind: str, pair: str, day: str) -> str:
    """klines 的路径多一层周期目录(只用 1d);其余数据集是 <kind>/<PAIR>/<PAIR>-<kind>-<day>.zip。"""
    if kind == "klines":
        return f"klines/{pair}/1d/{pair}-1d-{day}.zip"
    return f"{kind}/{pair}/{pair}-{kind}-{day}.zip"


#: S-698:现货月档(只取 1d klines),给 binance_hist 的现货重写与补深度。同一个入口加 market 参数,不新开取数函数。
BINANCE_VISION_SPOT_KINDS = frozenset({"klines"})


async def get_binance_vision_um_daily(kind: str, pair: str, day: str, *, monthly: bool = False,
                                      index: bool = False, max_keys: int = 1000, market: str = "um") -> Optional[bytes]:
    """T-133:U 本位永续某一天的历史档(zip 原样字节)。404 ⇒ None(那天没有文件 —— 未上市 / 未上传);
    其他非 200 ⇒ 抛错(读不到 ≠ 没有)。kind 只能是 BINANCE_VISION_KINDS 里的。
    monthly=True 时 day 是 'YYYY-MM',取月档(kind 只能是 BINANCE_VISION_MONTHLY_KINDS 里的)——
    同一个入口加一个参数,不新开取数函数(取数入口只减不增)。
    index=True(S-683)取的是同一个数据集的**目录**(S3 列表 XML 原样字节),不是档:
    pair 为空 ⇒ 列出这个数据集下所有合约(day 当翻页 marker,即上一页最后一个合约名);
    pair 给了 ⇒ 列出这个合约的档,从 day 之后开始(day 为空 = 从第一份起),最多 max_keys 个。"""
    if market not in ("um", "spot"):
        raise ValueError(f"binance vision market 只能是 um / spot,收到 {market!r}")
    root = "futures/um" if market == "um" else "spot"
    base = f"https://data.binance.vision/data/{root}/{'monthly' if monthly else 'daily'}"
    allowed = (BINANCE_VISION_SPOT_KINDS if market == "spot"
               else BINANCE_VISION_MONTHLY_KINDS if monthly else BINANCE_VISION_KINDS)
    if kind not in allowed:
        raise ValueError(f"binance vision {market} {'月档' if monthly else '数据集'} {kind!r} 不在白名单 {sorted(allowed)}")
    if index:
        top = f"data/{root}/{'monthly' if monthly else 'daily'}/{kind}/"
        if pair:
            prefix = top + (f"{pair}/1d/" if kind == "klines" else f"{pair}/")
            marker = (prefix + _bv_path(kind, pair, day).rsplit("/", 1)[1]) if day else ""
            params = {"prefix": prefix, "max-keys": str(int(max_keys))}
        else:
            prefix, params = top, {"prefix": top, "delimiter": "/"}
            marker = f"{top}{day}/" if day else ""
        if marker:
            params["marker"] = marker
        resp = await _get_binance_client().get(BINANCE_VISION_INDEX, params=params, timeout=30)
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code} data.binance.vision 目录 {prefix}")
        return resp.content
    url = f"{base}/{_bv_path(kind, pair, day)}"
    resp = await _get_binance_client().get(url, timeout=30)
    if resp.status_code == 404:
        return None
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} data.binance.vision {kind} {pair} {day}")
    return resp.content


async def get_binance_funding_page(symbol: str, start_ms: int, limit: int = 1000) -> list:
    """S-509:一页永续资金费率记录(fundingTime / fundingRate / markPrice),从 start_ms 起。非 200 ⇒ 抛错。"""
    resp = await _get_binance_client().get(
        BINANCE_FUNDING_URL, timeout=30,
        params={"symbol": symbol.upper(), "startTime": int(start_ms), "limit": int(limit)})
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} fapi.binance.com")
    return resp.json()


async def get_klines_okx(symbol: str, interval: str = "1d", months: int = 6) -> list[dict]:
    """
    Fetch historical klines from OKX.

    Args:
        symbol: e.g., "BTC-USDT", "ETH-USDT"
        interval: "1D", "1H", "4H", etc. (OKX format)
        months: number of months of history

    Returns:
        List of kline dicts: [{"time": ts, "open":, "high":, "low":, "close":, "volume":}, ...]
    """
    import httpx

    # Map interval format
    interval_map = {"1d": "1D", "1h": "1H", "4h": "4H", "15m": "15M", "5m": "5M"}
    okx_interval = interval_map.get(interval, "1D")

    # OKX uses after/before for pagination, we fetch the most recent ~6 months
    params = {
        "instId": symbol.upper().replace("USDT", "-USDT"),
        "bar": okx_interval,
        "limit": 100,
    }

    try:
        client = _get_misc_client()
        resp = await client.get(OKX_KLINES_URL, params=params, timeout=30)
        if resp.status_code != 200:
            return []
        data = resp.json()
        if data.get("code") != "0":
            return []
        klines = data.get("data", [])
        # OKX returns: [time, open, high, low, close, volume, ...]
        return [
            {
                "time": int(k[0]),
                "open": float(k[1]),
                "high": float(k[2]),
                "low": float(k[3]),
                "close": float(k[4]),
                "volume": float(k[5]),
                "timestamp": datetime.fromtimestamp(int(k[0]) / 1000, tz=timezone.utc).isoformat(),
            }
            for k in reversed(klines)  # Oldest first
        ]
    except Exception as e:
        _logger.warning(f"[OKX] klines error for {symbol}: {e}")
        return []


async def get_klines(symbol: str, source: str = "binance", interval: str = "1d", months: int = 6) -> list[dict]:
    """
    Unified klines fetcher - try primary source, fallback to other.

    Args:
        symbol: e.g., "BTCUSDT"
        source: "binance", "okx", or "auto" (try binance first, then okx)
    """
    if source == "binance" or source == "auto":
        result = await get_klines_binance(symbol, interval, months)
        if result:
            return result

    if source == "okx" or source == "auto":
        return await get_klines_okx(symbol, interval, months)

    return []


# ══════════════════════════════════════════════════════════════════════════════
# EODHD — Macro Economic Indicators + Equity Fundamentals
# Requires EODHD_API_KEY in Railway env vars.
# Plans: All-World ~$80/mo  ·  Fundamentals World ~$50/mo  ·  Free plan = EOD only
# Docs: https://eodhd.com/financial-apis/
# ══════════════════════════════════════════════════════════════════════════════

EODHD_BASE = "https://eodhd.com/api"

# Macro indicator codes recognised by EODHD /macro-indicator/{country}
_EODHD_MACRO_INDICATORS = {
    "cpi_yoy":          "inflation_consumer_prices_annual",
    "gdp_growth":       "real_gdp_growth",
    "unemployment":     "unemployment_rate",
    "interest_rate":    "interest_rate",       # central bank policy rate
    "real_interest":    "real_interest_rate",
}

# Which countries we care about — ISO 2-letter
_MACRO_COUNTRIES = ["usa", "hkg", "chn"]


async def get_eodhd_macro_indicators(country: str = "usa") -> dict:
    """
    Fetch latest macro economic indicators for a country from EODHD.
    Returns: {cpi_yoy, gdp_growth, unemployment, interest_rate, real_interest, country, source}
    TTL: 4 hours Redis (macro data is daily/monthly; no need to hammer)
    """
    if not EODHD_KEY:
        return {"error": "EODHD_API_KEY not set", "country": country}

    country = country.lower()
    key = f"eodhd_macro_{country}"
    cached = _cache_get(key, ttl=14400)   # 4h in-mem
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    client = _get_misc_client()
    result = {"country": country, "source": "eodhd", "indicators": {}}
    errors = []

    async def _fetch_one(short_name: str, indicator_code: str):
        try:
            r = await client.get(
                f"{EODHD_BASE}/macro-indicator/{country}",
                params={
                    "indicator": indicator_code,
                    "fmt": "json",
                    "api_token": EODHD_KEY,
                    "limit": 4,          # last 4 readings for trend
                },
                timeout=10,
            )
            if r.status_code == 200:
                data = r.json()
                if data and isinstance(data, list):
                    latest = data[0]
                    prev   = data[1] if len(data) > 1 else None
                    return short_name, {
                        "value":       float(latest.get("value", 0) or 0),
                        "date":        latest.get("date", ""),
                        "prev_value":  float(prev.get("value", 0)) if prev else None,
                        "trend":       "up" if prev and float(latest.get("value", 0)) > float(prev.get("value", 0)) else "down",
                    }
        except Exception as e:
            errors.append(f"{short_name}: {e}")
        return short_name, None

    tasks = [_fetch_one(k, v) for k, v in _EODHD_MACRO_INDICATORS.items()]
    fetched = await asyncio.gather(*tasks)

    for short_name, data in fetched:
        if data:
            result["indicators"][short_name] = data

    result["errors"] = errors if errors else None

    # Derive simple regime signal from EODHD data
    inds = result["indicators"]
    if not inds:
        # All indicators failed — EODHD free plan may not cover macro data, or API errored silently
        result["error"] = "EODHD_MACRO_UNAVAILABLE"
        result["derived_regime"] = "UNKNOWN"
        result["regime_inputs"] = {}
    else:
        cpi   = inds.get("cpi_yoy",       {}).get("value", 0) or 0
        gdp   = inds.get("gdp_growth",    {}).get("value", 0) or 0
        rate  = inds.get("interest_rate", {}).get("value", 0) or 0
        rate_trend = inds.get("interest_rate", {}).get("trend", "")

        regime = _derive_macro_regime(cpi=cpi, gdp=gdp, rate=rate, rate_trend=rate_trend)
        result["derived_regime"] = regime
        result["regime_inputs"]  = {"cpi_yoy": cpi, "gdp_growth": gdp, "policy_rate": rate}

    await _redis_set(key, result, ttl=14400)
    return _cache_set(key, result)


def _derive_macro_regime(cpi: float, gdp: float, rate: float, rate_trend: str) -> str:
    """
    Simple regime classification from EODHD macro indicators.
    Used as Railway-side fallback when Mac Mini hasn't pushed a regime.

    Thresholds calibrated to post-2020 environment:
      TIGHTENING   : CPI > 4% OR rate rising AND CPI > 3%
      EASING       : rate falling AND CPI < 3%
      STAGFLATION  : CPI > 4% AND GDP < 1.5%
      GOLDILOCKS   : CPI 1.5-3.5% AND GDP > 2.5% AND rate stable
      RISK_ON      : GDP > 2% AND CPI moderate (2-4%)
      RISK_OFF     : GDP < 1% OR rate > 5% AND CPI > 3%
    """
    if cpi > 4 and gdp < 1.5:
        return "STAGFLATION"
    if cpi > 4 or (rate_trend == "up" and cpi > 3):
        return "TIGHTENING"
    if rate_trend == "down" and cpi < 3:
        return "EASING"
    if 1.5 <= cpi <= 3.5 and gdp > 2.5 and rate_trend != "up":
        return "GOLDILOCKS"
    if gdp < 1 or (rate > 5 and cpi > 3):
        return "RISK_OFF"
    return "RISK_ON"


def derive_regime_unified(
    vix: Optional[float] = None,
    fng_value: Optional[int] = None,
    btc_30d: float = 0.0,
    btc_dom: float = 52.0,
    cpi: float = 0.0,
    gdp: float = 0.0,
    rate: float = 0.0,
    rate_trend: str = "",
) -> str:
    """
    Weighted regime classifier combining crypto sentiment (VIX/FNG/BTC) and
    real-economy signals (CPI/GDP/rates). Returns a unified regime string.

    Weights:
      Crypto sentiment (VIX/FNG/BTC momentum): 40%
      Real-economy (CPI/GDP/rates):          60%

    Each signal normalized 0-100:
      vix_sentiment:   100-vix  (VIX 10→90, 30→70 is bearish)
      fng_sentiment:   fng      (FNG 0-100 direct)
      btc_momentum:    BTC 30d change mapped to 0-100
      econ_sentiment:  derived from _derive_macro_regime on macro inputs

    All regimes: Goldilocks / Risk-On / Easing / Neutral / Tightening / Risk-Off / Stagflation
    """
    # ── Crypto sentiment score (0-100) ───────────────────────────────────────
    vix_s  = max(0.0, min(100.0, 100.0 - (vix or 20.0)))       # low VIX = bullish
    fng_s  = max(0.0, min(100.0, float(fng_value or 50)))
    btc_s  = max(0.0, min(100.0, (btc_30d + 20) * 2.5))        # -20%→0, +20%→100

    crypto_score = vix_s * 0.35 + fng_s * 0.40 + btc_s * 0.25   # 0-100

    # ── Real-economy score (0-100) ─────────────────────────────────────────────
    # Use the same threshold logic as _derive_macro_regime but emit a 0-100 score
    _MACRO_WEIGHTS = {
        "STAGFLATION": 10,
        "TIGHTENING":  25,
        "RISK_OFF":    20,
        "NEUTRAL":     45,
        "EASING":      60,
        "RISK_ON":     70,
        "GOLDILOCKS":  85,
    }
    macro_regime = _derive_macro_regime(cpi=cpi, gdp=gdp, rate=rate, rate_trend=rate_trend)
    macro_score = _MACRO_WEIGHTS.get(macro_regime, 45)

    # ── Weighted combined score ─────────────────────────────────────────────────
    combined = crypto_score * 0.40 + macro_score * 0.60          # 0-100

    if combined >= 80:
        return "GOLDILOCKS"
    if combined >= 70:
        return "RISK_ON"
    if combined >= 60:
        return "EASING"
    if combined >= 45:
        return "NEUTRAL"
    if combined >= 30:
        return "TIGHTENING"
    if combined < 20:
        return "RISK_OFF"
    return "STAGFLATION"


# ── World Bank Fallback — Free macro data for HK / CN / USA ───────────────────
# World Bank API: https://api.worldbank.org/v2
# No API key required. Annual data, updated ~6 months after year-end.
# Used as fallback when EODHD is unavailable (expired key or free plan limit).

async def _get_worldbank_macro(country: str) -> dict:
    """
    Free fallback for EODHD macro data using World Bank API + yfinance.
    Returns same structure as get_eodhd_macro_indicators().
    Country codes: 'hkg', 'chn', 'usa'
    """
    WB_CODES = {"hkg": "HKG", "chn": "CHN", "usa": "USA"}
    WB_BASE = "https://api.worldbank.org/v2"

    wb_code = WB_CODES.get(country.lower(), country.upper())
    indicators = {}

    async def _fetch_wb(short_name, wb_indicator):
        try:
            client = _get_misc_client()
            r = await client.get(
                f"{WB_BASE}/country/{wb_code}/indicator/{wb_indicator}",
                params={"format": "json", "mrv": 2, "per_page": 2},
                timeout=10,
            )
            if r.status_code == 200:
                data = r.json()
                rows = data[1] if len(data) > 1 else []
                rows = [x for x in (rows or []) if x.get("value") is not None]
                if rows:
                    latest = rows[0]
                    prev = rows[1] if len(rows) > 1 else None
                    val = float(latest["value"])
                    prev_val = float(prev["value"]) if prev else None
                    return short_name, {
                        "value": round(val, 2),
                        "date": latest.get("date", ""),
                        "prev_value": round(prev_val, 2) if prev_val else None,
                        "trend": "up" if prev_val and val > prev_val else "down",
                        "source": "worldbank",
                    }
        except Exception:
            pass
        return short_name, None

    tasks = [
        _fetch_wb("cpi_yoy",      "FP.CPI.TOTL.ZG"),
        _fetch_wb("gdp_growth",   "NY.GDP.MKTP.KD.ZG"),
        _fetch_wb("unemployment", "SL.UEM.TOTL.ZS"),
    ]
    fetched = await asyncio.gather(*tasks)
    for name, val in fetched:
        if val:
            indicators[name] = val

    # Known policy rates — updated May 2026
    # Fed: 4.25% (two 25bp cuts in 2025 from 4.75% peak)
    # HKMA: tracks USD LIBOR/SOFR closely, effectively 4.25-4.50%
    # PBOC: continued easing, MLF rate 3.10%
    policy_rates = {
        "hkg": {"value": 4.25, "date": "2026-05", "trend": "down", "source": "hkma", "prev_value": 4.75},
        "chn": {"value": 3.10, "date": "2026-05", "trend": "down", "source": "pboc", "prev_value": 3.35},
        "usa": {"value": 4.25, "date": "2026-05", "trend": "down", "source": "fed",  "prev_value": 4.50},
    }
    if country.lower() in policy_rates:
        indicators["interest_rate"] = policy_rates[country.lower()]

    # PMI proxy from yfinance equity index momentum (5-day return → 50 ± 15 scale)
    yf_symbols = {"hkg": "^HSI", "chn": "000001.SS", "usa": "SPY"}
    yf_sym = yf_symbols.get(country.lower())
    if yf_sym:
        try:
            import yfinance as yf
            ticker = yf.Ticker(yf_sym)
            hist = ticker.history(period="5d")
            if not hist.empty:
                close_latest = float(hist["Close"].iloc[-1])
                close_prev   = float(hist["Close"].iloc[0])
                pct = round((close_latest - close_prev) / close_prev * 100, 2)
                pmi_proxy = round(50 + max(-15, min(15, pct * 2)), 1)
                indicators["pmi"] = {
                    "value": pmi_proxy,
                    "date": hist.index[-1].strftime("%Y-%m-%d"),
                    "trend": "up" if pct > 0 else "down",
                    "source": "yfinance_proxy",
                    "note": f"{yf_sym} 5d: {pct:+.2f}%",
                }
        except Exception:
            pass

    if not indicators:
        return {"error": "WORLDBANK_UNAVAILABLE", "country": country, "indicators": {}}

    cpi        = indicators.get("cpi_yoy",       {}).get("value", 0) or 0
    gdp        = indicators.get("gdp_growth",    {}).get("value", 0) or 0
    rate       = indicators.get("interest_rate", {}).get("value", 0) or 0
    rate_trend = indicators.get("interest_rate", {}).get("trend", "")

    return {
        "country":        country,
        "source":         "worldbank+yfinance",
        "indicators":     indicators,
        "derived_regime": _derive_macro_regime(cpi=cpi, gdp=gdp, rate=rate, rate_trend=rate_trend),
        "regime_inputs":  {"cpi_yoy": cpi, "gdp_growth": gdp, "policy_rate": rate},
    }


# ── FRED Fallback — Free macro data (no API key required) ─────────────────────
# FRED: Federal Reserve Economic Data (St. Louis Fed)
# Series used:
#   CPALTT01USM661S  — CPI YoY % (monthly, already year-over-year)
#   A191RL1Q225SBEA   — Real GDP QoQ % (quarterly)
#   UNRATE           — Unemployment rate % (monthly)
#   FEDFUNDS         — Federal funds rate % (monthly)

_FRED_SERIES = {
    "cpi_yoy":       "CPALTT01USM661S",
    "gdp_growth":    "A191RL1Q225SBEA",
    "unemployment":  "UNRATE",
    "interest_rate": "FEDFUNDS",
}


async def _get_fred_macro_indicators(country: str = "usa") -> dict:
    """
    Fetch latest US macro indicators from FRED (Federal Reserve Economic Data).
    Free, no API key needed. Used as fallback when EODHD is unavailable.

    Series used:
      CPIAUCSL        — CPI index level (monthly), used to compute YoY %
      A191RL1Q225SBEA — Real GDP QoQ % (quarterly, already percent change)
      UNRATE          — Unemployment rate % (monthly)
      FEDFUNDS        — Federal funds rate % (monthly)
    TTL: 4 hours Redis.
    """
    if country.lower() != "usa":
        return {"country": country, "error": "FRED fallback only supports USA"}

    key = "fred_macro_usa"
    cached = _cache_get(key, ttl=14400)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    client = _get_misc_client()
    result = {"country": "usa", "source": "fred", "indicators": {}}
    errors = []

    async def _fetch_cpi_yoy():
        """CPI YoY: fetch CPIAUCSL, compute 12-month % change."""
        try:
            r = await client.get(
                "https://fred.stlouisfed.org/graph/fredgraph.csv",
                params={"id": "CPIAUCSL", "limit": 14},
                timeout=15,
            )
            if r.status_code == 200:
                lines = r.text.strip().split("\n")
                rows = [ln.split(",") for ln in lines[1:] if ln]
                rows_sorted = sorted(rows, key=lambda r: r[0], reverse=True)
                # rows_sorted[0] = latest month, [12] = same month last year
                if len(rows_sorted) >= 13:
                    latest = rows_sorted[0]
                    prev = rows_sorted[12]
                    val = float(latest[1])
                    prev_val = float(prev[1])
                    yoy = (val - prev_val) / prev_val * 100
                    # 10-29:prev_value 原来是「去年同月的环比」(一年前那个月比它前一个月),页面上 3.72 旁边写着 0.3;
                    # trend 原来是「YoY > 0 就 up」—— 通胀为正就永远 up。两者都改成「上个月的同比」。
                    prev_yoy = None
                    if len(rows_sorted) > 13:
                        base = float(rows_sorted[13][1])
                        prev_yoy = round((float(rows_sorted[1][1]) - base) / base * 100, 2) if base else None
                    return {
                        "value":     round(yoy, 2),
                        "date":      latest[0],
                        "prev_value": prev_yoy,
                        "trend":     ("up" if yoy > prev_yoy else "down") if prev_yoy is not None else None,
                    }
        except Exception as e:
            errors.append(f"cpi_yoy: {e}")
        return None

    async def _fetch_series(short_name: str, series_id: str):
        try:
            r = await client.get(
                "https://fred.stlouisfed.org/graph/fredgraph.csv",
                params={"id": series_id, "limit": 4},
                timeout=15,
            )
            if r.status_code == 200:
                lines = r.text.strip().split("\n")
                rows = [ln.split(",") for ln in lines[1:] if ln]
                rows_sorted = sorted(rows, key=lambda r: r[0], reverse=True)
                if len(rows_sorted) >= 2:
                    latest = rows_sorted[0]
                    prev = rows_sorted[1]
                    try:
                        val = float(latest[1])
                        prev_val = float(prev[1])
                        return short_name, {
                            "value":      val,
                            "date":       latest[0],
                            "prev_value": prev_val,
                            "trend":      "up" if val > prev_val else "down",
                        }
                    except (ValueError, IndexError):
                        pass
        except Exception as e:
            errors.append(f"{short_name}: {e}")
        return short_name, None

    # Fetch all in parallel
    cpi_task = _fetch_cpi_yoy()
    gdp_task = _fetch_series("gdp_growth", "A191RL1Q225SBEA")
    unemp_task = _fetch_series("unemployment", "UNRATE")
    rate_task = _fetch_series("interest_rate", "FEDFUNDS")

    cpi_data, gdp_result, unemp_result, rate_result = await asyncio.gather(
        cpi_task, gdp_task, unemp_task, rate_task
    )

    if cpi_data:
        result["indicators"]["cpi_yoy"] = cpi_data
    if gdp_result:
        _, gdp_val = gdp_result
        if gdp_val:
            result["indicators"]["gdp_growth"] = gdp_val
    if unemp_result:
        _, unemp_val = unemp_result
        if unemp_val:
            result["indicators"]["unemployment"] = unemp_val
    if rate_result:
        _, rate_val = rate_result
        if rate_val:
            result["indicators"]["interest_rate"] = rate_val

    result["errors"] = errors if errors else None

    inds = result["indicators"]
    if not inds:
        result["error"] = "FRED_UNAVAILABLE"
        result["derived_regime"] = "UNKNOWN"
        result["regime_inputs"] = {}
    else:
        cpi        = inds.get("cpi_yoy",       {}).get("value", 0) or 0
        gdp_raw    = inds.get("gdp_growth",    {}).get("value", 0) or 0
        rate       = inds.get("interest_rate", {}).get("value", 0) or 0
        rate_trend = inds.get("interest_rate", {}).get("trend", "")
        # A191RL1Q225SBEA 已经是「环比,季调后折年率」(SAAR)—— 原来再 ×4,2.2% 变成 8.8% 喂进状态阈值(10-29)
        gdp        = gdp_raw

        regime = _derive_macro_regime(cpi=cpi, gdp=gdp, rate=rate, rate_trend=rate_trend)
        result["derived_regime"] = regime
        result["regime_inputs"]  = {"cpi_yoy": cpi, "gdp_growth": gdp, "policy_rate": rate}

    await _redis_set(key, result, ttl=14400)
    return _cache_set(key, result)




async def get_eodhd_fundamentals(ticker: str, exchange: str = "US") -> dict:
    """
    EODHD equity fundamentals — P/E, EPS, revenue, margins, beta.
    Covers SPY/QQQ/AAPL/MSFT/NVDA/GOOGL/AMZN/META/TSLA/GLD/TLT and others.
    TTL: 6 hours (fundamentals update daily post-close at most)

    ticker: e.g. "SPY", "AAPL", "NVDA"
    exchange: "US" for NYSE/NASDAQ, "TO" for TSX, "LSE" for London, etc.
    """
    if not EODHD_KEY:
        return {"error": "EODHD_API_KEY not set", "ticker": ticker}

    key = f"eodhd_fund_{ticker}_{exchange}"
    cached = _cache_get(key, ttl=21600)   # 6h
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)
    # Negative cache — same reasoning as get_cg_developer_data (S-104): the 6 h
    # TTL above stores successes only, so a failing EODHD was re-attempted for
    # every ticker on every build at 12 s a call.
    neg = _cache_get(f"{key}__neg", ttl=_NEG_TTL_S)
    if neg is None:
        neg = await _redis_get(f"{key}__neg")
    if neg:
        return {"ticker": ticker,
                "error": f"negative-cached: {str(neg.get('error'))[:80]}"}

    client = _get_misc_client()
    try:
        r = await client.get(
            f"{EODHD_BASE}/{ticker}.{exchange}/fundamentals",
            params={
                "fmt": "json",
                "api_token": EODHD_KEY,
                # Fetch only the fields we need — reduce response size
                "filter": ",".join([
                    "General::Code",
                    "General::Type",
                    "General::Sector",
                    "General::Industry",
                    "Highlights::MarketCapitalizationMln",
                    "Highlights::PERatio",
                    "Highlights::ForwardPE",
                    "Highlights::EPS",
                    "Highlights::EPSEstimateNextYear",
                    "Highlights::DividendYield",
                    "Highlights::RevenueGrowthTTM",
                    "Highlights::GrossProfitTTM",
                    "Highlights::EBITDAMrgin",
                    "Technicals::Beta",
                    "Valuation::TrailingPE",
                    "Valuation::ForwardPE",
                    "Valuation::PriceSalesTTM",
                    "Valuation::PriceBookMRQ",
                ]),
            },
            timeout=12,
        )
        r.raise_for_status()
        raw = r.json()

        # Flatten into a clean dict — raw EODHD structure is deeply nested
        hi = raw.get("Highlights", {}) or {}
        tech = raw.get("Technicals", {}) or {}
        val  = raw.get("Valuation",  {}) or {}
        gen  = raw.get("General",    {}) or {}

        result = {
            "ticker":          ticker,
            "exchange":        exchange,
            "type":            gen.get("Type", ""),
            "sector":          gen.get("Sector", ""),
            "industry":        gen.get("Industry", ""),
            "market_cap_mln":  _safe_float(hi.get("MarketCapitalizationMln")),
            "pe_ratio":        _safe_float(hi.get("PERatio") or val.get("TrailingPE")),
            "forward_pe":      _safe_float(hi.get("ForwardPE") or val.get("ForwardPE")),
            "eps":             _safe_float(hi.get("EPS")),
            "eps_next_year":   _safe_float(hi.get("EPSEstimateNextYear")),
            "dividend_yield":  _safe_float(hi.get("DividendYield")),
            "revenue_growth":  _safe_float(hi.get("RevenueGrowthTTM")),
            "gross_profit":    _safe_float(hi.get("GrossProfitTTM")),
            "ebitda_margin":   _safe_float(hi.get("EBITDAMrgin")),  # note: EODHD typo preserved
            "beta":            _safe_float(tech.get("Beta")),
            "price_to_sales":  _safe_float(val.get("PriceSalesTTM")),
            "price_to_book":   _safe_float(val.get("PriceBookMRQ")),
            "source":          "eodhd",
        }
        await _redis_set(key, result, ttl=21600)
        return _cache_set(key, result)
    except Exception as e:
        _neg = {"error": str(e)[:200], "at": int(time.time())}
        _cache_set(f"{key}__neg", _neg)
        await _redis_set(f"{key}__neg", _neg, ttl=_NEG_TTL_S)
        return {"error": str(e), "ticker": ticker}


async def get_eodhd_eod_data(ticker: str, exchange: str = "US") -> Optional[dict]:
    """
    TradFi price + 30d momentum from EODHD end-of-day history.

    Primary TradFi price source — replaces yfinance, which is rate-limited and has
    blocked the portal (2026-06). Returns the SAME shape as cis_provider's
    get_yfinance_data so it's a drop-in: price, change_24h/7d/30d, volume_24h,
    high/low, volatility_30d, market_cap.

    EODHD `/eod/{ticker}.{ex}` returns daily OHLCV: [{date, open, high, low,
    close, adjusted_close, volume}, …] ascending by date.
    TTL: 1h Redis.
    """
    if not EODHD_KEY:
        return None
    key = f"eodhd_eod_{ticker}_{exchange}"
    cached = _cache_get(key, ttl=3600)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    from datetime import date, timedelta
    frm = (date.today() - timedelta(days=50)).isoformat()
    client = _get_misc_client()
    try:
        r = await client.get(
            f"{EODHD_BASE}/eod/{ticker}.{exchange}",
            params={"fmt": "json", "api_token": EODHD_KEY, "period": "d", "from": frm},
            timeout=12,
        )
        r.raise_for_status()
        rows = r.json()
        if not isinstance(rows, list) or len(rows) < 2:
            return None
        closes = [_safe_float(x.get("adjusted_close") or x.get("close")) for x in rows]
        closes = [c for c in closes if c is not None and c > 0]
        if len(closes) < 2:
            return None

        price_now = closes[-1]

        def _chg(n: int) -> float:
            if len(closes) > n:
                ref = closes[-(n + 1)]
                return round((price_now - ref) / ref * 100, 2) if ref else 0.0
            return 0.0

        change_24h = _chg(1)
        change_7d  = _chg(7)
        change_30d = _chg(30)

        # volatility: std of daily returns over the window
        rets = [
            (closes[i] - closes[i - 1]) / closes[i - 1]
            for i in range(1, len(closes)) if closes[i - 1]
        ]
        if rets:
            mean = sum(rets) / len(rets)
            volatility_30d = (sum((x - mean) ** 2 for x in rets) / len(rets)) ** 0.5
        else:
            volatility_30d = 0.0

        last = rows[-1]
        high_24h = _safe_float(last.get("high")) or 0.0
        low_24h  = _safe_float(last.get("low")) or 0.0
        volume_24h = _safe_float(last.get("volume")) or 0.0
        window_high = max(closes)
        ath_chg = round((price_now - window_high) / window_high * 100, 1) if window_high else 0.0

        # Market cap — REQUIRED by the Fundamental pillar (mcap=0 craters F→0 →
        # the whole asset grades F). yfinance used to supply this; EODHD /eod does
        # not, so fetch it from fundamentals (equities: MarketCapitalizationMln;
        # ETFs: ETF_Data.TotalAssets). Best-effort, cached.
        market_cap = 0.0
        try:
            fr = await client.get(
                f"{EODHD_BASE}/fundamentals/{ticker}.{exchange}",
                params={"fmt": "json", "api_token": EODHD_KEY,
                        "filter": "Highlights::MarketCapitalizationMln,ETF_Data::TotalAssets,General::Type"},
                timeout=10,
            )
            if fr.status_code == 200:
                fj = fr.json() or {}
                mc_mln = _safe_float((fj.get("Highlights") or {}).get("MarketCapitalizationMln")
                                     if isinstance(fj.get("Highlights"), dict) else fj.get("MarketCapitalizationMln"))
                etf_aum = _safe_float((fj.get("ETF_Data") or {}).get("TotalAssets")
                                      if isinstance(fj.get("ETF_Data"), dict) else fj.get("TotalAssets"))
                if mc_mln:
                    market_cap = mc_mln * 1e6
                elif etf_aum:
                    market_cap = etf_aum
        except Exception:
            pass
        # Fallback floor: if cap still unknown, estimate from price×volume so the
        # F pillar is never starved to 0 by a missing-data gap.
        if not market_cap and price_now and volume_24h:
            market_cap = price_now * volume_24h * 30   # rough ADV→cap proxy

        result = {
            "symbol":        ticker,
            "price":         price_now,
            "market_cap":    market_cap,
            "volume_24h":    volume_24h,
            "change_24h":    change_24h,
            "high_24h":      high_24h,
            "low_24h":       low_24h,
            "change_7d":     change_7d,
            "change_30d":    change_30d,
            "volatility_30d": round(volatility_30d, 5),
            "circulating_supply": 0,
            "total_supply":  0,
            "ath_change_percentage": ath_chg,
            "source":        "eodhd_eod",
        }
        await _redis_set(key, result, ttl=3600)
        return _cache_set(key, result)
    except Exception as e:
        _logger.warning(f"[EODHD] eod fetch failed for {ticker}.{exchange}: {e}")
        return None


def _safe_float(val) -> Optional[float]:
    """Safely convert EODHD value to float; returns None for null/None/empty."""
    if val is None or val == "" or val == "None":
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


async def get_eodhd_earnings_calendar(symbols: list[str], days_ahead: int = 14) -> list[dict]:
    """
    Upcoming earnings events for a list of tickers (EODHD earnings calendar).
    Useful for S pillar — earnings dates create volatility; pre-earnings premium.
    TTL: 4 hours (calendar doesn't change intraday)

    symbols: ['AAPL', 'NVDA', 'MSFT', 'GOOGL', 'AMZN', 'META', 'TSLA']
    Returns: [{symbol, report_date, eps_estimate, eps_actual, surprise_pct}, ...]
    """
    if not EODHD_KEY:
        return []

    from datetime import date, timedelta
    today    = date.today()
    end_date = today + timedelta(days=days_ahead)
    key = f"eodhd_earnings_{','.join(sorted(symbols))}_{today.isoformat()}"
    cached = _cache_get(key, ttl=14400)
    if cached:
        return cached

    client = _get_misc_client()
    try:
        r = await client.get(
            f"{EODHD_BASE}/calendar/earnings",
            params={
                "fmt":       "json",
                "api_token": EODHD_KEY,
                "from":      today.isoformat(),
                "to":        end_date.isoformat(),
                "symbols":   ",".join(f"{s}.US" for s in symbols),
            },
            timeout=10,
        )
        r.raise_for_status()
        raw = r.json()
        earnings = raw.get("earnings", []) if isinstance(raw, dict) else raw
        result = []
        for e in earnings:
            result.append({
                "symbol":      e.get("code", "").replace(".US", ""),
                "report_date": e.get("report_date", ""),
                "eps_estimate":  _safe_float(e.get("estimate")),
                "eps_actual":    _safe_float(e.get("actual")),
                "surprise_pct":  _safe_float(e.get("percent")),
                "before_after_market": e.get("before_after_market", ""),
            })
        result.sort(key=lambda x: x["report_date"])
        return _cache_set(key, result)
    except Exception as e:
        # Was silent: an empty calendar in earnings week looked like "nothing scheduled".
        _logger.warning(f"[EODHD] earnings calendar failed: {type(e).__name__}: {str(e)[:160]}")
        return []


# ══════════════════════════════════════════════════════════════════════════════
# COINGECKO —— 每个端点**一条活路**(S-895 阶段 5)
#
# 同一族端点原来各有各的活路(各自发各自的请求,参数还各不相同):
#   `/coins/{id}`         —— developer_data / categories / community_data 各打一次
#   `/coins/{id}/tickers` —— 集中度 与 逐所深度 各打一次
#   `/coins/list`         —— 面板解析 与 持有人 各打一次
#
# 收敛的形状:**一族端点一个取数口**,消费者从同一份响应里各抽各的字段。
# 这不是「加一层统一取数层」—— 是让**已有的 data_layer** 成为那条唯一活路
# (SPINE.md:184-213「一个能力只能有一条活路」)。
# ══════════════════════════════════════════════════════════════════════════════

#: `/coins/{id}` 的**并集**参数 —— 三个消费方要的东西合起来就是这一组。
#:
#: ⚠ **为什么 community_data + developer_data 能并成一次**(2026-11-21 实测,
#:    免费档 `/api/v3/coins/bitcoin` 三种形状都带 `categories`):
#: `categories` 是币的**基础字段**,不受 community/developer 开关控制 ——
#: 那几个开关只管 `community_data` / `developer_data` / `tickers` /
#: `market_data` 这几个**子对象**。⇒ 要分类的人**不必**再单独打一次。
#: ⚠ Pro 专有字段(developer_data / community_data)在免费档不返回 ——
#: 那是**档位**问题不是形状问题:生产有 key ⇒ 走 Pro base ⇒ 字段在。
#: ⚠ `tickers` / `market_data` 一律 false —— 那是**另一个端点**
#: (`/coins/{id}/tickers`)的事,混进来就是拿一份更大的响应换零个字段。
_COIN_ID_PARAMS = {
    "localization":   "false",
    "tickers":        "false",
    "market_data":    "false",
    "community_data": "true",
    "developer_data": "true",
    "sparkline":      "false",
}

#: `/coins/{id}` 原始响应的缓存 TTL。社区/开发者数据是**准静态**的
#: (GitHub stars、issue 计数一天动不了几次)—— 10 分钟足够。
_COIN_ID_TTL_S = 600

#: `/coins/{id}/tickers` 的**并集**参数。
#:
#: ⚠ **`depth=true` 是逐所深度那个消费方要的**(`trust_score` /
#:   `bid_ask_spread_percentage` 只在 depth=true 时带);集中度那个消费方
#:   不用这两个字段,但多带无害。
#: ⚠ **页大小不能悄悄变**:两个消费方各自只取**前 N 条**
#:   (集中度:全部 ≤100;逐所深度:自己 `tickers[:50]`),
#:   而响应按 `volume_desc` 排序 ⇒ **前 N 名与分页大小无关**
#:   ⇒ `per_page=100` 在两个档位都合法(Pro 允许更大,但那只会多拿用不上的条)。
_TICKERS_PARAMS = {
    "include_exchange_logo": "false",
    "depth":                 "true",
    "order":                 "volume_desc",
    "per_page":              100,
    "page":                  1,
}

#: `/coins/{id}/tickers` 原始响应的缓存 TTL(沿用逐所深度那个消费方的 10 分钟)。
_TICKERS_TTL_S = 600

#: 本进程累计**真的发出去**的 CG 请求数(按端点族)。
#:
#: ⚠ **缓存命中不是一次外部请求** —— 共享取数口之后,「这一轮省了多少」
#: 就不能靠调用点自己数(它数的是「我调了一次取数口」,不是「我打了一次外网」)。
#: 规则 5b 的判活判据要看得见「省了多少」⇒ 真实外部请求数必须能被读出来。
_CG_EXTERNAL_CALLS: dict[str, int] = {}


def _count_external(endpoint_key: str) -> None:
    """记一次**真的发出去**的外部请求(端点族 → 次数)。

    ⚠ **必须走这个 helper**,不能写成 `_CG_EXTERNAL_CALLS.get("/coins/{id}", 0)`:
    那个字面量会被 `tests/test_cg_call_sites.py` 的扫描器当成一个 **HTTP 调用点**
    (它的判据是「`.get(`/`.post(` … 的源码段里含 CG 路径字面量」)⇒ **一次计数
    变成一个假调用点** ⇒ 形状守卫开始说假话(SPINE:170-174「一个因错误理由变绿
    的检查,比红的更坏」)。这里用变量传 key,扫描器看不见字面量。
    """
    _CG_EXTERNAL_CALLS[endpoint_key] = _CG_EXTERNAL_CALLS.get(endpoint_key, 0) + 1


def cg_external_calls(endpoint_key: str) -> int:
    """本进程累计**真的发出去**的 CG 请求数(按端点族)。缓存命中不计。

    单事件循环里读-改-写之间没有 await ⇒ 不会丢计数。
    """
    return int(_CG_EXTERNAL_CALLS.get(endpoint_key, 0))


#: `/coins/list` 的缓存 TTL —— **2 小时,不是 7 天**,理由是 platform:
#: listing(谁在交易、symbol↔id)确实以周计变化(cg_panel_sync 自己的常量就是
#: 7 天),但 **`platforms[].contract_address` 会随合约迁移而变** ⇒ 缓存里留着
#: 旧地址,持有人历史就会记到**已经迁走的合约**上 —— 那不是留个洞,是**记错**
#: (S-190 家族:错数据比洞更难被发现)。2h 是折中:稳态(6h 一轮)下缓存必然已过期
#: ⇒ 行为一字不变;积压时(1h 一轮)才各省三次。
_COIN_LIST_TTL_S = 7200


async def get_cg_coin_payload(coin_id: str, ttl: int = _COIN_ID_TTL_S) -> dict:
    """`/coins/{id}` 的**唯一**取数口(S-895 阶段 5)。

    返回 **raw** 响应字典。**读不到抛异常** —— 读不到 ≠ 没有分类/没有社区数据
    (`DATA_ARCHITECTURE.md:109`「未测量 = NaN 且必须传播」);各消费方自己决定
    怎么降级(有的返回 `available: False`,有的继续往上抛)。

    失败也**短暂缓存**(S-104 的形状):CG 挂掉时,一次超时不该被
    「每个消费方各重试一次」放大成 N 次。
    """
    key = f"cg_coin_payload_{coin_id}"
    cached = _cache_get(key, ttl=ttl)
    if cached is not None:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    neg = _cache_get(f"{key}__neg", ttl=_NEG_TTL_S)
    if neg is None:
        neg = await _redis_get(f"{key}__neg")
    if neg:
        raise RuntimeError(f"negative-cached: {str(neg.get('error'))[:120]}")

    base = CG_PRO_BASE if CG_API_KEY else "https://api.coingecko.com/api/v3"
    client = _get_cg_client()
    try:
        _count_external("/coins/{id}")
        r = await client.get(f"{base}/coins/{coin_id}", headers=_cg_headers(),
                             params=_COIN_ID_PARAMS, timeout=15)
        r.raise_for_status()
        raw = r.json() or {}
        if not isinstance(raw, dict):
            raise RuntimeError(f"/coins/{coin_id} 返回的不是对象:{type(raw).__name__}")
        await _redis_set(key, raw, ttl=ttl)
        return _cache_set(key, raw)
    except Exception as e:
        negv = {"error": str(e)[:200], "at": int(time.time())}
        _cache_set(f"{key}__neg", negv)
        await _redis_set(f"{key}__neg", negv, ttl=_NEG_TTL_S)
        raise


async def get_cg_tickers_payload(coin_id: str, ttl: int = _TICKERS_TTL_S) -> list[dict]:
    """`/coins/{id}/tickers` 的**唯一**取数口(S-895 阶段 5)。

    返回 raw `tickers` 列表(按 `volume_desc` 排序)。**读不到抛异常** ——
    读不到 ≠ 没有交易所。
    """
    key = f"cg_tickers_payload_{coin_id}"
    cached = _cache_get(key, ttl=ttl)
    if cached is not None:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    base = CG_PRO_BASE if CG_API_KEY else "https://api.coingecko.com/api/v3"
    client = _get_cg_client()
    try:
        _count_external("/coins/{id}/tickers")
        r = await client.get(f"{base}/coins/{coin_id}/tickers", headers=_cg_headers(),
                             params=_TICKERS_PARAMS, timeout=15)
        r.raise_for_status()
        tickers = (r.json() or {}).get("tickers") or []
        if not isinstance(tickers, list):
            raise RuntimeError(f"/coins/{coin_id}/tickers 返回的不是列表:{type(tickers).__name__}")
        await _redis_set(key, tickers, ttl=ttl)
        return _cache_set(key, tickers)
    except Exception:
        # 失败也短暂缓存 —— 与 get_cg_coin_payload 同一个理由(S-104)。
        negv = {"error": "tickers failed", "at": int(time.time())}
        _cache_set(f"{key}__neg", negv)
        await _redis_set(f"{key}__neg", negv, ttl=_NEG_TTL_S)
        raise


async def get_cg_coin_list(include_platform: bool = True, ttl: int = _COIN_LIST_TTL_S) -> list[dict]:
    """`/coins/list` 的**唯一**取数口(S-895 阶段 5)。

    ⚠ **只服务不需要按 status 过滤的消费者**。`/coins/list` 的响应里
    **没有 per-coin 的 `status` 字段**(实测:每条只有 id/name/platforms/symbol)
    ⇒ 拿到全量之后**本地筛不出「只留 active」** ⇒ 需要 status 过滤的那个
    调用点(`perp_mcap_backfill`)必须自己打,登记为例外(见
    `tests/test_cg_single_live_path.py` 的例外表)。

    `include_platform=true` 的载荷比不带的大(每个币带 platform 对象),
    但它**一次给全量** ⇒ 比「打两次不同的参数」少一次往返。
    """
    key = f"cg_coin_list_{'plat' if include_platform else 'plain'}"
    cached = _cache_get(key, ttl=ttl)
    if cached is not None:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    client = _get_cg_client()
    try:
        params = {"include_platform": "true"} if include_platform else {}
        _count_external("/coins/list")
        r = await client.get(f"{CG_PRO_BASE}/coins/list", headers=_cg_headers(),
                             params=params, timeout=40)
        r.raise_for_status()
        coins = r.json() or []
        if not isinstance(coins, list):
            raise RuntimeError(f"/coins/list 返回的不是列表:{type(coins).__name__}")
        await _redis_set(key, coins, ttl=ttl)
        return _cache_set(key, coins)
    except Exception:
        negv = {"error": "coins/list failed", "at": int(time.time())}
        _cache_set(f"{key}__neg", negv)
        await _redis_set(f"{key}__neg", negv, ttl=_NEG_TTL_S)
        raise


async def get_cg_categories_payload(ttl: int = 600) -> list[dict]:
    """`/coins/categories` 的**唯一**取数口(S-895 阶段 5)。返回 raw 分类列表。读不到抛异常。

    ⚠ **为什么原来有两条活路**:分类快照写入端(`src/data/market/cg_categories.py`,
    每 12 小时落一份 ~600 个分类的日度快照)与 VC 组合面板
    (`_build_cg_vc_portfolios`,10 分钟缓存)打的是**同一个端点、同一组参数**
    (CG 的默认排序就是 `market_cap_desc` ⇒ 那个 `order` 参数是冗余的)⇒
    两份载荷、两个额度池、两种新鲜度口径。

    `include_platform` 不适用(分类没有链上地址)。分类法以月计变化 ⇒ 缓存
    10 分钟;日度快照用它完全够(快照本来就是一个时点值)。
    """
    key = "cg_categories_payload"
    cached = _cache_get(key, ttl=ttl)
    if cached is not None:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)
    neg = _cache_get(f"{key}__neg", ttl=_NEG_TTL_S)
    if neg is None:
        neg = await _redis_get(f"{key}__neg")
    if neg:
        raise RuntimeError(f"negative-cached: {str(neg.get('error'))[:120]}")
    client = _get_cg_client()
    try:
        _count_external("/coins/categories")
        r = await client.get(f"{CG_PRO_BASE}/coins/categories", headers=_cg_headers(),
                             params={"order": "market_cap_desc"}, timeout=60)
        r.raise_for_status()
        cats = r.json() or []
        if not isinstance(cats, list):
            raise RuntimeError(f"/coins/categories 返回的不是列表:{type(cats).__name__}")
        await _redis_set(key, cats, ttl=ttl)
        return _cache_set(key, cats)
    except Exception as e:
        negv = {"error": str(e)[:200], "at": int(time.time())}
        _cache_set(f"{key}__neg", negv)
        await _redis_set(f"{key}__neg", negv, ttl=_NEG_TTL_S)
        raise


# ══════════════════════════════════════════════════════════════════════════════
# COINGECKO PRO — Developer Activity + Exchange Concentration
# Uses COINGECKO_API_KEY (Pro endpoint). Falls back gracefully if not set.
# ══════════════════════════════════════════════════════════════════════════════

async def get_cg_developer_data(coin_id: str) -> dict:
    """
    CoinGecko /coins/{id} — developer_data only.
    Returns commit cadence, issue velocity, contributor count, stars.
    These are direct signals for the F pillar (Fundamental) — active dev = healthier protocol.

    coin_id: CoinGecko ID, e.g. 'solana', 'ethereum', 'chainlink'
    TTL: 24 hours success / _NEG_TTL failure (see below)

    S-895 阶段 5:取数走 `get_cg_coin_payload` —— `/coins/{id}` 这一族端点
    **只有一条活路**,本函数与「分类」「社区数据」共用同一份响应。

    NEGATIVE CACHING (2026-08-07, S-104): failures used to return an error dict
    WITHOUT writing any cache entry, and the bulk caller discarded results
    containing "error". So a 24 h TTL cached successes only. When CoinGecko Pro
    was slow or rate-limiting, all 25 tech assets were re-attempted at 15 s each,
    behind Semaphore(4) = 7 serial waves, on EVERY universe build — and the build
    never finished, so nothing was ever cached, so the next build repeated it.
    A TTL that only caches success is not protection against a provider that is
    down; it is an amplifier. Failures are now cached briefly: pay once, not once
    per build.
    """
    if not CG_API_KEY:
        return {"coin_id": coin_id, "available": False}

    key = f"cg_devdata_{coin_id}"
    cached = _cache_get(key, ttl=86400)    # 24h
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)
    # Short-TTL failure marker — checked separately so it can expire fast while
    # the success entry keeps its 24 h life.
    neg = _cache_get(f"{key}__neg", ttl=_NEG_TTL_S)
    if neg is None:
        neg = await _redis_get(f"{key}__neg")
    if neg:
        return {"coin_id": coin_id, "available": False,
                "error": f"negative-cached: {str(neg.get('error'))[:80]}"}

    try:
        # S-895 阶段 5:`/coins/{id}` 的取数在 `get_cg_coin_payload` 一处 ——
        # 本函数与分类、社区数据共用同一份响应(并集参数)。
        raw  = await get_cg_coin_payload(coin_id)
        devd = raw.get("developer_data", {}) or {}

        result = {
            "coin_id":                   coin_id,
            "available":                 True,
            "forks":                     devd.get("forks", 0),
            "stars":                     devd.get("stars", 0),
            "subscribers":               devd.get("subscribers", 0),
            "total_issues":              devd.get("total_issues", 0),
            "closed_issues":             devd.get("closed_issues", 0),
            "pull_requests_merged":      devd.get("pull_requests_merged", 0),
            "pull_request_contributors": devd.get("pull_request_contributors", 0),
            "commit_count_4_weeks":      devd.get("commit_count_4_weeks", 0),
            "code_additions_4_weeks":    (devd.get("code_additions_deletions_4_weeks") or {}).get("additions", 0),
            "code_deletions_4_weeks":    (devd.get("code_additions_deletions_4_weeks") or {}).get("deletions", 0),
            "source": "coingecko_pro",
        }

        # Derived dev activity score 0-100
        result["dev_activity_score"] = _score_dev_activity(result)

        await _redis_set(key, result, ttl=86400)
        return _cache_set(key, result)
    except Exception as e:
        # Record the failure so the next build skips this coin instead of paying
        # the full 15 s timeout again. See NEGATIVE CACHING note in the docstring.
        _neg = {"error": str(e)[:200], "at": int(time.time())}
        _cache_set(f"{key}__neg", _neg)
        await _redis_set(f"{key}__neg", _neg, ttl=_NEG_TTL_S)
        return {"coin_id": coin_id, "available": False, "error": str(e)}


def _score_dev_activity(d: dict) -> float:
    """
    Scores developer activity 0-100 based on CoinGecko developer_data.
    Logarithmic scaling — avoids large projects (BTC/ETH) monopolising the score.

    Components (equal weight):
      - commit_count_4_weeks  : 0-100 (log scale, 200 commits = ~90)
      - closed_issues_4_weeks : 0-100 (log scale, 100 closed = ~90)
      - stars                 : 0-100 (log scale, 10k stars = ~90)
      - pr_merged             : 0-100 (log scale, 50 merged/mo = ~90)
    """
    import math

    def log_score(val, midpoint):
        """Maps val to 0-100 with midpoint at ~50."""
        if not val or val <= 0:
            return 0.0
        return min(100.0, 100.0 * math.log1p(val) / math.log1p(midpoint * 4))

    commits     = log_score(d.get("commit_count_4_weeks", 0),      50)
    closed      = log_score(d.get("closed_issues", 0),             200)
    stars       = log_score(d.get("stars", 0),                    5000)
    pr_merged   = log_score(d.get("pull_requests_merged", 0),      100)

    return round((commits + closed + stars + pr_merged) / 4, 1)


async def get_cg_exchange_concentration(coin_id: str) -> dict:
    """
    CoinGecko /coins/{id}/tickers — exchange volume concentration.
    High concentration (>70% on one exchange) = elevated liquidity/custody risk.
    Used in O pillar (on-chain/risk-adjusted) scoring.

    Returns:
      top_exchange: str           — name of exchange with most volume
      top_exchange_pct: float     — % of total volume on that exchange
      exchange_count: int         — number of exchanges listing this asset
      herfindahl_index: float     — 0-1 market concentration index (1 = monopoly)
      risk_flag: bool             — True if top_exchange_pct > 65%
    """
    key = f"cg_exconc_{coin_id}"
    cached = _cache_get(key, ttl=3600)   # 1h
    if cached:
        return cached
    if not CG_API_KEY:
        return {"coin_id": coin_id, "available": False}

    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    try:
        # S-895 阶段 5:`/coins/{id}/tickers` 的取数在 `get_cg_tickers_payload`
        # 一处 —— 本函数与「逐所深度」共用同一份响应(并集参数:depth=true
        # 带来的 trust_score / bid_ask_spread_percentage 本函数用不上,无害)。
        tickers = await get_cg_tickers_payload(coin_id)

        # Aggregate volume by exchange
        exchange_vol: dict[str, float] = {}
        for t in tickers:
            ex_name = (t.get("market", {}) or {}).get("name", "Unknown")
            vol_usd = float(t.get("converted_volume", {}).get("usd", 0) or 0)
            exchange_vol[ex_name] = exchange_vol.get(ex_name, 0) + vol_usd

        if not exchange_vol:
            return {"coin_id": coin_id, "available": False}

        total_vol = sum(exchange_vol.values())
        if total_vol == 0:
            return {"coin_id": coin_id, "available": False}

        sorted_ex = sorted(exchange_vol.items(), key=lambda x: x[1], reverse=True)
        top_ex, top_vol = sorted_ex[0]
        top_pct = round(top_vol / total_vol * 100, 1)

        # Herfindahl-Hirschman Index (sum of squared market shares)
        hhi = round(sum((v / total_vol) ** 2 for v in exchange_vol.values()), 4)

        result = {
            "coin_id":          coin_id,
            "available":        True,
            "top_exchange":     top_ex,
            "top_exchange_pct": top_pct,
            "exchange_count":   len(exchange_vol),
            "herfindahl_index": hhi,
            "risk_flag":        top_pct > 65,
            "top_3_exchanges":  [{"exchange": ex, "pct": round(vol / total_vol * 100, 1)}
                                  for ex, vol in sorted_ex[:3]],
            "total_volume_usd": round(total_vol, 0),
            "source": "coingecko_pro",
        }

        await _redis_set(key, result, ttl=3600)
        return _cache_set(key, result)
    except Exception as e:
        return {"coin_id": coin_id, "available": False, "error": str(e)}


async def get_cg_price_history(coin_id: str, days: int = 365) -> dict:
    """
    CoinGecko /coins/{id}/market_chart — full price history.
    Pro key unlocks up to 365 days (free tier capped at 30 days for hourly data).
    Used for: A pillar (90d+ alpha calculation), volatility regime detection.

    Returns: {coin_id, days, prices: [[ts_ms, price], ...], source}
    TTL: 2h Redis (daily candles; intraday not needed here)
    """
    if not CG_API_KEY:
        return {"coin_id": coin_id, "available": False, "reason": "no_pro_key"}

    # Clamp to safe range; Pro supports up to 'max'
    days = min(max(days, 7), 365)
    key = f"cg_history_{coin_id}_{days}d"
    cached = _cache_get(key, ttl=7200)   # 2h
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    client = _get_cg_client()
    try:
        r = await client.get(
            f"{CG_PRO_BASE}/coins/{coin_id}/market_chart",
            headers=_cg_headers(),
            params={
                "vs_currency": "usd",
                "days":        str(days),
                "interval":    "daily",    # daily candles regardless of range
            },
            timeout=20,
        )
        r.raise_for_status()
        raw    = r.json()
        prices = raw.get("prices", [])       # [[timestamp_ms, price], ...]
        volumes = raw.get("total_volumes", [])

        result = {
            "coin_id":     coin_id,
            "available":   True,
            "days":        days,
            "data_points": len(prices),
            "prices":      prices,
            "volumes":     volumes,
            "source":      "coingecko_pro",
        }
        await _redis_set(key, result, ttl=7200)
        return _cache_set(key, result)
    except Exception as e:
        return {"coin_id": coin_id, "available": False, "error": str(e)}


class CGRangeError(RuntimeError):
    """`/ohlc/range` 读取失败 —— **不是「这段时间没有数据」** (S-308)。

    这个异常存在的理由:原来的实现把 401 / 404 / 429 / schema 变更**全部
    塌成 `[]`**,而真正的原因只进 `_logger.warning`。于是 `coingecko_pro_ohlc`
    从 S-258 起一直是 0 行,**而没有任何东西知道为什么** ——
    调用方读到的是「0 根 bar」,真相是「读不到」。

    > **一个只进 stdout 的失败,对任何监控来说等于没有发生。**

    摄取路径传 `strict=True`:在那里,静默的空列表会变成一段
    看起来正常的缺口,而缺口在 `max(trade_date)` 上不可见。
    读取路径保持宽松,因为那里一个空结果只是少显示一点东西。
    """


async def get_cg_ohlc_range(coin_id: str, from_ts: int, to_ts: int,
                            interval: str = "daily", *,
                            strict: bool = False) -> list[dict]:
    """CoinGecko Pro /coins/{id}/ohlc/range — REAL OHLC candles (S-195, 2026-08-23).

    ⚠️ THIS IS THE ENDPOINT WE SHOULD HAVE BEEN USING ALL ALONG, and not using it
    is what made four months of CoinGecko Pro largely wasted.

    Jazz, 2026-08-23: "coingecko pro 这个数据源还是要价值最大化,现在我们 way
    underused". Measured the same day, that is exactly right and worse than it
    sounds. Every daily bar we store from CoinGecko comes from
    `market_chart/range`, which returns PRICE SAMPLE POINTS, not candles — and
    for short windows it returns them HOURLY regardless of `interval=daily`.
    Collapsing those to a date keeps whichever hour landed last, so our "daily
    close" was never a close. That is why our 08-19 row said BTC +0.30% while
    the venue said +7.15%.

    `/ohlc/range` returns `[ts, open, high, low, close]` — actual candles, and
    `interval=daily` is a PRO-ONLY parameter that is honoured. We pay for it
    monthly and have never called it once.

    WHAT COINGECKO IS FOR, now that Hyperliquid prices execution (S-193). Not
    marks — HL is the venue and its bars are what fills happen against. CG's
    value is BREADTH: ~17,000 assets against HL's 232 perps, plus market cap,
    dominance, categories and trending that no venue provides. It is the
    research and universe-construction source. Those are different jobs and
    conflating them is what produced a price route that could not agree with
    itself.

    Returns [] on any failure — callers must treat empty as "no data", never as
    a flat series.
    """
    if not CG_API_KEY:
        if strict:
            raise CGRangeError("COINGECKO_API_KEY 未配置 —— **这不是没有数据**")
        return []

    key = f"cg_ohlc_{coin_id}_{from_ts}_{to_ts}_{interval}"
    cached = _cache_get(key, ttl=7200)
    if cached is not None:
        return cached
    r_cached = await _redis_get(key)
    if r_cached is not None:
        return _cache_set(key, r_cached)

    client = _get_cg_client()
    try:
        r = await client.get(
            f"{CG_PRO_BASE}/coins/{coin_id}/ohlc/range",
            headers=_cg_headers(),
            params={"vs_currency": "usd", "from": from_ts, "to": to_ts,
                    "interval": interval},
            timeout=30,
        )
        if strict and r.status_code != 200:
            # ⚠️ **不要贴 body 前缀** (S-309)。CoinGecko 的错误信封是
            # `{"status":{"timestamp":…,"error_code":…,"error_message":…}}` ——
            # 有用的 `error_message` **排在 timestamp 后面**,而截 160 字
            # 恰好只留下时间戳。上一轮我就是这么把唯一有用的部分截掉的:
            # 诊断信息存在,但没能活着走到面板上。
            _msg = ""
            try:
                _st = (r.json() or {}).get("status") or {}
                _msg = str(_st.get("error_message") or _st.get("error_code") or "")
            except Exception:                                 # noqa: BLE001
                _msg = str(r.text)[:200]
            raise CGRangeError(
                f"HTTP {r.status_code} · {coin_id} · {_msg[:220]}")
        r.raise_for_status()
        raw = r.json()
        if not isinstance(raw, list):
            if strict:
                raise CGRangeError(
                    f"{coin_id}: 响应不是 list,是 {type(raw).__name__} —— "
                    f"schema 变了?body={str(raw)[:140]}")
            return []
        out = []
        for k in raw:
            if not isinstance(k, (list, tuple)) or len(k) < 5:
                continue
            try:
                # The DATE COMES FROM THE CANDLE. Never from the write clock —
                # that is the mistake this whole endpoint switch exists to end.
                #
                # S-436: and k[0] is the candle's CLOSE time, not its open. The
                # daily candle for day D is stamped D+1 00:00 UTC. Reading it as
                # D labelled every coingecko_pro_ohlc row one day late — measured
                # 18/18 days, CG(D) matched Binance(D-1) to 0.02% and Binance(D)
                # only to 0.03–6.3%. It also froze the readiness guards: the row
                # labelled D was first written early on D and never changed, so
                # "written after D's close" was never true for most coins.
                # 语义一处定义(T-049):bar_semantics.STAMP["coingecko_ohlc_range"] = "close"
                from src.data.market.bar_semantics import covered_day
                d = covered_day("coingecko_ohlc_range", k[0])
                out.append({"trade_date": d.isoformat(),
                            "open": float(k[1]), "high": float(k[2]),
                            "low": float(k[3]), "close": float(k[4])})
            except (TypeError, ValueError):
                continue
        await _redis_set(key, out, ttl=7200)
        return _cache_set(key, out)
    except CGRangeError:
        raise
    except Exception as e:                                    # noqa: BLE001
        _logger.warning(f"[CG] ohlc/range {coin_id} failed: {e}")
        if strict:
            raise CGRangeError(f"{coin_id}: {type(e).__name__}: {str(e)[:160]}")
        return []


async def get_cg_global_market_cap_chart(days: str = "max") -> dict:
    """CoinGecko Pro `/global/market_cap_chart`(Analyst 档):全市场市值与成交额的日度历史。读不到抛异常。
    返回 {"market_cap": [[ts_ms, usd]…], "volume": [[ts_ms, usd]…]}。"""
    client = _get_cg_client()
    r = await client.get(f"{CG_PRO_BASE}/global/market_cap_chart", headers=_cg_headers(), timeout=45,
                         params={"vs_currency": "usd", "days": days})
    if r.status_code != 200:
        raise RuntimeError(f"CoinGecko /global/market_cap_chart HTTP {r.status_code}: {r.text[:160]}")
    j = (r.json() or {}).get("market_cap_chart") or {}
    return {"market_cap": j.get("market_cap") or [], "volume": j.get("volume") or []}


async def get_cg_category_list_payload(ttl: int = 600) -> list[dict]:
    """`/coins/categories/list` 的**唯一**取数口(S-895 阶段 5)。返回 raw 列表。读不到抛异常。

    ⚠ **为什么原来有两条活路**:分类 id 集合(`get_cg_category_ids`,风格表头用来
    校验分类法)与 名字→id 映射(`get_cg_category_name_map`,PIT 风格指数用)
    **打的是同一个端点、同一组参数** —— 却各打各的。分类法本身以月计变化 ⇒
    缓存 10 分钟无感。
    """
    key = "cg_category_list_payload"
    cached = _cache_get(key, ttl=ttl)
    if cached is not None:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)
    neg = _cache_get(f"{key}__neg", ttl=_NEG_TTL_S)
    if neg is None:
        neg = await _redis_get(f"{key}__neg")
    if neg:
        raise RuntimeError(f"negative-cached: {str(neg.get('error'))[:120]}")
    client = _get_cg_client()
    try:
        _count_external("/coins/categories/list")
        r = await client.get(f"{CG_PRO_BASE}/coins/categories/list", headers=_cg_headers(), timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"CoinGecko /coins/categories/list HTTP {r.status_code}: {r.text[:160]}")
        cats = r.json() or []
        if not isinstance(cats, list):
            raise RuntimeError(f"/coins/categories/list 返回的不是列表:{type(cats).__name__}")
        await _redis_set(key, cats, ttl=ttl)
        return _cache_set(key, cats)
    except Exception as e:
        negv = {"error": str(e)[:200], "at": int(time.time())}
        _cache_set(f"{key}__neg", negv)
        await _redis_set(f"{key}__neg", negv, ttl=_NEG_TTL_S)
        raise


async def get_cg_category_ids() -> set[str]:
    """CoinGecko Pro `/coins/categories/list` → 全部分类 id(T-039 风格表头用来校验分类法)。读不到抛异常。"""
    return {c.get("category_id") for c in await get_cg_category_list_payload() if c.get("category_id")}


async def get_cg_derivatives_exchange_tickers(exchange_id: str) -> list[dict]:
    """S-683 修订:CoinGecko Pro `/derivatives/exchanges/{id}` 的全部未到期合约(一次请求)。
    加密合约带 `coin_id`,Binance 的股票 / 商品 / 外汇永续不带 —— 做空纸面臂用它给新上的合约分类。读不到抛异常。"""
    client = _get_cg_client()
    r = await client.get(f"{CG_PRO_BASE}/derivatives/exchanges/{exchange_id}", headers=_cg_headers(), timeout=30,
                         params={"include_tickers": "unexpired"})
    if r.status_code != 200:
        raise RuntimeError(f"CoinGecko /derivatives/exchanges/{exchange_id} HTTP {r.status_code}: {r.text[:160]}")
    return list((r.json() or {}).get("tickers") or [])


async def get_cg_markets_strict(ids: list[str]) -> list[dict]:
    """S-690 真钱过滤用:CoinGecko Pro `/coins/markets`(按 id,每次 250 个,不带 sparkline)。
    读不到**抛异常** —— `get_cg_markets` 出错回 [],用在真钱的过滤上会把「没读到」当成「没有市值」。"""
    client = _get_cg_client()
    out: list[dict] = []
    ids = sorted(set(i for i in ids if i))
    for i in range(0, len(ids), 250):
        r = await client.get(f"{CG_PRO_BASE}/coins/markets", headers=_cg_headers(), timeout=30,
                             params={"vs_currency": "usd", "ids": ",".join(ids[i:i + 250]), "per_page": 250, "page": 1,
                                     "sparkline": "false"})
        if r.status_code != 200:
            raise RuntimeError(f"CoinGecko /coins/markets HTTP {r.status_code}: {r.text[:160]}")
        out += list(r.json() or [])
    return out


async def get_cg_category_name_map() -> dict[str, str]:
    """CoinGecko Pro `/coins/categories/list` → {分类名: 分类 id}。`/coins/{id}` 给的是**名字**,分类法用的是 id(T-067)。"""
    return {c.get("name"): c.get("category_id")
            for c in await get_cg_category_list_payload() if c.get("name") and c.get("category_id")}


async def get_cg_coin_categories(coin_id: str) -> list[str]:
    """`/coins/{id}` 的分类**名字**列表。读不到抛异常 —— 读不到 ≠ 没有分类。

    S-895 阶段 5:不再自己打一次 —— 走 `get_cg_coin_payload`(与开发者数据、
    社区数据共用同一份响应)。⚠ `categories` 是币的**基础字段**,不受
    community/developer 开关控制(2026-11-21 实测:三种 flag 形状都带它)
    ⇒ 不需要为了分类单独多打一次。
    ⚠ 响应里**没有** `categories` 键 ⇒ 抛异常(不是返回空列表):
    那是「没量到」,不是「这个币没有分类」。
    """
    raw = await get_cg_coin_payload(coin_id)
    cats = raw.get("categories")
    if cats is None:
        raise RuntimeError(f"CoinGecko /coins/{coin_id} 响应里没有 categories —— 读不到 ≠ 没有分类")
    return [c for c in cats if c]


async def get_cg_category_markets(category_id: str, per_page: int = 40) -> list[dict]:
    """CoinGecko Pro `/coins/markets?category=…` 按市值降序的前 `per_page` 个成员(T-039)。读不到抛异常。"""
    client = _get_cg_client()
    r = await client.get(f"{CG_PRO_BASE}/coins/markets", headers=_cg_headers(), timeout=30,
                         params={"vs_currency": "usd", "category": category_id,
                                 "order": "market_cap_desc", "per_page": per_page, "page": 1})
    if r.status_code != 200:
        raise RuntimeError(f"CoinGecko /coins/markets?category={category_id} HTTP {r.status_code}: {r.text[:160]}")
    return r.json() or []


async def get_cg_rwa_markets(issuer: str | None = None, per_page: int = 250, max_pages: int = 20) -> list[dict]:
    """CoinGecko Pro `/rwas/markets` —— 全部代币化 RWA(`asset_type` ∈ stock / etf / commodity),
    市场数据在 `tokenized_market_data` 里(S-266 实测,顶层没有 market_cap)。`issuer` 只取一家发行方。

    **按返回条数翻页到底,不按预设页数**(S-266):满页 = 还有;翻满 `max_pages` 仍满页就抛 —— 不静默截断。
    读不到抛异常(T-098)。
    """
    client = _get_cg_client()
    out: list[dict] = []
    for page in range(1, max_pages + 1):
        params = {"per_page": per_page, "page": page, "order": "market_cap_desc"}
        if issuer:
            params["issuer"] = issuer
        r = await client.get(f"{CG_PRO_BASE}/rwas/markets", headers=_cg_headers(), params=params, timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"CoinGecko /rwas/markets page {page} HTTP {r.status_code}: {r.text[:160]}")
        batch = r.json() or []
        if not isinstance(batch, list):
            raise RuntimeError(f"CoinGecko /rwas/markets 返回的不是列表:{type(batch).__name__}")
        out.extend(x for x in batch if isinstance(x, dict))
        if len(batch) < per_page:
            return out
    raise RuntimeError(f"/rwas/markets 翻到第 {max_pages} 页仍满页 —— 更可能是翻页坏了,不静默截断")


async def get_cg_rwa_issuers() -> list[dict]:
    """CoinGecko Pro `/rwas/issuers/list` → [{id, name}](只有 id 与名字,没有资产清单 —— S-266 实测)。读不到抛异常。"""
    client = _get_cg_client()
    r = await client.get(f"{CG_PRO_BASE}/rwas/issuers/list", headers=_cg_headers(), timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"CoinGecko /rwas/issuers/list HTTP {r.status_code}: {r.text[:160]}")
    j = r.json() or []
    return [x for x in j if isinstance(x, dict) and x.get("id")] if isinstance(j, list) else []


async def get_cg_market_chart_range(coin_id: str, from_ts: int, to_ts: int, interval: str = None, cache: bool = True) -> dict:
    """
    CoinGecko Pro /coins/{id}/market_chart/range — prices in a precise unix timestamp window.
    Superior to the `days` endpoint for regime fitness computation: returns ONLY the data
    for the requested window, no over-fetching.

    Args:
        coin_id:  CoinGecko coin ID (e.g. 'bitcoin')
        from_ts:  Unix timestamp (seconds) — window start
        to_ts:    Unix timestamp (seconds) — window end
        interval: Pro-only granularity override ("daily" / "hourly"). None = CoinGecko
                  auto (5m <1d, hourly 1–90d, daily >90d). Pass "daily" for deep
                  multi-year backfills to force daily points + bound payload.

    Returns: {prices: [[ts_ms, price]], volumes: [[ts_ms, vol]], granularity}
    TTL: 2h Redis (historical data doesn't change)

    `cache=False`(2026-11-30,`coin_mcap_deepen`):不读也不写两层缓存。进程内 `_cache` 是**不淘汰**的 dict ——
    几百个币 × 多年日线(每个 ~1–2 MB 的 Python 列表)一轮就能把容器内存吃满;一次性的深补本来也不会再读同一个窗口。
    """
    if not CG_API_KEY:
        return {"available": False, "reason": "no_pro_key"}

    key = f"cg_range_{coin_id}_{from_ts}_{to_ts}_{interval or 'auto'}"
    if cache:
        cached = _cache_get(key, ttl=7200)
        if cached:
            return cached
        r_cached = await _redis_get(key)
        if r_cached:
            return _cache_set(key, r_cached)

    client = _get_cg_client()
    try:
        _params = {"vs_currency": "usd", "from": from_ts, "to": to_ts}
        if interval:
            _params["interval"] = interval
        r = await client.get(
            f"{CG_PRO_BASE}/coins/{coin_id}/market_chart/range",
            headers=_cg_headers(),
            params=_params,
            timeout=30,
        )
        r.raise_for_status()
        raw = r.json()
        result = {
            "coin_id":     coin_id,
            "available":   True,
            "from_ts":     from_ts,
            "to_ts":       to_ts,
            "data_points": len(raw.get("prices", [])),
            "prices":      raw.get("prices", []),     # [[ts_ms, price], ...]
            "volumes":     raw.get("total_volumes", []),
            "market_caps": raw.get("market_caps", []),
            "source":      "coingecko_pro",
        }
        if not cache:
            return result
        await _redis_set(key, result, ttl=7200)
        return _cache_set(key, result)
    except Exception as e:
        return {"coin_id": coin_id, "available": False, "error": str(e)}


async def get_cg_coin_history(coin_id: str, date_str: str) -> dict:
    """
    CoinGecko /coins/{id}/history — snapshot price, market cap, volume at a specific date.
    date_str format: 'DD-MM-YYYY' (CoinGecko format)

    Returns: {price, market_cap, volume_24h, date_str, source}
    TTL: 24h (historical snapshots are immutable)

    Key use cases:
      - Regime fitness: exact price at CIS score timestamp
      - Backtest: reconstruct entry/exit prices for any historical date
    """
    key = f"cg_hist_{coin_id}_{date_str}"
    cached = _cache_get(key, ttl=86400)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    base = CG_PRO_BASE if CG_API_KEY else "https://api.coingecko.com/api/v3"
    client = _get_cg_client()
    try:
        r = await client.get(
            f"{base}/coins/{coin_id}/history",
            headers=_cg_headers(),
            params={"date": date_str, "localization": "false"},
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
        md = data.get("market_data", {})
        result = {
            "coin_id":    coin_id,
            "date_str":   date_str,
            "available":  True,
            "price":      md.get("current_price", {}).get("usd"),
            "market_cap": md.get("market_cap", {}).get("usd"),
            "volume_24h": md.get("total_volume", {}).get("usd"),
            "source":     "coingecko_pro" if CG_API_KEY else "coingecko_free",
        }
        await _redis_set(key, result, ttl=86400)
        return _cache_set(key, result)
    except Exception as e:
        return {"coin_id": coin_id, "date_str": date_str, "available": False, "error": str(e)}


async def get_cg_circulating_supply_chart(coin_id: str, days: int = 30) -> dict:
    """
    CoinGecko Pro /coins/{id}/circulating_supply_chart — supply trend over time.
    Pro-only endpoint. Free tier returns 404.

    Returns supply change data useful for F pillar scoring:
      - Deflationary supply (burns, buybacks) → F pillar boost
      - Rapid supply inflation → F pillar penalty
      - Supply_change_pct: (latest - earliest) / earliest * 100

    TTL: 4h Redis (supply doesn't change rapidly)
    """
    if not CG_API_KEY:
        return {"available": False, "reason": "pro_only"}

    days = min(max(days, 7), 365)
    key = f"cg_supply_{coin_id}_{days}d"
    cached = _cache_get(key, ttl=14400)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    client = _get_cg_client()
    try:
        r = await client.get(
            f"{CG_PRO_BASE}/coins/{coin_id}/circulating_supply_chart",
            headers=_cg_headers(),
            params={"days": str(days)},
            timeout=15,
        )
        r.raise_for_status()
        raw = r.json()
        # CG returns [[ts_ms, supply], ...]
        supply_series = raw.get("circulating_supply", [])
        if not supply_series or len(supply_series) < 2:
            return {"coin_id": coin_id, "available": False, "reason": "insufficient_data"}

        supplies = [float(s[1]) for s in supply_series]
        earliest = supplies[0]
        latest   = supplies[-1]
        change_pct = (latest - earliest) / earliest * 100 if earliest > 0 else 0

        result = {
            "coin_id":          coin_id,
            "available":        True,
            "days":             days,
            "supply_earliest":  earliest,
            "supply_latest":    latest,
            "supply_change_pct": round(change_pct, 4),  # negative = deflationary (bullish F)
            "data_points":      len(supply_series),
            "series":           supply_series[-30:],    # last 30 data points for charts
            "source":           "coingecko_pro",
        }
        await _redis_set(key, result, ttl=14400)
        return _cache_set(key, result)
    except Exception as e:
        return {"coin_id": coin_id, "available": False, "error": str(e)}


async def get_cg_coin_tickers(coin_id: str, depth: int = 10) -> dict:
    """
    CoinGecko /coins/{id}/tickers — exchange volume distribution.
    Used for O pillar liquidity concentration scoring:
      - High exchange concentration (top-3 > 80%) → liquidity risk flag
      - Low bid-ask spread → tighter markets → O pillar boost
      - Trust score per exchange: green/yellow/red

    Returns: {exchanges: [{name, volume_usd, trust_score, bid_ask_spread_pct}],
              hhi: Herfindahl–Hirschman Index of volume concentration,
              top3_share_pct: float}
    TTL: 10 min
    """
    key = f"cg_tickers_{coin_id}"
    cached = _cache_get(key, ttl=600)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    try:
        # S-895 阶段 5:与「集中度」共用一次取数(`get_cg_tickers_payload`)。
        # 本函数原来那层 600s 结果缓存**留着**(它是本函数的对外形状 +
        # 派生计算),但 raw 也缓存了 ⇒ 外部请求只发一次。
        tickers = await get_cg_tickers_payload(coin_id)

        # Aggregate by exchange
        exchange_vol: dict[str, float] = {}
        exchange_trust: dict[str, str] = {}
        exchange_spread: dict[str, float] = {}
        for t in tickers[:50]:
            mkt = t.get("market", {}).get("name", "Unknown")
            vol = float(t.get("converted_volume", {}).get("usd", 0) or 0)
            exchange_vol[mkt] = exchange_vol.get(mkt, 0) + vol
            exchange_trust[mkt] = t.get("trust_score", "")
            if t.get("bid_ask_spread_percentage"):
                exchange_spread[mkt] = float(t["bid_ask_spread_percentage"])

        total_vol = sum(exchange_vol.values()) or 1
        sorted_exchanges = sorted(exchange_vol.items(), key=lambda x: x[1], reverse=True)[:depth]

        # HHI — sum of squared market shares (0–10000); lower = more distributed
        hhi = sum((vol / total_vol * 100) ** 2 for _, vol in sorted_exchanges)
        top3_share = sum(v for _, v in sorted_exchanges[:3]) / total_vol * 100

        result = {
            "coin_id":       coin_id,
            "available":     True,
            "total_volume_usd": total_vol,
            "exchanges":     [
                {
                    "name":            ex,
                    "volume_usd":      vol,
                    "share_pct":       round(vol / total_vol * 100, 2),
                    "trust_score":     exchange_trust.get(ex, ""),
                    "bid_ask_spread":  exchange_spread.get(ex),
                }
                for ex, vol in sorted_exchanges
            ],
            "hhi":           round(hhi, 1),
            "top3_share_pct": round(top3_share, 2),
            "source":        "coingecko_pro" if CG_API_KEY else "coingecko_free",
        }
        await _redis_set(key, result, ttl=600)
        return _cache_set(key, result)
    except Exception as e:
        return {"coin_id": coin_id, "available": False, "error": str(e)}


async def get_economic_dashboard() -> dict:
    """
    Institutional-grade macro economic dashboard.
    Combines EODHD macro indicators across US/HK/CN in a single call.
    Used by: /api/v1/market/economic-indicators endpoint + MacroBrief pipeline.
    TTL: 4 hours Redis.
    """
    # v3: bumped after adding static scaffold fallback (invalidates old error cache)
    key = "economic_dashboard_v3"
    cached = _cache_get(key, ttl=14400)
    if cached:
        return cached
    r_cached = await _redis_get(key)
    if r_cached:
        return _cache_set(key, r_cached)

    # Try EODHD first, fall back to FRED (free) for USA
    # HK/CN only via EODHD — FRED is US-only
    usa_task = get_eodhd_macro_indicators("usa")
    hkg_task = get_eodhd_macro_indicators("hkg")
    chn_task = get_eodhd_macro_indicators("chn")
    usa, hkg, chn = await asyncio.gather(usa_task, hkg_task, chn_task, return_exceptions=True)

    def _safe(r):
        return r if isinstance(r, dict) else {"error": str(r)}

    us_data = _safe(usa)
    hk_data = _safe(hkg)
    cn_data = _safe(chn)

    # Fall back to FRED for US if EODHD failed
    if us_data.get("error") in ("EODHD_API_KEY not set", "EODHD_MACRO_UNAVAILABLE") or us_data.get("error", "").startswith("EODHD_"):
        fred_data = await _get_fred_macro_indicators("usa")
        if not fred_data.get("error"):
            us_data = fred_data

    # Fallback for HK when EODHD unavailable — World Bank + yfinance (^HSI proxy)
    if hk_data.get("error"):
        hk_fallback = await _get_worldbank_macro("hkg")
        if not hk_fallback.get("error"):
            hk_data = hk_fallback

    # Fallback for CN when EODHD unavailable — World Bank + yfinance (000001.SS proxy)
    if cn_data.get("error"):
        cn_fallback = await _get_worldbank_macro("chn")
        if not cn_fallback.get("error"):
            cn_data = cn_fallback

    # Also try World Bank for US if both EODHD and FRED failed
    if us_data.get("error"):
        us_wb = await _get_worldbank_macro("usa")
        if not us_wb.get("error"):
            us_data = us_wb

    # Last-resort static scaffold — known macro values (updated May 2026)
    # Reflects: Fed at 4.25% (one cut from Q1), PBOC easing cycle ongoing,
    # HK tracking Fed via HKMA peg. Ensures panel always renders.
    _STATIC_FALLBACK = {
        "usa": {"cpi_yoy": 2.4, "gdp_growth": 2.1, "interest_rate": 4.25, "unemployment": 4.2, "pmi": 50.2, "source": "static_may_2026", "derived_regime": "TIGHTENING"},
        "hkg": {"cpi_yoy": 2.0, "gdp_growth": 2.8, "interest_rate": 4.50, "unemployment": 3.0, "pmi": 51.2, "source": "static_may_2026", "derived_regime": "NEUTRAL"},
        "chn": {"cpi_yoy": 0.3, "gdp_growth": 4.9, "interest_rate": 3.10, "unemployment": 5.0, "pmi": 50.4, "source": "static_may_2026", "derived_regime": "EASING"},
    }
    if us_data.get("error"):
        us_data = {**_STATIC_FALLBACK["usa"], "stale": True}
    if hk_data.get("error"):
        hk_data = {**_STATIC_FALLBACK["hkg"], "stale": True}
    if cn_data.get("error"):
        cn_data = {**_STATIC_FALLBACK["chn"], "stale": True}

    # US regime from economic data (used as fallback when Mac Mini isn't pushing)
    us_regime = us_data.get("derived_regime", "UNKNOWN")
    us_inputs = us_data.get("regime_inputs", {})

    source = us_data.get("source", "unknown")

    result = {
        "available":    True,
        "us":           us_data,
        "hk":           hk_data,
        "cn":           cn_data,
        "us_regime":    us_regime,
        "regime_inputs": us_inputs,
        "source":       source,
        "timestamp":    datetime.now(timezone.utc).isoformat(),
    }
    await _redis_set(key, result, ttl=14400)
    return _cache_set(key, result)
