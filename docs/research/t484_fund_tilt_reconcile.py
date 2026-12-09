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
# 12-09 Seth 判语第 1/2 条:截面起点是一个偏移参数,不是写死的 01-01 ——
#   「−3.35」只是 30 个起点偏移里的一次抽签。P30 的 30 个偏移 = 起点 REPLAY_START + k 天(k=0..29);
#   P7 的 7 个偏移 = 7 个星期几。这把尺的读数 = 全偏移均值,不是一个偏移的读数。
N_OFFSET_P30 = 30
N_OFFSET_P7 = 7
#: 12-09 Seth 第 10 条:cis25 独有的 4 个名字在 canonical 里各有一段 coingecko 源,
#: 它的收盘与 asset_mcap_daily.price 差一天(晚一天戳)⇒ cis25 四格各加两行敏感性:
#: (i) 那 4 名的非 binance_hist 段改读 asset_mcap_daily.price(同日戳、单一来源,与 T-482 同口径),
#: (ii) 直接剔除那 4 名。lane 不改戳、不自己拼(数据层归 Seth)。
COINGECKO4 = ("HYPE", "ONDO", "PENDLE", "POL")

#: cap_a1_u 的名单(生产 core_cap.panel_universe 背后的那份)
CAP_UNIVERSE = ["BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "ADA", "AVAX", "LINK",
                "DOT", "LTC", "TRX", "ATOM", "NEAR", "APT", "ARB", "OP", "SUI",
                "UNI", "AAVE", "INJ", "FIL", "ETC", "BCH"]
#: S-977 的 25 名(cis_standard_outcomes 加密 reconstructed 的 distinct symbol;探查实测)
CIS25 = ["AAVE", "ADA", "APT", "ARB", "AVAX", "BNB", "BTC", "DOT", "ETH", "HYPE", "INJ", "LDO",
         "LINK", "NEAR", "ONDO", "OP", "PENDLE", "POL", "SKY", "SOL", "STRK", "SUI", "TIA", "UNI", "XRP"]

#: 剔除那 4 名之后的 cis25(敏感性 ②)
CIS25_DROP4 = [s for s in CIS25 if s not in COINGECKO4]

GRID = [(P, U, W) for P in (7, 30) for U in ("cap_a1_u", "cis25") for W in ("tilt", "tercile")]

#: 一格要跑的价格 / 宇宙变体(12-09 第 10 条:只有 cis25 四格有这两行敏感性)
#:   base      = 原样(canonical 收盘 / 25 名)
#:   mcap_price= 那 4 名的非 binance_hist 段改读 asset_mcap_daily.price
#:   drop4     = 剔除 HYPE/ONDO/PENDLE/POL(21 名),价格仍用 canonical
VARIANTS = ("base", "mcap_price", "drop4")


def grid_name(P: int, U: str, W: str) -> str:
    return f"P{P}_{U}_{W}"


# ── 纯函数(自检用)─────────────────────────────────────────────────────────────
def offset_sections(P: int, start: pd.Timestamp, end: pd.Timestamp, px_days: set, k: int) -> list[pd.Timestamp]:
    """第 k 个起点偏移上的截面日(12-09 改:起点是偏移参数,不是写死的 01-01)。

    P=30:起点 = start + k 天,之后每 30 天一个不重叠的截面;
    P=7 :起点 = start + k 天所在的星期几,取窗口内该星期几的每一个有价日(每 7 天一个)。
    只在有价的日子上取。"""
    if P == 30:
        out, d = [], start + pd.Timedelta(days=k)
        while d <= end:
            if d in px_days:
                out.append(d)
            d += pd.Timedelta(days=30)
        return out
    wd = (start + pd.Timedelta(days=k)).weekday()
    return sorted(d for d in px_days if start <= d <= end and d.weekday() == wd)


def section_days(P: int, start: pd.Timestamp, end: pd.Timestamp, px_days: set) -> list[pd.Timestamp]:
    """旧口径(只留作对照:第 0 个偏移)。P=7:起点那天 + 之后每个周一;P=30:每 30 天一个截面。"""
    if P == 7:
        return offset_sections(7, start, end, px_days, 0)
    return offset_sections(30, start, end, px_days, 0)


