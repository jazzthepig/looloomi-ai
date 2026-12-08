#!/usr/bin/env python3
"""T-477 —— ② 会不会「挑」:名册里另外三本 ② 书的随机倾斜本底(S-975 的扩展)。

Seth 12-08 派活。S-975 台账只覆盖 `cis_a1_u` 与 `fund_a1_u` 两本;本脚本照同一个思路,
给名册里另外三本 ② 书各写一个随机本底:

    ① tokenization_tilt(75% 面板等权 + 25% 7 币篮子等权,每月 1 日再平衡)
       随机(v2)=每次抽样抽**一次**优先序、全程沿用:每月按当天可得的币取前 7
    ② treatment_tilt(分利者 1.5× / 留利者 0.5× / 无协议收入 1.0×)
       随机(v2)=一次抽样一个类别标签置换、全程沿用(各类个数不变)
    ③ beta_plus_60w / beta_plus_60m(14/28/56 日动量 + 60 日高点,周频 7 份 / 月频)
       随机(v2)=一次抽样一个列序置换、全程不变:信号日当天合格且有分的币按列顺序排,
                第 k 个拿「置换后第 k 个合格币」的分(合格集与 NaN 位置不变)

⚠️ 偏离预注册:本底 v2,原因 §Seth-1208e(2026-12-08)。v1(每个再平衡日 / 每个信号日独立重排)
让随机臂整本换一遍:多付成本、没有持仓持续性,而真臂的信号周与周之间几乎不动 ⇒ 分位偏高
且两头堆。v2 保留持续性 / 换手 / 成本,只切断「分数 ↔ 自己的收益」。本卡尚未取过任何真读数
⇒ 这是修尺、不是改判据(判据未动:pct_vs_random ≥ 0.95)。v1 作为对照保留(mode="v1"),
自检里另报一行「v1 本底、0 成本」。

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
                                       "v2:一次抽样抽一次优先序、全程沿用(每月按当天可得的币取前 7)",
        "treatment 类别标签的随机本底": "S-975:同上;v2:一次抽样一个置换、全程沿用;"
                                       "1.5× / 0.5× / 1.0× 标签在同一批币之间重排,各类个数不变",
        "β+ 动量分的随机本底": "S-975:同上;v2:一次抽样一个列序置换、全程不变;"
                               "信号日当天合格且有分的币按列顺序排,第 k 个拿置换后第 k 个合格币的分;"
                               "回看 / 分批 / k / 成本不动",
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

#: §Seth-1208h,140 块生产同构噪声面板的 p95(生产同构布局:面板 24 + 篮子 7、种子 99100+k / 9781+k、每块 60 次抽样)
#: ⇒ tokenization 回放栏的「过了随机本底」用它(0.95 是名义上尾,那是自检布局的数)。
TOK_CALIBRATED_THRESHOLD = 0.967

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
def _nav_book(px: pd.DataFrame, orders: dict, days: list, cost_bps: float,
              min_quoted: float, label: str = "t477") -> list[dict]:
    """逐日记账(生产内核 `run_nav`):每天一条,含 nav / 成本 / 换手。"""
    from src.data.accounting.nav_kernel import run_nav
    return run_nav(px, orders, cost_bps=cost_bps, min_quoted_weight=min_quoted, label=label,
                   renormalize_to_quoted=False, days=days)


def _nav_total(px: pd.DataFrame, orders: dict, days: list, cost_bps: float,
               min_quoted: float, label: str = "t477") -> float:
    """总收益 = 期末 NAV − 1。记账走生产内核 `run_nav`。"""
    book = _nav_book(px, orders, days, cost_bps, min_quoted, label)
    return float(book[-1]["nav"] - 1.0) if book else 0.0


def _nav_turnover(book: list[dict]) -> float:
    """整段窗口的累计换手(生产成本 ∝ 换手)—— 用来核对随机臂与真臂「同力度」。"""
    return float(sum(float(b.get("turnover") or 0.0) for b in book))


def _nav_cost(book: list[dict]) -> float:
    """整段窗口的累计成本(NAV 口径的绝对扣减)。"""
    return float(sum(float(b.get("cost") or 0.0) for b in book))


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
                     n_basket: int = BETA_N_BASKET, extra_pool: Optional[set] = None,
                     mode: str = "v2") -> dict:
    """随机本底。

    v2(§Seth-1208e,本卡用这个):每次抽样抽**一次**优先序、全程沿用 —— 每月按当天可得的币
    取前 n_basket 个当篮子。持仓持续性 / 换手 / 成本都与真臂同量级。
    v1(对照):每个再平衡日重新抽一遍(整本换一遍 ⇒ 多付成本、没有持续性)。
    `extra_pool` 给了就用它代替生产的篮子集合(自检的合成篮子)。"""
    from src.data.signals import tokenization_tilt as TT
    pool_all = sorted((set(extra_pool) if extra_pool is not None else set(TT.BASKET)) | set(panel))
    basket_by_day: dict = {}
    priority = None
    if mode == "v2":
        priority = [str(x) for x in rng.permutation(np.array(pool_all, dtype=object))]
    for i, d in enumerate(days):
        if not (i == 0 or d.day == 1):
            continue
        avail = _tok_avail(px, d)
        if mode == "v2":
            basket_by_day[d] = [s for s in priority if s in avail][:n_basket]
        else:
            pool = [s for s in pool_all if s in avail]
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
                rng: Optional[np.random.Generator] = None,
                perm: Optional[np.ndarray] = None) -> dict:
    """再平衡日(起点当天 + 每周一)的类别标签(取再平衡**前一天**的分类)与目标权重。
    权重走生产的 `TRT.targets`。

    `perm` 给了 ⇒ v2 本底:一次抽样一个置换、全程沿用。置换作用在**规范序**的币上:
    当天有真实收盘的币按规范序排,第 k 个拿「置换后第 k 个当天可得币」的类别标签
    (标签取自当天自己的分类快照 ⇒ 各类个数不变 ⇒ 力度不变)。
    `rng` 给了 ⇒ v1 本底(对照):每个再平衡日独立重排。"""
    from src.data.signals import treatment_tilt as TRT
    orders: dict = {}
    canonical = list(panel)
    for i, d in enumerate(days):
        if not TRT.is_rebalance_day(d, i):
            continue
        avail = _trt_avail(px, d)
        prev = (d - pd.Timedelta(days=1)).date().isoformat()
        cls = dict(classes_by_day.get(prev) or {})
        if perm is not None:
            labels = {s: cls.get(s, "none") for s in canonical}
            permuted = [canonical[k] for k in perm]
            a1 = [s for s in canonical if s in avail]
            a2 = [s for s in permuted if s in avail]
            for k, s in enumerate(a1):
                cls[s] = labels.get(a2[k], "none")
        elif rng is not None:
            names = [s for s in canonical if s in avail]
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


def _beta_arm_books(px: pd.DataFrame, hist: pd.DataFrame, sig: pd.DataFrame, days: list,
                    sched: str, arm: str, tilted: bool) -> list[list[dict]]:
    """一条臂的 7 份分批各自的记账(生产 `BPM._simulate`)。"""
    from src.data.signals import beta_plus_momentum as BPM
    return [BPM._simulate(px, days, hist, sig, tilted, is_sig, arm) for is_sig in BPM._signal_days(sched)]


def _beta_arm_total(px: pd.DataFrame, hist: pd.DataFrame, sig: pd.DataFrame, days: list,
                     sched: str, arm: str, tilted: bool) -> float:
    """一条臂的总收益。7 份分批各算一条 NAV,组合 NAV = 各份 NAV 的均值(生产 `compute_path` 的算法)。"""
    books = _beta_arm_books(px, hist, sig, days, sched, arm, tilted)
    final = float(np.mean([bk[-1]["nav"] for bk in books]))
    return final - 1.0


def _beta_turnover(books: list[list[dict]]) -> float:
    """一条臂的累计换手 = 各份分批换手之和的均值(与 NAV 的平均口径一致)。"""
    return float(np.mean([sum(float(b.get("turnover") or 0.0) for b in bk) for bk in books]))


def _beta_shuffled_sig(rng: np.random.Generator, px: pd.DataFrame, hist: pd.DataFrame, sig: pd.DataFrame,
                        days: list, is_sig: Callable, mode: str = "v2",
                        perm_order: Optional[list] = None) -> pd.DataFrame:
    """动量分的随机本底。

    v2(§Seth-1208e,本卡用这个):一次抽样一个**列序置换**、全程不变 —— 信号日当天,
    合格且有分的币按列顺序排,第 k 个拿「置换后第 k 个合格币」的分(合格集与 NaN 位置不变)。
    持仓持续性 / 换手 / 成本都与真臂同量级;只切断「分数 ↔ 自己的收益」。
    v1(对照):每个信号日独立重排(整本换一遍 ⇒ 多付成本、没有持续性)。"""
    from src.data.signals import beta_plus_momentum as BPM
    out = sig.copy()
    if mode == "v2" and perm_order is None:
        perm_order = [str(s) for s in rng.permutation(np.array(list(px.columns), dtype=object))]
    for i, d in enumerate(days):
        if not (i == 0 or is_sig(d)):
            continue
        row = px.loc[d]
        elig = [s for s in px.columns if hist.at[d, s] >= BPM.MIN_HIST and pd.notna(row[s])]
        vals = [sig.at[d, s] for s in elig]
        pos = [k for k, v in enumerate(vals) if v == v]
        if mode == "v2":
            has = [elig[k] for k in pos]
            hasset = set(has)
            shuffled = [sig.at[d, s] for s in perm_order if s in hasset]
        else:
            shuffled = list(rng.permutation([vals[k] for k in pos]))
        new = list(vals)
        for k, v in zip(pos, shuffled):
            new[k] = v
        for s, v in zip(elig, new):
            out.at[d, s] = v
    return out


def _beta_null_books(rng: np.random.Generator, px: pd.DataFrame, hist: pd.DataFrame, sig: pd.DataFrame,
                     days: list, sched: str, arm: str, tilted: bool, mode: str = "v2") -> list[list[dict]]:
    """随机本底的 7 份分批各自的记账。"""
    from src.data.signals import beta_plus_momentum as BPM
    perm_order = None
    if mode == "v2":
        perm_order = [str(s) for s in rng.permutation(np.array(list(px.columns), dtype=object))]
    books = []
    for is_sig in BPM._signal_days(sched):
        sig_j = _beta_shuffled_sig(rng, px, hist, sig, days, is_sig, mode=mode, perm_order=perm_order)
        books.append(BPM._simulate(px, days, hist, sig_j, tilted, is_sig, arm))
    return books


def _beta_null_total(rng: np.random.Generator, px: pd.DataFrame, hist: pd.DataFrame, sig: pd.DataFrame,
                      days: list, sched: str, arm: str, tilted: bool, mode: str = "v2") -> float:
    """随机本底:一次抽样一个置换(v2)/ 每份分批各自重排(v1);其余(合格集 / k / 成本 / 节奏)不动。"""
    books = _beta_null_books(rng, px, hist, sig, days, sched, arm, tilted, mode=mode)
    return float(np.mean([bk[-1]["nav"] for bk in books])) - 1.0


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
SELFTEST_COST_BPS = 10.0
#: §Seth-1208e:随机臂的累计换手(生产成本 ∝ 换手)均值与真臂相差 ≤ 20%
SELFTEST_TURN_TOL = 0.20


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


def _mech_tokenization(px: pd.DataFrame, panel: tuple, basket: tuple, n: int, seed: int,
                       mode: str = "v2", cost_bps: float = SELFTEST_COST_BPS) -> dict:
    """① tokenization:篮子 = 那几个漂移的币;随机篮子按同一个池子抽(本底 v2:一次抽样一个优先序)。"""
    from src.data.evaluation.apparatus import null_distribution
    days = list(px.index)
    bench_bk = _nav_book(px, _tok_benchmark(px, panel, days), days, cost_bps, 0.90, "panel_hold")
    bench_t = float(bench_bk[-1]["nav"] - 1.0)
    bbd = {d: list(basket) for i, d in enumerate(days) if i == 0 or d.day == 1}
    act_bk = _nav_book(px, _tok_orders(px, panel, days, bbd), days, cost_bps, 0.90, "tokenization_tilt")
    act_t = float(act_bk[-1]["nav"] - 1.0)
    turns: list[float] = []
    costs: list[float] = []

    def _draw(rng):
        o = _tok_null_orders(rng, px, panel, days, extra_pool=set(basket), mode=mode)
        bk = _nav_book(px, o, days, cost_bps, 0.90, "null")
        turns.append(_nav_turnover(bk))
        costs.append(_nav_cost(bk))
        return float(bk[-1]["nav"] - 1.0) - bench_t
    draws = null_distribution(_draw, n, seed, actual=act_t - bench_t)
    out = _pct_and_null(act_t - bench_t, draws)
    out.update({"turnover_real": round(_nav_turnover(act_bk), 6),
                "turnover_null_mean": round(float(np.mean(turns)), 6) if turns else None,
                "cost_real": round(_nav_cost(act_bk), 8),
                "cost_null_mean": round(float(np.mean(costs)), 8) if costs else None})
    return out


def _mech_treatment(px: pd.DataFrame, panel: tuple, pays_coin: str, keeps: tuple, n: int, seed: int,
                     mode: str = "v2", cost_bps: float = SELFTEST_COST_BPS) -> dict:
    """② treatment:类别标签(1.5× / 0.5× / 1.0×)重排(各类个数不变);v2 = 一次抽样一个置换、全程沿用。"""
    from src.data.evaluation.apparatus import null_distribution
    days = list(px.index)
    cls = {d.date().isoformat(): {s: ("pays" if s == pays_coin else ("keeps" if s in keeps else "none"))
                                 for s in panel} for d in days}
    bench_bk = _nav_book(px, _trt_benchmark(px, panel, days, cls), days, cost_bps, 0.90, "panel_hold")
    bench_t = float(bench_bk[-1]["nav"] - 1.0)
    act_bk = _nav_book(px, _trt_orders(px, panel, days, cls), days, cost_bps, 0.90, "treatment_tilt")
    act_t = float(act_bk[-1]["nav"] - 1.0)
    turns: list[float] = []
    costs: list[float] = []

    def _draw(rng):
        if mode == "v2":
            perm = rng.permutation(len(panel))
            o = _trt_orders(px, panel, days, cls, perm=perm)
        else:
            o = _trt_orders(px, panel, days, cls, rng=rng)
        bk = _nav_book(px, o, days, cost_bps, 0.90, "null")
        turns.append(_nav_turnover(bk))
        costs.append(_nav_cost(bk))
        return float(bk[-1]["nav"] - 1.0) - bench_t
    draws = null_distribution(_draw, n, seed, actual=act_t - bench_t)
    out = _pct_and_null(act_t - bench_t, draws)
    out.update({"turnover_real": round(_nav_turnover(act_bk), 6),
                "turnover_null_mean": round(float(np.mean(turns)), 6) if turns else None,
                "cost_real": round(_nav_cost(act_bk), 8),
                "cost_null_mean": round(float(np.mean(costs)), 8) if costs else None})
    return out


def _mech_beta(px: pd.DataFrame, panel: tuple, n: int, seed: int, mode: str = "v2",
               cost_bps: Optional[float] = None) -> dict:
    """③ beta:动量分重排(合格集 / k / 成本 / 节奏不动);v2 = 一次抽样一个列序置换、全程不变。"""
    from src.data.evaluation.apparatus import null_distribution
    from src.data.signals import beta_plus_momentum as BPM
    px2, hist2, sig2 = _beta_prepare(px, panel)
    d2 = list(px2.index[BPM.MIN_HIST:])              # 合格币要 ≥180 天历史
    old_cost = BPM.COST_BPS
    if cost_bps is not None:
        BPM.COST_BPS = cost_bps                      # 只在自检里改一次,跑完还原
    try:
        bench_books = _beta_arm_books(px2, hist2, sig2, d2, "W7", "panel_hold_60_w", False)
        bench3 = float(np.mean([bk[-1]["nav"] for bk in bench_books])) - 1.0
        act_books = _beta_arm_books(px2, hist2, sig2, d2, "W7", "momentum_60d_w", True)
        act3 = float(np.mean([bk[-1]["nav"] for bk in act_books])) - 1.0
        turns: list[float] = []

        def _draw(rng):
            books = _beta_null_books(rng, px2, hist2, sig2, d2, "W7", "momentum_60d_w", True, mode=mode)
            turns.append(_beta_turnover(books))
            return float(np.mean([bk[-1]["nav"] for bk in books])) - 1.0 - bench3
        draws = null_distribution(_draw, n, seed, actual=act3 - bench3)
    finally:
        BPM.COST_BPS = old_cost
    out = _pct_and_null(act3 - bench3, draws)
    out.update({"turnover_real": round(_beta_turnover(act_books), 6),
                "turnover_null_mean": round(float(np.mean(turns)), 6) if turns else None})
    return out


def _turn_gap(sig: dict) -> Optional[float]:
    """随机臂与真臂的累计换手相差(相对真臂);拿不到就 None。"""
    tr, tn = sig.get("turnover_real"), sig.get("turnover_null_mean")
    if tr is None or tn is None or tr <= 0:
        return None
    return round(float(abs(tn - tr) / tr), 6)


def selftest() -> dict:
    """合成数据上证明三件事:
    ① 有真信号 ⇒ pct_vs_random ≥ 0.95;② 纯噪声 ⇒ 到不了 0.95(判据原样,阈值未动);
    ③ (§Seth-1208e)随机臂的累计换手均值与真臂相差 ≤ 20% —— 两条都要能失败。

    噪声侧的判据用**聚合**,不是「每个种子都 < 0.95」:纯噪声下分位服从均匀分布,
    单个种子天然有 5% 的概率 ≥ 0.95(那是上尾,不是信号);9 个种子全 < 0.95 的失败率 ~30%。
    聚合判据(§Seth-1208h 第 4 条①;阈值一个数没动):
      - **中位 / 均值在 27 个合并(3 机制 × 9 种子)上各判一次**:中位数 ∈ [0.30,0.70]、
        均值 ∈ [0.35,0.65];
      - **每机制只判 n(≥0.95) ≤ 2**(9 个种子的纯噪声期望是 0.45 个)。
    (每机制各判一次中位/均值的做法已弃用:9 个样本的中位抽样误差 ±0.096,与被检验的
     偏离同量级 ⇒ 那条判据按原构造分辨不了它要检验的东西。)
    """
    out: dict[str, Any] = {"cases": {}, "n_draws": SELFTEST_N,
                           "n_noise_seeds": SELFTEST_NOISE_SEEDS,
                           "noise_criterion": "pooled(27) median∈[0.30,0.70] & mean∈[0.35,0.65] (judged once) & per-mech n(≥0.95)≤2",
                           "null_version": "v2(§Seth-1208e:每次抽样一个固定置换、全程不变)",
                           "turnover_tol": SELFTEST_TURN_TOL,
                           "control": {}}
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

    def _run(mech: str, px, panel, basket, pays, keeps, n, seed, mode="v2", cost_bps=SELFTEST_COST_BPS):
        if mech == "tokenization":
            return _mech_tokenization(px, panel, basket, n, seed, mode=mode, cost_bps=cost_bps)
        if mech == "treatment":
            return _mech_treatment(px, panel, pays, keeps, n, seed, mode=mode, cost_bps=cost_bps)
        return _mech_beta(px, panel, n, seed, mode=mode, cost_bps=cost_bps)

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
        # 对照行(§Seth-1208e):v1 本底、0 成本 —— 同一块噪声面板(第一个种子),看成本拖累
        px3, panel3, basket3, pays3, keeps3 = _panels(mech, 0.0, 99100)
        ctl = _run(mech, px3, panel3, basket3, pays3, keeps3, SELFTEST_N, 9781, mode="v1", cost_bps=0.0)
        out["control"][mech] = {"v1_nocost_pct": ctl["pct_vs_random"],
                                "v1_nocost_actual_excess": ctl["actual_excess"],
                                "v2_cost_pct_same_panel": pcts[0]}
        out["cases"][mech] = {
            "signal": sig_res,
            "noise_pcts": [round(float(p), 4) for p in pcts],
            "noise_median": round(float(np.median(arr)), 4),
            "noise_mean": round(float(arr.mean()), 4),
            "noise_n_ge_095": int((arr >= 0.95).sum()),
            "turnover_gap": _turn_gap(sig_res),
        }

    checks = []
    for mech, c in out["cases"].items():
        s = c["signal"]["pct_vs_random"]
        gap = c["turnover_gap"]
        checks.append({
            "mech": mech, "signal_pct": s,
            "signal_ok": bool(s is not None and s >= 0.95),
            "noise_median": c["noise_median"], "noise_mean": c["noise_mean"],
            "noise_n_ge_095": c["noise_n_ge_095"],
            # §Seth-1208h 第 4 条①:每机制只判 n(≥0.95)≤2;中位/均值在 27 个合并上判一次
            "noise_ok": bool(c["noise_n_ge_095"] <= 2),
            "turnover_real": c["signal"].get("turnover_real"),
            "turnover_null_mean": c["signal"].get("turnover_null_mean"),
            "turnover_gap": gap,
            "turnover_ok": bool(gap is not None and gap <= SELFTEST_TURN_TOL),
        })
    parr = np.array(pooled, dtype=float)
    p_median = float(np.median(parr))
    p_mean = float(parr.mean())
    pooled_noise_ok = bool(0.30 <= p_median <= 0.70 and 0.35 <= p_mean <= 0.65)
    out["pooled_noise"] = {"n": int(parr.size), "median": round(p_median, 4),
                            "mean": round(p_mean, 4),
                            "median_ok": bool(0.30 <= p_median <= 0.70),
                            "mean_ok": bool(0.35 <= p_mean <= 0.65),
                            "ok": pooled_noise_ok}
    out["checks"] = checks
    out["all_ok"] = bool(pooled_noise_ok
                         and all(c["signal_ok"] and c["noise_ok"] and c["turnover_ok"] for c in checks))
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
        "null_version": "v2(§Seth-1208e:每次抽样一个固定置换、全程不变;偏离预注册=修尺,判据未动)",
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
        act_bk = _nav_book(px_tok, _tok_orders(px_tok, tuple(tok_panel), days, basket_by_day), days,
                           TT.COST_BPS, TT.MIN_QUOTED_WEIGHT, "tokenization_tilt")
        act_t = float(act_bk[-1]["nav"] - 1.0)
        turns: list[float] = []

        def _draw(rng):
            # 本底 v2(§Seth-1208e):一次抽样一个优先序、全程沿用 —— 持仓持续性与真臂同量级
            o = _tok_null_orders(rng, px_tok, tuple(tok_panel), days, mode="v2")
            nbk = _nav_book(px_tok, o, days, TT.COST_BPS, TT.MIN_QUOTED_WEIGHT, "null")
            turns.append(_nav_turnover(nbk))
            return float(nbk[-1]["nav"] - 1.0) - bench_t
        try:
            draws = null_distribution(_draw, n, seed, actual=act_t - bench_t)
            st = _pct_and_null(act_t - bench_t, draws)
        except Exception as e:                                         # noqa: BLE001
            st = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
        st.update({"window": [str(days[0].date()), str(days[-1].date())], "n_rebal": len(basket_by_day),
                   "benchmark_total": round(bench_t, 6), "book_total": round(act_t, 6),
                   "turnover_real": round(_nav_turnover(act_bk), 6),
                   "turnover_null_mean": (round(float(np.mean(turns)), 6) if turns else None),
                   "turnover_gap": _turn_gap({"turnover_real": _nav_turnover(act_bk),
                                              "turnover_null_mean": float(np.mean(turns)) if turns else None}),
                   "seed": seed, "n": n})
        if wname == "replay" and "error" not in st:
            # §Seth-1208h 第 2 条:tokenization 回放栏写 calibrated_threshold,「过了随机本底」要 ≥ 它。
            # 读法先定死(§Seth-1208h 第 3 条):< 阈值 = 「未过随机本底(混合量,不能读作不会挑)」;
            # ≥ 阈值 = 「过了混合本底」—— 不写「会挑」(分位是混合量:挑得好 + 多持了面板外的币)。
            _pct = st.get("pct_vs_random")
            _passed = bool(_pct is not None and _pct >= TOK_CALIBRATED_THRESHOLD)
            st["calibrated_threshold"] = TOK_CALIBRATED_THRESHOLD
            st["passed_random_baseline"] = _passed
            st["reading"] = ("过了混合本底" if _passed
                             else "未过随机本底(混合量,不能读作不会挑)")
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
        act_bk = _nav_book(px_trt, _trt_orders(px_trt, tuple(trt_panel), days, classes), days,
                           TRT.COST_BPS, TRT.MIN_QUOTED_WEIGHT, "treatment_tilt")
        act_t = float(act_bk[-1]["nav"] - 1.0)
        turns: list[float] = []

        def _draw(rng):
            # 本底 v2(§Seth-1208e):一次抽样一个类别标签置换、全程沿用
            perm = rng.permutation(len(trt_panel))
            o = _trt_orders(px_trt, tuple(trt_panel), days, classes, perm=perm)
            nbk = _nav_book(px_trt, o, days, TRT.COST_BPS, TRT.MIN_QUOTED_WEIGHT, "null")
            turns.append(_nav_turnover(nbk))
            return float(nbk[-1]["nav"] - 1.0) - bench_t
        try:
            draws = null_distribution(_draw, n, seed, actual=act_t - bench_t)
            st = _pct_and_null(act_t - bench_t, draws)
        except Exception as e:                                         # noqa: BLE001
            st = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
        st.update({"window": [str(days[0].date()), str(days[-1].date())],
                   "n_rebal": len([1 for i, d in enumerate(days) if TRT.is_rebalance_day(d, i)]),
                   "benchmark_total": round(bench_t, 6), "book_total": round(act_t, 6),
                   "turnover_real": round(_nav_turnover(act_bk), 6),
                   "turnover_null_mean": (round(float(np.mean(turns)), 6) if turns else None),
                   "turnover_gap": _turn_gap({"turnover_real": _nav_turnover(act_bk),
                                              "turnover_null_mean": float(np.mean(turns)) if turns else None}),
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
            act_books = _beta_arm_books(px_b, hist_b, sig_b, days, sched, arm, tilted)
            act_t = float(np.mean([bk[-1]["nav"] for bk in act_books])) - 1.0
            turns: list[float] = []

            def _draw(rng):
                # 本底 v2(§Seth-1208e):一次抽样一个列序置换、7 份分批共用、全程不变
                books = _beta_null_books(rng, px_b, hist_b, sig_b, days, sched, arm, tilted, mode="v2")
                turns.append(_beta_turnover(books))
                return float(np.mean([bk[-1]["nav"] for bk in books])) - 1.0 - bench_t
            t0 = datetime.now(timezone.utc)
            try:
                draws = null_distribution(_draw, n, seed, actual=act_t - bench_t)
                st = _pct_and_null(act_t - bench_t, draws)
            except Exception as e:                                     # noqa: BLE001
                st = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
            st.update({"window": [str(days[0].date()), str(days[-1].date())],
                       "benchmark_total": round(bench_t, 6), "book_total": round(act_t, 6),
                       "turnover_real": round(_beta_turnover(act_books), 6),
                       "turnover_null_mean": (round(float(np.mean(turns)), 6) if turns else None),
                       "turnover_gap": _turn_gap({"turnover_real": _beta_turnover(act_books),
                                                  "turnover_null_mean": float(np.mean(turns)) if turns else None}),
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
