"""T-479 —— 独立复核 T-477 的 β+ 60 日随机本底(回放分位 1.00 / 0.99)。

**不 import lane-b 的脚本**(`docs/research/t477_selection_null.py`):本底自己重写。
账本用生产函数(`src/data/signals/beta_plus_momentum.py` 的 `combo_signal_60` / `tilt_targets` / `_simulate`),
读价只走 `read_panel`(`src/data/market/panel_read.py`)。零分布与分位只用 `src/data/evaluation/apparatus.py`。
不写任何生产表。

读数对照(`docs/research/T-477_selection_null_results.json`,台账 M-586,未复核):
    momentum_60d_w 回放 2021-01-01 → 2026-12-07:账本 4.179480 / 基准 1.666761
    momentum_60d_m 回放同窗:                      账本 4.800302 / 基准 1.765319

口径(卡上写死):
    ① 实际臂重算与 T-477 差 ≤ 1e-4,对不上先报差在哪、停。
    ② 自己的固定置换本底下的 `pct_vs_random`(总收益差口径)与随机 p05 / p50 / p95、换手 gap。
    ③ 同一批抽样改用对数口径 ln((1+账本)/(1+基准)) 的分位。
    ④ 分日历年(2021 … 2026,每年各自归一起算)逐年报对数超额与分位,同一批抽样切片,不重抽。
    ⑤ 去掉 2021(2022-01-01 → 2026-12-07 重新起算)两臂的分位。判语口径 = 总收益差口径(与 ② 同),对数口径同时报出。
    ⑥ 0 成本对照:实际臂与随机臂都按 0 成本重算,报随机中位 —— 回答「随机中位为负有多少是成本」。
    ⑦ 更早一段:面板里第一个「合格且有分 ≥ 8 个币」的日子 → 2020-12-31,100 次,只描述。
    (Seth 12-08 退回第 1 条:原来的「2020-12-31 → 2026-12-07」方向反了,只是把 ② 挪了一天;
     新窗口 = 起点 2019-09-28 → 2020-12-31,见阶段 G2;旧阶段 G 保留只为复现,标 superseded_by。)

判语(卡上写死,跑之前定死):
    ②③ 两臂都 ≥ 0.95 且 ⑤ 两臂都 ≥ 0.90 ⇒「过了随机本底(已复核)」
    ②③ 过而 ⑤ 不过 ⇒「过了,但集中在 2021 一年」
    ② 或 ③ 任一臂 < 0.95 ⇒「复核不同意」

用法:
    python3 docs/research/t479_beta60_null_recheck.py --selftest
    python3 docs/research/t479_beta60_null_recheck.py --run --stages G2 --nproc 8        # 只补 ⑦
    python3 docs/research/t479_beta60_null_recheck.py --run --stages A,B,C,D,E,F,G,G2 --nproc 8
    python3 docs/research/t479_beta60_null_recheck.py --merge      # 合并阶段产物 → 最终 JSON
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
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

HOUSE_RULES = {
    "layer": "pod:名册里 β+ 60 日两本 ② 账(momentum_60d_w / momentum_60d_m)的随机倾斜本底复核 —— "
             "账在名册里,本卡只加一把尺,不建新仓、不改任何生产表",
    "ruler": "cycle_report 成绩单(对 ① 的 ln 超额、回本时间)—— 判据沿用 T-477/S-975:回放 pct_vs_random ≥ 0.95",
    "uses": ["CYCLE"],
    "rulings": {
        "① 只做多现货": "碰到但不改:β+ 60 日的权重都是正权重(tilt_targets clip(lower=0) 后归一),"
                        "本底只把当天的信号在合格币之间打乱,不改多空方向",
        "条件 = 盯不是单": "碰到 ⇒ 回放里信号 = 建仓(只为与生产同尺比);前向换规则要 Jazz 点头,⓪ 仍是动手的那一层",
        "空单是票、要 ⓪ 签名": "没碰:两本账都只做多,没有空头",
        "不提前止盈": "没碰:两本账都没有出场 / 止盈规则(只调权重)",
    },
    "varies": {
        "β+ 动量分的随机本底": "S-975 / T-477 v2:一次抽样一个列序置换、7 份分批共用、全程不变;"
                               "信号日当天合格且有分的币按列顺序排,第 k 个拿置换后第 k 个合格币的分;"
                               "回看 / 分批 / k / 成本 / 基准臂不动",
    },
    "lookbacks": {
        "mom14": (14, "tilt"), "mom28": (28, "tilt"), "mom56": (56, "tilt"), "hh60": (60, "tilt"),
        "eligible_180d": (180, "data_gate"),
    },
}

# ── 常量(写死在跑任何一次抽样之前)──────────────────────────────────────────────
SRC_BIN = "binance_hist"
REPLAY_START = pd.Timestamp("2021-01-01")
REPLAY_END = pd.Timestamp("2026-12-07")
EARLY_START = pd.Timestamp("2020-12-31")
NO2021_START = pd.Timestamp("2022-01-01")
N_DRAWS = 500                 # 每臂 500 次(卡上写死)
N_DRAWS_EARLY = 100           # ⑦ 只描述 ⇒ 抽样少一些
EARLY_MIN_COINS = 8           # ⑦ 起点门槛:第一个「合格且有分 ≥ 8 个币」的日子
SEED_W, SEED_M = 4791, 4792   # 周频 / 月频(卡上写死)
T477_REF = {
    "momentum_60d_w": {"book_total": 4.179480, "benchmark_total": 1.666761},
    "momentum_60d_m": {"book_total": 4.800302, "benchmark_total": 1.765319},
}
#: 分日历年(每年各自归一起算);2026 年到 REPLAY_END
YEAR_WINDOWS = [(y, pd.Timestamp(f"{y}-01-01"), min(pd.Timestamp(f"{y}-12-31"), REPLAY_END))
                for y in range(2021, 2027)]
ARMS = (("momentum_60d_w", "panel_hold_60_w", "W7", 4791),
        ("momentum_60d_m", "panel_hold_60_m", "M", 4792))

#: 中间产物(跑的时候落盘;分阶段,可断点续跑)与最终产物
_OUT_CANDIDATES = (Path("/Volumes/CometCloudAI/cometcloud-local/research/t479"), HERE / "_t479_out")
FINAL_JSON = HERE / "T-479_beta60_null_recheck_results.json"
T477_JSON = HERE / "T-477_selection_null_results.json"


def _out_dir() -> Path:
    for c in _OUT_CANDIDATES:
        try:
            c.mkdir(parents=True, exist_ok=True)
            probe = c / ".w"
            probe.write_text("x", encoding="utf-8")
            probe.unlink()
            return c
        except Exception:                                            # noqa: BLE001
            continue
    raise SystemExit("中间产物目录都写不了 —— 退出。")


# ── 读价(只走仓库的取数路径)────────────────────────────────────────────────
async def _load_px(symbols: list, start: str, source: str) -> tuple:
    """→ (px, barred, source)。px 的 NaN = 那天没有真实收盘(前推价已被抹掉)。"""
    from src.data.market.panel_read import read_panel
    try:
        p = await read_panel(symbols, start=start, source=source, enforce_tradeable=True)
    except Exception as e:                                          # noqa: BLE001
        print(f"[t479] enforce_tradeable 读不到({type(e).__name__}: {str(e)[:120]})—— 退回不过滤,自己剔 RESEARCH_ONLY",
              flush=True)
        from src.data.signals.tokenization_tilt import RESEARCH_ONLY
        syms = [s for s in symbols if s not in RESEARCH_ONLY]
        p = await read_panel(syms, start=start, source=source, enforce_tradeable=False)
    idx = pd.to_datetime(p.days)
    px = pd.DataFrame(p.close, index=idx, columns=p.symbols, dtype=float)
    px = px.mask(pd.DataFrame(p.filled, index=idx, columns=p.symbols))
    return px, list(p.barred), str(getattr(p, "source", source))


def _prepare(px: pd.DataFrame, panel: tuple) -> tuple:
    """日历化 + 历史计数 + 60 日信号 —— 与生产同一套做法。"""
    from src.data.signals import beta_plus_momentum as BPM
    px = px.sort_index()[[s for s in panel if s in px.columns]]
    px = px.reindex(pd.date_range(px.index.min(), px.index.max(), freq="D"))
    hist = px.notna().cumsum()
    sig = BPM.combo_signal_60(px.ffill())
    return px, hist, sig


def _days(px: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp | None) -> list:
    return [d for d in px.index if start <= d and (end is None or d <= end)]


# ── 账本(生产内核)───────────────────────────────────────────────────────────
def _arm_books(px, hist, sig, days: list, sched: str, arm: str, tilted: bool,
               cost_bps: float | None = None) -> list[list[dict]]:
    """一条臂的各份分批各自的记账(生产 `BPM._simulate`)。`cost_bps=None` ⇒ 用生产的 10bp。"""
    from src.data.signals import beta_plus_momentum as BPM
    old = BPM.COST_BPS
    if cost_bps is not None:
        BPM.COST_BPS = float(cost_bps)
    try:
        return [BPM._simulate(px, days, hist, sig, tilted, is_sig, arm)
                for is_sig in BPM._signal_days(sched)]
    finally:
        BPM.COST_BPS = old


def _arm_total(books: list[list[dict]]) -> float:
    """一条臂的总收益。各份 NAV 的均值(生产 `compute_path` 的组合口径)。"""
    return float(np.mean([bk[-1]["nav"] for bk in books])) - 1.0


def _arm_turnover(books: list[list[dict]]) -> float:
    """累计换手 = 各份分批换手之和的均值(与 NAV 平均口径一致)。"""
    return float(np.mean([sum(float(b.get("turnover") or 0.0) for b in bk) for bk in books]))


# ── 本底:固定列序置换(本卡自己重写;与 T-477 的 v2 定义同口径)──────────────
def _permute_sig_naive(px: pd.DataFrame, hist: pd.DataFrame, sig: pd.DataFrame, days: list,
                       is_sig, perm: list) -> pd.DataFrame:
    """朴素实现(逐元素 `.at` 写回)—— 只在自检里当基准用。"""
    from src.data.signals import beta_plus_momentum as BPM
    out = sig.copy()
    for i, d in enumerate(days):
        if not (i == 0 or is_sig(d)):
            continue
        row = px.loc[d]
        elig = [s for s in px.columns if hist.at[d, s] >= BPM.MIN_HIST and pd.notna(row[s])]
        vals = [sig.at[d, s] for s in elig]
        pos = [k for k, v in enumerate(vals) if v == v]
        has = [elig[k] for k in pos]
        hasset = set(has)
        shuffled = [sig.at[d, s] for s in perm if s in hasset]
        new = list(vals)
        for k, v in zip(pos, shuffled):
            new[k] = v
        for s, v in zip(elig, new):
            out.at[d, s] = v
    return out


def _permute_sig_fast(arr: dict, days: list, is_sig, perm: list) -> pd.DataFrame:
    """向量化实现:与朴素实现逐位相同(自检里逐元素比对),但快 ~50 倍。

    `arr` = {"px": np.ndarray, "hist": np.ndarray, "sig": np.ndarray,
             "cols": list, "index": list, "col_pos": dict, "day_pos": dict}
    """
    sv = arr["sig"].copy()
    pxv, hv = arr["px"], arr["hist"]
    cols = arr["cols"]
    cpos = arr["col_pos"]
    dpos = arr["day_pos"]
    perm_pos = np.array([cpos[s] for s in perm], dtype=int)
    for i, d in enumerate(days):
        if not (i == 0 or is_sig(d)):
            continue
        ri = dpos[d]
        row = pxv[ri]
        ok = (hv[ri] >= 180) & ~np.isnan(row)
        elig_idx = np.flatnonzero(ok)
        if elig_idx.size == 0:
            continue
        vals = sv[ri, elig_idx]
        has_idx = elig_idx[~np.isnan(vals)]
        if has_idx.size < 2:
            continue
        hset = set(has_idx.tolist())
        order = [p for p in perm_pos.tolist() if p in hset]
        sv[ri, has_idx] = sv[ri, order]
    return pd.DataFrame(sv, index=arr["index"], columns=cols)


def _make_arrays(px: pd.DataFrame, hist: pd.DataFrame, sig: pd.DataFrame) -> dict:
    cols = list(px.columns)
    return {
        "px": px.to_numpy(dtype=float),
        "hist": hist.to_numpy(dtype=float),
        "sig": sig.to_numpy(dtype=float),
        "cols": cols,
        "index": list(sig.index),
        "col_pos": {s: i for i, s in enumerate(cols)},
        "day_pos": {d: i for i, d in enumerate(sig.index)},
    }


# ── 抽样(fork 并行;子进程继承父进程的 px / hist / sig)─────────────────────
_G: dict = {}


def _set_globals(arr: dict, days: list, sched: str, arm: str, tilted: bool,
                 cost_bps: float | None) -> None:
    _G.update(arr=arr, days=days, sched=sched, arm=arm, tilted=tilted, cost_bps=cost_bps)


def _draw_one(perm: list) -> tuple:
    """一次抽样:返回 (随机臂总收益, 累计换手)。本底 = 这次抽样的列序置换全程不变。"""
    from src.data.signals import beta_plus_momentum as BPM
    arr, days = _G["arr"], _G["days"]
    old = BPM.COST_BPS
    if _G["cost_bps"] is not None:
        BPM.COST_BPS = float(_G["cost_bps"])
    try:
        books = []
        for is_sig in BPM._signal_days(_G["sched"]):
            sig_j = _permute_sig_fast(arr, days, is_sig, perm)
            books.append(BPM._simulate(arr["px_df"], days, arr["hist_df"], sig_j,
                                       _G["tilted"], is_sig, _G["arm"]))
    finally:
        BPM.COST_BPS = old
    return _arm_total(books), _arm_turnover(books)


def _make_perms(cols: list, n: int, seed: int) -> list:
    """n 个列序置换(同一个 rng 连续抽,与串行等价 ⇒ 可复现)。"""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        out.append([str(s) for s in rng.permutation(np.array(list(cols), dtype=object))])
    return out


def _run_draws(perm_list: list, nproc: int) -> list:
    if nproc <= 1 or len(perm_list) <= 1:
        return [_draw_one(p) for p in perm_list]
    import multiprocessing as mp
    try:
        ctx = mp.get_context("fork")
        chunk = max(1, len(perm_list) // (nproc * 4))
        with ctx.Pool(nproc) as pool:
            return list(pool.map(_draw_one, perm_list, chunksize=chunk))
    except Exception as e:                                          # noqa: BLE001
        print(f"[t479] 并行跑不动({type(e).__name__}: {str(e)[:160]})—— 退回串行", flush=True)
        return [_draw_one(p) for p in perm_list]


# ── 读数(分位只用 apparatus)─────────────────────────────────────────────────
def _pct_and_null(actual: float | None, draws) -> dict:
    from src.data.evaluation.apparatus import percentile_of
    finite = np.asarray(list(draws), dtype=float)
    finite = finite[np.isfinite(finite)]
    return {
        "pct_vs_random": (round(float(percentile_of(actual, finite)), 4)
                          if actual is not None and finite.size else None),
        "random_p05": round(float(np.percentile(finite, 5)), 6) if finite.size else None,
        "random_p50": round(float(np.percentile(finite, 50)), 6) if finite.size else None,
        "random_p95": round(float(np.percentile(finite, 95)), 6) if finite.size else None,
        "random_mean": round(float(finite.mean()), 6) if finite.size else None,
        "actual_excess": (round(float(actual), 6) if actual is not None else None),
        "n_draws": int(finite.size),
    }


def _apparatus_guard(draws: list, n: int, seed: int, actual: float | None) -> np.ndarray:
    """零分布本身交给 apparatus 的 `null_distribution` 过一遍它的 NoOpNull 检查(零方差 / 99% 相等)。"""
    from src.data.evaluation.apparatus import null_distribution
    it = iter(draws)

    def _fn(rng):
        return float(next(it))
    return null_distribution(_fn, n, seed, actual=actual)


def _log_excess(book_total: float, bench_total: float) -> float:
    """对数口径超额 ln(1+账本) − ln(1+基准)。"""
    return float(np.log1p(book_total) - np.log1p(bench_total))


# ── 阶段 ────────────────────────────────────────────────────────────────────
async def _load_all() -> dict:
    """读价 + 准备(所有阶段共用;读一次就够)。"""
    from src.data.signals import beta_plus_momentum as BPM
    panel = tuple(BPM.panel_universe())
    # 与 T-477 同样的取数口径:起点 = 回放起点往前 HISTORY_DAYS 天
    start = (REPLAY_START - pd.Timedelta(days=BPM.HISTORY_DAYS)).date().isoformat()
    px, barred, source = await _load_px(list(panel), start, SRC_BIN)
    px, hist, sig = _prepare(px, panel)
    arr = _make_arrays(px, hist, sig)
    arr["px_df"], arr["hist_df"] = px, hist
    return {"panel": list(panel), "px": px, "hist": hist, "sig": sig, "arr": arr,
            "barred": barred, "source": source,
            "px_first": str(px.index.min().date()), "px_last": str(px.index.max().date()),
            "px_days": int(len(px.index))}


def _stage_A(ctx: dict) -> dict:
    """① 实际臂重算 + 与 T-477 核对(≤1e-4)。"""
    px, hist, sig = ctx["px"], ctx["hist"], ctx["sig"]
    out = {"stage": "A", "generated_at": datetime.now(timezone.utc).isoformat(),
           "panel": len(ctx["panel"]), "source": ctx["source"], "barred": ctx["barred"],
           "px_days": ctx["px_days"], "px_first": ctx["px_first"], "px_last": ctx["px_last"],
           "window": [str(REPLAY_START.date()), str(REPLAY_END.date())], "arms": {}}
    days = _days(px, REPLAY_START, REPLAY_END)
    ok_all = True
    for arm, bench_arm, sched, _seed in ARMS:
        bench_t = _arm_total(_arm_books(px, hist, sig, days, sched, bench_arm, False))
        act_books = _arm_books(px, hist, sig, days, sched, arm, True)
        act_t = _arm_total(act_books)
        ref = T477_REF[arm]
        d_book = abs(act_t - ref["book_total"])
        d_bench = abs(bench_t - ref["benchmark_total"])
        ok = d_book <= 1e-4 and d_bench <= 1e-4
        ok_all = ok_all and ok
        out["arms"][arm] = {
            "sched": sched,
            "book_total": round(act_t, 6), "benchmark_total": round(bench_t, 6),
            "t477_book_total": ref["book_total"], "t477_benchmark_total": ref["benchmark_total"],
            "abs_diff_book": float(f"{d_book:.3e}"), "abs_diff_benchmark": float(f"{d_bench:.3e}"),
            "within_1e-4": bool(ok),
            "actual_excess_diff": round(act_t - bench_t, 6),
            "actual_excess_log": round(_log_excess(act_t, bench_t), 6),
            "turnover_real": round(_arm_turnover(act_books), 6),
            "n_days": len(days),
        }
        print(f"[t479] A {arm}: 账本 {act_t:.6f}(T-477 {ref['book_total']},Δ={d_book:.2e}) "
              f"基准 {bench_t:.6f}(T-477 {ref['benchmark_total']},Δ={d_bench:.2e})", flush=True)
    out["all_within_1e-4"] = bool(ok_all)
    return out


def _stage_window(ctx: dict, arm: str, bench_arm: str, sched: str, seed: int, n: int,
                  start: pd.Timestamp, end: pd.Timestamp, tag: str,
                  cost_bps: float | None = None) -> dict:
    """一个窗口的抽样:② 总收益差口径 + ③ 对数口径 + 换手 gap。"""
    px, hist, sig = ctx["px"], ctx["hist"], ctx["sig"]
    days = _days(px, start, end)
    bench_t = _arm_total(_arm_books(px, hist, sig, days, sched, bench_arm, False, cost_bps))
    act_books = _arm_books(px, hist, sig, days, sched, arm, True, cost_bps)
    act_t = _arm_total(act_books)
    turns_real = _arm_turnover(act_books)
    perms = _make_perms(list(px.columns), n, seed)
    _set_globals(ctx["arr"], days, sched, arm, True, cost_bps)
    t0 = time.time()
    res = _run_draws(perms, int(os.environ.get("T479_NPROC", "8")))
    elapsed = time.time() - t0
    nulls = [r[0] for r in res]
    turns = [r[1] for r in res]
    diffs = [x - bench_t for x in nulls]
    logs = [float(np.log1p(x) - np.log1p(bench_t)) for x in nulls]
    actual_diff = act_t - bench_t
    actual_log = _log_excess(act_t, bench_t)
    guard_diff = _apparatus_guard(diffs, n, seed, actual_diff)
    guard_log = _apparatus_guard(logs, n, seed, actual_log)
    st_diff = _pct_and_null(actual_diff, guard_diff)
    st_log = _pct_and_null(actual_log, guard_log)
    tn = float(np.mean(turns)) if turns else None
    return {
        "tag": tag, "arm": arm, "bench_arm": bench_arm, "sched": sched,
        "window": [str(start.date()), str(end.date())], "n_days": len(days),
        "n": n, "seed": seed, "cost_bps": (cost_bps if cost_bps is not None else 10.0),
        "book_total": round(act_t, 6), "benchmark_total": round(bench_t, 6),
        "diff": st_diff, "log": st_log,
        "turnover_real": round(turns_real, 6),
        "turnover_null_mean": (round(tn, 6) if tn is not None else None),
        "turnover_gap": (round(abs(tn - turns_real) / turns_real, 6) if (tn and turns_real > 0) else None),
        "elapsed_s": round(elapsed, 1),
    }


def _stage_years(ctx: dict, arm: str, bench_arm: str, sched: str, perms: list) -> dict:
    """④ 分日历年:同一批抽样切片(同一批 perm),每年各自归一起算。"""
    px, hist, sig = ctx["px"], ctx["hist"], ctx["sig"]
    out = {}
    for year, ys, ye in YEAR_WINDOWS:
        days = _days(px, ys, ye)
        if len(days) < 2:
            continue
        bench_t = _arm_total(_arm_books(px, hist, sig, days, sched, bench_arm, False))
        act_t = _arm_total(_arm_books(px, hist, sig, days, sched, arm, True))
        _set_globals(ctx["arr"], days, sched, arm, True, None)
        res = _run_draws(perms, int(os.environ.get("T479_NPROC", "8")))
        nulls = [r[0] for r in res]
        diffs = [x - bench_t for x in nulls]
        logs = [float(np.log1p(x) - np.log1p(bench_t)) for x in nulls]
        actual_diff = act_t - bench_t
        actual_log = _log_excess(act_t, bench_t)
        st_diff = _pct_and_null(actual_diff, _apparatus_guard(diffs, len(diffs), 4791, actual_diff))
        st_log = _pct_and_null(actual_log, _apparatus_guard(logs, len(logs), 4792, actual_log))
        out[str(year)] = {
            "window": [str(ys.date()), str(ye.date())], "n_days": len(days),
            "book_total": round(act_t, 6), "benchmark_total": round(bench_t, 6),
            "actual_excess_log": round(actual_log, 6), "actual_excess_diff": round(actual_diff, 6),
            "diff": st_diff, "log": st_log,
        }
        print(f"[t479] D {arm} {year}: log超额 {actual_log:+.4f} 分位 {st_log['pct_vs_random']}", flush=True)
    return out


def _eligible_at(px: pd.DataFrame, hist: pd.DataFrame, sig: pd.DataFrame, d: pd.Timestamp) -> dict:
    """某一天:合格币个数 / 有分数个数 / 合格币列表。"""
    row = px.loc[d]
    elig = [s for s in px.columns if hist.at[d, s] >= 180 and pd.notna(row[s])]
    has = [s for s in elig if pd.notna(sig.at[d, s])]
    return {"day": str(d.date()), "n_eligible": len(elig), "n_with_score": len(has),
            "eligible": sorted(elig)}


def _first_start(ctx: dict, min_n: int = EARLY_MIN_COINS) -> tuple:
    """面板里第一个「合格且有分 ≥ min_n 个币」的日子(⑦ 的起点,Seth 12-08 退回第 1 条)。

    合格 = 历史 ≥ MIN_HIST 天且当天有真实收盘;有分 = 该日有 combo_signal_60 的分。
    """
    from src.data.signals import beta_plus_momentum as BPM
    px, hist, sig = ctx["px"], ctx["hist"], ctx["sig"]
    for d in px.index:
        row = px.loc[d]
        elig = [s for s in px.columns if hist.at[d, s] >= BPM.MIN_HIST and pd.notna(row[s])]
        has = [s for s in elig if pd.notna(sig.at[d, s])]
        if len(has) >= min_n:
            info = {"day": str(d.date()), "n_eligible": len(elig), "n_with_score": len(has),
                    "eligible": sorted(elig), "with_score": sorted(has),
                    "threshold": min_n}
            print(f"[t479] ⑦ 起点 {d.date()}:合格 {len(elig)} 个币 / 有分 {len(has)} 个", flush=True)
            return d, info
    raise SystemExit(f"面板里找不到「合格且有分 ≥ {min_n} 个币」的日子 —— ⑦ 无起点。")


# ── 主流程 ──────────────────────────────────────────────────────────────────
async def run(stages: str, nproc: int) -> dict:
    os.environ["T479_NPROC"] = str(nproc)
    out_dir = _out_dir()
    print(f"[t479] 中间产物:{out_dir}", flush=True)
    ctx = await _load_all()
    print(f"[t479] 面板 {len(ctx['panel'])} 币 · px {ctx['px_first']} → {ctx['px_last']}"
          f"({ctx['px_days']} 天) · source {ctx['source']}", flush=True)
    want = [s.strip().upper() for s in stages.split(",") if s.strip()]

    def _have(stage: str) -> bool:
        return (out_dir / f"stage_{stage}.json").exists()

    def _save(stage: str, payload: dict) -> None:
        (out_dir / f"stage_{stage}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[t479] 阶段 {stage} 落盘 → {out_dir}/stage_{stage}.json", flush=True)

    # A:① 核对(对不上就停)
    if "A" in want:
        a = _stage_A(ctx)
        _save("A", a)
        if not a["all_within_1e-4"]:
            print("[t479] ① 对不上 T-477(>1e-4)—— 按卡停在这里,先报差。", flush=True)
            return {"stopped": "A", "stage_A": a}

    # B / C:②③ 主窗口两臂各 500 次
    perms: dict = {}
    for stage, (arm, bench_arm, sched, seed) in zip(("B", "C"), ARMS):
        if stage not in want:
            continue
        if _have(stage):
            print(f"[t479] 阶段 {stage} 已有产物,跳过(不重跑)", flush=True)
            perms[stage] = json.loads((out_dir / f"perms_{stage}.json").read_text(encoding="utf-8"))
            continue
        res = _stage_window(ctx, arm, bench_arm, sched, seed, N_DRAWS, REPLAY_START, REPLAY_END, stage)
        _save(stage, res)
        (out_dir / f"perms_{stage}.json").write_text(
            json.dumps(_make_perms(list(ctx["px"].columns), N_DRAWS, seed), ensure_ascii=False),
            encoding="utf-8")
        perms[stage] = _make_perms(list(ctx["px"].columns), N_DRAWS, seed)
        print(f"[t479] {stage} {arm}: 分位(差) {res['diff']['pct_vs_random']} "
              f"分位(log) {res['log']['pct_vs_random']} 用时 {res['elapsed_s']}s", flush=True)

    # D:④ 分年(同一批抽样切片,不重抽)
    if "D" in want:
        payload = {"stage": "D", "generated_at": datetime.now(timezone.utc).isoformat(), "arms": {}}
        for stage, (arm, bench_arm, sched, seed) in zip(("B", "C"), ARMS):
            if stage not in perms:
                print(f"[t479] D 缺 {stage} 的抽样,跳过 {arm}", flush=True)
                continue
            payload["arms"][arm] = _stage_years(ctx, arm, bench_arm, sched, perms[stage])
        _save("D", payload)

    # E:⑤ 去掉 2021(重新起算)
    if "E" in want:
        payload = {"stage": "E", "generated_at": datetime.now(timezone.utc).isoformat(), "arms": {}}
        for arm, bench_arm, sched, seed in ARMS:
            payload["arms"][arm] = _stage_window(
                ctx, arm, bench_arm, sched, seed, N_DRAWS, NO2021_START, REPLAY_END, "E")
            print(f"[t479] E {arm}: 分位(差) {payload['arms'][arm]['diff']['pct_vs_random']} "
                  f"分位(log) {payload['arms'][arm]['log']['pct_vs_random']}", flush=True)
        _save("E", payload)

    # F:⑥ 0 成本对照
    if "F" in want:
        payload = {"stage": "F", "generated_at": datetime.now(timezone.utc).isoformat(), "arms": {}}
        for arm, bench_arm, sched, seed in ARMS:
            payload["arms"][arm] = _stage_window(
                ctx, arm, bench_arm, sched, seed, N_DRAWS, REPLAY_START, REPLAY_END, "F", cost_bps=0.0)
            print(f"[t479] F {arm}(0 成本): 随机中位 {payload['arms'][arm]['diff']['random_p50']}",
                  flush=True)
        _save("F", payload)

    # G:⑦ 更早一段(2020-12-31 起),只描述
    # ⚠ 作废(Seth 12-08 退回第 1 条):这个窗口只是把 ② 挪了一天,不是「更早一段」。
    # 保留代码只为复现旧读数;报告 ⑦ 用 G2(真正的更早一段)。
    if "G" in want:
        payload = {"stage": "G", "generated_at": datetime.now(timezone.utc).isoformat(), "arms": {}}
        for arm, bench_arm, sched, seed in ARMS:
            res = _stage_window(ctx, arm, bench_arm, sched, seed, N_DRAWS_EARLY,
                                EARLY_START, REPLAY_END, "G")
            payload["arms"][arm] = res
        payload["eligible_at_start"] = _eligible_at(ctx["px"], ctx["hist"], ctx["sig"], EARLY_START)
        payload["px_first"] = ctx["px_first"]
        payload["superseded_by"] = "G2"
        payload["superseded_note"] = ("作废:窗口只是把 ② 挪了一天,不是更早一段;"
                                      "见 §Seth-1208l 第 1 条。")
        _save("G", payload)

    # G2:⑦ 更早一段(第一个「合格且有分 ≥ 8 个币」的日子 → 2020-12-31),100 次,只描述
    if "G2" in want:
        payload = {"stage": "G2", "generated_at": datetime.now(timezone.utc).isoformat(), "arms": {}}
        start2, info = _first_start(ctx, EARLY_MIN_COINS)
        payload["start"] = str(start2.date())
        payload["end"] = str(EARLY_START.date())
        payload["min_coins"] = EARLY_MIN_COINS
        payload["eligible_at_start"] = info
        payload["px_first"] = ctx["px_first"]
        for arm, bench_arm, sched, seed in ARMS:
            payload["arms"][arm] = _stage_window(ctx, arm, bench_arm, sched, seed, N_DRAWS_EARLY,
                                                 start2, EARLY_START, "G2")
        _save("G2", payload)

    print("[t479] 全部指定阶段完成", flush=True)
    return {"ok": True, "out_dir": str(out_dir)}


def merge() -> dict:
    """把阶段产物合并成最终 JSON(卡上的交付路径)。"""
    out_dir = _out_dir()
    rep: dict = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "card": "T-479",
        "null_version": "固定列序置换(每次抽样一个置换、7 份分批共用、全程不变;与 T-477 v2 同口径,本卡独立重写)",
        "n_draws": N_DRAWS, "seeds": {"momentum_60d_w": SEED_W, "momentum_60d_m": SEED_M},
        "windows": {"replay": [str(REPLAY_START.date()), str(REPLAY_END.date())],
                    "no_2021": [str(NO2021_START.date()), str(REPLAY_END.date())],
                    "early": [str(EARLY_START.date()), str(REPLAY_END.date())]},
        "t477_reference": T477_REF,
        "verdict": VERDICT_TEXT,
        "stages": {},
    }
    for stage in ("A", "B", "C", "D", "E", "F", "G", "G2"):
        p = out_dir / f"stage_{stage}.json"
        if p.exists():
            rep["stages"][stage] = json.loads(p.read_text(encoding="utf-8"))
    # 旧 G(2020-12-31 → 2026-12-07)作废:方向反了,只把 ② 挪了一天(§Seth-1208l 第 1 条)
    if "G" in rep["stages"]:
        rep["stages"]["G"]["superseded_by"] = "G2"
        rep["stages"]["G"]["superseded_note"] = ("作废:窗口只是把 ② 挪了一天,不是更早一段;"
                                                 "报告 ⑦ 用 G2。")
    if "G2" in rep["stages"]:
        rep["windows"]["early2"] = [rep["stages"]["G2"].get("start"),
                                    rep["stages"]["G2"].get("end")]
    rep["verdict"] = _verdict(rep)
    FINAL_JSON.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[t479] 最终 JSON → {FINAL_JSON}", flush=True)
    print(json.dumps(rep["verdict"], ensure_ascii=False, indent=1), flush=True)
    return rep


VERDICT_TEXT = {
    "rules": "②③ 两臂都 ≥ 0.95 且 ⑤ 两臂都 ≥ 0.90 ⇒「过了随机本底(已复核)」;"
             "②③ 过而 ⑤ 不过 ⇒「过了,但集中在 2021 一年」;"
             "② 或 ③ 任一臂 < 0.95 ⇒「复核不同意」",
    "note": "⑤ 的判语口径 = 总收益差口径(与 ② 同);对数口径同时报出。",
}


def _verdict(rep: dict) -> dict:
    """判语(规则写死,只按读数套)。"""
    st = rep.get("stages", {})
    arms = {}
    for arm in ("momentum_60d_w", "momentum_60d_m"):
        b = st.get("B" if arm == "momentum_60d_w" else "C", {}).get("diff", {}).get("pct_vs_random")
        c = st.get("B" if arm == "momentum_60d_w" else "C", {}).get("log", {}).get("pct_vs_random")
        e = st.get("E", {}).get("arms", {}).get(arm, {}).get("diff", {}).get("pct_vs_random")
        arms[arm] = {"pct_diff_2": b, "pct_log_3": c, "pct_no2021_5": e}
    vals2 = [v["pct_diff_2"] for v in arms.values() if v["pct_diff_2"] is not None]
    vals3 = [v["pct_log_3"] for v in arms.values() if v["pct_log_3"] is not None]
    vals5 = [v["pct_no2021_5"] for v in arms.values() if v["pct_no2021_5"] is not None]
    if len(vals2) < 2 or len(vals3) < 2:
        return {"verdict": "读数不全(还没跑完)", "arms": arms}
    ok2 = min(vals2) >= 0.95
    ok3 = min(vals3) >= 0.95
    if (not ok2) or (not ok3):
        text = "复核不同意"
    elif len(vals5) == 2 and min(vals5) >= 0.90:
        text = "过了随机本底(已复核)"
    else:
        text = "过了,但集中在 2021 一年"
    return {"verdict": text, "arms": arms, "pass_2": ok2, "pass_3": ok3,
            "pass_5": (min(vals5) >= 0.90) if len(vals5) == 2 else None,
            "rules": VERDICT_TEXT["rules"]}


def selftest() -> dict:
    """自检:① 向量化置换与朴素置换逐位相同;② 置换真的换了分(不是恒等)。"""
    rng = np.random.default_rng(7)
    idx = pd.date_range("2021-01-01", periods=400, freq="D")
    cols = [f"C{i}" for i in range(12)]
    pxv = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, size=(400, 12)), axis=0))
    px = pd.DataFrame(pxv, index=idx, columns=cols)
    px.iloc[5:9, 3] = np.nan
    hist = px.notna().cumsum()
    from src.data.signals import beta_plus_momentum as BPM
    sig = BPM.combo_signal_60(px.ffill())
    arr = _make_arrays(px, hist, sig)
    arr["px_df"], arr["hist_df"] = px, hist
    days = [d for d in idx]
    is_sig = BPM._signal_days("W7")[0]
    perm = [str(s) for s in rng.permutation(np.array(cols, dtype=object))]
    naive = _permute_sig_naive(px, hist, sig, days, is_sig, perm)
    fast = _permute_sig_fast(arr, days, is_sig, perm)
    a = naive.to_numpy(dtype=float)
    b = fast.to_numpy(dtype=float)
    same = bool(((a == b) | (np.isnan(a) & np.isnan(b))).all())      # NaN 位置也要逐位相同
    o = sig.to_numpy(dtype=float)
    changed = int((((a != o) & ~np.isnan(a)) | ((np.isnan(a) != np.isnan(o)))).sum())
    # 生产权重自检:tilt_targets 只做多、合计 1
    x = sig.loc[days[200], [c for c in cols if pd.notna(sig.loc[days[200], c])]]
    w = BPM.tilt_targets(x, BPM.K)
    w_ok = bool((w >= 0).all() and abs(float(w.sum()) - 1.0) < 1e-12)
    out = {"fast_equals_naive": same, "n_cells_changed": changed, "weights_long_only_sum1": w_ok,
           "n_eligible_day200": int((hist.loc[days[200]] >= BPM.MIN_HIST).sum()),
           "all_ok": bool(same and changed > 0 and w_ok)}
    print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true", help="跑读数")
    ap.add_argument("--selftest", action="store_true", help="自检(合成数据)")
    ap.add_argument("--merge", action="store_true", help="合并阶段产物 → 最终 JSON")
    ap.add_argument("--stages", default="A,B,C,D,E,F,G,G2", help="要跑的阶段")
    ap.add_argument("--nproc", type=int, default=8, help="并行进程数(fork)")
    args = ap.parse_args()
    if args.selftest:
        selftest()
        return 0
    if args.merge:
        merge()
        return 0
    if args.run:
        asyncio.run(run(args.stages, args.nproc))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