#: 前向收益缓存(12-09 加):30 个偏移 × 200 次置换会把同一段价格重算几千遍。
#: 换价格变体时必须 clear(键里没有价格来源)。
_FWD_CACHE: dict[tuple[str, str, int], float | None] = {}


def fwd_ret(closes: dict[str, dict[str, float]], syms: list[str], d: pd.Timestamp, h: int) -> dict[str, float]:
    """d → d+h 的收益(用 d+h 当天的收盘;缺 ⇒ 不在结果里)。"""
    out = {}
    for s in syms:
        k = (s, d.date().isoformat(), h)
        v = _FWD_CACHE.get(k, "MISS")
        if v == "MISS":
            a = closes.get(s, {}).get(k[1])
            b = closes.get(s, {}).get((d + pd.Timedelta(days=h)).date().isoformat())
            v = (b / a - 1.0) if (a and b and a > 0 and b > 0) else None
            _FWD_CACHE[k] = v
        if v is not None:
            out[s] = v
    return out


# ── S-977 那把尺 = 生产的 src/data/evaluation/selection_board.py(12-08 进 main)────
# 12-09 起不再复刻:selection_board 已进 main(e51be3f5),下面四个薄壳只做参数改名,
# 逻辑(MIN_NAMES=9 / N_NULL=200 / SEED=977 / 固定置换 / 三分位顶 − 底)全在生产里。
def sb_outcomes_by_day(rows: list[dict]) -> dict[str, dict[str, float]]:
    """cis_standard_outcomes 行 → {d: {名字: a_ret − panel_fwd_30d}}。"""
    from src.data.evaluation.selection_board import outcomes_by_day
    return outcomes_by_day(rows)


def sb_day_spread(scores: dict[str, float], x: dict[str, float], min_names: int = MIN_NAMES) -> float | None:
    """连续分:按分排序的三分位,顶 − 底的 x 均值。名字不够 ⇒ None。"""
    from src.data.evaluation.selection_board import day_spread
    return day_spread(scores, x, "continuous")


def sb_permuted(scores: dict[str, float], keys: dict[str, float]) -> dict[str, float]:
    """固定置换的一天:在场的名字按随机键重排,第 i 个名字拿到排序后第 i 个名字的分。同一组键用于所有天。"""
    from src.data.evaluation.selection_board import _permuted
    return _permuted(scores, keys)


def sb_window_stats(days: list[tuple[str, dict[str, float], dict[str, float]]],
                    n_null: int = N_NULL, seed: int = 977) -> dict | None:
    """S-977 口径的窗口读数:均值(百分点)、正的占比、固定置换本底分位。"""
    from src.data.evaluation.selection_board import window_stats
    return window_stats(days, "continuous", n_null=n_null, seed=seed)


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
                days: list[pd.Timestamp], uni: list[str] | None = None) -> list[tuple[pd.Timestamp, float]]:
    """一格:每个截面日一个超额(比例)。tilt = Δw · 前向收益;tercile = 顶 − 底的前向收益差。"""
    uni = uni if uni is not None else (CAP_UNIVERSE if U == "cap_a1_u" else CIS25)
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
                  keys: dict[str, float], uni: list[str] | None = None) -> list[tuple[pd.Timestamp, float]]:
    """固定置换的一次抽样:同一组随机键用在所有截面日上(保留信号的持续性,只切断「信号 ↔ 自己的收益」)。"""
    uni = uni if uni is not None else (CAP_UNIVERSE if U == "cap_a1_u" else CIS25)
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


