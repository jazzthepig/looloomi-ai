#!/usr/bin/env python3
"""T-477 —— ② 会不会「挑」:名册里另外三本 ② 书的随机倾斜本底(S-975 的扩展)。

Seth 12-08 派活。S-975 台账只覆盖 `cis_a1_u` 与 `fund_a1_u` 两本;本脚本照同一个思路,
给名册里另外三本 ② 书各写一个随机本底:

    ① tokenization_tilt(75% 面板等权 + 25% 7 币篮子等权,每月 1 日再平衡)
       随机 = 每个再平衡日从同一个可持有集合(面板 ∪ 篮子,当天有真实收盘的币)随机抽 7 个当篮子
    ② treatment_tilt(分利者 1.5× / 留利者 0.5× / 无协议收入 1.0×)
       随机 = 同一批币之间随机重排类别标签(各类个数不变)
    ③ beta_plus_60w / beta_plus_60m(14/28/56 日动量 + 60 日高点,周频 7 份 / 月频)
       随机 = 当天的动量分在当天的合格币之间打乱,其余不动

口径全部照 S-975:同一个力度、同一个底、同一个节奏与成本;只把当天的信号在币之间打乱。
读数 = 实测(账本 − 同日程基准臂)总收益差在随机分布里的分位 `pct_vs_random`,另报随机 p05/p50/p95。
判据:回放 `pct_vs_random ≥ 0.95` ⇒ 过了随机本底;前向只描述(样本太小,判不了)。

零分布 / 分位只用 `src/data/evaluation/apparatus.py`;每本账的权重与记账都用生产代码
(`src/data/signals/*` + `src/data/accounting/nav_kernel.run_nav`),不另写一遍:
tokenization / treatment 的目标权重走生产的 `targets()`(只把篮子 / 类别标签换掉),
β+ 的信号走生产的 `combo_signal_60`、权重走生产的 `tilt_targets`、记账走生产的 `_simulate`。

用法:
    python3 docs/research/t477_selection_null.py --probe        # 只探数据可得性
    python3 docs/research/t477_selection_null.py --selftest     # 合成数据:真信号 ≥ 0.95、噪声不会
    python3 docs/research/t477_selection_null.py --run          # 全量:回放 200 + 前向 500
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

HOUSE_RULES = {
    "layer": "pod:名册里三本 ② 账(代币化倾斜 / 小股东待遇倾斜 / β+ 60 日倾斜)的随机倾斜本底 —— "
             "都在名册里,不是 ⓪ 的判断;本脚本只加一把尺,不建新仓",
    "ruler": "cycle_report 成绩单(对 ① 的 ln 超额、回本时间)—— 判据沿用 S-975:回放 pct_vs_random ≥ 0.95",
    "uses": ["CYCLE"],
    "rulings": {
        "① 只做多现货": "碰到但不改:三本账的权重都是正权重(等权 / 乘数 / clip(lower=0) 后归一),"
                        "本底只把当天的信号在币之间打乱,不改多空方向",
        "条件 = 盯不是单": "碰到 ⇒ 回放里信号 = 建仓(只为与生产同尺比);前向换规则要 Jazz 点头,⓪ 仍是动手的那一层",
        "空单是票、要 ⓪ 签名": "没碰:三本账都只做多,没有空头",
        "不提前止盈": "没碰:三本账都没有出场 / 止盈规则(只调权重)",
    },
    "varies": {
        "tokenization 篮子的随机本底": "S-975:同一个力度、同一个底、同一个节奏与成本,只把当天的信号在币之间打乱;"
                                       "篮子换成同集合随机抽的 7 个",
        "treatment 类别标签的随机本底": "S-975:同上;1.5× / 0.5× / 1.0× 标签在同一批币之间随机重排,各类个数不变",
        "β+ 动量分的随机本底": "S-975:同上;当天的动量分在当天的合格币之间打乱,回看 / 分批 / k / 成本不动",
    },
    "lookbacks": {
        "mom14": (14, "tilt"), "mom28": (28, "tilt"), "mom56": (56, "tilt"), "hh60": (60, "tilt"),
        "eligible_180d": (180, "data_gate"), "treat_d_minus_1": (1, "tilt"),
    },
}

# ── 常量 ────────────────────────────────────────────────────────────────────
SRC_CG = "coingecko_pro_ohlc"
SRC_BIN = "binance_hist"
OUT_JSON = HERE / "T-477_selection_null_results.json"

#: 回放 / 前向的抽样次数与种子(S-975 的规矩:次数写死、种子写死)
N_REPLAY, N_FORWARD = 200, 500
SEED_TOKENIZATION, SEED_TREATMENT, SEED_BETA = 4771, 4772, 4773
SEED_TOKENIZATION_FWD, SEED_TREATMENT_FWD, SEED_BETA_FWD = 4781, 4782, 4783

#: 窗口(写于跑任何一次抽样之前 —— 与卡 notes 里同一份;数据可得性决定的起点见那份审计)
TOK_REPLAY_START = "2025-09-01"          # 面板 ∪ 篮子 28 币全部有真实收盘之后的第一个每月 1 日
TRT_START = "2026-11-04"                # 生产 INCEPTION(treatment 的信号只有 35 天 ⇒ 没有更长的回放)
BETA_REPLAY_START = "2021-01-01"         # 与 S-959 的 β+ 回放同起点
BETA_N_BASKET = 7


def _env_present() -> dict[str, bool]:
    return {k: bool(os.environ.get(k)) for k in ("SUPABASE_URL", "SUPABASE_KEY")}


def _die_if_no_env() -> None:
    p = _env_present()
    if not all(p.values()):
        raise SystemExit(f"凭证不在进程环境里(只有存在性:{p})—— 读不到 ≠ 读到空,退出。")


async def _read_all(table: str, params: dict) -> list[dict]:
    from src.data.style.header import _read_all
    return await _read_all(table, params)


# ── 记账(生产内核)───────────────────────────────────────────────────────────
def _nav_total(px: pd.DataFrame, orders: dict, days: list, cost_bps: float,
               min_quoted: float, label: str = "t477") -> float:
    """总收益 = 期末 NAV − 1。记账走生产内核 `run_nav`。"""
    from src.data.accounting.nav_kernel import run_nav
    book = run_nav(px, orders, cost_bps=cost_bps, min_quoted_weight=min_quoted, label=label,
                   renormalize_to_quoted=False, days=days)
    return float(book[-1]["nav"] - 1.0) if book else 0.0


def _pct_and_null(actual: Optional[float], draws: np.ndarray) -> dict:
    """分位用 apparatus.percentile_of(中秩);随机 p05/p50/p95 一并报。"""
    from src.data.evaluation.apparatus import percentile_of
    finite = np.asarray(draws, dtype=float)
    finite = finite[np.isfinite(finite)]
    return {
        "pct_vs_random": (round(float(percentile_of(actual, finite)), 4) if actual is not None and finite.size else None),
        "random_p05": round(float(np.percentile(finite, 5)), 6) if finite.size else None,
        "random_p50": round(float(np.percentile(finite, 50)), 6) if finite.size else None,
        "random_p95": round(float(np.percentile(finite, 95)), 6) if finite.size else None,
        "random_mean": round(float(finite.mean()), 6) if finite.size else None,
        "actual_excess": (round(float(actual), 6) if actual is not None else None),
        "n_draws": int(finite.size),
    }


# ── ① tokenization_tilt ────────────────────────────────────────────────────
def _tok_days(px: pd.DataFrame, start: pd.Timestamp, end: Optional[pd.Timestamp]) -> list:
    return [d for d in px.index if start <= d and (end is None or d <= end)]


def _tok_avail(px: pd.DataFrame, d: pd.Timestamp) -> set:
    row = px.loc[d]
    return {s for s in px.columns if pd.notna(row[s])}


def _tok_orders(px: pd.DataFrame, panel: tuple, days: list, basket_by_day: dict) -> dict:
    """再平衡日(起点当天 + 每月 1 日)的目标权重。**权重公式用生产的 `TT.targets`**,只把篮子换掉
    (TT.BASKET 是模块级常量,换完立刻还原)。"""
    from src.data.signals import tokenization_tilt as TT
    old = TT.BASKET
    orders: dict = {}
    try:
        for i, d in enumerate(days):
            if not (i == 0 or d.day == 1):
                continue
            TT.BASKET = tuple(basket_by_day[d])
            avail = _tok_avail(px, d)
            orders[d] = TT.targets("tokenization_tilt_25", avail, panel)
    finally:
        TT.BASKET = old
    return orders


def _tok_benchmark(px: pd.DataFrame, panel: tuple, days: list) -> dict:
    """基准臂 = panel_hold(面板等权,只在当天有真实收盘的币上分配)—— 生产的 `TT.targets`。"""
    from src.data.signals import tokenization_tilt as TT
    orders: dict = {}
    for i, d in enumerate(days):
        if not (i == 0 or d.day == 1):
            continue
        avail = _tok_avail(px, d)
        orders[d] = TT.targets("panel_hold", avail, panel)
    return orders


def _tok_null_orders(rng: np.random.Generator, px: pd.DataFrame, panel: tuple, days: list,
                     n_basket: int = BETA_N_BASKET, extra_pool: Optional[set] = None) -> dict:
    """随机本底:每个再平衡日从当天有真实收盘的「面板 ∪ 篮子」里无放回抽 n_basket 个当篮子。
    `extra_pool` 给了就用它代替生产的篮子集合(自检的合成篮子)。"""
    from src.data.signals import tokenization_tilt as TT
    pool_all = (set(extra_pool) if extra_pool is not None else set(TT.BASKET)) | set(panel)
    basket_by_day: dict = {}
    for i, d in enumerate(days):
        if not (i == 0 or d.day == 1):
            continue
        avail = _tok_avail(px, d)
        pool = sorted(s for s in pool_all if s in avail)
        k = min(n_basket, len(pool))
        basket_by_day[d] = [str(x) for x in rng.choice(np.array(pool, dtype=object), size=k, replace=False)]
    return _tok_orders(px, panel, days, basket_by_day)


# ── ② treatment_tilt ───────────────────────────────────────────────────────
def _trt_days(px: pd.DataFrame, start: pd.Timestamp, end: Optional[pd.Timestamp]) -> list:
    return [d for d in px.index if start <= d and (end is None or d <= end)]


def _trt_avail(px: pd.DataFrame, d: pd.Timestamp) -> set:
    row = px.loc[d]
    return {s for s in px.columns if pd.notna(row[s])}


def _permute_classes(cls: dict, names: list, rng: np.random.Generator) -> dict:
    """在**账面那批币**之间重排类别标签,标签的多重集不变(各类个数不变 ⇒ 力度不变)。"""
    labels = [cls.get(s, "none") for s in names]
    perm = list(rng.permutation(labels))
    out = dict(cls)
    for s, lab in zip(names, perm):
        out[s] = lab
    return out


def _trt_orders(px: pd.DataFrame, panel: tuple, days: list, classes_by_day: dict,
                rng: Optional[np.random.Generator] = None) -> dict:
    """再平衡日(起点当天 + 每周一)的类别标签(取再平衡**前一天**的分类)与目标权重。
    权重走生产的 `TRT.targets`;rng 给了 ⇒ 类别标签在账面那批币之间重排。"""
    from src.data.signals import treatment_tilt as TRT
    orders: dict = {}
    for i, d in enumerate(days):
        if not TRT.is_rebalance_day(d, i):
            continue
        avail = _trt_avail(px, d)
        prev = (d - pd.Timedelta(days=1)).date().isoformat()
        cls = dict(classes_by_day.get(prev) or {})
        if rng is not None:
            names = [s for s in panel if s in avail]
            cls = _permute_classes(cls, names, rng)
        orders[d] = TRT.targets("treatment_tilt", avail, panel, cls)
    return orders


def _trt_benchmark(px: pd.DataFrame, panel: tuple, days: list, classes_by_day: Optional[dict] = None) -> dict:
    """基准臂 = panel_hold(面板等权)。生产的 `TRT.targets` 要 classes 参数;panel_hold 臂不用它,
    仍按生产的写法把当天(前一天)的类别传进去,免得两臂走的不是同一个函数。"""
    from src.data.signals import treatment_tilt as TRT
    orders: dict = {}
    for i, d in enumerate(days):
        if not TRT.is_rebalance_day(d, i):
            continue
        avail = _trt_avail(px, d)
        prev = (d - pd.Timedelta(days=1)).date().isoformat()
        cls = dict((classes_by_day or {}).get(prev) or {})
        orders[d] = TRT.targets("panel_hold", avail, panel, cls)
    return orders


# ── ③ beta_plus_60w / 60m ──────────────────────────────────────────────────
def _beta_prepare(px: pd.DataFrame, panel: tuple) -> tuple:
    """日历化 + 历史计数 + 60 日信号 —— 全部走生产的做法(`combo_signal_60`)。"""
    from src.data.signals import beta_plus_momentum as BPM
    px = px.sort_index()[[s for s in panel if s in px.columns]]
    px = px.reindex(pd.date_range(px.index.min(), px.index.max(), freq="D"))
    hist = px.notna().cumsum()
    sig = BPM.combo_signal_60(px.ffill())
    return px, hist, sig


def _beta_days(px: pd.DataFrame, start: pd.Timestamp, end: Optional[pd.Timestamp]) -> list:
    return [d for d in px.index if start <= d and (end is None or d <= end)]


def _beta_arm_total(px: pd.DataFrame, hist: pd.DataFrame, sig: pd.DataFrame, days: list,
                     sched: str, arm: str, tilted: bool) -> float:
    """一条臂的总收益。7 份分批各算一条 NAV,组合 NAV = 各份 NAV 的均值(生产 `compute_path` 的算法)。"""
    from src.data.signals import beta_plus_momentum as BPM
    books = [BPM._simulate(px, days, hist, sig, tilted, is_sig, arm) for is_sig in BPM._signal_days(sched)]
    final = float(np.mean([bk[-1]["nav"] for bk in books]))
    return final - 1.0


def _beta_shuffled_sig(rng: np.random.Generator, px: pd.DataFrame, hist: pd.DataFrame, sig: pd.DataFrame,
                        days: list, is_sig: Callable) -> pd.DataFrame:
    """把某一份分批的信号日当天的动量分,在当天合格币之间打乱(NaN 位置保持 NaN,合格集不变)。"""
    from src.data.signals import beta_plus_momentum as BPM
    out = sig.copy()
    for i, d in enumerate(days):
        if not (i == 0 or is_sig(d)):
            continue
        row = px.loc[d]
        elig = [s for s in px.columns if hist.at[d, s] >= BPM.MIN_HIST and pd.notna(row[s])]
        vals = [sig.at[d, s] for s in elig]
        pos = [k for k, v in enumerate(vals) if v == v]
        shuffled = list(rng.permutation([vals[k] for k in pos]))
        new = list(vals)
        for k, v in zip(pos, shuffled):
            new[k] = v
        for s, v in zip(elig, new):
            out.at[d, s] = v
    return out


def _beta_null_total(rng: np.random.Generator, px: pd.DataFrame, hist: pd.DataFrame, sig: pd.DataFrame,
                      days: list, sched: str, arm: str, tilted: bool) -> float:
    """随机本底:每份分批各自把信号日的动量分在合格币之间打乱,其余(合格集 / k / 成本 / 节奏)不动。"""
    from src.data.signals import beta_plus_momentum as BPM
    finals = []
    for is_sig in BPM._signal_days(sched):
        sig_j = _beta_shuffled_sig(rng, px, hist, sig, days, is_sig)
        book = BPM._simulate(px, days, hist, sig_j, tilted, is_sig, arm)
        finals.append(float(book[-1]["nav"]))
    return float(np.mean(finals)) - 1.0


# ── 探针(上一轮已跑过;保留可复跑)────────────────────────────────────────────
async def _symbol_range(symbol: str, source: str) -> dict:
    rows = await _read_all("ohlcv_daily", {
        "select": "symbol,trade_date,close", "symbol": f"eq.{symbol}", "source": f"eq.{source}",
        "order": "trade_date.asc"})
    close = [r for r in rows if r.get("close") is not None]
    return {"rows": len(rows), "with_close": len(close),
            "first": (rows[0]["trade_date"] if rows else None),
            "last": (rows[-1]["trade_date"] if rows else None)}


async def _arm_range(table: str) -> dict:
    rows = await _read_all(table, {"select": "d,arm", "order": "d.asc"})
    out: dict[str, list[str]] = {}
    for r in rows:
        out.setdefault(r["arm"], []).append(str(r["d"])[:10])
    return {a: {"n": len(v), "first": v[0], "last": v[-1]} for a, v in sorted(out.items())}


async def probe() -> dict:
    _die_if_no_env()
    from src.data.signals import beta_plus_momentum as BPM
    from src.data.signals import tokenization_tilt as TT
    from src.data.signals import treatment_tilt as TRT

    tok_panel = list(TT.panel_universe())
    tok_syms = sorted(set(tok_panel) | set(TT.BASKET))
    trt_panel = list(TRT.panel_universe())
    bp_panel = list(BPM.panel_universe())

    rep: dict[str, Any] = {"env": _env_present(), "panels": {
        "tokenization_panel": len(tok_panel), "basket": list(TT.BASKET),
        "treatment_panel": len(trt_panel), "beta_panel": len(bp_panel)}}

    rep["tables"] = {}
    for t in ("tokenization_tilt_daily", "treatment_tilt_daily", "beta_plus_daily", "core_cap_daily"):
        try:
            rep["tables"][t] = await _arm_range(t)
        except Exception as e:                                     # noqa: BLE001
            rep["tables"][t] = {"error": f"{type(e).__name__}: {str(e)[:120]}"}

    rep["treatment_daily"] = {}
    try:
        rows = await _read_all("treatment_daily", {
            "select": "symbol,d,revenue_30d,holders_share", "order": "d.asc,symbol.asc"})
        by_d: dict[str, list] = {}
        for r in rows:
            by_d.setdefault(str(r["d"])[:10], []).append(r)
        ds = sorted(by_d)
        def _cnt(d: str) -> dict:
            c = {"pays": 0, "keeps": 0, "none": 0}
            for r in by_d.get(d, []):
                c[TRT.classify(r)] += 1
            return c
        rep["treatment_daily"] = {"rows": len(rows), "n_days": len(ds), "first": ds[0] if ds else None,
                                  "last": ds[-1] if ds else None,
                                  "counts_first": _cnt(ds[0]) if ds else None,
                                  "counts_last": _cnt(ds[-1]) if ds else None}
    except Exception as e:                                         # noqa: BLE001
        rep["treatment_daily"] = {"error": f"{type(e).__name__}: {str(e)[:160]}"}

    rep["prices"] = {}
    for sym in tok_syms:
        try:
            rep["prices"][f"cg::{sym}"] = await _symbol_range(sym, SRC_CG)
        except Exception as e:                                     # noqa: BLE001
            rep["prices"][f"cg::{sym}"] = {"error": f"{type(e).__name__}: {str(e)[:100]}"}
    for sym in sorted(set(trt_panel) - set(tok_syms)):
        try:
            rep["prices"][f"cg::{sym}"] = await _symbol_range(sym, SRC_CG)
        except Exception as e:                                     # noqa: BLE001
            rep["prices"][f"cg::{sym}"] = {"error": f"{type(e).__name__}: {str(e)[:100]}"}
    for sym in bp_panel:
        try:
            rep["prices"][f"bin::{sym}"] = await _symbol_range(sym, SRC_BIN)
        except Exception as e:                                     # noqa: BLE001
            rep["prices"][f"bin::{sym}"] = {"error": f"{type(e).__name__}: {str(e)[:100]}"}

    print(json.dumps(rep, ensure_ascii=False, indent=1))
    return rep


# ── 读价(只走仓库的取数路径)────────────────────────────────────────────────
async def _load_px(symbols: list, start: str, source: str) -> tuple:
    """→ (px, barred, source)。px 的 NaN = 那天没有真实收盘(前推价已被抹掉)。"""
    from src.data.market.panel_read import read_panel
    try:
        p = await read_panel(symbols, start=start, source=source, enforce_tradeable=True)
    except Exception as e:                                         # noqa: BLE001
        print(f"[t477] enforce_tradeable 读不到({type(e).__name__}: {str(e)[:120]})—— 退回不过滤,自己剔 RESEARCH_ONLY")
        from src.data.signals.tokenization_tilt import RESEARCH_ONLY
        syms = [s for s in symbols if s not in RESEARCH_ONLY]
        p = await read_panel(syms, start=start, source=source, enforce_tradeable=False)
    idx = pd.to_datetime(p.days)
    px = pd.DataFrame(p.close, index=idx, columns=p.symbols, dtype=float)
    px = px.mask(pd.DataFrame(p.filled, index=idx, columns=p.symbols))
    return px, list(p.barred), str(getattr(p, "source", source))


# ── 自检(合成数据)──────────────────────────────────────────────────────────
#: 自检的抽样次数与噪声侧种子数(自检只证明「机制能把真信号与噪声分开」,不产生任何读数)
SELFTEST_N = 120
SELFTEST_NOISE_SEEDS = 9
SELFTEST_N_COINS = 40
SELFTEST_DRIFT = 0.01


def _synth(n_days: int = 300, n_coins: int = SELFTEST_N_COINS, drift: float = 0.0,
           drift_coins: tuple = (), seed: int = 99001) -> pd.DataFrame:
    """合成面板:`drift_coins` 里的币每天多漂 `drift`(信号真的挑得到);空 ⇒ 纯噪声。"""
    rng = np.random.default_rng(seed)
    days = pd.date_range("2024-01-01", periods=n_days, freq="D")
    cols = {}
    for j in range(n_coins):
        shock = rng.normal(0.0, 0.02, n_days)
        if j in drift_coins:
            shock = shock + drift
        p = 100.0 * np.exp(np.cumsum(shock))
        cols[f"C{j:02d}"] = p
    px = pd.DataFrame(cols, index=days)
    return px


def _mech_tokenization(px: pd.DataFrame, panel: tuple, basket: tuple, n: int, seed: int) -> dict:
    """① tokenization:篮子 = 那几个漂移的币;随机篮子从同一个池子抽。"""
    from src.data.evaluation.apparatus import null_distribution
    days = list(px.index)
    bench_t = _nav_total(px, _tok_benchmark(px, panel, days), days, 10.0, 0.90, "panel_hold")
    bbd = {d: list(basket) for i, d in enumerate(days) if i == 0 or d.day == 1}
    act_t = _nav_total(px, _tok_orders(px, panel, days, bbd), days, 10.0, 0.90, "tokenization_tilt")

    def _draw(rng):
        o = _tok_null_orders(rng, px, panel, days, extra_pool=set(basket))
        return _nav_total(px, o, days, 10.0, 0.90, "null") - bench_t
    draws = null_distribution(_draw, n, seed, actual=act_t - bench_t)
    return _pct_and_null(act_t - bench_t, draws)


def _mech_treatment(px: pd.DataFrame, panel: tuple, pays_coin: str, keeps: tuple, n: int, seed: int) -> dict:
    """② treatment:类别标签(1.5× / 0.5× / 1.0×)在同一批币之间重排(各类个数不变)。"""
    from src.data.evaluation.apparatus import null_distribution
    days = list(px.index)
    cls = {d.date().isoformat(): {s: ("pays" if s == pays_coin else ("keeps" if s in keeps else "none"))
                                 for s in panel} for d in days}
    bench_t = _nav_total(px, _trt_benchmark(px, panel, days, cls), days, 10.0, 0.90, "panel_hold")
    act_t = _nav_total(px, _trt_orders(px, panel, days, cls), days, 10.0, 0.90, "treatment_tilt")

    def _draw(rng):
        o = _trt_orders(px, panel, days, cls, rng=rng)
        return _nav_total(px, o, days, 10.0, 0.90, "null") - bench_t
    draws = null_distribution(_draw, n, seed, actual=act_t - bench_t)
    return _pct_and_null(act_t - bench_t, draws)


def _mech_beta(px: pd.DataFrame, panel: tuple, n: int, seed: int) -> dict:
    """③ beta:动量分在合格币之间打乱,其余(合格集 / k / 成本 / 节奏)不动。"""
    from src.data.evaluation.apparatus import null_distribution
    from src.data.signals import beta_plus_momentum as BPM
    px2, hist2, sig2 = _beta_prepare(px, panel)
    d2 = list(px2.index[BPM.MIN_HIST:])              # 合格币要 ≥180 天历史
    bench3 = _beta_arm_total(px2, hist2, sig2, d2, "W7", "panel_hold_60_w", False)
    act3 = _beta_arm_total(px2, hist2, sig2, d2, "W7", "momentum_60d_w", True)

    def _draw(rng):
        return _beta_null_total(rng, px2, hist2, sig2, d2, "W7", "momentum_60d_w", True) - bench3
    draws = null_distribution(_draw, n, seed, actual=act3 - bench3)
    return _pct_and_null(act3 - bench3, draws)


def selftest() -> dict:
    """合成数据上证明两件事:① 有真信号 ⇒ pct_vs_random ≥ 0.95;② 纯噪声 ⇒ 到不了 0.95。

    噪声侧的判据用**聚合**,不是「每个种子都 < 0.95」:纯噪声下分位服从均匀分布,
    单个种子天然有 5% 的概率 ≥ 0.95(那是上尾,不是信号);9 个种子全 < 0.95 的失败率 ~30%。
    聚合判据:27 个种子(3 机制 × 9)的中位数落在 [0.30,0.70]、均值落在 [0.35,0.65],
    且每个机制里 ≥ 0.95 的种子 ≤ 2 个(9 个种子的纯噪声期望是 0.45 个)。
    """
    out: dict[str, Any] = {"cases": {}, "n_draws": SELFTEST_N,
                           "n_noise_seeds": SELFTEST_NOISE_SEEDS,
                           "noise_criterion": "pooled median∈[0.30,0.70] & mean∈[0.35,0.65] & per-mech n(≥0.95)≤2"}
    names = [f"C{j:02d}" for j in range(SELFTEST_N_COINS)]

    def _panels(mech: str, drift: float, seed: int):
        """→ (px, panel, basket, pays_coin, keeps)"""
        if mech == "tokenization":
            px = _synth(drift=drift, drift_coins=tuple(range(33, 40)), seed=seed)
            return px, tuple(names[:33]), tuple(names[33:]), None, ()
        px = _synth(drift=drift, drift_coins=(0,) if drift else (), seed=seed)
        pays = names[0] if mech == "treatment" else None
        keeps = tuple(names[1:9]) if mech == "treatment" else ()
        return px, tuple(names), (), pays, keeps

    def _run(mech: str, px, panel, basket, pays, keeps, n, seed):
        if mech == "tokenization":
            return _mech_tokenization(px, panel, basket, n, seed)
        if mech == "treatment":
            return _mech_treatment(px, panel, pays, keeps, n, seed)
        return _mech_beta(px, panel, n, seed)

    pooled: list[float] = []
    for mi, mech in enumerate(("tokenization", "treatment", "beta_60w")):
        px, panel, basket, pays, keeps = _panels(mech, SELFTEST_DRIFT, 99001)
        sig_res = _run(mech, px, panel, basket, pays, keeps, SELFTEST_N, 4771 + mi)
        pcts = []
        for k in range(SELFTEST_NOISE_SEEDS):
            px2, panel2, basket2, pays2, keeps2 = _panels(mech, 0.0, 99100 + k)
            r2 = _run(mech, px2, panel2, basket2, pays2, keeps2, SELFTEST_N, 9781 + k)
            pcts.append(r2["pct_vs_random"])
        arr = np.array([p for p in pcts if p is not None], dtype=float)
        pooled.extend(arr.tolist())
        out["cases"][mech] = {
            "signal": sig_res,
            "noise_pcts": [round(float(p), 4) for p in pcts],
            "noise_median": round(float(np.median(arr)), 4),
            "noise_mean": round(float(arr.mean()), 4),
            "noise_n_ge_095": int((arr >= 0.95).sum()),
        }

    checks = []
    for mech, c in out["cases"].items():
        s = c["signal"]["pct_vs_random"]
        checks.append({
            "mech": mech, "signal_pct": s,
            "signal_ok": bool(s is not None and s >= 0.95),
            "noise_median": c["noise_median"], "noise_mean": c["noise_mean"],
            "noise_n_ge_095": c["noise_n_ge_095"],
            "noise_ok": bool(0.30 <= c["noise_median"] <= 0.70
                             and 0.35 <= c["noise_mean"] <= 0.65
                             and c["noise_n_ge_095"] <= 2),
        })
    parr = np.array(pooled, dtype=float)
    out["pooled_noise"] = {"n": int(parr.size), "median": round(float(np.median(parr)), 4),
                            "mean": round(float(parr.mean()), 4)}
    out["checks"] = checks
    out["all_ok"] = all(c["signal_ok"] and c["noise_ok"] for c in checks)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return out


# ── 全量 ────────────────────────────────────────────────────────────────────
async def run(out_path: str) -> dict:
    _die_if_no_env()
    from src.data.signals import beta_plus_momentum as BPM
    from src.data.signals import tokenization_tilt as TT
    from src.data.signals import treatment_tilt as TRT
    from src.data.evaluation.apparatus import null_distribution

    rep: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "n": {"replay": N_REPLAY, "forward": N_FORWARD},
        "seeds": {"replay": {"tokenization": SEED_TOKENIZATION, "treatment": SEED_TREATMENT, "beta": SEED_BETA},
                  "forward": {"tokenization": SEED_TOKENIZATION_FWD, "treatment": SEED_TREATMENT_FWD, "beta": SEED_BETA_FWD}},
        "windows": {"tokenization_replay_start": TOK_REPLAY_START, "treatment_start": TRT_START,
                    "beta_replay_start": BETA_REPLAY_START},
        "books": {},
    }

    # ── ① tokenization_tilt ────────────────────────────────────────────────
    tok_panel = list(TT.panel_universe())
    tok_syms = list(dict.fromkeys(tok_panel + list(TT.BASKET)))
    px_tok, barred_tok, src_tok = await _load_px(
        tok_syms, (pd.Timestamp(TOK_REPLAY_START) - pd.Timedelta(days=3)).date().isoformat(), SRC_CG)
    tok_end = px_tok.index.max()
    rep["books"]["tokenization_tilt"] = {"panel": len(tok_panel), "basket": list(TT.BASKET),
                                         "source": src_tok, "barred": barred_tok,
                                         "px_days": int(len(px_tok.index)),
                                         "px_first": str(px_tok.index.min().date()), "px_last": str(tok_end.date())}
    for wname, start, n, seed in (("replay", TOK_REPLAY_START, N_REPLAY, SEED_TOKENIZATION),
                                  ("forward", TT.INCEPTION.date().isoformat(), N_FORWARD, SEED_TOKENIZATION_FWD)):
        days = _tok_days(px_tok, pd.Timestamp(start), tok_end)
        if len(days) < 2:
            rep["books"]["tokenization_tilt"][wname] = {"error": f"窗口 {start}→{tok_end.date()} 天数不足"}
            continue
        bk = _tok_benchmark(px_tok, tuple(tok_panel), days)
        bench_t = _nav_total(px_tok, bk, days, TT.COST_BPS, TT.MIN_QUOTED_WEIGHT, "panel_hold")
        basket_by_day = {d: list(TT.BASKET) for i, d in enumerate(days) if i == 0 or d.day == 1}
        act = _tok_orders(px_tok, tuple(tok_panel), days, basket_by_day)
        act_t = _nav_total(px_tok, act, days, TT.COST_BPS, TT.MIN_QUOTED_WEIGHT, "tokenization_tilt")
        pool_all = set(TT.BASKET) | set(tok_panel)

        def _draw(rng):
            bbd = {}
            for i, d in enumerate(days):
                if not (i == 0 or d.day == 1):
                    continue
                avail = _tok_avail(px_tok, d)
                pool = sorted(s for s in pool_all if s in avail)
                k = min(BETA_N_BASKET, len(pool))
                bbd[d] = [str(x) for x in rng.choice(np.array(pool, dtype=object), size=k, replace=False)]
            o = _tok_orders(px_tok, tuple(tok_panel), days, bbd)
            return _nav_total(px_tok, o, days, TT.COST_BPS, TT.MIN_QUOTED_WEIGHT, "null") - bench_t
        try:
            draws = null_distribution(_draw, n, seed, actual=act_t - bench_t)
            st = _pct_and_null(act_t - bench_t, draws)
        except Exception as e:                                         # noqa: BLE001
            st = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
        st.update({"window": [str(days[0].date()), str(days[-1].date())], "n_rebal": len(basket_by_day),
                   "benchmark_total": round(bench_t, 6), "book_total": round(act_t, 6),
                   "seed": seed, "n": n})
        rep["books"]["tokenization_tilt"][wname] = st

    # ── ② treatment_tilt ──────────────────────────────────────────────────
    trt_panel = list(TRT.panel_universe())
    px_trt, barred_trt, src_trt = await _load_px(
        trt_panel, (pd.Timestamp(TRT_START) - pd.Timedelta(days=3)).date().isoformat(), SRC_CG)
    classes: dict[str, dict] = {}
    rows = await _read_all("treatment_daily", {
        "select": "symbol,d,revenue_30d,holders_share", "order": "d.asc,symbol.asc"})
    for r in rows:
        classes.setdefault(str(r["d"])[:10], {})[r["symbol"]] = TRT.classify(r)
    trt_end = px_trt.index.max()
    rep["books"]["treatment_tilt"] = {"panel": len(trt_panel), "source": src_trt, "barred": barred_trt,
                                      "classes_days": len(classes),
                                      "px_days": int(len(px_trt.index)),
                                      "px_first": str(px_trt.index.min().date()), "px_last": str(trt_end.date())}
    for wname, n, seed in (("replay", N_REPLAY, SEED_TREATMENT), ("forward", N_FORWARD, SEED_TREATMENT_FWD)):
        days = _trt_days(px_trt, pd.Timestamp(TRT_START), trt_end)
        if len(days) < 2:
            rep["books"]["treatment_tilt"][wname] = {"error": "天数不足"}
            continue
        bk = _trt_benchmark(px_trt, tuple(trt_panel), days)
        bench_t = _nav_total(px_trt, bk, days, TRT.COST_BPS, TRT.MIN_QUOTED_WEIGHT, "panel_hold")
        act = _trt_orders(px_trt, tuple(trt_panel), days, classes)
        act_t = _nav_total(px_trt, act, days, TRT.COST_BPS, TRT.MIN_QUOTED_WEIGHT, "treatment_tilt")

        def _draw(rng):
            o = _trt_orders(px_trt, tuple(trt_panel), days, classes, rng=rng)
            return _nav_total(px_trt, o, days, TRT.COST_BPS, TRT.MIN_QUOTED_WEIGHT, "null") - bench_t
        try:
            draws = null_distribution(_draw, n, seed, actual=act_t - bench_t)
            st = _pct_and_null(act_t - bench_t, draws)
        except Exception as e:                                         # noqa: BLE001
            st = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
        st.update({"window": [str(days[0].date()), str(days[-1].date())],
                   "n_rebal": len([1 for i, d in enumerate(days) if TRT.is_rebalance_day(d, i)]),
                   "benchmark_total": round(bench_t, 6), "book_total": round(act_t, 6),
                   "seed": seed, "n": n})
        rep["books"]["treatment_tilt"][wname] = st

    # ── ③ beta_plus_60w / 60m ─────────────────────────────────────────────
    bp_panel = list(BPM.panel_universe())
    px_b, barred_b, src_b = await _load_px(
        bp_panel, (pd.Timestamp(BETA_REPLAY_START) - pd.Timedelta(days=BPM.HISTORY_DAYS)).date().isoformat(),
        SRC_BIN)
    px_b, hist_b, sig_b = _beta_prepare(px_b, tuple(bp_panel))
    beta_end = px_b.index.max()
    rep["books"]["beta_plus_60"] = {"panel": len(bp_panel), "source": src_b, "barred": barred_b,
                                    "px_days": int(len(px_b.index)),
                                    "px_first": str(px_b.index.min().date()), "px_last": str(beta_end.date())}
    for arm, bench_arm, sched, tilted in (("momentum_60d_w", "panel_hold_60_w", "W7", True),
                                           ("momentum_60d_m", "panel_hold_60_m", "M", True)):
        for wname, start, n, seed in (("replay", BETA_REPLAY_START, N_REPLAY, SEED_BETA),
                                       ("forward", BPM.INCEPTION_60.date().isoformat(), N_FORWARD, SEED_BETA_FWD)):
            days = _beta_days(px_b, pd.Timestamp(start), beta_end)
            if len(days) < 2:
                rep["books"]["beta_plus_60"].setdefault(arm, {})[wname] = {"error": "天数不足"}
                continue
            bench_t = _beta_arm_total(px_b, hist_b, sig_b, days, sched, bench_arm, False)
            act_t = _beta_arm_total(px_b, hist_b, sig_b, days, sched, arm, tilted)

            def _draw(rng):
                return _beta_null_total(rng, px_b, hist_b, sig_b, days, sched, arm, tilted) - bench_t
            t0 = datetime.now(timezone.utc)
            try:
                draws = null_distribution(_draw, n, seed, actual=act_t - bench_t)
                st = _pct_and_null(act_t - bench_t, draws)
            except Exception as e:                                     # noqa: BLE001
                st = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
            st.update({"window": [str(days[0].date()), str(days[-1].date())],
                       "benchmark_total": round(bench_t, 6), "book_total": round(act_t, 6),
                       "seed": seed, "n": n,
                       "elapsed_s": round((datetime.now(timezone.utc) - t0).total_seconds(), 1)})
            rep["books"]["beta_plus_60"].setdefault(arm, {})[wname] = st
        print(f"[t477] {arm} 完成 {datetime.now(timezone.utc).isoformat()}", flush=True)

    Path(out_path).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    return rep


def diag() -> None:
    """诊断:纯噪声面板上,β+ 的实际臂为什么系统性地赢随机臂。"""
    from src.data.signals import beta_plus_momentum as BPM
    px = _synth(drift=0.0, drift_coins=(), seed=99100)
    px2, hist2, sig2 = _beta_prepare(px, tuple(px.columns))
    d2 = list(px2.index[BPM.MIN_HIST:])
    bench = _beta_arm_total(px2, hist2, sig2, d2, "W7", "panel_hold_60_w", False)
    act = _beta_arm_total(px2, hist2, sig2, d2, "W7", "momentum_60d_w", True)
    rng = np.random.default_rng(5)
    nulls = [round(_beta_null_total(rng, px2, hist2, sig2, d2, "W7", "momentum_60d_w", True), 5) for _ in range(5)]
    print("bench", round(bench, 5), "act", round(act, 5), "nulls", nulls)
    fwd = px2.shift(-8) / px2.shift(-1) - 1.0
    top_fwd, mean_fwd, n = [], [], 0
    for d in d2[:-9]:
        x = sig2.loc[d]
        f = fwd.loc[d]
        el = x.dropna().index
        if len(el) < 5:
            continue
        t = x[el].idxmax()
        top_fwd.append(float(f[t]))
        mean_fwd.append(float(f[el].mean()))
        n += 1
    print("days", n, "fwd(top-score coin)", round(float(np.mean(top_fwd)), 5),
          "fwd(eligible mean)", round(float(np.mean(mean_fwd)), 5))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--diag", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--out", default=str(OUT_JSON))
    args = ap.parse_args()
    if args.probe:
        asyncio.run(probe())
        return
    if args.diag:
        diag()
        return
    if args.selftest:
        selftest()
        return
    if args.run:
        asyncio.run(run(args.out))
        return
    ap.print_help()


if __name__ == "__main__":
    main()
