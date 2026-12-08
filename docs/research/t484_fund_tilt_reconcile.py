"""T-484 —— S-640 两个读数打架:资金费拥挤倾斜在 S-975 回放里 0.965 分位,放到等权面板这把尺上 −3.35 点。

**为什么**(Seth 12-08 派活,台账 S-977 补注 3):同一个量(−7 日均资金费)在两把尺上符号相反。
S-975 说 fund_a1_u 回放 +15.5%、对同力度随机倾斜 0.965 分位;S-977 补注 3 说同一个量在等权三分位 /
30 天 / 25 名的尺上,重建史 46 窗 −3.35 点(正的窗 43%)。12-25 是 S-640 的前向判读日,判之前先把两把尺对齐。

**本卡只解释,不判 S-640。**

## 三��开关 × 八格(写死在跑任何一次之前)

    周期 P   7 天(周一截面,看 7 天前向) | 30 天(每 30 天一个截面,看 30 天前向)
    宇宙 U   cap_a1_u 名单(24 名,core_cap.panel_universe) | S-977 的 25 名(cis_standard_outcomes 加密重建名)
    权重 W   tilt:cap 底上 exp(0.5·z) 倾斜(BTC/ETH 钉住,生产 S-640 口径)
             | tercile:等权三分位顶 − 底(S-977 口径)

八个格子用**同一段数据(2023-01 → 2026-11)同一把尺**(ohlcv_daily_canonical 的收盘)逐格给:
超额均值、正的期数占比、固定置换本底分位(≥ 200 次)。

## 两个端点(各自原口径复现;对不上先查为什么,不往下做)

    端点 A(S-975):生产 `cis_tilt.random_tilt_null`(mode="fund",binance_hist 面板 + ① 底 + run_nav 成本),
                   2023-01-02 → 2026-12-07,种子 976,n=200 ⇒ 期望 pct_vs_random ≈ 0.965、actual_excess ≈ +0.155
    端点 B(S-977):`selection_board` 的量法(连续分 ⇒ 三分位顶 − 底;x = a_ret − panel_fwd_30d),
                   cis_standard_outcomes provenance=reconstructed,加密 25 名,每 30 天一个截面
                   ⇒ 期望 46 窗、均值 ≈ −3.35 点、正的窗 ≈ 43%

## 钱往哪去(问题 0)

0a 这一层:② 面板内倾斜(名册里 fund_a1_u 这本账在名册之外候选),本卡不加仓、不改任何生产表 —— 只加一把对齐用的尺。
0b 读的是因还是反射:资金费拥挤是**因**(杠杆多空的边际成本),价格与资金费水平是它的反射;这里量的是「拥挤能不能挑」,
   不是「价格会不会涨」。0c 不是传统资管的老路:没有资产类别分桶、没有风险平价、没有门控加杠杆、没有回测挑规则机器
   —— 八格是一张固定的读数表,判据写死在跑之前。

## 用法

    python3 docs/research/t484_fund_tilt_reconcile.py --selftest
    python3 docs/research/t484_fund_tilt_reconcile.py --run          # 长跑;产物落 OUT_DIR
    python3 docs/research/t484_fund_tilt_reconcile.py --merge        # 合并产物 → 最终 JSON

不写任何生产表;不改 src/。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_DIR = Path("/Volumes/CometCloudAI/cometcloud-local/research/t484")

HOUSE_RULES = {
    "layer": "pod:名册外候选 fund_a1_u(S-640 资金费拥挤倾斜)的两把尺对齐 —— 账在名册之外,本卡只加一把尺,"
             "不建新仓、不改任何生产表、不判 S-640",
    "ruler": "S-975 的随机倾斜本底(回放 pct_vs_random ≥ 0.95)与 S-977 的等权面板尺(30 天超额,百分点)",
    "uses": ["CYCLE"],
    "rulings": {
        "① 只做多现货": "碰到但不改:tilt 格从 cap 底出发做权重差(Δw 的和为 0),等价于底仓上的多空对冲读数,不新开杠杆、不做空标的",
        "条件 = 盯不是单": "碰到 ⇒ 回放里的截面只是尺,不是下单;12-25 的动手权仍在 ⓪",
        "空单是票、要 ⓪ 签名": "没碰:Δw 之和为零,只改权重分配,不改总敞口方向",
        "不提前止盈": "没碰:没有出场 / 止盈规则",
    },
    "varies": {
        "资金费拥挤倾斜的量法": "S-975 口径(cap 底 + exp(0.5·z) 小倾斜 + BTC/ETH 钉住 + 周调仓 + run_nav 成本)对 "
                                 "S-977 口径(等权三分位顶 − 底 + 30 天窗 + 25 名);本卡把两套拆成三个开关逐格算",
        "随机本底": "固定置换 v2(每次抽样一个币标签置换、全程不变,保留信号的持续性);S-975 v1(逐日打乱)只作端点复现用",
    },
    "lookbacks": {
        "fund_7d": (7, "signal"), "fwd_7": (7, "outcome"), "fwd_30": (30, "outcome"),
    },
}

# ── 常量(写死在跑任何一次之前)──────────────────────────────────────────────────
REPLAY_START = pd.Timestamp("2023-01-01")          # 八格统一段起点(S-977 重建史起点)
REPLAY_END = pd.Timestamp("2026-11-08")            # 八格统一段终点(cis_standard_outcomes 最后一天)
S975_START = pd.Timestamp("2023-01-02")            # S-975 回放起点(周二)
S975_END = pd.Timestamp("2026-12-07")              # S-975 回放终点
N_NULL = 200                                        # 固定置换抽样次数(卡:≥ 200)
SEED = 484
MIN_NAMES = 9                                       # 与 selection_board.MIN_NAMES 同
K_TILT = 0.5                                        # 生产 S-640 的 K
PINNED = ("BTC", "ETH")

#: cap_a1_u 的名单(生产 core_cap.panel_universe 背后的那份)
CAP_UNIVERSE = ["BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "ADA", "AVAX", "LINK",
                "DOT", "LTC", "TRX", "ATOM", "NEAR", "APT", "ARB", "OP", "SUI",
                "UNI", "AAVE", "INJ", "FIL", "ETC", "BCH"]
#: S-977 的 25 名(cis_standard_outcomes 加密 reconstructed 的 distinct symbol;探查实测)
CIS25 = ["AAVE", "ADA", "APT", "ARB", "AVAX", "BNB", "BTC", "DOT", "ETH", "HYPE", "INJ", "LDO",
         "LINK", "NEAR", "ONDO", "OP", "PENDLE", "POL", "SKY", "SOL", "STRK", "SUI", "TIA", "UNI", "XRP"]

GRID = [(P, U, W) for P in (7, 30) for U in ("cap_a1_u", "cis25") for W in ("tilt", "tercile")]


def grid_name(P: int, U: str, W: str) -> str:
    return f"P{P}_{U}_{W}"


# ── 纯函数(自检用)─────────────────────────────────────────────────────────────
def section_days(P: int, start: pd.Timestamp, end: pd.Timestamp, px_days: set) -> list[pd.Timestamp]:
    """P=7:起点那天(若不在周一)+ 之后每个周一;P=30:每 30 天一个不重叠的截面(起点 2023-01-01)。只在有价的日子上取。"""
    if P == 7:
        d = start
        out = []
        while d <= end:
            if (d == start or d.weekday() == 0) and d in px_days:
                out.append(d)
            d += pd.Timedelta(days=1)
        return out
    out, d = [], start
    while d <= end:
        if d in px_days:
            out.append(d)
        d += pd.Timedelta(days=P)
    return out


def fwd_ret(closes: dict[str, dict[str, float]], syms: list[str], d: pd.Timestamp, h: int) -> dict[str, float]:
    """d → d+h 的收益(用 d+h 当天的收盘;缺 ⇒ 不在结果里)。"""
    out = {}
    for s in syms:
        a = closes.get(s, {}).get(d.date().isoformat())
        b = closes.get(s, {}).get((d + pd.Timedelta(days=h)).date().isoformat())
        if a and b and a > 0 and b > 0:
            out[s] = b / a - 1.0
    return out


# ── S-977 那把尺(抄 Seth 本地未入库的 src/data/evaluation/selection_board.py,12-08)────
# 那份文件还在 Seth 的工作目录里(未进 main),本分支 import 不到 ⇒ 这里复刻同一口径:
# 常数一致(MIN_NAMES=9、N_NULL=200、SEED=977),函数逐行同义。它进 main 后应改成 import。
def sb_outcomes_by_day(rows: list[dict]) -> dict[str, dict[str, float]]:
    """cis_standard_outcomes 行 → {d: {名字: a_ret − panel_fwd_30d}}。"""
    out: dict[str, dict[str, float]] = {}
    for r in rows:
        a, p = r.get("a_ret"), r.get("panel_fwd_30d")
        if a is None or p is None or not r.get("symbol") or not r.get("d"):
            continue
        out.setdefault(str(r["d"])[:10], {})[str(r["symbol"]).upper()] = float(a) - float(p)
    return out


def sb_day_spread(scores: dict[str, float], x: dict[str, float], min_names: int = MIN_NAMES) -> float | None:
    """连续分:按分排序的三分位,顶 − 底的 x 均值。名字不够 ⇒ None。"""
    names = sorted((n for n in scores if n in x), key=lambda n: (scores[n], n))
    if len(names) < min_names:
        return None
    k = len(names) // 3
    lo, hi = names[:k], names[-k:]
    return sum(x[n] for n in hi) / k - sum(x[n] for n in lo) / k


def sb_permuted(scores: dict[str, float], keys: dict[str, float]) -> dict[str, float]:
    """固定置换的一天:在场的名字按随机键重排,第 i 个名字拿到排序后第 i 个名字的分。同一组键用于所有天。"""
    present = sorted(scores)
    shuffled = sorted(present, key=lambda n: keys.get(n, 0.0))
    return {a: scores[b] for a, b in zip(present, shuffled)}


def sb_window_stats(days: list[tuple[str, dict[str, float], dict[str, float]]],
                    n_null: int = N_NULL, seed: int = 977) -> dict | None:
    """S-977 口径的窗口读数:均值(百分点)、正的占比、固定置换本底分位。"""
    obs = [(d, s) for d, sc, x in days if (s := sb_day_spread(sc, x)) is not None]
    if not obs:
        return None
    mean = sum(s for _, s in obs) / len(obs)
    used = {d for d, _ in obs}
    names = sorted({n for d, sc, _ in days if d in used for n in sc})
    rng = random.Random(seed)
    null: list[float] = []
    for _ in range(n_null):
        keys = {n: rng.random() for n in names}
        vals = [s for d, sc, x in days if d in used
                if (s := sb_day_spread(sb_permuted(sc, keys), x)) is not None]
        if vals:
            null.append(sum(vals) / len(vals))
    null.sort()
    pct = (sum(1 for v in null if v <= mean) / len(null)) if null else None
    q = (lambda p: null[min(len(null) - 1, int(p * len(null)))]) if null else (lambda p: None)
    return {"n_days": len(obs), "spread_mean": round(mean * 100, 4),
            "pos_share": round(sum(1 for _, s in obs if s > 0) / len(obs), 4),
            "null_pct": None if pct is None else round(pct, 4),
            "null_p50": None if not null else round(q(0.5) * 100, 4),
            "null_p95": None if not null else round(q(0.95) * 100, 4),
            "first_d": min(used), "last_d": max(used)}


def tercile_spread(scores: dict[str, float], x: dict[str, float], min_names: int = MIN_NAMES) -> float | None:
    """等权三分位顶 − 底(S-977 / selection_board 的连续分口径)。"""
    return sb_day_spread(scores, x, min_names)


def tilt_weights(base: dict[str, float], z: dict[str, float]) -> dict[str, float]:
    """生产 S-640 的权重:pinned_tilt(cap 底, z)(BTC/ETH 钉住)。"""
    from src.data.signals.cis_tilt import pinned_tilt
    return pinned_tilt(base, z, pinned=PINNED, k=K_TILT)


def fund_z(raw: dict[str, float], alts: list[str]) -> dict[str, float]:
    """生产 S-640 的 z:funding_z(7 日均资金费, 山寨) —— 取负的截面 z。"""
    from src.data.signals.cis_tilt import funding_z
    return funding_z(raw, alts)


def cap_base(mcap_row: dict[str, float], syms: list[str]) -> dict[str, float]:
    """① 底:capped_weights(市值(d−1), α=1, cap=1.0) —— 生产 core_cap 的同一函数。"""
    from src.data.signals.core_cap import capped_weights
    avail = {s: mcap_row.get(s) for s in syms if mcap_row.get(s) is not None and mcap_row.get(s) > 0}
    if not avail:
        return {}
    return capped_weights(avail, 1.0, cap=1.0)


def cell_series(P: int, U: str, W: str, closes: dict[str, dict[str, float]],
                mcap: pd.DataFrame, fm: dict[pd.Timestamp, dict[str, float]],
                days: list[pd.Timestamp]) -> list[tuple[pd.Timestamp, float]]:
    """一格:每个截面日一个超额(比例)。tilt = Δw · 前向收益;tercile = 顶 − 底的前向收益差。"""
    uni = CAP_UNIVERSE if U == "cap_a1_u" else CIS25
    out: list[tuple[pd.Timestamp, float]] = []
    for d in days:
        rets = fwd_ret(closes, uni, d, P)
        if len(rets) < MIN_NAMES:
            continue
        raw = fm.get(d, {})
        if W == "tilt":
            alts = [s for s in rets if s not in PINNED and s in raw]
            if len(alts) < 2:
                continue
            z = fund_z({s: raw[s] for s in alts}, alts)
            mrow = {s: float(mcap.at[d, s]) for s in rets if d in mcap.index and s in mcap.columns
                    and pd.notna(mcap.at[d, s])}
            base = cap_base(mrow, list(rets))
            if not base:
                continue
            tw = tilt_weights(base, z)
            dw = {s: float(tw.get(s, 0.0)) - float(base.get(s, 0.0)) for s in set(tw) | set(base)}
            ex = sum(dw[s] * rets[s] for s in dw if s in rets)
        else:
            scores = {s: -float(raw[s]) for s in rets if s in raw}
            if len(scores) < MIN_NAMES:
                continue
            sp = tercile_spread(scores, rets)
            if sp is None:
                continue
            ex = float(sp)
        out.append((d, float(ex)))
    return out


def permuted_cell(P: int, U: str, W: str, closes: dict[str, dict[str, float]], mcap: pd.DataFrame,
                  fm: dict[pd.Timestamp, dict[str, float]], days: list[pd.Timestamp],
                  keys: dict[str, float]) -> list[tuple[pd.Timestamp, float]]:
    """固定置换的一次抽样:同一组随机键用在所有截面日上(保留信号的持续性,只切断「信号 ↔ 自己的收益」)。"""
    uni = CAP_UNIVERSE if U == "cap_a1_u" else CIS25
    out: list[tuple[pd.Timestamp, float]] = []
    for d in days:
        rets = fwd_ret(closes, uni, d, P)
        if len(rets) < MIN_NAMES:
            continue
        raw = fm.get(d, {})
        if W == "tilt":
            alts = [s for s in rets if s not in PINNED and s in raw]
            if len(alts) < 2:
                continue
            praw = sb_permuted({s: float(raw[s]) for s in alts}, keys)
            z = fund_z(praw, alts)
            mrow = {s: float(mcap.at[d, s]) for s in rets if d in mcap.index and s in mcap.columns
                    and pd.notna(mcap.at[d, s])}
            base = cap_base(mrow, list(rets))
            if not base:
                continue
            tw = tilt_weights(base, z)
            dw = {s: float(tw.get(s, 0.0)) - float(base.get(s, 0.0)) for s in set(tw) | set(base)}
            ex = sum(dw[s] * rets[s] for s in dw if s in rets)
        else:
            present = {s: float(raw[s]) for s in rets if s in raw}
            if len(present) < MIN_NAMES:
                continue
            praw = sb_permuted(present, keys)
            scores = {s: -v for s, v in praw.items()}
            sp = tercile_spread(scores, rets)
            if sp is None:
                continue
            ex = float(sp)
        out.append((d, float(ex)))
    return out


def summarize(series: list[tuple[pd.Timestamp, float]], null_means: list[float]) -> dict:
    """一格的读数:超额均值(点)、正的期数占比、本底分位(apparatus.percentile_of)。"""
    from src.data.evaluation.apparatus import percentile_of
    if not series:
        return {"n_windows": 0}
    vals = [v for _, v in series]
    mean = sum(vals) / len(vals)
    null_mean = None
    pct = None
    if null_means:
        null_mean = sum(null_means) / len(null_means)
        pct = percentile_of(mean, null_means)
    return {
        "n_windows": len(vals),
        "excess_mean_pct": round(mean * 100, 4),
        "pos_share": round(sum(1 for v in vals if v > 0) / len(vals), 4),
        "null_mean_pct": None if null_mean is None else round(null_mean * 100, 4),
        "null_pct": None if pct is None else round(float(pct), 4),
        "sum_pct": round(sum(vals) * 100, 4),
        "first_d": series[0][0].date().isoformat(),
        "last_d": series[-1][0].date().isoformat(),
    }


# ── 读库 ───────────────────────────────────────────────────────────────────────
async def read_inputs() -> dict:
    from src.data.style.header import _read_all
    from src.data.signals.core_cap import _mcap_prev

    syms = sorted(set(CAP_UNIVERSE) | set(CIS25))
    sym_in = "in.(" + ",".join(syms) + ")"
    t0 = time.time()

    px_rows = await _read_all("ohlcv_daily_canonical", {
        "select": "symbol,trade_date,close", "symbol": sym_in, "trade_date": "gte.2022-11-01",
        "order": "trade_date.asc,symbol.asc"})
    closes: dict[str, dict[str, float]] = {}
    for r in px_rows:
        c = r.get("close")
        if c is not None and float(c) > 0:
            closes.setdefault(str(r["symbol"]).upper(), {})[str(r["trade_date"])[:10]] = float(c)
    print(f"[read] ohlcv_daily_canonical {len(px_rows)} 行 / {len(closes)} 名  ({time.time()-t0:.1f}s)", flush=True)

    t0 = time.time()
    fund_rows = await _read_all("v_funding_daily", {
        "select": "symbol,d,funding_rate,n", "symbol": sym_in, "d": "gte.2022-11-01",
        "order": "d.asc,symbol.asc"})
    print(f"[read] v_funding_daily {len(fund_rows)} 行  ({time.time()-t0:.1f}s)", flush=True)

    t0 = time.time()
    out_rows = await _read_all("cis_standard_outcomes", {
        "select": "symbol,d,grp,provenance,bench,a_ret,panel_fwd_30d", "grp": "eq.crypto",
        "provenance": "eq.reconstructed", "order": "d.asc,symbol.asc"})
    print(f"[read] cis_standard_outcomes(reconstructed,crypto) {len(out_rows)} 行  ({time.time()-t0:.1f}s)", flush=True)

    t0 = time.time()
    mc = await _mcap_prev(syms, "2022-12-01")
    print(f"[read] asset_mcap_daily → {mc.shape}  ({time.time()-t0:.1f}s)", flush=True)

    t0 = time.time()
    rb = await _read_all("cis_rebuild_daily", {"select": "d,regime", "d": "gte.2023-01-01",
                                               "order": "d.asc"})
    regime_pre = {}
    for r in rb:
        v = r.get("regime")
        if v:
            regime_pre.setdefault(str(r["d"])[:10], str(v).upper())
    rd = await _read_all("regime_daily", {"select": "d,regime_db", "d": "gte.2023-01-01", "order": "d.asc"})
    regime_post = {str(r["d"])[:10]: str(r["regime_db"]).upper() for r in rd if r.get("regime_db")}
    print(f"[read] regime 重建 {len(regime_pre)} 天 / regime_daily {len(regime_post)} 天  ({time.time()-t0:.1f}s)", flush=True)

    return {"closes": closes, "fund_rows": fund_rows, "out_rows": out_rows, "mcap": mc,
            "regime_pre": regime_pre, "regime_post": regime_post}


def regime_at(d: pd.Timestamp, pre: dict, post: dict) -> str | None:
    """2025-05 之前用 cis_rebuild_daily.regime,之后用 regime_daily.regime_db(卡上写死)。"""
    k = d.date().isoformat()
    if d < pd.Timestamp("2025-05-01"):
        return pre.get(k)
    return post.get(k) or pre.get(k)


# ── 端点 A:生产 random_tilt_null(S-975 口径)────────────────────────────────────
async def endpoint_a() -> dict:
    from src.data.market.panel_read import read_panel
    from src.data.signals.core_cap import CORE_SINCE, PRICE_SOURCE, panel_universe
    from src.data.signals.cis_tilt import FUND_LOOKBACK_DAYS, FUND_VIEW, fund_means, random_tilt_null

    out: dict = {"ok": False}
    try:
        panel = list(panel_universe())
        start = (S975_START - pd.Timedelta(days=3)).date().isoformat()
        p = await read_panel(panel, start=start, source=PRICE_SOURCE)
        idx = pd.to_datetime(p.days)
        px = pd.DataFrame(p.close, index=idx, columns=p.symbols, dtype=float)
        px = px.mask(pd.DataFrame(p.filled, index=idx, columns=p.symbols))
        print(f"[A] 面板 {px.shape} 源 {p.source} 禁入 {p.barred}", flush=True)

        from src.data.signals.core_cap import _mcap_prev
        mc = await _mcap_prev(panel, start)
        rebal = [d for d in px.index if S975_START <= d <= S975_END and (d == S975_START or d.weekday() == 0)]
        from src.data.style.header import _read_all
        lo = (rebal[0] - pd.Timedelta(days=FUND_LOOKBACK_DAYS)).date().isoformat()
        hi = rebal[-1].date().isoformat()
        alts = [s for s in panel if s not in ("BTC", "ETH")]
        frows = await _read_all(FUND_VIEW, {"select": "symbol,d,funding_rate,n", "symbol": "in.(" + ",".join(alts) + ")",
                                             "and": f"(d.gte.{lo},d.lt.{hi})", "order": "d.asc"})
        sig = await asyncio.to_thread(fund_means, frows, rebal)
        print(f"[A] 再平衡日 {len(rebal)} 个、信号日 {len(sig)} 个", flush=True)

        t0 = time.time()
        res = await asyncio.to_thread(random_tilt_null, px, mc, sig, start=S975_START, end=S975_END,
                                      mode="fund", n=200, seed=976)
        print(f"[A] random_tilt_null {time.time()-t0:.1f}s → {res}", flush=True)
        out = {"ok": True, "result": res, "n_rebal": len(rebal), "panel": list(px.columns),
               "source": p.source}
    except Exception as e:  # 读不到就报,不静默
        out = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        print(f"[A] 失败:{out['error']}", flush=True)
    return out


# ── 端点 B:S-977 补注 3 的量法(selection_board 口径)───────────────────────────
def endpoint_b(out_rows: list[dict], fm: dict[pd.Timestamp, dict[str, float]]) -> dict:
    ob = sb_outcomes_by_day(out_rows)
    days = sorted(d for d in ob if d >= REPLAY_START.date().isoformat() and d <= REPLAY_END.date().isoformat())
    sec = section_days(30, REPLAY_START, REPLAY_END, set(days))
    per_day = []
    for ds in sec:
        key = ds.date().isoformat()
        if key not in ob:
            continue
        sc = {s: -float(v) for s, v in (fm.get(ds) or {}).items() if s in ob[key]}
        if len(sc) < MIN_NAMES:
            continue
        sp = tercile_spread(sc, ob[key])
        if sp is None:
            continue
        per_day.append((key, sc, ob[key]))
    st = sb_window_stats(per_day, n_null=N_NULL, seed=977)
    st2 = sb_window_stats(per_day, n_null=0, seed=977)
    return {"n_sections": len(per_day), "stats_pct": st, "stats_no_null": st2,
            "first_d": per_day[0][0] if per_day else None, "last_d": per_day[-1][0] if per_day else None,
            "per_day": [(d, round(v * 100, 4)) for d, v in
                        [(d, tercile_spread(s, x)) for d, s, x in per_day]]}


# ── 主流程 ─────────────────────────────────────────────────────────────────────
async def run() -> dict:
    from src.data.signals.cis_tilt import fund_means
    t_all = time.time()
    inp = await read_inputs()
    closes, mcap = inp["closes"], inp["mcap"]

    # 信号:每个可能的截面日上的 7 日均资金费(生产函数)
    px_days = {pd.Timestamp(d) for s in closes for d in closes[s]}
    d7 = section_days(7, S975_START, REPLAY_END, px_days)
    d30 = section_days(30, REPLAY_START, REPLAY_END, px_days)
    all_days = sorted(set(d7) | set(d30))
    fm = await asyncio.to_thread(fund_means, inp["fund_rows"], all_days)
    print(f"[sig] 截面日 {len(all_days)} 个(7 天 {len(d7)} / 30 天 {len(d30)}),有资金费 {len(fm)}", flush=True)

    # 端点
    ep_a = await endpoint_a()
    ep_b = endpoint_b(inp["out_rows"], fm)

    # 八格
    grid: dict = {}
    for (P, U, W) in GRID:
        name = grid_name(P, U, W)
        days = d7 if P == 7 else d30
        t0 = time.time()
        ser = cell_series(P, U, W, closes, mcap, fm, days)
        rng = random.Random(SEED + P + (0 if U == "cap_a1_u" else 1000) + (0 if W == "tilt" else 10000))
        uni = CAP_UNIVERSE if U == "cap_a1_u" else CIS25
        null_means = []
        for _ in range(N_NULL):
            keys = {s: rng.random() for s in uni}
            ns = permuted_cell(P, U, W, closes, mcap, fm, days, keys)
            if ns:
                null_means.append(sum(v for _, v in ns) / len(ns))
        row = summarize(ser, null_means)
        row["seconds"] = round(time.time() - t0, 1)
        row["null_draws"] = len(null_means)
        # 分 regime
        byreg: dict = {}
        for d, v in ser:
            rg = regime_at(d, inp["regime_pre"], inp["regime_post"]) or "UNKNOWN"
            byreg.setdefault(rg, []).append(v)
        row["by_regime"] = {k: {"n": len(v), "mean_pct": round(sum(v) / len(v) * 100, 4),
                                "pos_share": round(sum(1 for x in v if x > 0) / len(v), 4)}
                            for k, v in sorted(byreg.items())}
        grid[name] = row
        print(f"[grid] {name}: {row}", flush=True)

    res = {"generated_at": datetime.now(timezone.utc).isoformat(),
           "constants": {"REPLAY_START": str(REPLAY_START.date()), "REPLAY_END": str(REPLAY_END.date()),
                         "S975_START": str(S975_START.date()), "S975_END": str(S975_END.date()),
                         "N_NULL": N_NULL, "SEED": SEED, "MIN_NAMES": MIN_NAMES, "K_TILT": K_TILT},
           "universe": {"cap_a1_u": CAP_UNIVERSE, "cis25": CIS25},
           "endpoint_a_s975": ep_a, "endpoint_b_s977": ep_b, "grid": grid,
           "elapsed_s": round(time.time() - t_all, 1)}
    return res


def selftest() -> dict:
    from src.data.evaluation.apparatus import percentile_of
    from src.data.signals.cis_tilt import funding_z, pinned_tilt
    from src.data.signals.core_cap import capped_weights
    ok = []

    # ① section_days
    alld = {pd.Timestamp("2023-01-01") + pd.Timedelta(days=i) for i in range(120)}
    d7 = section_days(7, pd.Timestamp("2023-01-02"), pd.Timestamp("2023-01-31"), alld)
    ok.append(("section_days 7 天 = 起点 + 周一", [x.date().isoformat() for x in d7] ==
               ["2023-01-02", "2023-01-09", "2023-01-16", "2023-01-23", "2023-01-30"]))
    d30 = section_days(30, pd.Timestamp("2023-01-01"), pd.Timestamp("2023-04-01"), alld)
    ok.append(("section_days 30 天间隔 30 天", [x.date().isoformat() for x in d30] ==
               ["2023-01-01", "2023-01-31", "2023-03-02", "2023-04-01"]))
    ok.append(("section_days 只在有价的日子上取", section_days(7, pd.Timestamp("2023-01-02"),
               pd.Timestamp("2023-01-31"), {pd.Timestamp("2023-01-09")}) == [pd.Timestamp("2023-01-09")]))

    # ② tercile_spread = 三分位顶 − 底(手算)
    sc = {f"s{i}": float(i) for i in range(12)}
    x = {f"s{i}": float(i) * 0.01 for i in range(12)}
    ok.append(("tercile_spread = 手算的顶 − 底",
               abs(tercile_spread(sc, x) - ((0.08 + 0.09 + 0.10 + 0.11) / 4 - (0.00 + 0.01 + 0.02 + 0.03) / 4)) < 1e-12))
    ok.append(("tercile_spread 名字不够 ⇒ None", tercile_spread({"a": 1.0}, {"a": 1.0}) is None))

    # ③ funding_z 与生产一致(负号 + 样本标准差)
    z = funding_z({"a": 0.01, "b": 0.02, "c": 0.03}, ["a", "b", "c"])
    ok.append(("funding_z 取负", z["c"] < 0 < z["a"]))
    ok.append(("funding_z 与 cis_z 同标准差(取负)", abs(z["a"] - 1.0) < 1e-9))

    # ④ pinned_tilt:钉住的保持原权重,其余按 exp(k·z) 重排,总和不变
    base = {"BTC": 0.4, "ETH": 0.3, "SOL": 0.2, "XRP": 0.1}
    tw = pinned_tilt(base, {"SOL": 1.0, "XRP": -1.0}, pinned=("BTC", "ETH"), k=0.5)
    ok.append(("pinned_tilt 钉住 BTC/ETH", abs(tw["BTC"] - 0.4) < 1e-12 and abs(tw["ETH"] - 0.3) < 1e-12))
    ok.append(("pinned_tilt 总和不变", abs(sum(tw.values()) - 1.0) < 1e-12))
    ok.append(("pinned_tilt 高 z 多配", tw["SOL"] > base["SOL"] and tw["XRP"] < base["XRP"]))

    # ⑤ cap_base = capped_weights
    ok.append(("cap_base 与 capped_weights 同值",
               cap_base({"A": 3.0, "B": 1.0}, ["A", "B"]) == capped_weights({"A": 3.0, "B": 1.0}, 1.0, cap=1.0)))

    # ⑥ cell_series:tercile 格 = 顶 − 底 的收益差(手算)
    closes = {s: {"2023-01-01": "100", "2023-01-31": str(100 + 10 * i)} for i, s in enumerate(CIS25)}
    closes = {s: {k: float(v) for k, v in d.items()} for s, d in closes.items()}
    fm = {pd.Timestamp("2023-01-01"): {s: 0.01 * (i + 1) for i, s in enumerate(CIS25)}}
    ser = cell_series(30, "cis25", "tercile", closes, pd.DataFrame(), fm, [pd.Timestamp("2023-01-01")])
    ok.append(("cell_series tercile 产出一格", len(ser) == 1))
    # ⑦ percentile_of 是中秩
    ok.append(("percentile_of 中秩", abs(percentile_of(1.0, [0.0, 1.0, 2.0]) - 0.5) < 1e-12))
    # ⑧ 置换:同一组键 ⇒ 置换后的分是原来那组分的一个重排(多重集合相同)
    p = sb_permuted({"a": 1.0, "b": 2.0, "c": 3.0}, {"a": 0.1, "b": 0.9, "c": 0.5})
    ok.append(("sb_permuted 保持多重集合", sorted(p.values()) == [1.0, 2.0, 3.0]))

    bad = [name for name, good in ok if not good]
    for name, good in ok:
        print(("  ✓ " if good else "  ✗ ") + name)
    print(f"selftest: {len(ok) - len(bad)}/{len(ok)} 通过")
    return {"passed": len(ok) - len(bad), "total": len(ok), "failed": bad}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--merge", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        r = selftest()
        sys.exit(0 if not r["failed"] else 1)
    if a.run:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        res = asyncio.run(run())
        p = OUT_DIR / "t484_run.json"
        p.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        print(f"[done] → {p}  ({res['elapsed_s']}s)", flush=True)
        return
    if a.merge:
        src = OUT_DIR / "t484_run.json"
        if not src.exists():
            print(f"缺 {src}", file=sys.stderr)
            sys.exit(2)
        res = json.loads(src.read_text(encoding="utf-8"))
        out = HERE / "T-484_fund_tilt_reconcile_results.json"
        out.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        print(f"[merge] → {out}")
        return
    ap.print_help()


if __name__ == "__main__":
    main()