def cell_offsets(P: int, U: str, W: str, closes: dict[str, dict[str, float]], mcap: pd.DataFrame,
                 fm: dict[pd.Timestamp, dict[str, float]], sec_by: list[list[pd.Timestamp]],
                 uni: list[str], rng: random.Random, regime: dict | None = None,
                 n_null: int = N_NULL) -> dict:
    """一格(全偏移口径,12-09 第 2 条)。

    每个起点偏移 k 给一个读数(该偏移上的超额均值 / 正的占比 / 窗数);
    **格子的统计量 = 全偏移均值**(Seth:「−3.35 是 30 个起点里的一次抽签,尺的读数是全偏移均值」)。
    置换本底分位对「全偏移均值」这个统计量算 —— 每次置换用同一组键,用在所有偏移上。
    """
    from src.data.evaluation.apparatus import percentile_of

    per_off, obs_means, pooled = [], [], []
    for k, days in enumerate(sec_by):
        ser = cell_series(P, U, W, closes, mcap, fm, days, uni)
        if not ser:
            per_off.append({"k": k, "n_windows": 0, "mean_pct": None, "pos_share": None})
            continue
        vals = [v for _, v in ser]
        m = sum(vals) / len(vals)
        obs_means.append(m)
        pooled.extend(ser)
        per_off.append({"k": k, "n_windows": len(vals), "mean_pct": round(m * 100, 4),
                        "pos_share": round(sum(1 for v in vals if v > 0) / len(vals), 4),
                        "first_d": ser[0][0].date().isoformat(), "last_d": ser[-1][0].date().isoformat()})

    if not obs_means:
        return {"n_offsets": 0, "n_windows": 0, "excess_mean_pct": None}

    mean_all = sum(obs_means) / len(obs_means)

    null_stats: list[float] = []
    for _ in range(n_null):
        keys = {s: rng.random() for s in uni}
        ms = []
        for days in sec_by:
            ns = permuted_cell(P, U, W, closes, mcap, fm, days, keys, uni)
            if ns:
                ms.append(sum(v for _, v in ns) / len(ns))
        if ms:
            null_stats.append(sum(ms) / len(ms))

    row = {
        "n_offsets": len(obs_means),
        "n_offsets_scanned": len(sec_by),
        "n_windows": len(pooled),
        "excess_mean_pct": round(mean_all * 100, 4),
        "offset_mean_min_pct": round(min(obs_means) * 100, 4),
        "offset_mean_max_pct": round(max(obs_means) * 100, 4),
        "n_offsets_negative": sum(1 for m in obs_means if m < 0),
        "pos_share_pooled": round(sum(1 for _, v in pooled if v > 0) / len(pooled), 4),
        "pos_share_by_offset_mean": round(
            sum(o["pos_share"] for o in per_off if o["pos_share"] is not None)
            / max(1, sum(1 for o in per_off if o["pos_share"] is not None)), 4),
        "null_mean_pct": None if not null_stats else round(sum(null_stats) / len(null_stats) * 100, 4),
        "null_pct": None if not null_stats else round(float(percentile_of(mean_all, null_stats)), 4),
        "null_draws": len(null_stats),
        "by_offset": per_off,
    }
    if regime is not None:
        # regime 档按**不同日期**统计,不按 pooled 窗口。各偏移取的日期互不相交
        # (P30 每个起点偏移占一个 mod 30 的余数类、P7 占一个星期几)⇒ pooled 的每个日期
        # 只出现一次(n_windows = n_distinct_days:1408 / 1407),不存在「同一日期最多计 30 次」。
        # 每个日期取一次(同一日期在各偏移上的格值相同 —— 偏移只决定取哪些日期)。
        by_day: dict[pd.Timestamp, float] = {}
        for d, v in pooled:
            by_day.setdefault(d, v)
        byreg: dict = {}
        for d, v in by_day.items():
            rg = regime_at(d, regime["pre"], regime["post"]) or "UNKNOWN"
            byreg.setdefault(rg, []).append(v)
        row["n_distinct_days"] = len(by_day)
        row["by_regime"] = {k: {"n": len(v), "mean_pct": round(sum(v) / len(v) * 100, 4),
                                "pos_share": round(sum(1 for x in v if x > 0) / len(v), 4)}
                            for k, v in sorted(byreg.items())}
    return row


