"""
Looloomi AI — FastAPI Backend v0.6.1
Modular router architecture. God-file main.py split complete.

Routers:
  src/api/routers/market.py       — /api/v1/market/*, /api/v1/defi/*, /api/v1/mmi/*, /api/v1/signals
  src/api/routers/cis.py          — /api/v1/cis/*, /api/v1/agent/cis, /ws/cis, /internal/cis-scores
  src/api/routers/intelligence.py — /api/v1/intelligence/*, /api/v1/vc/*
  src/api/routers/vault.py        — /api/v1/vault/*, /api/v1/portfolio/*
  src/api/routers/onchain.py      — /api/v1/onchain/*
  src/api/routers/macro.py        — /api/v1/macro/*, /internal/macro-brief
  src/api/routers/quant.py        — /api/v1/quant/*, /internal/quant-push
  src/api/routers/auth.py         — /api/v1/auth/*
  src/api/routers/leads.py        — /api/v1/leads/*
  src/api/routers/social.py       — /api/v1/social/*
  src/api/routers/share.py        — /api/v1/share/og-image
  src/api/routers/factory.py      — /api/v1/factory/*
  src/api/routers/agent.py        — /api/v1/agent/tasks (A2A Phase 2.3)
  src/api/routers/keys.py         — /api/v1/keys/* (API key issuance + verification)
  src/api/routers/webhooks.py     — /api/v1/webhooks/* (grade-change push subscriptions)
  src/api/routers/trading.py      — /api/v1/trading/* (paper trading + signal queue + data mining)
  src/api/routers/vector.py       — /api/v1/cis/similar, /api/v1/cis/cluster, /api/v1/cis/embeddings,
                                     /api/v1/market/funding-rates, /api/v1/market/trending-overlay
  src/api/routers/factors.py      — /api/v1/factors/*, factor registry + §F-SEL + performance tracking
  src/api/routers/strategy_vector.py — /api/v1/strategy/* (strategy vector DB; do not confuse
                                     with strategies.py multi-factor router)
"""
import os, sys, json

# 仓库根 → `import src.api...` 能找到包;`src/` → 路由里那种 `from data.market.data_layer import ...`
# 的双路径写法能落到 `src/data`。
# ⚠️ 顺序: **`src/` 必须排在仓库根前面**(11-16)。仓库根下有一个运行时产物目录 `data/`
# (cash_sleeve 的 csv),它是 namespace package —— 一旦 `import data` 先撞上它,`data` 就被
# 解析成 `<repo>/data`,后面 `from data.market.data_layer import ...` 永远找不到(而且
# namespace package 先到先得,之后再改 sys.path 也救不回来)。表现为:本地全量跑测试时
# market router 在收集阶段 import 失败,而单独跑那一份是绿的。
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 12-10(S-994):Railway 每个副本每秒最多收 500 行日志,多出来的直接丢(部署日志里的「Messages dropped: 81」)。
# 量过线上一段 10 秒的日志:绝大多数是 httpx 给**每一个出站请求**记的那行 INFO —— 挂载的 MCP 库把根 logger 配成 INFO + Rich,
# Rich 在非终端里按 80 列折行,一条带长 URL 的记录折成 4–11 行。上百条循环一齐开工时,这些把真正的报错挤掉了
# (12-09 23:07 那次 500 的调用栈就缺了一截)。两处都必须在任何会配置日志的 import 之前:
# ① httpx / httpcore 只留 WARNING 以上(子 logger 自己的级别不会被之后的 basicConfig 改掉);② 列宽给够,一条记录一行。
import logging as _logging_boot
os.environ.setdefault("COLUMNS", "220")
for _noisy_logger in ("httpx", "httpcore"):
    _logging_boot.getLogger(_noisy_logger).setLevel(_logging_boot.WARNING)

from fastapi import FastAPI, Request, Header, Response, HTTPException
from src.api.auth_internal import require_internal_token   # S-371 A-1:全仓库唯一的 token 校验
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from src.api.routers.write_probe import router as write_probe_router  # S-328
from src.api.routers.force_mark import router as force_mark_router   # 9 paper books
from src.api.routers.market import router as market_router
from src.api.routers.cis import router as cis_router
from src.api.routers.intelligence import router as intelligence_router
from src.api.routers.vault import router as vault_router
from src.api.routers.lane_read import router as lane_read_router
from src.api.routers.portfolio_builder import router as portfolio_builder_router  # S-543 / S-544
from src.api.routers.onchain import router as onchain_router
from src.api.routers.macro import router as macro_router
from src.api.routers.quant import router as quant_router
from src.api.routers.auth import router as auth_router
from src.api.routers.client_portal import router as client_portal_router   # 12-07 客户门户:邮箱验证码 + 按客户配置的看板
from src.api.routers.leads import router as leads_router
from src.api.routers.social import router as social_router
from src.api.routers.factory import router as factory_router
from src.api.routers.share import router as share_router
from src.api.routers.agent import router as agent_router
from src.api.routers.keys import router as keys_router
from src.api.routers.webhooks  import router as webhooks_router
from src.api.routers.analytics import router as analytics_router
from src.api.routers.trading import router as trading_router
from src.api.routers.vector import router as vector_router
from src.api.routers.research_intake import router as research_intake_router
from src.api.routers.mac_push import router as mac_push_router
from src.api.routers.factors import router as factors_router
from src.api.routers.discovery import router as discovery_router
from src.api.routers.strategies import router as strategies_router
from src.api.routers.signals import router as signals_router
from src.api.routers.portfolio_diagnosis import router as diagnosis_router
from src.api.routers.strategy_vector import router as strategy_vector_router
from src.api.routers.admin import router as admin_router
from src.api.routers.ohlcv import router as ohlcv_router
# Strategy intake — the write path that removes any need to share the DB key.
# Minimax-A asked for service_role to write beta-strategy records; this endpoint
# is strictly better than sharing it: the token is scoped and rotatable, AND
# StrategyRecord.validate() runs before the insert, so the discipline floor stops
# being a CI check the writer can route around.
from src.api.routers.strategy_intake import router as strategy_intake_router
from src.api.routers.mac_writes import router as mac_writes_router
from src.api.routers.executor import router as executor_router
from src.api.middleware.rate_limit import RateLimitMiddleware

# Legacy label, kept for /health and the staging banner. The AUTHORITY on
# whether this process may write is runtime_role.ROLE — see S-149. This line
# defaulting to "production" is what made any unset laptop a live writer.
from src.api.runtime_role import ROLE as APP_ROLE, banner as _role_banner
_ENV = os.environ.get("ENVIRONMENT", APP_ROLE)

app = FastAPI(title="Looloomi AI API", version="0.6.3")

from src.api.public_cache import PublicCacheMiddleware  # noqa: E402
app.add_middleware(PublicCacheMiddleware)             # 11-14(S-859):先加 = 最里层;接口声明的 public max-age 由源站自己兑现,过期先给旧的、后台换新
app.add_middleware(GZipMiddleware, minimum_size=500)  # ~60% payload reduction for agents
app.add_middleware(RateLimitMiddleware)               # sliding-window rate limiter (Upstash Redis)
_frontend_origins = os.environ.get(
    "FRONTEND_ORIGINS",
    "https://looloomi.ai,https://looloomi.com,http://localhost:5173,http://localhost:8000"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_frontend_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# Security + LLM discoverability headers — applied to every response
@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    # llms.txt discoverability — tells LLM crawlers where to find structured docs
    response.headers["Link"] = '</llms.txt>; rel="llms-txt"'
    response.headers["X-Llms-Txt"] = "/llms.txt"
    return response

app.include_router(market_router)
app.include_router(write_probe_router)   # S-328 instant write/dry-run verification
app.include_router(force_mark_router)     # 9 paper books force-mark (A-21 vault-tick shape)
app.include_router(cis_router)
app.include_router(intelligence_router)
app.include_router(vault_router)
app.include_router(lane_read_router)       # 11-13 研究数据只读入口:一人一把 token、每次读留痕(data_access_log)
app.include_router(portfolio_builder_router)   # S-543 策略拼组合 · S-544 容量
app.include_router(onchain_router)
app.include_router(macro_router)
app.include_router(quant_router)
app.include_router(auth_router)
app.include_router(client_portal_router)
app.include_router(leads_router)
app.include_router(social_router)
app.include_router(factory_router)
app.include_router(share_router)
app.include_router(agent_router)
app.include_router(keys_router)
app.include_router(webhooks_router)
app.include_router(analytics_router)
app.include_router(trading_router)
app.include_router(vector_router)
# S-164: the write path for lanes holding no service_role key. Registered here
# rather than under a prefix — /internal/* is flat by convention (cis-scores,
# macro-brief, quant-push) and the submitting lanes build URLs by hand.
app.include_router(research_intake_router)
# S-169: §NO-DIRECT-SUPABASE step 2 — the Mac lane's writes come through here
# instead of holding a service_role key. Both target tables were EMPTY when this
# was built: that path had never landed a row.
app.include_router(mac_push_router)
# ORDER IS LOAD-BEARING (2026-08-12, S-143). factors_router registers
# /api/v1/factors/{factor_id}, a single-segment parameter that matches
# /api/v1/factors/discovery — which lives in discovery_router. FastAPI
# matches in registration order, so including factors first made the whole
# discovery API unreachable, returning a plausible "Factor 'discovery' not
# found". CROSS-ROUTER shadowing is invisible when reading either file
# alone; only the assembled app shows it. Guarded by
# tests/test_no_route_is_shadowed.py.
app.include_router(discovery_router)
app.include_router(factors_router)
app.include_router(strategies_router)
app.include_router(signals_router)
app.include_router(diagnosis_router)
app.include_router(strategy_vector_router)
app.include_router(admin_router)
app.include_router(ohlcv_router)
app.include_router(strategy_intake_router)
# S-283:Mac 侧 4 个 daily writer 的代理写入 —— 这条 lane 欠了 18 天的债。
# 只立「不许直写 Supabase」的原则而不开口子,等于把对方逼回直写。
app.include_router(mac_writes_router)
# T-015:东京云主机执行器的计划 / 回报口子(EXECUTOR_TOKEN,不是 INTERNAL_TOKEN)+ 一键停。
app.include_router(executor_router)


# ── Hourly T2-only cis_scores snapshot (data-durability complement) ─────────
# The daily loop writes the full universe once/day — but the Mac Mini push
# has been T1-only since 2026-06-06, so T2 history has 1 datapoint/day. This
# hourly loop pulls the T2 subset from the same universe builder and writes
# additional snapshots, so T2 regains sub-day granularity without depending
# on Mac Mini. Cadence env-overridable: SNAPSHOT_HOURLY_INTERVAL_S.
_HOURLY_SNAPSHOT_S = int(os.environ.get("SNAPSHOT_HOURLY_INTERVAL_S", "3600"))


def _pillar_of(asset: dict, K: str):
    """Pillar value tolerant of every universe shape: nested pillars[K], flat lowercase a['k'],
    or a['pillar_k']. The T2 snapshot writer only read nested pillars[K] — so when the builder emits
    the FLAT shape it wrote NULL pillars every hour (latent since inception; exposed when the T1
    engine stalled 2026-07-19 and T2 became the only writer). This keeps pillars populated on the
    T2 fallback so v5 / risk-moments / edge_map survive a T1 outage."""
    p = asset.get("pillars") if isinstance(asset.get("pillars"), dict) else {}
    v = p.get(K)
    if v is None:
        # bare UPPERCASE — an already-extracted {F,M,O,S,A} dict. embedder._pillars_of
        # handled this and _pillar_of did not; the reverse was true for `pillar_k`.
        # Two resolvers, each incomplete, each believing itself the tolerant one.
        v = asset.get(K)
    if v is None:
        v = asset.get(K.lower())
    if v is None:
        v = asset.get(f"pillar_{K.lower()}")
    if v is None:
        v = asset.get(f"{K.lower()}_score")
    return v



#: 启动延迟的上限 (S-305)。**部署会重置每个循环的启动计时器**,
#: 而我们一小时部署好几次 —— 一个睡 3600 秒的循环在这种节奏下**永远不跑**。
#:
#: 2026-09-05 实测:41 个循环里 **20 个启动延迟 ≥ 600 秒**,
#: `_age_sweep_loop` 睡整整一小时。整晚四次「还没在当前构建下跑过」
#: 都是这个,而它看起来像「循环坏了」——**两个状态,一个表象**。
#:
#: 启动延迟本来只有两个目的:让应用先启动完、让循环别同时开火。
#:
#: **S-482(2026-10-05):上限 180 秒解决了第一个目的,却把第二个弄反了。** 实测 51 个循环里 **43 个在同一个
#: 30 秒窗口里开火**(部署后约 3 分钟)—— Supabase 的熔断在这一刻打开,风格表头、regime 指纹、L3、面板映射
#: 几乎每次部署后都报一轮「读不到 / 写入失败」,20 分钟后自己好。上限放到 900 秒,同值的再错开几秒:
#: 任一 30 秒窗口最多 9 个,最慢的 17 分钟内跑第一轮。
#:
#: **11-06:900 + 原值/30 那版又被循环数量追上了。** 117 个循环,原值最大 15000 → 第一轮在 23 分钟;
#: 而合并密集的日子一个构建只活 15–18 分钟(loop_attempt.build 实测 6 个构建)。
#: 原值 > 900 的 40 个循环 —— 期权面、稳定币发行方、状态图、政治强度、交易所储备……——
#: **一整个上午一次都没跑**,表上 0 行,看起来像「写入端坏了」。
#: 现在:原值 ≤ 300 的头部原样(S-482 校准过的次序与间隔);其余按原值**排名**均匀铺进
#: 330–780 秒 —— 次序不变、每个循环一个独立时间槽,最慢 13 分钟开火。
_BOOT_DELAY_CAP_S = 780
_BOOT_FLOOR_S = 300
_BOOT_SEQ = __import__("itertools").count()
_BOOT_WANTS = sorted(
    w for w in (int(x) for x in __import__("re").findall(r"_boot_delay\((\d+)\)", open(__file__, encoding="utf-8").read()))
    if w > _BOOT_FLOOR_S)
_BOOT_TAKEN: dict = {}


def _boot_slot(want_s: float, k: int, seq: int, wants: list = None) -> float:
    """纯函数:原值 `want_s` 的第 `k` 个调用者、全局第 `seq` 个调用 → 启动延迟秒数。"""
    import bisect
    w = float(want_s)
    if w <= _BOOT_FLOOR_S:
        return w + (seq % 7) * 4.0
    ws = _BOOT_WANTS if wants is None else wants
    lo, hi = bisect.bisect_left(ws, w), bisect.bisect_right(ws, w)
    i = min(lo + k, hi - 1) if hi > lo else lo
    i = max(0, min(i, len(ws) - 1))
    start = _BOOT_FLOOR_S + 30.0
    return start + i * (_BOOT_DELAY_CAP_S - start) / max(len(ws) - 1, 1)


def _boot_delay(want_s: float) -> float:
    """**保持原有的先后次序**,最慢不超过 `_BOOT_DELAY_CAP_S`。

    次序是有意义的(`_track_record_loop` 要排在 `_outcome_tracker_loop` 之后),
    所以不能一律改成同一个数。头部(≤ 300 秒)同值的错开 0–24 秒;其余每个循环一个时间槽。
    """
    k = _BOOT_TAKEN.get(float(want_s), 0)
    _BOOT_TAKEN[float(want_s)] = k + 1
    return _boot_slot(want_s, k, next(_BOOT_SEQ))


async def _hourly_t2_snapshot_loop():
    await _asyncio.sleep(_boot_delay(600))   # let caches warm; defer past daily loop's first run
    while True:
        try:
            from src.api.routers.cis import _build_cis_universe
            from src.api.store import supabase_insert_batch, _SB_TABLE as _SB_T
            from src.data.cis.cis_provider import canonical_regime_strict
            data = await _build_cis_universe(force_source=None)
            uni = (data or {}).get("universe", []) if isinstance(data, dict) else []
            regime = (data or {}).get("macro_regime") or (data or {}).get("regime")
            # T2-only — T1 already covered by Mac push + daily snapshot
            t2_rows = []
            for a in uni:
                tier = a.get("data_tier")
                tier_label = a.get("data_tier_label") or ("T1" if tier in (1, "1", "T1") else "T2")
                if tier_label != "T2":
                    continue
                sym = a.get("symbol") or a.get("asset_id")
                score = a.get("cis_score", a.get("score"))
                if not sym or score is None:
                    continue
                t2_rows.append({
                    "symbol":        sym,
                    "name":          a.get("name", ""),
                    "score":         score,
                    "raw_cis_score": a.get("raw_cis_score") or score,
                    "grade":         a.get("grade"),
                    "signal":        a.get("signal"),
                    "percentile":    a.get("percentile_rank"),
                    "pillar_f":      _pillar_of(a, "F"),
                    "pillar_m":      _pillar_of(a, "M"),
                    "pillar_o":      _pillar_of(a, "O"),
                    "pillar_s":      _pillar_of(a, "S"),
                    "pillar_a":      _pillar_of(a, "A"),
                    "asset_class":   a.get("asset_class", a.get("class", "")),
                    # S-123: strict. These rows ARE the series the ① book reads to
                    # size itself, so a fabricated NEUTRAL here returns as a sizing
                    # input two hops later — the loop closes.
                    "macro_regime":  canonical_regime_strict(regime),
                    "data_tier":     "T2",
                    "las":           a.get("las"),
                    "confidence":    a.get("confidence", 0.8),
                    "source":        "railway_t2_hourly",
                })
            # ── S-180: refuse to shadow a live T1 ────────────────────────────
            # `tier_label == "T2"` above is only as trustworthy as the tier
            # label, and on 2026-08-19 the label was wrong for the entire
            # universe at once (a failed Redis read read as "Mac has not
            # pushed"). These rows then landed six minutes after a T1 row for
            # the same symbol, carrying a different pillar set and a grade one
            # letter away — and cis_scores is the series the ratings history,
            # signal_outcomes and the forward record are all built on.
            #
            # So the writer checks the TABLE rather than trusting the payload.
            # Three-valued on purpose: None means Supabase could not be asked,
            # and not-knowing is not permission — we hold the write, because a
            # missing hour is recoverable and a corrupted hour is not.
            from src.api.store import supabase_fresh_t1_symbols
            fresh_t1 = await supabase_fresh_t1_symbols(max_age_minutes=90)
            shadowed = []
            if fresh_t1 is None:
                print("[SNAPSHOT] hourly T2 — HELD: could not read T1 occupancy; "
                      "declining to write rows that may shadow a live T1")
                t2_rows = []
            elif fresh_t1:
                kept = []
                for r in t2_rows:
                    if (r.get("symbol") or "").upper() in fresh_t1:
                        shadowed.append(r.get("symbol"))
                    else:
                        kept.append(r)
                t2_rows = kept

            if shadowed:
                print(f"[SNAPSHOT] hourly T2 — suppressed {len(shadowed)} rows that "
                      f"would have shadowed a fresh T1: {sorted(shadowed)[:12]}"
                      f"{' …' if len(shadowed) > 12 else ''}")
                # A large suppression is not routine housekeeping — it means the
                # builder believed the universe was T2 while the table says it is
                # T1, i.e. the S-180 misclassification is live again.
                if len(shadowed) >= 10:
                    print(f"[SNAPSHOT] ⚠️  {len(shadowed)} suppressions in one run — "
                          f"the tier resolver is misclassifying wholesale, not "
                          f"per-symbol. Check redis_status in /api/v1/cis/universe.")

            if t2_rows:
                ok = await supabase_insert_batch(t2_rows)
                print(f"[SNAPSHOT] hourly T2 — ok={ok} rows={len(t2_rows)}"
                      f" (suppressed={len(shadowed)})")
            else:
                print(f"[SNAPSHOT] hourly T2 — nothing to write "
                      f"(suppressed={len(shadowed)})")
            await _iteration_ok("_hourly_t2_snapshot_loop")   # S-564 / T-061
        except Exception as _e:
            print(f"[SNAPSHOT] ⚠️  hourly T2 run failed: {_e}")
            await _iteration_error("_hourly_t2_snapshot_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(_HOURLY_SNAPSHOT_S)


@app.on_event("startup")
async def _start_hourly_t2_snapshot():
    if os.environ.get("DISABLE_HOURLY_SNAPSHOT", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_hourly_t2_snapshot_loop())
        print(f"[SNAPSHOT] ✅ hourly T2 snapshot loop scheduled (every {_HOURLY_SNAPSHOT_S}s)")


# ── Daily cis_regime_fitness compute (Simons feedback) ──────────────────────
# Runs the existing scripts/compute_regime_fitness.py logic inline — reads
# Supabase cis_scores, computes Pearson r(pillar, 7d_return) per regime,
# writes to cis_regime_fitness. Independent of Mac Mini cron.
async def _regime_fitness_loop():
    await _asyncio.sleep(_boot_delay(900))   # let the daily snapshot land first
    while True:
        try:
            from src.api.routers.admin import trigger_regime_fitness
            # Simulate an internal call (skip auth — already in process)
            res = await trigger_regime_fitness(
                x_internal_token=os.environ.get("INTERNAL_TOKEN", "loop"),
                window_days=90,
                dry_run=False,
            )
            print(f"[REGIME_FITNESS] daily — ok={res.get('ok')} rows={res.get('rows')}")
            # 10-30:S-202 把函数的 ok=True/rows=0 改成了 degraded,但这里照旧记 ok —— 同一个谎搬了个家。
            # 实测:cis_regime_fitness 0 行、IC 乘数从未通电;90 天窗口里独立交易日 18 < 20。记真话,并把原因带进 loop_attempt。
            await _iteration_result("_regime_fitness_loop", res)   # S-564 / T-061;degraded ⇒ refused + 原因
        except Exception as _e:
            print(f"[REGIME_FITNESS] ⚠️  daily run failed: {_e}")
            await _iteration_error("_regime_fitness_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(24 * 3600)


@app.on_event("startup")
async def _start_regime_fitness():
    if os.environ.get("DISABLE_REGIME_FITNESS", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_regime_fitness_loop())
        print("[REGIME_FITNESS] ✅ daily compute loop scheduled")


# ── Daily OHLCV collector (Railway safety net) ──────────────────────────────
# Pulls daily candles for all 84 CIS universe assets from CoinGecko Pro
# market_chart (geo-safe from Railway) and yfinance for TradFi. Mirrors the
# role of the Mac Mini /Volumes/.../ohlcv/ parquet library but persists to
# Supabase ohlcv_daily. Idempotent on (symbol, trade_date, source).
async def _ohlcv_collector_loop():
    await _asyncio.sleep(_boot_delay(1800))   # defer past other daily loops
    while True:
        try:
            from src.api.routers.ohlcv import collect_ohlcv
            res = await collect_ohlcv(symbols=None, days=365)
            _rw = res.get("rows_written") or 0
            _ok = res.get("symbols_ok") or 0
            # rows=0 is a SILENT stall (both sources failing) — the exact failure that hid 06-18→07-23.
            # Make it LOUD so it surfaces in logs + can be alerted, instead of looking like a normal run.
            _warn = "  ⚠️⚠️ WROTE 0 ROWS — price feed DEGRADED (EODHD+yfinance+CG all empty?)" if _rw == 0 else ""
            print(f"[OHLCV] daily — rows={_rw} syms={_ok}/{res.get('symbols_total')} "
                  f"elapsed={res.get('elapsed_s')}s{_warn}")
            await _iteration_ok("_ohlcv_collector_loop")   # S-564 / T-061
        except Exception as _e:
            print(f"[OHLCV] ⚠️  daily run failed: {_e}")
            await _iteration_error("_ohlcv_collector_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(24 * 3600)


@app.on_event("startup")
async def _start_ohlcv_collector():
    if os.environ.get("DISABLE_OHLCV", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_ohlcv_collector_loop())
        print("[OHLCV] ✅ daily collector loop scheduled")


async def _forward_record_loop():
    """Winds the forward-record clocks and pages when a book stops (S-175).

    WHY THIS EXISTS. `refresh_depth_divergence()` shipped 2026-08-18 with ZERO
    callers — its only two mentions in the repo were a test docstring and a
    preflight comment, both describing it, neither running it. And the ① book
    went 5 days without a mark in August while `/internal/beta-core-clock`
    reported that accurately to nobody, because a status endpoint only speaks
    when asked.

    Deferred 40 min past boot so it lands after the OHLCV collector: computing
    depth_z against a panel that is mid-refresh would write a thin day and then
    look like a quiet market.
    """
    await _asyncio.sleep(_boot_delay(2400))
    while True:
        try:
            from src.data.signals.forward_record_keeper import run_once
            r = await run_once()
            flag = "" if r["ok"] else "  ⚠️"
            print(f"[FWD] depth={r['depth_divergence']['written']}w/"
                  f"{r['depth_divergence']['resolved']}r · "
                  f"books={[b['status'] for b in r['books']]}{flag}")
            # ⚠️ **这个循环没有心跳,而它的 docstring 写着「Loud: the whole
            # point of this loop is that silence was the bug」** (S-311)。
            # 一个因为「沉默就是那个 bug」而建的循环,把自己的失败只报给了
            # stdout —— 于是 `depth_divergence_log` 停 16 天,告警是 Telegram
            # 发的,而 loop 面板上它根本不存在。
            #
            # `ok` 由 `run_once` 自己算(stalled / unknown / problems 三者皆空),
            # 不是写死的。写了 0 行但没问题 = 今天没有新的背离,是合法的,
            # 所以判 refused 而不是 failing —— 连续多轮 0 行由事件时钟去判。
            # S-315:**Learn 的判决进心跳的 detail** —— 一条只在被请求时
            # 计算的曲线不是闭环,而心跳是唯一一个不用人问就说话的地方。
            _rec = r.get("forward_record") or {}
            _pit = r.get("pit_lag") or {}
            print(f"[FWD] record={_rec.get('verdict')} · pit={_pit.get('verdict')}"
                  f"(lag={_pit.get('lag_days')}d) · {_rec.get('reason', '')[:90]}")
            _w = int((r.get("depth_divergence") or {}).get("written") or 0)
            _ok = bool(r.get("ok"))
            await _beat("_forward_record_loop", ok=_ok and _w > 0,
                        refused=_ok and _w == 0,
                        detail={"forward_record": {
                            k: _rec.get(k) for k in
                            ("verdict", "n_days", "n_gaps", "tracking_diff",
                             "days_to_threshold", "inception")},
                            # S-319:S-207 的第二个 blocker。滞后不是一次性修好的
                            # 属性,是循环还在按时跑的副产品 —— 停了就回来。
                            "pit_lag": {k: _pit.get(k) for k in
                                        ("verdict", "lag_days", "newest_bar")}},
                        error=None if _ok else
                        f"stalled={[b['book'] for b in r['books'] if b['status']=='stalled']} "
                        f"problems={str((r.get('depth_divergence') or {}).get('problems'))[:90]}")
            # A-408-4: per-iteration record (success / refused / error path).
            # `r` shape from forward_record_keeper.run_once: {ok, books[],
            # depth_divergence{written, refused, problems}, forward_record{},
            # pit_lag{}}. ok=True+w=0 ⇒ refused (合法 empty day), ok=False ⇒ error.
            await _record_loop_attempt(
                "_forward_record_loop",
                "ok" if _ok and _w > 0
                else "refused" if _ok
                else "error",
                reason=None if _ok else
                f"stalled={[b['book'] for b in r['books'] if b['status']=='stalled']} "
                f"problems={str((r.get('depth_divergence') or {}).get('problems'))[:200]}",
                detail={"ok":                 _ok,
                        "depth_written":      _w,
                        "written_day":        (r.get("depth_divergence") or {}).get("written_day"),
                        "recomputed_days":    (r.get("depth_divergence") or {}).get("recomputed_days"),
                        "forward_verdict":    _rec.get("verdict"),
                        "pit_verdict":        _pit.get("verdict"),
                        "pit_lag_days":       _pit.get("lag_days"),
                        "n_books":            len(r.get("books") or [])},
                writer="src.api.main._forward_record_loop")
        except Exception as _e:
            # Loud: the whole point of this loop is that silence was the bug.
            print(f"[FWD] ⚠️  forward-record pass FAILED: {_e}")
            await _beat("_forward_record_loop", ok=False, error=str(_e)[:200])
            # A-408-4: per-iteration record (exception path).
            await _record_loop_attempt(
                "_forward_record_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._forward_record_loop")
            _stalled = True
        else:
            _stalled = any(b.get("status") == "stalled" for b in (r.get("books") or []))
        # 10-29 实测:这一轮原来是「上次部署后 24 小时」,于是 00:52:00 跑在面板写 10-28 的
        # 00:51:53–00:55:54 中间 —— SQL 自动选日落回 10-27,10-28 没写,而下一轮(24h 后)
        # 会直接写 10-29,**10-28 永久成缺口**,前向记录被判 gapped。面板(`_cg_panel_loop`)
        # 每 6 小时一轮,所以固定在 06:30 UTC(收盘后一定已写完);没推进就每小时重试,
        # 告警本身有 24h 冷却,不会刷屏。
        if _stalled:
            await _asyncio.sleep(3600)
        else:
            await _sleep_until_utc(6, 30)


@app.on_event("startup")
async def _start_forward_record_loop():
    _asyncio.create_task(_forward_record_loop())
    print("[FWD] ✅ forward-record keeper scheduled (writes the log, pages on a stalled book)")


async def _hl_book_loop():
    """HL 4 币组合每日「只算不发」(S-413)。每小时看一眼,新日线收盘就补一行。

    幂等:昨天那根已记录 ⇒ ok + skipped(没活干;12-08 前记成 refused,与「数据没就绪」混在一起)。决策日 Jev 失败 ⇒ ok=False 带原因,
    下一轮重试。写入走 `supabase_upsert_table`(service role),表 `hl_book_daily`。

    A-408-2b (2026-10-02): wired `_record_loop_attempt` — refused sequence
    now carries the upstream reason (`recorded_at < close_ts` or `panel bar
    missing for [ETH, SOL]`), so a sustained REFUSED sequence stops being
    a single-line summary and starts being a per-iteration audit row.
    """
    await _asyncio.sleep(_boot_delay(300))
    while True:
        try:
            from src.data.signals.hl_book_daily import run_once as _hl_run
            r = await _hl_run()
            print(f"[HL-BOOK] written={r.get('written')} · {str(r.get('reason'))[:120]}")
            _ok_h = bool(r.get("ok")) and not r.get("refused")
            await _beat("_hl_book_loop", ok=_ok_h,
                        refused=bool(r.get("refused")),
                        detail={"written": r.get("written"), "nav": r.get("nav")},
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            # A-408-2b: per-iteration record (success / refused path).
            # `r` shape from hl_book_daily.run_once: {ok, refused, written,
            # reason, nav}. Persist verbatim so an audit can see WHY each
            # refusal fired — especially "未就绪:...ETH/SOL...".
            await _record_loop_attempt(
                "_hl_book_loop",
                "ok" if r.get("ok") and not r.get("refused")
                else "refused" if r.get("refused")
                else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail={"written": r.get("written"),
                        "nav":     r.get("nav"),
                        "ok":      r.get("ok"),
                        "refused": r.get("refused")},
                writer="src.api.main._hl_book_loop")
        except Exception as _e:
            print(f"[HL-BOOK] ⚠️  pass FAILED: {_e}")
            await _beat("_hl_book_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            # A-408-2b: per-iteration record (exception path).
            await _record_loop_attempt(
                "_hl_book_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._hl_book_loop")
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_hl_book_loop():
    _asyncio.create_task(_hl_book_loop())
    print("[HL-BOOK] ✅ daily compute-only record scheduled (hl_book_daily, 5 arms)")


async def _deep_panel_loop():
    """Keeps the 262-symbol research panel current (S-179).

    That panel is what every historical study runs on and it had NO daily
    collector — `collect_ohlcv` covers the 58-symbol CIS universe and always
    did. Measured 2026-08-19 it was 11 days stale, which silently blocked the
    depth-divergence forward record and any embedding rebuild.

    Binance, not CoinGecko, because nine years of this panel are Binance bars and
    bar convention is a property of the SOURCE (S-106/S-107: >1% open gaps run
    31.3% on Crypto vs 83.5% on DeFi). Splicing a second convention on from
    2026-08-08 would put a discontinuity in the middle of every study that
    crosses the join.

    Runs 20 min after the CIS collector so the two are not competing, and its
    result is LOGGED WITH THE FRACTION — a run that reaches 40 of 262 must not
    read like a normal day.
    """
    from src.data.market.source_policy import SourcePolicyError
    await _asyncio.sleep(_boot_delay(3000))
    while True:
        try:
            from src.data.market.deep_panel_collector import collect_deep_panel
            r = await collect_deep_panel()
            flag = "" if r.get("ok") else "  ⚠️ " + r.get("diagnosis", "")
            print(f"[DEEP] {r.get('symbols_ok')}/{r.get('symbols_total')} symbols · "
                  f"{r.get('rows_upserted')} rows · {r.get('elapsed_s')}s{flag}")
            # 10-20:前沿之后再补**内部**缺口(08-09 → 09-06 的洞前沿自愈看不见);日更没成功就不补
            _heal = None
            if r.get("ok"):
                from src.data.market.deep_panel_collector import heal_interior_holes
                _heal = await heal_interior_holes()
                print(f"[DEEP] interior holes: {_heal}")
            await _beat("_deep_panel_loop", ok=bool(r.get("ok")),
                        refused=bool(r.get("refused")),
                        error=r.get("diagnosis") or r.get("error"))
            # A-408-4: per-iteration record (success / refused path).
            # `r` shape from collect_deep_panel: {ok, refused, symbols_ok,
            # symbols_total, rows_upserted, elapsed_s, diagnosis, error}.
            # ok=True ⇒ "ok", refused=True ⇒ "refused" (legit empty day).
            await _record_loop_attempt(
                "_deep_panel_loop",
                "ok" if r.get("ok") else "refused" if r.get("refused") else "error",
                reason=str(r.get("diagnosis") or r.get("error") or "")[:400] or None,
                detail={"symbols_ok":     r.get("symbols_ok"),
                        "symbols_total":  r.get("symbols_total"),
                        "rows_upserted":  r.get("rows_upserted"),
                        "elapsed_s":      r.get("elapsed_s"),
                        "ok":             r.get("ok"),
                        "refused":        r.get("refused"),
                        "heal":           _heal},
                writer="src.api.main._deep_panel_loop")
        except SourcePolicyError as _e:
            # S-323i/l:**这不是故障,是策略拒绝。**
            # `collect_deep_panel` 对 262 个标的扇出 Binance 免费镜像,
            # 违反 `source_policy`(面板属于 market_data → 付费源)。
            # 把它记成 `failing`,等于把「我们决定不这么做」显示成
            # 「有东西坏了」—— 而这两者的处理方式完全相反:
            # 前者不用修,后者要查。**S-294 我在别处犯过同一个错。**
            #
            # 真正的修法是 OPEN RISK #0a(CG Pro 的 symbol→coin_id 映射),
            # 不是让这个循环重新跑起来。
            print(f"[DEEP] ⛔ refused by source policy: {_e}")
            await _beat("_deep_panel_loop", ok=False, refused=True, error=str(_e))
            # A-408-4: per-iteration record (source-policy refusal — design intent).
            await _record_loop_attempt(
                "_deep_panel_loop", "refused",
                reason=f"SourcePolicyError: {str(_e)[:300]}",
                detail={"source_policy_refused": True},
                writer="src.api.main._deep_panel_loop")
        except Exception as _e:
            print(f"[DEEP] ⚠️  deep-panel collection FAILED: {_e}")
            await _beat("_deep_panel_loop", ok=False, error=str(_e))
            # A-408-4: per-iteration record (exception path).
            await _record_loop_attempt(
                "_deep_panel_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._deep_panel_loop")
        # S-644:定点,不是「上一轮 + 24 小时」—— 后者随每次部署漂移,22:59 那一轮写出过半根日线。
        # 00:10 UTC:前一天刚收盘,一轮(约 1 分钟)跑完后 R-v2 / ① 读到的是整根。
        await _sleep_until_utc(0, 10)


@app.on_event("startup")
async def _start_deep_panel_loop():
    if os.environ.get("DISABLE_DEEP_PANEL", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_deep_panel_loop())
        print("[DEEP] ✅ deep-panel daily collector scheduled (262 symbols, Binance, capped concurrency)")


async def _hyperliquid_loop():
    """场馆事实:资金费 / mark / oracle / 未平仓 —— **一次请求** (S-192 → S-296).

    Jazz, 2026-09-05:**「我们实时数据和前端应该优先走 coingecko 的付费 api,
    是接入交易生产的才读 hyperliquid。」**

    这条改掉了本循环的职责。原来它每 6 小时对 233 个永续各打一次
    `candleSnapshot` 取日线 —— 那是 market_data 用途走了 execution 源。
    S-205 的数量守卫从 **2026-08-23** 起一直正确地拦着它,于是:

        hyperliquid  177 个标的,最新 2026-08-23  ← 被拦了两周
        coingecko*    25 个标的,最新 2026-09-04  ← 活着,但只有 25 个

    **守卫只拦不导,违规就变成了缺口。** 而替代路径 `venue_snapshot()`
    早在 S-205 就写好了,`metaAndAssetCtxs` 一次请求覆盖全部永续 ——
    全仓调用点为零。自己买的卡,自己没插线。

    现在这个循环取的是 **CoinGecko 给不了的东西**:funding 决定永续 sleeve
    能不能成立(① 面板等权年化 +23.07%,毛 1.15 每年漏 ~26.5%),
    oracle-vs-mark 是基差,OI 是拥挤度。这些是场馆事实。

    面板日线不在这里 —— 走 CG Pro(付费,fan-out 是买来的权利)。
    成交标记的蜡烛也不在这里:那要一份**显式的成交名单**,而 ① 还是纸面,
    今天那份名单是空的(见 `source_policy.PURPOSE_SCOPE`)。

    每 6 小时一轮:funding 是 1 小时结算的,日频会错过 carry 的形状。
    """
    await _asyncio.sleep(_boot_delay(2400))
    while True:
        try:
            # ── S-323p:**给挂牌缓存预热,否则 S-323o 的持久副本永远是空的** ──
            # S-323o 让场馆挂牌落 Redis,好让 ① 在 00:05 遇到场馆抖动时还能打标。
            # 但实测调用方只有两个:`beta_core_paper`(就是那次打标本身)和
            # `panel_read`。**于是在一个刚部署的进程里,第一次「读」发生在
            # 任何一次「写」之前 —— 持久副本恰恰在它被设计来救的那个场景里是空的。**
            #
            # 我修了读路径,没修那条必须先发生的写路径。**这和这一周反复出现的
            # 形状是同一个:补丁打在出事的那个调用点上,而不是打在让它成立的那条链上。**
            #
            # 这个循环每 6 小时跑一次、本来就在跟 HL 说话,是天然的预热点:
            # 任何一次部署之后 ~3 分钟(`_boot_delay` 封顶 180s)副本就存在了,
            # 远早于下一个 00:05。
            try:
                from src.data.market.price_route import venue_symbols_detailed
                _vs, _vmeta = await venue_symbols_detailed(force=True)
                print(f"[HL] venue listing warmed: {len(_vs)} symbols "
                      f"(source={_vmeta.get('source')})")
            except Exception as _we:                          # noqa: BLE001
                # 预热失败不该拖垮资金费采集 —— 它自己有兜底与拒绝路径。
                print(f"[HL] ⚠️  venue listing warm failed: {_we}")

            from src.data.market.hyperliquid_collector import collect_venue_marks
            r = await collect_venue_marks()
            flag = "" if r.get("ok") else "  ⚠️ " + str(r.get("diagnosis", r.get("error", "")))
            print(f"[HL] {r.get('n_perps')} perps · {r.get('rows_written')} funding rows · "
                  f"@{r.get('funding_time')} · {r.get('elapsed_s')}s{flag}")
            # ⚠️ 这里**不接 `refused=`**。本循环没有覆盖率地板,它的失败只有
            # 两种:场馆不可达,或写库失败 —— 两种都是故障。S-294 那次我把
            # `refused` 接了上来,而它当时的失败是 `SourcePolicyError`:
            # **「按规矩拒绝写」和「这个任务的源选错了」是两个状态**,
            # 后者记成正常拒绝,就等于把设计错误伪装成健康。
            # ⚠️ S-324:**采集器把原因写在 `reason`,心跳读的是 `diagnosis`/`error`。**
            # 成功路径的 return 里只有 `reason`,所以当 Supabase 写失败
            # (`written != len(rows)` → ok=False)时,
            # `str(r.get("diagnosis", r.get("error", "")))` 求值成 **空字符串** ——
            # 面板上于是出现一个**没有任何原因的 failing**。
            #
            # 2026-09-09 实测就是这一条:HL 侧完全正常(一次 metaAndAssetCtxs、
            # 200、0.4s、234 个永续),**失败的是写库**,而 Supabase 当时 503。
            # 生产者与消费者对同一件事用了两个名字,信息就在最需要它的那条路上被丢掉。
            # 与 S-242(接收端漏写顶层 `macro_regime`)同形。
            _why = (r.get("diagnosis") or r.get("error") or r.get("reason") or "")
            _ok = bool(r.get("ok"))
            await _beat("_hyperliquid_loop", ok=_ok,
                        error=None if _ok else str(_why))
            # A-408-4: per-iteration record (success / error path).
            # `r` shape from collect_venue_marks: {ok, n_perps,
            # rows_written, funding_time, elapsed_s, diagnosis, error,
            # reason}. Per inline S-294: NO refused path — failure is
            # always a fault (venue unreachable OR write failed), never
            # "按规矩拒绝". Preserve `diagnosis`/`error`/`reason` verbatim
            # so the audit table shows the actual write-failure message
            # (S-324: producer used reason, consumer read diagnosis/error).
            await _record_loop_attempt(
                "_hyperliquid_loop",
                "ok" if _ok else "error",
                reason=str(_why)[:400] or None,
                detail={"ok":             _ok,
                        "n_perps":        r.get("n_perps"),
                        "rows_written":   r.get("rows_written"),
                        "funding_time":   str(r.get("funding_time") or ""),
                        "elapsed_s":      r.get("elapsed_s"),
                        "venue_warmed":   True},
                writer="src.api.main._hyperliquid_loop")
        except Exception as _e:
            print(f"[HL] ⚠️  venue marks FAILED: {_e}")
            await _beat("_hyperliquid_loop", ok=False, error=str(_e))
            # A-408-4: per-iteration record (exception path).
            await _record_loop_attempt(
                "_hyperliquid_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._hyperliquid_loop")
        await _asyncio.sleep(6 * 3600)


async def _t2_precompute_loop():
    """Compute the T2 universe OFF the request path and cache it (S-200).

    WHY. Measured 2026-08-23 in production: `railway_t2_ms = 110,390` against a
    12,000 ms budget, with every timed branch summing to 19,250 — so 91 seconds
    had no owner and the build was cancelled every single time. Only a COMPLETED
    build writes the response cache, so a build that always overruns means the
    cache can never fill; the next request rebuilds from zero and is cancelled
    again. That is a deadlock, not slowness, and it had `/cis/universe` serving
    43 T1-only assets with `macro_regime=None` while `/internal/loop-health`
    read `broken`.

    T1 stopped being computed on the request path months ago — the Mac builds it
    and pushes to Redis. This gives T2 the same shape. A fan-out to ten external
    providers does not belong behind a web request at ANY budget; the budget was
    only ever concealing that it was there.

    The loop gets a real budget because nobody is waiting on it. If it overruns
    even this, the failure is loud and the previous value keeps serving — which
    is the opposite of today, where overrunning silently produced a broken page.
    """
    import time as _time          # module-level alias lands later in this file;
                                  # importing locally removes the ordering
                                  # dependency rather than relying on it
    await _asyncio.sleep(_boot_delay(90))          # let the app finish booting
    _interval = int(os.environ.get("CIS_T2_PRECOMPUTE_S", "600"))
    _budget = float(os.environ.get("CIS_T2_PRECOMPUTE_BUDGET_S", "240"))
    while True:
        try:
            from src.data.cis.cis_provider import calculate_cis_universe
            from src.api.store import redis_set_key
            _t0 = _time.time()
            result = await _asyncio.wait_for(calculate_cis_universe(), timeout=_budget)
            uni = (result or {}).get("universe") or []
            took = _time.time() - _t0
            if uni:
                await redis_set_key("cis:t2_universe", {
                    "universe": uni,
                    "computed_at": _time.time(),
                    "took_s": round(took, 1),
                    "branch_timing": result.get("_branch_timing") or {},
                }, ttl=7200)
                print(f"[T2] precomputed {len(uni)} assets in {took:.1f}s")
            else:
                # Empty is NOT a quiet day — it is a failed build. Do not
                # overwrite the last good copy with it (S-190).
                print(f"[T2] ⚠️  build returned 0 assets in {took:.1f}s — "
                      f"keeping the previous cached universe")
            await _iteration_ok("_t2_precompute_loop")   # S-564 / T-061
        except _asyncio.TimeoutError:
            print(f"[T2] ⚠️  precompute exceeded {_budget}s — previous value "
                  f"still serving. Check t2_branches in /health.")
            await _iteration_error("_t2_precompute_loop", TimeoutError("T2 build timed out"))   # S-564 / T-061
        except Exception as _e:
            print(f"[T2] ⚠️  precompute failed: {_e}")
            await _iteration_error("_t2_precompute_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(_interval)


async def _forward_return_backfill_loop():
    """Fill realized_return_7d as trades age past the horizon (S-203).

    This column being empty is what disabled the entire IC-weighting mechanism:
    234 of 234 rows NULL → compute_fitness returns [] → cis_regime_fitness stays
    at 0 rows → the IC multiplier cannot load → CIS scores on NEUTRAL weights.
    Four months, and the daily log said `ok=True rows=0` throughout.

    Hourly rather than daily on purpose. The gate that matters downstream is
    INDEPENDENT DAYS (MIN_INDEPENDENT_DAYS = 20 in compute_regime_fitness), and
    each calendar day contributes at most one regardless of how often this runs
    — so the cadence buys recovery from a missed run, not extra sample. Six days
    are measurable today; the mechanism energises at twenty.
    """
    import time as _time
    await _asyncio.sleep(_boot_delay(1200))
    while True:
        try:
            from src.data.signals.forward_return_backfill import (
                backfill_forward_returns, coverage_report)
            r = await backfill_forward_returns()
            cov = await coverage_report()
            if r.get("ok"):
                print(f"[FWD] filled {r.get('filled')} rows · coverage "
                      f"{cov.get('coverage_pct')}% · independent_days="
                      f"{cov.get('independent_days')} (IC gate needs 20)")
            else:
                print(f"[FWD] ⚠️  {r.get('reason')}")
            await _iteration_result("_forward_return_backfill_loop", r)   # S-564 / T-061;10-30 记真话
        except Exception as _e:
            print(f"[FWD] ⚠️  backfill failed: {_e}")
            await _iteration_error("_forward_return_backfill_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_forward_return_backfill():
    if os.environ.get("DISABLE_FWD_BACKFILL", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_forward_return_backfill_loop())
        print("[FWD] ✅ forward-return backfill scheduled (IC weights energise at 20 days)")


# ── S-220: the asset_embeddings writer that never existed ────────────────────
# Measured 2026-08-24: 72 rows, last written 2026-07-24 — 31 days. Not a
# failure: there was NO scheduled writer. Embeddings were a side effect of the
# CIS cycle inside a broad except that degrades to a log line (S-144), and
# /internal/asset-vectors/rebuild is a manual trigger. The substrate MEMORY.md
# calls 「几何基底」 was a snapshot of one day in July, and every consumer kept
# reading rows — just old ones — so nothing errored.
async def _embedding_rebuild_loop():
    await _asyncio.sleep(_boot_delay(900))          # let the CIS universe warm first
    while True:
        try:
            from src.data.vector.embedding_loop import (
                rebuild_once, INTERVAL_S, BUDGET_S)
            res = await _asyncio.wait_for(rebuild_once(), timeout=BUDGET_S)
            if res.ok:
                print(f"[VEC] rebuilt {res.written} embeddings · v{res.schema_version} "
                      f"· {res.dims}d · {res.elapsed_s}s · failed={len(res.failed_assets)}")
            else:
                # Printed as a REFUSAL, not an error: below the floor the loop is
                # working correctly by declining to overwrite a complete history
                # with a partial one. /internal/vdb-health is the observer that
                # says whether the table is actually advancing (S-188 — the alarm
                # does not live inside the thing that breaks).
                print(f"[VEC] ⚠️  no write: {res.reason}")
            await _iteration_ok("_embedding_rebuild_loop")   # S-564 / T-061
        except _asyncio.TimeoutError:
            print("[VEC] ⚠️  rebuild exceeded its budget — reporting, not hanging")
        except Exception as _e:
            print(f"[VEC] ⚠️  rebuild failed: {_e}")
            await _iteration_error("_embedding_rebuild_loop", _e)   # S-564 / T-061
        try:
            from src.data.vector.embedding_loop import INTERVAL_S as _iv
        except Exception:
            _iv = 24 * 3600
        await _asyncio.sleep(_iv)


@app.on_event("startup")
async def _start_embedding_rebuild():
    if os.environ.get("DISABLE_EMBEDDING_REBUILD", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_embedding_rebuild_loop())
        print("[VEC] ✅ embedding rebuild scheduled (the writer asset_embeddings never had)")


@app.on_event("startup")
async def _start_t2_precompute():
    if os.environ.get("DISABLE_T2_PRECOMPUTE", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_t2_precompute_loop())
        print("[T2] ✅ universe precompute scheduled (off the request path)")


@app.on_event("startup")
async def _start_hyperliquid_loop():
    if os.environ.get("DISABLE_HYPERLIQUID", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_hyperliquid_loop())
        print("[HL] ✅ hyperliquid daily collector scheduled (232 perps, 6h, the execution venue)")


# ── Daily signal-outcome resolver ─────────────────────────────────────────────
# Resolves 30-day directional outcomes (WIN/LOSS/EXPIRED) for matured signals.
# Runs ~once/day in-process so the LP track-record metrics stay current without
# depending on the Mac Mini OHLCV pipeline. Idempotent (only touches NULL rows).
from src.api.loop_timing import TimedAsyncio as _TimedAsyncio

#: 这个文件里的 `_asyncio` = asyncio 的薄代理:`sleep()` 醒来时给当前任务记一个时刻,好让每一轮循环的用时进
#: `loop_attempt.elapsed_ms`(S-981;那一列建表起就在,而 144 条循环没有一个调用点传过)。其余属性原样转给 asyncio。
_asyncio = _TimedAsyncio()
import datetime as _dt  # noqa: E402

_OUTCOME_INTERVAL_S = 24 * 3600   # daily

# ⚠️ **这里原来有第二个字面量** (S-314)。注释写着「single-sourced from the ①
# book so the loop and the book can never disagree」—— 而它其实是一个独立的
# `(0, 5)`,不是 import。**两个常量,而注释断言它们是一个。**
# 两边今天都等于 (0,5),所以谁也发现不了;改一个,另一个不会知道,
# 而那时两本账的「一天」就不是同一天了。
#
# 单一来源必须是**代码上的单一来源**,不是注释里声称的。
# 现在从 ① 的账里取(docs/NAV_POLICY.md §3 指定的那个)。做成**函数**而不是
# 别名常量:别名仍然是一个模块级赋值,读起来像第二个定义,而惰性导入还能
# 避开启动期的循环依赖。
def _valuation_point_utc() -> tuple:
    """① 账本里那个唯一的估值点。**这里不定义,只转发。**"""
    from src.data.signals.beta_core_paper import _VALUATION_POINT_UTC
    return _VALUATION_POINT_UTC




# ── S-283: SLEEP TO A WALL-CLOCK TIME, NOT FOR A DURATION ────────────────────
# `await sleep(24 * 3600)` anchors the schedule to PROCESS START. Railway redeploys
# on every push, so each deploy re-anchors every daily loop, and the mark time walks.
# Measured on the ① beta-core book over 12 marks: intervals of 10.6h to 35.9h —
# a 3.38x spread on rows that are labelled daily and feed realized_vol_30d, which
# feeds vol_target_scalar, which sets gross exposure. The unelected valuation point
# was not a reporting defect; it reached position size.
#
# Fund administration solved this a long time ago and the answer is a VALUATION
# POINT: one elected instant per day, the same instant every day, and a mark that
# cannot be struck near it is refused rather than struck late (docs/NAV_POLICY.md §3).
# Crypto has no close, so the instant must be chosen; `sleep(24h)` chose it by
# accident, differently after every deploy.
def _secs_until_utc_or(hour: int, minute: int, cap_s: float) -> float:
    """到下一个 UTC hour:minute 的秒数,但不超过 cap_s —— 「每小时一次,并且准点赶上收盘后那一刻」。"""
    now = _dt.datetime.now(_dt.timezone.utc)
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += _dt.timedelta(days=1)
    return max(1.0, min(cap_s, (target - now).total_seconds()))


async def _sleep_until_utc(hour: int, minute: int = 0) -> None:
    """Sleep until the next occurrence of hour:minute UTC.

    Deliberately NOT jittered. Jitter is right for load-spreading and wrong for a
    valuation point: the whole property being bought is that two marks are exactly
    24h apart, so a book's daily return is a day of market.
    """
    now = _dt.datetime.now(_dt.timezone.utc)
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += _dt.timedelta(days=1)
    await _asyncio.sleep((target - now).total_seconds())


async def _await_valuation_point(tolerance_min: int = 30) -> None:
    """Wait for the valuation point BEFORE the first mark of a process (S-286).

    S-283 changed the *trailing* sleep to a wall-clock target and stopped there,
    so marks 2..N landed on the point and mark 1 — the one right after every
    deploy — did not. Railway redeploys on every push, so "mark 1" happens often.
    Measured: v5's inception row struck 07:00:52 UTC against a 00:05 point.

    Fixing the trailing sleep and leaving the leading one is the same partial
    move as scoping the inception filter to Postgres and not to Redis: the guard
    covers the path you were looking at, and the miss is on the path that runs
    first. **The first iteration of a loop is a path.**

    If the process happens to boot near the point, mark immediately — a restart
    at 00:03 should not cost the day. Otherwise wait for the next one.
    """
    if _minutes_from_valuation_point_utc(*_valuation_point_utc()) <= tolerance_min:
        return
    await _sleep_until_utc(*_valuation_point_utc())


#: S-323r — **窗口有 30 分钟宽,而我们只用了其中 1 秒。**
#:
#: NAV_POLICY §3 给的是一个**区间**:估值点 00:05 UTC,容差 ±30 分钟,
#: 打不出就拒绝、不迟打。八个 book 循环全是「醒来 → 打一次 → 失败就睡 24 小时」,
#: 于是窗口里剩下的 29 分钟从来没有被用过。
#:
#: 2026-09-09 实测代价:HL 挂牌在 00:05:39 抖了一下,① 的 `beta_core` 拒绝打标,
#: 下一次尝试在 24 小时后 —— **一次两秒的抖动,换掉一天不可补的前向记录**,
#: 而那条记录就是产品本身。
#:
#: ⚠️ 这**不是**放宽 §3。窗口边界一分钟都没有动:超出容差仍然拒绝、仍然不迟打。
#: 改的只是「在允许的时间里试几次」—— 把「拒绝」和「只试一次」这两件
#: 一直被绑在一起、其实无关的事分开。
#:
#: 这条修的是**类**,不是 ①:八个循环同一个骨架,只修出事的那一个,
#: 正是本周反复出现的那个错误(S-323i / S-323o 都是这么来的)。
#: 确定性错误:重试它们没有意义,因为它们每次都会以完全相同的方式失败。
#: 把它们和「场馆抖了一下」放进同一个重试循环,只会用同一个异常填满窗口,
#: 并且把真正的原因埋在十几行相同的日志里。
_DETERMINISTIC_ERRORS = (TypeError, AttributeError, NameError,
                         ImportError, KeyError, IndexError, SyntaxError)

_MARK_RETRY_S = 120


async def _mark_within_valuation_window(
        name: str, attempt, *, tolerance_min: int = 30):
    """打标 + **在容差窗口内**重试。返回 `(res, ok, refused, why, attempts)`。

    第一次就成功时,行为与改动前**完全一致**(立即返回,不多睡一秒)——
    只有失败路径的行为变了,而失败路径原本的代价是「丢一天」。

    `refused` 视为成功:那是「跑通了,按规矩没活干」,不是故障,不该重试。
    """
    attempts = 0
    while True:
        attempts += 1
        try:
            res = await attempt()
            _ok, _ref, _why = _classify(res)
        except _DETERMINISTIC_ERRORS as _e:                  # noqa: BLE001
            # S-323z:**编程错误不是瞬时故障,重试它只是把同一个异常再抛 14 次。**
            # 2026-09-09 实测 ① 打的是
            # `load_binance_panel() got an unexpected keyword argument
            # 'with_fill_mask'` —— 调用方已上线、被调方还没提交,
            # 一个两文件的改动只推了一半。这种失败在窗口内重试一百次也一样。
            # 立即返回,让真实原因原样进心跳。
            _why = f"{type(_e).__name__}: {_e}"
            return {"status": "error", "error": _why}, False, False, _why, attempts
        except Exception as _e:                              # noqa: BLE001
            _ok, _ref = False, False
            _why = f"{type(_e).__name__}: {_e}"
            # ⚠️ **不要返回 None。** 七个调用点接着就 `res.get('status')` ——
            # 返回 None 会让那一行抛 AttributeError,被外层 except 接住,
            # 然后把 `'NoneType' object has no attribute 'get'` 当作失败原因记进心跳,
            # **把真正的原因 `_why` 顶掉**。那正是这一周一直在修的形状,
            # 而我差点在修它的那个补丁里又做了一次。
            res = {"status": "error", "error": _why}
        if _ok or _ref:
            return res, _ok, _ref, _why, attempts

        left_min = tolerance_min - _minutes_from_valuation_point_utc(
            *_valuation_point_utc())
        if left_min <= (_MARK_RETRY_S / 60.0):
            # 窗口要关了。**到此为止就是拒绝** —— 迟打比不打更糟(§3)。
            return res, _ok, _ref, _why, attempts
        print(f"[{name}] attempt {attempts} failed with {left_min:.1f} min left "
              f"in the valuation window — retrying in {_MARK_RETRY_S}s: "
              f"{str(_why)[:160]}")
        await _asyncio.sleep(_MARK_RETRY_S)


def _minutes_from_valuation_point_utc(hour: int, minute: int) -> float:
    """Absolute minutes to the NEAREST occurrence of the point (23:50 → 15, not 1425)."""
    now = _dt.datetime.now(_dt.timezone.utc)
    point = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return min(abs((now - point).total_seconds()),
               abs((now - (point + _dt.timedelta(days=1))).total_seconds()),
               abs((now - (point - _dt.timedelta(days=1))).total_seconds())) / 60.0


# ── S-282:后台循环的心跳 —— 一个只进 stdout 的失败等于没有发生 ──────────
# 实测 39 个真实循环里 **28 个**的失败只 print(第一次报的 67/64 把
# `_start_*` 包装函数也数进去了 —— 夸大动机数字,今天第二次)。_outcome_tracker_loop 是最干净的
# 样本:循环活着、每天准时跑、每天失败,而 signal_outcomes 因此死了 123 天无人知。
async def _beta_plus_loop():
    """② β+ 动量 + 52 周高点倾斜的前向记录(S-429)。每小时一次;从起点整条重算、整条 upsert。

    幂等、无状态。收盘后终值未就绪 ⇒ refused;收盘后 30h 仍未就绪 ⇒ 失败。表 `beta_plus_daily`。
    """
    await _asyncio.sleep(_boot_delay(360))
    while True:
        try:
            from src.data.signals.beta_plus_momentum import run_once as _bp_run
            r = await _bp_run()
            print(f"[BETA-PLUS] written={r.get('written')} nav={r.get('nav')} · {str(r.get('reason'))[:120]}")
            await _beat("_beta_plus_loop", ok=bool(r.get("ok")) and not r.get("refused"),
                        refused=bool(r.get("refused")),
                        detail={"written": r.get("written"), "nav": r.get("nav"), "barred": r.get("barred"),
                                "stale_in_source": r.get("stale_in_source")},
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            # A-408-6: per-iteration record (success / refused / error).
            await _record_loop_attempt(
                "_beta_plus_loop",
                "ok" if r.get("ok") and not r.get("refused") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail={"written": r.get("written"), "nav": r.get("nav"), "barred": r.get("barred"),
                        "stale_in_source": r.get("stale_in_source")},
                writer="src.api.main._beta_plus_loop")
        except Exception as _e:
            print(f"[BETA-PLUS] ⚠️  pass FAILED: {_e}")
            await _beat("_beta_plus_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            # A-408-6: per-iteration record (exception path).
            await _record_loop_attempt("_beta_plus_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._beta_plus_loop")
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_beta_plus_loop():
    _asyncio.create_task(_beta_plus_loop())
    print("[BETA-PLUS] ✅ forward record scheduled (beta_plus_daily, 4 arms)")


async def _tokenization_tilt_loop():
    """② β+ 代币化基础设施倾斜的前向记录(S-427)。每小时一次;每次从起点整条重算、整条 upsert。

    幂等、无状态。收盘后终值未就绪 ⇒ refused;收盘后 30h 仍未就绪 ⇒ 失败。表 `tokenization_tilt_daily`。

    A-408-2c (2026-10-03): wired `_record_loop_attempt` — refused sequence
    now carries the upstream reason (which token was barred / which source
    was stale). Same shape as `_hl_book_loop` (A-408-2b): the 2026-10-03
    ops dashboard showed 8 cycles refusing without per-iteration audit
    rows; now each iteration persists its refusal reason verbatim.
    """
    await _asyncio.sleep(_boot_delay(330))
    while True:
        try:
            from src.data.signals.tokenization_tilt import run_once as _tt_run
            r = await _tt_run()
            print(f"[TOKEN-TILT] written={r.get('written')} nav={r.get('nav')} · {str(r.get('reason'))[:120]}")
            await _beat("_tokenization_tilt_loop", ok=bool(r.get("ok")) and not r.get("refused"),
                        refused=bool(r.get("refused")),
                        detail={"written": r.get("written"), "nav": r.get("nav"), "barred": r.get("barred"),
                                "stale_in_source": r.get("stale_in_source")},
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            # A-408-2c: per-iteration record (success / refused path).
            # `r` shape from tokenization_tilt.run_once: {ok, refused,
            # written, nav, barred, stale_in_source, reason}. Persist
            # verbatim so the audit table shows why each refusal fired
            # (which token was barred, which source was stale).
            await _record_loop_attempt(
                "_tokenization_tilt_loop",
                "ok" if r.get("ok") and not r.get("refused")
                else "refused" if r.get("refused")
                else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail={"written":        r.get("written"),
                        "nav":            r.get("nav"),
                        "barred":         r.get("barred"),
                        "stale_in_source": r.get("stale_in_source"),
                        "ok":             r.get("ok"),
                        "refused":        r.get("refused")},
                writer="src.api.main._tokenization_tilt_loop")
        except Exception as _e:
            print(f"[TOKEN-TILT] ⚠️  pass FAILED: {_e}")
            await _beat("_tokenization_tilt_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            # A-408-2c: per-iteration record (exception path).
            await _record_loop_attempt(
                "_tokenization_tilt_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._tokenization_tilt_loop")
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_tokenization_tilt_loop():
    _asyncio.create_task(_tokenization_tilt_loop())
    print("[TOKEN-TILT] ✅ forward record scheduled (tokenization_tilt_daily, 2 arms)")


async def _core_cap_loop():
    """① 持有市场(市值加权、单币 ≤ 40%,S-473)+ α=0.5 / α=0 对照臂的前向记录。每小时一次;每次从起点
    整条重算、整条 upsert,幂等无状态。收盘后终值未就绪 ⇒ refused;30h 仍未就绪 ⇒ 失败。表 `core_cap_daily`。
    判活:`select arm, max(d) from core_cap_daily group by 1` = 昨天(UTC)。
    """
    await _asyncio.sleep(_boot_delay(360))
    while True:
        try:
            from src.data.signals.core_cap import run_once as _cc_run
            r = await _cc_run()
            print(f"[CORE-CAP] written={r.get('written')} nav={r.get('nav')} · {str(r.get('reason'))[:120]}")
            await _beat("_core_cap_loop", ok=bool(r.get("ok")) and not r.get("refused"),
                        refused=bool(r.get("refused")),
                        detail={"written": r.get("written"), "nav": r.get("nav"), "core_top": r.get("core_top"),
                                "stale_in_source": r.get("stale_in_source")},
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_core_cap_loop",
                "ok" if r.get("ok") and not r.get("refused") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail={"written": r.get("written"), "nav": r.get("nav"), "core_top": r.get("core_top"),
                        "stale_in_source": r.get("stale_in_source")},
                writer="src.api.main._core_cap_loop")
        except Exception as _e:
            print(f"[CORE-CAP] ⚠️  pass FAILED: {_e}")
            await _beat("_core_cap_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_core_cap_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._core_cap_loop")
        await _asyncio.sleep(3600)


async def _regime_daily_loop():
    """`regime_daily`(5b 微观相位指纹:CIS 支柱均值、信号分布、宏观 regime 众数)的日更写入端(S-475)。

    S-349 一次性回填之后没有人再写(A §T-052 查明),停在 09-15:`/api/v1/regime/similar` 的微观腿、
    解读层的横截面角度、ⓠ 的相位距离全读着 18 天前的指纹。派生规则就是 S-349 那条 SQL,收成库函数
    `refresh_regime_daily(p_since)`,只写已收完的 UTC 日,每轮重算近 3 天(CIS 当天会被更新),保留冥想列。
    判活:`select max(d) from regime_daily` = 昨天(UTC)—— CIS 那天没推送时那天就没有行,这是缺口,不是 0。
    """
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    await _asyncio.sleep(_boot_delay(480))
    while True:
        _rd_ok = False
        try:
            from src.api.store import supabase_rpc_write
            _since = (_dt.now(_tz.utc).date() - _td(days=3)).isoformat()
            res = await supabase_rpc_write("refresh_regime_daily", {"p_since": _since})
            _rd_ok = bool(res.ok)
            _n = res.value if res.ok else None
            _why = f"重算 {_since} 起已收完的日子:{_n} 行" if res.ok else f"写入失败:{res.why}"
            print(f"[REGIME-DAILY] {_why}")
            await _beat("_regime_daily_loop", ok=bool(res.ok), detail={"since": _since, "rows": _n},
                        error=None if res.ok else _why[:200])
            await _record_loop_attempt("_regime_daily_loop", "ok" if res.ok else "error", reason=_why[:400],
                                       writer="src.api.main._regime_daily_loop")
        except Exception as _e:
            print(f"[REGIME-DAILY] ⚠️  pass FAILED: {_e}")
            await _beat("_regime_daily_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_regime_daily_loop", "error", reason=f"{type(_e).__name__}: {_e}"[:400],
                                       writer="src.api.main._regime_daily_loop")
        await _asyncio.sleep(6 * 3600 if _rd_ok else 1200)   # 失败 20 分钟后重试(S-482)


async def _price_agreement_loop():
    """T-044b:跨源价格一致性守卫(S-484)。每 6 小时把 coingecko_pro_ohlc / asset_mcap_daily / hyperliquid 与
    binance_hist 比近 45 天,每天每源一行进 `price_source_agreement_daily`。有 error 级发现 ⇒ 心跳报失败(要人看)。
    判据来自 lane A 的 T-044a `agreement()`。判活:`select source, max(d) from price_source_agreement_daily group by 1`。
    """
    await _asyncio.sleep(_boot_delay(540))
    while True:
        _pa_ok = False
        try:
            from src.data.market.price_agreement_guard import run_once as _pa_run
            r = await _pa_run()
            _pa_ok = bool(r.get("ok"))
            print(f"[PRICE-AGREE] {str(r.get('reason'))[:200]}")
            _clean = _pa_ok and not r.get("n_error")
            await _beat("_price_agreement_loop", ok=_clean,
                        detail={"rows": [{k: x.get(k) for k in ("source", "n_symbols", "n_findings", "n_error", "by_kind")}
                                         for x in (r.get("rows") or [])]},
                        error=None if _clean else (f"{r.get('n_error')} 条 error 级跨源不一致 —— {r.get('reason')}"[:200]
                                                   if _pa_ok else str(r.get("reason"))[:200]))
            await _record_loop_attempt("_price_agreement_loop", "ok" if _pa_ok else "error",
                                       reason=str(r.get("reason"))[:400],
                                       detail={"n_error": r.get("n_error")},
                                       writer="src.api.main._price_agreement_loop")
        except Exception as _e:
            print(f"[PRICE-AGREE] ⚠️  pass FAILED: {_e}")
            await _beat("_price_agreement_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_price_agreement_loop", "error", reason=f"{type(_e).__name__}: {_e}"[:400],
                                       writer="src.api.main._price_agreement_loop")
        await _asyncio.sleep(6 * 3600 if _pa_ok else 1200)


@app.on_event("startup")
async def _start_price_agreement_loop():
    _asyncio.create_task(_price_agreement_loop())
    print("[PRICE-AGREE] ✅ cross-source price agreement guard scheduled (price_source_agreement_daily)")


@app.on_event("startup")
async def _start_regime_daily_loop():
    _asyncio.create_task(_regime_daily_loop())
    print("[REGIME-DAILY] ✅ regime_daily fingerprint writer scheduled (refresh_regime_daily RPC)")


@app.on_event("startup")
async def _start_core_cap_loop():
    _asyncio.create_task(_core_cap_loop())
    print("[CORE-CAP] ✅ ① cap-weighted core scheduled (core_cap_daily, 3 arms)")


async def _cis_tilt_loop():
    """② CIS 倾斜(T-051 预注册 / T-052):① 持仓内按 CIS 的截面 z 做 exp(0.5·z) 倾斜,单币 ≤ 40%,周一再平衡。
    每小时一次;每次从起点(2026-10-06)整条重算、整条 upsert,幂等无状态。收盘后终值未就绪 ⇒ refused。
    判活:`select max(d) from cis_tilt_daily` = 昨天(UTC)。
    """
    await _asyncio.sleep(_boot_delay(420))
    while True:
        try:
            from src.data.signals.cis_tilt import run_once as _ct_run
            r = await _ct_run()
            print(f"[CIS-TILT] written={r.get('written')} nav={r.get('nav')} · {str(r.get('reason'))[:120]}")
            _detail = {"written": r.get("written"), "nav": r.get("nav"), "top": r.get("top"),
                       "n_scored_last_rebal": r.get("n_scored_last_rebal"), "stale_in_source": r.get("stale_in_source")}
            await _beat("_cis_tilt_loop", ok=bool(r.get("ok")) and not r.get("refused"),
                        refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_cis_tilt_loop",
                "ok" if r.get("ok") and not r.get("refused") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._cis_tilt_loop")
        except Exception as _e:
            print(f"[CIS-TILT] ⚠️  pass FAILED: {_e}")
            await _beat("_cis_tilt_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_cis_tilt_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._cis_tilt_loop")
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_cis_tilt_loop():
    _asyncio.create_task(_cis_tilt_loop())
    print("[CIS-TILT] ✅ ② CIS tilt scheduled (cis_tilt_daily, 1 arm)")


async def _multiplier_loop():
    """③ 推力(T-063 / S-505):① × 状态决定的 0.7 / 1.0 / 1.3 倍。每小时一次;从 2023 起整条回放 + 起点(10-08)后的前向,
    整条 upsert,幂等。三个窗口的评估(含随机择时分位)写进 loop_attempt.detail。收盘终值未就绪 ⇒ refused。
    判活:`select max(d) from multiplier_daily where arm = 'mult_v1_replay'` = 昨天(UTC)。
    """
    await _asyncio.sleep(_boot_delay(480))
    while True:
        try:
            from src.data.signals.multiplier import run_once as _mu_run
            r = await _mu_run()
            print(f"[MULTIPLIER] written={r.get('written')} · {str(r.get('reason'))[:120]}")
            _detail = {"written": r.get("written"), "eval": r.get("eval"), "stale_in_source": r.get("stale_in_source"),
                       "tom_trader": r.get("tom_trader")}
            await _beat("_multiplier_loop", ok=bool(r.get("ok")) and not r.get("refused"),
                        refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_multiplier_loop",
                "ok" if r.get("ok") and not r.get("refused") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._multiplier_loop")
        except Exception as _e:
            print(f"[MULTIPLIER] ⚠️  pass FAILED: {_e}")
            await _beat("_multiplier_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_multiplier_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._multiplier_loop")
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_multiplier_loop():
    _asyncio.create_task(_multiplier_loop())
    print("[MULTIPLIER] ✅ ③ multiplier scheduled (multiplier_daily: replay since 2023 + forward)")


async def _executor_dry_run_loop():
    """T-122 执行器空跑(TRADE_PATH §5 第 1–2 天,不下单):UTC 收盘后按 X1V 收盘信号出订单计划,按 HL 现货真实盘口
    取整、估滑点,意图写 `execution_intents`(sleeve = x1v_spot_dry)。00:05 起每 5 分钟试一次,收盘价落库就跑,
    一天一轮;记下「收盘 → 计划就绪」的分钟数 —— X1V 的降回撤靠及时出场(S-602),这条时间线不需要私钥就能量。
    判活:`loop_attempt` 里 `_executor_dry_run_loop` 每天一条 ok,detail.minutes_after_close ≤ 60。"""
    await _asyncio.sleep(_boot_delay(540))
    while True:
        _sleep = 300
        try:
            from src.data.execution.dry_run import already_ran_today, run_dry_cycle
            if await already_ran_today():
                await _sleep_until_utc(0, 5)
                continue
            r = await run_dry_cycle()
            _detail = {k: r.get(k) for k in ("asof", "minutes_after_close", "on_time", "targets", "prev", "mids",
                                            "orders", "refused", "catastrophe", "intents_written")}
            _ok = bool(r.get("ok"))
            print(f"[EXEC-DRY] {'ok' if _ok else 'waiting'} · {str(r.get('why') or r.get('targets'))[:140]}")
            await _beat("_executor_dry_run_loop", ok=_ok, refused=not _ok, detail=_detail,
                        error=None if _ok else str(r.get("why"))[:200])
            await _record_loop_attempt("_executor_dry_run_loop", "ok" if _ok else "refused",
                                       reason=None if _ok else str(r.get("why"))[:400], detail=_detail,
                                       writer="src.api.main._executor_dry_run_loop")
            if _ok:
                await _sleep_until_utc(0, 5)
                continue
        except Exception as _e:
            print(f"[EXEC-DRY] ⚠️  cycle FAILED: {_e}")
            await _beat("_executor_dry_run_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_executor_dry_run_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._executor_dry_run_loop")
            _sleep = 900
        await _asyncio.sleep(_sleep)


@app.on_event("startup")
async def _start_executor_dry_run_loop():
    _asyncio.create_task(_executor_dry_run_loop())
    print("[EXEC-DRY] ✅ executor dry run scheduled (execution_intents, sleeve x1v_spot_dry; no orders)")


async def _meta_allocator_loop():
    """T-075 / S-521:类比元配置 —— 按状态找历史相似日、看策略库里各策略之后表现、每周重配;回放 2023-07 起 + 前向。
    每 6 小时一轮(排在 ① 候选之后)。判活:`select max(d) from meta_allocator_daily where arm = 'meta_knn'` = 昨天(UTC)。
    """
    await _asyncio.sleep(_boot_delay(840))
    while True:
        try:
            from src.data.signals.meta_allocator import run_once as _ma_run
            r = await _ma_run()
            print(f"[META-ALLOC] written={r.get('written')} · {str(r.get('reason'))[:120]}")
            _detail = {"written": r.get("written"), "eval": r.get("eval")}
            await _beat("_meta_allocator_loop", ok=bool(r.get("ok")) and not r.get("refused"),
                        refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_meta_allocator_loop",
                "ok" if r.get("ok") and not r.get("refused") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._meta_allocator_loop")
        except Exception as _e:
            print(f"[META-ALLOC] ⚠️  pass FAILED: {_e}")
            await _beat("_meta_allocator_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_meta_allocator_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._meta_allocator_loop")
            r = {}
        # 10-29 实测:它每轮都比 `_core_variants_loop`(读 4 年月块,要几分钟)早几分钟跑完,
        # 两个都睡整 6 小时 ⇒ 相位锁死,天天「策略库只到前天」。输入没到就 30 分钟后再看,而不是 6 小时。
        await _asyncio.sleep(1800 if r.get("refused") else 6 * 3600)


@app.on_event("startup")
async def _start_meta_allocator_loop():
    _asyncio.create_task(_meta_allocator_loop())
    print("[META-ALLOC] ✅ analog meta-allocator scheduled (meta_allocator_daily)")


async def _anchor_loop():
    """T-073 / S-519:每小时看一次,昨天(UTC)的前向行记齐了就锚一次(只追加);UTC 22 点还没齐就照锚并记下缺的。
    判活:`select max(d) from forward_anchor_daily` = 昨天(UTC 22 点后)。
    """
    await _asyncio.sleep(_boot_delay(720))
    while True:
        try:
            from src.data.accounting.anchor import run_once as _an_run
            r = await _an_run()
            print(f"[ANCHOR] {str(r.get('reason'))[:160]}")
            await _beat("_anchor_loop", ok=bool(r.get("ok")) and not r.get("refused"), refused=bool(r.get("refused")),
                        detail={"written": r.get("written")}, error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_anchor_loop", "ok" if r.get("ok") and not r.get("refused") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail={"written": r.get("written")}, writer="src.api.main._anchor_loop")
        except Exception as _e:
            print(f"[ANCHOR] ⚠️  pass FAILED: {_e}")
            await _beat("_anchor_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_anchor_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._anchor_loop")
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_anchor_loop():
    _asyncio.create_task(_anchor_loop())
    print("[ANCHOR] ✅ forward-record anchoring scheduled (forward_anchor_daily → OpenTimestamps)")


async def _core_variants_loop():
    """T-072 / S-517:① 的候选定义(拿掉单币上限、动量加权)回放 2023 起 + 前向,对照 BTC、现行 ① 与随机权重。
    每 6 小时一轮;评估写进 loop_attempt.detail。判活:`select max(d) from core_variants_daily where arm = 'mom90'` = 昨天(UTC)。
    """
    await _asyncio.sleep(_boot_delay(660))
    while True:
        try:
            from src.data.signals.core_variants import run_once as _cv_run
            r = await _cv_run()
            print(f"[CORE-VARIANTS] written={r.get('written')} · {str(r.get('reason'))[:120]}")
            _detail = {"written": r.get("written"), "eval": r.get("eval")}
            await _beat("_core_variants_loop", ok=bool(r.get("ok")) and not r.get("refused"),
                        refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_core_variants_loop",
                "ok" if r.get("ok") and not r.get("refused") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._core_variants_loop")
        except Exception as _e:
            print(f"[CORE-VARIANTS] ⚠️  pass FAILED: {_e}")
            await _beat("_core_variants_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_core_variants_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._core_variants_loop")
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_core_variants_loop():
    _asyncio.create_task(_core_variants_loop())
    print("[CORE-VARIANTS] ✅ core variants scheduled (core_variants_daily: uncapped / momentum vs BTC)")


async def _stable_lending_loop():
    """S-513 / T-066:Aave v2/v3 以太坊 USDC/USDT 借贷池的日度 TVL 与存款 APY → stable_lending_daily(DeFiLlama,4 个池)。
    每天一轮。判活:`select max(d) from stable_lending_daily` = 昨天或今天(UTC)。
    """
    await _asyncio.sleep(_boot_delay(420))
    while True:
        try:
            from src.data.market.stable_lending import run_once as _sl_run
            r = await _sl_run()
            print(f"[STABLE-LEND] {str(r.get('reason'))[:160]}")
            _detail = {k: r.get(k) for k in ("written", "pools", "failed")}
            await _beat("_stable_lending_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_stable_lending_loop", "ok" if r.get("ok") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._stable_lending_loop")
        except Exception as _e:
            print(f"[STABLE-LEND] ⚠️  pass FAILED: {_e}")
            await _beat("_stable_lending_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_stable_lending_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._stable_lending_loop")
        await _asyncio.sleep(24 * 3600)


@app.on_event("startup")
async def _start_stable_lending_loop():
    _asyncio.create_task(_stable_lending_loop())
    print("[STABLE-LEND] ✅ stablecoin lending APY scheduled (stable_lending_daily, 4 Aave pools)")


async def _world50_history_loop():
    """T-098 / S-577:World50 每周一轮(`world50_data.run_week`):
    ① 候选池(公司 + 贵金属)复权日线 2015 起整段重取 → ohlcv_daily(eodhd)(日更只重写最近 365 天,更早的复权口径不再更新);
    ② 公司历史市值 → world50_mcap_weekly;③ 链上形式(CG `/rwas`)→ world50_onchain_forms。任何一段没成,整轮不算 ok。
    判活:`select count(distinct symbol) from ohlcv_daily where source='eodhd' and trade_date < '2015-02-01'` ≥ 60;
    `select count(distinct key) from world50_mcap_weekly`;`select count(*) from world50_onchain_forms where key is not null`。
    10-29:**每天醒一次**,重的段仍由 6 天门(`_recent_ok_parts`)挡成周更;醒得勤是为了 waiting 的段(开账日前)
    过了日期当天就开账,而不是再等一整周。
    """
    await _asyncio.sleep(_boot_delay(4500))   # S-482 错峰:900 秒上限之后的空档
    while True:
        try:
            from src.data.universe.world50_data import run_week as _w50_run
            r = await _w50_run()
            print(f"[WORLD50-HIST] {str(r.get('reason'))[:200]}")
            _detail = r.get("parts")
            await _beat("_world50_history_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_world50_history_loop", "ok" if r.get("ok") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._world50_history_loop")
        except Exception as _e:
            print(f"[WORLD50-HIST] ⚠️  pass FAILED: {_e}")
            await _beat("_world50_history_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_world50_history_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._world50_history_loop")
        await _asyncio.sleep(24 * 3600)


@app.on_event("startup")
async def _start_world50_history_loop():
    _asyncio.create_task(_world50_history_loop())
    print("[WORLD50-HIST] ✅ World50 weekly data scheduled (adjusted prices from 2015, market caps, on-chain forms)")


async def _chain_activity_loop():
    """S-526 / T-076:每条链的日度 TVL / 手续费 / DEX 成交量 → chain_activity_daily(DeFiLlama,约 60 条链)。
    景气轮动与预期差的基本面一侧。每天一轮。判活:`select max(d) from chain_activity_daily` = 昨天(UTC)。
    """
    await _asyncio.sleep(_boot_delay(780))
    while True:
        try:
            from src.data.market.chain_activity import run_once as _ca_run
            r = await _ca_run()
            print(f"[CHAIN-ACT] {str(r.get('reason'))[:160]}")
            _detail = {k: r.get(k) for k in ("written", "chains", "failed", "no_series")}
            await _beat("_chain_activity_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_chain_activity_loop", "ok" if r.get("ok") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._chain_activity_loop")
        except Exception as _e:
            print(f"[CHAIN-ACT] ⚠️  pass FAILED: {_e}")
            await _beat("_chain_activity_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_chain_activity_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._chain_activity_loop")
        # S-536:正式 CIS 在 UTC 收盘后发布,它的输入每天紧跟收盘取(不随部署时刻漂);仍是一天一轮
        await _sleep_until_utc(0, 45)


@app.on_event("startup")
async def _start_chain_activity_loop():
    _asyncio.create_task(_chain_activity_loop())
    print("[CHAIN-ACT] ✅ chain activity scheduled (chain_activity_daily: TVL / fees / DEX volume)")


async def _feature_arms_loop():
    """S-528 / T-077:把 CIS 当特征放进组合的三条臂(cis_ew / cis_follow / cis_contra)→ feature_arms_daily。
    回放 2025-05 起(样本内),前向 10-12 起;进前向锚。每 6 小时一轮,幂等。
    判活:`select max(d) from feature_arms_daily` = 昨天(UTC)。
    """
    await _asyncio.sleep(_boot_delay(870))
    while True:
        try:
            from src.data.signals.feature_arms import run_once as _fa_run
            r = await _fa_run()
            print(f"[FEATURE-ARMS] {str(r.get('reason'))[:160]}")
            _detail = {k: r.get(k) for k in ("written",)}
            await _beat("_feature_arms_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_feature_arms_loop", "ok" if r.get("ok") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._feature_arms_loop")
        except Exception as _e:
            print(f"[FEATURE-ARMS] ⚠️  pass FAILED: {_e}")
            await _beat("_feature_arms_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_feature_arms_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._feature_arms_loop")
        await _asyncio.sleep(6 * 3600)


async def _cis_inputs_loop():
    """S-531 / T-079:CIS 统一标准缺的维度 —— 恐惧贪婪 / VIX / 全市场市值(macro_daily)、DeFi 协议 TVL、
    CG 全市场成交额(asset_mcap_daily.volume)、传统资产复权日线(周一全量重取)。每天一轮。
    判活:`select series, max(d) from macro_daily group by 1`。
    """
    await _asyncio.sleep(_boot_delay(750))
    while True:
        try:
            from src.data.market.cis_inputs import run_once as _ci_run
            r = await _ci_run()
            print(f"[CIS-INPUTS] {str(r.get('reason'))[:160]}")
            _detail = {k: r.get(k) for k in ("errors", "macro", "protocols", "tradfi", "fundamentals", "github", "volume_history")}
            await _beat("_cis_inputs_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_cis_inputs_loop", "ok" if r.get("ok") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._cis_inputs_loop")
        except Exception as _e:
            print(f"[CIS-INPUTS] ⚠️  pass FAILED: {_e}")
            await _beat("_cis_inputs_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_cis_inputs_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._cis_inputs_loop")
        try:                                   # 11-11:MVRV / 矿工收入 / 算力(btc_cycle),与恐惧贪婪同一轮,失败不挡上面
            from src.data.market.btc_cycle import run_once as _bc_run
            _bc = await _bc_run()
            print(f"[BTC-CYCLE] {str(_bc.get('why'))[:160]}")
            await _record_loop_attempt("_btc_cycle", "ok" if _bc.get("ok") else "error", reason=None if _bc.get("ok") else str(_bc.get("why"))[:300],
                                       detail={k: _bc.get(k) for k in ("rows", "from", "last", "skipped")}, writer="src.data.market.btc_cycle")
        except Exception as _e:
            print(f"[BTC-CYCLE] ⚠️  {_e}")
            await _record_loop_attempt("_btc_cycle", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}", writer="src.data.market.btc_cycle")
        try:                                   # 11-11 S-814:周期位置空间的每周情景(decision → scenario → score);读数算不出只记原因
            from src.data.state.cycle_space import run_once as _cs_run
            _cs = await _cs_run()
            print(f"[CYCLE-SPACE] {str(_cs.get('why'))[:160]}")
            await _record_loop_attempt("_cycle_space", "ok" if _cs.get("ok") else "error", reason=str(_cs.get("why"))[:300] if _cs.get("why") else None,
                                       detail={k: _cs.get(k) for k in ("d", "stance", "episodes", "tilt_excess", "probs", "written")},
                                       writer="src.data.state.cycle_space")
        except Exception as _e:
            print(f"[CYCLE-SPACE] ⚠️  {_e}")
            await _record_loop_attempt("_cycle_space", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}", writer="src.data.state.cycle_space")
        # S-536:正式 CIS 在 UTC 收盘后发布,它的输入每天紧跟收盘取(不随部署时刻漂);仍是一天一轮
        await _sleep_until_utc(0, 50)


@app.on_event("startup")
async def _start_cis_inputs_loop():
    _asyncio.create_task(_cis_inputs_loop())
    print("[CIS-INPUTS] ✅ CIS input dimensions scheduled (macro_daily / protocol_tvl_daily / volume / tradfi adjusted)")


async def _cis_official_loop():
    """S-533 / T-080:正式 CIS —— 统一标准的日终序列,每天 UTC 收盘后发布前一天,只追加 → cis_official_daily。
    每小时看一次:已发布就跳过;数据不齐时等到 UTC 06:00。判活:`select max(d) from cis_official_daily` = 昨天。
    """
    await _asyncio.sleep(_boot_delay(600))
    while True:
        try:
            from src.data.cis.official import run_once as _co_run
            r = await _co_run()
            print(f"[CIS-OFFICIAL] {str(r.get('reason'))[:160]}")
            _detail = {k: r.get(k) for k in ("written", "d", "signals", "incomplete")}
            if r.get("snapshot_layer"):                         # S-909:第二层补的行,发布前就看得见
                _detail["snapshot_layer"] = r.get("snapshot_layer")
            await _beat("_cis_official_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_cis_official_loop", "ok" if r.get("ok") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._cis_official_loop")
        except Exception as _e:
            print(f"[CIS-OFFICIAL] ⚠️  pass FAILED: {_e}")
            await _beat("_cis_official_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_cis_official_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._cis_official_loop")
            r = {}
        # 11-02 速度:等收盘的时候每 10 分钟追一次(原来一小时)—— X1V / T25 的主机计划读同一份 asset_mcap_daily,
        # 11-01 ETH 收盘晚到 06:16,真钱账本跟着晚了 6 小时。06:00 之后、或已发布 ⇒ 照旧一小时一次
        _waiting = bool(r.get("refused")) and _dt.datetime.now(_dt.timezone.utc).hour < 6
        await _asyncio.sleep(600 if _waiting else 3600)


@app.on_event("startup")
async def _start_cis_official_loop():
    _asyncio.create_task(_cis_official_loop())
    print("[CIS-OFFICIAL] ✅ official daily CIS scheduled (cis_official_daily, append-only)")


async def _cis_v2_shadow_loop():
    """S-668:CIS v2 影子 —— v1 正式发布之后,同一个 d 算一遍 v2(只追加 → cis_v2_daily;对外仍是 v1)。
    每小时看一次:已算就跳过;v1 还没发布就等。判活:`select max(d) from cis_v2_daily` = 昨天。"""
    await _asyncio.sleep(_boot_delay(3300))   # 开机挤在 900 那一档的循环已经很多(test_boot_does_not_stampede)
    while True:
        try:
            from src.data.cis.v2_shadow import run_once as _v2_run
            r = await _v2_run()
            print(f"[CIS-V2] {str(r.get('reason'))[:160]}")
            _detail = {k: r.get(k) for k in ("written", "d", "coverage")}
            await _beat("_cis_v2_shadow_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_cis_v2_shadow_loop", "ok" if r.get("ok") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._cis_v2_shadow_loop")
        except Exception as _e:
            print(f"[CIS-V2] ⚠️  pass FAILED: {_e}")
            await _beat("_cis_v2_shadow_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_cis_v2_shadow_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._cis_v2_shadow_loop")
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_cis_v2_shadow_loop():
    _asyncio.create_task(_cis_v2_shadow_loop())
    print("[CIS-V2] ✅ CIS v2 shadow scheduled (cis_v2_daily, append-only; public stays v1)")


async def _cis_rebuild_loop():
    """S-531 / T-079:CIS 按时点重建(统一标准 v1)→ cis_rebuild_daily。与实盘 T2 同一个函数,只喂 d 收盘时已知的输入;
    滞回标签另列。每天一轮(UTC 01:00 后数据齐);输入补齐前算的行在下一轮整条重算。
    判活:`select max(d) from cis_rebuild_daily where code_ref = 'cis-standard-v1.2'` = 昨天。
    """
    await _asyncio.sleep(_boot_delay(1500))
    await _asyncio.sleep(600)   # 再等 10 分钟:让同一次部署里的 _cis_inputs_loop(补维度)先跑完,首轮就用补齐的输入
    while True:
        try:
            from src.data.cis.rebuild import run_once as _rb_run
            r = await _rb_run()
            print(f"[CIS-REBUILD] {str(r.get('reason'))[:160]}")
            _detail = {k: r.get(k) for k in ("written", "full", "rows_total", "missing_last_10d", "label_stats")}
            await _beat("_cis_rebuild_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_cis_rebuild_loop", "ok" if r.get("ok") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._cis_rebuild_loop")
        except Exception as _e:
            print(f"[CIS-REBUILD] ⚠️  pass FAILED: {_e}")
            await _beat("_cis_rebuild_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_cis_rebuild_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._cis_rebuild_loop")
        await _asyncio.sleep(12 * 3600)


@app.on_event("startup")
async def _start_cis_rebuild_loop():
    _asyncio.create_task(_cis_rebuild_loop())
    print("[CIS-REBUILD] ✅ CIS point-in-time rebuild scheduled (cis_rebuild_daily, standard v1.2)")


async def _standard_outcomes_loop():
    """S-540:档位历史表现(track record / edge map)只从正式序列算 —— 每个 (名字, 日) 的 30 日结果 →
    cis_standard_outcomes,然后调两个聚合 RPC(函数名不变,Mac 侧 18:00 的调用也读同一张表)。
    每天 UTC 07:00 一轮(正式发布截止之后)。判活:`select max(computed_at) from cis_standard_outcomes` 在 26 小时内。
    """
    await _asyncio.sleep(_boot_delay(1800))
    while True:
        try:
            from src.data.cis.standard_outcomes import run_once as _so_run
            from src.api.store import supabase_rpc
            r = await _so_run()
            if r.get("ok"):
                r["track_record_rows"] = await supabase_rpc("refresh_signal_track_record")
                r["edge_map_rows"] = await supabase_rpc("refresh_signal_edge_map")
                # 读端缓存 6h:刚算出的一批要立刻可见,否则 07:00 的新批最晚 13:00 才露面(10-26 v3 上线时撞到)
                from src.api.store import _TRACKREC_CACHE
                _TRACKREC_CACHE["rows"] = None
            print(f"[STD-OUTCOMES] {str(r.get('reason'))[:160]}")
            _detail = {k: r.get(k) for k in ("written", "published", "track_record_rows", "edge_map_rows")}
            await _beat("_standard_outcomes_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_standard_outcomes_loop", "ok" if r.get("ok") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._standard_outcomes_loop")
        except Exception as _e:
            print(f"[STD-OUTCOMES] ⚠️  pass FAILED: {_e}")
            await _beat("_standard_outcomes_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_standard_outcomes_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._standard_outcomes_loop")
        await _sleep_until_utc(7, 0)


@app.on_event("startup")
async def _start_standard_outcomes_loop():
    _asyncio.create_task(_standard_outcomes_loop())
    print("[STD-OUTCOMES] ✅ official-series outcomes scheduled (cis_standard_outcomes → track record / edge map)")


async def _perp_mcap_backfill_loop():
    """S-689(Jazz 10-26「可以补,但不可以暴力向 Binance 的 API 发起请求,分开来」):面板外 Binance 永续名字的
    CoinGecko 价格 / 市值,每 10 分钟最多 3 次 CoinGecko 请求,价格校验后才写。**对 Binance 零请求**(OI 早已在库)。
    待办表 `perp_cg_map` 清空后每轮只读一次本库。判活:`select verdict, count(*) from perp_cg_map group by 1`。
    """
    from src.data.market.perp_mcap_backfill import INTERVAL_S as _PMB_INTERVAL
    await _asyncio.sleep(_boot_delay(5400))     # 落在开机后 ~18 分钟的空档里(test_boot_does_not_stampede)
    while True:
        try:
            from src.data.market.perp_mcap_backfill import run_once as _pmb_run
            r = await _pmb_run()
            print(f"[PERP-MCAP] {str(r.get('reason'))[:160]}")
            _detail = {k: r.get(k) for k in ("calls", "resolved_now", "pending", "notes")}
            await _beat("_perp_mcap_backfill_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_perp_mcap_backfill_loop", "ok" if r.get("ok") and not r.get("refused") else
                "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._perp_mcap_backfill_loop")
        except Exception as _e:
            print(f"[PERP-MCAP] ⚠️  pass FAILED: {_e}")
            await _beat("_perp_mcap_backfill_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_perp_mcap_backfill_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._perp_mcap_backfill_loop")
        await _asyncio.sleep(_PMB_INTERVAL)


@app.on_event("startup")
async def _start_perp_mcap_backfill_loop():
    _asyncio.create_task(_perp_mcap_backfill_loop())
    print("[PERP-MCAP] ✅ paced CoinGecko market-cap backfill scheduled (perp_cg_map → cg_coin_mcap_daily)")


async def _signal_attribution_loop():
    """S-529 / T-078:每个 CIS 信号变化的归因(支柱贡献 + 7 / 30 天结果:同类、相对、BTC β)→ cis_signal_attribution。
    Jazz 10-09:信号是根据过往表现的展示,不是预测;每个信号都要归因。每 6 小时一轮,幂等。
    判活:`select max(computed_at) from cis_signal_attribution` 在 7 小时内。
    """
    await _asyncio.sleep(_boot_delay(690))
    while True:
        try:
            from src.data.cis.signal_attribution import run_all as _sa_run
            r = await _sa_run()
            print(f"[SIGNAL-ATTR] {str(r.get('reason'))[:160]}")
            _detail = {k: r.get(k) for k in ("written", "with_outcome_7d", "groups_without_prices")}
            await _beat("_signal_attribution_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_signal_attribution_loop", "ok" if r.get("ok") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._signal_attribution_loop")
        except Exception as _e:
            r = {"refused": True}
            print(f"[SIGNAL-ATTR] ⚠️  pass FAILED: {_e}")
            await _beat("_signal_attribution_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_signal_attribution_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._signal_attribution_loop")
        # 某条序列拒绝了(多半是重建正在全量重写)→ 1 小时后再试,不等 6 小时
        await _asyncio.sleep(3600 if r.get("refused") else 6 * 3600)


@app.on_event("startup")
async def _start_signal_attribution_loop():
    _asyncio.create_task(_signal_attribution_loop())
    print("[SIGNAL-ATTR] ✅ per-signal attribution scheduled (cis_signal_attribution)")


@app.on_event("startup")
async def _start_feature_arms_loop():
    _asyncio.create_task(_feature_arms_loop())
    print("[FEATURE-ARMS] ✅ CIS feature arms scheduled (feature_arms_daily: cis_ew / cis_follow / cis_contra)")


async def _style_pit_loop():
    """T-067 / S-512:风格指数按时点、在宽宇宙(Binance 现货上市过的全部币)上重算 → style_index_pit_daily;
    覆盖率 → style_pit_coverage_daily;幸存者偏差(两版逐年收益差)写进 loop_attempt.detail。每天一轮,排在风格表头之后。
    判活:`select max(d) from style_index_pit_daily` = 昨天(UTC)。
    """
    await _asyncio.sleep(_boot_delay(1200))
    while True:
        try:
            from src.data.style.pit import run_once as _pit_run
            r = await _pit_run()
            print(f"[STYLE-PIT] {str(r.get('reason'))[:160]}")
            _detail = {k: r.get(k) for k in ("universe", "n_broad", "mcap_rows", "mcap_failed", "index",
                                             "survivorship_gap_cap")}
            await _beat("_style_pit_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_style_pit_loop", "ok" if r.get("ok") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._style_pit_loop")
        except Exception as _e:
            print(f"[STYLE-PIT] ⚠️  pass FAILED: {_e}")
            await _beat("_style_pit_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_style_pit_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._style_pit_loop")
        # S-644:定点 00:30 UTC(深盘 00:10 之后);R-v2 的闸门要等 majors 指数写到昨天才开票。
        # 10-28:00:30 那一轮可能早于风格表头写进昨天的大币市值 ⇒ 昨天的 majors 没出来就 30 分钟后再跑,
        # 不等到明天(10-27 因此停了一天半)。指数每轮重算最近 40 天,重跑是幂等的。
        try:
            from src.data.vector.market_state_writer import _sb_get as _pit_get
            _y = (_dt.datetime.now(_dt.timezone.utc).date() - _dt.timedelta(days=1)).isoformat()
            _rd = await _pit_get("style_index_pit_daily", {"select": "d", "style": "eq.majors", "d": f"eq.{_y}", "limit": "1"})
            _have_y = bool(_rd.ok and _rd.rows)
        except Exception:                                        # noqa: BLE001 — 读不到就按没有,30 分钟后再看
            _have_y = False
        if not _have_y and _dt.datetime.now(_dt.timezone.utc).hour < 23:
            await _asyncio.sleep(1800)
        else:
            await _sleep_until_utc(0, 30)


@app.on_event("startup")
async def _start_style_pit_loop():
    _asyncio.create_task(_style_pit_loop())
    print("[STYLE-PIT] ✅ point-in-time style index scheduled (style_index_pit_daily, broad universe)")


async def _portfolio_layer_loop():
    """组合层 0–1 敞口(T-070 / S-511):读 ① 回放与状态输入,回放 2023 起 + 起点(10-08)后的前向,整条 upsert。
    每 6 小时一轮;① 回放还没到昨天 ⇒ refused(等 ③ 那一轮先写)。评估(含同仓位恒定对照、随机择时分位、今天的旗)
    写进 loop_attempt.detail。判活:`select max(d) from portfolio_layer_daily where arm = 'pl_v2_replay'` = 昨天(UTC)。
    """
    await _asyncio.sleep(_boot_delay(600))
    while True:
        try:
            from src.data.signals.portfolio_layer import run_once as _pl_run
            r = await _pl_run()
            print(f"[PORTFOLIO-LAYER] written={r.get('written')} · {str(r.get('reason'))[:120]}")
            _detail = {"written": r.get("written"), "eval": r.get("eval")}
            await _beat("_portfolio_layer_loop", ok=bool(r.get("ok")) and not r.get("refused"),
                        refused=bool(r.get("refused")), detail=_detail,
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_portfolio_layer_loop",
                "ok" if r.get("ok") and not r.get("refused") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._portfolio_layer_loop")
        except Exception as _e:
            print(f"[PORTFOLIO-LAYER] ⚠️  pass FAILED: {_e}")
            await _beat("_portfolio_layer_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_portfolio_layer_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._portfolio_layer_loop")
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_portfolio_layer_loop():
    _asyncio.create_task(_portfolio_layer_loop())
    print("[PORTFOLIO-LAYER] ✅ portfolio layer scheduled (portfolio_layer_daily: replay since 2023 + forward)")


async def _binance_hf_loop():
    """S-509:Binance 小时线(含主动买量)+ 永续资金费率的续接 —— 两条序列 08-08 一次性导入后从无写入端。
    **每天一轮**(Jazz 09-09:多资产不许反复打免费 API —— 10 个符号 × 2 次请求 / 天,消费方是日频研究特征),
    每个符号从库里自己的最新一行起补;一轮最多补 125 天小时线 / 666 天资金费,补不完的写进 pending。
    判活:`select max(ts) from ohlcv_hourly where symbol='BTC' and source='binance_hist'` 在 26 小时内;
          `select max(funding_time) from funding_history where venue='binance_perp' and symbol='BTC'` 在 32 小时内。
    """
    await _asyncio.sleep(_boot_delay(540))
    while True:
        try:
            from src.data.market.binance_hf_collector import run_once as _hf_run
            r = await _hf_run()
            _h, _f = r.get("hourly") or {}, r.get("funding") or {}
            print(f"[BINANCE-HF] hourly={_h.get('rows_upserted')} funding={_f.get('rows_upserted')} "
                  f"pending={_h.get('pending')}/{_f.get('pending')} · {str(r.get('reason'))[:120]}")
            _detail = {k: {kk: v.get(kk) for kk in ("symbols_ok", "rows_upserted", "pending", "failure_sample")}
                       for k, v in (("hourly", _h), ("funding", _f))}
            await _beat("_binance_hf_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")),
                        detail=_detail, error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_binance_hf_loop",
                "ok" if r.get("ok") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._binance_hf_loop")
        except Exception as _e:
            print(f"[BINANCE-HF] ⚠️  pass FAILED: {_e}")
            await _beat("_binance_hf_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_binance_hf_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._binance_hf_loop")
        # S-536:正式 CIS 在 UTC 收盘后发布,它的输入每天紧跟收盘取(不随部署时刻漂);仍是一天一轮
        await _sleep_until_utc(0, 35)


async def _binance_vision_loop():
    """T-133:Binance 公开历史档(data.binance.vision U 本位永续 metrics)→ deriv_metrics_daily;
    同一轮再取资金费率月档 → funding_history(binance_perp,补到整个 binance_hist 宇宙;loop_attempt 名 `_binance_vision_funding`)。
    每轮最多 6,000 个日档(回补期 10 分钟一轮,补完后每小时一轮):先补各名字最近缺的日子,再轮转往回补到 max(上市日, 2020-09-01)。
    半数以上读不到 ⇒ 整轮拒写(Railway 出口落在美国时可能读不到 —— egress probe 在记)。
    判活:`select max(d) from deriv_metrics_daily where symbol = 'BTC' and n_points > 0` ≥ 前天;
          回补进度:`select count(*) from deriv_metrics_plan where min_d is null or min_d > target_start`。"""
    await _asyncio.sleep(_boot_delay(600))
    while True:
        try:
            from src.data.market.binance_vision import run_once as _bv_run
            r = await _bv_run()
            _detail = {k: r.get(k) for k in ("planned", "rows", "absent", "errors", "error_sample", "oldest", "newest")}
            print(f"[BINANCE-VISION] {'ok' if r.get('ok') else 'refused' if r.get('refused') else 'error'} · "
                  f"{str(r.get('reason'))[:160]}")
            await _beat("_binance_vision_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")),
                        detail=_detail, error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_binance_vision_loop",
                "ok" if r.get("ok") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._binance_vision_loop")
        except Exception as _e:
            print(f"[BINANCE-VISION] ⚠️  pass FAILED: {_e}")
            await _beat("_binance_vision_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_binance_vision_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._binance_vision_loop")
            r = {}
        # S-638 后续:同一族的月档 —— 资金费率补到整个 binance_hist 宇宙(binance_vision_funding.py)。
        # 单独记一个 loop_attempt 名字,metrics 和资金费各自判活,一边坏了不遮另一边。
        # 判活:`select count(*) from funding_vision_plan`(积压,应降到个位数)
        rf: dict = {}
        try:
            from src.data.market.binance_vision_funding import run_once as _bvf_run
            rf = await _bvf_run()
            _fdetail = {k: rf.get(k) for k in ("planned", "backlog", "rows", "absent", "errors", "error_sample",
                                               "oldest", "newest")}
            print(f"[BINANCE-VISION-FUNDING] {'ok' if rf.get('ok') else 'refused' if rf.get('refused') else 'error'} · "
                  f"{str(rf.get('reason'))[:160]}")
            await _record_loop_attempt(
                "_binance_vision_funding",
                "ok" if rf.get("ok") else "refused" if rf.get("refused") else "error",
                reason=str(rf.get("reason"))[:400] if rf.get("reason") else None,
                detail=_fdetail, writer="src.api.main._binance_vision_loop")
        except Exception as _e:
            print(f"[BINANCE-VISION-FUNDING] ⚠️  pass FAILED: {_e}")
            await _record_loop_attempt("_binance_vision_funding", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._binance_vision_loop")
        # S-683:同一族的 1d klines —— Binance U 本位永续**全部** USDT 合约(含之后下架的)→ perp_bv_daily;
        # 然后推进两条做空纸面臂(short_paper)。各记各的 loop_attempt 名字,一边坏了不遮另一边。
        # 判活:`select max(d) from perp_bv_daily` ≥ 前天;`select arm, last_d from short_paper_state` ≥ 前天。
        rk: dict = {}
        for _name, _mod in (("_perp_bv_daily", "src.data.market.perp_bv_daily"), ("_short_paper", "src.data.signals.short_paper")):
            try:
                import importlib as _il
                _r = await _il.import_module(_mod).run_once()
                if _name == "_perp_bv_daily":
                    rk = _r
                _st = "ok" if _r.get("ok") and not _r.get("refused") else "refused" if _r.get("refused") else "error"
                print(f"[{_name.upper().lstrip('_')}] {_st} · {str(_r.get('reason'))[:160]}")
                await _record_loop_attempt(_name, _st, reason=str(_r.get("reason"))[:400] if _r.get("reason") else None,
                                           detail={k: v for k, v in _r.items() if k not in ("ok", "refused", "reason")},
                                           writer="src.api.main._binance_vision_loop")
            except Exception as _e:
                print(f"[{_name.upper().lstrip('_')}] ⚠️  pass FAILED: {_e}")
                await _record_loop_attempt(_name, "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                           writer="src.api.main._binance_vision_loop")
        # S-719(11-05):perp_bv_daily 就是永续序列(R-v2 的 r_tickets_scan / r_tickets_nav 直接读它);BACKFILL_FROM 2019-09-01,
        # 回补整个永续史分轮做,每轮 run_once 的 backlog > 0 时 10 分钟一轮。判活:`select min(d), max(d), count(*) from perp_bv_daily`。
        # 回补期(这一轮把预算用满 = 还有积压)10 分钟一轮,补完后每小时一轮只取新的一天(10-19 首轮:6,000 档 0 失败,美国出口也读得到)
        try:
            from src.data.market.binance_vision import BUDGET as _BV_BUDGET
            from src.data.market.binance_vision_funding import BUDGET as _BVF_BUDGET
        except Exception:
            _BV_BUDGET, _BVF_BUDGET = 6000, 2000
        _backlog = ((r or {}).get("planned", 0) >= _BV_BUDGET or (rf or {}).get("planned", 0) >= _BVF_BUDGET
                    or (rk or {}).get("backlog", 0) > 0)
        await _asyncio.sleep(600 if _backlog else 3600)


async def _social_ingest_loop():
    """外部注意力数据入库(台账 S-628 / S-629;src/data/market/social_ingest.py):Santiment 社交提及(免费档滚动 1 年、
    不含最近 30 天 —— 不存就从窗口里走掉)+ Sharpe mindshare 代币快照(没有代币历史 —— 不每天存就没有前向)。
    10-20 的形状探针(_narrative_probe_loop)完成了它的事,由本循环取代。同一 UTC 日内重启不重复取(Santiment 每月约 1,000 次)。
    判活:`select at, outcome, reason from loop_attempt where loop_name = '_social_ingest_loop' order by at desc limit 3`。"""
    await _asyncio.sleep(_boot_delay(75))
    while True:
        try:
            from src.data.market.social_ingest import run_once as _si_run
            r = await _si_run()
            status, why = r.get("status", "error"), str(r.get("reason", ""))
            print(f"[SOCIAL-INGEST] {status} · {why[:160]}")
            await _beat("_social_ingest_loop", ok=status == "ok", error=None if status == "ok" else why[:200])
            await _record_loop_attempt("_social_ingest_loop", status, reason=why[:400], detail=r.get("detail"),
                                       writer="src.api.main._social_ingest_loop")
        except Exception as _e:
            print(f"[SOCIAL-INGEST] ⚠️  pass FAILED: {_e}")
            await _beat("_social_ingest_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_social_ingest_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._social_ingest_loop")
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_social_ingest_loop():
    _asyncio.create_task(_social_ingest_loop())
    print("[SOCIAL-INGEST] ✅ Santiment social volume + Sharpe mindshare ingest scheduled (6h; once per UTC day)")


async def _r_tickets_paper_loop():
    """交易层 v2 纸面账本(docs/TRADING_LAYER_V2.md):每小时推进到最后一个已收盘的 UTC 日。
    内核 = Postgres 函数 r_tickets_scan(回放与前向同一个;2024 年与研究 SQL 逐笔一致)。数据没到 ⇒ refused,停在前一天。
    判活:`select last_d from r_tickets_state` ≥ 前天。"""
    await _asyncio.sleep(_boot_delay(2100))   # 部署后错开首轮(S-482:同一 30 秒窗口里最多 10 个)
    while True:
        # Jazz ⓪ 的 J 票先推进(在 R-v2 扫描把计划标成 ready 之前,否则主机可能在 J 票建好之前就跑完这一天)
        try:
            from src.data.execution.regime_call import run_j_scan as _j_run
            _j = await _j_run()
            print(f"[J-TICKETS] {_j['status']} · {str(_j.get('reason'))[:160]}")
            await _record_loop_attempt("_j_tickets_scan", _j["status"], reason=str(_j.get("reason"))[:400],
                                       detail=_j.get("detail"), writer="src.api.main._r_tickets_paper_loop")
        except Exception as _je:
            print(f"[J-TICKETS] ⚠️  scan FAILED: {_je}")
            await _record_loop_attempt("_j_tickets_scan", "error", reason=f"{type(_je).__name__}: {str(_je)[:300]}",
                                       writer="src.api.main._r_tickets_paper_loop")
        try:
            from src.data.signals.r_tickets_paper import run_once as _rt_run
            r = await _rt_run()
            # S-665 前向:每张新票打上开票当时的 90 日流通量增长(稀释);打不上不挡 R-v2 本身,写进 detail
            r["detail"] = r.get("detail") if isinstance(r.get("detail"), dict) else {}
            try:
                from src.data.signals.ticket_tags import tag_new_tickets as _tag
                r["detail"]["tags"] = await _tag()
            except Exception as _te:
                r["detail"]["tags"] = {"status": "error", "reason": f"{type(_te).__name__}: {str(_te)[:200]}"}
            # S-690 前向:开票日的规模中性 OI/市值分位(「去掉高杠杆三分之一」纸面臂);同样打不上不挡 R-v2
            try:
                from src.data.signals.oi_leverage import tag_oi_new_tickets as _oitag
                r["detail"]["oi_tags"] = await _oitag()
            except Exception as _oe:
                r["detail"]["oi_tags"] = {"status": "error", "reason": f"{type(_oe).__name__}: {str(_oe)[:200]}"}
            print(f"[R-TICKETS] {r['status']} · {str(r.get('reason'))[:160]}")
            await _beat("_r_tickets_paper_loop", ok=r["status"] == "ok", refused=r["status"] == "refused",
                        detail=r.get("detail"), error=None if r["status"] == "ok" else str(r.get("reason"))[:200])
            await _record_loop_attempt("_r_tickets_paper_loop", r["status"], reason=str(r.get("reason"))[:400],
                                       detail=r.get("detail"), writer="src.api.main._r_tickets_paper_loop")
        except Exception as _e:
            print(f"[R-TICKETS] ⚠️  pass FAILED: {_e}")
            await _beat("_r_tickets_paper_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_r_tickets_paper_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._r_tickets_paper_loop")
        # S-960(Jazz 12-01):v4 纸面前向 —— 去掉单币 200 日线、只留大币红旗;在生产那一轮之后,自己的 try,失败不碰生产
        try:
            from src.data.signals.r_tickets_paper import run_once_v4 as _rt4_run
            r4 = await _rt4_run()
            print(f"[R-TICKETS-V4] {r4['status']} · {str(r4.get('reason'))[:160]}")
            await _record_loop_attempt("_r_tickets_v4_scan", r4["status"], reason=str(r4.get("reason"))[:400],
                                       detail=r4.get("detail"), writer="src.api.main._r_tickets_paper_loop")
        except Exception as _e4:
            print(f"[R-TICKETS-V4] ⚠️  pass FAILED: {_e4}")
            await _record_loop_attempt("_r_tickets_v4_scan", "error", reason=f"{type(_e4).__name__}: {str(_e4)[:300]}",
                                       writer="src.api.main._r_tickets_paper_loop")
        # S-644:每小时的第 45 分 —— 第一次在 00:45 UTC(深盘 00:10、风格指数 00:30 之后),执行器取计划不再随部署漂移
        _now = _dt.datetime.now(_dt.timezone.utc)
        await _sleep_until_utc(_now.hour if _now.minute < 45 else (_now.hour + 1) % 24, 45)


async def _protocol_revenue_loop():
    """协议收入 / 持币人收入的每日快照(S-661 的价值捕获比的前向数据;src/data/market/protocol_revenue.py)。
    DeFiLlama 概览两次请求覆盖全部协议;每天 01:20 UTC(前一天的 24h / 30d 已结)。
    判活:`select max(d) from protocol_revenue_daily` = 昨天;`loop_attempt` 里 `_protocol_revenue_loop`。"""
    await _asyncio.sleep(_boot_delay(2400))
    while True:
        try:
            from src.data.market.protocol_revenue import run_once as _pr_run
            r = await _pr_run()
            print(f"[PROTOCOL-REV] {r['status']} · {str(r.get('reason'))[:160]}")
            await _beat("_protocol_revenue_loop", ok=r["status"] == "ok", refused=r["status"] == "refused",
                        detail=r.get("detail"), error=None if r["status"] == "ok" else str(r.get("reason"))[:200])
            await _record_loop_attempt("_protocol_revenue_loop", r["status"], reason=str(r.get("reason"))[:400],
                                       detail=r.get("detail"), writer="src.api.main._protocol_revenue_loop")
        except Exception as _e:
            print(f"[PROTOCOL-REV] ⚠️  pass FAILED: {_e}")
            await _beat("_protocol_revenue_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_protocol_revenue_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._protocol_revenue_loop")
        await _sleep_until_utc(1, 20)


@app.on_event("startup")
async def _start_protocol_revenue_loop():
    _asyncio.create_task(_protocol_revenue_loop())
    print("[PROTOCOL-REV] ✅ DeFiLlama revenue / holders-revenue daily snapshot scheduled (01:20 UTC)")


@app.on_event("startup")
async def _start_r_tickets_paper_loop():
    _asyncio.create_task(_r_tickets_paper_loop())
    print("[R-TICKETS] ✅ trading layer v2 paper book scheduled (r_tickets_scan, hourly)")


async def _executor_host_watch_loop():
    """真钱腿的心跳看门(10-28,lane-a 交叉复核报:主机从 10-26 21:42 UTC 起没有任何回报,而 health-summary 一直 healthy)。
    主机每小时 POST /internal/executor/report 一次心跳,写进 loop_attempt(loop_name = executor_host)。这里每小时看一次
    最新那一行:2 小时内有 ⇒ beat ok;没有 ⇒ beat 失败,并在「有 → 没有」「没有 → 有」翻转时各发一次 Telegram。
    主机那一边的事(进程、网络、令牌)这里看不到,只负责让沉默响起来。
    判活:`loop_beat` 里 `_executor_host_watch_loop`(liveness 里是 marker,3 小时没 ok ⇒ critical)。"""
    await _asyncio.sleep(_boot_delay(6000))
    _was_fresh, _since = None, 0
    while True:
        try:
            from src.data.vector.market_state_writer import _sb_get as _ew_get
            _rd = await _ew_get("loop_attempt", {"select": "at,outcome", "loop_name": "eq.executor_host",
                                                 "order": "at.desc", "limit": "1"})
            if not _rd.ok:
                raise RuntimeError(f"loop_attempt 读不到:{_rd.reason}")
            _last = (_rd.rows or [{}])[0].get("at")
            _age_h = ((_dt.datetime.now(_dt.timezone.utc) - _dt.datetime.fromisoformat(str(_last).replace("Z", "+00:00")))
                      .total_seconds() / 3600) if _last else None
            _fresh = _age_h is not None and _age_h <= 2.0
            _why = None if _fresh else (f"执行主机 {_age_h:.1f} 小时没有回报(最后一次 {_last})" if _age_h is not None
                                       else "执行主机从没回报过")
            await _beat("_executor_host_watch_loop", ok=_fresh, error=_why,
                        detail={"last_report_at": _last, "age_h": round(_age_h, 2) if _age_h is not None else None})
            # 10-29(lane-a 复核):只在翻转时响一次 ⇒ 10-26 起沉默 62 小时只响了一声。没回报期间每 6 小时再响,带真实时长。
            _since = 0 if _fresh or _was_fresh is not False else _since + 1
            if (_was_fresh is not None and _fresh != _was_fresh or (_was_fresh is None and not _fresh)
                    or (not _fresh and _since and _since % 6 == 0)):
                from src.api.notify import notify_telegram
                await notify_telegram(f"[executor watch] {'主机恢复回报' if _fresh else _why} —— 真钱腿请查东京主机")
            _was_fresh = _fresh
        except Exception as _e:
            print(f"[EXEC-WATCH] ⚠️  pass FAILED: {_e}")
            await _beat("_executor_host_watch_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
        await _asyncio.sleep(3600)


async def _portfolio_targets_loop():
    """组合层目标表(Jazz 10-29,`src/data/execution/portfolio_targets.py`):每小时醒一次,今天的目标没写就写(写一次不改)。
    执行器读的是同一个函数(计划里的 `portfolio`),这张表是它的记录。
    判活:`select d, sleeve, target_usd, executable from portfolio_targets_daily order by d desc, sleeve limit 6`。"""
    await _asyncio.sleep(_boot_delay(700))
    while True:
        try:
            from src.data.execution.portfolio_targets import write_today as _pt_write
            r = await _pt_write()
            print(f"[PORTFOLIO] {r}")
            await _beat("_portfolio_targets_loop", ok=bool(r.get("ok")), detail=r,
                        error=None if r.get("ok") else str(r.get("why"))[:200])
            if r.get("written") or not r.get("ok"):
                await _record_loop_attempt("_portfolio_targets_loop", "ok" if r.get("ok") else "error",
                                           reason=str(r.get("why") or "")[:400] or None, detail=r,
                                           writer="src.api.main._portfolio_targets_loop")
        except Exception as _e:
            print(f"[PORTFOLIO] ⚠️  pass FAILED: {_e}")
            await _beat("_portfolio_targets_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_portfolio_targets_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._portfolio_targets_loop")
        await _asyncio.sleep(_secs_until_utc_or(0, 4, 3600))   # 11-02:00:04 写当天目标(快照 00:02 之后)


# S-698 的一次性修复循环 `_binance_hist_repair_loop` 10-30 17:35 UTC 退役:262 个标的全部做完并核过(10/10 现货)。
# 模块 `market/binance_hist_repair.py` 留着 —— `perp_only_symbols()` 还被面板读取方用。


@app.on_event("startup")
async def _start_portfolio_targets_loop():
    _asyncio.create_task(_portfolio_targets_loop())
    print("[PORTFOLIO] ✅ T25 live target table scheduled (portfolio_targets_daily, hourly check, write once a day)")


async def _live_account_loop():
    """P1 真钱账户每日快照(`src/data/accounting/live_account.py`):每小时醒,完成了、还没写的 UTC 日补写一行(写一次不改)。
    来源是东京主机的心跳;出入金读 HL 公开账本。进 forward_anchor_daily(T+2)。
    判活:`select d, equity_usd, nav, account_mode, note from live_account_daily order by d desc limit 3`(UTC 01:00 后应有昨天)。"""
    await _asyncio.sleep(_boot_delay(720))
    while True:
        try:
            from src.data.accounting.live_account import run_once as _la_run
            r = await _la_run()
            print(f"[LIVE-ACCT] {str(r)[:300]}")
            await _beat("_live_account_loop", ok=bool(r.get("ok")), detail=r,
                        error=None if r.get("ok") else str(r.get("why"))[:200])
            if r.get("written") or r.get("skipped") or not r.get("ok"):
                await _record_loop_attempt("_live_account_loop", "ok" if r.get("ok") else "error",
                                           reason=str(r.get("why") or "")[:400] or None, detail=r,
                                           writer="src.api.main._live_account_loop")
            try:                                   # 11-12:投机仓(手动交易的 HL 子账户)记分账,同一轮;没配地址 ⇒ 跳过,失败不挡上面
                from src.data.accounting.spec_account import run_once as _sp_run
                _sp = await _sp_run()
                if not _sp.get("skipped"):
                    await _record_loop_attempt("_spec_account", "ok" if _sp.get("ok") else "error", reason=str(_sp.get("why") or "")[:300] or None,
                                               detail={k: _sp.get(k) for k in ("written", "ret", "nav", "n_reads")}, writer="src.data.accounting.spec_account")
            except Exception as _e2:
                await _record_loop_attempt("_spec_account", "error", reason=f"{type(_e2).__name__}: {str(_e2)[:300]}", writer="src.data.accounting.spec_account")
            try:                                   # 12-04:系统子账(主账户里有 Jazz 的手动交易;系统按自己的子账下单),同一轮、失败不挡上面
                from src.data.accounting.system_account import run_once as _sa_run
                _sa = await _sa_run()
                await _record_loop_attempt("_system_account", "ok" if _sa.get("ok") else "error", reason=str(_sa.get("why") or "")[:300] or None,
                                           detail={k: _sa.get(k) for k in ("written", "last_d", "equity_usd", "manual_equity_usd", "n_system_fills")},
                                           writer="src.data.accounting.system_account")
            except Exception as _e3:
                await _record_loop_attempt("_system_account", "error", reason=f"{type(_e3).__name__}: {str(_e3)[:300]}", writer="src.data.accounting.system_account")
        except Exception as _e:
            print(f"[LIVE-ACCT] ⚠️  pass FAILED: {_e}")
            await _beat("_live_account_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_live_account_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._live_account_loop")
        # 11-02:收盘后 00:02 UTC 先写一次 —— 主机 00:05 起取计划,资本 / 出入金要看得到昨天(原来每小时漂,00:11 才落)
        await _asyncio.sleep(_secs_until_utc_or(0, 2, 3600))


@app.on_event("startup")
async def _start_live_account_loop():
    _asyncio.create_task(_live_account_loop())
    print("[LIVE-ACCT] ✅ real-money account daily snapshot scheduled (live_account_daily, hourly check)")


async def _exec_quality_loop():
    """执行质量日表(`src/data/execution/exec_quality.py`):每本执行账每天一行 + 累计行 —— fill_log 的第一个消费者(10-30)。
    每小时重算最近 7 天(幂等);进 forward_anchor_daily。
    判活:`select d, sleeve, span, n_intents, fill_rate, mean_slippage_bps from execution_quality_daily order by d desc limit 10`。"""
    await _asyncio.sleep(_boot_delay(780))
    while True:
        try:
            from src.data.execution.exec_quality import run_once as _eq_run
            r = await _eq_run()
            print(f"[EXEC-Q] {str(r)[:300]}")
            await _beat("_exec_quality_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")), detail=r,
                        error=None if r.get("ok") else str(r.get("why"))[:200])
            await _record_loop_attempt("_exec_quality_loop", "refused" if r.get("refused") else ("ok" if r.get("ok") else "error"),
                                       reason=str(r.get("why") or "")[:400] or None, detail=r,
                                       writer="src.api.main._exec_quality_loop")
        except Exception as _e:
            print(f"[EXEC-Q] ⚠️  pass FAILED: {_e}")
            await _beat("_exec_quality_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_exec_quality_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._exec_quality_loop")
        await _asyncio.sleep(3600)


async def _mcap_deepen_loop():
    """S-700 数据补齐(`src/data/market/mcap_deepen.py`):asset_mcap_daily 往前补到 2018-12 + 接上 ① 历史上的死币(EOS / LUNA / BSV …)。
    每币一次 CoinGecko 请求、间隔 2.5 秒;每轮最多 12 分钟;做过的按版本记在 loop_attempt(detail.done)。全做完只是空转。
    判活:`select detail->'done', detail->'remaining' from loop_attempt where loop_name = '_mcap_deepen_loop' order by at desc limit 1`。"""
    await _asyncio.sleep(_boot_delay(800))
    while True:
        r: dict = {}
        try:
            from src.data.market.mcap_deepen import run_once as _md_run
            r = await _md_run()
            print(f"[MCAP-DEEPEN] {str(r)[:300]}")
            await _beat("_mcap_deepen_loop", ok=bool(r.get("ok")), detail={k: r.get(k) for k in ("v", "remaining", "already_done", "n_jobs", "elapsed_s")},
                        error=None if r.get("ok") else "某个名字写入失败")
            if r.get("done") or not r.get("ok"):
                await _record_loop_attempt("_mcap_deepen_loop", "ok" if r.get("ok") else "error", detail=r,
                                           writer="src.api.main._mcap_deepen_loop")
        except Exception as _e:
            print(f"[MCAP-DEEPEN] ⚠️  pass FAILED: {_e}")
            await _beat("_mcap_deepen_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_mcap_deepen_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._mcap_deepen_loop")
            r = {}
        await _asyncio.sleep(300 if (r or {}).get("remaining") else 6 * 3600)


async def _coin_mcap_deepen_loop():
    """`cg_coin_mcap_daily` 往前补到 CoinGecko 的第一天(`src/data/market/coin_mcap_deepen.py`;Jazz 11-30「今天可以暴力拉取」)。
    每币一次 CoinGecko 请求(走闸门、不进缓存)、只写现有第一天之前且接缝对得上的日子;每轮最多 12 分钟,有剩就 60 秒后再来,
    做完每 6 小时看一次有没有新进表的浅币。做过的按版本记在 loop_attempt(detail.done)。闸门拒绝 ⇒ 这一轮停,不算做过。
    判活:`select coin_id, min(d) from cg_coin_mcap_daily where coin_id in ('tether','usd-coin','bitcoin') group by 1`(应到 2015 前后);
    `select detail->'remaining' from loop_attempt where loop_name = '_coin_mcap_deepen_loop' order by at desc limit 1`。"""
    await _asyncio.sleep(_boot_delay(820))
    while True:
        r: dict = {}
        try:
            from src.data.market.coin_mcap_deepen import run_once as _cmd_run
            r = await _cmd_run()
            print(f"[COIN-MCAP-DEEPEN] {str({k: r.get(k) for k in ('ok', 'written', 'remaining', 'already_done', 'stopped', 'elapsed_s')})[:300]}")
            _detail = {k: r.get(k) for k in ("v", "done", "written", "notes", "remaining", "already_done", "n_coins", "stopped", "elapsed_s", "reason")}
            await _beat("_coin_mcap_deepen_loop", ok=bool(r.get("ok")), detail={k: r.get(k) for k in ("v", "written", "remaining", "already_done", "stopped")},
                        error=None if r.get("ok") else str(r.get("stopped") or r.get("reason") or "某个币出错")[:200])
            await _record_loop_attempt("_coin_mcap_deepen_loop", "ok" if r.get("ok") else "error",
                                       reason=str(r.get("stopped") or r.get("reason") or "")[:400] or None, detail=_detail,
                                       writer="src.api.main._coin_mcap_deepen_loop")
        except Exception as _e:
            print(f"[COIN-MCAP-DEEPEN] ⚠️  pass FAILED: {_e}")
            await _beat("_coin_mcap_deepen_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_coin_mcap_deepen_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._coin_mcap_deepen_loop")
            r = {}
        if (r or {}).get("stopped"):
            await _asyncio.sleep(900)                       # 闸门 / 上游拒绝:等 15 分钟再试,不追着打
        else:
            await _asyncio.sleep(60 if (r or {}).get("remaining") else 6 * 3600)


@app.on_event("startup")
async def _start_coin_mcap_deepen_loop():
    _asyncio.create_task(_coin_mcap_deepen_loop())
    print("[COIN-MCAP-DEEPEN] ✅ cg_coin_mcap_daily deepening scheduled (paced, checkpointed, gated)")


async def _core_pit_loop():
    """S-700:按时点的 ① 回放臂 `cap_pit24`(`src/data/signals/core_pit.py`)→ core_variants_daily。库函数算,每天整条重算
    (数据补齐在跑,成员会变);前向行由 forward_lock 冻结。每 6 小时一轮,描述表(逐年对幸存者 ① 与 BTC)写进 loop_attempt.detail。
    判活:`select min(d), max(d), count(*) from core_variants_daily where arm = 'cap_pit24'`。"""
    await _asyncio.sleep(_boot_delay(840))
    while True:
        try:
            from src.data.signals.core_pit import run_once as _cp_run
            r = await _cp_run()
            print(f"[CORE-PIT] {str(r)[:300]}")
            await _beat("_core_pit_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")),
                        detail={k: r.get(k) for k in ("written", "reason", "lock")}, error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt("_core_pit_loop", "refused" if r.get("refused") else ("ok" if r.get("ok") else "error"),
                                       reason=str(r.get("reason") or "")[:400] or None, detail=r, writer="src.api.main._core_pit_loop")
        except Exception as _e:
            print(f"[CORE-PIT] ⚠️  pass FAILED: {_e}")
            await _beat("_core_pit_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_core_pit_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._core_pit_loop")
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_core_pit_loop():
    _asyncio.create_task(_core_pit_loop())
    print("[CORE-PIT] ✅ S-700 point-in-time core replay arm scheduled (6h)")


@app.on_event("startup")
async def _start_mcap_deepen_loop():
    _asyncio.create_task(_mcap_deepen_loop())
    print("[MCAP-DEEPEN] ✅ S-700 asset_mcap_daily deepening scheduled (one-shot, checkpointed)")


async def _daily_digest_loop():
    """每日简报(`src/data/ops/daily_digest.py`,Jazz 11-01):UTC 01:00 后一条 Telegram —— 真钱净值 / 当日、三本执行账昨夜轮次、
    执行质量累计、不 ok 的循环、OPEN RISKS 条数。一天一次(以 loop_attempt 当天的 ok 行为准);每 20 分钟看一眼。"""
    await _asyncio.sleep(_boot_delay(300))
    while True:
        try:
            from src.data.ops.daily_digest import run_once as _dd_run
            r = await _dd_run()
            if not r.get("refused"):
                print(f"[DIGEST] {str(r.get('why') or 'sent')[:120]}")
                await _record_loop_attempt("_daily_digest_loop", "ok" if r.get("ok") else "error",
                                           reason=(r.get("why") or "sent")[:400], detail={"text": r.get("text"), "unreadable": r.get("unreadable")},
                                           writer="src.api.main._daily_digest_loop")
            await _beat("_daily_digest_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")),
                        error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[DIGEST] ⚠️  pass FAILED: {_e}")
            await _beat("_daily_digest_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_daily_digest_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._daily_digest_loop")
        await _asyncio.sleep(1200)


async def _dead_host_guard_loop():
    """主机死了的那一段(`src/data/execution/dead_host_guard.py`,11-02):每 10 分钟用 HL 公开接口独立看一次真钱账户 ——
    主机沉默且现货已穿灾难止损线 ⇒ Telegram;永续仓位没有减仓触发单(主机沉默,或连续两轮)⇒ Telegram。不下单。"""
    await _asyncio.sleep(_boot_delay(420))
    while True:
        try:
            from src.data.execution.dead_host_guard import run_once as _dg_run
            r = await _dg_run()
            if r.get("alerts"):
                print(f"[DEAD-GUARD] {r.get('why')}")
                await _record_loop_attempt("_dead_host_guard_loop", "ok" if r.get("ok") else "error", reason=str(r.get("why"))[:400],
                                           detail={k: r.get(k) for k in ("host_age_h", "breaches", "naked", "alerts", "delivered")},
                                           writer="src.api.main._dead_host_guard_loop")
            else:
                await _iteration_result("_dead_host_guard_loop", r)
            await _beat("_dead_host_guard_loop", ok=bool(r.get("ok")), error=None if r.get("ok") else str(r.get("why"))[:200],
                        detail={"host_age_h": r.get("host_age_h"), "alerts": r.get("alerts")})
        except Exception as _e:
            print(f"[DEAD-GUARD] ⚠️  pass FAILED: {_e}")
            await _beat("_dead_host_guard_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_dead_host_guard_loop", _e)
        await _asyncio.sleep(600)


async def _news_feed_loop():
    """新闻流(`src/data/ops/news_feed.py`):每 20 分钟取 RSS + EODHD `/api/news`(一笔多代号,不行就逐个代号)→ 入 feed_items → 相关的发 TELEGRAM_FEED_CHAT_ID(没配 ⇒ 干跑)。CoinGecko 新闻默认不打。"""
    await _asyncio.sleep(_boot_delay(420))
    while True:
        try:
            from src.data.ops.news_feed import run_once as _nf_run
            r = await _nf_run()
            await _iteration_result("_news_feed_loop", r)
            _eo = r.get("eodhd")                                  # S-901:EODHD 这个源单独记一行 —— 失败带原因(状态码 + 正文头一段)
            if _eo and _eo.get("ok"):
                # 成了也记是哪条路成的(一笔多代号 / 逐个代号)和每一笔的状态:11-23 第一轮 ok 了,却读不出原来那种写法到底错在哪
                await _record_loop_attempt("_news_feed_eodhd", "ok", reason=str(_eo.get("why") or "")[:400] or None,
                                           detail={"mode": _eo.get("mode"), "n": _eo.get("n")},
                                           writer="src.api.main._news_feed_loop")
            elif _eo:
                await _iteration_result("_news_feed_eodhd", _eo)
            await _beat("_news_feed_loop", ok=bool(r.get("ok")), error=None if r.get("ok") else str(r.get("why"))[:200],
                        detail={"new": r.get("new"), "posted": r.get("posted"), "dry": r.get("dry"), "llm": r.get("llm"),
                                "unpostable": r.get("unpostable"), "chat": r.get("chat"), "failed_sources": r.get("failed_sources"),
                                "by_source": r.get("by_source"), "eodhd": r.get("eodhd")})
        except Exception as _e:
            print(f"[NEWSFEED] ⚠️  pass FAILED: {_e}")
            await _beat("_news_feed_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_news_feed_loop", _e)
        await _asyncio.sleep(1200)


async def _events_loop():
    """事件库(`src/data/market/events.py`,11-02):每小时 —— feed_items 的新闻、Binance 上 / 下币公告、HL 现货新代币 → `events`。"""
    await _asyncio.sleep(_boot_delay(660))
    while True:
        try:
            from src.data.market.events import run_once as _ev_run
            r = await _ev_run()
            await _iteration_result("_events_loop", r)
            await _beat("_events_loop", ok=bool(r.get("ok")), error=None if r.get("ok") else str(r.get("why"))[:200],
                        detail={"written": r.get("written"), "kinds": r.get("kinds"), "errors": r.get("errors")})
        except Exception as _e:
            print(f"[EVENTS] ⚠️  pass FAILED: {_e}")
            await _beat("_events_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_events_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_events_loop():
    _asyncio.create_task(_events_loop())
    print("[EVENTS] ✅ event store scheduled (hourly)")


async def _market_snapshot_loop():
    """行情快照(`src/data/market/market_snapshot.py`,S-908):每 10 分钟醒一次,`run_once` 自己按 30 分钟节流 —— CMC 两笔(25 个名字的报价 + 全市场)→ 身份核对 → `market_snapshot`(只追加)。宏观脉搏 / `/global` 的 CMC 兜底先读这张表。"""
    await _asyncio.sleep(_boot_delay(480))
    while True:
        try:
            from src.data.market.market_snapshot import run_once as _ms_run
            r = await _ms_run()
            if r.get("ok") and r.get("rejected"):
                # 落了的是对的,但有名字没过身份核对:ok 行带上是谁、为什么(只记 ok 就再也看不见它们)
                await _record_loop_attempt("_market_snapshot_loop", "ok", reason=str(r.get("why") or "")[:400] or None,
                                           detail={"written": r.get("written"), "rejected": r.get("rejected")},
                                           writer="src.api.main._market_snapshot_loop")
            else:
                await _iteration_result("_market_snapshot_loop", r)
            await _beat("_market_snapshot_loop", **_beat_of(r),
                        detail={"written": r.get("written"), "ts": r.get("ts") or r.get("last_ts"), "status": r.get("status"),
                                "close_of": r.get("close_of"),
                                "btc_dominance": r.get("btc_dominance"), "by_identity": r.get("by_identity"),
                                "rejected": r.get("rejected"), "note": r.get("note")})
        except Exception as _e:
            print(f"[SNAPSHOT] ⚠️  pass FAILED: {_e}")
            await _beat("_market_snapshot_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_market_snapshot_loop", _e)
        # 平时 10 分钟一醒;快到 UTC 00:00 时对齐到零点后 15 秒 —— 那一轮取的是前一天的收盘批次(S-909)
        try:
            from src.data.market.market_snapshot import next_wake_s as _ms_wake
            _nap = _ms_wake()
        except Exception:
            _nap = 600
        await _asyncio.sleep(_nap)


@app.on_event("startup")
async def _start_market_snapshot_loop():
    _asyncio.create_task(_market_snapshot_loop())
    print("[SNAPSHOT] ✅ market snapshot scheduled (30 min; CMC quotes + global → market_snapshot)")


async def _issuer_fundamentals_loop():
    """轨道公司季度基本面(`src/data/market/issuer_fundamentals.py`,11-02):SEC EDGAR XBRL,每天看一次、7 天内跑过就跳过。"""
    await _asyncio.sleep(_boot_delay(7200))          # 不急;S-482 的 30 秒窗口里 900–1500 档已经满了
    while True:
        try:
            from src.data.market.issuer_fundamentals import run_once as _if_run
            r = await _if_run()
            await _iteration_result("_issuer_fundamentals_loop", r)
            await _beat("_issuer_fundamentals_loop", **_beat_of(r),
                        detail={"written": r.get("written"), "companies": r.get("companies"), "missing_cik": r.get("missing_cik"),
                                "errors": r.get("errors")})
        except Exception as _e:
            print(f"[ISSUER-FUND] ⚠️  pass FAILED: {_e}")
            await _beat("_issuer_fundamentals_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_issuer_fundamentals_loop", _e)
        await _asyncio.sleep(86400)


@app.on_event("startup")
async def _start_issuer_fundamentals_loop():
    _asyncio.create_task(_issuer_fundamentals_loop())
    print("[ISSUER-FUND] ✅ SEC EDGAR fundamentals scheduled (daily check, weekly fetch)")


async def _exposure_decision_loop():
    """③ 每日决定(`src/data/execution/exposure_decision.py`,11-03):规则敞口 + 基率情景概率 + 三条台账命题 + 发群;
    每小时看一次,昨天那行写过就跳过。"""
    await _asyncio.sleep(_boot_delay(7800))
    while True:
        try:
            from src.data.execution.exposure_decision import run_once as _xd_run
            r = await _xd_run()
            await _iteration_result("_exposure_decision_loop", r)
            await _beat("_exposure_decision_loop", **_beat_of(r),
                        detail={"d": r.get("d"), "exposure": r.get("exposure"), "probs": r.get("probs"), "flag": r.get("flag"),
                                "scenarios": r.get("scenarios"), "posted": r.get("posted")})
        except Exception as _e:
            print(f"[EXPOSURE] ⚠️  pass FAILED: {_e}")
            await _beat("_exposure_decision_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_exposure_decision_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_exposure_decision_loop():
    _asyncio.create_task(_exposure_decision_loop())
    print("[EXPOSURE] ✅ daily ③ decision scheduled (hourly check)")


async def _weekly_letter_loop():
    """周信(`src/data/ops/weekly_letter.py`):每小时看一次,每周一 01:00 UTC 之后上一周那封还没有就生成一封 —— 只存不发。
    12-11:生成函数和手动接口 11-03 就有了,调度者从来没有,`weekly_letters` 一行都没有(规则 5b)。"""
    await _asyncio.sleep(_boot_delay(2400))
    while True:
        try:
            from src.data.ops.weekly_letter import run_once as _wl_run
            r = await _wl_run()
            await _iteration_result("_weekly_letter_loop", r)
            await _beat("_weekly_letter_loop", **_beat_of(r), detail={"week_end": r.get("week_end"), "unreadable": r.get("unreadable")})
        except Exception as _e:
            print(f"[WEEKLY-LETTER] ⚠️  pass FAILED: {_e}")
            await _beat("_weekly_letter_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_weekly_letter_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_weekly_letter_loop():
    _asyncio.create_task(_weekly_letter_loop())
    print("[WEEKLY-LETTER] ✅ weekly letter scheduled (hourly check, Mondays 01:00 UTC)")


async def _decision_record_loop():
    """整体交易升级第 1、2 步(Jazz 12-03):每小时看一次 —— 先写最新数据日的状态概率(`state/state_prob`,S-962;
    校准未过 ⇒ 只作描述),再写同一天的交易决策记录(`execution/decision_record`:⓪ 案卷 + ⓪ 判断 + 状态 + 每个 pod /
    真钱腿的风险台权重与「是谁定的」)。两步各自 try:状态写不出不挡决策记录(它会等到 d + 1 12:00 UTC,然后写明读不到)。"""
    await _asyncio.sleep(_boot_delay(15500))
    while True:
        sp: dict = {}
        try:
            from src.data.state.state_prob import run_once as _sp_run
            sp = await _sp_run()
        except Exception as _e:
            print(f"[DECISION] ⚠️  state_prob FAILED: {_e}")
            sp = {"ok": False, "why": f"state_prob {type(_e).__name__}: {str(_e)[:160]}"}
        try:                                       # 12-06:⓪ 案卷的叙事维(标题按主题计数),先于决策记录;写不出不挡
            from src.data.state.narrative_surge import run_once as _ns_run
            _ns = await _ns_run()
            await _iteration_result("_narrative_surge", {"ok": bool(_ns.get("ok")), "why": _ns.get("why") or
                                                        f"{_ns.get('from')} → {_ns.get('to')}:{_ns.get('written')} 行;暴增 {_ns.get('surges')}"})
        except Exception as _e:
            print(f"[DECISION] ⚠️  narrative_surge FAILED: {_e}")
            await _iteration_error("_narrative_surge", _e)
        try:                                       # 12-07 S-971:⓪ 提醒(系统读数与 Jazz 的判断对不上 ⇒ 带签名命令的提醒;不动钱)
            from src.data.execution.zero_prompt import run_once as _zp_run
            _zp = await _zp_run()
            await _iteration_result("_zero_prompt", {"ok": bool(_zp.get("ok")), "why": _zp.get("why") or
                                                     f"{_zp.get('d')}:发出 {_zp.get('sent')} 条 {_zp.get('kinds')}"})
        except Exception as _e:
            print(f"[DECISION] ⚠️  zero_prompt FAILED: {_e}")
            await _iteration_error("_zero_prompt", _e)
        try:
            from src.data.execution.decision_record import run_once as _dr_run
            r = await _dr_run()
            if not sp.get("ok"):
                r = {**r, "ok": False, "why": f"{sp.get('why')}(决策记录:{r.get('why') or r.get('d')})"}
            await _iteration_result("_decision_record_loop", r)
            await _beat("_decision_record_loop", **_beat_of(r),
                        detail={"d": r.get("d"), "pods": r.get("pods"), "zero_call": r.get("zero_call"), "notes": r.get("notes"),
                                "state_prob": {k: sp.get(k) for k in ("d", "written", "status", "calibration", "crypto_core_20")}})
        except Exception as _e:
            print(f"[DECISION] ⚠️  pass FAILED: {_e}")
            await _beat("_decision_record_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_decision_record_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_decision_record_loop():
    _asyncio.create_task(_decision_record_loop())
    print("[DECISION] ✅ state probability + daily decision record scheduled (hourly check)")


async def _deribit_vol_loop():
    """Deribit DVOL 日线(`src/data/market/deribit_vol.py`,11-03):第一轮 2021-03 起回填,之后每 6 小时补最近 10 天。"""
    await _asyncio.sleep(_boot_delay(8400))
    while True:
        try:
            from src.data.market.deribit_vol import run_once as _dv_run
            r = await _dv_run()
            await _iteration_result("_deribit_vol_loop", r)
            await _beat("_deribit_vol_loop", ok=bool(r.get("ok")), error=None if r.get("ok") else str(r.get("why"))[:200],
                        detail={"written": r.get("written"), "backfill": r.get("backfill"), "errors": r.get("errors")})
        except Exception as _e:
            print(f"[DVOL] ⚠️  pass FAILED: {_e}")
            await _beat("_deribit_vol_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_deribit_vol_loop", _e)
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_deribit_vol_loop():
    _asyncio.create_task(_deribit_vol_loop())
    print("[DVOL] ✅ Deribit DVOL scheduled (6h)")


async def _treatment_loop():
    """小股东待遇日表(`src/data/entity/treatment.py`,11-03):每小时看一次,昨天那批写过就跳。"""
    await _asyncio.sleep(_boot_delay(9000))
    while True:
        try:
            from src.data.entity.treatment import run_once as _tr_run
            r = await _tr_run()
            await _iteration_result("_treatment_loop", r)
            await _beat("_treatment_loop", **_beat_of(r),
                        detail={"d": r.get("d"), "written": r.get("written"), "with_share": r.get("with_share")})
        except Exception as _e:
            print(f"[TREATMENT] ⚠️  pass FAILED: {_e}")
            await _beat("_treatment_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_treatment_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_treatment_loop():
    _asyncio.create_task(_treatment_loop())
    print("[TREATMENT] ✅ minority-holder treatment daily scheduled (hourly check)")


async def _treatment_tilt_loop():
    """② 小股东待遇倾斜的前向记录(S-711,`src/data/signals/treatment_tilt.py`):每小时一次,从起点整条重算、整条 upsert。"""
    await _asyncio.sleep(_boot_delay(9600))
    while True:
        try:
            from src.data.signals.treatment_tilt import run_once as _tr_run
            r = await _tr_run()
            await _iteration_result("_treatment_tilt_loop", {**r, "ok": bool(r.get("ok")), "refused": bool(r.get("refused")),
                                                             "why": r.get("reason")})
            await _beat("_treatment_tilt_loop", ok=bool(r.get("ok")) and not r.get("refused"), refused=bool(r.get("refused")),
                        detail={"written": r.get("written"), "nav": r.get("nav"), "classes": r.get("classes")},
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
        except Exception as _e:
            print(f"[TREAT-TILT] ⚠️  pass FAILED: {_e}")
            await _beat("_treatment_tilt_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_treatment_tilt_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_treatment_tilt_loop():
    _asyncio.create_task(_treatment_tilt_loop())
    print("[TREAT-TILT] ✅ treatment tilt forward book scheduled (hourly)")


async def _hl_funding_hourly_loop():
    """HL 已实现小时资金费率(S-733,`src/data/market/hl_funding_hourly.py`):每小时一轮,从各名的 last_t 往后翻页;回填 2023-05 起,每轮最多 400 页。"""
    await _asyncio.sleep(_boot_delay(12300))
    while True:
        try:
            from src.data.market.hl_funding_hourly import run_once as _hf_run
            r = await _hf_run()
            await _iteration_result("_hl_funding_hourly_loop", {**r, "ok": bool(r.get("ok")), "why": r.get("why")})
            await _beat("_hl_funding_hourly_loop", ok=bool(r.get("ok")),
                        detail={"written": r.get("written"), "pages": r.get("pages"), "behind": r.get("behind")},
                        error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[HL-FUNDING] ⚠️  pass FAILED: {_e}")
            await _beat("_hl_funding_hourly_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_hl_funding_hourly_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_hl_funding_hourly_loop():
    _asyncio.create_task(_hl_funding_hourly_loop())
    print("[HL-FUNDING] ✅ HL realized hourly funding collector scheduled (hourly)")


async def _carry_hl_loop():
    """④ 资金费套息纸面前向账(S-733,`src/data/signals/carry_hl.py`):每小时一次,从起点整条重算、整条 upsert;费率没回填到昨天 ⇒ refused。"""
    await _asyncio.sleep(_boot_delay(12600))
    while True:
        try:
            from src.data.signals.carry_hl import run_once as _carry_run
            r = await _carry_run()
            await _iteration_result("_carry_hl_loop", {**r, "ok": bool(r.get("ok")), "refused": bool(r.get("refused")), "why": r.get("why")})
            await _beat("_carry_hl_loop", ok=bool(r.get("ok")) and not r.get("refused"), refused=bool(r.get("refused")),
                        detail={"written": r.get("written"), "nav": r.get("nav")},
                        error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[CARRY-HL] ⚠️  pass FAILED: {_e}")
            await _beat("_carry_hl_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_carry_hl_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_carry_hl_loop():
    _asyncio.create_task(_carry_hl_loop())
    print("[CARRY-HL] ✅ ④ HL funding carry paper book scheduled (hourly)")


async def _text_vectors_loop():
    """VDB 文字空间(`src/data/vector/text_vectors.py`):每小时一轮,把还没嵌的新闻 / 事件标题送 MiniMax 嵌入、写 text_vectors。"""
    await _asyncio.sleep(_boot_delay(12900))
    while True:
        try:
            from src.data.vector.text_vectors import run_once as _tv_run
            r = await _tv_run()
            await _iteration_result("_text_vectors_loop", {**r, "ok": bool(r.get("ok")), "refused": bool(r.get("refused")), "why": r.get("why")})
            await _beat("_text_vectors_loop", ok=bool(r.get("ok")) and not r.get("refused"), refused=bool(r.get("refused")),
                        detail={"written": r.get("written"), "dim": r.get("dim")},
                        error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[TEXT-VEC] ⚠️  pass FAILED: {_e}")
            await _beat("_text_vectors_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_text_vectors_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_text_vectors_loop():
    _asyncio.create_task(_text_vectors_loop())
    print("[TEXT-VEC] ✅ text vector space (MiniMax embeddings) scheduled (hourly)")


async def _prediction_markets_loop():
    """预测市场先验(`src/data/market/prediction_markets.py`):每小时一轮,Polymarket 三个标签各一页 → prediction_markets(当天覆盖)。"""
    await _asyncio.sleep(_boot_delay(13200))
    while True:
        try:
            from src.data.market.prediction_markets import run_once as _pm_run
            r = await _pm_run()
            await _iteration_result("_prediction_markets_loop", {**r, "ok": bool(r.get("ok")), "refused": bool(r.get("refused")), "why": r.get("why")})
            await _beat("_prediction_markets_loop", ok=bool(r.get("ok")) and not r.get("refused"), refused=bool(r.get("refused")),
                        detail={"written": r.get("written")}, error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[PRED-MKT] ⚠️  pass FAILED: {_e}")
            await _beat("_prediction_markets_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_prediction_markets_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_prediction_markets_loop():
    _asyncio.create_task(_prediction_markets_loop())
    print("[PRED-MKT] ✅ prediction-market priors scheduled (hourly)")


async def _options_surface_loop():
    """期权面 + 对冲价格(`src/data/market/options_surface.py`):每小时一轮,Deribit 每币一次批量请求 → options_surface_daily(当天覆盖)。"""
    await _asyncio.sleep(_boot_delay(13500))
    while True:
        try:
            from src.data.market.options_surface import run_once as _os_run
            r = await _os_run()
            await _iteration_result("_options_surface_loop", {**r, "ok": bool(r.get("ok")), "refused": bool(r.get("refused")), "why": r.get("why")})
            await _beat("_options_surface_loop", ok=bool(r.get("ok")) and not r.get("refused"), refused=bool(r.get("refused")),
                        detail={"written": r.get("written")}, error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[OPT-SURF] ⚠️  pass FAILED: {_e}")
            await _beat("_options_surface_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_options_surface_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_options_surface_loop():
    _asyncio.create_task(_options_surface_loop())
    print("[OPT-SURF] ✅ Deribit option surface + hedge prices scheduled (hourly)")


async def _stablecoin_issuers_loop():
    """稳定币按发行方的流通量(`src/data/market/stablecoin_issuers.py`):每 6 小时一轮,DeFiLlama 每个发行方一次请求;首轮整段回填。"""
    await _asyncio.sleep(_boot_delay(13800))
    while True:
        try:
            from src.data.market.stablecoin_issuers import run_once as _sc_run
            r = await _sc_run()
            await _iteration_result("_stablecoin_issuers_loop", {**r, "ok": bool(r.get("ok")), "why": r.get("why")})
            await _beat("_stablecoin_issuers_loop", ok=bool(r.get("ok")), detail={"written": r.get("written"), "full": r.get("full")},
                        error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[STABLE-ISS] ⚠️  pass FAILED: {_e}")
            await _beat("_stablecoin_issuers_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_stablecoin_issuers_loop", _e)
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_stablecoin_issuers_loop():
    _asyncio.create_task(_stablecoin_issuers_loop())
    print("[STABLE-ISS] ✅ stablecoin supply by issuer scheduled (6-hourly)")


async def _state_map_loop():
    """S-737 前向记录(`src/data/state/state_map.py`):每 6 小时一轮,冻结 k-means 给当天状态打标;S5 的日子记保护性多头纸面票。"""
    await _asyncio.sleep(_boot_delay(14100))
    while True:
        try:
            from src.data.state.state_map import run_once as _smap_run
            r = await _smap_run()
            await _iteration_result("_state_map_loop", {**r, "ok": bool(r.get("ok")), "refused": bool(r.get("refused")), "why": r.get("why")})
            await _beat("_state_map_loop", ok=bool(r.get("ok")) and not r.get("refused"), refused=bool(r.get("refused")),
                        detail={"state": r.get("state"), "opened": r.get("opened")}, error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[STATE-MAP] ⚠️  pass FAILED: {_e}")
            await _beat("_state_map_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_state_map_loop", _e)
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_state_map_loop():
    _asyncio.create_task(_state_map_loop())
    print("[STATE-MAP] ✅ frozen state map + S5 protected-long paper tickets scheduled (6-hourly)")


async def _cex_reserves_loop():
    """交易所储备 / 净流入 / 杠杆(`src/data/market/cex_reserves.py`):每 6 小时一轮,DeFiLlama /cexs 一次请求;当天覆盖。"""
    await _asyncio.sleep(_boot_delay(14400))
    while True:
        try:
            from src.data.market.cex_reserves import run_once as _cex_run
            r = await _cex_run()
            await _iteration_result("_cex_reserves_loop", {**r, "ok": bool(r.get("ok")), "refused": bool(r.get("refused")), "why": r.get("why")})
            await _beat("_cex_reserves_loop", ok=bool(r.get("ok")) and not r.get("refused"), refused=bool(r.get("refused")),
                        detail={"written": r.get("written")}, error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[CEX-RES] ⚠️  pass FAILED: {_e}")
            await _beat("_cex_reserves_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_cex_reserves_loop", _e)
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_cex_reserves_loop():
    _asyncio.create_task(_cex_reserves_loop())
    print("[CEX-RES] ✅ exchange reserves / flows / leverage scheduled (6-hourly)")


async def _political_intensity_loop():
    """政治 / 地缘强度 + 市场叙事(`src/data/market/political_intensity.py`):每 20 分钟看一次(S-863)—— GPR 日表 12 小时取一次;GDELT 被限速就收工(一轮最多 3 次请求),通了一轮最多取 `GDELT_PER_ROUND` 条(轮转;没有行的首次取整段 2017 →)。"""
    await _asyncio.sleep(_boot_delay(14700))
    while True:
        try:
            from src.data.market.political_intensity import run_once as _pol_run
            r = await _pol_run()
            await _iteration_result("_political_intensity_loop", {**r, "ok": bool(r.get("ok")), "why": r.get("why")})
            await _beat("_political_intensity_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")),      # 被源限速 = refused,不是坏了(11-14)
                        detail={"gpr": r.get("gpr"), "gdelt": r.get("gdelt"), "throttled": r.get("throttled"), "behind": r.get("behind")},
                        error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[POLITICAL] ⚠️  pass FAILED: {_e}")
            await _beat("_political_intensity_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_political_intensity_loop", _e)
        from src.data.market.political_intensity import GDELT_TICK_S as _pol_tick
        await _asyncio.sleep(_pol_tick)               # S-863:20 分钟看一次 —— 限速按出口 IP、什么时候通是碰运气;通了一轮最多取 6 条


@app.on_event("startup")
async def _start_political_intensity_loop():
    _asyncio.create_task(_political_intensity_loop())
    print("[POLITICAL] ✅ GPR + GDELT political intensity / narratives scheduled (every 20 min; GPR 12-hourly)")


async def _derivatives_market_loop():
    """全市场永续持仓 / 基差(`src/data/market/derivatives_market.py`,CoinGecko Analyst /derivatives 一次请求):每 6 小时一轮。"""
    await _asyncio.sleep(_boot_delay(15000))
    while True:
        try:
            from src.data.market.derivatives_market import run_once as _dm_run
            r = await _dm_run()
            await _iteration_result("_derivatives_market_loop", {**r, "ok": bool(r.get("ok")), "refused": bool(r.get("refused")), "why": r.get("why")})
            await _beat("_derivatives_market_loop", ok=bool(r.get("ok")) and not r.get("refused"), refused=bool(r.get("refused")),
                        detail={"written": r.get("written")}, error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[DERIV-MKT] ⚠️  pass FAILED: {_e}")
            await _beat("_derivatives_market_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_derivatives_market_loop", _e)
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_derivatives_market_loop():
    _asyncio.create_task(_derivatives_market_loop())
    print("[DERIV-MKT] ✅ market-wide perp OI / basis (CoinGecko /derivatives) scheduled (6-hourly)")


async def _exchange_volume_loop():
    """各场所日成交量(`src/data/market/exchange_volume.py`,CoinGecko Analyst,BTC 计价,2021 起回填):有积压时每小时一轮,补齐后每 6 小时。"""
    await _asyncio.sleep(_boot_delay(15150))
    while True:
        r = {}
        try:
            from src.data.market.exchange_volume import run_once as _ev_run
            r = await _ev_run()
            await _iteration_result("_exchange_volume_loop", {**r, "ok": bool(r.get("ok")), "refused": bool(r.get("refused")), "why": r.get("why")})
            await _beat("_exchange_volume_loop", ok=bool(r.get("ok")) and not r.get("refused"), refused=bool(r.get("refused")),
                        detail={"calls": r.get("calls"), "written": r.get("written"), "backlog": r.get("backlog")},
                        error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[EX-VOL] ⚠️  pass FAILED: {_e}")
            await _beat("_exchange_volume_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_exchange_volume_loop", _e)
        await _asyncio.sleep(3600 if r.get("backlog") else 6 * 3600)


@app.on_event("startup")
async def _start_exchange_volume_loop():
    _asyncio.create_task(_exchange_volume_loop())
    print("[EX-VOL] ✅ per-venue daily volume (CoinGecko volume_chart/range) scheduled")


async def _token_holders_loop():
    """代币持有人数历史(`src/data/market/token_holders.py`,CoinGecko Analyst holders_chart,本链):有积压每小时,补齐后每 6 小时。"""
    await _asyncio.sleep(_boot_delay(15200))
    while True:
        r = {}
        try:
            from src.data.market.token_holders import run_once as _th_run
            r = await _th_run()
            await _iteration_result("_token_holders_loop", {**r, "ok": bool(r.get("ok")), "refused": bool(r.get("refused")), "why": r.get("why")})
            await _beat("_token_holders_loop", ok=bool(r.get("ok")) and not r.get("refused"), refused=bool(r.get("refused")),
                        detail={"calls": r.get("calls"), "written": r.get("written"), "in_scope": r.get("in_scope")},
                        error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[HOLDERS] ⚠️  pass FAILED: {_e}")
            await _beat("_token_holders_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_token_holders_loop", _e)
        await _asyncio.sleep(3600 if r.get("backlog") else 6 * 3600)


@app.on_event("startup")
async def _start_token_holders_loop():
    _asyncio.create_task(_token_holders_loop())
    print("[HOLDERS] ✅ token holder-count history (CoinGecko holders_chart) scheduled")


async def _cg_supply_loop():
    """供给拆分 + 新币(`src/data/market/cg_supply.py`,CoinGecko Analyst supply_breakdown / list/new):每 12 小时一轮(当天覆盖)。"""
    await _asyncio.sleep(_boot_delay(15250))
    while True:
        try:
            from src.data.market.cg_supply import run_once as _cs_run
            from src.data.market.cg_categories import run_once as _cc_run
            r = await _cs_run()
            rc = await _cc_run()                                          # 分类快照(ephemeral → persisted),同一轮
            r = {**r, "categories": rc.get("written"), "ok": bool(r.get("ok")) and bool(rc.get("ok")),
                 "why": f"{r.get('why')} · 分类 {rc.get('why')}"}
            await _iteration_result("_cg_supply_loop", {**r, "ok": bool(r.get("ok")), "refused": bool(r.get("refused")), "why": r.get("why")})
            await _beat("_cg_supply_loop", ok=bool(r.get("ok")) and not r.get("refused"), refused=bool(r.get("refused")),
                        detail={"supply_rows": r.get("supply_rows"), "new_coins_seen": r.get("new_coins_seen")},
                        error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[CG-SUPPLY] ⚠️  pass FAILED: {_e}")
            await _beat("_cg_supply_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_cg_supply_loop", _e)
        await _asyncio.sleep(12 * 3600)


@app.on_event("startup")
async def _start_cg_supply_loop():
    _asyncio.create_task(_cg_supply_loop())
    print("[CG-SUPPLY] ✅ supply breakdown + new listings (CoinGecko Analyst) scheduled (12-hourly)")


async def _joint_forecast_loop():
    """S-741 联合模型 v2 前向记分(`src/data/state/joint_forecast.py`;T-263 ✅):每 6 小时一轮,每天一行,预测永不重算;只作 ③ 的描述输入。"""
    await _asyncio.sleep(_boot_delay(15350))
    while True:
        try:
            from src.data.state.joint_forecast import run_once as _jf_run
            r = await _jf_run()
            await _iteration_result("_joint_forecast_loop", {**r, "ok": bool(r.get("ok")), "refused": bool(r.get("refused")), "why": r.get("why")})
            await _beat("_joint_forecast_loop", ok=bool(r.get("ok")) and not r.get("refused"), refused=bool(r.get("refused")),
                        detail={"latest_d": r.get("latest_d"), "z": r.get("z"), "forward_ic": r.get("forward_ic")},
                        error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[JOINT-FC] ⚠️  pass FAILED: {_e}")
            await _beat("_joint_forecast_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_joint_forecast_loop", _e)
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_joint_forecast_loop():
    _asyncio.create_task(_joint_forecast_loop())
    print("[JOINT-FC] ✅ S-741 joint-model forward record scheduled (6-hourly)")


async def _stablecoin_chains_loop():
    """稳定币按链(`src/data/market/stablecoin_chains.py`,DeFiLlama):每 6 小时一次全链快照(20 条登记的链);
    还没有历史的链每轮最多回填 6 条(免费源规则;12-03 S-966 扩链)。"""
    await _asyncio.sleep(_boot_delay(15400))
    while True:
        try:
            from src.data.market.stablecoin_chains import run_once as _scc_run
            r = await _scc_run()
            await _iteration_result("_stablecoin_chains_loop", {**r, "ok": bool(r.get("ok")), "why": r.get("why")})
            await _beat("_stablecoin_chains_loop", ok=bool(r.get("ok")), detail={"written": r.get("written")},
                        error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[STABLE-CHAIN] ⚠️  pass FAILED: {_e}")
            await _beat("_stablecoin_chains_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_stablecoin_chains_loop", _e)
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_stablecoin_chains_loop():
    _asyncio.create_task(_stablecoin_chains_loop())
    print("[STABLE-CHAIN] ✅ stablecoin supply by chain scheduled (6-hourly)")


async def _delisting_watch_loop():
    """S-751 ✅ 落地(`src/data/signals/delisting_watch.py`):Binance 整币下架观察名单 + 前向记录,每 6 小时一轮。"""
    await _asyncio.sleep(_boot_delay(15450))
    while True:
        try:
            from src.data.signals.delisting_watch import run_once as _dw_run
            r = await _dw_run()
            try:                                   # 11-07:上币 / 上永续的前向记录(S-763 / S-758)跟下架同一个节拍
                from src.data.signals.event_watch import run_once as _ew_run
                _ew = await _ew_run()
                r = {**r, "why": f"{r.get('why')} | 上币 / 上永续:{_ew.get('why')}"}
            except Exception as _ee:               # noqa: BLE001 —— 上币记录出错不挡下架名单
                r = {**r, "why": f"{r.get('why')} | 上币 / 上永续出错:{type(_ee).__name__}: {str(_ee)[:120]}"}
            try:                                   # 11-07:S-769 B 的前向记录(社交量尖峰),同一节拍;出错不挡下架名单
                from src.data.signals.attention_watch import run_once as _aw_run
                _aw = await _aw_run()
                r = {**r, "why": f"{r.get('why')} | 注意力尖峰:{_aw.get('why')}"}
            except Exception as _ae:               # noqa: BLE001
                r = {**r, "why": f"{r.get('why')} | 注意力尖峰出错:{type(_ae).__name__}: {str(_ae)[:120]}"}
            try:                                   # 11-08:S-777 / S-781 squeeze 与 flush 的前向记录,一天一次(内核扫全史 ~30 秒);出错不挡下架名单
                from src.data.signals.crowding_watch import run_once as _cw_run
                _cw = await _cw_run()
                r = {**r, "why": f"{r.get('why')} | 拥挤事件:{_cw.get('why')}"}
            except Exception as _ce:               # noqa: BLE001
                r = {**r, "why": f"{r.get('why')} | 拥挤事件出错:{type(_ce).__name__}: {str(_ce)[:120]}"}
            await _iteration_result("_delisting_watch_loop", {**r, "ok": bool(r.get("ok")), "why": r.get("why")})
            await _beat("_delisting_watch_loop", ok=bool(r.get("ok")), detail={"written": r.get("written"), "watch": r.get("watch")},
                        error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[DELIST-WATCH] ⚠️  pass FAILED: {_e}")
            await _beat("_delisting_watch_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_delisting_watch_loop", _e)
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_delisting_watch_loop():
    _asyncio.create_task(_delisting_watch_loop())
    print("[DELIST-WATCH] ✅ Binance delisting watchlist + forward record scheduled (6-hourly)")


async def _retail_flow_loop():
    """散户资金的痕迹(11-07 对手盘族):Upbit KRW 日线 / 市场标签 / 交易公告(`korea_retail.py`)+ 散户投机手续费(`degen_activity.py`,
    一天一次)。每小时。两步互不挡:韩国那步出错,手续费照取;反之亦然。"""
    await _asyncio.sleep(_boot_delay(15470))
    while True:
        try:
            from src.data.market.korea_retail import run_once as _kr_run
            r = await _kr_run()
            try:
                from src.data.market.degen_activity import run_once as _dg_run
                _dg = await _dg_run()
                r = {**r, "degen": {k: _dg.get(k) for k in ("ok", "rows", "protocols", "skipped")},
                     "why": f"{r.get('why')} | 投机手续费:{_dg.get('why')}"}
            except Exception as _de:               # noqa: BLE001 —— 手续费出错不挡韩国那步
                r = {**r, "why": f"{r.get('why')} | 投机手续费出错:{type(_de).__name__}: {str(_de)[:120]}"}
            try:                                   # 11-08:S-771 P 的前向记录(按币韩国溢价),一天一次;出错不挡日线
                from src.data.signals.korea_premium_watch import run_once as _kp_run
                _kp = await _kp_run()
                r = {**r, "why": f"{r.get('why')} | 韩国溢价:{_kp.get('why')}"}
            except Exception as _ke:               # noqa: BLE001
                r = {**r, "why": f"{r.get('why')} | 韩国溢价出错:{type(_ke).__name__}: {str(_ke)[:120]}"}
            await _iteration_result("_retail_flow_loop", {**r, "ok": bool(r.get("ok")), "why": r.get("why")})
            await _beat("_retail_flow_loop", ok=bool(r.get("ok")),
                        detail={"candle_rows": r.get("candle_rows"), "backfill": r.get("backfill"), "notices": r.get("notices"),
                                "degen": r.get("degen")},
                        error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[RETAIL-FLOW] ⚠️  pass FAILED: {_e}")
            await _beat("_retail_flow_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_retail_flow_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_retail_flow_loop():
    _asyncio.create_task(_retail_flow_loop())
    print("[RETAIL-FLOW] ✅ Upbit daily + market flags + notices, degen fees scheduled (hourly)")


async def _feature_matrix_loop():
    """融合特征矩阵(`src/data/state/feature_matrix.py`):每小时并发刷新物化视图 feature_matrix_daily(实时视图 ~3 秒,读者读副本)。"""
    await _asyncio.sleep(_boot_delay(15300))
    while True:
        try:
            from src.data.state.feature_matrix import run_once as _fm_run
            r = await _fm_run()
            await _iteration_result("_feature_matrix_loop", {**r, "ok": bool(r.get("ok")), "why": r.get("why")})
            _fc = (r.get("asset_flow") or {}).get("forecast")
            if isinstance(_fc, dict):          # S-922:按币前向预测单独一条痕迹 —— 拼在上面的 why 里,ok 的那一轮不落表,19 天 0 行没人看见
                await _iteration_result("_asset_flow_forecast", _fc)
            await _beat("_feature_matrix_loop", ok=bool(r.get("ok")), detail={"rows": r.get("rows"), "keys": r.get("keys")},
                        error=None if r.get("ok") else str(r.get("why"))[:200])
        except Exception as _e:
            print(f"[FEAT-MATRIX] ⚠️  pass FAILED: {_e}")
            await _beat("_feature_matrix_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_feature_matrix_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_feature_matrix_loop():
    _asyncio.create_task(_feature_matrix_loop())
    print("[FEAT-MATRIX] ✅ fused feature matrix refresh scheduled (hourly)")


async def _issuer_decisions_loop():
    """发行方 / 决策层(`src/data/entity/issuers.py`,11-04):每 6 小时同步登记表、从基本面 / 事件 / 待遇表派生决策流。"""
    await _asyncio.sleep(_boot_delay(10200))
    while True:
        try:
            from src.data.entity.issuers import run_once as _is_run
            r = await _is_run()
            await _iteration_result("_issuer_decisions_loop", r)
            await _beat("_issuer_decisions_loop", ok=bool(r.get("ok")), error=None if r.get("ok") else str(r.get("why"))[:200],
                        detail={"entities": r.get("entities"), "written": r.get("written"), "kinds": r.get("kinds"), "errors": r.get("errors")})
        except Exception as _e:
            print(f"[ISSUERS] ⚠️  pass FAILED: {_e}")
            await _beat("_issuer_decisions_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_issuer_decisions_loop", _e)
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_issuer_decisions_loop():
    _asyncio.create_task(_issuer_decisions_loop())
    print("[ISSUERS] ✅ entity / decision layer scheduled (6h)")


async def _cycle_vector_loop():
    """⓪ 周期向量(`src/data/state/cycle_vector.py`,11-04):每小时看、昨天那行写过就跳;写时从 2019 整条重算。"""
    await _asyncio.sleep(_boot_delay(10800))
    while True:
        try:
            from src.data.state.cycle_vector import run_once as _cv_run
            r = await _cv_run()
            await _iteration_result("_cycle_vector_loop", r)
            await _beat("_cycle_vector_loop", **_beat_of(r),
                        detail={"d": r.get("d"), "deterioration": r.get("deterioration"), "shift_pct": r.get("shift_pct"), "phase": r.get("phase")})
        except Exception as _e:
            print(f"[CYCLE] ⚠️  pass FAILED: {_e}")
            await _beat("_cycle_vector_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_cycle_vector_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_cycle_vector_loop():
    _asyncio.create_task(_cycle_vector_loop())
    print("[CYCLE] ✅ ⓪ cycle vector scheduled (hourly check)")


async def _state_shift_loop():
    """状态跳档(`src/data/state/state_shift.py`,S-974):每小时看;融合表有了新的一天才算(整条序列在线程里算),
    只写还没写过的日子(首轮整段记 replay,之后每天一行 forward);最新一天键不够就等到 d + 1 12:00 UTC。"""
    await _asyncio.sleep(_boot_delay(11100))
    while True:
        try:
            from src.data.state.state_shift import run_once as _ss_run
            r = await _ss_run()
            await _iteration_result("_state_shift_loop", r)
            await _beat("_state_shift_loop", **_beat_of(r),
                        detail={"d": r.get("d"), "state": r.get("state"), "p5": r.get("p5"), "pc5": r.get("pc5"),
                                "pr5": r.get("pr5"), "written": r.get("written")})
        except Exception as _e:
            print(f"[STATE-SHIFT] ⚠️  pass FAILED: {_e}")
            await _beat("_state_shift_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_state_shift_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_state_shift_loop():
    _asyncio.create_task(_state_shift_loop())
    print("[STATE-SHIFT] ✅ state shifts (S-974) scheduled (hourly check)")


async def _selection_board_loop():
    """② 的挑选力看板(`src/data/evaluation/selection_board.py`,S-977 → 常设):每个信号来源对同日等权加密面板的 30 天超额
    + 固定置换本底分位,每 6 小时重算当天那一行(幂等 upsert;本底在线程里算)。只描述,不进敞口,不对外。
    判活:`select source, "window", n_days, spread_mean, null_pct from selection_board_daily where d = current_date`。"""
    await _asyncio.sleep(_boot_delay(11160))
    while True:
        try:
            from src.data.evaluation.selection_board import run_once as _sb_run
            r = await _sb_run()
            print(f"[SELECTION-BOARD] {str(r.get('why'))[:200]}")
            await _iteration_result("_selection_board_loop", r)
            await _beat("_selection_board_loop", **_beat_of(r), detail={"written": r.get("written"), "resolved_days": r.get("resolved_days")})
        except Exception as _e:
            print(f"[SELECTION-BOARD] ⚠️  pass FAILED: {_e}")
            await _beat("_selection_board_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_selection_board_loop", _e)
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_selection_board_loop():
    _asyncio.create_task(_selection_board_loop())
    print("[SELECTION-BOARD] ✅ selection board (S-977) scheduled (6-hourly)")


async def _nav_chain_loop():
    """账本连续性的常设检查(`src/data/accounting/chain_check.py`,S-979):nav_t = nav_{t-1} × (1 + ret_t) × (1 − cost_t),
    21 本活账最近 7 天逐行看一遍(库函数 `nav_chain_breaks`,一次调用)。断了 ⇒ 这一轮记故障,带断在哪一行;不改任何账。
    每 6 小时一轮。判活:`select at, outcome, reason from loop_attempt where loop_name = '_nav_chain_loop' order by at desc limit 3`;
    人查:`select * from nav_chain_breaks()`。"""
    await _asyncio.sleep(_boot_delay(11220))
    while True:
        try:
            from src.data.accounting.chain_check import run_once as _cc_run
            r = await _cc_run()
            print(f"[NAV-CHAIN] {str(r.get('why'))[:200]}")
            await _record_loop_attempt("_nav_chain_loop", "ok" if r.get("ok") else "error", reason=str(r.get("why"))[:400],
                                       detail={"since": r.get("since"), "n": r.get("n"), "by_table": r.get("by_table"),
                                               "by_kind": r.get("by_kind"), "breaks": r.get("breaks")},
                                       writer="src.api.main._nav_chain_loop")
            await _beat("_nav_chain_loop", **_beat_of(r), detail={"since": r.get("since"), "n": r.get("n")})
        except Exception as _e:
            print(f"[NAV-CHAIN] ⚠️  pass FAILED: {_e}")
            await _beat("_nav_chain_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_nav_chain_loop", _e)
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_nav_chain_loop():
    _asyncio.create_task(_nav_chain_loop())
    print("[NAV-CHAIN] ✅ book continuity check (S-979) scheduled (6-hourly)")


async def _read_posture_loop():
    """读权限姿态的常设检查(`src/data/ops/read_posture.py`,S-983):公开 schema 里没有不开 RLS 的表;匿名实际读得到的对象
    都在 `/lane` 清单或登记的例外里(库函数 `read_posture`,一次调用)。不一致 ⇒ 这一轮记故障并点名;只读,不改任何权限。
    每 24 小时一轮。判活:`select at, outcome, reason from loop_attempt where loop_name = '_read_posture_loop' order by at desc limit 3`。"""
    await _asyncio.sleep(_boot_delay(11280))
    while True:
        try:
            from src.data.ops.read_posture import run_once as _rp_run
            r = await _rp_run()
            print(f"[READ-POSTURE] {str(r.get('why'))[:200]}")
            await _record_loop_attempt("_read_posture_loop", "ok" if r.get("ok") else "error", reason=str(r.get("why"))[:400],
                                       detail={k: r.get(k) for k in ("n_relations", "n_anon_readable", "n_allowlist", "no_rls",
                                                                     "readable_not_in_allowlist", "stale_exceptions",
                                                                     "allowlist_only", "named_reads_7d")},
                                       writer="src.api.main._read_posture_loop")
            await _beat("_read_posture_loop", **_beat_of(r), detail={"n_anon_readable": r.get("n_anon_readable")})
        except Exception as _e:
            print(f"[READ-POSTURE] ⚠️  pass FAILED: {_e}")
            await _beat("_read_posture_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_read_posture_loop", _e)
        await _asyncio.sleep(24 * 3600)


@app.on_event("startup")
async def _start_read_posture_loop():
    _asyncio.create_task(_read_posture_loop())
    print("[READ-POSTURE] ✅ read-posture check (S-983) scheduled (daily)")


async def _boot_gate_loop():
    """重启一次,哪些开机重跑是白跑(`src/api/boot_gate.py`,S-988)—— **只量:不让任何循环少跑一轮。**
    开机后跑一次:登记的每条循环,上一次成功是否晚于它最近一个该跑的时刻、且跑的是同一份代码。回执里是这次开机「白跑」的名单与秒数。
    判活:`select at, build, reason, detail from loop_attempt where loop_name = '_boot_gate_loop' order by at desc limit 1`。"""
    await _asyncio.sleep(_boot_delay(30))
    try:
        from src.api.boot_gate import run_once as _bg_run
        r = await _bg_run()
        await _record_loop_attempt("_boot_gate_loop", "ok" if r.get("ok") else "error", reason=str(r.get("why"))[:400],
                                   detail={k: r.get(k) for k in ("mode", "n", "would_skip", "would_run", "saved_s", "codes") if k in r},
                                   writer="src.api.main._boot_gate_loop")
        await _beat("_boot_gate_loop", ok=bool(r.get("ok")), error=None if r.get("ok") else str(r.get("why"))[:200],
                    detail={"would_skip": len(r.get("would_skip") or []), "saved_s": r.get("saved_s")})
        print(f"[BOOT-GATE] {str(r.get('why'))[:160]}")
    except Exception as _e:
        print(f"[BOOT-GATE] ⚠️  pass FAILED: {_e}")
        await _beat("_boot_gate_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
        await _record_loop_attempt("_boot_gate_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                   writer="src.api.main._boot_gate_loop")


@app.on_event("startup")
async def _start_boot_gate_loop():
    _asyncio.create_task(_boot_gate_loop())
    print("[BOOT-GATE] ✅ restart-cost measurement (S-988) scheduled (once per boot, record only)")


async def _decision_outcomes_loop():
    """决策 → 结果(`src/data/entity/decision_outcomes.py`,11-04):每 6 小时把到期的 7 / 30 / 90 天结果结进 decision_outcomes;只追加。"""
    await _asyncio.sleep(_boot_delay(11400))
    while True:
        try:
            from src.data.entity.decision_outcomes import run_once as _do_run
            r = await _do_run()
            await _iteration_result("_decision_outcomes_loop", r)
            await _beat("_decision_outcomes_loop", **_beat_of(r),
                        detail={"written": r.get("written"), "pending": r.get("pending"), "no_price": r.get("no_price"), "decisions": r.get("decisions")})
        except Exception as _e:
            print(f"[OUTCOMES] ⚠️  pass FAILED: {_e}")
            await _beat("_decision_outcomes_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_decision_outcomes_loop", _e)
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_decision_outcomes_loop():
    _asyncio.create_task(_decision_outcomes_loop())
    print("[OUTCOMES] ✅ decision → outcome settlement scheduled (6h)")


async def _book_vectors_loop():
    """Strategy 空间向量(`src/data/strategy/book_vectors.py`,11-04):每小时看、昨天那行写过就跳;每本前向账本的超额按天气分桶折成稀疏向量。"""
    await _asyncio.sleep(_boot_delay(12000))
    while True:
        try:
            from src.data.strategy.book_vectors import run_once as _bv_run
            r = await _bv_run()
            await _iteration_result("_book_vectors_loop", r)
            await _beat("_book_vectors_loop", **_beat_of(r),
                        detail={"d": r.get("d"), "written": r.get("written"), "skipped": r.get("skipped"), "uncovered": r.get("uncovered")})
        except Exception as _e:
            print(f"[BOOKVEC] ⚠️  pass FAILED: {_e}")
            await _beat("_book_vectors_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_book_vectors_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_book_vectors_loop():
    _asyncio.create_task(_book_vectors_loop())
    print("[BOOKVEC] ✅ strategy-space book vectors scheduled (hourly check)")


async def _window_vectors_loop():
    """时序窗口向量(`src/data/state/window_vectors.py`,11-05):每小时看、昨天那行写过就跳;写时从 2018 整条重算(BTC 60 日路径形状)。
    排在 ③ 每日决定(7800)之前,决定才拿得到昨天的窗口。"""
    await _asyncio.sleep(_boot_delay(7500))
    while True:
        try:
            from src.data.state.window_vectors import run_once as _wv_run
            r = await _wv_run()
            await _iteration_result("_window_vectors_loop", r)
            await _beat("_window_vectors_loop", **_beat_of(r), detail={"d": r.get("d"), "written": r.get("written")})
        except Exception as _e:
            print(f"[WINDOW] ⚠️  pass FAILED: {_e}")
            await _beat("_window_vectors_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_window_vectors_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_window_vectors_loop():
    _asyncio.create_task(_window_vectors_loop())
    print("[WINDOW] ✅ 60-day path window vectors scheduled (hourly check)")


async def _entity_vectors_loop():
    """Entity 空间向量(`src/data/entity/entity_vectors.py`,11-05):每 6 小时把最近三季(首次整段)按发行方折成季度向量;排在决策流(10200)之后。"""
    await _asyncio.sleep(_boot_delay(10500))
    while True:
        try:
            from src.data.entity.entity_vectors import run_once as _ev_run
            r = await _ev_run()
            await _iteration_result("_entity_vectors_loop", r)
            await _beat("_entity_vectors_loop", **_beat_of(r), detail={"written": r.get("written"), "quarters": r.get("quarters"), "full": r.get("full")})
        except Exception as _e:
            print(f"[ENTVEC] ⚠️  pass FAILED: {_e}")
            await _beat("_entity_vectors_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_entity_vectors_loop", _e)
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_entity_vectors_loop():
    _asyncio.create_task(_entity_vectors_loop())
    print("[ENTVEC] ✅ entity-space quarterly vectors scheduled (6h)")


async def _agent_judgment_loop():
    """agent 判断臂(`src/data/execution/agent_judgment.py`,S-725,11-05):每小时看;昨天的 ③ 决定落表后,LLM 读同一份档案写 BTC 30 天三档概率入情景台账。
    排在 ③ 决定(7800)之后;模型不通 ⇒ 记 refused + 原因,当天空着不补。"""
    await _asyncio.sleep(_boot_delay(8100))
    while True:
        try:
            from src.data.execution.agent_judgment import run_once as _aj_run
            r = await _aj_run()
            await _iteration_result("_agent_judgment_loop", r)
            await _beat("_agent_judgment_loop", **_beat_of(r),
                        detail={"d": r.get("d"), "author": r.get("author"), "probs": r.get("probs"), "base": r.get("base"), "why": str(r.get("why"))[:200]})
        except Exception as _e:
            print(f"[AGENT-J] ⚠️  pass FAILED: {_e}")
            await _beat("_agent_judgment_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_agent_judgment_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_agent_judgment_loop():
    _asyncio.create_task(_agent_judgment_loop())
    print("[AGENT-J] ✅ agent judgment arm scheduled (hourly check, S-725)")


async def _loop_stall_loop():
    """事件循环卡顿的记录(`src/api/loop_stall.py`,S-862):每次部署后约 5 分钟和 9 分钟,进程各有 75–175 秒不动 ——
    已经回来的响应来不及收、执行主机拿到 502。看门线程在卡住的当时抓主线程的栈;这里每 20 秒把结束了的卡顿
    写进心跳和 loop_attempt(error + 卡在哪一行)。30 分钟没有卡顿记一条 ok:没有 ok,「没卡」和「没在看」分不出来。"""
    import time as _t
    from src.api import loop_stall as _ls
    _ls.start()
    quiet_since = _t.monotonic()
    try:
        while True:
            await _asyncio.sleep(20)
            try:
                stalls = _ls.drain()
                for s in stalls:
                    why = _ls.describe(s)
                    print(f"[STALL] ⚠️  {why}")
                    await _beat("_loop_stall_loop", ok=False, error=why[:200],
                                detail={"at": s.get("at"), "lag_s": s.get("lag_s"), "where": _ls.where(s)})
                    await _record_loop_attempt("_loop_stall_loop", "error", reason=why[:400], detail=s,
                                               writer="src.api.main._loop_stall_loop")
                if stalls:
                    quiet_since = _t.monotonic()
                elif _t.monotonic() - quiet_since >= 1800:
                    quiet_since = _t.monotonic()
                    why = f"30 分钟内没有超过 {_ls.STALL_S:.0f} 秒的卡顿" if _ls.watching() else "看门线程不在跑"
                    await _beat("_loop_stall_loop", ok=_ls.watching(), error=None if _ls.watching() else why)
                    await _record_loop_attempt("_loop_stall_loop", "ok" if _ls.watching() else "error", reason=why,
                                               writer="src.api.main._loop_stall_loop")
            except Exception as _e:
                print(f"[STALL] ⚠️  report FAILED: {_e}")
                await _beat("_loop_stall_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
    finally:
        _ls.stop()


@app.on_event("startup")
async def _start_loop_stall_watch():
    _asyncio.create_task(_loop_stall_loop())
    print("[STALL] ✅ event-loop stall watch loop scheduled (S-862)")


async def _scenario_ledger_loop():
    """情景台账的结算(`src/data/evaluation/scenario_ledger.py`,11-02):每小时结算到期、还没结的自动命题 → scenario_scores。"""
    await _asyncio.sleep(_boot_delay(540))
    while True:
        try:
            from src.data.evaluation.scenario_ledger import run_once as _sl_run
            r = await _sl_run()
            await _iteration_result("_scenario_ledger_loop", r)
            # S-891:形态的前向记分 —— 结算之后判一次昨天的形态,触发就写命题;它失败不影响结算(单独一条 loop_attempt)
            try:
                from src.data.evaluation.setup_watch import run_once as _sw_run
                _sw = await _sw_run()
                await _iteration_result("_setup_watch", _sw)
            except Exception as _e2:
                _sw = {"ok": False, "why": f"{type(_e2).__name__}: {str(_e2)[:160]}"}
                await _iteration_error("_setup_watch", _e2)
            await _beat("_scenario_ledger_loop", ok=bool(r.get("ok")), error=None if r.get("ok") else str(r.get("why"))[:200],
                        detail={"scored": r.get("scored"), "waiting": r.get("waiting"), "setup_watch": _sw})
        except Exception as _e:
            print(f"[SCENARIOS] ⚠️  pass FAILED: {_e}")
            await _beat("_scenario_ledger_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_scenario_ledger_loop", _e)
        await _asyncio.sleep(3600)


@app.on_event("startup")
async def _start_scenario_ledger_loop():
    _asyncio.create_task(_scenario_ledger_loop())
    print("[SCENARIOS] ✅ scenario ledger scoring scheduled (hourly)")


@app.on_event("startup")
async def _start_news_feed_loop():
    _asyncio.create_task(_news_feed_loop())
    print("[NEWSFEED] ✅ news feed scheduled (every 20 min; dry until TELEGRAM_FEED_CHAT_ID)")


async def _venue_depth_loop():
    """我们真能下单的场所的盘口深度(T-082 B,`src/data/market/venue_depth.py`,11-02):UTC 00 / 08 / 16 各一批 HL 现货 + 永续的
    ±1% / ±2% 深度 → venue_depth_snapshots;容量接口的「场所口径」读它。每 20 分钟看一眼,这一批采过就跳过。"""
    await _asyncio.sleep(_boot_delay(480))
    while True:
        try:
            from src.data.market.venue_depth import run_once as _vd_run
            r = await _vd_run()
            if r.get("written"):
                print(f"[VENUE-DEPTH] {r.get('why')}")
            await _iteration_result("_venue_depth_loop", r)
            await _beat("_venue_depth_loop", ok=bool(r.get("ok")), error=None if r.get("ok") else str(r.get("why"))[:200],
                        detail={"written": r.get("written"), "failed": (r.get("failed") or [])[:6]})
        except Exception as _e:
            print(f"[VENUE-DEPTH] ⚠️  pass FAILED: {_e}")
            await _beat("_venue_depth_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _iteration_error("_venue_depth_loop", _e)
        await _asyncio.sleep(1200)


@app.on_event("startup")
async def _start_venue_depth_loop():
    _asyncio.create_task(_venue_depth_loop())
    print("[VENUE-DEPTH] ✅ HL order-book depth sampling scheduled (UTC 00/08/16)")


@app.on_event("startup")
async def _start_dead_host_guard_loop():
    _asyncio.create_task(_dead_host_guard_loop())
    print("[DEAD-GUARD] ✅ dead-host guard scheduled (10 min; HL public reads, alerts only)")


@app.on_event("startup")
async def _start_daily_digest_loop():
    _asyncio.create_task(_daily_digest_loop())
    print("[DIGEST] ✅ daily Telegram digest scheduled (01:00 UTC)")


@app.on_event("startup")
async def _start_exec_quality_loop():
    _asyncio.create_task(_exec_quality_loop())
    print("[EXEC-Q] ✅ execution quality daily scheduled (execution_quality_daily, hourly)")


@app.on_event("startup")
async def _start_executor_host_watch_loop():
    _asyncio.create_task(_executor_host_watch_loop())
    print("[EXEC-WATCH] ✅ executor host heartbeat watch scheduled (hourly)")


async def _vc_rounds_loop():
    """VC 融资轮(10-28 Jazz「特别是 vc funding flows」;data/vc/rounds_store):公开新闻标题 → vc_funding_rounds。
    每小时一轮:Google News RSS 10 个检索(when:2d)+ 8 个加密媒体 RSS,顺序请求、间隔 3 秒;解析、跨媒体合并、upsert。
    表里最早一轮晚于 180 天前 ⇒ 这一轮顺带补 4 周的历史窗口(每次 40 个请求,补满为止)。
    判活:`select max(first_seen_at) from vc_funding_rounds`;`loop_beat` 里 `_vc_rounds_loop`。"""
    await _asyncio.sleep(_boot_delay(600))
    _bf_tried: set = set()                       # 同一个起点周只补一次(Google 那几周可能本来就没结果)
    while True:
        try:
            from src.data.vc.rounds_store import WINDOW_DAYS, collect_once
            from src.data.vector.market_state_writer import _sb_get as _vc_get
            _rd = await _vc_get("vc_funding_rounds", {"select": "announced_date", "order": "announced_date.asc",
                                                      "limit": "1"})
            if not _rd.ok:
                raise RuntimeError(f"vc_funding_rounds 读不到:{_rd.reason}")
            _first = (_rd.rows or [{}])[0].get("announced_date")
            _today = _dt.datetime.now(_dt.timezone.utc).date()
            _gap_w, _done_w = 0, 0
            if _first is None or _dt.date.fromisoformat(str(_first)[:10]) > _today - _dt.timedelta(days=WINDOW_DAYS - 7):
                _done_w = 0 if _first is None else (_today - _dt.date.fromisoformat(str(_first)[:10])).days // 7
                if _done_w not in _bf_tried:
                    _bf_tried.add(_done_w)
                    # 表是空的(或只有近几周):一轮补满 26 周(≈ 270 个请求 × 3 秒 ≈ 14 分钟,后台跑);之后每轮最多 4 周
                    _gap_w = max(0, min(27 if _done_w <= 4 else 4, WINDOW_DAYS // 7 + 1 - _done_w))
            res = await collect_once(backfill_weeks=_gap_w, backfill_start=_done_w)
            st = res.get("status", "error")
            print(f"[VC-ROUNDS] {st} · {res.get('headlines')} headlines → {res.get('parsed')} rounds → "
                  f"{res.get('upserted')} upserted · backfill {_gap_w}w")
            await _beat("_vc_rounds_loop", ok=st == "ok", detail=res, error=None if st == "ok" else res.get("reason"))
            await _record_loop_attempt("_vc_rounds_loop", st, reason=str(res.get("reason") or "")[:400], detail=res,
                                       writer="src.api.main._vc_rounds_loop")
        except Exception as _e:
            print(f"[VC-ROUNDS] ⚠️  pass FAILED: {_e}")
            await _beat("_vc_rounds_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_vc_rounds_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._vc_rounds_loop")
        await _asyncio.sleep(3600)


# ── 预热清单(S-895 阶段 4)────────────────────────────────────────────────────
#
# **两张表,不是一张。预热是缓存维护职责,不是采集职责**(SPINE.md:184-213):
# 预热顺手把采集做了 = 有了第二条活路 —— 而那条活路不在任何 `loop_attempt`
# 的记账里 ⇒ 「今天打了多少」永远少一块(SPINE.md:170-174:「一个因错误理由
# 变绿的检查,比红的更坏」)。所以:**会穿透外网的路径不进预热清单**;它们的
# 新鲜度由采集循环 / 按需请求负责。
#
# `_WARM_PATHS_LOCAL` —— 只读库、只读自己那份缓存:预热它们**不打外网**。
# `_WARM_PATHS_EXTERNAL` —— 会穿透外网(哪怕只在兜底路径上):每条都写清楚
# 它会打到哪一家、代码在哪一行 —— 想把它加回预热清单的人得先看见这一行。
#
# 拆分的代价(诚实记,不是零成本):这 13 条路径的源站缓存不再被预热循环提前
# 捂热 ⇒ 安静时段之后第一个访客可能撞上一次现算(慢的两条:protocols/universe
# 8–90 秒、dingge-board ~7 秒)。已有的 Redis 保温层(`public_cache._persist`:
# 算得慢的响应存一份,≤20 分钟)覆盖了「部署后」这个最常见的冷启动场景。
#
# 判据与守卫:`tests/test_cache_warm_does_not_call_external.py` —— 守的是
# **构造**(预热循环遍历的那个名字),不是附近的字符串。
_WARM_PATHS_LOCAL = (
    # cold on every deploy and 8–90 s to build (measured 2026-10-29); each keeps its own server-side cache
    "/api/v1/portfolio/books?mode=forward",
    "/api/v1/portfolio/books?mode=replay",
    "/api/v1/proof/books",
    "/api/v1/cis/attribution?symbol=BTC&limit=8",
    "/api/v1/trading/metrics",
    # 11-14(S-859):面板各栏目实际发出的请求(在线上逐栏点一遍抓的,路径与查询串一字不差 —— 源站缓存按整串做键)。
    # 访客少的时候缓存会在两次访问之间过期;这条循环每 4 分钟把它们各请求一遍,访客来时拿到的总是现成的。
    # 随榜单变化的两条(cis/similar?symbol=…、cis/history/batch?symbols=…)键不固定,不在这里。
    "/api/v1/cis/v2",
    "/api/v1/strategies",
    "/api/v1/strategies/open-source",
    "/api/v1/signals/feed",
    "/api/v1/signals/performance?method=official",
    "/api/v1/signals/journal?limit=30&offset=0&status=all&method=official",
    "/api/v1/proof/anchors",
)

# (路径, 它会打到哪里)—— **不进预热清单**。理由必须具体到「哪一家 + 哪一行」,
# 否则这一列会变成一句「它要花额度」的空话,下一个人照着加回去。
_WARM_PATHS_EXTERNAL = (
    ("/api/v1/protocols/universe",
     "DeFiLlama TVL —— src/data/market/protocol_engine.py:621 fetch_all_protocol_tvls()"),
    ("/api/v1/market/economic-indicators",
     "EODHD —— src/data/market/data_layer.py:4491-4493 get_eodhd_macro_indicators()"),
    ("/api/v1/vc/portfolios",
     "CoinGecko —— src/data/market/data_layer.py:get_cg_vc_portfolios()(/coins/{id}/categories)"),
    ("/api/v1/signals/dingge-board",
     "场所公开 API —— src/data/signals/dingge_rwa.py:146 _client()"),
    ("/api/v1/cis/universe",
     "T2 兜底重算会扇出到 CG / DeFiLlama / Alternative.me —— src/api/routers/cis.py:_build_cis_universe()"),
    ("/api/v1/market/crowd-clock",
     "调 get_macro_pulse() —— src/data/market/crowd_clock.py:168"),
    ("/api/v1/market/macro-pulse",
     "CoinGecko + Alternative.me + DeFiLlama —— src/data/market/data_layer.py:get_macro_pulse()"),
    ("/api/v1/macro/brief",
     "记录读不到时兜底现算走 get_macro_pulse() —— src/api/routers/macro.py:get_macro_brief()"),
    ("/api/v1/defi/overview",
     "DeFiLlama —— src/data/market/data_layer.py:get_defi_overview()"),
    ("/api/v1/intelligence/macro-events",
     "RSS + DeFiLlama Raises —— src/backend/macro_events_scraper.py:fetch_all_macro_events()"),
    ("/api/v1/vc/funding-rounds?limit=400&days=180",
     "记录读不到时兜底现扫 RSS —— src/api/routers/intelligence.py:get_vc_raises()"),
    ("/api/v1/portfolio/risk-meter",
     "内部调 get_cis_universe() ⇒ 同「cis/universe」那一条 —— src/api/routers/cis.py:get_risk_meter()"),
    ("/api/v1/market/earnings-calendar?symbols=AAPL,NVDA,MSFT,AMZN,GOOGL&days_ahead=30",
     "EODHD —— src/data/market/data_layer.py:get_eodhd_earnings_calendar()"),
)


async def _public_cache_warm_loop():
    """面板冷启动预热(2026-10-29):部署后第一个访客要等 8–90 秒的接口(协议、书、证明、归因、VC 组合),
    由进程内回环先请求一遍(127.0.0.1:$PORT,回环不限流、不记 agent 流量,S-557),之后每 4 分钟一轮保持在缓存里。
    S-895 阶段 4:**只预热 `_WARM_PATHS_LOCAL`** —— 会打外网的那 13 条不进清单
    (预热是缓存维护职责,不是采集职责)。判活:`loop_beat` 里
    `_public_cache_warm_loop`(每轮);loop_attempt 每小时记一次。"""
    await _asyncio.sleep(_boot_delay(120))
    import httpx as _hx
    _port = os.environ.get("PORT", "8000")
    # 11-07:每次部署后的第一轮都是前 5 个接口 ConnectError、后 4 个 200 —— 120 秒时 uvicorn 还没开始接请求(启动钩子没跑完),
    # 于是 loop_attempt 只在部署后记一条 error,简报每天把它当成「新报错」。先等回环上的 /health 应答(最多 5 分钟),再预热。
    async with _hx.AsyncClient(timeout=5) as _c0:
        for _ in range(60):
            try:
                if (await _c0.get(f"http://127.0.0.1:{_port}/health")).status_code < 500:
                    break
            except Exception:                                   # noqa: BLE001 —— 还没监听
                pass
            await _asyncio.sleep(5)
    _n = 0
    while True:
        _fail: list = []
        _slow: dict = {}
        try:
            async with _hx.AsyncClient(timeout=150, headers={"User-Agent": "cometcloud-cache-warm"}) as _c:
                import time as _tm
                for _p in _WARM_PATHS_LOCAL:
                    try:
                        _t0 = _tm.time()
                        _r = await _c.get(f"http://127.0.0.1:{_port}{_p}")
                        _dt_s = round(_tm.time() - _t0, 1)
                        if _r.status_code != 200:
                            _fail.append(f"{_p} {_r.status_code}")
                        elif _dt_s >= 5:
                            _slow[_p] = _dt_s
                    except Exception as _e:
                        _fail.append(f"{_p} {type(_e).__name__}")
                    await _asyncio.sleep(2)
            _why = "; ".join(_fail)[:300] or None
            await _beat("_public_cache_warm_loop", ok=not _fail, error=_why,
                        detail={"paths": len(_WARM_PATHS_LOCAL),
                                "external_not_warmed": len(_WARM_PATHS_EXTERNAL),
                                "failed": _fail, "slow_s": _slow})
            if _n % 15 == 0 or _fail:
                await _record_loop_attempt("_public_cache_warm_loop", "ok" if not _fail else "error",
                                           reason=_why or "",
                                           detail={"paths": len(_WARM_PATHS_LOCAL),
                                                   "external_not_warmed": len(_WARM_PATHS_EXTERNAL),
                                                   "failed": _fail, "slow_s": _slow},
                                           writer="src.api.main._public_cache_warm_loop")
        except Exception as _e:
            print(f"[CACHE-WARM] ⚠️  pass FAILED: {_e}")
            await _beat("_public_cache_warm_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
        _n += 1
        await _asyncio.sleep(240)


@app.on_event("startup")
async def _start_public_cache_warm_loop():
    _asyncio.create_task(_public_cache_warm_loop())
    print("[CACHE-WARM] ✅ public panel cache warm-up scheduled (loopback, every 4 min)")


@app.on_event("startup")
async def _start_vc_rounds_loop():
    _asyncio.create_task(_vc_rounds_loop())
    print("[VC-ROUNDS] ✅ VC funding rounds from public headlines scheduled (hourly, vc_funding_rounds)")


async def _oi_snapshot_loop():
    """S-690 真钱进场过滤的截面(Jazz 10-27「直接应用」;signals/oi_leverage):信号日 d 收盘那一刻的规模中性 OI/市值。
    d 的 Binance 归档要到 d+1 约 07:30 UTC 才有,执行器 00:45 取计划 —— 所以 d+1 00:05 UTC 从 CoinGecko Pro 拍一张
    (合约行情一次 + 市值一到两次,不碰 Binance API),窗口内失败每 5 分钟重试到 02:00;每小时第 5 分把归档已落库的
    快照日逐名核一遍(p_archive)。部署后第一轮先对最新一天归档拍一张 probe,只作对照、不进计划。
    判活:`select max(d) from oi_lev_snapshot_daily where kind = 'live'` = 昨天;`loop_attempt` 里 `_oi_snapshot_loop`。"""
    await _asyncio.sleep(_boot_delay(4500))
    first = True
    while True:
        res: dict = {}
        try:
            from src.data.signals.oi_leverage import SNAP_WINDOW_H, audit_snapshots, snapshot_once
            if first:
                res["probe"] = await snapshot_once(kind="probe")
            if _dt.datetime.now(_dt.timezone.utc).hour < SNAP_WINDOW_H:
                res["live"] = await snapshot_once(kind="live")
            res["audit"] = await audit_snapshots()
            bad = [k for k, v in res.items() if v.get("status") == "error"]
            st = "error" if bad else "ok"
            why = "; ".join(f"{k}: {str(v.get('reason') or v.get('audited') or '')[:120]}" for k, v in res.items())
            print(f"[OI-SNAP] {st} · {why[:200]}")
            await _beat("_oi_snapshot_loop", ok=st == "ok", detail=res, error=None if st == "ok" else why[:200])
            await _record_loop_attempt("_oi_snapshot_loop", st, reason=why[:400], detail=res,
                                       writer="src.api.main._oi_snapshot_loop")
        except Exception as _e:
            print(f"[OI-SNAP] ⚠️  pass FAILED: {_e}")
            await _beat("_oi_snapshot_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_oi_snapshot_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._oi_snapshot_loop")
        first = False
        _now = _dt.datetime.now(_dt.timezone.utc)
        if _now.hour < 2 and (res.get("live") or {}).get("status") != "ok":
            await _asyncio.sleep(300)                            # 窗口内没拍成:5 分钟后再试
        else:
            await _sleep_until_utc(_now.hour if _now.minute < 5 else (_now.hour + 1) % 24, 5)


@app.on_event("startup")
async def _start_oi_snapshot_loop():
    _asyncio.create_task(_oi_snapshot_loop())
    print("[OI-SNAP] ✅ S-690 d-close OI/mcap snapshot scheduled (00:05 UTC live, hourly audit vs archive)")


@app.on_event("startup")
async def _start_binance_vision_loop():
    _asyncio.create_task(_binance_vision_loop())
    print("[BINANCE-VISION] ✅ futures positioning archive backfill scheduled (deriv_metrics_daily, hourly)")


@app.on_event("startup")
async def _start_binance_hf_loop():
    _asyncio.create_task(_binance_hf_loop())
    print("[BINANCE-HF] ✅ hourly bars + perp funding scheduled (ohlcv_hourly / funding_history, 10 symbols)")


async def _state_daily_loop():
    """L1 状态层(T-048):每 6 小时重算最近 14 天的 17 个面板特征并 upsert;表为空时从 2023-01-01 整条回填。
    时点由 `features_at` 结构保证(先把输入截到 ≤ d)。缺数据写 None。失败 30 分钟后重试。
    判活:`select max(d) from state_daily where feature = 'mom_20'` = 昨天(UTC)。
    """
    await _asyncio.sleep(_boot_delay(600))
    while True:
        _ok = False
        try:
            from src.data.state.state_daily import run_once as _sd_run
            r = await _sd_run()
            _ok = bool(r.get("ok"))
            print(f"[STATE-DAILY] written={r.get('written')} · {str(r.get('reason'))[:140]}")
            _detail = {"written": r.get("written"), "last_d": r.get("last_d"), "null_last_day": r.get("null_last_day")}
            await _beat("_state_daily_loop", ok=_ok and not r.get("refused"), refused=bool(r.get("refused")),
                        detail=_detail, error=None if _ok else str(r.get("reason"))[:200])
            await _record_loop_attempt(
                "_state_daily_loop",
                "ok" if _ok and not r.get("refused") else "refused" if r.get("refused") else "error",
                reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                detail=_detail, writer="src.api.main._state_daily_loop")
        except Exception as _e:
            print(f"[STATE-DAILY] ⚠️  pass FAILED: {_e}")
            await _beat("_state_daily_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_state_daily_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._state_daily_loop")
        await _asyncio.sleep(6 * 3600 if _ok else 1800)


@app.on_event("startup")
async def _start_state_daily_loop():
    _asyncio.create_task(_state_daily_loop())
    print("[STATE-DAILY] ✅ L1 state layer scheduled (state_daily, 17 panel features)")


async def _rr_matrix_loop():
    """评估层 rr_matrix(T-045,B 的 v0.6 + S-496):每本账 × 状态格子相对 ① 的超额分布,每 12 小时整表重算一次。
    读不到 ① 或状态层 ⇒ 不写。失败 30 分钟后重试。判活:`select max(d) from rr_matrix_daily` = ① 的最新一天。
    """
    await _asyncio.sleep(_boot_delay(1800))
    while True:
        _ok = False
        try:
            from src.data.evaluation.rr_matrix import run_once as _rr_run
            r = await _rr_run()
            _ok = bool(r.get("ok"))
            print(f"[RR-MATRIX] written={r.get('written')} · {str(r.get('reason'))[:140]}")
            _detail = {"written": r.get("written"), "as_of": r.get("as_of")}
            await _beat("_rr_matrix_loop", ok=_ok, detail=_detail, error=None if _ok else str(r.get("reason"))[:200])
            await _record_loop_attempt("_rr_matrix_loop", "ok" if _ok else "error",
                                       reason=str(r.get("reason"))[:400] if r.get("reason") else None,
                                       detail=_detail, writer="src.api.main._rr_matrix_loop")
        except Exception as _e:
            print(f"[RR-MATRIX] ⚠️  pass FAILED: {_e}")
            await _beat("_rr_matrix_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_rr_matrix_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._rr_matrix_loop")
        await _asyncio.sleep(12 * 3600 if _ok else 1800)


@app.on_event("startup")
async def _start_rr_matrix_loop():
    _asyncio.create_task(_rr_matrix_loop())
    print("[RR-MATRIX] ✅ evaluation layer scheduled (rr_matrix_daily)")


async def _style_header_loop():
    """T-039 风格表头:成员(每 7 天)→ 市值历史补到昨天 → 风格指数(大币 / 头部公链 / 二线公链与 L2 /
    DeFi / 基础设施与代币化 / AI / meme)。每 6 小时一轮,幂等。表 `style_membership` / `asset_mcap_daily` /
    `style_index_daily`。判活:`select max(d) from style_index_daily` = 昨天(UTC)。
    """
    await _asyncio.sleep(_boot_delay(420))
    while True:
        _st_ok = False
        try:
            from src.data.style.header import run_once as _style_run
            r = await _style_run()
            _st_ok = bool(r.get("ok"))
            print(f"[STYLE] {str(r.get('reason'))[:200]}")
            await _beat("_style_header_loop", ok=bool(r.get("ok")),
                        detail={"n_styled": r.get("n_styled"), "mcap_rows": r.get("mcap_rows"),
                                "mcap_failed": r.get("mcap_failed"), "index": r.get("index")},
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt("_style_header_loop", "ok" if r.get("ok") else "error",
                                       reason=str(r.get("reason"))[:400],
                                       writer="src.api.main._style_header_loop")
        except Exception as _e:
            print(f"[STYLE] ⚠️  pass FAILED: {_e}")
            await _beat("_style_header_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_style_header_loop", "error",
                                       reason=f"{type(_e).__name__}: {_e}"[:400],
                                       writer="src.api.main._style_header_loop")
        # 失败(多为部署后所有循环同时起跑时的读超时)20 分钟后重试,不等 6 小时 ——
        # ① 的周一再平衡读的就是这里写的前一日市值(S-474)
        # 10-28:成功后也不能只睡 6 小时 —— 6 小时是从部署那一刻起算的,10-27 那天它在 21:01 / 03:08 跑,
        # 00:30 的时点指数读不到 10-27 的大币市值 ⇒ majors 缺一天 ⇒ R-v2 扫描停了 30 多小时。
        # 每个 UTC 日收盘后 00:05 必跑一轮(与 6 小时一轮取先到的)。
        _now = _dt.datetime.now(_dt.timezone.utc)
        _next_close = (_now + _dt.timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0) \
            if _now.hour > 0 or _now.minute >= 5 else _now.replace(hour=0, minute=5, second=0, microsecond=0)
        await _asyncio.sleep(min(6 * 3600, max(60.0, (_next_close - _now).total_seconds())) if _st_ok else 1200)


@app.on_event("startup")
async def _start_style_header_loop():
    _asyncio.create_task(_style_header_loop())
    print("[STYLE] ✅ style header scheduled (style_membership / asset_mcap_daily / style_index_daily)")


async def _interpret_loop():
    """T-040 解读层:今天像历史上哪几段 → 那几段之后各风格怎么走 → 角度是否一致;30 天后写回实际结果。
    每 6 小时一轮,从 2023-01-01 整条重算(无状态,历史回放与实时是同一段代码)。表 `market_interpretation_daily`。
    判活:`select max(d) from market_interpretation_daily` = style_index_daily 的最新一天。
    """
    await _asyncio.sleep(_boot_delay(900))
    while True:
        try:
            from src.data.interpret.interpret import run_once as _interp_run
            r = await _interp_run()
            print(f"[INTERPRET] {str(r.get('reason'))[:200]}")
            await _beat("_interpret_loop", ok=bool(r.get("ok")),
                        detail={"last": r.get("last"), "angles_today": r.get("angles_today"),
                                "space_stale_days": r.get("space_stale_days")},
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt("_interpret_loop", "ok" if r.get("ok") else "error",
                                       reason=str(r.get("reason"))[:400],
                                       writer="src.api.main._interpret_loop")
        except Exception as _e:
            print(f"[INTERPRET] ⚠️  pass FAILED: {_e}")
            await _beat("_interpret_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_interpret_loop", "error", reason=f"{type(_e).__name__}: {_e}"[:400],
                                       writer="src.api.main._interpret_loop")
        await _asyncio.sleep(6 * 3600)


async def _channels_loop():
    """上游通道日度序列(CoinGecko Analyst):稳定币 / 代币化资产 / RWA 分类市值 + 全市场市值与成交额。
    每 24 小时一轮,幂等。表 `channel_categories` / `cg_coin_mcap_daily` / `channel_series_daily`。
    判活:`select max(d) from channel_series_daily where channel='stablecoin'` = 昨天(UTC)。
    """
    await _asyncio.sleep(_boot_delay(1200))
    while True:
        try:
            from src.data.channels.cg_channels import run_once as _ch_run
            r = await _ch_run()
            print(f"[CHANNELS] {str(r.get('reason'))[:200]}")
            await _beat("_channels_loop", ok=bool(r.get("ok")),
                        detail={"categories": r.get("categories"), "coins": r.get("coins"),
                                "failed": r.get("failed")},
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt("_channels_loop", "ok" if r.get("ok") else "error",
                                       reason=str(r.get("reason"))[:400], writer="src.api.main._channels_loop")
        except Exception as _e:
            print(f"[CHANNELS] ⚠️  pass FAILED: {_e}")
            await _beat("_channels_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_channels_loop", "error", reason=f"{type(_e).__name__}: {_e}"[:400],
                                       writer="src.api.main._channels_loop")
        await _asyncio.sleep(24 * 3600)


async def _allocation_loop():
    """v0.2 L3 配置层(纸面):默认持有 ①,其余账本按前向证据连续加权,⓪ 人工偏置带期限。
    每 6 小时从 INCEPTION 整条重算,幂等。表 `allocation_daily` / `allocation_nav_daily`。
    判活:`select max(d) from allocation_nav_daily` = 昨天(UTC),或 ① 的最新 NAV 日。
    """
    await _asyncio.sleep(_boot_delay(840))
    while True:
        _al_ok = False
        try:
            from src.data.allocation.allocator import run_once as _al_run
            r = await _al_run()
            _al_ok = bool(r.get("ok"))
            print(f"[ALLOCATION] {str(r.get('reason'))[:200]}")
            await _beat("_allocation_loop", ok=bool(r.get("ok")), refused=bool(r.get("refused")),
                        detail={"last": r.get("last"), "weights": r.get("weights"),
                                "exposure": r.get("exposure"), "nav": r.get("nav")},
                        error=None if r.get("ok") else str(r.get("reason"))[:200])
            await _record_loop_attempt("_allocation_loop",
                                       ("refused" if r.get("refused") else "ok") if r.get("ok") else "error",
                                       reason=str(r.get("reason"))[:400], writer="src.api.main._allocation_loop")
        except Exception as _e:
            print(f"[ALLOCATION] ⚠️  pass FAILED: {_e}")
            await _beat("_allocation_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_allocation_loop", "error", reason=f"{type(_e).__name__}: {_e}"[:400],
                                       writer="src.api.main._allocation_loop")
        # 失败(多是开机时与 ① 的写入抢跑、或库忙)半小时后重试,不等 6 小时(S-474)
        await _asyncio.sleep(6 * 3600 if _al_ok else 1800)


@app.on_event("startup")
async def _start_allocation_loop():
    _asyncio.create_task(_allocation_loop())
    print("[ALLOCATION] ✅ L3 paper allocation scheduled (allocation_daily / allocation_nav_daily)")


@app.on_event("startup")
async def _start_channels_loop():
    _asyncio.create_task(_channels_loop())
    print("[CHANNELS] ✅ upstream channel series scheduled (stablecoin / tokenized / rwa / global)")


@app.on_event("startup")
async def _start_interpret_loop():
    _asyncio.create_task(_interpret_loop())
    print("[INTERPRET] ✅ interpretation layer scheduled (market_interpretation_daily)")


# 心跳只记录,不重试不终止 —— 一个顺手改行为的记录器,下一个人就不敢用。
from src.api.loop_beat import classify as _classify  # noqa: E402  (S-299)
from src.api.rpc_diagnostics import _record_loop_attempt as _record_loop_attempt_raw  # S-408-2 (A-408-2) per-iteration record
from src.api.loop_timing import elapsed_ms as _loop_elapsed_ms  # noqa: E402


async def _record_attempt_timed(loop_name, outcome, reason=None, *, elapsed_ms=None, detail=None, writer=None):
    """`rpc_diagnostics._record_loop_attempt`,多一件事:调用点没给 `elapsed_ms` 时,填「这条循环任务上一次从 sleep
    醒来到现在」(S-981,`loop_timing`)。158 个调用点一个都不用改;量不到就照旧是空。"""
    if elapsed_ms is None:
        elapsed_ms = _loop_elapsed_ms()
    return await _record_loop_attempt_raw(loop_name, outcome, reason, elapsed_ms=elapsed_ms, detail=detail, writer=writer)


#: 调用点照旧写 `_record_loop_attempt(...)`。(def 的名字里不带 loop:心跳覆盖的清点按 `async def _…loop…(` 数循环。)
_record_loop_attempt = _record_attempt_timed

#: S-408-2 follow-up PR 候选 —— 16 个 `_beat()`-using 循环待 wire `_record_loop_attempt`:
#: _forward_record_loop · _deep_panel_loop · _hyperliquid_loop
#: _treasury_decisions_loop · _outcome_tracker_loop · _market_state_loop
#: _causal_paper_loop · _dingge_paper_loop · _combined_book_loop
#: _scalable_book_loop · _beta_core_loop · _two_layer_paper_loop
#: _fusion_paper_loop · _pod_aggregator_loop · _factor_tilt_loop · _track_record_loop
#: A-408-2b (2026-10-02): `_hl_book_loop` wired (driver for the S-413 REFUSED
#: ×84 outage — refused rows now carry upstream reason). 16 remain.
#: 25 个 print-only loop 也是同一类 follow-up(优先级低,等 _beat()-using 闭环后再批量)。


_ITERATION_OK_EVERY_S = 3600
_iteration_ok_last: dict[str, float] = {}


async def _iteration_ok(name: str, refused: bool = False) -> None:
    """S-564 / T-061:没有 _beat、也不自己写 loop_attempt 的循环(24 个),每一轮在这里留一行 ——
    loop-watch 与判活都只看 loop_attempt,不在这张表里的循环,停了也没人知道。绝不抛(_record_loop_attempt 自己吞)。
    5 分钟一轮的循环(sl_tp / cis_flip / metering)一小时只记一次 ok,错误每次都记 —— 判活要的是「还在转」,不是流水账。"""
    import time as _t
    now = _t.monotonic()
    if not refused and now - _iteration_ok_last.get(name, -1e18) < _ITERATION_OK_EVERY_S:
        return
    _iteration_ok_last[name] = now
    await _record_loop_attempt(name, "refused" if refused else "ok", writer=f"src.api.main.{name}")


async def _iteration_result(name: str, res: dict | None, ok_key: str = "ok") -> None:
    """10-30:循环「跑了」≠「做成了」。函数回了 ok=False / status=failed 的,记 refused / error 并带原因,不记 ok ——
    `_regime_fitness_loop` 四个月 ok=True rows=0(S-202 修了函数,这里照旧记 ok),cis_regime_fitness 一直 0 行没人看见。"""
    r = res if isinstance(res, dict) else {}
    if ok_key == "status" or ok_key not in r:
        # 「没事可做」是正常(nothing_to_flush / skipped / 没配就不跑);failed / error / refused / unavailable / degraded 不是
        st = str(r.get("status") or "ok").lower()
        good = st not in ("failed", "error", "refused", "rejected", "unavailable", "degraded", "generated_uncached", "no_data")
    else:
        good = bool(r.get(ok_key))
    status = str(r.get("status") or "")
    # 12-12:`{"ok": True, "status": "skipped"}`(上游没到 / 没有可做的)—— 心跳按 `loop_beat.from_result` 记拒绝,这里原来记 ok,
    # 同一轮在两处说两件事(③ 每日决定等 12-11 的收盘那几轮,loop_attempt 是 ok、心跳是 refused,表里没有那一行)。同一个判据。
    if good and status.lower() != "skipped":
        await _iteration_ok(name)
        return
    await _record_loop_attempt(name, "refused" if (r.get("degraded") or r.get("refused") or status in ("refused", "skipped")) else "error",
                               reason=str(r.get("reason") or r.get("why") or r.get("error") or r.get("consequence") or status)[:400] or None,
                               detail={k: r.get(k) for k in ("rows", "n", "status", "reason", "why", "consequence", "window_days") if k in r},
                               writer=f"src.api.main.{name}")


async def _iteration_error(name: str, e: BaseException) -> None:
    await _record_loop_attempt(name, "error", reason=f"{type(e).__name__}: {str(e)[:300]}",
                               writer=f"src.api.main.{name}")


def _beat_of(r: dict | None) -> dict:
    """`{"ok", "status", "why"}` 形状的 run_once 返回 → `_beat` 的 ok / refused / error。
    判据在 `loop_beat.from_result`(S-862):一处定义,九个调用点 ——「已经写了」不是拒绝,拒绝必须带原因。"""
    from src.api.loop_beat import from_result
    ok, refused, error = from_result(r)
    return {"ok": ok, "refused": refused, "error": error}


async def _beat(name: str, *, ok: bool, error: str | None = None,
                refused: bool = False, detail: dict | None = None) -> None:
    """转发到 `loop_beat.beat`。**签名必须与它一致。**

    ⚠️ S-294 的第二个错:我给 `beat()` 和**调用点**都加了 `refused`,
    唯独漏了中间这层薄包装 —— 线上立刻报
    `_beat() got an unexpected keyword argument 'refused'`。

    而我为此写的守卫只检查**调用点里有没有 `refused=` 这个字符串**,
    从没真的调用过 `_beat`。**一个只看调用方、不看被调方的守卫,
    作用域小于问题** —— 而它恰恰是我用来修「作用域小于问题」的那个守卫。

    ⚠️ **S-323:同一个形状又低一层。** `detail` 是后加的,包装同样没跟上,
    线上 `_forward_record_loop` 连续 7 轮报
    `_beat() got an unexpected keyword argument 'detail'`。守卫当时是**绿的** ——
    因为它里面写着一行豁免:「detail 是可选扩展,包装不转发是有意的」。
    那句话写下时为真,后来我加了用 `detail=` 的调用点,**豁免不会自己过期**。
    现在守卫从 `beat` 的签名推导关键字,不再逐个写死,也不再有豁免。

    `tests/test_loop_beat.py:t_the_wrapper_signature_matches_the_callee`
    真的调用它,且**每个关键字都从被调方签名里取**。
    """
    # ⚠️ **S-324:一次 ok=False 而没有原因的心跳,是不允许存在的。**
    #
    # 2026-09-09 实测 `_hyperliquid_loop` 在面板上是 `failing`,而 `last_error`
    # 是**空字符串** —— 采集器把原因写进 `reason`,调用点读的是 `diagnosis`/
    # `error`,两个名字指同一件事,于是原因在失败路径上被丢掉。
    #
    # 修调用点只修了那一个循环。**这一层是所有循环的必经之路**,所以在这里
    # 兜底:失败必须带原因,拿不到原因就说「拿不到原因」,
    # **绝不写一个空串**。一个空的 error 在面板上读起来像「小问题」,
    # 而它其实是「我们连它为什么坏都不知道」—— 那是更严重的状态,不是更轻的。
    if not ok and not refused and not (error or "").strip():
        error = (f"{name} 报告失败但**没有给出原因** —— 调用点把 ok=False 和一个空 "
                 f"error 一起写了进来。先修那个 `_beat(...)` 调用(通常是生产者把"
                 f"原因放在 `reason`,而调用点只读 `diagnosis`/`error`),"
                 f"**在那之前这一条无法诊断**。")
    # S-862:**拒绝同理。** 九个循环把「跳过」记成拒绝、原因却只在失败时才传,指挥台上是一排没有原因的拒绝 ——
    # 分不出「已经写了」「上游没到」「被冻结」。没有原因的拒绝和没有原因的失败是同一个缺陷。
    if refused and not (error or "").strip():
        error = f"{name} 报告拒绝但**没有给出原因** —— 调用点没有把 run_once 的 why / reason 传进来"
    try:
        from src.api.loop_beat import beat
        await beat(name, ok=ok, error=error, refused=refused, detail=detail)
    except Exception:            # 心跳失败绝不能影响业务循环
        pass


_TREASURY_INTERVAL_S = 24 * 3600
#: 这一轮有没轮到的 ⇒ 多久之后接着来(S-979)。已经取过 / 问过的有记号,接着来的那一轮只做剩下的。
_TREASURY_CATCHUP_S = 600


async def _treasury_decisions_loop():
    """企业/主权持币的决策流 (S-292)。

    Jazz:「我们建了那么多东西,必须要连通呀,现在就像买了显卡、存储、网卡,
    但是服务器不是连通的。」所以这个循环**同时插进四个面**:心跳 (S-282)、
    判活 (S-278)、覆盖清册 (S-279)、Supabase 落库。任何一个不接就是没连线。
    """
    await _asyncio.sleep(_boot_delay(300))
    while True:
        _deferred = 0
        try:
            from src.api.store import supabase_rpc, supabase_upsert_table
            from src.data.entity.writer import _cg_headers, run_once

            async def _q(table, cols):
                # 读走 RPC —— 仓里没有通用 select,而临时造一个通用读取
                # 会绕过 RLS 姿态。`treasury_known_entities` 与其余 RPC 同姿态
                # (SECURITY INVOKER,只授 service_role)。
                rows = await supabase_rpc("treasury_known_entities", {})
                return rows if isinstance(rows, list) else []

            async def _up(table, rows, on_conflict):
                return await supabase_upsert_table(table, rows, on_conflict)

            # ⚠️ S-894:必须走 `GuardedCGClient` —— CoinGecko 超额计费打开之后,
            # 这个循环每次拉 treasury 都是一次可能扣钱的调用,闸门(预算 + 熔断)
            # 是唯一的收口点。裸 `httpx.AsyncClient` = 没有闸门。
            from src.data.market.cg_guard import GuardedCGClient
            async with GuardedCGClient(headers=_cg_headers(),
                                       timeout=30) as _c:
                res = await run_once(client=_c, supabase_query=_q,
                                     supabase_upsert=_up)
            print(f"[TREASURY] {res['reason'][:160]}")
            _ok = bool(res.get("ok"))
            # S-979:这一轮的名额用完、还有没轮到的(实体的决策流 / 候选 id 的探测)⇒ 10 分钟后接着来。
            # 没有这一步,一天一轮 + 每轮 60 个名额 = 每天都是同一批前 60 个,排在后面的永远轮不到。
            _deferred = int(res.get("n_decisions_deferred") or 0) + int(res.get("n_probes_deferred") or 0)
            await _beat("_treasury_decisions_loop", ok=_ok,
                        error=None if _ok else str(res.get("errors"))[:180])
            # A-408-5: per-iteration record (success / error path).
            # Class C — `res` shape from entity.writer.run_once: {ok,
            # reason, errors, ...}. NO refused path per inline S-292
            # (failure is always a fault, never "by-rules refused" —
            # the loop MUST connect 4 surfaces or it's broken).
            await _record_loop_attempt(
                "_treasury_decisions_loop",
                "ok" if _ok else "error",
                reason=str(res.get("reason") or "")[:400] or None,
                detail={"ok":      _ok,
                        "errors":  (res.get("errors") or [])[:5],
                        "reason":  str(res.get("reason") or "")[:200],
                        **{k: res.get(k) for k in ("n_entities_fetched", "n_decisions_skipped", "n_decisions_deferred",
                                                   "n_probes", "n_probes_skipped", "n_probes_deferred")}},
                writer="src.api.main._treasury_decisions_loop")
        except Exception as _e:
            print(f"[TREASURY] ⚠️  run failed: {_e}")
            await _beat("_treasury_decisions_loop", ok=False, error=str(_e))
            # A-408-5: per-iteration record (exception path).
            await _record_loop_attempt(
                "_treasury_decisions_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._treasury_decisions_loop")
        await _asyncio.sleep(_TREASURY_CATCHUP_S if _deferred else _TREASURY_INTERVAL_S)


#: 面板日线同步的间隔。6 小时 —— 日线一天一根,多跑几轮是为了**一次失败
#: 不留一个洞**,而洞在 `max(trade_date)` 上完全不可见(S-190 的形状)。
_CG_PANEL_INTERVAL_S = 6 * 3600

#: S-323l — **失败之后不要睡完整个成功间隔。**
#:
#: 每个循环原来都是 `except: _beat(ok=False)` 然后 `sleep(<成功间隔>)`。
#: 于是一次**瞬时**故障要花 6 小时(面板)或 24 小时(深盘/前向)才会重试,
#: 而这段时间里心跳上写着 `failing` —— 与「正在持续失败」一模一样。
#:
#: 2026-09-09 实测这条的代价:`deep_panel_symbol_list` 在库里修好之后,
#: 三个 key 实测全部 200/262 行,而 `_cg_panel_loop` 仍然显示 failing ——
#: **它不是还在失败,它是在睡觉**。心跳只记 `n_consecutive_failures` 和
#: `last_error`,没有「最后一次失败是什么时候」,所以
#: **「9 小时前失败过、现在在等」和「刚刚失败」在这条记录上同形**,
#: 而我正是拿这条记录判断修复有没有生效的。
#:
#: 间隔的意义是「成功之后隔多久再做一次」,不是「失败之后罚站多久」。
#: 把两者写成同一个数,等于让系统在最需要重试的时候重试得最慢。
#:
#: ⚠️ **S-895 阶段 3:这不再是「失败之后睡多久」,而是退避阶梯的第一级。**
#: 原来失败一次就 10 分钟后重打 —— 而一个 6 小时内不会自己好的故障,
#: 10 分钟后问一次和 6 小时后问一次拿到的是**同一个答案**,代价差 36 倍。
#: 失败时 144 轮/天 × 59 对 ≈ **8,500 次/天** —— 那正是「额度超支」的形状,
#: 而超支的部分**全花在重复地问同一个问题**。
#: 阶梯见 `_CG_PANEL_BACKOFF_S`。
_CG_PANEL_BACKOFF_S = (600, 1200, 2400, 4800, 9600, 6 * 3600)

#: 连续失败到第几次 ⇒ **显式报红**「停手」(并把退避秒数打进心跳的 detail)。
#: 「停手」= 退避不再短于一次正常轮,**不是不再跑** ——
#: 一个悄悄停下来的循环与一个死掉的循环同形,而「还在问、每轮都是红的」能被看见。
_CG_PANEL_BACKOFF_RED_STEPS = 6


def _cg_panel_backoff_s(n_fail: int) -> int:
    """失败 n 次之后睡多久。**纯函数,可离线测。**

    600 → 1200 → 2400 → 4800 → 9600 → 21600(封顶 = 成功间隔 6 小时)。
    n ≤ 0 按 1 次算:第一次失败睡 10 分钟 —— S-323l 的原意
    「瞬时故障要快重试」保留在第一级上。
    """
    n = max(1, int(n_fail))
    return _CG_PANEL_BACKOFF_S[min(n - 1, len(_CG_PANEL_BACKOFF_S) - 1)]


async def _cg_panel_loop():
    """面板日线走 CG Pro,常驻 —— **给那个从没被调度的回填接上电** (S-304).

    Jazz 2026-09-05 问「Railway 还是 sandbox」。答案不是偏好,是这条推出来的:

        cg_pro_backfill 只有一个手动 API 路由,没有循环
          → coingecko_pro_ohlc 表里 0 行
            → 账本从库里读不到可信价格
              → 24 个模块各自打外网

    **一件事如果只在某个操作者在线时才发生,它最终就不会发生。**
    沙箱随会话消失,手动路由需要有人记得 —— 两样我们都已经付过学费。

    所以它在这里:Railway,常在,不依赖任何人的机器。
    """
    await _asyncio.sleep(_boot_delay(900))
    # S-895 阶段 3:连续失败计数。**退避阶梯** —— 失败一次就 10 分钟后重打,
    # 等于用 36 倍的额度问同一个不会变的问题。
    _consec_fail = 0

    async def _wait(n_fail: int, *, ok: bool) -> None:
        """这一轮之后睡多久。**成功 ⇒ 成功间隔;失败 ⇒ 退避阶梯。**

        退避到封顶之后,这个循环**仍然会一直跑、一直红** ——
        静默地不跑是最坏的形状(SPINE:170-174:一个因错误理由变绿的检查比红的更坏)。
        """
        if ok:
            await _asyncio.sleep(_CG_PANEL_INTERVAL_S)
            return
        _s = _cg_panel_backoff_s(n_fail)
        if n_fail >= _CG_PANEL_BACKOFF_RED_STEPS:
            print(f"[CG-PANEL] 🔴 连续失败 {n_fail} 次 —— 退避 {_s}s"
                  f"(封顶 = 成功间隔;循环还在跑,每一轮都是红的)")
        await _asyncio.sleep(_s)

    while True:
        # S-323l:这一轮算不算「跑成功了」。**拒绝(refused)算成功** ——
        # 它是「跑通了但没活干」,不是故障,不该被罚成 10 分钟重试。
        _round_ok = False
        try:
            from src.api.store import supabase_rpc, supabase_upsert_table
            from src.data.entity.writer import _cg_headers
            # ⚠️ S-895 阶段 3:**判据要显式传**。
            # `run_once` 的默认是「没有判据 ⇒ 照旧全量回填」——
            # 默认去读库会让函数的结果依赖线上库当时的内容(测试因此变成
            # 「线上库说什么就什么」)。**读不读库是调用方的决定。**
            from src.data.market.cg_panel_sync import (
                _covered_days, _union_first_days, run_once)

            async def _q(table, cols):
                # S-469:失败返回 None,不返回 [] —— 空表和读不到必须分得开。
                rows = await supabase_rpc("cg_known_coin_map", {})
                return rows if isinstance(rows, list) else None

            async def _up(table, rows, on_conflict):
                return await supabase_upsert_table(table, rows, on_conflict)

            # ⚠️ **面板不是 ① 的宇宙** (S-318)。首版传了 `DEFAULT_UNIVERSE`
            # (24 个 —— ① 的持仓面板),于是映射只解析 24 个,而回填只覆盖
            # 那 57 个从 trending_log 免费种进来的。
            #
            # 实测后果:`refresh_depth_divergence` 的覆盖地板要求 ≥97 标的
            # (近 90 天 p90=193 的一半),而我们只有 57 → 地板正确地拒绝,
            # 回落到 2026-08-23,**Telegram 持续报 15 天没标记**。
            # 地板没错,是我喂给它的面板太窄。
            #
            # `deep_panel_symbols()` 早就存在并返回全部 262 —— 又一个建好没用的。
            from src.data.market.deep_panel_collector import (
                deep_panel_symbols_detailed)
            from src.api.rpc_diagnostics import render_detail
            # S-323:`deep_panel_symbols()` 是三值。None = 这一轮没读到,
            # **不是「面板空了」** —— 拿 [] 往下跑会让本轮报「一个可回填的
            # 对都没有」,那句话把一次读取故障说成了一个映射结论。
            #
            # S-323m:**error 里装观测,不装猜测。** 这里原来写死
            # 「RPC 不通/熔断」—— 三个嫌疑人,而真凶(一个 GRANT)的名字
            # 一个字都没出现,连续五轮诊断全被这句话送回了那三个猜测。
            # 现在传的是状态码 + PostgREST 的 body + 调用时的熔断器状态。
            # ⚠️ S-410 / S-378b-C1 third return value:`deep_panel_symbols_detailed`
            # 现在返 **3-tuple**(syms · detail · latest_hint)。本循环只用 syms+detail,
            # `latest_hint` 留给 `collect_deep_panel` 算自愈窗口(同一份数据,
            # 不再付一次慢 RPC)。**两次少接一个会触发**「too many values to unpack
            # (expected 2)」—— 366 次连续失败正是这个,实测 2026-09-23。
            _panel, _detail, _latest_hint = await deep_panel_symbols_detailed()
            if _panel is None:
                _why = render_detail(_detail, prefix="深盘符号表没读到 — ")
                print(f"[CG-PANEL] {_why}")
                await _beat("_cg_panel_loop", ok=False, error=_why,
                            detail=_detail)
                # S-408-2: per-iteration record. Same line as _beat() —
                # both are best-effort, neither changes loop behaviour.
                await _record_loop_attempt(
                    "_cg_panel_loop", "panel_unavailable",
                    reason=_why, detail=_detail,
                    writer="src.api.main._cg_panel_loop")
                # 同一个退避阶梯:深盘符号表读不到也是「这一轮没跑成」。
                _consec_fail += 1
                await _wait(_consec_fail, ok=False)
                continue
            from src.data.market.cg_panel_sync import ensure_cis_names as _ensure_cis
            _panel, _added = await _ensure_cis(_q, _up, list(_panel))     # 11-02:CIS 的加密名字一定在面板里(SKY)
            if _added:
                print(f"[CG-PANEL] cg_coin_map 补了 CIS 名字:{_added}")
            # ⚠️ S-894:走 `GuardedCGClient` —— 面板回填是**单条路径里调用最多的**
            # 消费者(每个标的每轮一次),没有闸门它就是最大的漏斗。
            from src.data.market.cg_guard import GuardedCGClient
            async with GuardedCGClient(headers=_cg_headers(),
                                       timeout=45) as _c:
                res = await run_once(client=_c, supabase_query=_q,
                                     supabase_upsert=_up,
                                     panel_symbols=_panel,
                                     # S-895 阶段 3:够新就跳过 ⇒ 0 次 /ohlc/range。
                                     # 两个判据都显式传 —— 少传一个,
                                     # `run_once` 就退回「照旧全量回填」。
                                     coverage_reader=_covered_days,
                                     union_reader=_union_first_days)
            print(f"[CG-PANEL] {str(res.get('reason'))[:170]}")
            # S-299:ok 从 `status` 推导,**不写死**。
            _ok, _ref, _why = _classify(res)
            _round_ok = bool(_ok or _ref)
            await _beat("_cg_panel_loop", ok=_ok, refused=_ref, error=_why)
            # S-408-2b (A-408-2b): S-310 visibility — loop says ok on rows_written>0,
            # which collapses "wrote 4/57" and "wrote 57/57" into the same shape.
            # Pass the structured `res` as `detail` so the audit table shows
            # `n_symbols_written`, `n_symbols_failed`, `shortfall` per iteration.
            # Without this, downstream consumers (e.g. `_hl_book_loop`) silently
            # starve waiting for symbols the loop "says" it covered.
            # S-979:额度是谁花的 —— 落库,因为日常巡检只有库(`/internal/cg-quota` 要令牌)。
            try:
                from src.data.market.cg_guard import quota_brief as _cg_brief
                _quota = await _cg_brief()
            except Exception as _qe:                             # noqa: BLE001
                _quota = {"error": f"{type(_qe).__name__}: {str(_qe)[:120]}"}
            # ⚠️ S-979:原来写 `"ok" if _ok else "refused"` —— **故障被记成了拒绝**。
            # 12-08 额度用尽后 21 轮全是 0 行 / 227 个标的失败,库里一律 refused,
            # 而循环自己按故障在 10 分钟阶梯上重试:两处对同一轮说了两句话。
            await _record_loop_attempt(
                "_cg_panel_loop",
                "ok" if _ok else ("refused" if _ref else "error"),
                reason=_why,
                detail={"quota": _quota,
                        "judged_through": res.get("judged_through"),
                        "n_symbols_written": res.get("n_symbols_written"),
                        "n_symbols_failed":  res.get("n_symbols_failed"),
                        "rows_written":       res.get("rows_written"),
                        "n_pairs":            res.get("n_pairs"),
                        # S-895 阶段 3:**「够新就跳过」必须看得见** ——
                        # 否则「省了额度」和「什么都没干」在面板上同形。
                        "n_pairs_fetched":    res.get("n_pairs_fetched"),
                        "n_pairs_skipped_up_to_date":
                            res.get("n_pairs_skipped_up_to_date"),
                        # 计划里的三个键名(remaining / skipped_up_to_date / calls):
                        # `calls` = **本轮我们自己发起的外部请求数**(解析 + 回填),
                        # 不是额度池的读数 —— 它是这一轮的**分母**。
                        "remaining":           res.get("n_pairs_fetched"),
                        "skipped_up_to_date":  res.get("n_pairs_skipped_up_to_date"),
                        "calls":               res.get("n_calls"),
                        "calls_resolution":    res.get("n_calls_resolution"),
                        "calls_backfill":      res.get("n_calls_backfill"),
                        "coverage_read_ok":   res.get("coverage_read_ok"),
                        "union_read_ok":      res.get("union_read_ok"),
                        # ⚠️ 「有没有判据」和「判据读到了没有」是两个问题:
                        # 前者是调用方的选择,后者是 IO 的结果。合成一个数,
                        # 「没传判据」就会被读成「读失败」。
                        "coverage_reader_provided":
                            res.get("coverage_reader_provided"),
                        "union_reader_provided":
                            res.get("union_reader_provided"),
                        "window":             res.get("window"),
                        "shortfall":          res.get("shortfall"),
                        "today":              res.get("today"),
                        "resolution":         res.get("resolution"),
                        "errors":             res.get("errors")[:3]
                                              if res.get("errors") else None},
                writer="src.api.main._cg_panel_loop")
        except Exception as _e:
            print(f"[CG-PANEL] ⚠️  run failed: {_e}")
            await _beat("_cg_panel_loop", ok=False, error=str(_e))
            # S-408-2: per-iteration record (exception path).
            await _record_loop_attempt(
                "_cg_panel_loop", "error", reason=str(_e),
                detail={"consecutive_failures": _consec_fail + 1,
                        "backoff_s": _cg_panel_backoff_s(_consec_fail + 1)},
                writer="src.api.main._cg_panel_loop")
        # S-895 阶段 3:退避阶梯(见 `_CG_PANEL_BACKOFF_S`)。
        if _round_ok:
            _consec_fail = 0
            await _wait(0, ok=True)
        else:
            _consec_fail += 1
            await _wait(_consec_fail, ok=False)


@app.on_event("startup")
async def _start_cg_panel_loop():
    if os.environ.get("DISABLE_CG_PANEL_LOOP", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_cg_panel_loop())
        print("[CG-PANEL] ✅ panel daily-bar sync loop scheduled")


@app.on_event("startup")
async def _start_treasury_loop():
    if os.environ.get("DISABLE_TREASURY_LOOP", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_treasury_decisions_loop())
        print("[TREASURY] ✅ decision-stream loop scheduled")


async def _outcome_tracker_loop():
    # small startup delay so the app is fully up before the first run
    await _asyncio.sleep(_boot_delay(120))
    while True:
        try:
            from src.data.signals.outcome_tracker import run_outcome_tracker
            summary = await run_outcome_tracker(dry_run=False)
            print(f"[OUTCOME] daily run — resolved={summary.get('resolved')} "
                  f"win={summary.get('wins')} loss={summary.get('losses')} "
                  f"written={summary.get('rows_written')}")
            _ok, _ref, _why = _classify(summary)
            await _beat("_outcome_tracker_loop", ok=_ok, refused=_ref, error=_why)
            # A-408-6: per-iteration record —— signal_outcomes 的写入端(S-405 点名的静默失败)。
            await _record_loop_attempt(
                "_outcome_tracker_loop",
                "ok" if _ok else "refused" if _ref else "error",
                reason=str(_why)[:400] if _why else None,
                # 12-08(S-976):加上 no_data / pending_examined —— 08-18 起每轮 resolved = 0、全进 no_data(跨源不可量),
                # 而这里只记了 resolved / rows_written,「写了 N 行」把「N 行都是不可量」盖住了 3.5 个月。
                detail={"resolved": summary.get("resolved"), "wins": summary.get("wins"),
                        "losses": summary.get("losses"), "rows_written": summary.get("rows_written"),
                        "no_data": summary.get("no_data"), "pending_examined": summary.get("pending_examined")},
                writer="src.api.main._outcome_tracker_loop")
        except Exception as _e:
            print(f"[OUTCOME] ⚠️  daily run failed: {_e}")
            await _beat("_outcome_tracker_loop", ok=False, error=str(_e))
            # A-408-6: per-iteration record (exception path).
            await _record_loop_attempt("_outcome_tracker_loop", "error",
                                       reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._outcome_tracker_loop")
        await _asyncio.sleep(_OUTCOME_INTERVAL_S)


@app.on_event("startup")
async def _start_outcome_tracker():
    if os.environ.get("DISABLE_OUTCOME_TRACKER", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_outcome_tracker_loop())
        print("[OUTCOME] ✅ daily outcome-tracker loop scheduled")


# ── S-361 · market_state_vectors 的写者上日程 ────────────────────────────────
# `market_state_writer.recompute_all` 存在于 2026-08-27 (S-245),能写,
# **全仓库零个调用者** —— 写了一次,从没上过日程。表因此停在 2026-08-05。
# 这是 `vdb_health.py` 开头那句话的又一次:「我建了这条 loop 的每一级,
# 一级都没让它流动。」Building the thing feels like finishing it, and a
# scheduler disagrees.
#
# **全量重算,不是增量** (S-232):z-score 跨整段历史,多一天就改变每个历史 z 值,
# 所以「只算今天再插一行」会把新行放进和旧行不同的坐标系 —— 而 RPC 的余弦
# 不会说,它照样返回一个数。`fetch_panel` 是分页的,内存有界。
#
# **心跳不经 `_classify`。** `RecomputeResult` 已经把「拒绝」(地板没过,没写,
# 系统健康)和「失败」(写出错了)分开了 —— S-220 记的就是把这两者压成一个
# status 的代价。让分类器去猜一个已经分好的东西,是把信息再丢一次。
_MARKET_STATE_INTERVAL_S = 24 * 3600   # daily
#: 12-12:最后一天的背景源还没到(`market_state_writer.trailing_gaps`)⇒ 那天先不写,1 小时后再算;
#: 连着 6 次还没到就回到每天一次(源停了的话,验收的「状态向量在更新」会在 3 天内变红,不靠这条循环自己喊)。
_MARKET_STATE_RETRY_S = 3600
_MARKET_STATE_MAX_RETRIES = 6


def _market_state_next_sleep(awaiting: bool, retries: int) -> tuple[float, int]:
    """纯函数:(下一次睡多久, 连续重试次数)。"""
    if awaiting and retries < _MARKET_STATE_MAX_RETRIES:
        return _MARKET_STATE_RETRY_S, retries + 1
    return _MARKET_STATE_INTERVAL_S, 0


async def _market_state_loop():
    await _asyncio.sleep(_boot_delay(150))
    _retries = 0
    while True:
        _awaiting = False
        try:
            from src.data.vector.market_state_writer import recompute_all
            res = await recompute_all()
            print(f"[MSV] daily recompute — ok={res.ok} refused={res.refused} "
                  f"rows={res.rows} pass={res.zscore_pass} "
                  f"{('· ' + res.reason) if res.reason else ''}")
            await _beat("_market_state_loop", ok=res.ok, refused=res.refused,
                        error=res.reason or None,
                        detail=res.loop_detail())
            # A-408-4: per-iteration record (success / refused / error path).
            # `res` is a StoreResult (typed object, not dict): .ok / .refused /
            # .reason / .rows / .zscore_pass. Same shape as `_cg_panel_loop`.
            await _record_loop_attempt(
                "_market_state_loop",
                "ok" if res.ok else "refused" if res.refused else "error",
                reason=str(res.reason)[:400] if res.reason else None,
                detail=res.loop_detail(),                # S-1000:每个背景维读到了多少 / 哪个没读到,也在里面
                writer="src.api.main._market_state_loop")
            _awaiting = bool((res.context or {}).get("awaiting"))
        except Exception as _e:
            print(f"[MSV] ⚠️  daily recompute failed: {_e}")
            await _beat("_market_state_loop", ok=False, error=str(_e))
            # A-408-4: per-iteration record (exception path).
            await _record_loop_attempt(
                "_market_state_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._market_state_loop")
        _sleep_s, _retries = _market_state_next_sleep(_awaiting, _retries)
        await _asyncio.sleep(_sleep_s)


@app.on_event("startup")
async def _start_market_state_loop():
    if os.environ.get("DISABLE_MARKET_STATE_LOOP", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_market_state_loop())
        print("[MSV] ✅ daily market-state-vector recompute loop scheduled")


# ── Prediction resolver loop — "resolve EVERY prediction" (causes/conviction/narrative) ──
# Generalises the signal outcome tracker to all sources → per-source hit rate + alpha
# written to prediction_outcomes. This is the read-back that mines the write-only logs
# (LOOP_ENGINEERING.md: turns the 88-insert/1-read imbalance around).
_PREDICTION_INTERVAL_S = 24 * 3600


async def _prediction_resolver_loop():
    await _asyncio.sleep(_boot_delay(240))   # after the signal outcome tracker warms
    while True:
        try:
            from src.data.signals.prediction_resolver import resolve_all_predictions
            res = await resolve_all_predictions(dry_run=False)
            # S-425:只打印 hit_rate 时,「0 行写入」「读失败」「整个来源抛异常」都显示成 None。
            summ = {s: (v.get("status"), v.get("rows_written"), v.get("examined"),
                        v.get("error")) for s, v in res.get("sources", {}).items()}
            print(f"[PRED] daily resolve — per-source (status, written, examined, error)={summ}")
            # 12-08:原来不论结果都记 ok —— 三个来源 3.5 个月一条没写,loop_attempt 里天天是 ok。现在每轮记下每个来源
            # 写了几条、还欠几条;有来源读失败 ⇒ error。
            _src = res.get("sources", {})
            _bad = [s for s, v in _src.items() if v.get("status") == "error"]
            await _record_loop_attempt(
                "_prediction_resolver_loop", "error" if _bad else "ok",
                reason=(f"读失败:{', '.join(_bad)}" if _bad else None),
                detail={s: {"written": v.get("rows_written"), "pending": v.get("pending"), "no_data": v.get("no_data"),
                            "status": v.get("status")} for s, v in _src.items()},
                writer="src.api.main._prediction_resolver_loop")
        except Exception as _e:
            print(f"[PRED] ⚠️  daily resolve failed: {_e}")
            await _iteration_error("_prediction_resolver_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(_PREDICTION_INTERVAL_S)


@app.on_event("startup")
async def _start_prediction_resolver_loop():
    if os.environ.get("DISABLE_PREDICTION_RESOLVER", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_prediction_resolver_loop())
        print("[PRED] ✅ daily prediction-resolver loop scheduled")


async def _frozen_skip(book_id: str, loop_name: str, tag: str, because: str = "") -> bool:
    """S-631(Jazz 10-20「先冻结了」):冻结的账本不起任务 —— 但要**说出来**:记一条心跳(refused)和一条
    loop_attempt(refused + 原因),否则停写会被判活器读成「死了」,下一个人会去把它修好。返回 True = 已冻结。"""
    from src.data.accounting.frozen import is_frozen, startup_note
    if not is_frozen(book_id):
        return False
    note = because + startup_note(book_id)
    print(f"[{tag}] ⏸ {note[:160]}")

    async def frozen_note_loop() -> None:
        # S-984:这两条记录各是一次网络往返。以前九个冻结循环的十八次往返是在启动处理函数里一个个等完的 ——
        # 排在应用开始接请求之前,库慢的时候开机就慢。判断(上面)是同步的;记录放进任务,启动不等它。
        # 名字带 _loop:开机探针按名字不起后台任务(S-161),这条记录就是后台任务;它写的正是 `loop_name` 的心跳,
        # 所以自己不另接心跳。
        await _beat(loop_name, ok=False, refused=True, error=note[:200])
        await _record_loop_attempt(loop_name, "refused", reason=note[:400], writer=f"src.api.main.{loop_name}")

    _asyncio.create_task(frozen_note_loop())
    return True


# ── Causal paper book — DEMOTED 2026-08-08 to RESEARCH RECORD per OVERSIGHT §3 P0 #2 ──
# S-103 measured β-confounding; S-105 measured cost > edge. 25-day forward paper
# retained for signal-trajectory continuity, NOT as product evidence. Loop kept
# running — the graveyard is the asset. See src/data/signals/causal_paper.py.
# Daily mark, weekly rebalance (the cost-validated deployable cadence). Turns the
# walk-forward candidate into a real, honest, LP-showable number. Binance reachable
# from the Singapore region. See src/data/signals/causal_paper.py.
_CAUSAL_PAPER_INTERVAL_S = 24 * 3600


async def _causal_paper_loop():
    await _asyncio.sleep(_boot_delay(360))   # 6 min warmup
    # S-286: wait for the valuation point BEFORE the first mark, not only after it.
    await _await_valuation_point()
    while True:
        try:
            from src.data.signals.causal_paper import mark_and_rebalance
            res, _ok, _ref, _why, _tries = await _mark_within_valuation_window(
                "_causal_paper_loop", lambda: mark_and_rebalance(dry_run=False))
            print(f"[CAUSAL-PAPER] mark — status={res.get('status')} nav={res.get('nav')} "
                  f"rebal={res.get('rebalanced')}")
            await _beat("_causal_paper_loop", ok=_ok, refused=_ref, error=_why,
                        detail={"attempts": _tries})
            # A-408-5: per-iteration record (success / refused / error).
            # `res` shape from mark_and_rebalance: {status, nav, rebalanced,
            # ...}; _ok/_ref/_why from valuation-window classifier.
            await _record_loop_attempt(
                "_causal_paper_loop",
                "ok" if _ok else "refused" if _ref else "error",
                reason=str(_why)[:400] if _why else None,
                detail={"status":     res.get("status"),
                        "nav":        res.get("nav"),
                        "rebalanced": res.get("rebalanced"),
                        "attempts":   _tries,
                        "ok":         _ok,
                        "refused":    _ref},
                writer="src.api.main._causal_paper_loop")
        except Exception as _e:
            print(f"[CAUSAL-PAPER] ⚠️  mark failed: {_e}")
            await _beat("_causal_paper_loop", ok=False, error=str(_e))
            # A-408-5: per-iteration record (exception path).
            await _record_loop_attempt(
                "_causal_paper_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._causal_paper_loop")
        await _asyncio.sleep(_CAUSAL_PAPER_INTERVAL_S)


@app.on_event("startup")
async def _start_causal_paper_loop():
    if await _frozen_skip("causal_paper", "_causal_paper_loop", "CAUSAL-PAPER"):
        return
    if os.environ.get("DISABLE_CAUSAL_PAPER", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_causal_paper_loop())
        print("[CAUSAL-PAPER] ✅ daily causal paper-book loop scheduled")


# ── 顶格 RWA paper sleeve — live forward track record of the volume-gated rule ──
# Can't be backtest-validated (instrument class all-2026); accrues forward instead.
# See src/data/signals/dingge_paper.py.
async def _dingge_paper_loop():
    await _asyncio.sleep(_boot_delay(420))   # 7 min warmup
    # S-286: wait for the valuation point BEFORE the first mark, not only after it.
    await _await_valuation_point()
    while True:
        try:
            from src.data.signals.dingge_paper import mark_and_trade
            res, _ok, _ref, _why, _tries = await _mark_within_valuation_window(
                "_dingge_paper_loop", lambda: mark_and_trade(dry_run=False))
            print(f"[DINGGE-PAPER] mark — status={res.get('status')} nav={res.get('nav')} "
                  f"open={res.get('open')} +{res.get('opened_today')}/-{res.get('closed_today')}")
            await _beat("_dingge_paper_loop", ok=_ok, refused=_ref, error=_why,
                        detail={"attempts": _tries})
            # A-408-5: per-iteration record (success / refused / error).
            await _record_loop_attempt(
                "_dingge_paper_loop",
                "ok" if _ok else "refused" if _ref else "error",
                reason=str(_why)[:400] if _why else None,
                detail={"status":        res.get("status"),
                        "nav":           res.get("nav"),
                        "open":          res.get("open"),
                        "opened_today":  res.get("opened_today"),
                        "closed_today":  res.get("closed_today"),
                        "attempts":      _tries,
                        "ok":            _ok,
                        "refused":       _ref},
                writer="src.api.main._dingge_paper_loop")
        except Exception as _e:
            print(f"[DINGGE-PAPER] ⚠️  mark failed: {_e}")
            await _beat("_dingge_paper_loop", ok=False, error=str(_e))
            # A-408-5: per-iteration record (exception path).
            await _record_loop_attempt(
                "_dingge_paper_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._dingge_paper_loop")
        await _sleep_until_utc(*_valuation_point_utc())      # S-283 valuation point


@app.on_event("startup")
async def _start_dingge_paper_loop():
    if await _frozen_skip("dingge_paper", "_dingge_paper_loop", "DINGGE-PAPER"):
        return
    if os.environ.get("DISABLE_DINGGE_PAPER", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_dingge_paper_loop())
        print("[DINGGE-PAPER] ✅ daily 顶格 RWA paper-sleeve loop scheduled")


# ── Combined book — DEMOTED 2026-08-08 to RESEARCH RECORD per OVERSIGHT §3 P0 #2 ────
# S-103 + S-105 refuted the L/S construction; 23-day forward paper retained for
# signal-trajectory continuity, NOT as product evidence. Loop kept running so the
# factory self-recalibration observation isn't dropped. Graveyard is the asset.
# Stage 3 of the loop-as-factory: one market-neutral book = the ensemble, marked daily.
async def _combined_book_loop():
    await _asyncio.sleep(_boot_delay(480))   # 8 min warmup
    # S-286: wait for the valuation point BEFORE the first mark, not only after it.
    await _await_valuation_point()
    while True:
        try:
            from src.data.signals.combined_book import mark_and_rebalance
            res, _ok, _ref, _why, _tries = await _mark_within_valuation_window(
                "_combined_book_loop", lambda: mark_and_rebalance(dry_run=False))
            print(f"[COMBINED-BOOK] mark — status={res.get('status')} nav={res.get('nav')} "
                  f"rebal={res.get('rebalanced')}")
            await _beat("_combined_book_loop", ok=_ok, refused=_ref, error=_why,
                        detail={"attempts": _tries})
            # A-408-5: per-iteration record (success / refused / error).
            await _record_loop_attempt(
                "_combined_book_loop",
                "ok" if _ok else "refused" if _ref else "error",
                reason=str(_why)[:400] if _why else None,
                detail={"status":     res.get("status"),
                        "nav":        res.get("nav"),
                        "rebalanced": res.get("rebalanced"),
                        "attempts":   _tries,
                        "ok":         _ok,
                        "refused":    _ref},
                writer="src.api.main._combined_book_loop")
        except Exception as _e:
            print(f"[COMBINED-BOOK] ⚠️  mark failed: {_e}")
            await _beat("_combined_book_loop", ok=False, error=str(_e))
            # A-408-5: per-iteration record (exception path).
            await _record_loop_attempt(
                "_combined_book_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._combined_book_loop")
        await _sleep_until_utc(*_valuation_point_utc())      # S-283 valuation point


@app.on_event("startup")
async def _start_combined_book_loop():
    if await _frozen_skip("combined_book", "_combined_book_loop", "COMBINED-BOOK"):
        return
    if os.environ.get("DISABLE_COMBINED_BOOK", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_combined_book_loop())
        print("[COMBINED-BOOK] ✅ daily combined-book NAV loop scheduled")


# ── Scalable book — DEMOTED 2026-08-08 to RESEARCH RECORD per OVERSIGHT §3 P0 #2 ──
# S-103 + S-105 refuted the L/S construction; 22-day forward paper retained for
# TREND-sleeve capacity verification (the only OVERSIGHT §2.3-surviving shape candidate
# for a DIRECTIONAL beta sleeve, not this market-neutral construction). Loop kept running.
# The high-capacity, vol-targeted book on the deepest instruments. See src/data/signals/scalable_paper.py.
async def _scalable_book_loop():
    await _asyncio.sleep(_boot_delay(540))   # 9 min warmup
    # S-286: wait for the valuation point BEFORE the first mark, not only after it.
    await _await_valuation_point()
    while True:
        try:
            from src.data.signals.scalable_paper import mark_and_rebalance
            res, _ok, _ref, _why, _tries = await _mark_within_valuation_window(
                "_scalable_book_loop", lambda: mark_and_rebalance(dry_run=False))
            print(f"[SCALABLE-BOOK] mark — status={res.get('status')} nav={res.get('nav')} "
                  f"rebal={res.get('rebalanced')}")
            await _beat("_scalable_book_loop", ok=_ok, refused=_ref, error=_why,
                        detail={"attempts": _tries})
            # A-408-5: per-iteration record (success / refused / error).
            await _record_loop_attempt(
                "_scalable_book_loop",
                "ok" if _ok else "refused" if _ref else "error",
                reason=str(_why)[:400] if _why else None,
                detail={"status":     res.get("status"),
                        "nav":        res.get("nav"),
                        "rebalanced": res.get("rebalanced"),
                        "attempts":   _tries,
                        "ok":         _ok,
                        "refused":    _ref},
                writer="src.api.main._scalable_book_loop")
        except Exception as _e:
            print(f"[SCALABLE-BOOK] ⚠️  mark failed: {_e}")
            await _beat("_scalable_book_loop", ok=False, error=str(_e))
            # A-408-5: per-iteration record (exception path).
            await _record_loop_attempt(
                "_scalable_book_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._scalable_book_loop")
        await _sleep_until_utc(*_valuation_point_utc())      # S-283 valuation point


@app.on_event("startup")
async def _start_scalable_book_loop():
    if await _frozen_skip("scalable_book", "_scalable_book_loop", "SCALABLE-BOOK"):
        return
    if os.environ.get("DISABLE_SCALABLE_BOOK", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_scalable_book_loop())
        print("[SCALABLE-BOOK] ✅ daily scalable-book NAV loop scheduled")


# ── ① BETA CORE — the product book, and the benchmark for every book above ──
# Oversight review 2026-08-07: all five books accruing forward record were long/short,
# gross ~1.0, market neutral — the ④ construction CLAUDE.md says discards beta by
# construction, refuted again the same day by S-103 and S-105. Layer ①, which the return
# hierarchy calls the FoF core AND the benchmark every sleeve is measured against, had
# ZERO forward days. This loop exists because the 60-day gate is calendar-bound: the
# cheapest possible day to start is today, and every other book lacks a benchmark until
# this one runs. See src/data/signals/beta_core_paper.py.
async def _beta_core_loop():
    await _asyncio.sleep(_boot_delay(600))   # 10 min warmup — after the panel loaders are warm
    # S-286: wait for the valuation point BEFORE the first mark, not only after it.
    await _await_valuation_point()
    while True:
        try:
            from src.data.signals.beta_core_paper import mark_and_rebalance
            res, _ok, _ref, _why, _tries = await _mark_within_valuation_window(
                "_beta_core_loop", lambda: mark_and_rebalance(dry_run=False))
            print(f"[BETA-CORE] mark — status={res.get('status')} nav={res.get('nav')} "
                  f"bench={res.get('benchmark_nav')} excess={res.get('excess_pct')}% "
                  f"cap={res.get('exposure_cap')} regime={res.get('regime')}")
            await _beat("_beta_core_loop", ok=_ok, refused=_ref, error=_why,
                        detail={"attempts": _tries})
            # A-408-5: per-iteration record (success / refused / error).
            # `_beta_core_loop` is the FoF benchmark (every other book is
            # measured against it per return hierarchy) — its visibility is
            # load-bearing. Capture nav + benchmark + regime + cap so the
            # audit shows the actual NAV state, not just "ok".
            await _record_loop_attempt(
                "_beta_core_loop",
                "ok" if _ok else "refused" if _ref else "error",
                reason=str(_why)[:400] if _why else None,
                detail={"status":       res.get("status"),
                        "nav":          res.get("nav"),
                        "benchmark_nav": res.get("benchmark_nav"),
                        "excess_pct":   res.get("excess_pct"),
                        "exposure_cap": res.get("exposure_cap"),
                        "regime":       res.get("regime"),
                        "attempts":     _tries,
                        "ok":           _ok,
                        "refused":      _ref},
                writer="src.api.main._beta_core_loop")
        except Exception as _e:
            print(f"[BETA-CORE] ⚠️  mark failed: {_e}")
            await _beat("_beta_core_loop", ok=False, error=str(_e))
            # A-408-5: per-iteration record (exception path).
            await _record_loop_attempt(
                "_beta_core_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._beta_core_loop")
        await _sleep_until_utc(*_valuation_point_utc())      # S-283 valuation point


# ── USAGE METERING — the substrate an invoice stands on ──────────────────────
# Measured 2026-08-11: usage existed ONLY in Redis under a 24h TTL, and
# api_keys.request_count was incremented by nothing. There was no basis to bill
# from — not "billing is unbuilt", the usage itself did not survive a day. Same
# shape as S-105 (the strategy library in a 24h-TTL Redis key), on revenue.
#
# Redis stays the hot counter; this flushes it. Writing Postgres per request would
# put the database on the request path, which is the 2026-07-29 saturation P0.
async def _metering_flush_loop():
    from src.api.metering import FLUSH_INTERVAL_S, flush_usage
    await _asyncio.sleep(_boot_delay(120))          # let the app settle before touching Redis
    while True:
        try:
            res = await flush_usage()
            if res.get("status") == "failed":
                print(f"[METERING] ⚠️  flush failed: {res}")
            elif res.get("status") == "ok":
                print(f"[METERING] flushed {res.get('n')} key-days for {res.get('date')}")
            await _iteration_result("_metering_flush_loop", res, ok_key="status")   # S-564 / T-061;10-30 记真话
        except Exception as _e:
            print(f"[METERING] ⚠️  loop error: {_e}")
            await _iteration_error("_metering_flush_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(FLUSH_INTERVAL_S)


@app.on_event("startup")
async def _announce_role():
    """FIRST thing in the log. The alternative is learning the process's role
    and its missing credentials from a stack trace at 01:00, which is exactly
    how 2026-08-11→12 was spent."""
    print(_role_banner())


@app.on_event("startup")
async def _start_metering_loop():
    if os.environ.get("DISABLE_METERING", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_metering_flush_loop())
        print("[METERING] ✅ usage flush loop scheduled (Redis → api_usage)")


@app.on_event("startup")
async def _start_beta_core_loop():
    if os.environ.get("DISABLE_BETA_CORE", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_beta_core_loop())
        print("[BETA-CORE] ✅ daily ① beta-core NAV loop scheduled (the product book)")


# ── §5b two-layer book — forward OOS clock for the V5c core × C regime overlay ──
# R57 validated the ARCHITECTURE but found the V5c core structurally dead (2.7% engaged
# since 2025-11). This sleeve marks daily anyway — a flat day is a real observation — and
# holds ZERO size while core_state == dead. The §CORE-BAKEOFF winner hot-swaps in via the
# Redis key `two_layer_paper:core` with no code deploy. See src/data/signals/two_layer_paper.py.
async def _two_layer_paper_loop():
    await _asyncio.sleep(_boot_delay(600))   # 10 min warmup
    # S-286: wait for the valuation point BEFORE the first mark, not only after it.
    await _await_valuation_point()
    while True:
        try:
            from src.data.signals.two_layer_paper import mark_and_rebalance
            res, _ok, _ref, _why, _tries = await _mark_within_valuation_window(
                "_two_layer_paper_loop", lambda: mark_and_rebalance(dry_run=False))
            print(f"[TWO-LAYER] mark — status={res.get('status')} nav={res.get('nav')} "
                  f"book_state={res.get('book_state')} gross={res.get('gross')}")
            await _beat("_two_layer_paper_loop", ok=_ok, refused=_ref, error=_why,
                        detail={"attempts": _tries})
            # A-408-5: per-iteration record (success / refused / error).
            # §5b two-layer paper book — captures gross + book_state.
            await _record_loop_attempt(
                "_two_layer_paper_loop",
                "ok" if _ok else "refused" if _ref else "error",
                reason=str(_why)[:400] if _why else None,
                detail={"status":     res.get("status"),
                        "nav":        res.get("nav"),
                        "book_state": res.get("book_state"),
                        "gross":      res.get("gross"),
                        "attempts":   _tries,
                        "ok":         _ok,
                        "refused":    _ref},
                writer="src.api.main._two_layer_paper_loop")
        except Exception as _e:
            print(f"[TWO-LAYER] ⚠️  mark failed: {_e}")
            await _beat("_two_layer_paper_loop", ok=False, error=str(_e))
            # A-408-5: per-iteration record (exception path).
            await _record_loop_attempt(
                "_two_layer_paper_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._two_layer_paper_loop")
        await _sleep_until_utc(*_valuation_point_utc())      # S-283 valuation point


@app.on_event("startup")
async def _start_two_layer_paper_loop():
    if await _frozen_skip("two_layer_paper", "_two_layer_paper_loop", "TWO-LAYER"):
        return
    if os.environ.get("DISABLE_TWO_LAYER_PAPER", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_two_layer_paper_loop())
        print("[TWO-LAYER] ✅ daily §5b two-layer paper-book loop scheduled")


# ── R65 fusion paper book — forward-committed live R64 cell (Seth, 2026-07-21) ──
# R64 verified the 2-sleeve fusion (25% R46 pillar_O + 75% R62 fade-the-crowd gated) passes
# 3/3 deployment gates. R65 deploys it as a live paper book so §P1's forward clock starts
# running, and replaces the CRUDE $5M capacity with a real number via fill-attribution as
# live price/ADV accumulates. Detector + cell constants are FROZEN at production time.
# See src/data/signals/fusion_paper.py for the §P1/§P2 architecture.
async def _fusion_paper_loop():
    await _asyncio.sleep(_boot_delay(660))   # 11 min warmup
    # S-286: wait for the valuation point BEFORE the first mark, not only after it.
    await _await_valuation_point()
    while True:
        try:
            from src.data.signals.fusion_paper import mark_and_rebalance
            res, _ok, _ref, _why, _tries = await _mark_within_valuation_window(
                "_fusion_paper_loop", lambda: mark_and_rebalance(dry_run=False))
            print(f"[FUSION-PAPER] mark — status={res.get('status')} nav={res.get('nav')} "
                  f"gross={res.get('gross')} fill={res.get('fill_ratio_overall')} "
                  f"cap={res.get('capacity_status')} det={res.get('detector_fired_today')} "
                  f"n_days={res.get('n_days_marked')} validated={res.get('validated')}")
            await _beat("_fusion_paper_loop", ok=_ok, refused=_ref, error=_why,
                        detail={"attempts": _tries})
            # A-408-5: per-iteration record (success / refused / error).
            # R64/R65 fusion book — fill_ratio + capacity_status are
            # load-bearing for forward track record.
            await _record_loop_attempt(
                "_fusion_paper_loop",
                "ok" if _ok else "refused" if _ref else "error",
                reason=str(_why)[:400] if _why else None,
                detail={"status":          res.get("status"),
                        "nav":             res.get("nav"),
                        "gross":           res.get("gross"),
                        "fill_ratio":      res.get("fill_ratio_overall"),
                        "capacity_status": res.get("capacity_status"),
                        "detector_fired":  res.get("detector_fired_today"),
                        "n_days_marked":   res.get("n_days_marked"),
                        "validated":       res.get("validated"),
                        "attempts":        _tries,
                        "ok":              _ok,
                        "refused":         _ref},
                writer="src.api.main._fusion_paper_loop")
        except Exception as _e:
            print(f"[FUSION-PAPER] ⚠️  mark failed: {_e}")
            await _beat("_fusion_paper_loop", ok=False, error=str(_e))
            # A-408-5: per-iteration record (exception path).
            await _record_loop_attempt(
                "_fusion_paper_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._fusion_paper_loop")
        await _sleep_until_utc(*_valuation_point_utc())      # S-283 valuation point


@app.on_event("startup")
async def _start_fusion_paper_loop():
    if await _frozen_skip("fusion_paper", "_fusion_paper_loop", "FUSION-PAPER"):
        return
    if os.environ.get("DISABLE_FUSION_PAPER", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_fusion_paper_loop())
        print("[FUSION-PAPER] ✅ daily R64 fusion paper-book loop scheduled")


# ── R66 fusion paper tracking — daily monitoring of the deployed R64 cell ─────
# R65 starts the forward NAV clock; R66 adds the judgment layer: live-vs-OOS Sharpe
# gap, detector fire-rate, measured capacity evolution, validation countdown, and
# §P3 lifecycle events. Monitoring is read-only and never retunes the frozen cell.
async def _fusion_paper_tracking_loop():
    await _asyncio.sleep(_boot_delay(900))   # 15 min warmup; let the first fusion mark settle
    while True:
        try:
            from src.research.validation.fusion_paper_tracking import compute_tracking_snapshot
            snap = await compute_tracking_snapshot()
            v = snap.get("validation_countdown", {})
            s = snap.get("sharpe_gap", {})
            d = snap.get("detector_fire", {})
            c = snap.get("capacity", {})
            events = snap.get("lifecycle_events", [])
            print(f"[FUSION-TRACK] day={v.get('n_days_marked')}/{v.get('validation_threshold_days')} "
                  f"validated={v.get('validated')} sharpe_gap={s.get('status')} "
                  f"det_fire={d.get('status')}({d.get('fire_rate')}) cap={c.get('status')} "
                  f"events={len(events)}({[e['event_type'] for e in events]})")
            await _iteration_ok("_fusion_paper_tracking_loop")   # S-564 / T-061
        except Exception as _e:
            print(f"[FUSION-TRACK] ⚠️  compute failed: {_e}")
            await _iteration_error("_fusion_paper_tracking_loop", _e)   # S-564 / T-061
        await _sleep_until_utc(*_valuation_point_utc())      # S-283 valuation point


@app.on_event("startup")
async def _start_fusion_paper_tracking_loop():
    # 12-08:只盯 fusion paper 这本账(已冻结)⇒ 跟着冻结(frozen.py 的 also),解冻自动恢复
    if await _frozen_skip("fusion_paper", "_fusion_paper_tracking_loop", "FUSION-TRACK",
                          because="这条循环跟踪的是 fusion paper 的前向 NAV,而那本账已冻结 —— "):
        return
    if os.environ.get("DISABLE_FUSION_TRACK", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_fusion_paper_tracking_loop())
        print("[FUSION-TRACK] ✅ daily R66 fusion-paper tracking loop scheduled")


# ── Strategy-2 R76 paper book — forward-committed live R76 cell (Seth, 2026-08-24) ──
# R76 verified as a standalone L/S clears 3/3 deployment gates on the 770-day panel
# (gross_t=+2.06, OOS_t=+2.47, 5/6 windows positive). R76 is the ONLY survivor of
# the cross-sectional funding-residual family (LEVEL=✓ / IVOL=PARTIAL / MOMENTUM=PARTIAL)
# and is the leg that made R77 fusion work. Mark-to-market from live Binance fapi
# close + funding data; file-based state to avoid Supabase auth complexity.
# See src/data/signals/r76_strategy2_paper.py for the §Strategy-2 architecture.
async def _r76_paper_loop():
    await _asyncio.sleep(_boot_delay(720))   # 12 min warmup (stagger from fusion_paper's 11 min)
    # S-286: wait for the valuation point BEFORE the first mark, not only after it.
    await _await_valuation_point()
    while True:
        try:
            from src.data.signals.r76_strategy2_paper import mark_and_rebalance
            res = await mark_and_rebalance(dry_run=False)
            print(f"[R76-PAPER] mark — status={res.get('status')} nav={res.get('nav')} "
                  f"gross={res.get('gross')} n={res.get('n')} "
                  f"n_days={res.get('n_days_marked')} validated={res.get('validated')}")
            # status ∈ marked / ok / already_marked / skipped(都是正常)· no_data(拒绝:没价不记账)
            await _iteration_result("_r76_paper_loop", {**res, "status": {"marked": "ok", "already_marked": "ok", "no_data": "refused"}.get(res.get("status"), res.get("status")),
                                                        "refused": res.get("status") == "no_data"}, ok_key="status")   # 10-30 记真话
        except Exception as _e:
            print(f"[R76-PAPER] ⚠️  mark failed: {_e}")
            await _iteration_error("_r76_paper_loop", _e)   # S-564 / T-061
        await _sleep_until_utc(*_valuation_point_utc())      # S-283 valuation point


@app.on_event("startup")
async def _start_r76_paper_loop():
    if os.environ.get("DISABLE_R76_PAPER", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_r76_paper_loop())
        print("[R76-PAPER] ✅ daily R76 strategy-2 paper-book loop scheduled")


# ── ⓠ REGIME OVERRIDE paper track — parallel paper NAV under the enforcer (Seth, 2026-08-08) ──
# Per Jazz direction 2026-08-06: feed the ⓠ enforcer into the R64 fusion paper book as a
# PARALLEL paper-only NAV curve. This is NOT a live override — it's the 60-day forward
# paper test (per STRATEGY_PLAYBOOK.md §P3) that lets us evaluate the enforcer's value
# before any live promotion. Runs 12 min after boot (just after FUSION-PAPER's 11 min
# warmup, so today's R64 NAV is available) and daily thereafter.
async def _fusion_paper_regime_track_loop():
    await _asyncio.sleep(_boot_delay(720))   # 12 min warmup — let FUSION-PAPER (11 min) mark first
    while True:
        try:
            from src.research.validation.fusion_paper_regime_track import compute_today_track_ex
            from datetime import datetime, timezone
            today = datetime.now(timezone.utc).date().isoformat()
            # T-062: 「跑了」≠「写成了」。旧写法拿到 None(没写成)照样记 ok ——
            # 于是 loop_attempt 里天天是 ok,表里一行都没有。改用 compute_today_track_ex:
            # 它把「为什么没有行」带回来,这里记成带原因的拒绝。
            # S-427/S-429: 它里面是同步的 Supabase 读+写 ⇒ 走线程,不许把事件循环停住。
            res = await _asyncio.to_thread(compute_today_track_ex, today_iso=today)
            row = res.get("row")
            if row is None:
                print(f"[FUSION-REGIME] no row for {today} — {res.get('reason')}")
            else:
                print(f"[FUSION-REGIME] {today} band={row['band']} cap={row['exposure_cap']} "
                      f"r77_ret={row['r77_daily_return']:+.4f} regime_pnl={row['regime_pnl_usd']:+.2f} "
                      f"regime_nav={row['regime_nav_usd']:.2f}")
            if res.get("status") == "ok" and row is not None:
                await _iteration_result("_fusion_paper_regime_track_loop",
                                        {"status": "ok", "rows": 1}, ok_key="status")
            else:
                await _iteration_result("_fusion_paper_regime_track_loop",
                                        {"status": "refused" if res.get("status") == "skipped" else "failed",
                                         "reason": res.get("reason"), "rows": 0}, ok_key="status")
        except Exception as _e:
            print(f"[FUSION-REGIME] ⚠️  compute failed: {_e}")
            await _iteration_error("_fusion_paper_regime_track_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(24 * 3600)


@app.on_event("startup")
async def _start_fusion_paper_regime_track_loop():
    # 12-08:ⓠ 覆盖叠在 fusion paper 的 R64 NAV 上;那本账冻结 ⇒ 这条天天以「没有 R64 NAV」拒绝,读起来像数据缺口 —— 跟着冻结
    if await _frozen_skip("fusion_paper", "_fusion_paper_regime_track_loop", "FUSION-REGIME",
                          because="这条循环把 ⓠ 覆盖叠在 fusion paper 的 R64 NAV 上,而那本账已冻结 —— "):
        return
    if os.environ.get("DISABLE_FUSION_REGIME", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_fusion_paper_regime_track_loop())
        print("[FUSION-REGIME] ✅ daily ⓠ regime override paper-track loop scheduled")


# ── Strategy 3 — Pod Aggregator paper book (Seth, 2026-08-23, M-79 frozen cell) ──
# Aggregates the three frozen cross-sectional legs (R46 pillar_O + R62 funding-z + R76
# funding residual) inside a single book with three safety properties the sandbox
# verdict cleared — cross-pod correlation gate (max |corr| < 0.30), vol targeting
# (12% ann), per-pod DD circuit breaker (-15%). Pure PAPER — no live orders.
# Daily mark + rebalance; idempotent per calendar day in pod_aggregator_paper.py.
# Spec: docs/STRATEGY_3_POD_AGGREGATOR.md · frozen cell: w_R46=0.34/w_R62=0.33/w_R76=0.33
async def _pod_aggregator_loop():
    await _asyncio.sleep(_boot_delay(720))   # 12 min warmup — same offset as FUSION-REGIME
    # S-286: wait for the valuation point BEFORE the first mark, not only after it.
    await _await_valuation_point()
    while True:
        try:
            from src.data.signals.pod_aggregator_paper import mark_and_rebalance
            res = await mark_and_rebalance(dry_run=False)
            print(f"[POD-AGG] mark — status={res.get('status')} nav={res.get('nav')} "
                  f"weights={res.get('weights')} max_corr={res.get('max_corr_retained')} "
                  f"survivors={res.get('survivors')} breakers={res.get('breakers_tripped')} "
                  f"n_days={res.get('n_days_marked')}")
            _ok, _ref, _why = _classify(res)
            await _beat("_pod_aggregator_loop", ok=_ok, refused=_ref, error=_why)
            # A-408-6: per-iteration record —— M-79 冻结格子:权重 / 相关门 / 存活 / 熔断都要留痕。
            await _record_loop_attempt(
                "_pod_aggregator_loop",
                "ok" if _ok else "refused" if _ref else "error",
                reason=str(_why)[:400] if _why else None,
                detail={"status": res.get("status"), "nav": res.get("nav"), "weights": res.get("weights"),
                        "max_corr_retained": res.get("max_corr_retained"), "survivors": res.get("survivors"),
                        "breakers_tripped": res.get("breakers_tripped"), "n_days_marked": res.get("n_days_marked")},
                writer="src.api.main._pod_aggregator_loop")
        except Exception as _e:
            print(f"[POD-AGG] ⚠️  mark failed: {_e}")
            await _beat("_pod_aggregator_loop", ok=False, error=str(_e))
            # A-408-6: per-iteration record (exception path).
            await _record_loop_attempt("_pod_aggregator_loop", "error",
                                       reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._pod_aggregator_loop")
        await _sleep_until_utc(*_valuation_point_utc())      # S-283 valuation point


@app.on_event("startup")
async def _start_pod_aggregator_loop():
    if os.environ.get("DISABLE_POD_AGGREGATOR", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_pod_aggregator_loop())
        print("[POD-AGG] ✅ daily pod-aggregator paper-book loop scheduled")


# ── Strategy 4 — Cross-Asset Factor Tilt paper book (Seth, 2026-08-23, M-80 frozen cell) ──
# Long-only tilt over the 58-asset universe (41 crypto + 17 TradFi ETFs) ranked by composite
# z_quality + z_momentum + z_lowrisk, sized by H3.2 conviction [0.5, 1.75], vol-targeted to
# 12% ann. Default long-only posture (CLAUDE.md canonical); zero shorts. Pure PAPER.
# Daily mark + rebalance; idempotent per calendar day in factor_tilt_paper.py.
# Spec: docs/STRATEGY_4_FACTOR_TILT.md · sandbox verdict NEUTRAL (gross_t=+3.86 ✓, OOS_t=+1.11 ✗)
async def _factor_tilt_loop():
    await _asyncio.sleep(_boot_delay(780))   # 13 min warmup — one minute after POD-AGG
    # S-286: wait for the valuation point BEFORE the first mark, not only after it.
    await _await_valuation_point()
    while True:
        try:
            from src.data.signals.factor_tilt_paper import mark_and_rebalance
            res = await mark_and_rebalance(dry_run=False)
            print(f"[FACTOR-TILT] mark — status={res.get('status')} nav={res.get('nav')} "
                  f"today_ret={res.get('today_return')} "
                  f"factor_sharpe={res.get('factor_sharpe_attribution')} "
                  f"max_share={res.get('max_single_factor_sharpe_share')} "
                  f"n_days={res.get('n_days_marked')}")
            _ok, _ref, _why = _classify(res)
            await _beat("_factor_tilt_loop", ok=_ok, refused=_ref, error=_why)
            # A-408-5: per-iteration record (success / refused / error).
            # Class B — uses _classify(res) directly (no valuation-window).
            # Capture factor attribution so the audit shows the actual
            # factor-sharpe distribution, not just "ok".
            await _record_loop_attempt(
                "_factor_tilt_loop",
                "ok" if _ok else "refused" if _ref else "error",
                reason=str(_why)[:400] if _why else None,
                detail={"status":         res.get("status"),
                        "nav":            res.get("nav"),
                        "today_return":   res.get("today_return"),
                        "factor_sharpe":  res.get("factor_sharpe_attribution"),
                        "max_share":      res.get("max_single_factor_sharpe_share"),
                        "n_days_marked":  res.get("n_days_marked"),
                        "ok":             _ok,
                        "refused":        _ref},
                writer="src.api.main._factor_tilt_loop")
        except Exception as _e:
            print(f"[FACTOR-TILT] ⚠️  mark failed: {_e}")
            await _beat("_factor_tilt_loop", ok=False, error=str(_e))
            # A-408-5: per-iteration record (exception path).
            await _record_loop_attempt(
                "_factor_tilt_loop", "error",
                reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                writer="src.api.main._factor_tilt_loop")
        await _sleep_until_utc(*_valuation_point_utc())      # S-283 valuation point


@app.on_event("startup")
async def _start_factor_tilt_loop():
    if os.environ.get("DISABLE_FACTOR_TILT", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_factor_tilt_loop())
        print("[FACTOR-TILT] ✅ daily factor-tilt paper-book loop scheduled")


# ── Signal factory recalibration — Stage 4: the loop's learning turn (weekly) ──
# Re-runs the factory, rewrites the nucleus blend to Redis (combined book self-recalibrates as
# signals decay), logs the batch to experiment_runs. This is what makes it a machine, not a script.
async def _factory_recalibrate_loop():
    await _asyncio.sleep(_boot_delay(900))   # 15 min warmup (heavy: loads panel + all signals)
    while True:
        try:
            from src.research.factory.signal_factory import recalibrate_and_log
            res = await recalibrate_and_log()
            print(f"[FACTORY] recalibrated — nucleus={res.get('nucleus')} "
                  f"combined_sharpe={res.get('combined_sharpe')} enb={res.get('enb')}")
            await _iteration_ok("_factory_recalibrate_loop")   # S-564 / T-061
        except Exception as _e:
            print(f"[FACTORY] ⚠️  recalibrate failed: {_e}")
            await _iteration_error("_factory_recalibrate_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(7 * 24 * 3600)   # weekly


@app.on_event("startup")
async def _start_factory_recalibrate_loop():
    if os.environ.get("DISABLE_FACTORY", "").lower() in ("1", "true", "yes"):
        return
    # S-863:它重算的是 combined book 的权重;那本账冻结期间不跑(登记在 frozen.py 的 also 里,解冻自动恢复)。
    if await _frozen_skip("combined_book", "_factory_recalibrate_loop", "FACTORY",
                          because="这条循环重算的是 combined book 的权重,而那本账已冻结 —— "):
        return
    _asyncio.create_task(_factory_recalibrate_loop())
    print("[FACTORY] ✅ weekly signal-factory recalibration loop scheduled")


# ── Egress probe (S-607 follow-up) — which IP does this instance leave from, and does Binance let it in? ──
# Railway instances get a Binance 451 or not regardless of the preferred region; one `loop_attempt` row
# per probe (boot + every 6 h) with ip / country / org / fapi+spot status makes it a measured fact.
async def _egress_probe_loop():
    await _asyncio.sleep(_boot_delay(240))
    while True:
        try:
            from src.data.egress_probe import probe
            _out, _why, _det = await probe()
            await _record_loop_attempt("_egress_probe_loop", _out, reason=_why, detail=_det,
                                       writer="src.api.main._egress_probe_loop")
        except Exception as _e:
            await _iteration_error("_egress_probe_loop", _e)
        await _asyncio.sleep(6 * 3600)


@app.on_event("startup")
async def _start_egress_probe_loop():
    _asyncio.create_task(_egress_probe_loop())
    print("[EGRESS] ✅ egress probe scheduled (boot + 6 h)")


# ── Track-record refresh loop — self-tuning conviction ────────────────────────
# Recomputes signal_track_record (30d benchmark-relative outcomes; since S-540 aggregated from
# cis_standard_outcomes — the official daily-close series) daily → the Risk Meter's conviction tilt auto-recalibrates
# from fresh outcomes instead of a static snapshot. All in-DB (one RPC), idempotent.
_TRACKREC_INTERVAL_S = 24 * 3600


async def _track_record_loop():
    await _asyncio.sleep(_boot_delay(300))   # 5 min warmup; let outcome-tracker land fresh outcomes first
    while True:
        try:
            from src.api.store import supabase_rpc
            res = await supabase_rpc("refresh_signal_track_record")
            print(f"[TRACK-REC] refreshed signal_track_record — rows={res}")
            # S-299:这个循环没有 `status`,它的工作量就是**行数**。
            # `None` 是 RPC 失败,`0` 是跑通了没算出行 —— 两者都不是健康,
            # 但修法不同,所以分成 failing 与 refused。
            _n = res if isinstance(res, int) else (
                len(res) if isinstance(res, (list, tuple)) else None)
            _tr_err = (None if _n else
                       ("RPC 返回 None —— 刷新没跑成" if _n is None
                        else "刷新跑通但 0 行 —— 上游 cis_scores × ohlcv 没有可解析的对"))
            await _beat("_track_record_loop", ok=bool(_n), refused=(_n == 0), error=_tr_err)
            # A-408-6: per-iteration record。S-299:None(RPC 失败)与 0(上游没有可解析的对)修法不同,分开记。
            await _record_loop_attempt(
                "_track_record_loop",
                "ok" if (_n and _n > 0) else "refused" if _n == 0 else "error",
                reason=_tr_err,
                detail={"n_rows": _n, "rpc_failed": _n is None, "zero_rows": _n == 0},
                writer="src.api.main._track_record_loop")
        except Exception as _e:
            print(f"[TRACK-REC] ⚠️  refresh failed: {_e}")
            await _beat("_track_record_loop", ok=False, error=str(_e))
            # A-408-6: per-iteration record (exception path).
            await _record_loop_attempt("_track_record_loop", "error",
                                       reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._track_record_loop")
        await _asyncio.sleep(_TRACKREC_INTERVAL_S)


@app.on_event("startup")
async def _start_track_record_loop():
    if os.environ.get("DISABLE_TRACK_RECORD", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_track_record_loop())
        print("[TRACK-REC] ✅ daily track-record refresh loop scheduled")


# ── Regime-band snapshot loop ─────────────────────────────────────────────────
# Persists the current edge-map band reading (BTC 30d gradient → band → per-tier
# expected alpha) to Supabase `regime_band_log` daily, so the band signal accrues
# its own track record. Flows to the Mac warehouse via the same sync as CIS scores
# (Railway can't write the Mac fs directly — Supabase is the bridge).
_BAND_LOG_INTERVAL_S = 24 * 3600   # daily snapshot


async def _band_log_loop():
    await _asyncio.sleep(_boot_delay(420))   # 7 min warmup; let universe + edge map warm first
    while True:
        try:
            from src.api.routers.signals import log_regime_band
            await log_regime_band()
            await _iteration_ok("_band_log_loop")   # S-564 / T-061
        except Exception as _e:
            print(f"[BAND-LOG] ⚠️  snapshot failed: {_e}")
            await _iteration_error("_band_log_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(_BAND_LOG_INTERVAL_S)


@app.on_event("startup")
async def _start_band_log_loop():
    if os.environ.get("DISABLE_BAND_LOG", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_band_log_loop())
        print("[BAND-LOG] ✅ daily regime-band snapshot loop scheduled")


# ── D3 holder-concentration refresh loop ──────────────────────────────────────
# Warms the Moralis holder-concentration map into Redis so cause_proximity serves the
# D3 (on-chain) tier without ever blocking the universe path on a Moralis fetch. Gated
# on the CoinGecko key (T-004: source moved from Moralis to CG onchain top_holders). Holder concentration moves slowly →
# 6h cadence is plenty.
_HOLDER_REFRESH_INTERVAL_S = 6 * 3600


async def _holder_refresh_loop():
    """T-004:`holder_concentration_history` 自 2026-08-31 停写 —— 当时的源 Moralis 的 key 在 Railway 上没了,
    而这个循环**只在有 key 时才调度**,没有心跳、没有 loop_attempt,控制台看不见它死了。
    现在源换成 CoinGecko Analyst 的 onchain top_holders(S-268 早已登记;Jazz 10-06),循环总是调度:
    没有 CG key ⇒ 每轮记 refused 并让心跳失败;取到 0 个代币 ⇒ error(读不到 ≠ 没有)。
    """
    await _asyncio.sleep(_boot_delay(180))   # 3 min warmup
    while True:
        try:
            if not os.environ.get("COINGECKO_API_KEY"):
                _why = "COINGECKO_API_KEY 未设置 —— holder_concentration_history 停写"
                await _beat("_holder_refresh_loop", ok=False, refused=True, error=_why)
                await _record_loop_attempt("_holder_refresh_loop", "refused", reason=_why,
                                           writer="src.api.main._holder_refresh_loop")
            else:
                from src.data.cis.holder_provider import gate_refused, last_errors, refresh_holder_map
                m = await refresh_holder_map()
                print(f"[HOLDER] map refreshed — {len(m)} tokens")
                _ok = len(m) > 0
                # 12-10(S-992):一个都没取到分两种 —— CoinGecko 闸门不让问(当日额度用完 / 熔断中)是按设计拒绝,记 refused;
                # 真去问了没答上来才是 error。两种情况下上一份 map 都留着(refresh_holder_map 不再用空表盖掉它)。
                _gate = None if _ok else gate_refused(last_errors)
                _why = None if _ok else (_gate or ("0 个代币取到集中度 —— 读不到 ≠ 没有:"
                                                   + "; ".join(f"{k} {v}" for k, v in sorted(last_errors.items())[:3]))[:400])
                await _beat("_holder_refresh_loop", ok=_ok, refused=bool(_gate), detail={"tokens": len(m)}, error=_why)
                await _record_loop_attempt("_holder_refresh_loop", "ok" if _ok else ("refused" if _gate else "error"),
                                           reason=f"{len(m)} tokens" if _ok else _why,
                                           detail={"tokens": sorted(m)[:20], "not_fetched": sorted(last_errors)[:20]},
                                           writer="src.api.main._holder_refresh_loop")
        except Exception as _e:
            print(f"[HOLDER] ⚠️  refresh failed: {_e}")
            await _beat("_holder_refresh_loop", ok=False, error=f"{type(_e).__name__}: {str(_e)[:180]}")
            await _record_loop_attempt("_holder_refresh_loop", "error", reason=f"{type(_e).__name__}: {str(_e)[:300]}",
                                       writer="src.api.main._holder_refresh_loop")
        await _asyncio.sleep(_HOLDER_REFRESH_INTERVAL_S)


@app.on_event("startup")
async def _start_holder_refresh_loop():
    # T-004:没有 key 也调度 —— 让「停写」在控制台上是红的,而不是不存在。只有显式关闭才不调度。
    if os.environ.get("DISABLE_HOLDER_REFRESH", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_holder_refresh_loop())
        print("[HOLDER] ✅ D3 holder-concentration refresh loop scheduled (CoinGecko onchain top_holders)"
              + ("" if os.environ.get("COINGECKO_API_KEY") else " (COINGECKO_API_KEY missing → refused each round)"))
    else:
        print("[HOLDER] ⏸ holder refresh disabled (DISABLE_HOLDER_REFRESH)")


# ── Forward-supply refresh loop (the UPSTREAM cause) ──────────────────────────
# Warms {SYMBOL: forced-dilution overhang} into Redis from CoinGecko supply figures.
# Supply mechanics move slowly → 6h cadence. Feeds the conviction kernel as a cause factor.
_FWD_SUPPLY_INTERVAL_S = 6 * 3600


# Once-per-day guard so the cause SNAPSHOT (resolver input) is written once/day even
# though the live map refreshes every cycle. Upsert on (date,symbol) makes it redeploy-safe.
_cause_persist_state: dict = {}


async def _official_regime() -> str | None:
    """S-1005:快照里的 regime = 各个面上显示的那一个(正式序列的 `macro_regime`)。读不到 ⇒ None(那一列留空,不挡快照)。"""
    try:
        from src.api.routers.cis import get_cis_universe
        return (await get_cis_universe() or {}).get("macro_regime") or None
    except Exception as _e:                                           # noqa: BLE001
        print(f"[CAUSE] ⚠️  official regime for the snapshot unavailable: {type(_e).__name__}: {str(_e)[:120]}")
        return None


async def _cause_cis_universe() -> list | None:
    """S-1005:「因」的快照要带上写下那一刻各个面上显示的 CIS(正式序列:分、信号、regime)。
    两个写函数一直支持这个参数,两个调用点从来没传 —— 3,411 行那三列全空。读不到 ⇒ None(三列留空,不挡快照)。"""
    try:
        from src.api.routers.cis import get_cis_universe
        return (await get_cis_universe() or {}).get("universe") or None
    except Exception as _e:                                           # noqa: BLE001
        print(f"[CAUSE] ⚠️  CIS universe for the cause snapshot unavailable: {type(_e).__name__}: {str(_e)[:120]}")
        return None



async def _forward_supply_loop():
    await _asyncio.sleep(_boot_delay(240))   # 4 min warmup
    while True:
        try:
            import datetime as _dt
            from src.data.cis.forward_supply import refresh_forward_supply
            m = await refresh_forward_supply()
            print(f"[FWD-SUPPLY] map refreshed — {len(m)} assets")
            # Persist ONE daily snapshot → cause_snapshots_daily. This is the resolver's
            # input for the `forward_supply` prediction source; without it that source
            # never resolves (was silently the case — table empty). See prediction_resolver.
            _today = _dt.datetime.now(_dt.timezone.utc).date().isoformat()
            if m and _cause_persist_state.get("fwd") != _today:
                from src.data.cis.cause_persistence import persist_forward_supply_daily
                _n = await persist_forward_supply_daily(m, await _cause_cis_universe())
                if _n > 0:
                    _cause_persist_state["fwd"] = _today
                    print(f"[FWD-SUPPLY] 📸 daily cause snapshot persisted — {_n} rows")
            await _iteration_ok("_forward_supply_loop")   # S-564 / T-061
        except Exception as _e:
            print(f"[FWD-SUPPLY] ⚠️  refresh failed: {_e}")
            await _iteration_error("_forward_supply_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(_FWD_SUPPLY_INTERVAL_S)


@app.on_event("startup")
async def _start_forward_supply_loop():
    if os.environ.get("DISABLE_FWD_SUPPLY", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_forward_supply_loop())
        print("[FWD-SUPPLY] ✅ upstream forward-supply refresh loop scheduled")


# ── Positioning refresh loop (UPSTREAM cause #2 — reflexive leverage) ─────────
_POSITIONING_INTERVAL_S = 30 * 60   # funding/OI move faster than supply → 30 min


async def _positioning_loop():
    await _asyncio.sleep(_boot_delay(300))   # 5 min warmup
    while True:
        try:
            import datetime as _dt
            from src.data.cis.positioning import refresh_positioning
            m = await refresh_positioning()
            print(f"[POSITIONING] map refreshed — {len(m)} assets")
            # Daily cause snapshot (resolver input for the `positioning` source). Merges
            # into the same (date,symbol) row as forward_supply via on_conflict upsert.
            _today = _dt.datetime.now(_dt.timezone.utc).date().isoformat()
            if m and _cause_persist_state.get("pos") != _today:
                from src.data.cis.cause_persistence import persist_positioning_daily
                _n = await persist_positioning_daily(m, await _cause_cis_universe())
                if _n > 0:
                    _cause_persist_state["pos"] = _today
                    print(f"[POSITIONING] 📸 daily cause snapshot persisted — {_n} rows")
            await _iteration_ok("_positioning_loop")   # S-564 / T-061
        except Exception as _e:
            print(f"[POSITIONING] ⚠️  refresh failed: {_e}")
            await _iteration_error("_positioning_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(_POSITIONING_INTERVAL_S)


@app.on_event("startup")
async def _start_positioning_loop():
    if os.environ.get("DISABLE_POSITIONING", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_positioning_loop())
        print("[POSITIONING] ✅ upstream positioning refresh loop scheduled")


# ── Daily full-universe snapshot loop (data-durability guarantee) ─────────────
# Guarantees a daily cis_scores row for EVERY asset (T1 + T2), independent of the
# Mac Mini push. The push only carries the assets it chooses (T1 only since the
# 2026-06-06 engine change), which silently dropped the T2 half from history.
_SNAPSHOT_INTERVAL_S = 24 * 3600   # daily


async def _daily_snapshot_loop():
    await _asyncio.sleep(_boot_delay(300))   # let caches + universe warm first
    while True:
        try:
            from src.api.routers.cis import snapshot_full_universe_to_supabase
            res = await snapshot_full_universe_to_supabase()
            print(f"[SNAPSHOT] daily — ok={res.get('ok')} rows={res.get('rows')} "
                  f"T1={res.get('t1')} T2={res.get('t2')}")
            await _iteration_result("_daily_snapshot_loop", res)   # S-564 / T-061;10-30 记真话
        except Exception as _e:
            print(f"[SNAPSHOT] ⚠️  daily run failed: {_e}")
            await _iteration_error("_daily_snapshot_loop", _e)   # S-564 / T-061
        try:
            from src.api.routers.macro import daily_macro_brief_snapshot
            mres = await daily_macro_brief_snapshot()
            print(f"[SNAPSHOT] macro brief — ok={mres.get('ok')}")
        except Exception as _e:
            print(f"[SNAPSHOT] ⚠️  macro brief fallback failed: {_e}")
        try:
            # Daily conviction verdicts → conviction_verdicts_daily. This is the kernel's
            # own directional call (the deepest source per ARCHITECTURE.md) and the resolver's
            # input for the `conviction` prediction source — previously never persisted, so
            # that source could never accrue a track record. Upsert on (date,symbol).
            from src.api.routers.cis import get_cis_universe
            from src.api.routers.signals import compute_current_band
            from src.data.cis.conviction import rank_universe
            from src.data.cis.cause_persistence import persist_conviction_verdicts
            _cur = await compute_current_band()
            _u = (await get_cis_universe() or {}).get("universe", []) or []   # S-539:正式序列,版本边界 2026-10-12
            _rows = rank_universe(_u, _cur.get("tiers_now") or {}, _cur.get("current_band"))
            _cn = await persist_conviction_verdicts(
                _rows, band=_cur.get("current_band") or "?",
                regime=_cur.get("macro_regime") or "Unknown")
            print(f"[SNAPSHOT] conviction verdicts — {_cn} rows persisted")
        except Exception as _e:
            print(f"[SNAPSHOT] ⚠️  conviction persist failed: {_e}")
        try:
            # Daily narrative (NMA) snapshot → narrative_snapshots. 5th & final resolver
            # source; STRONG_NARRATIVE/NARRATIVE_FADE resolve, NEUTRAL is skipped. Bounded
            # to the 18 majors the engine maps to coin IDs.
            try:
                from src.data.narrative.narrative_engine import batch_narrative_signals
                from src.data.narrative import social_collector as _sc, orderflow_collector as _oc
            except ImportError:
                from data.narrative.narrative_engine import batch_narrative_signals
                from data.narrative import social_collector as _sc, orderflow_collector as _oc
            from src.data.cis.cause_persistence import persist_narrative_daily
            _nsyms = ["BTC","ETH","SOL","BNB","XRP","ADA","AVAX","DOT","NEAR",
                      "SUI","APT","HYPE","ARB","OP","LINK","UNI","AAVE","MKR"]
            _sigs = await batch_narrative_signals(_nsyms, _sc, _oc)
            _nmap = {s: (v.to_dict() if hasattr(v, "to_dict") else v) for s, v in (_sigs or {}).items()}
            _nn = await persist_narrative_daily(_nmap, regime=await _official_regime())   # S-1005:原来没传,macro_regime 全空
            print(f"[SNAPSHOT] narrative NMA — {_nn} rows persisted")
        except Exception as _e:
            print(f"[SNAPSHOT] ⚠️  narrative persist failed: {_e}")
        await _asyncio.sleep(_SNAPSHOT_INTERVAL_S)


@app.on_event("startup")
async def _start_daily_snapshot():
    if os.environ.get("DISABLE_DAILY_SNAPSHOT", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_daily_snapshot_loop())
        print("[SNAPSHOT] ✅ daily full-universe snapshot loop scheduled")


# ── D4 attention-diffusion (出圈) collector loop ──────────────────────────────
# Logs CoinGecko free Trending daily → trending_log (service_role write). Builds the
# attention-diffusion history forward (trending is a snapshot, not historical). Requires
# the trending_log table (scripts/trending_collector.py CREATE_SQL, run once).
async def _trending_loop():
    await _asyncio.sleep(_boot_delay(420))
    while True:
        try:
            from scripts.trending_collector import collect_trending
            res = await collect_trending()
            print(f"[TRENDING] daily — ok={res.get('ok')} rows={res.get('rows')}")
            await _iteration_result("_trending_loop", res)   # S-564 / T-061;10-30 记真话
        except Exception as _e:
            print(f"[TRENDING] ⚠️  daily run failed: {_e}")
            await _iteration_error("_trending_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(24 * 3600)


@app.on_event("startup")
async def _start_trending():
    if os.environ.get("DISABLE_TRENDING", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_trending_loop())
        print("[TRENDING] ✅ daily attention-diffusion loop scheduled")


# ── Daily aged-position sweep (paper track-record bootstrapper) ────────────────
# Closes paper positions >7 days old with floating PnL in ±5% band, so the
# win-rate stat doesn't stay null forever in low-vol regimes where tightened
# SL/TP (2%/4%) still don't trigger. Paper-only — distinct exit_reason.
_AGE_SWEEP_INTERVAL_S = 24 * 3600   # daily


async def _age_sweep_loop():
    await _asyncio.sleep(_boot_delay(3600))   # 1h warmup; never sweep on cold start
    while True:
        try:
            from src.api.routers.trading import sweep_aged_positions
            res = await sweep_aged_positions()
            swept = res.get("swept", 0)
            if swept > 0:
                syms = ", ".join(s["symbol"] for s in res.get("swept_symbols", []))
                print(f"[SWEEP] daily — swept={swept} ({syms}) "
                      f"skipped={res.get('skipped')} total_open={res.get('total_open')}")
            await _iteration_ok("_age_sweep_loop")   # S-564 / T-061
        except Exception as _e:
            print(f"[SWEEP] ⚠️  daily run failed: {_e}")
            await _iteration_error("_age_sweep_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(_AGE_SWEEP_INTERVAL_S)


@app.on_event("startup")
async def _start_age_sweep():
    if os.environ.get("DISABLE_AGE_SWEEP", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_age_sweep_loop())
        print("[SWEEP] ✅ daily aged-position sweep loop scheduled")


# ── SL/TP auto-execution loop (Simons Upgrade P0.2) ──────────────────────────
# Until 2026-06-26, SL/TP was only a flag in trading.py — breached positions
# stayed open indefinitely (AAPL bled -6% past its -2% SL for 24h before this
# loop existed). Runs every 5min, scans all open positions for SL/TP breach,
# closes via close_position() (which writes to trade_results).
_SL_TP_INTERVAL_S = 5 * 60   # every 5 min


async def _sl_tp_loop():
    await _asyncio.sleep(_boot_delay(180))   # 3 min warmup; let CIS scheduler push first
    while True:
        try:
            from src.api.routers.trading import _sl_tp_exit
            res = await _sl_tp_exit()
            closed = res.get("closed", 0)
            if closed > 0:
                print(f"[SL/TP] closed={closed} sl={res.get('sl')} tp={res.get('tp')} "
                      f"scanned={res.get('scanned')}")
            await _iteration_ok("_sl_tp_loop")   # S-564 / T-061
        except Exception as _e:
            print(f"[SL/TP] ⚠️  run failed: {_e}")
            await _iteration_error("_sl_tp_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(_SL_TP_INTERVAL_S)


@app.on_event("startup")
async def _start_sl_tp_loop():
    if os.environ.get("DISABLE_SL_TP_LOOP", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_sl_tp_loop())
        print("[SL/TP] ✅ 5min SL/TP auto-execution loop scheduled")


# ── CIS-flip exit loop (Simons Upgrade P0.3) ──────────────────────────────────
# Closes positions whose CIS signal has flipped to UNDERPERFORM/UNDERWEIGHT
# (or score < 45 with NEUTRAL signal as defensive fallback). Reads latest
# scores from Supabase cis_scores — fail-soft if Supabase is unreachable.
_CIS_FLIP_INTERVAL_S = 5 * 60   # every 5 min (aligned with SL/TP loop)


async def _cis_flip_loop():
    await _asyncio.sleep(_boot_delay(240))   # 4 min warmup (offset from SL/TP to avoid simultaneous calls)
    while True:
        try:
            from src.api.routers.trading import _cis_flip_exit
            res = await _cis_flip_exit()
            closed = res.get("closed", 0)
            if closed > 0:
                print(f"[CIS-FLIP] closed={closed} by_signal={res.get('by_signal')} "
                      f"by_score={res.get('by_score')} scanned={res.get('scanned')}")
            await _iteration_ok("_cis_flip_loop")   # S-564 / T-061
        except Exception as _e:
            print(f"[CIS-FLIP] ⚠️  run failed: {_e}")
            await _iteration_error("_cis_flip_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(_CIS_FLIP_INTERVAL_S)


@app.on_event("startup")
async def _start_cis_flip_loop():
    if os.environ.get("DISABLE_CIS_FLIP_LOOP", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_cis_flip_loop())
        print("[CIS-FLIP] ✅ 5min CIS-flip exit loop scheduled")


# ── Meter-driven paper rebalance loop ─────────────────────────────────────────
# Full-universe, out-of-circle-haircut weights → live paper book. Low-frequency
# (the rebalance planner's own triggers gate actual trades). DISABLED by default:
# set REBAL_LOOP_ENABLED=1 on Railway to activate, after verifying the preview
# endpoint (GET /api/v1/trading/rebalance/preview).
_REBAL_INTERVAL_S = 6 * 60 * 60   # check 4x/day; planner decides if it actually trades


async def _paper_rebalance_loop():
    await _asyncio.sleep(_boot_delay(360))   # 6 min warmup; let CIS push + universe warm first
    while True:
        try:
            from src.api.routers.trading import _run_paper_rebalance
            res = await _run_paper_rebalance(dry_run=False)
            # A refusal has to be louder than a no-op, not quieter. This loop used to
            # print only on `executed`, so the S-122 corrupt-side refusal would have
            # stopped the sleeve rebalancing indefinitely without a single line of
            # output — a safe decision made invisibly is how a stall becomes a finding.
            if res.get("status") == "refused":
                print(f"[REBAL] 🔴 REFUSED — {res.get('reason')} "
                      f"n_corrupt={res.get('n_corrupt')} {res.get('corrupt_positions')}")
            elif res.get("executed"):
                print(f"[REBAL] {res.get('reason')} opened={res.get('opened')} "
                      f"closed={res.get('closed')} regime={res.get('regime')}")
            # 正常返回没有 status 键(executed / 无事可做);status = refused 是 S-122 的拒绝 —— 记 refused,不记 ok
            await _iteration_result("_paper_rebalance_loop", {**res, "refused": res.get("status") == "refused"}, ok_key="status")   # 10-30 记真话
        except Exception as _e:
            print(f"[REBAL] ⚠️  run failed: {_e}")
            await _iteration_error("_paper_rebalance_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(_REBAL_INTERVAL_S)


@app.on_event("startup")
async def _start_paper_rebalance_loop():
    if os.environ.get("REBAL_LOOP_ENABLED", "").lower() in ("1", "true", "yes"):
        _asyncio.create_task(_paper_rebalance_loop())
        print("[REBAL] ✅ meter rebalance loop scheduled (6h cadence)")
    else:
        print("[REBAL] ⏸ loop disabled (set REBAL_LOOP_ENABLED=1 to activate)")


# ── Heartbeat / observability loop ────────────────────────────────────────────
# Polls the health verdict and alerts Telegram on a status transition (plus a
# once-daily digest). This is the loop that turns reactive firefighting into
# proactive alerts — it would have caught today's stale-push / drift / empty-
# universe incidents the moment they happened.
_HEARTBEAT_INTERVAL_S = 20 * 60   # every 20 min


async def _heartbeat_loop():
    await _asyncio.sleep(_boot_delay(180))   # let the app + caches warm first
    while True:
        try:
            from src.api.health import heartbeat_tick
            summary = await heartbeat_tick()
            print(f"[HEARTBEAT] status={summary.get('status')}")
            await _iteration_ok("_heartbeat_loop")   # S-564 / T-061
        except Exception as _e:
            print(f"[HEARTBEAT] ⚠️  tick failed: {_e}")
            await _iteration_error("_heartbeat_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(_HEARTBEAT_INTERVAL_S)


@app.on_event("startup")
async def _start_heartbeat():
    if os.environ.get("DISABLE_HEARTBEAT", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_heartbeat_loop())
        print("[HEARTBEAT] ✅ observability loop scheduled (Telegram alerts)")


# ── MCP Server (ROADMAP_A2A Phase 2.2) ───────────────────────────────────────
# Serves the CometCloud MCP tool server over BOTH transports:
#   • Streamable HTTP (MODERN, primary) at https://looloomi.ai/mcp  — POST /mcp
#       what current clients expect (Claude Desktop, Cursor, ChatGPT, Gemini).
#   • SSE (LEGACY, kept for back-compat) at https://looloomi.ai/mcp-sse/sse.
#
# Why the extra machinery: streamable HTTP runs on a session-manager task group
# that MUST be started inside the app's async lifecycle — a bare `app.mount(...)`
# 500s at request time with "Task group is not initialized" (the mounted sub-app's
# lifespan is not run by the parent). We run `session_manager.run()` inside a single
# long-lived task (anyio requires enter+exit in the same task) started on `startup`
# and stopped on `shutdown`. `stateless_http=True` = one task group, per-request
# sessions (no server-side session state to leak across Railway deploys).
# Fail-safe: if the mcp dep is missing the main app still boots.

_mcp_task = None
_mcp_stop = None
try:
    # Transport settings (stateless_http, streamable path, DNS-rebinding off) are
    # configured inside cometcloud_mcp.py — see note there re: sys.path shadowing.
    # S-557:进程内的 MCP 工具经回环地址读本进程的 REST(不绕出公网、不吃匿名 IP 额度);只在 uvicorn 有 $PORT 时设
    if os.getenv("PORT"):
        os.environ.setdefault("MCP_INPROCESS_BASE", f"http://127.0.0.1:{os.environ['PORT']}")
    from src.mcp.cometcloud_mcp import mcp as _cometcloud_mcp

    app.mount("/mcp", _cometcloud_mcp.streamable_http_app())   # modern (primary)

    class _McpNoSlash:
        """11-07:挂载点是 /mcp/,不带斜杠的 /mcp 落到 SPA 的 GET 路由 ⇒ POST 405(源站实测)。对外写的 URL 不带斜杠,
        所以在路由之前把这一个路径改成带斜杠的(纯 ASGI,不缓冲流式响应)。"""

        def __init__(self, inner):
            self.inner = inner

        async def __call__(self, scope, receive, send):
            if scope.get("type") == "http" and scope.get("path") == "/mcp":
                scope = {**scope, "path": "/mcp/", "raw_path": b"/mcp/"}
            await self.inner(scope, receive, send)

    app.add_middleware(_McpNoSlash)
    app.mount("/mcp-sse", _cometcloud_mcp.sse_app())           # legacy back-compat

    @app.on_event("startup")
    async def _start_mcp_streamable():
        global _mcp_task, _mcp_stop
        _mcp_stop = _asyncio.Event()
        _ready = _asyncio.Event()

        async def _run():
            # session_manager.run() opens the streamable task group; keep it open
            # for the app's lifetime, entered+exited in this one task (anyio rule).
            async with _cometcloud_mcp.session_manager.run():
                _ready.set()
                await _mcp_stop.wait()

        _mcp_task = _asyncio.create_task(_run())
        await _ready.wait()
        print("[MCP] ✅ streamable-HTTP live at /mcp  · legacy SSE at /mcp-sse/sse")

    @app.on_event("shutdown")
    async def _stop_mcp_streamable():
        if _mcp_stop:
            _mcp_stop.set()
        if _mcp_task:
            try:
                await _mcp_task
            except Exception:
                pass

    print("[MCP] ✅ Mounted /mcp (streamable) + /mcp-sse (sse) — ROADMAP_A2A Phase 2.2")
    _MCP_MOUNT_ERROR: str | None = None
except Exception as _mcp_err:
    print(f"[MCP] ⚠️  Not mounted: {_mcp_err}")
    _MCP_MOUNT_ERROR = f"{type(_mcp_err).__name__}: {str(_mcp_err)[:180]}"


async def _mcp_mount_loop(delay_s: float) -> None:
    """11-03:/mcp 没挂上(mcp 2.x 改名 FastMCP)从 10 月底一直到 11-03 没人看见 —— agent_call_log 0 行被当成日志管道的问题。
    开机记一条 loop_attempt(`_mcp_mount`):没挂 = error,简报的「不 ok 的循环」会把它列出来。一次开机记一次,不循环。"""
    await _asyncio.sleep(delay_s)
    try:
        if _MCP_MOUNT_ERROR:
            await _iteration_result("_mcp_mount", {"ok": False, "why": f"/mcp 没挂上:{_MCP_MOUNT_ERROR}"})
        else:
            await _iteration_result("_mcp_mount", {"ok": True, "why": "/mcp + /mcp-sse 已挂"})
        await _beat("_mcp_mount_loop", ok=not _MCP_MOUNT_ERROR,
                    error=(f"/mcp 没挂上:{_MCP_MOUNT_ERROR}" if _MCP_MOUNT_ERROR else None))
    except Exception as _e:  # noqa: BLE001
        print(f"[MCP] mount check record failed: {_e}")


@app.on_event("startup")
async def _start_mcp_mount_loop():
    """S-984:这一步从 11-03 到 12-09 是在启动处理函数里**直接等** 120 秒。启动处理函数一个接一个跑,
    应用要等它们全部返回才开始接请求 —— 于是每次开机多等两分钟(每次部署 1 次,preflight 里开机 3 次),
    排在它后面注册的两个循环也跟着晚两分钟才起。等待挪进任务;开机次序的那个槽仍在这里取,位置不变。
    守卫:`tests/test_boot_does_not_stampede.py::test_no_startup_handler_waits`。"""
    _asyncio.create_task(_mcp_mount_loop(_boot_delay(120)))


# ── Agent Discovery (A2A v0.3) ────────────────────────────────────────────────

_AGENT_CARD_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    ".well-known", "agent.json"
)

# Load once at startup — static file, never changes at runtime
try:
    with open(_AGENT_CARD_PATH) as f:
        _AGENT_CARD: dict | None = json.load(f)
except Exception:
    _AGENT_CARD = None

@app.get("/.well-known/agent.json", include_in_schema=False)
@app.get("/.well-known/agent-card.json", include_in_schema=False)
async def agent_card():
    """A2A Agent Card — standard discovery document for agent-to-agent protocols.

    12-07:A2A 现行路径是 agent-card.json,旧路径 agent.json 留作别名。之前只有旧路径是真的,
    新路径在 Pages 上回落成首页 HTML(200)—— agent 拿到的是一页网页。三份文件逐字节相同(tests/test_agent_surfaces.py)。"""
    if _AGENT_CARD is None:
        return JSONResponse(status_code=404, content={"error": "agent card not found"})
    return JSONResponse(content=_AGENT_CARD)


# ── Health ────────────────────────────────────────────────────────────────────
# Two endpoints: /health for Railway direct, /api/v1/health to bypass Cloudflare SPA cache.

def _writes_block() -> dict:
    """Can this process write the system of record? (S-168)

    WHY THIS IS ON /health AND NOT IN A LOG. Measured 2026-08-15: the live
    deployment reported `environment: replica`, which under S-149's role gate
    means `is_writer() == False`, which means every supabase_insert_table and
    supabase_upsert_table returns False on its first line. Production could not
    write to Supabase, and had not since 2026-08-12 — cis_scores, beta_core_nav
    and experiment_runs all stop on that date.

    The Mac T1 engine was pushing the whole time (last_cis_push age 38 min, 43
    assets, stale=false). The push arrived; the persistence was refused. Those
    two look identical from outside, which is the entire failure.

    runtime_role.py stated the assumption in a comment — "Railway sets
    ENVIRONMENT=production explicitly, so the mapping preserves the live
    deployment" — and the assumption was false. A load-bearing belief about
    another system's configuration, written down and never probed.

    `refuse_write()` logs once per target on purpose (an every-loop warning
    buries the boot banner), so nothing recurring said it. `environment:
    replica` WAS on /health the whole time and nobody read it as "writes are
    off", because it names the role rather than the consequence. So this block
    names the consequence, and the deploy-verifier fails on it.
    """
    from src.api.runtime_role import ROLE, is_writer
    ok = is_writer()
    return {
        "enabled": ok,
        "role": ROLE,
        "verdict": "ok" if ok else "READ-ONLY — nothing is being persisted",
        "why": None if ok else (
            "APP_ROLE is not 'production' on this deployment, so the S-149 role "
            "gate refuses every write to the shared record. Pushes still arrive "
            "and still return 200; they are simply not stored. Fix: set "
            "APP_ROLE=production in the Railway service variables."),
    }


_health_payload = {
    "status":  "healthy",
    "version": "0.6.3",
    "environment": _ENV,
    "sources": ["binance", "defillama", "alternative.me", "moralis", "etherscan"],
}

def _health_with_data_layer() -> dict:
    """Health that OBSERVES the data layer instead of asserting it.

    2026-07-29 incident: /health returned a hardcoded "healthy" while every
    /api/v1/cis/* endpoint hung — Supabase was resource-exhausted and the entire
    intelligence layer was dead for an unknown period. A check that cannot fail
    is not a check; it manufactures false assurance (same defect class as a CI
    test that asserts against a literal instead of the real artifact).

    Cheap and non-blocking: reads in-process breaker state, issues no I/O, so it
    stays safe to poll and cannot itself add load to a saturated backend.
    """
    from src.api.store import supabase_breaker_state
    cb = supabase_breaker_state()
    degraded = cb["open"] or cb["consecutive_failures"] > 0
    # Phase breakdown of the last universe rebuild (2026-07-31). The probe caught
    # a 12,602 ms response — exactly the build budget — and nothing could say
    # where the time went. Two hypotheses died on measurement afterwards. This
    # makes the next occurrence a one-glance answer instead of an investigation.
    try:
        from src.api.routers.cis import last_universe_build
        build = last_universe_build()
    except Exception:
        build = {}
    # Strategy-library durability (2026-08-07). The record library spent 12 days
    # persisted only to a 24h-TTL Redis key because its Postgres table had never
    # been created — every write took the fallback and logged a warning nobody
    # read. Deliberately NOT folded into `degraded`: losing durable research does
    # not make the API unhealthy, and conflating the two would either 503 a
    # perfectly serving API or bury a real data-loss signal under a green check.
    # It gets its own field so it can be alerted on separately.
    try:
        from src.data.vector.strategy_store import durability_state
        strat = durability_state()
    except Exception as e:
        strat = {"error": str(e)}
    # ① book clock: deliberately NOT here. This function's contract is "issues no I/O,
    # so it stays safe to poll and cannot itself add load to a saturated backend" — that
    # is the 2026-07-29 P0's fix, and the continuity check needs a Supabase read. Putting
    # it here would make /health the thing that saturates the backend it reports on.
    # It lives on /internal/beta-core-clock instead, polled by the EXTERNAL probe, which
    # is also the only observer that survives the deploy that breaks the marking loop.
    beta_core_note = "not reported on this endpoint (no I/O here)"

    def _rest_page_rows():
        try:
            from src.data.style.header import _PAGE
            return _PAGE.get("cap")
        except Exception:                                                # noqa: BLE001
            return None
    # 2026-09-04 B fix: 暴露 LAST_REGIME_QUORUM。这一信息以前**写在日志里、
    # 全 repo 0 reader** —— 「不可观测即不存在」,S-244 / S-263 的同一个形状。
    # 现在在 /health.data_layer.regime_quorum 同步露面,consumer 不必 import
    # beta_core_paper.py 也不必解析日志。注意:dict 空(无 `verdict` 键) =
    # "还没读历史",与"读过且裁决 ok"是不同的两个状态 —— 后者有 verdict。
    try:
        from src.data.signals.beta_core_paper import LAST_REGIME_QUORUM as _lrq
        regime_quorum_block = dict(_lrq) if _lrq else {}
    except Exception:
        regime_quorum_block = {}
    return {
        **_health_payload,
        # S-168. First-screen, because a read-only production is invisible from
        # every other field on this page — the API is genuinely healthy, it just
        # stores nothing.
        "writes": _writes_block(),
        "status": "degraded" if degraded else "healthy",
        "data_layer": {
            "supabase": "circuit_open" if cb["open"]
                        else ("failing" if cb["consecutive_failures"] else "ok"),
            "breaker": cb,
            "last_universe_build": build,
            "strategy_library": strat,
            "beta_core_clock": beta_core_note,
            "rest_page_rows": _rest_page_rows(),      # 分页读库时每页实际用的行数(T-379);null = 这个进程还没探过
            # B fix (2026-09-04): 见上面注释。空 dict + `_measured=False` 让
            # consumer 一眼分辨"还没跑"与"跑了且裁决 ok"。
            "regime_quorum": regime_quorum_block,
        },
    }


@app.get("/internal/beta-core-clock")
async def beta_core_clock():
    """Is the ① book's 60-day clock actually running?

    Separate from /health on purpose: this reads Supabase, and /health is contractually
    I/O-free (the 2026-07-29 P0 was a health check sitting on top of a dead data layer;
    the fix must not become a health check that loads the data layer).

    This is the endpoint the external probe should watch, because the failure mode is
    the loop NOT running — and an in-process signal cannot report on a process that
    stopped, nor survive the deploy that broke it. 503 when stalled so an uptime monitor
    can see it without parsing the body."""
    try:
        from src.data.signals.beta_core_paper import continuity_state
        st = await continuity_state()
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)[:160]})
    stalled = bool(st.get("stalled") or st.get("started") is False)
    # 12-12(S-1008):503 的正文总是带上 `stalled` —— 「还没开始打标」(started=false)也是停摆读数。原来那种情形的正文没有这个键,
    # 鉴权守卫只认带 `stalled` 的 503 为读数,其余 5xx 判「坏了」;匿名读库关掉后门里读到 0 条打标,正好落进这个缺口。
    return JSONResponse(status_code=503 if stalled else 200, content={**st, "stalled": stalled})


@app.get("/internal/beta-core-clock-q")
async def beta_core_clock_q():
    """Is the C2 ⓠ regime override layer's 60-day clock actually running?

    Per §C2-SHIP-SPEC 2026-08-12. PARALLEL to /internal/beta-core-clock —
    the ① baseline keeps its own clock and continues independently. The ⓠ
    overlay has its own 60-day clock starting at the C2 ship date
    (target 2026-09-15, Day 60 = 2026-11-14).

    503 when stalled so an uptime monitor can see it without parsing the body.

    The endpoint reads from `beta_core_nav_q` (filtered by INCEPTION_ID and
    void_reason IS NULL) and reports the same shape as the ① endpoint:
    marks, inception, last_mark, days_since_mark, gate_days_remaining.
    """
    import datetime as _dt
    import os
    import httpx
    from src.data.signals.beta_core_q_overlay import (
        INCEPTION_ID,
        clock_q_continuity,
        state_as_of,
    )
    base, key = os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_KEY")
    if not base or not key:
        return JSONResponse(status_code=200, content={
            "configured": False,
            "note": "supabase unconfigured — C2 ⓠ clock cannot start until Railway env set",
        })
    # Two-table read: count rows for clock, count events from meta.
    # vdb_failure_count lives in beta_core_nav_q_meta (event log), not the main row.
    url_rows = (f"{base}/rest/v1/beta_core_nav_q?select=mark_date"
                f"&inception_id=eq.{INCEPTION_ID}&void_reason=is.null"
                f"&order=mark_date.asc&limit=500")
    url_meta = (f"{base}/rest/v1/beta_core_nav_q_meta?select=event_type"
                f"&inception_id=eq.{INCEPTION_ID}&event_type=eq.vdb_failure"
                f"&limit=500")
    try:
        async with httpx.AsyncClient(timeout=8) as c:
            r1 = await c.get(url_rows, headers={"apikey": key, "Authorization": f"Bearer {key}"})
            r2 = await c.get(url_meta, headers={"apikey": key, "Authorization": f"Bearer {key}"})
            rows = r1.json() if r1.status_code == 200 else []
            meta = r2.json() if r2.status_code == 200 else []
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)[:160]})
    if not rows:
        return JSONResponse(status_code=200, content={
            "configured": True,
            "marks": 0,
            "started": False,
            "gate_days_remaining": 60,
            "inception_id": INCEPTION_ID,
            "day_60": "2026-11-14",
            "note": "ⓠ overlay has never marked — the clock is NOT running",
        })
    vdb_failure_count = len(meta)
    state = clock_q_continuity(rows=rows, vdb_failure_count=vdb_failure_count)
    payload = state_as_of(state)
    payload["inception_id"] = INCEPTION_ID
    payload["day_60"] = "2026-11-14"
    stalled = bool(state.stalled or state.started is False)
    return JSONResponse(status_code=503 if stalled else 200, content=payload)


@app.get("/internal/beta-core-clock-size")
async def beta_core_clock_size():
    """Is the C3 conviction-size 2D layer's 60-day clock actually running?

    Per §C3-SHIP-SPEC 2026-08-12. PARALLEL to /internal/beta-core-clock (C1)
    and /internal/beta-core-clock-q (C2). The C3 size layer ships 2026-09-10,
    Day 60 = 2026-11-09.

    503 when stalled so an uptime monitor can see it without parsing the body.

    The endpoint reads from `beta_core_nav_size` (filtered by INCEPTION_ID and
    void_reason IS NULL). Day 30 drift_audit and Day 45 cell_flip events
    are queried from `beta_core_nav_size_meta`.
    """
    import os
    import httpx
    from src.data.signals.beta_core_size import (
        INCEPTION_ID,
        DAY_60,
        clock_q_continuity,
        state_as_of,
    )
    base, key = os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_KEY")
    if not base or not key:
        return JSONResponse(status_code=200, content={
            "configured": False,
            "note": "supabase unconfigured — C3 size clock cannot start until Railway env set",
        })
    url_rows = (f"{base}/rest/v1/beta_core_nav_size?select=mark_date"
                f"&inception_id=eq.{INCEPTION_ID}&void_reason=is.null"
                f"&order=mark_date.asc&limit=500")
    url_meta = (f"{base}/rest/v1/beta_core_nav_size_meta?select=event_type"
                f"&inception_id=eq.{INCEPTION_ID}"
                f"&event_type=in.(drift_audit,cell_flip,size_lookup_failure)"
                f"&limit=500")
    try:
        async with httpx.AsyncClient(timeout=8) as c:
            r1 = await c.get(url_rows, headers={"apikey": key, "Authorization": f"Bearer {key}"})
            r2 = await c.get(url_meta, headers={"apikey": key, "Authorization": f"Bearer {key}"})
            rows = r1.json() if r1.status_code == 200 else []
            meta = r2.json() if r2.status_code == 200 else []
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)[:160]})
    if not rows:
        return JSONResponse(status_code=200, content={
            "configured": True,
            "marks": 0,
            "started": False,
            "gate_days_remaining": 60,
            "inception_id": INCEPTION_ID,
            "day_60": DAY_60,
            "note": "C3 size layer has never marked — the clock is NOT running",
        })
    # Reuse the C2 continuity helper for the same shape (per §C3 §3 it has
    # the same 60-day gate, same stalled definition).
    events_count = len(meta)
    state = clock_q_continuity(rows=rows, vdb_failure_count=events_count)
    payload = state_as_of(state)
    payload["inception_id"] = INCEPTION_ID
    payload["day_60"] = DAY_60
    stalled = bool(state.stalled or state.started is False)
    return JSONResponse(status_code=503 if stalled else 200, content=payload)


@app.get("/internal/r77-forward-episodes")
async def r77_forward_episodes(x_internal_token: str = Header(None)):
    """Is the C5 R77 forward episode attribution clock actually running?

    Per §C5-SHIP-SPEC 2026-08-12. PARALLEL to /internal/beta-core-clock (C1),
    /internal/beta-core-clock-q (C2), and /internal/beta-core-clock-size (C3).
    The C5 episode layer ships 2026-09-15, Day 60 = 2026-11-14.

    503 when stalled so an uptime monitor can see it without parsing the body.

    The endpoint reads from `r77_forward_episodes` (filtered by INCEPTION_ID
    and void_reason IS NULL) and reports live forward episode attribution:
    total_episodes, positive_count, negative_count, pooled_t_mean, verdict.

    DEPENDS ON D2 push backfill (Minimax-A): r77_fwd_5d_alpha_pct labels
    must be present per day for alpha_count > 0 on episodes. Before D2 ships,
    rows land with alpha_count=0 and verdict defaults to C5_INSUFFICIENT_EPISODES.
    """
    # S-262:策略内部状态(起始日、第 60 天倒计时)不公开。
    # 查实无消费者:仓库 / Shadow / dashboard 全部 grep 无引用。
    # ⚠️ 这里【不能】写 `_INTERNAL_TOKEN` —— 那个常量只在 `src/api/routers/*.py` 里,
    # `main.py` 没有。我第一版从 routers 抄了模式,结果是 NameError,
    # **而且只在鉴权分支上抛** —— import 能过、py_compile 能过、正常路径能过,
    # 只有真的有人不带 token 来打时才炸,然后返回 500 而不是 401。
    # 今天第二次踩「只在错误路径上炸」(auth.py 的 _log vs _logger)。
    # `main.py` 也【没有】导入 HTTPException —— 它自己的 /internal/ 路由用的是
    # `JSONResponse(status_code=401, ...)`。这是同一个改动里第三次
    # 「只在错误路径上炸」:先是 _INTERNAL_TOKEN 不存在,再是 HTTPException 不存在。
    # 三次都是**跨模块抄惯用法而不查导入**,三次都是 import/py_compile 全过、
    # 正常路径全过,只有真的有人不带 token 来打时才 500。
    # 静态扫描抓不到任何一次 —— 抓到它们的是 TestClient 打了一次真请求。
    # ⚠️ 用 `_os` 别名,不用裸 `os`:这两个函数体里**后面有局部 `import os`**,
    # 那会让 `os` 在整个函数作用域内变成局部名,于是鉴权分支上的
    # `os.environ` 抛 `UnboundLocalError`。这是同一个改动里的**第四次**
    # 「只在错误路径上炸」:_INTERNAL_TOKEN 不存在 → HTTPException 不存在 →
    # os 被遮蔽。四次的共同点是**静态检查一次都抓不到**,
    # 而每一次都是 TestClient 打一个真请求抓到的。
    require_internal_token(x_internal_token)
    import os
    import httpx
    import pandas as pd
    from src.research.validation.r77_episode_vdb_cluster import (
        INCEPTION_ID,
        C5_EPISODES_CLEAR,
        C5_INSUFFICIENT_EPISODES,
        C5_HETEROGENEOUS_REGIME,
    )
    base, key = os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_KEY")
    if not base or not key:
        return JSONResponse(status_code=200, content={
            "configured": False,
            "note": "supabase unconfigured — C5 R77 forward episode clock cannot start",
        })
    url_rows = (f"{base}/rest/v1/r77_forward_episodes?select=episode_id,"
                f"mark_date,end_date,n_days,episode_sign,mean_daily_alpha,"
                f"episode_t_pooled,alpha_count,void_reason"
                f"&inception_id=eq.{INCEPTION_ID}&void_reason=is.null"
                f"&order=mark_date.asc&limit=500")
    try:
        async with httpx.AsyncClient(timeout=8) as c:
            r1 = await c.get(url_rows, headers={"apikey": key, "Authorization": f"Bearer {key}"})
            rows = r1.json() if r1.status_code == 200 else []
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)[:160]})
    if not rows:
        return JSONResponse(status_code=200, content={
            "configured": True,
            "marks": 0,
            "started": False,
            "gate_days_remaining": 60,
            "inception_id": INCEPTION_ID,
            "day_60": "2026-11-14",
            "total_episodes": 0,
            "positive_count": 0,
            "negative_count": 0,
            "pooled_t_mean": None,
            "verdict": C5_INSUFFICIENT_EPISODES,
            "note": "C5 R77 forward episode layer has never marked — clock NOT running",
        })
    total = len(rows)
    pos = sum(1 for r in rows if (r.get("episode_sign") or 0) > 0)
    neg = sum(1 for r in rows if (r.get("episode_sign") or 0) < 0)
    pooled_ts = [r["episode_t_pooled"] for r in rows
                 if r.get("episode_t_pooled") is not None]
    pooled_t_mean = round(sum(pooled_ts) / len(pooled_ts), 4) if pooled_ts else None
    # Verdict heuristic (mirror verify_episode_floor)
    if total < 8:
        verdict = C5_INSUFFICIENT_EPISODES
    elif pos / max(total, 1) < (2 / 3):
        verdict = C5_HETEROGENEOUS_REGIME
    elif pooled_t_mean is None or pooled_t_mean < 2.0:
        verdict = C5_HETEROGENEOUS_REGIME
    else:
        verdict = C5_EPISODES_CLEAR
    # Stalled = no marks in last 7d
    last_date = max(pd.Timestamp(r["mark_date"]) for r in rows) if rows else None
    stalled = last_date is None or (pd.Timestamp.now().normalize() - last_date).days > 7
    return JSONResponse(
        status_code=503 if stalled else 200,
        content={
            "configured": True,
            "started": True,
            "inception_id": INCEPTION_ID,
            "day_60": "2026-11-14",
            "total_episodes": total,
            "positive_count": pos,
            "negative_count": neg,
            "pooled_t_mean": pooled_t_mean,
            "verdict": verdict,
            "r77_status_unchanged": True,
            "note": (f"C5 verdict={verdict}; R77 status remains 'regime-specific "
                     "candidate' (frozen weights at w_R46=0.25/w_R62=0.75/w_R76=0.30)"),
        },
    )


@app.get("/api/v1/beta-core/curve")
async def beta_core_curve(limit: int = 400):
    """The ① book's forward curve, WITH hold-the-panel beside it.

    This endpoint did not exist until 2026-08-10 (S-132), which is worth stating
    plainly: the ① book is the layer-① claim — "we capture beta and draw down
    less" — and its curve is the evidence for it, but nothing served that curve.
    We had a running clock (/internal/beta-core-clock) and no way to read what the
    clock was counting. A forward record nobody can fetch is not a track record.

    Published in percent AND in dollars per $1m deployed. Berk & van Binsbergen
    (JFE 2015): percentage alpha does not predict itself; dollars extracted do.
    `deployable_notional_usd` is deliberately null — the ① book has no ADV wiring,
    and an assumed AUM would manufacture a dollar figure indistinguishable from a
    measured one.

    Read `days_to_gate` and `annualization_is_meaningful` before quoting anything:
    below 60 forward days the annualized number is arithmetic, not evidence."""
    try:
        from src.data.signals.beta_core_paper import get_curve
        return await get_curve(limit=limit)
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)[:160]})


@app.get("/livez")
@app.get("/api/v1/livez")
async def livez():
    """部署切换用的存活探针(S-989):进程能接请求就回 200,**不看数据层**。Railway 等它回 2xx 才把流量切到新进程
    (`railway.json` 的 `deploy.healthcheckPath`,清单在 `scripts/deploy_paths.py`)。数据层的好坏看下面的 `/health`。

    `build` = 这个进程的构建(与 `loop_attempt.build` 同一个取法):`scripts/deploy_switch.py` 在每次部署时每秒问一次,
    靠它知道每一次是新进程还是旧进程答的。`/api/v1/livez` 是同一个回答 —— looloomi.ai 由 Cloudflare Pages 提供,
    只有 /api 等几个前缀转发到这里,不带前缀的 `/livez` 经它问到的是首页。"""
    from src.api.loop_beat import build_sha
    return {"ok": True, "build": build_sha()}


@app.get("/health")
async def health():
    payload = _health_with_data_layer()
    # 503 when degraded so uptime monitors and Railway see it, instead of a
    # green check sitting on top of a dead intelligence layer.
    return JSONResponse(status_code=503 if payload["status"] == "degraded" else 200,
                        content=payload)

@app.get("/api/v1/health")
async def health_api():
    """API-prefixed health check — bypasses Cloudflare SPA caching rules."""
    payload = _health_with_data_layer()
    return JSONResponse(status_code=503 if payload["status"] == "degraded" else 200,
                        content=payload)


# ── Build/deploy self-introspection ───────────────────────────────────────────
# Answers the question Jazz asks every session: "what's actually LIVE on Railway,
# and is my local HEAD ahead of it?" The running instance reports the git sha it
# was built from (Railway injects RAILWAY_GIT_COMMIT_SHA) so a local script can
# diff live-sha vs `git rev-parse HEAD` and count undeployed commits. Also surfaces
# the freshness + provenance of the last Mac Mini push, so deploy health and data
# health are visible in one place. Public read (git sha is non-sensitive).
import time as _time

_BOOT_TS = _time.time()


@app.post("/internal/telegram/webhook")
async def telegram_webhook(update: dict, request: Request):
    """Telegram bot webhook — conversational CIS agent. Verified via the secret
    token Telegram echoes in a header (set when registering the webhook).

    **Fail CLOSED when the secret is unset (S-262).** The previous guard read
    `if secret and header != secret: 403`, which collapses two states into one
    branch: *no secret configured* took the same path as *secret matched*. So a
    deploy that simply never set `TELEGRAM_WEBHOOK_SECRET` served an open
    endpoint that anyone could POST arbitrary Telegram updates to and puppet the
    bot with — and it looked identical, from the outside, to a correctly
    configured one. Found by sending a real anonymous POST, not by reading the
    line; three static scanners had passed over it.

    Unconfigured now answers 503, not 200: a bot that is down is a visible
    problem, a bot anyone can drive is an invisible one.
    """
    secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
    if not secret:
        return JSONResponse(status_code=503, content={
            "ok": False,
            "error": "TELEGRAM_WEBHOOK_SECRET is not configured",
            "detail": ("Refusing to accept unverified updates. Set the variable and "
                       "re-register the webhook with the same secret_token."),
        })
    if request.headers.get("X-Telegram-Bot-Api-Secret-Token") != secret:
        return JSONResponse(status_code=403, content={"ok": False})
    try:
        from src.api.telegram_bot import handle_update
        await handle_update(update)
    except Exception as e:
        print(f"[TG] webhook error: {e}")
    return {"ok": True}


@app.get("/internal/data-coverage")
async def data_coverage(symbol: str | None = None):
    """每个 symbol×source 我们**实际**持有多深 —— 跨 lane 的共享基线 (S-276).

    ## 为什么存在:一次可查证的重复劳动

    M-118(minimax-c,2026-09-02)用 CG Pro 回填 5 个标的,报「PENDLE +820 天,
    大赢家」。查证:Supabase 里 `coingecko` 源的 PENDLE **1940 行、2021-04-28 起**
    —— 与他抓到的起始日一模一样。那 820 天我们早就有了。

    根因不是粗心:**minimax-c 读不到 Supabase**,只能拿 Mac 侧单一个源
    (`binance_hist`,PENDLE 2023-07-03 起)当基线。于是两个状态在他那里同形 ——
    「我们真的只有 2023 年起的数据」和「有更深的源,只是不是他在看的那个」。

    **让他更小心解决不了;给他一个可查的基线才能。**

    所以本端点回答的是他真正的问题:*如果我去回填 X,实际能新增多少?*
    答案取**跨源并集的最深起点**(`deepest_start`),不是任一个源的。

    与 `/internal/data-freshness` 的分工:那个回答「哪个管道死了」,
    这个回答「我们有多深」。**两个问题,两个答案** —— S-272 的教训是
    一个响应里若有两个裁决而顶层没有,告警会挑更眼熟的那个。

    无凭证可读(与该族其余端点一致,见 tests/test_internal_routes_reject_anonymous
    的 PUBLIC_BY_DESIGN):它只有覆盖形状,没有价格数值,而 minimax-c 需要它
    且不该拿到 service_role(Jazz 2026-08-30)。
    """
    import time as _t
    from src.api.store import redis_get_key, redis_set_key, supabase_rpc
    from src.data.market.coverage import CONSUMER_NOTE, as_json, build, lookup

    CACHE_KEY = "ohlcv:symbol_coverage"

    cached = None
    try:
        cached = await redis_get_key(CACHE_KEY)
    except Exception:                                             # noqa: BLE001
        cached = None

    rows, served_from = None, None
    if isinstance(cached, dict) and cached.get("rows"):
        rows, served_from = cached["rows"], "cache"
    else:
        try:
            raw = await supabase_rpc("ohlcv_symbol_coverage", {})
            if isinstance(raw, list):
                rows = [{"symbol": r.get("symbol"), "source": r.get("source"),
                         "n": r.get("n"),
                         "first": r.get("first_date"), "last": r.get("last_date")}
                        for r in raw]
                served_from = "upstream"
                try:
                    # 6h TTL:覆盖度是慢变量,而 Supabase 是免费档
                    # (Jazz:「能不增加用量就不增加」)。一次全表聚合,不按标的 fan-out。
                    await redis_set_key(CACHE_KEY, {"rows": rows}, ttl=21600)
                except Exception:                                 # noqa: BLE001
                    pass
        except Exception as e:                                    # noqa: BLE001
            # **读不到 ≠ 没有数据** (S-180)。RPC 未部署时必须说出来,
            # 否则下游会把空当成「这些标的都不存在」—— 而那正是
            # 本端点要修的那个误读。
            return {"verdict": "unavailable", "served_from": None,
                    "error": f"{type(e).__name__}",
                    "note": ("ohlcv_symbol_coverage RPC 读取失败 —— "
                             "**读不到不等于库里没有**。在它恢复之前,"
                             "不要把任何标的当成缺失来回填"),
                    "consumer_note": CONSUMER_NOTE}

    if not rows:
        return {"verdict": "unavailable", "served_from": served_from,
                "note": "RPC 返回空 —— 读不到 ≠ 库里没有",
                "consumer_note": CONSUMER_NOTE}

    cov = build(rows)
    if symbol:
        c = lookup(cov, symbol.upper())
        return {"verdict": c.verdict, "served_from": served_from,
                "symbol": c.symbol, "deepest_start": c.deepest_start,
                "best_source": c.best_source, "latest": c.latest,
                "per_source": [
                    {"source": s.source, "n": s.n, "first": s.first, "last": s.last}
                    for s in c.per_source],
                "reason": c.reason, "consumer_note": CONSUMER_NOTE}

    j = as_json(cov)
    return {
        "verdict": "ok", "served_from": served_from,
        "checked_at": int(_t.time()),
        "n_symbols": len(j),
        "n_pairs": sum(x["n_sources"] for x in j.values()),
        "consumer_note": CONSUMER_NOTE,
        "coverage": j,
    }


@app.get("/internal/data-freshness")
async def data_freshness(x_internal_token: str = Header(None, alias="X-Internal-Token")):
    """Age of every pipeline that can die silently. One cheap query per table.

    Built 2026-07-31 for the external probe. The probe needs price-feed freshness
    but can no longer read `ohlcv_daily` anonymously (RLS closed that on 2026-07-30,
    correctly), and routing it through `/internal/loop-health` coupled a
    fast tripwire to a slow 8–25 s sweep — the precise coupling the tripwire exists
    to avoid. So: a dedicated endpoint that is cheap by construction.

    Silent pipeline death is the failure class that has now cost us three times
    (T2 pillars all-NULL for months; signal_outcomes dead 80 days; ohlcv_daily
    stalled 4 days and found only by accident). Freshness must be a first-class,
    queryable fact — not something inferred from whether some other thing looks OK.
    """
    # Reuses the existing §BETA-METRIC-AGG freshness helper (5 min cached, already
    # honest about failure) rather than adding a second way to ask the same
    # question — a duplicate freshness path is how two sources of truth start.
    # Public by design (external probe), so the token only ADDS detail — it
    # never gates the verdict. A probe that starts 401-ing is a probe that
    # gets deleted, and then nothing watches the pipelines at all.
    try:
        require_internal_token(x_internal_token)
        _tok_ok = True
    except HTTPException:
        _tok_ok = False

    from src.api.store import supabase_ohlcv_daily_freshness

    async def _ohlcv_source_coverage() -> list | None:
        """调 `ohlcv_source_coverage()` RPC。**返回 None 表示读不到,不是"都健康"。**

        RPC 是 SECURITY INVOKER 且只授给 service_role —— 同一天 S-247 刚把 8 个
        SECURITY DEFINER 视图翻回 invoker(它们让 anon 绕过 RLS 读到 485,352 行
        价格),不要再造一个。
        """
        from src.api.store import supabase_rpc
        from src.data.market.source_freshness import COVERAGE_PARAMS
        try:
            rows = await supabase_rpc("ohlcv_source_coverage", {
                "recent_crypto": COVERAGE_PARAMS["recent_crypto"],
                "recent_tradfi": COVERAGE_PARAMS["recent_tradfi"],
                "base_lo": COVERAGE_PARAMS["base_lo"],
                "base_hi": COVERAGE_PARAMS["base_hi"],
            })
        except Exception:                                         # noqa: BLE001
            return None
        return rows if isinstance(rows, list) else None

    out: dict = {"checked_at": int(_time.time())}

    # ── S-278:生产者表判活 —— 数据源活着不代表生产者活着 ──────────────────
    # 本端点原本只看 ohlcv_daily 的【数据源】。而静默死亡这个失败类
    # (下面 docstring 说「已经代价三次」)大多发生在【生产者表】上。
    # 实测 2026-09-02:signal_outcomes 停 122 天、market_state_vectors 停 27 天、
    # risk_meter_history 有一行 d=2099-12-31 —— **未来日期让 max() 永远报新鲜**。
    try:
        # S-323m / S-340:对读路径同样暴露 outcome —— `supabase_rpc` 把
        # not_configured / breaker_open / no_response / http_error / not_json
        # 全部塌成 None,这是五次错判同一句「RPC 未返回」的根(S-323m 引文)。
        # 写路径已用 `insert_with_detail` 修过;读路径用 sibling `rpc_with_detail`。
        from src.api.rpc_diagnostics import rpc_with_detail as _rpc_read
        from src.api.rpc_diagnostics import render_detail as _render_rpc
        from src.data.market.producer_freshness import assess as _p_assess
        from src.data.market.producer_freshness import overall as _p_overall
        _rows, _rpc_detail = await _rpc_read("producer_freshness", {})
        if isinstance(_rows, list) and _rows:
            out["producers"] = _p_overall([
                _p_assess(r.get("t"), int(r.get("n") or 0),
                          r.get("w"), r.get("e"),
                          n_future=int(r.get("n_future") or 0))
                for r in _rows])
        else:
            out["producers"] = {
                "verdict": "unknown",
                "note": (f"{_render_rpc(_rpc_detail)} —— "
                         f"**读不到 ≠ 都健康** (S-180)"),
                "diagnostic": _rpc_detail,
            }
    except Exception as _pe:                                      # noqa: BLE001
        out["producers"] = {
            "verdict": "unknown",
            "note": f"{type(_pe).__name__} —— 读不到 ≠ 都健康",
            "diagnostic": {"outcome": "endpoint_exception",
                           "exc_type": type(_pe).__name__,
                           "exc_msg": str(_pe)[:200]},
        }


    # ── S-251:全表 max 看不见管道死亡,补一层按源的覆盖率判活 ──────────────
    # 上面那句 `order=trade_date.desc limit 1` 取的是**混合总体上的一个 max**。
    # 实测 2026-08-27:binance_hist 自 08-09 起每天只写 BCH 一个标的,连写 19 天,
    # 于是 max 天天前进,而 260 个标的已经停了;这个端点照报 verdict="fresh"。
    # 一个还活着的写入者掩护了 260 个死掉的。
    #
    # 不替换上面的判据(它对"这一轮跑完没有"仍然有效,而且 caveat 说得对),
    # 而是**并排给出第二个维度**:每个源最近还在写几个标的,对比它一个月前的常态。
    # 「某个东西是新的」和「这个管道是活的」从此是两个字段。
    try:
        from src.data.market.source_freshness import (
            from_rows, overall as _src_overall)
        _cov = await _ohlcv_source_coverage()
        out["by_source"] = (_src_overall(from_rows(_cov)) if _cov is not None else
                            {"verdict": "unknown",
                             "note": "覆盖率查询没有返回 —— 读不到 ≠ 都健康 (S-180)"})
    except Exception as _e:                                       # noqa: BLE001
        out["by_source"] = {"verdict": "unknown", "note": f"{type(_e).__name__}"}

    try:
        f = await supabase_ohlcv_daily_freshness()
        age_s = f.get("age_seconds")
        out["ohlcv_daily"] = {
            "last_trade_date": f.get("last_trade_date"),
            "age_days": round(age_s / 86400, 1) if age_s is not None else None,
            "verdict": f.get("verdict"),
            "error": f.get("error"),
            # `max(trade_date)` is a POOR staleness signal for this feed and the
            # caveat belongs next to the number, not in someone's memory:
            # collect_ohlcv re-pulls 365 days every run and upserts, so the feed is
            # self-healing — a missed run is backfilled by the next one. That makes
            # max(trade_date) look catastrophic mid-run and healthy minutes later.
            # Measured 2026-07-31 as "4 days stale" and 2026-08-06 as "10.3 days",
            # yet a per-day breakdown showed every day 07-24 → 08-06 populated: both
            # readings were transients, and one of them became a false 🔴 in
            # PROJECT_STATE. Weekends legitimately drop to crypto-only (~25 symbols)
            # because EODHD is TradFi and markets are shut — a symbol-count check
            # that ignores that will cry wolf every Saturday, and a check that cries
            # wolf gets muted, which is the failure this whole layer exists to avoid.
            "caveat": "self-healing feed: collect_ohlcv upserts 365d per run, so "
                      "max(trade_date) is transient. Judge on run completion, not on "
                      "this date. Weekends are crypto-only by design.",
            # S-272:声明自己回答的是哪个问题。两块并排是有意的(见上面 S-251
            # 的注释),错的是**它们看起来在回答同一个问题** —— 这一块的
            # `verdict:"fresh"` 用了一个像整体健康判断的词。
            "answers": "这一轮跑完没有(max(trade_date) 是否新鲜)—— "
                       "**不回答「这个管道是活的吗」**,那个在 by_source 里",
        }
    except Exception as e:
        out["ohlcv_daily"] = {"verdict": "unknown", "error": str(e)[:80],
                              "answers": "这一轮跑完没有 —— 本次读取失败"}

    # ── S-272:顶层裁决,因为消费者读的是顶层 ────────────────────────────────
    # 实测 2026-09-02:这个响应有两个嵌套裁决而**顶层一个都没有**。
    #
    #     by_source.verdict    "domain_without_usable_source"   ← 权威
    #     ohlcv_daily.verdict  "fresh"                          ← 更浅、词更眼熟
    #
    # 于是告警只能在两者里挑一个,而 "fresh" 更像一个整体健康判断。
    # 那天的真实状态是:coingecko 25/25 连续 12 天健康、eodhd 33/33,
    # 而 hyperliquid 停 10 天、binance_hist 停 13 天 ⇒ **加密域没有可用于收益的源**,
    # 且这个状态自 08-23 起就在,不是新发生的。两个裁决都没说错,
    # **错的是没有一个字段回答「所以我该担心吗」。**
    #
    # 与 S-265 的 `tier` 同一个做法:一个字段,封闭取值,放在消费者真正读的层级。
    _bs = out.get("by_source") or {}
    _bs_verdict = _bs.get("verdict")
    out["verdict"] = _bs_verdict or "unknown"
    out["verdict_source"] = "by_source"

    # S-278:生产者死了也必须能把顶层拉红。**否则又回到 S-272 那个毛病** ——
    # 一个响应里有两个裁决,而顶层只反映其中一个。
    _pv = (out.get("producers") or {}).get("verdict")
    if _pv in ("dead", "future_dated"):
        out["verdict"] = f"producers_{_pv}"
        out["verdict_source"] = "producers"

    # ── S-279:裁决必须申报自己的适用范围 ────────────────────────────────────
    # Jazz:「怎么都说健康,但就是有东西停了?」查下来端点没撒谎 —— 是覆盖缺口:
    # 它们回答的是一个比「系统健康吗」小得多的问题,而名字承诺了全景。
    # 库里 67 张表,被判活的 11 张;**9 张 NAV 表只有 1 张在看**。
    #
    # 覆盖不全**不把裁决压红** —— 那会造出一盏永久红灯,而常亮的灯等于坏灯,
    # 正是这里要修的病本身。改为:裁决照旧,但带上 `covers` 与 `unqualified`。
    # ── S-282:循环心跳 —— 「循环还在」和「循环还在成功」是两件事 ─────────────
    # signal_outcomes 死 123 天的机制:循环活着、每天跑、每天失败,
    # 而失败只进 stdout。**一个只进 stdout 的失败等于没有发生。**
    try:
        from src.api.loop_beat import overall as _b_overall
        from src.api.loop_beat import read_beats
        out["loops"] = _b_overall(await read_beats())
        _lv = out["loops"].get("verdict")
        if _lv == "failing" and out.get("verdict_source") != "producers":
            out["verdict"] = "loops_failing"
            out["verdict_source"] = "loops"
    except Exception as _be:                                      # noqa: BLE001
        out["loops"] = {"verdict": "unknown",
                        "note": f"{type(_be).__name__} —— 读不到 ≠ 都在跑"}

    # ── A-13:每个循环的 liveness SLO(「最近一次成功」+「最后心跳」双时钟) ───
    # 「心跳还活着」(loops.verdict) ≠「最近跑成功过」。一个循环可以每 6h 跑
    # 一次、连续 5 天每次都失败 —— 心跳表面正常,但 last_ok_at 已经 5 天前。
    # 这次 09-14 估值点没起来就是这个形状的 4 个 marker loop 叠加 (S-323)。
    # 用 `src.api.liveness` 给每行附 live / stale / dead 三值,再在顶层裁决
    # 上把 marker 死 / 僵当成 critical —— 因为 NAV 表能不能 mark 是这堆循环
    # 里唯一的硬指标。
    try:
        from src.api.liveness import compute_liveness_summary as _liveness
        _loop_rows = (out.get("loops") or {}).get("rows") or []
        out["liveness"] = _liveness(_loop_rows)
        _lv_overall = out["liveness"].get("overall")
        if _lv_overall == "critical":
            # 顶层 override,和 producers_dead 同级:不是「loops 也 failing」,
            # 而是「marker 循环超时 / 死亡 —— NAV 没在 mark」。
            if not (out.get("verdict") or "").startswith("producers_"):
                out["verdict"] = "liveness_critical"
                out["verdict_source"] = "liveness"
    except Exception as _le:                                      # noqa: BLE001
        out["liveness"] = {"overall": "unknown",
                           "note": f"{type(_le).__name__} —— 读不到 ≠ 都健康"}

    try:
        # S-340 同上:`watch_census` 也走 `rpc_with_detail`(S-323m),把 outcome + body
        # 透出;同一类「读不到 ≠ 全覆盖」的假 unknown(S-180)。
        from src.api.rpc_diagnostics import rpc_with_detail as _rpc_read_census
        from src.api.rpc_diagnostics import render_detail as _render_rpc
        from src.data.market.watch_census import census as _census
        from src.data.market.watch_census import qualify_verdict as _qual
        _tbls, _rpc_detail = await _rpc_read_census("watch_census", {})
        # S-353:写入台账是一份**不需要手写规则**的判活来源。`COVERAGE` 是手写字典,
        # 所以每建一张表就多一个 not_covered;`write_log` 自动覆盖每一张被写的表。
        # 读不到就传 None —— **读不到 ≠ 没人写过**,两者绝不能同形。
        _wh_rows, _wh_detail = await _rpc_read_census("write_health", {})
        _wh = ({r["table_name"]: r for r in _wh_rows
                if isinstance(r, dict) and r.get("table_name")}
               if isinstance(_wh_rows, list) else None)
        if isinstance(_tbls, list) and _tbls:
            _c = _census([r.get("table_name") for r in _tbls if r.get("table_name")],
                         write_health=_wh)
            out["coverage"] = {k: _c[k] for k in (
                "n_not_covered", "n_write_observed", "n_dark",
                "n_blocking", "n_total", "n_covered",
                "not_covered_by_tier", "verdict", "reason")}
            # 写入台账本身读不到时要说出来 —— 否则 n_dark 会把「我们没问到」
            # 渲染成「真的没人写过」,正是这张表要消灭的那一类同形。
            if _wh is None:
                out["coverage"]["write_ledger"] = (
                    f"**读不到 write_health() —— n_dark 因此偏高**:"
                    f"{_render_rpc(_wh_detail)}")
            out["verdict_scope"] = _qual(out.get("verdict", "unknown"), _c)
        else:
            out["coverage"] = {
                "verdict": "unknown",
                "reason": (f"{_render_rpc(_rpc_detail)} —— "
                           f"**读不到 ≠ 全覆盖**"),
                "diagnostic": _rpc_detail,
            }
    except Exception as _ce:                                      # noqa: BLE001
        out["coverage"] = {
            "verdict": "unknown",
            "reason": f"{type(_ce).__name__} —— 读不到 ≠ 全覆盖",
            "diagnostic": {"outcome": "endpoint_exception",
                           "exc_type": type(_ce).__name__,
                           "exc_msg": str(_ce)[:200]},
        }
    out["verdict_note"] = (
        "**顶层裁决取自 by_source(每源 × 覆盖标的数),不是 ohlcv_daily。**"
        "后者回答的是「这一轮跑完没有」,它的 max(trade_date) 在自愈式回填下是"
        "瞬态值 —— 两块并排是有意的(S-251),但只有这一个回答"
        "「我该担心吗」。取值见 by_source.by_domain。")

    # ── §BOOKS: 每本 paper book 的最后一次 mark(S-288)────────────────────
    # 2026-09-04,Minimax-C 审计交易模块,判定「没有任何 book 在 live/paper trade
    # 跑」。实测当天:6 本在 mark,而**他没点名的两本真的死了** ——
    # `two_layer_paper_nav` 停在 08-22,`pod_aggregator_nav` / `factor_tilt_nav`
    # 各 0 行(表建了,writer 从未生效)。三条事实错、两条真缺陷漏掉。
    #
    # 原因不是他不小心:**他没有 Supabase 读权限**,只能从端点反推,而他抽查的
    # 那一小时恰好是 ① 熄火的窗口(S-285),于是从一本推广到十本。S-276 同款 ——
    # 一条 lane 只能判断它看得见的东西,答案是给视野,不是要求更谨慎。
    #
    # 这块用 X-Internal-Token 就能读,不需要发数据库凭证,所以它是**最低成本的
    # 那条视野**。`n_rows` 与 `last_mark` 并列:0 行和「停更」是两种病,一个是
    # writer 从未接通,一个是接通后死了,混在一起会把前者当成后者去重启。
    #
    # ⚠️ TOKEN-GATED, and I nearly shipped it ungated. **This endpoint is
    # deliberately PUBLIC** — its docstring says so: it was built 2026-07-31 for
    # an external uptime probe that cannot authenticate. Book names and their
    # health are architecture, and CLAUDE.md #8 keeps architecture off surfaces a
    # competitor reads. So the freshness verdict stays public and the book roster
    # appears only with the internal token.
    #
    # Worth naming the near-miss: I was adding VISIBILITY, which felt like a pure
    # good, and "who else can see this" is not a question visibility work prompts
    # you to ask. The same shape as every other defect this week — the change was
    # right and its SCOPE was wrong.
    # ⚠️ `books` 永远存在,哪怕被 token 挡住。
    #
    # 第一版是 `if _tok_ok:` 包住整块 —— 于是没带 token 时字段**不存在**,而一个
    # 还没部署这段代码的旧版本同样**不存在**。Jazz 2026-09-04 跑 `jq '.books'`
    # 拿到 `null`,而那个 null 无法区分三件事:没部署 / token 不对 / RPC 失败。
    #
    # 这正是我这一整轮在修的 miss-vs-error 塌缩(S-180 · S-185 · S-194 · S-285),
    # **由我在修它的同一天亲手又造了一个**。写守卫的人不会自动免疫于守卫防的东西;
    # 唯一有效的是把「三值」当默认反射,而不是当一条要想起来的规则。
    _books_key = "books"
    if not _tok_ok:
        out[_books_key] = {
            "verdict": "gated",
            "reason": ("book 名册需要 X-Internal-Token —— 本端点对外部探针公开,"
                       "而 book 名字与存活状态是架构信息(规则 8)。"
                       "**看到这一行就说明这段代码已经部署**;字段整个缺失才是没部署。"),
        }
    else:
        try:
            # S-340 同上:`paper_book_freshness` 走 `rpc_with_detail`,把 outcome
            # + body 透出。让 Jazz 09-04 那次 `jq '.books'` 拿到 null、不知道是
            # 没部署/token 错/RPC 失败(S-285 教训)的同类问题 —— 现在三值落地。
            from src.api.rpc_diagnostics import rpc_with_detail as _rpc_read_books
            from src.api.rpc_diagnostics import render_detail as _render_rpc
            _books, _rpc_detail = await _rpc_read_books("paper_book_freshness", {})
            out[_books_key] = _books if isinstance(_books, list) else {
                "verdict": "unknown",
                "reason": (f"{_render_rpc(_rpc_detail)} —— "
                           f"**读不到 ≠ 都在跑**"),
                "diagnostic": _rpc_detail,
            }
        except Exception as _bfe:                                 # noqa: BLE001
            out[_books_key] = {
                "verdict": "unknown",
                "reason": f"{type(_bfe).__name__} —— 读不到 ≠ 都在跑",
                "diagnostic": {"outcome": "endpoint_exception",
                               "exc_type": type(_bfe).__name__,
                               "exc_msg": str(_bfe)[:200]},
            }
    return out


@app.get("/internal/health-summary")
async def health_summary():
    """One health verdict over Mac Mini push freshness, universe, contract drift,
    and MacroBrief. Read by the heartbeat loop + ops. Public read (no secrets)."""
    from src.api.health import compute_health_summary
    return await compute_health_summary()


@app.get("/internal/prediction-track-record")
async def prediction_track_record(x_internal_token: str = Header(None)):
    """Per-source predictive track record (hit rate + directional alpha).

    ── S-262:原本是 "Public read",现在收进 token 门 ────────────────────────
    实测 2026-08-29,我用浏览器不带任何凭证拿到:

        {"status":"ok","sources":{"signal":{"n":99,"scored":91,
         "hit_rate_pct":28.6,"avg_directional_alpha_pct":-2.817}}}

    **它把命中率和负超额公开在一个 `/internal/` 路径上。**

    收它不是因为难看 —— 是因为**它和我们刚定的展示口径矛盾**。
    Jazz 2026-08-30 对 `/quant` 的决定是「跑得不好的可以先不展示」,
    而那块面板现在会在可测样本不足时整块不渲染(S-257)。
    同一批数字在这里却是**无鉴权公开**的。

    > 一个地方说「不能声称就不声称」,另一个地方把同类数字裸奔 ——
    > 不一致本身就是问题,无论选哪一边。

    这里选与 S-257 一致的那边。查实无消费者后收口:
    仓库 / `Shadow/`(Mac 侧)/ `dashboard/src` 全部 grep 无引用,
    只有 `main.py` 自身和一份 transcript。
    """
    # ⚠️ 这里【不能】写 `_INTERNAL_TOKEN` —— 那个常量只在 `src/api/routers/*.py` 里,
    # `main.py` 没有。我第一版从 routers 抄了模式,结果是 NameError,
    # **而且只在鉴权分支上抛** —— import 能过、py_compile 能过、正常路径能过,
    # 只有真的有人不带 token 来打时才炸,然后返回 500 而不是 401。
    # 今天第二次踩「只在错误路径上炸」(auth.py 的 _log vs _logger)。
    # `main.py` 也【没有】导入 HTTPException —— 它自己的 /internal/ 路由用的是
    # `JSONResponse(status_code=401, ...)`。这是同一个改动里第三次
    # 「只在错误路径上炸」:先是 _INTERNAL_TOKEN 不存在,再是 HTTPException 不存在。
    # 三次都是**跨模块抄惯用法而不查导入**,三次都是 import/py_compile 全过、
    # 正常路径全过,只有真的有人不带 token 来打时才 500。
    # 静态扫描抓不到任何一次 —— 抓到它们的是 TestClient 打了一次真请求。
    # ⚠️ 用 `_os` 别名,不用裸 `os`:这两个函数体里**后面有局部 `import os`**,
    # 那会让 `os` 在整个函数作用域内变成局部名,于是鉴权分支上的
    # `os.environ` 抛 `UnboundLocalError`。这是同一个改动里的**第四次**
    # 「只在错误路径上炸」:_INTERNAL_TOKEN 不存在 → HTTPException 不存在 →
    # os 被遮蔽。四次的共同点是**静态检查一次都抓不到**,
    # 而每一次都是 TestClient 打一个真请求抓到的。
    require_internal_token(x_internal_token)
    from src.data.signals.prediction_resolver import source_track_record
    return await source_track_record()


@app.get("/api/v1/signals/causal-paper")
async def causal_paper(response: Response = None):
    """Live PAPER track record of the causal positioning sleeve (walk-forward + cost
    validated market-neutral edge). NAV curve + Sharpe/DD from causal_paper_nav.
    See src/data/signals/causal_paper.py."""
    from fastapi import Response as _Response  # defensive (also imported at module top)
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=600, stale-while-revalidate=1200"
    from src.data.signals.causal_paper import get_curve
    try:
        return await get_curve()
    except Exception as e:
        return {"error": "causal_paper_unavailable", "detail": str(e)[:120]}


@app.get("/api/v1/signals/two-layer-paper")
async def two_layer_paper(response: Response = None):
    """Live PAPER track record of the §5b two-layer book (V5c core × C regime overlay).
    Starts the FORWARD out-of-sample clock R57 flagged as the missing piece. Reports
    days_engaged vs days_flat honestly — the book holds ZERO size while the core is
    structurally dead rather than fabricating exposure. See src/data/signals/two_layer_paper.py."""
    from fastapi import Response as _Response
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=600, stale-while-revalidate=1200"
    from src.data.signals.two_layer_paper import get_curve
    try:
        return await get_curve()
    except Exception as e:
        return {"error": "two_layer_paper_unavailable", "detail": str(e)[:120]}


@app.get("/api/v1/signals/fusion-paper")
async def fusion_paper(response: Response = None):
    """Live PAPER track record of the R64 fusion cell (25% R46 pillar_O + 75% R62
    fade-the-crowd gated). §P1 forward commitment + §P2 binding capacity declaration
    are pre-declared and locked at production time. Reports NAV curve + per-day fill
    ratio + slippage + capacity status so the CRUDE $5M ceiling becomes a real number
    as live price/ADV data accumulates. `validated` flag flips true after ≥60 forward
    days. See src/data/signals/fusion_paper.py."""
    from fastapi import Response as _Response
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=600, stale-while-revalidate=1200"
    from src.data.signals.fusion_paper import get_curve
    try:
        return await get_curve()
    except Exception as e:
        return {"error": "fusion_paper_unavailable", "detail": str(e)[:120]}


@app.get("/api/v1/signals/r76-paper")
async def r76_paper(response: Response = None):
    """Strategy 2 — Live PAPER track record of the R76 standalone funding-residual L/S
    cell (5d/0bps, k=3, sign=high_fund_long). The only survivor of the cross-sectional
    funding-residual family on the 770-day panel (R76 LEVEL ✓ / R95 IVOL PARTIAL /
    R96 MOMENTUM PARTIAL). R76 is the leg that made R77 fusion's lesson #43 work
    in the first place. §Strategy-2 forward commitment + §P2 binding capacity
    declaration (start: $1M) are pre-declared and locked at production time.
    Reports NAV curve + cell config + validation countdown. `validated` flag
    flips true after ≥60 forward days. See src/data/signals/r76_strategy2_paper.py."""
    from fastapi import Response as _Response
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=600, stale-while-revalidate=1200"
    from src.data.signals.r76_strategy2_paper import get_curve
    try:
        return get_curve()
    except Exception as e:
        return {"error": "r76_paper_unavailable", "detail": str(e)[:120]}


@app.get("/api/v1/signals/pod-aggregator")
async def pod_aggregator(response: Response = None):
    """Strategy 3 — Live PAPER track record of the pod aggregator book (frozen cell
    w_R46=0.34/w_R62=0.33/w_R76=0.33). Three safety properties the sandbox verdict
    cleared: cross-pod correlation gate (max |corr| < 0.30), 12% ann vol target,
    per-pod -15% DD circuit breaker (monotonic disable). Returns NAV curve +
    surviving pods + dropped pods + tripped breakers + max retained correlation.
    `validated` flag flips true after ≥60 forward days. See
    src/data/signals/pod_aggregator_paper.py."""
    from fastapi import Response as _Response
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=600, stale-while-revalidate=1200"
    from src.data.signals.pod_aggregator_paper import get_curve
    try:
        return await get_curve()
    except Exception as e:
        return {"error": "pod_aggregator_unavailable", "detail": str(e)[:120]}


@app.get("/api/v1/signals/factor-tilt")
async def factor_tilt(response: Response = None):
    """Strategy 4 — Live PAPER track record of the cross-asset factor tilt book.
    Long-only tilt over the 58-asset universe (41 crypto + 17 TradFi ETFs) ranked by
    composite z_quality + z_momentum + z_lowrisk, sized by H3.2 conviction [0.5, 1.75],
    vol-targeted to 12% ann. Zero shorts (CLAUDE.md canonical default long-only).
    Returns NAV curve + per-factor Sharpe attribution + max single-factor share
    + today return + today excess vs hold-the-bench. `validated` flag flips true
    after ≥60 forward days. See src/data/signals/factor_tilt_paper.py."""
    from fastapi import Response as _Response
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=600, stale-while-revalidate=1200"
    from src.data.signals.factor_tilt_paper import get_curve
    try:
        return await get_curve()
    except Exception as e:
        return {"error": "factor_tilt_unavailable", "detail": str(e)[:120]}


@app.get("/api/v1/signals/fusion-paper-tracking")
async def fusion_paper_tracking(response: Response = None):
    """R66 monitoring surface for the live R64 fusion cell.

    Returns the live-vs-OOS Sharpe gap, detector fire-rate, measured capacity
    evolution, validation countdown, max drawdown, and §P3 lifecycle events.
    The monitor is informational only; frozen R64 cell constants are unchanged.
    See src/research/validation/fusion_paper_tracking.py.
    """
    from fastapi import Response as _Response
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=600, stale-while-revalidate=1200"
    from src.research.validation.fusion_paper_tracking import compute_tracking_snapshot
    try:
        return await compute_tracking_snapshot()
    except Exception as e:
        return {"error": "fusion_paper_tracking_unavailable", "detail": str(e)[:120]}


@app.get("/api/v1/signals/nav-monitor")
async def nav_monitor(response: Response = None):
    """R66 live NAV gap monitor — every committed paper book is checked against the
    OOS expectation pinned in its source report. Returns a per-book gap (live
    annualized Sharpe − OOS Sharpe) + status (warming_up / on_track / DRIFT /
    BREAKING / OVERPERFORM). Honest read of whether the live book is tracking what
    the report said, applied to both fusion_paper (R64/R65) and two_layer_paper
    (C-S4 §5b). See src/data/signals/nav_monitor.py."""
    from fastapi import Response as _Response
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=600, stale-while-revalidate=1200"
    from src.data.signals.nav_monitor import run_monitor
    try:
        return await run_monitor()
    except Exception as e:
        return {"error": "nav_monitor_unavailable", "detail": str(e)[:120]}


@app.get("/api/v1/signals/dingge-paper")
async def dingge_paper(response: Response = None):
    """Live PAPER track record of the 顶格 RWA volume-gated sleeve. Cannot be backtest-
    validated (instrument class all-2026) → accrues forward instead. NAV curve from
    dingge_paper_nav. See src/data/signals/dingge_paper.py."""
    from fastapi import Response as _Response
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=600, stale-while-revalidate=1200"
    from src.data.signals.dingge_paper import get_curve
    try:
        return await get_curve()
    except Exception as e:
        return {"error": "dingge_paper_unavailable", "detail": str(e)[:120]}


@app.get("/api/v1/signals/combined-book")
async def combined_book(response: Response = None):
    """Live NAV of the signal factory's walk-forward-validated nucleus — one market-neutral
    ensemble book. Provenance: nucleus signals + backtest reference (combined Sharpe ~1.56,
    ENB ~3.7) + the live curve, so a consumer can verify, not just trust.
    See src/data/signals/combined_book.py + src/research/factory/signal_factory.py."""
    from fastapi import Response as _Response
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=600, stale-while-revalidate=1200"
    from src.data.signals.combined_book import get_curve
    try:
        return await get_curve()
    except Exception as e:
        return {"error": "combined_book_unavailable", "detail": str(e)[:120]}


@app.get("/api/v1/signals/scalable-book")
async def scalable_book(response: Response = None):
    """Live NAV of the profit-max, high-capacity multi-strategy book (FACTOR + TREND + CARRY,
    vol-targeted, on the deepest instruments). Candidate — accruing an honest, capacity-honest
    track record. See src/data/signals/scalable_paper.py."""
    from fastapi import Response as _Response
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=600, stale-while-revalidate=1200"
    from src.data.signals.scalable_paper import get_curve
    try:
        return await get_curve()
    except Exception as e:
        return {"error": "scalable_book_unavailable", "detail": str(e)[:120]}


# ── Conviction Engine — daily watchlist compute → cache (heavy: ~20 network calls) ──
async def _conviction_loop():
    await _asyncio.sleep(_boot_delay(600))   # 10 min warmup
    while True:
        try:
            from src.data.narrative.conviction_engine import get_watchlist, persist_watchlist, resolve_and_track
            from src.data.market.data_layer import _redis_set
            # S-863:get_watchlist() 是约 20 次同步请求(DefiLlama 收入 + K 线),放进线程 —— 11-14 09:56 事件循环在
            # fundamental_momentum._daily_revenue 上停了 5.0 秒。
            wl = await _asyncio.to_thread(get_watchlist)      # narrative events (LLM half) wired in P2
            await _redis_set("conviction:watchlist", wl, ttl=2 * 24 * 3600)
            n_logged = await persist_watchlist(wl)                    # P4: accrue candidates as predictions
            tr = await resolve_and_track()                           # P4: resolve matured + score the conjunction
            await _redis_set("conviction:track_record", tr, ttl=2 * 24 * 3600)
            print(f"[CONVICTION] watchlist {wl.get('n')} cands (logged {n_logged}), "
                  f"top={wl['candidates'][0]['symbol'] if wl.get('candidates') else None}; "
                  f"track_record={tr.get('status')} resolved={tr.get('total_resolved')}")
            await _iteration_result("_conviction_loop", {**tr, "status": "ok" if tr.get("status") in ("ok", "skipped", "accruing") else tr.get("status")}, ok_key="status")   # 10-30
        except Exception as _e:
            print(f"[CONVICTION] ⚠️  loop failed: {_e}")
            await _iteration_error("_conviction_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(24 * 3600)


@app.on_event("startup")
async def _start_conviction_loop():
    if os.environ.get("DISABLE_CONVICTION", "").lower() not in ("1", "true", "yes"):
        _asyncio.create_task(_conviction_loop())
        print("[CONVICTION] ✅ daily conviction-watchlist loop scheduled")


# ── AI briefing loop — LLM (MiniMax/LM Studio) writes the signal-feed prose over the
# deterministic facts, cached to Redis so the feed request never blocks on the model.
# No-op when no LLM endpoint is configured (feed falls back to template narrative). ──
async def _ai_briefing_loop():
    await _asyncio.sleep(_boot_delay(300))   # 5 min warmup — let conviction/positioning caches populate
    while True:
        try:
            from src.api.routers.signals import refresh_ai_briefing
            r = await refresh_ai_briefing()
            print(f"[AI-BRIEFING] {r.get('status')} — {r.get('coverage') or r.get('reason') or ''}")
            # skipped(没配 LLM)算正常;unavailable / generated_uncached 是降级 ⇒ refused + 原因
            await _iteration_result("_ai_briefing_loop", {**r, "refused": r.get("status") in ("unavailable", "generated_uncached")}, ok_key="status")   # 10-30 记真话
        except Exception as _e:
            print(f"[AI-BRIEFING] ⚠️  loop failed: {_e}")
            await _iteration_error("_ai_briefing_loop", _e)   # S-564 / T-061
        await _asyncio.sleep(30 * 60)   # every 30 min


@app.on_event("startup")
async def _start_ai_briefing_loop():
    _asyncio.create_task(_ai_briefing_loop())
    print("[AI-BRIEFING] ✅ signal-feed narrative loop scheduled (LLM over facts)")


@app.get("/api/v1/conviction/watchlist")
async def conviction_watchlist(response: Response = None):
    """AI-augmented conviction watchlist — ranked structural-winner candidates (L1 moat × L2
    catalyst × L3 fundamental momentum × L4 trend) for DISCRETIONARY conviction, NOT a signal.
    Served from the daily cache. See docs/CONVICTION_ENGINE_PLAN.md."""
    from fastapi import Response as _Response
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=1800, stale-while-revalidate=3600"
    from src.data.market.data_layer import _redis_get
    try:
        wl = await _redis_get("conviction:watchlist")
        return wl if isinstance(wl, dict) else {"status": "warming_up", "note": "watchlist computes daily; not yet cached"}
    except Exception as e:
        return {"error": "conviction_unavailable", "detail": str(e)[:120]}


@app.get("/api/v1/conviction/track-record")
async def conviction_track_record(response: Response = None):
    """P4 self-verification: does the conviction CONJUNCTION (L1∧L2∧L3∧L4) predict forward alpha
    even though no single layer does (R21)? IC of the conviction score + each layer vs resolved
    30d benchmark-relative outcomes. Accrues forward. See docs/CONVICTION_ENGINE_PLAN.md."""
    from fastapi import Response as _Response
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=1800, stale-while-revalidate=3600"
    from src.data.market.data_layer import _redis_get
    try:
        tr = await _redis_get("conviction:track_record")
        return tr if isinstance(tr, dict) else {"status": "accruing", "note": "candidates logged daily; resolves at 30d horizon"}
    except Exception as e:
        return {"error": "conviction_track_record_unavailable", "detail": str(e)[:120]}


@app.get("/api/v1/portfolio")
async def portfolio(response: Response = None):
    """The assimilated top-level book — one coherent hierarchy over all the sleeves/books:
    CORE (scalable, deployable) · COMPONENTS (inside core) · CANDIDATES (orthogonal, accruing) ·
    breadth · discipline. Read-only composition. See src/data/signals/portfolio.py."""
    from fastapi import Response as _Response
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=300, stale-while-revalidate=900"
    from src.data.signals.portfolio import get_portfolio
    try:
        return await get_portfolio()
    except Exception as e:
        return {"error": "portfolio_unavailable", "detail": str(e)[:120]}


@app.get("/api/v1/signals/dingge-board")
async def dingge_board(response: Response = None):
    """Live 顶格 board — tokenized-RWA perps whose funding pinned the cap (24/7-on-chain vs
    closed-underlying blowoff), with the 量能/volume read + direction lean. Jazz-derived,
    validated (experiment_runs: funding_dingge_reversal). See src/data/signals/dingge_rwa.py."""
    from fastapi import Response as _Response  # defensive (also imported at module top)
    if response is None:
        response = _Response()
    if response:
        response.headers["Cache-Control"] = "public, max-age=900, stale-while-revalidate=1800"
    import asyncio as _a, datetime as _d
    from src.data.signals.dingge_rwa import scan_live
    from src.api.ttl_cache import swr

    async def _scan():
        board = await _a.to_thread(scan_live)
        active = [b for b in board if b.get("at_cap") or (b.get("days_since_cap") is not None and b["days_since_cap"] <= 45)]
        return {"board": board, "active_or_recent": len(active), "as_of": _d.datetime.now(_d.timezone.utc).isoformat()}
    try:
        # the scan takes ~7 s; it was re-run on every page view (2026-10-29). 15 min fresh, then served stale while one refresh runs
        return await swr("dingge_board", 900, _scan)
    except Exception as e:
        return {"error": "dingge_board_unavailable", "detail": str(e)[:120]}


@app.get("/internal/loop-health")
async def loop_health():
    """Per-stage flow check over the whole loop (ingest→compute→store→measure→feedback).
    Makes an orphaned stage impossible to hide. Public read (no secrets). See loop_health.py."""
    from src.api.loop_health import check_loop_health
    base = os.environ.get("PUBLIC_BASE_URL", "https://looloomi.ai")
    return await check_loop_health(base)


@app.post("/internal/notify/test")
async def notify_test(payload: dict = None, x_internal_token: str = Header(None)):
    """Send a test Telegram alert. INTERNAL_TOKEN guarded. Confirms env wiring."""
    require_internal_token(x_internal_token)
    from src.api.notify import notify_telegram, telegram_configured
    msg = (payload or {}).get("text") or "✅ CometCloud alerts wired — Telegram is live."
    ok = await notify_telegram(msg)
    return {"configured": telegram_configured(), "sent": ok}


@app.get("/internal/beta-core-probe")
async def beta_core_probe(x_internal_token: str = Header(None)):
    """What WOULD the ① book do right now? Dry run — computes regime, cap and gross
    without writing a row or touching state.

    WHY THIS EXISTS (2026-08-11). A mark is written once per day and
    `mark_and_rebalance` returns `already_marked` on re-entry, so a fix deployed
    after the day's mark cannot show up until tomorrow's mark, and its EFFECT on
    excess cannot show up until the day after — returns are booked off the previous
    mark's weights. That is correct behaviour: rewriting a booked mark would make
    the forward record retroactively editable, which is the one property this book
    cannot lose.

    But it left a two-day blind spot in which the only way to learn whether layer ③
    is biting was to wait. That is the wrong trade — the deploy is cheap to verify
    and expensive to be wrong about. This endpoint reads the same code path the loop
    will run tomorrow and reports its decision, so a regime-plumbing regression is
    caught in seconds instead of after two days of flat curve.

    Token-guarded: it is diagnostic, not investor-facing, and it names internals."""
    require_internal_token(x_internal_token)
    try:
        from src.data.signals.beta_core_paper import (
            _current_regime, _exposure_cap, _regime_history)
        hist = await _regime_history()
        regime, raw = await _current_regime()
        cap, cap_source = _exposure_cap(regime)
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": str(e)[:200]})
    return {
        "would_size_at_cap": cap,
        "cap_source": cap_source,
        "regime_confirmed": regime,
        "regime_raw": raw,
        "regime_history_days": len(hist),
        "regime_history_tail": hist[-7:],
        # The two failures this probe is meant to separate, named rather than left
        # for the reader to infer from a null.
        "diagnosis": (
            "regime feed empty — daily_macro_regime returned nothing or is stale; "
            "check the Railway log for 'daily_macro_regime read failed'"
            if not hist else
            "history too short to run the 5-day dwell filter; the book is sizing off "
            "the raw label, not the confirmed one"
            if len(hist) < 5 else
            "③ is live and biting — cap below 1.0"
            if cap < 1.0 else
            "③ is live and chose full exposure — this is a decision, not a fallthrough"
            if cap_source == "regime_map" else
            f"③ fell through: cap_source={cap_source}"),
        "note": ("dry run — no row written, no state touched. Today's already-booked "
                 "mark is NOT retroactively corrected by design."),
    }


@app.get("/internal/loops")
async def loops_envelopes(x_internal_token: str = Header(None)):
    """Mac-side job envelopes 的可读端 (S-390 P1)。

    读 `COMETCLOUD_ENVELOPE_POSTMORTEM`(默认 Mac 约定路径)JSONL,按
    `job_name` 去重返回最新观察。文件不存在 → `readable=false` + 解释 note,
    **不是"一切正常"**。

    与 `/internal/loop-health`(全流程 sweep,Seth 写)、`/internal/data-freshness`
    的 `loops.rows`(Seth lane `_beat()` 心跳)是**三套独立数据源**,不重叠:
    本端点专看 Mac lane launchd job,另两个看 Seth lane in-process loop。
    合并会让"哪个 lane 失败"这个信号消失(§S-364)。

    Token-guarded:envelope 含 Mac-side 错误信息,不是公开面。
    """
    require_internal_token(x_internal_token)
    try:
        from src.api.loops_envelopes import build_report, to_dict
        report = build_report()
        return to_dict(report)
    except Exception as _e:                                    # noqa: BLE001
        from datetime import datetime, timezone as _tz
        return {"readable": False, "verdict": "unknown",
                "note": f"{type(_e).__name__}: {str(_e)[:160]}",
                "checked_at": datetime.now(_tz.utc).isoformat()}


@app.get("/internal/cg-quota")
async def cg_quota(x_internal_token: str = Header(None)):
    """CoinGecko / CoinMarketCap 的额度状态(S-894)。

    **为什么需要这个端点**:2026-11-17 起 CoinGecko 超额调用要钱。原来我们
    既不知道今天发了多少,也不知道闸门为什么关了 —— 账单是唯一的反馈,那时候
    已经晚了。这个端点让「今天花了多少 / 还剩多少 / 熔断了没有」变成
    一个可以随时 curl 的事实。

    ⚠️ **S-895 阶段 0**:`coingecko.used_today` 只数**闸门内**的消耗。闸门
    外的裸 client 在 `coingecko.unbudgeted_today` / `unbudgeted_endpoints`
    里 —— **`total_calls_today` 才是今天的真实总量**。

    Token-guarded:里面是运营口径,不是公开面。
    """
    require_internal_token(x_internal_token)
    try:
        from src.data.market.cg_guard import report as _cg_report
        cg = await _cg_report()
    except Exception as _e:                                    # noqa: BLE001
        cg = {"error": f"{type(_e).__name__}: {str(_e)[:160]}"}
    try:
        from src.data.market.cmc_provider import report as _cmc_report
        cmc = await _cmc_report()
    except Exception as _e:                                    # noqa: BLE001
        cmc = {"error": f"{type(_e).__name__}: {str(_e)[:160]}"}
    return {
        "coingecko": cg,
        "coinmarketcap": cmc,
        "checked_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
    }


@app.get("/internal/build-state")
async def build_state():
    try:
        from src.api.contracts.cis_push import SCHEMA_VERSION
    except Exception:
        SCHEMA_VERSION = "unknown"

    git_sha = (
        os.environ.get("RAILWAY_GIT_COMMIT_SHA")
        or os.environ.get("GIT_COMMIT_SHA")
        or os.environ.get("SOURCE_COMMIT")
        or ""
    )

    # Last Mac Mini push: freshness + provenance (from the CIS hot cache)
    last_push = {"present": False}
    try:
        from src.api.store import redis_get
        cached = await redis_get()
        if cached:
            age = _time.time() - float(cached.get("last_updated") or 0)
            uni = cached.get("universe") or []
            prov = cached.get("provenance") or {}
            last_push = {
                "present":         True,
                "age_seconds":     round(age, 1),
                "stale":           age > 3600,   # pushes are ~30min; >1h = problem
                "asset_count":     len(uni),
                "schema_version":  cached.get("schema_version"),
                "engine_git_sha":  prov.get("engine_git_sha"),
                "config_hash":     prov.get("config_hash"),
                "drift_warnings":  len(cached.get("contract_warnings") or []),
            }
    except Exception as _e:
        last_push = {"present": False, "error": str(_e)}

    return {
        "service":         "looloomi-api",
        "version":         app.version,
        "environment":     _ENV,
        "git_sha":         git_sha,
        "git_sha_short":   git_sha[:8] if git_sha else None,
        "git_branch":      os.environ.get("RAILWAY_GIT_BRANCH"),
        "deployment_id":   os.environ.get("RAILWAY_DEPLOYMENT_ID"),
        "contract_schema_version": SCHEMA_VERSION,
        "route_count":     len(app.routes),
        "uptime_seconds":  round(_time.time() - _BOOT_TS, 1),
        "last_cis_push":   last_push,
        # ⚠️ ROLE 是决定这个进程能不能写系统记录的唯一开关,而在今天之前它在生产里
        # 完全不可见 (S-228)。`APP_ROLE` 未设 ⇒ fail-closed 成 `replica` ⇒ 每一次
        # 经过 role gate 的写入都被【静默拒绝】,只在 Railway 日志里留下一行、
        # 而且每个目标只留一次。
        #
        # 于是两个世界从外面看一模一样:
        #   (a) primary,而某张表空是因为没人调那个写入端点
        #   (b) replica,而每一次写入都在被拒
        # 修法毫不相干。凭证只报存在与否,值永远不出现。
        "runtime_role":    _role_echo(),
        "as_of":           _time.time(),
    }


def _role_echo() -> dict:
    """角色 + 写入能力 + 拒绝计数。不含任何凭证值。"""
    try:
        from src.api.runtime_role import ROLE, is_writer, refusal_counts
        counts = refusal_counts()
        return {
            "role": ROLE,
            "may_write_shared_record": is_writer(),
            "write_refusals": counts,
            # 空字典有两个意思,所以把它们分开写出来,不要让读的人去猜。
            "refusals_note": ("no write has been refused" if not counts else
                              f"{sum(counts.values())} refusals across "
                              f"{len(counts)} targets — gated writes are NOT landing"),
        }
    except Exception as e:                                        # noqa: BLE001
        return {"role": "unknown", "error": f"{type(e).__name__}: {str(e)[:80]}"}


# ── Serve React SPA ───────────────────────────────────────────────────────────

dashboard_path = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "dashboard", "dist"
)

# T-021 (2026-09-26 audit): 6 个静态 .html 是历史邮件 / 博客 / SEO 留下的
# 入口。SPA 是单页应用,SECTIONS 由 Sidebar.jsx onNavigate 客户端切,
# 没有任何对应独立 HTML。这些 URL 之前被 catch-all serve 成 index.html
# (200 / 41121 bytes) —— 用户看到 SPA shell 但 URL 留在 /market.html,
# 旧链接刷新就 200 OK landing page,UX 错位 + 误导爬虫。
# 301 → /app.html:友好给出 SPA 入口,客户端 section 切到对应 tab。
_DEAD_HTML_REDIRECTS = {
    "market.html":       "/app.html",
    "cis.html":          "/app.html",
    "vault.html":        "/app.html",
    "protocol.html":     "/app.html",
    "intelligence.html": "/app.html",
    "quant-gp.html":     "/app.html",
}

# T-021 dead API doc (404-by-design):以下 4 个路径**不在任何 router 注册**,
# 走 catch-all 的 _api_prefixes 拦截 → 404 JSON。SPA bundle 不调用(走的是
# 旁边的真路径),保留 404 是契约 — 任何"修复"成 200 都是新功能,
# 需要走 T-023 (data_source 染色) 等 acceptance path。
#
#   /api/v1/intelligence/signals  → SPA 用 /api/v1/signals/feed
#   /api/v1/vault/positions       → SPA 用 /api/v1/trading/positions
#   /api/v1/protocol/metrics      → SPA 用 /api/v1/protocols/universe  ← 复数
#   /api/v1/quant/gp-status       → QuantMonitor 用 /api/v1/trading/{metrics,positions,order}
#
# 如果未来真的要"复活"其中之一 → 这是新功能,起新 task card,不要在这里改。

if os.path.exists(dashboard_path):
    app.mount("/assets", StaticFiles(directory=os.path.join(dashboard_path, "assets")), name="assets")

    @app.get("/")
    async def serve_dashboard():
        return FileResponse(os.path.join(dashboard_path, "index.html"))

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        # T-021: dead-link .html 301 → /app.html (rationale at _DEAD_HTML_REDIRECTS above)
        if full_path in _DEAD_HTML_REDIRECTS:
            return RedirectResponse(url=_DEAD_HTML_REDIRECTS[full_path], status_code=301)
        # API/internal/ws/mcp paths that don't match any router → 404 JSON (not SPA fallback)
        _api_prefixes = ("api/", "internal/", "ws/", "mcp/", "mcp-sse", ".env", "config", "secrets", "admin", ".git")
        if any(full_path.startswith(p) for p in _api_prefixes):
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        # EXISTENCE IS CHECKED, NOT CAUGHT (S-160, 2026-08-13).
        #
        # This read:
        #     try:    return FileResponse(file_path)
        #     except FileNotFoundError: pass
        #     return FileResponse(index.html)
        #
        # Starlette's FileResponse is LAZY — it does not stat the file when
        # constructed, it stats when the response is sent. So a missing file
        # raises nothing here, the `except` never fires, the index.html line is
        # dead code, and the error surfaces AFTER the handler returned, as a
        # RuntimeError that FastAPI turns into a 500.
        #
        # Measured 2026-08-13: every SPA deep link was 500 —
        #     /  200 · /cis 500 · /intelligence 500 · /strategies 500
        #     /vault 500 · /diagnose 500
        # Only "/" worked, because it has its own explicit route. The app was
        # usable only if you landed on "/" and navigated client-side; a refresh
        # or a shared link showed a blank shell whose panels then rendered
        # "API error: 500" — which sent two people hunting the API for hours
        # while every API endpoint was returning 200.
        #
        # A try/except around a call that cannot raise the exception being
        # caught is indistinguishable from no error handling at all, and reads
        # like more.
        safe = os.path.normpath(os.path.join(dashboard_path, full_path))
        # normpath collapses "..", so a request for /../../etc/passwd resolves
        # outside the build directory. Serve the SPA shell instead of the file.
        if safe.startswith(dashboard_path) and os.path.isfile(safe):
            return FileResponse(safe)
        return FileResponse(os.path.join(dashboard_path, "index.html"))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