# ── 读库 ───────────────────────────────────────────────────────────────────────
async def read_inputs() -> dict:
    from src.data.style.header import _read_all
    from src.data.signals.core_cap import _mcap_prev

    syms = sorted(set(CAP_UNIVERSE) | set(CIS25))
    sym_in = "in.(" + ",".join(syms) + ")"
    t0 = time.time()

    px_rows = await _read_all("ohlcv_daily_canonical", {
        "select": "symbol,trade_date,close,source", "symbol": sym_in, "trade_date": "gte.2022-11-01",
        "order": "trade_date.asc,symbol.asc"})
    closes: dict[str, dict[str, float]] = {}
    src_of: dict[str, dict[str, str]] = {}
    for r in px_rows:
        c = r.get("close")
        if c is not None and float(c) > 0:
            s = str(r["symbol"]).upper()
            d = str(r["trade_date"])[:10]
            closes.setdefault(s, {})[d] = float(c)
            src_of.setdefault(s, {})[d] = str(r.get("source") or "")
    print(f"[read] ohlcv_daily_canonical {len(px_rows)} 行 / {len(closes)} 名  ({time.time()-t0:.1f}s)", flush=True)

    # 12-09 第 10 条:那 4 名的非 binance_hist 段(晚一天戳)改读 asset_mcap_daily.price
    t0 = time.time()
    mp_rows = await _read_all("asset_mcap_daily", {
        "select": "symbol,d,price", "symbol": "in.(" + ",".join(COINGECKO4) + ")",
        "d": "gte.2022-11-01", "order": "d.asc,symbol.asc"})
    mcap_px: dict[str, dict[str, float]] = {}
    for r in mp_rows:
        p = r.get("price")
        if p is not None and float(p) > 0:
            mcap_px.setdefault(str(r["symbol"]).upper(), {})[str(r["d"])[:10]] = float(p)
    closes_mcap4: dict[str, dict[str, float]] = {s: dict(v) for s, v in closes.items()}
    n_rep = n_drop = 0
    for s in COINGECKO4:
        if s not in closes:
            continue
        newv = {}
        for d, px in closes[s].items():
            if src_of[s].get(d, "") == "binance_hist":
                newv[d] = px
                continue
            alt = mcap_px.get(s, {}).get(d)
            if alt is not None:
                newv[d] = alt
                n_rep += 1
            else:
                n_drop += 1
        closes_mcap4[s] = newv
    print(f"[read] asset_mcap_daily(4 名) {len(mp_rows)} 行;替换 {n_rep} 行、丢掉 {n_drop} 行"
          f"  ({time.time()-t0:.1f}s)", flush=True)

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
    # regime 只取 cis-standard-v1.3 那一版、BTC 那一行(不取过滤会拉到 31 万行 / 四个版本,
    # dict 留到的是最早那一版的 regime —— 读到的不是 v1.3 的口径)
    rb = await _read_all("cis_rebuild_daily", {"select": "d,regime,code_ref,symbol",
                                               "code_ref": "eq.cis-standard-v1.3", "symbol": "eq.BTC",
                                               "d": "gte.2023-01-01", "order": "d.asc"})
    regime_pre = {}
    for r in rb:
        v = norm_regime(r.get("regime"))
        if v:
            regime_pre.setdefault(str(r["d"])[:10], v)
    rd = await _read_all("regime_daily", {"select": "d,regime_db", "d": "gte.2023-01-01", "order": "d.asc"})
    regime_post = {}
    for r in rd:
        v = norm_regime(r.get("regime_db"))
        if v:
            regime_post[str(r["d"])[:10]] = v
    print(f"[read] regime 重建 {len(regime_pre)} 天 / regime_daily {len(regime_post)} 天  ({time.time()-t0:.1f}s)", flush=True)

    return {"closes": closes, "closes_mcap4": closes_mcap4, "fund_rows": fund_rows, "out_rows": out_rows,
            "mcap": mc, "regime_pre": regime_pre, "regime_post": regime_post}


def norm_regime(v) -> str | None:
    """regime 标签统一(12-09 第 3/7 条):'RISK-OFF' / 'Risk-Off' / 'Tightening' 一律 → RISK_OFF / TIGHTENING。"""
    if v is None:
        return None
    s = str(v).strip().upper().replace("-", "_").replace(" ", "_")
    return s or None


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
def endpoint_b_scan(out_rows: list[dict], fm: dict[pd.Timestamp, dict[str, float]],
                    sec_by30: list[list[pd.Timestamp]], n_null: int = N_NULL,
                    seed: int = 977) -> dict:
    """S-777 那把尺的 30 个起点偏移扫描(12-09 第 1 条:「-3.35 是一次抽签」,自己出数)。

    每 30 天一个截面,分 = -7 日均资金费(连续),x = a_ret - panel_fwd_30d,读数 = 三分位顶 - 底。
    偏移 k 的起点 = REPLAY_START + k 天;格子的统计量 = 全偏移均值;置换本底对全偏移均值算
    (每次置换同一组键用在所有偏移上)。
    """
    from src.data.evaluation.apparatus import percentile_of
    ob = sb_outcomes_by_day(out_rows)
    per_off, obs_means, data_by_off = [], [], []
    for k, days in enumerate(sec_by30):
        per_day = []
        for ds in days:
            key = ds.date().isoformat()
            if key not in ob:
                continue
            sc = {s: -float(v) for s, v in (fm.get(ds) or {}).items() if s in ob[key]}
            if len(sc) < MIN_NAMES:
                continue
            if tercile_spread(sc, ob[key]) is None:
                continue
            per_day.append((key, sc, ob[key]))
        vals = [v for v in (tercile_spread(s, x) for _, s, x in per_day) if v is not None]
        if not vals:
            per_off.append({"k": k, "n_windows": 0, "mean_pct": None, "pos_share": None})
            continue
        m = sum(vals) / len(vals)
        obs_means.append(m)
        data_by_off.append(per_day)
        per_off.append({"k": k, "n_windows": len(vals), "mean_pct": round(m * 100, 4),
                        "pos_share": round(sum(1 for v in vals if v > 0) / len(vals), 4),
                        "first_d": per_day[0][0], "last_d": per_day[-1][0]})

    mean_all = (sum(obs_means) / len(obs_means)) if obs_means else None

    names = sorted({n for per_day in data_by_off for _, sc, _ in per_day for n in sc})
    rng = random.Random(seed)
    null: list[float] = []
    for _ in range(n_null):
        keys = {n: rng.random() for n in names}
        ms = []
        for per_day in data_by_off:
            vals = [v for v in (tercile_spread(sb_permuted(sc, keys), x) for _, sc, x in per_day)
                    if v is not None]
            if vals:
                ms.append(sum(vals) / len(vals))
        if ms:
            null.append(sum(ms) / len(ms))

    pct = None if (not null or mean_all is None) else float(percentile_of(mean_all, null))
    k0 = sb_window_stats(data_by_off[0], n_null=0, seed=seed) if data_by_off else None
    k0_null = sb_window_stats(data_by_off[0], n_null=n_null, seed=seed) if data_by_off else None
    return {"n_offsets": len(obs_means), "n_offsets_scanned": len(sec_by30),
            "excess_mean_pct": None if mean_all is None else round(mean_all * 100, 4),
            "offset_mean_min_pct": None if not obs_means else round(min(obs_means) * 100, 4),
            "offset_mean_max_pct": None if not obs_means else round(max(obs_means) * 100, 4),
            "n_offsets_negative": sum(1 for m in obs_means if m < 0),
            "null_mean_pct": None if not null else round(sum(null) / len(null) * 100, 4),
            "null_pct": None if pct is None else round(pct, 4),
            "null_draws": len(null),
            "offset_k0_stats_no_null": k0, "offset_k0_stats_with_null": k0_null,
            "n_names": len(names), "names": names, "by_offset": per_off}
# ── 主流程 ─────────────────────────────────────────────────────────────────────
async def run() -> dict:
    from src.data.signals.cis_tilt import fund_means
    t_all = time.time()
    inp = await read_inputs()
    closes, closes_mcap4, mcap = inp["closes"], inp["closes_mcap4"], inp["mcap"]

    # 截面日:起点是一个偏移参数(12-09 第 1/2 条)—— P30 = 30 个起点偏移、P7 = 7 个星期几
    px_days = {pd.Timestamp(d) for s in closes for d in closes[s]}
    sec7 = [offset_sections(7, S975_START, REPLAY_END, px_days, k) for k in range(N_OFFSET_P7)]
    sec30 = [offset_sections(30, REPLAY_START, REPLAY_END, px_days, k) for k in range(N_OFFSET_P30)]
    all_days = sorted({d for g in (sec7, sec30) for g2 in g for d in g2})
    fm = await asyncio.to_thread(fund_means, inp["fund_rows"], all_days)
    print(f"[sig] 截面日(全偏移){len(all_days)} 个;7 天格 {sum(len(g) for g in sec7)} / "
          f"30 天格 {sum(len(g) for g in sec30)};有资金费 {len(fm)}", flush=True)

    # 端点
    ep_a = await endpoint_a()
    ep_b = endpoint_b_scan(inp["out_rows"], fm, sec30)
    print(f"[B] 端点 B 全偏移均值 {ep_b.get('excess_mean_pct')} 点;偏移 "
          f"{ep_b.get('offset_mean_min_pct')}~{ep_b.get('offset_mean_max_pct')};负偏移 "
          f"{ep_b.get('n_offsets_negative')}/{ep_b.get('n_offsets')};置换分位 {ep_b.get('null_pct')}", flush=True)

    # 八格 + cis25 四格的两行敏感性(12-09 第 10 条)
    grid: dict = {}
    price_id = None
    for (P, U, W) in GRID:
        sec_by = sec7 if P == 7 else sec30
        for variant in VARIANTS:
            if variant != "base" and U != "cis25":
                continue
            uni = CAP_UNIVERSE if U == "cap_a1_u" else CIS25
            px = closes
            if variant == "mcap_price":
                px = closes_mcap4
            elif variant == "drop4":
                uni = CIS25_DROP4
            pid = "mcap4" if px is closes_mcap4 else "main"
            if pid != price_id:
                _FWD_CACHE.clear()
                price_id = pid
            name = grid_name(P, U, W) if variant == "base" else f"{grid_name(P, U, W)}__{variant}"
            seed = (SEED + P + (0 if U == "cap_a1_u" else 1000) + (0 if W == "tilt" else 10000)
                    + (0 if variant == "base" else 50000))
            rng = random.Random(seed)
            t0 = time.time()
            row = cell_offsets(P, U, W, px, mcap, fm, sec_by, uni, rng,
                               regime={"pre": inp["regime_pre"], "post": inp["regime_post"]})
            row["variant"] = variant
            row["n_universe"] = len(uni)
            row["seconds"] = round(time.time() - t0, 1)
            grid[name] = row
            print(f"[grid] {name}: 全偏移均值 {row.get('excess_mean_pct')} 点 / 偏移 "
                  f"{row.get('offset_mean_min_pct')}~{row.get('offset_mean_max_pct')} / 负偏移 "
                  f"{row.get('n_offsets_negative')}/{row.get('n_offsets')} / 正的占比 "
                  f"{row.get('pos_share_pooled')} / 置换分位 {row.get('null_pct')} "
                  f"({row.get('seconds')}s)", flush=True)

    res = {"generated_at": datetime.now(timezone.utc).isoformat(),
           "constants": {"REPLAY_START": str(REPLAY_START.date()), "REPLAY_END": str(REPLAY_END.date()),
                         "S975_START": str(S975_START.date()), "S975_END": str(S975_END.date()),
                         "N_NULL": N_NULL, "SEED": SEED, "MIN_NAMES": MIN_NAMES, "K_TILT": K_TILT,
                         "N_OFFSET_P30": N_OFFSET_P30, "N_OFFSET_P7": N_OFFSET_P7,
                         "regime_labels_normalized": True},
           "universe": {"cap_a1_u": CAP_UNIVERSE, "cis25": CIS25, "cis25_drop4": CIS25_DROP4,
                        "coingecko4": list(COINGECKO4)},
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
    ok.append(("section_days 拿到的是 Timestamp 不是字符串(12-09 修的坑)",
               all(isinstance(x, pd.Timestamp) for x in section_days(
                   30, pd.Timestamp("2023-01-01"), pd.Timestamp("2023-04-01"),
                   {pd.Timestamp("2023-01-01"), pd.Timestamp("2023-01-31")}))))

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
    # ⑨ 生产的 selection_board 常数与本卡写死的一致(薄壳不改变口径)
    from src.data.evaluation import selection_board as sb
    ok.append(("生产 selection_board 常数一致",
               sb.MIN_NAMES == MIN_NAMES and sb.N_NULL == N_NULL and sb.SEED == 977))
    # ⑩ 生产的 window_stats(continuous)与手算均值一致
    days = [(f"2023-01-{i:02d}", {f"s{j}": float(j) for j in range(12)},
             {f"s{j}": 0.001 * j for j in range(12)}) for i in range(1, 6)]
    w = sb.window_stats(days, "continuous", n_null=0, seed=977)
    ok.append(("生产 window_stats = 手算均值",
               w is not None and abs(w["spread_mean"] - sb_day_spread(
                   {f"s{j}": float(j) for j in range(12)},
                   {f"s{j}": 0.001 * j for j in range(12)}) * 100) < 1e-6))

    # ⑪ 起点偏移(12-09 第 1/2 条):P30 第 k 个偏移 = 起点 + k 天、格内每 30 天一个截面
    px_all = {pd.Timestamp("2023-01-01") + pd.Timedelta(days=i) for i in range(0, 90)}
    o0 = offset_sections(30, pd.Timestamp("2023-01-01"), pd.Timestamp("2023-03-31"), px_all, 0)
    o1 = offset_sections(30, pd.Timestamp("2023-01-01"), pd.Timestamp("2023-03-31"), px_all, 1)
    o7 = offset_sections(30, pd.Timestamp("2023-01-01"), pd.Timestamp("2023-03-31"), px_all, 7)
    ok.append(("offset_sections P30 = 起点 + k 天、格内每 30 天",
               o0[0] == pd.Timestamp("2023-01-01") and o1[0] == pd.Timestamp("2023-01-02")
               and o7[0] == pd.Timestamp("2023-01-08")
               and all((o1[i + 1] - o1[i]).days == 30 for i in range(len(o1) - 1))))
    # ⑫ P7 的 7 个偏移 = 7 个星期几,并集 = 窗口内全部有价日
    s7 = [offset_sections(7, pd.Timestamp("2023-01-02"), pd.Timestamp("2023-03-31"), px_all, k)
          for k in range(7)]
    ok.append(("offset_sections P7 = 7 个星期几、并集覆盖全部有价日",
               len({d.weekday() for g in s7 for d in g}) == 7
               and set().union(*[set(g) for g in s7]) == {d for d in px_all
                                                          if pd.Timestamp("2023-01-02") <= d <= pd.Timestamp("2023-03-31")}))
    # ⑬ regime 标签统一(12-09 第 3/7 条)
    ok.append(("norm_regime 统一 RISK-OFF / RISK_OFF / risk off",
               norm_regime("RISK-OFF") == "RISK_OFF" and norm_regime("RISK_OFF") == "RISK_OFF"
               and norm_regime("risk off") == "RISK_OFF" and norm_regime("Tightening") == "TIGHTENING"
               and norm_regime(None) is None))
    # ⑭ 全偏移统计量 = 各偏移均值的均值;单偏移时 = 旧口径 summarize 的读数
    cl2 = {s: {"2023-01-01": 100.0, "2023-01-31": 100.0 + i, "2023-02-01": 100.0 + i,
                "2023-03-03": 100.0 + 2 * i} for i, s in enumerate(CIS25)}
    fm2 = {pd.Timestamp("2023-01-01"): {s: 0.01 * (i + 1) for i, s in enumerate(CIS25)},
           pd.Timestamp("2023-02-01"): {s: 0.01 * (i + 1) for i, s in enumerate(CIS25)}}
    d1 = [pd.Timestamp("2023-01-01")]
    d2 = [pd.Timestamp("2023-02-01")]
    c_off = cell_offsets(30, "cis25", "tercile", cl2, pd.DataFrame(), fm2, [d1, d2], CIS25,
                          random.Random(1), n_null=0)
    one = summarize(cell_series(30, "cis25", "tercile", cl2, pd.DataFrame(), fm2, d1), [])
    ok.append(("cell_offsets 全偏移均值 = 各偏移均值的均值",
               abs(c_off["excess_mean_pct"] - (one["excess_mean_pct"]
                                               + summarize(cell_series(30, "cis25", "tercile", cl2,
                                                                         pd.DataFrame(), fm2, d2),
                                                           [])["excess_mean_pct"]) / 2) < 1e-6))

    bad = [name for name, good in ok if not good]
    for name, good in ok:
        print(("  ✓ " if good else "  ✗ ") + name)
    print(f"selftest: {len(ok) - len(bad)}/{len(ok)} 通过")
    return {"passed": len(ok) - len(bad), "total": len(ok), "failed": bad}


def print_summary(res: dict) -> None:
    """把产物压成几行(不进上下文):每格一行 + 端点两行。"""
    a = res.get("endpoint_a_s975") or {}
    r = (a.get("result") or {})
    print(f"A(S-975) ok={a.get('ok')} pct_vs_random={r.get('pct_vs_random')} "
          f"actual_excess={r.get('actual_excess')} n_rebal={a.get('n_rebal')} err={a.get('error')}")
    b = res.get("endpoint_b_s977") or {}
    print(f"B(S-977) 全偏移均值={b.get('excess_mean_pct')} 偏移 {b.get('offset_mean_min_pct')}~"
          f"{b.get('offset_mean_max_pct')} 负偏移 {b.get('n_offsets_negative')}/{b.get('n_offsets')} "
          f"置换分位={b.get('null_pct')} k0={((b.get('offset_k0_stats_no_null') or {}).get('spread_mean'))} "
          f"k0null={((b.get('offset_k0_stats_with_null') or {}).get('null_pct'))}")
    for k, v in (res.get("grid") or {}).items():
        reg = " ".join(f"{rk}:{rv['mean_pct']}({rv['n']})" for rk, rv in (v.get("by_regime") or {}).items())
        print(f"{k}: 均值={v.get('excess_mean_pct')} 偏移={v.get('offset_mean_min_pct')}~"
              f"{v.get('offset_mean_max_pct')} 负={v.get('n_offsets_negative')}/{v.get('n_offsets')} "
              f"正占={v.get('pos_share_pooled')} 分位={v.get('null_pct')} 秒={v.get('seconds')} | {reg}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--summary", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        r = selftest()
        sys.exit(0 if not r["failed"] else 1)
    if a.run:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        res = asyncio.run(run())
        p = OUT_DIR / "t484_run.json"
        p.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        print(f"[done] -> {p}  ({res['elapsed_s']}s)", flush=True)
        return
    if a.merge:
        src = OUT_DIR / "t484_run.json"
        if not src.exists():
            print(f"缺 {src}", file=sys.stderr)
            sys.exit(2)
        res = json.loads(src.read_text(encoding="utf-8"))
        out = HERE / "T-484_fund_tilt_reconcile_results.json"
        out.write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        print(f"[merge] -> {out}")
        return
    if a.summary:
        src = OUT_DIR / "t484_run.json"
        if not src.exists():
            print(f"缺 {src}", file=sys.stderr)
            sys.exit(2)
        res = json.loads(src.read_text(encoding="utf-8"))
        print_summary(res)
        return
    ap.print_help()


if __name__ == "__main__":
    main()
