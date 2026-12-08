"""T-480 —— β+ 60 日随机本底再紧一档:BTC 保留自己的分、只在其余合格币之间置换。

**问题 0(先于读数)**:这落在名册里 β+ 60 日两本 ② 账(momentum_60d_w / momentum_60d_m)的
「随机本底复核」层 —— 账在名册里,本卡只加一把尺,不建新仓、不改任何生产表、不改规则。
读的是**反射**(价格排名的动量分)⇒ 按 0b 它只是 ② 账的一个执行细节的尺子,不是新的来源;
不是「回测挑规则机器」(0c):规则、k、合格集、分批、成本、基准臂全部冻结,本卡只换**零假设**。

**T-479 的本底把两件事混在一起**:置换把 BTC 的分也换走了 ⇒ 随机臂的 BTC 配多少是随机的。
于是「实际臂比随机臂好」里有一部分只是「BTC 配多少」的成分(会挑 ≠ BTC 配多少)。
T-480 的本底:**BTC 保留自己的分,只在其余当天合格且有分的币之间换分** ——
其余币的分数**多重集不变** ⇒ BTC 的截面排名不变 ⇒ BTC 的目标权重逐位不变 ⇒
零分布里只剩「会不会挑」这一件东西。

口径(卡上写死):
    ① 实际臂重算与 T-479 的 stage A 相差 ≤ 1e-6(周 4.179480 / 1.666761,月 4.800302 / 1.765319),
       对不上先报差在哪、停。
    ② BTC 权重对齐的实测:随机臂与实际臂的 BTC 目标权重逐日最大绝对差与均值差(预期 ≈ 0)。
    ③ 整窗 2021-01-01 → 2026-12-07:两臂 pct_vs_random(总收益差口径 + 对数口径)、
       随机 p05 / p50 / p95、换手 gap。
    ④ 2022-01-01 起重新起算的同样四个数。
    ⑤ 与 T-479 同窗读数并排(分位、随机 p50),写清差了多少。
    ⑥ 自检(合成数据,都要能失败):零信号世界(分数与收益独立)每臂 40 个种子,
       分位对均匀分布 KS p > 0.05 且 ≥ 0.95 的种子 ≤ 5 个;埋了信号的 ≥ 0.95;换手 gap ≤ 20%。

判语(跑之前写死):
    ③④ 的对数口径两臂都 ≥ 0.95 ⇒「BTC 权重对齐后仍过随机本底」
    ③ 过而 ④ 任一臂 < 0.90 ⇒「过了,但集中在 2021 一年」
    ③ 任一臂 < 0.95 ⇒「对齐 BTC 权重后未过 —— T-479 的分位里有 BTC 权重的成分」

不 import lane-b 的 t477 脚本;可以 import 自己的 t479_beta60_null_recheck.py(读价、准备、
账本辅助、抽样、读数辅助都从那里拿)。账本走生产函数(`combo_signal_60` / `tilt_targets` /
`_simulate`),读价只走 `read_panel`。零分布 / 分位只用 `src/data/evaluation/apparatus.py`。
**不写任何生产表。**

用法:
    python3 docs/research/t480_beta60_btc_aligned_null.py --selftest
    python3 docs/research/t480_beta60_btc_aligned_null.py --run --stages A,B,C,E,F,S --nproc 8
    python3 docs/research/t480_beta60_btc_aligned_null.py --merge
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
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

# 自己的 T-479 脚本(卡上允许;不 import lane-b 的 t477)
_spec = importlib.util.spec_from_file_location("t479_beta60_null_recheck",
                                                HERE / "t479_beta60_null_recheck.py")
t479 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(t479)

from src.data.signals import beta_plus_momentum as BPM            # noqa: E402

HOUSE_RULES = {
    "layer": "pod:名册里 β+ 60 日两本 ② 账(momentum_60d_w / momentum_60d_m)的随机本底复核 —— "
             "账在名册里,本卡只加一把尺,不建新仓、不改任何生产表、不改任何规则",
    "ruler": "cycle_report 成绩单(对 ① 的 ln 超额、回本时间)—— 判据沿用 T-477/S-975/T-479:回放 pct_vs_random ≥ 0.95",
    "uses": ["CYCLE"],
    "rulings": {
        "① 只做多现货": "碰到但不改:两本账都只做多(tilt_targets clip(lower=0) 后归一);"
                        "本底只把当天的信号在**其余合格币**之间打乱,不改多空方向",
        "条件 = 盯不是单": "碰到 ⇒ 回放里信号 = 建仓(只为与生产同尺比);前向换规则要 Jazz 点头,⓪ 仍是动手的那一层",
        "空单是票、要 ⓪ 签名": "没碰:两本账都只做多,没有空头",
        "不提前止盈": "没碰:两本账都没有出场 / 止盈规则(只调权重)",
        "200 日线是红旗线": "没碰:本卡只做随机本底,不碰 200 日线;回看窗口全部 ≤ 60 天(生产 60 日臂)",
    },
    "varies": {
        "β+ 动量分的随机本底": "T-480:**BTC 保留自己的分**(不参与置换),只在其余当天合格且有分的币之间换分;"
                               "其余币的分数多重集不变 ⇒ BTC 排名不变 ⇒ BTC 目标权重逐位不变;"
                               "每次抽样一个列序置换、全程不变;回看 / k / 分批 / 成本 / 基准臂不动",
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
NO2021_START = pd.Timestamp("2022-01-01")
N_DRAWS = 500                 # 每臂 500 次(卡上写死)
SEED_W, SEED_M = 4801, 4802   # 周频 / 月频(卡上写死)
ANCHOR = "BTC"                # 保留自己的分的那个币
TOL_REF = 1e-6                # ① 与 T-479 stage A 的允许差
ARMS = (("momentum_60d_w", "panel_hold_60_w", "W7", SEED_W),
        ("momentum_60d_m", "panel_hold_60_m", "M", SEED_M))
#: T-479 stage A 的实际臂读数(① 的对照基准)
T479_REF = {
    "momentum_60d_w": {"book_total": 4.179480, "benchmark_total": 1.666761},
    "momentum_60d_m": {"book_total": 4.800302, "benchmark_total": 1.765319},
}
#: ② 的生产函数(tilt_targets)逐日核对只在抽样里的前 N 个上做(其余用秩核对,见 _draw_one)
TGT_CHECK_DRAWS = 50

# ⑥ 自检的合成世界
ST_COINS = 10
ST_HIST = 180                 # 历史期(≥ MIN_HIST,过门)
ST_TRADE = 120                # 交易日
ST_DRAWS = 60                 # 每个种子的零分布抽样数
ST_SEEDS = 40                 # 每臂 40 个种子
ST_PLANTED_SEEDS = 12
ST_TURNOVER_GAP_MAX = 0.20

_OUT_CANDIDATES = (Path("/Volumes/CometCloudAI/cometcloud-local/research/t480"), HERE / "_t480_out")
FINAL_JSON = HERE / "T-480_beta60_btc_aligned_null_results.json"
T479_JSON = HERE / "T-479_beta60_null_recheck_results.json"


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


# ── 本底:BTC 锚定的固定列序置换(本卡自己写)────────────────────────────────
def _permute_sig_anchored(arr: dict, days: list, is_sig, perm: list) -> np.ndarray:
    """BTC 保留自己的分;其余当天合格且有分的币之间换分(其余币的分数多重集不变)。

    与 T-479 的差别只有一处:BTC 不参与置换。列序置换的语义与 T-479 相同 ——
    「当天合格且有分的币按列顺序排,第 k 个拿置换后第 k 个合格币的分」。
    """
    sv = arr["sig"].copy()
    pxv, hv = arr["px"], arr["hist"]
    cpos, dpos = arr["col_pos"], arr["day_pos"]
    perm_pos = np.array([cpos[s] for s in perm], dtype=int)
    btc = arr["btc_pos"]
    for i, d in enumerate(days):
        if not (i == 0 or is_sig(d)):
            continue
        ri = dpos[d]
        row = pxv[ri]
        ok = (hv[ri] >= BPM.MIN_HIST) & ~np.isnan(row)
        elig_idx = np.flatnonzero(ok)
        if elig_idx.size == 0:
            continue
        vals = sv[ri, elig_idx]
        has_idx = elig_idx[~np.isnan(vals)]
        if has_idx.size < 2:
            continue
        others = has_idx[has_idx != btc]          # ← BTC 保留自己的分
        if others.size < 2:
            continue
        otherset = set(others.tolist())
        order = [p for p in perm_pos.tolist() if p in otherset]
        sv[ri, others] = sv[ri, order]
    return sv


def _permute_sig_anchored_naive(px: pd.DataFrame, hist: pd.DataFrame, sig: pd.DataFrame,
                                days: list, is_sig, perm: list) -> pd.DataFrame:
    """朴素实现(逐元素写回)—— 只在自检里当基准用。"""
    out = sig.copy()
    btc = ANCHOR
    for i, d in enumerate(days):
        if not (i == 0 or is_sig(d)):
            continue
        row = px.loc[d]
        elig = [s for s in px.columns if hist.at[d, s] >= BPM.MIN_HIST and pd.notna(row[s])]
        vals = [sig.at[d, s] for s in elig]
        pos = [k for k, v in enumerate(vals) if v == v]
        has = [elig[k] for k in pos]
        hasset = set(has)
        others = [s for s in has if s != btc]
        shuffled = [sig.at[d, s] for s in perm if s in others]
        new = list(vals)
        others_pos = [k for k, s in zip(pos, has) if s != btc]
        for k, v in zip(others_pos, shuffled):
            new[k] = v
        for s, v in zip(elig, new):
            out.at[d, s] = v
    return out


def _avg_ranks(vals: np.ndarray) -> np.ndarray:
    """1-based 平均秩(与 pandas `rank(method='average')` 逐位相同)。"""
    uniq, inv, counts = np.unique(vals, return_inverse=True, return_counts=True)
    starts = np.concatenate(([0], np.cumsum(counts)[:-1]))
    avg_by_group = starts + (counts + 1) / 2.0
    return avg_by_group[inv]


# ── 抽样(fork 并行)────────────────────────────────────────────────────────
_G: dict = {}


def _set_globals(arr: dict, days: list, sched: str, arm: str, tilted: bool,
                 actual_tgt: list, actual_rank: list, sig_days: list,
                 actual_held: list, do_tgt: bool) -> None:
    _G.update(arr=arr, days=days, sched=sched, arm=arm, tilted=tilted,
              actual_tgt=actual_tgt, actual_rank=actual_rank, sig_days=sig_days,
              actual_held=actual_held, do_tgt=do_tgt)


def _draw_one(perm: list) -> tuple:
    """一次抽样:返回 (总收益, 累计换手, ② 的三组核对数)。"""
    arr, days = _G["arr"], _G["days"]
    btc = arr["btc_pos"]
    btc_col = arr["cols"][btc]
    books = []
    n_rank, n_rank_bad = 0, 0
    tgt_max, tgt_sum, tgt_n = 0.0, 0.0, 0
    for k, is_sig in enumerate(BPM._signal_days(_G["sched"])):
        sv = _permute_sig_anchored(arr, days, is_sig, perm)
        sig_df = pd.DataFrame(sv, index=arr["index"], columns=arr["cols"])
        for d in (_G["sig_days"][k] if k < len(_G["sig_days"]) else []):
            has_idx = _G["has_idx"].get(d)
            if has_idx is None or has_idx.size < 2 or btc not in has_idx:
                continue
            ri = arr["day_pos"][d]
            r_null = float(_avg_ranks(sv[ri][has_idx])[list(has_idx).index(btc)])
            r_act = _G["actual_rank"][k][d]
            n_rank += 1
            if r_null != r_act:
                n_rank_bad += 1
            if _G["do_tgt"]:
                elig = _G["elig_by_day"].get(d, [])
                w = BPM.tilt_targets(sig_df.loc[d, elig], BPM.K)
                diff = abs(float(w.get(btc_col, 0.0)) - _G["actual_tgt"][k][d])
                tgt_max = max(tgt_max, diff)
                tgt_sum += diff
                tgt_n += 1
        books.append(BPM._simulate(arr["px_df"], days, arr["hist_df"], sig_df,
                                   _G["tilted"], is_sig, _G["arm"]))
    # 持仓里的 BTC 权重(漂移造成的差别;不是目标权重)
    navs = [bk[-1]["nav"] for bk in books]
    tot = sum(navs)
    held_max, held_sum, held_n = 0.0, 0.0, 0
    for i, d in enumerate(days):
        wsum = 0.0
        for bk, nav in zip(books, navs):
            wsum += float(bk[i]["w"].get(btc_col, 0.0)) * nav / tot
        diff = abs(wsum - _G["actual_held"][i])
        held_max = max(held_max, diff)
        held_sum += diff
        held_n += 1
    return (t479._arm_total(books), t479._arm_turnover(books),
            n_rank, n_rank_bad, tgt_max, tgt_sum, tgt_n, held_max, held_sum, held_n)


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
        print(f"[t480] 并行跑不动({type(e).__name__}: {str(e)[:160]})—— 退回串行", flush=True)
        return [_draw_one(p) for p in perm_list]


# ── 每窗的准备:合格集 / 信号日 / 实际臂的 BTC 目标权重与持仓权重 ──────────────
def _prep_window(px: pd.DataFrame, hist: pd.DataFrame, sig: pd.DataFrame,
                 days: list, sched: str, arm: str) -> dict:
    """把一个窗口的静态量算好(与置换无关的部分)。"""
    btc_col = ANCHOR
    elig_by_day: dict = {}
    has_by_day: dict = {}
    has_idx: dict = {}
    for d in days:
        row = px.loc[d]
        elig = [s for s in px.columns if hist.at[d, s] >= BPM.MIN_HIST and pd.notna(row[s])]
        elig_by_day[d] = elig
        x = sig.loc[d, elig]
        has = [s for s in elig if pd.notna(sig.at[d, s])]
        if has:
            has_by_day[d] = has
            has_idx[d] = np.array([px.columns.get_loc(s) for s in has], dtype=int)
    sig_days, actual_tgt, actual_rank = [], [], []
    for is_sig in BPM._signal_days(sched):
        sdays = [d for i, d in enumerate(days) if i == 0 or is_sig(d)]
        sig_days.append(sdays)
        tg, rk = {}, {}
        for d in sdays:
            elig = elig_by_day.get(d, [])
            x = sig.loc[d, elig]
            w = BPM.tilt_targets(x, BPM.K)
            tg[d] = float(w.get(btc_col, 0.0))
            # 实际臂里 BTC 的平均秩(与 _draw_one 里随机臂的算法同一条:
            # 在「当天合格且有分」的币上取平均秩,再取 BTC 的位置)
            has = has_by_day.get(d, [])
            if len(has) >= 2 and btc_col in has:
                pos = has.index(btc_col)
                rk[d] = float(_avg_ranks(sig.loc[d, has].to_numpy(dtype=float))[pos])
        actual_tgt.append(tg)
        actual_rank.append(rk)
    # 实际臂的持仓 BTC 权重(逐日,各份按 NAV 加权)
    books = t479._arm_books(px, hist, sig, days, sched, arm, True)
    held = _held_btc(books, days, btc_col)
    return {"elig_by_day": elig_by_day, "has_idx": has_idx, "sig_days": sig_days,
            "actual_tgt": actual_tgt, "actual_rank": actual_rank, "actual_held": held}


def _held_btc(books: list, days: list, btc_col: str) -> list:
    """逐日的持仓 BTC 权重(各份按 NAV 加权;与生产 compute_path 的合并口径同形)。"""
    navs = [bk[-1]["nav"] for bk in books]
    tot = sum(navs)
    out = []
    for i in range(len(days)):
        wsum = 0.0
        for bk, nav in zip(books, navs):
            wsum += float(bk[i]["w"].get(btc_col, 0.0)) * nav / tot
        out.append(wsum)
    return out


# ── 阶段 ────────────────────────────────────────────────────────────────────
async def _load_all() -> dict:
    """读价 + 准备(与 T-479 同口径)。"""
    panel = tuple(BPM.panel_universe())
    start = (REPLAY_START - pd.Timedelta(days=BPM.HISTORY_DAYS)).date().isoformat()
    px, barred, source = await t479._load_px(list(panel), start, SRC_BIN)
    px, hist, sig = t479._prepare(px, panel)
    arr = t479._make_arrays(px, hist, sig)
    arr["px_df"], arr["hist_df"] = px, hist
    if ANCHOR not in arr["cols"]:
        raise SystemExit(f"面板里没有 {ANCHOR} —— 本底的锚点没了,停。")
    arr["btc_pos"] = arr["cols"].index(ANCHOR)
    return {"panel": list(panel), "px": px, "hist": hist, "sig": sig, "arr": arr,
            "barred": barred, "source": source,
            "px_first": str(px.index.min().date()), "px_last": str(px.index.max().date()),
            "px_days": int(len(px.index))}


def _stage_A(ctx: dict) -> dict:
    """① 实际臂重算 + 与 T-479 的 stage A 核对(≤ 1e-6)。"""
    px, hist, sig = ctx["px"], ctx["hist"], ctx["sig"]
    out = {"stage": "A", "generated_at": datetime.now(timezone.utc).isoformat(),
           "panel": len(ctx["panel"]), "source": ctx["source"], "barred": ctx["barred"],
           "px_days": ctx["px_days"], "px_first": ctx["px_first"], "px_last": ctx["px_last"],
           "window": [str(REPLAY_START.date()), str(REPLAY_END.date())], "arms": {}}
    days = t479._days(px, REPLAY_START, REPLAY_END)
    ok_all = True
    for arm, bench_arm, sched, _seed in ARMS:
        bench_t = t479._arm_total(t479._arm_books(px, hist, sig, days, sched, bench_arm, False))
        act_t = t479._arm_total(t479._arm_books(px, hist, sig, days, sched, arm, True))
        ref = T479_REF[arm]
        d_book = abs(act_t - ref["book_total"])
        d_bench = abs(bench_t - ref["benchmark_total"])
        ok = d_book <= TOL_REF and d_bench <= TOL_REF
        ok_all = ok_all and ok
        out["arms"][arm] = {
            "sched": sched,
            "book_total": round(act_t, 6), "benchmark_total": round(bench_t, 6),
            "t479_book_total": ref["book_total"], "t479_benchmark_total": ref["benchmark_total"],
            "abs_diff_book": float(f"{d_book:.3e}"), "abs_diff_benchmark": float(f"{d_bench:.3e}"),
            "within_1e-6": bool(ok),
            "actual_excess_diff": round(act_t - bench_t, 6),
            "actual_excess_log": round(t479._log_excess(act_t, bench_t), 6),
            "turnover_real": round(t479._arm_turnover(
                t479._arm_books(px, hist, sig, days, sched, arm, True)), 6),
            "n_days": len(days),
        }
        print(f"[t480] A {arm}: 账本 {act_t:.6f}(T-479 {ref['book_total']},Δ={d_book:.2e}) "
              f"基准 {bench_t:.6f}(T-479 {ref['benchmark_total']},Δ={d_bench:.2e})", flush=True)
    out["all_within_1e-6"] = bool(ok_all)
    return out


def _stage_window(ctx: dict, arm: str, bench_arm: str, sched: str, seed: int, n: int,
                  start: pd.Timestamp, end: pd.Timestamp, tag: str) -> dict:
    """③ / ④ 一个窗口:两臂的读数 + ② 的 BTC 权重对齐核对 + 换手 gap。"""
    px, hist, sig = ctx["px"], ctx["hist"], ctx["sig"]
    days = t479._days(px, start, end)
    bench_t = t479._arm_total(t479._arm_books(px, hist, sig, days, sched, bench_arm, False))
    act_books = t479._arm_books(px, hist, sig, days, sched, arm, True)
    act_t = t479._arm_total(act_books)
    turns_real = t479._arm_turnover(act_books)
    prep = _prep_window(px, hist, sig, days, sched, arm)
    perms = t479._make_perms(list(px.columns), n, seed)
    _set_globals(ctx["arr"], days, sched, arm, True, prep["actual_tgt"], prep["actual_rank"],
                 prep["sig_days"], prep["actual_held"], False)
    _G.update(elig_by_day=prep["elig_by_day"], has_idx=prep["has_idx"])
    t0 = time.time()
    res = _run_draws(perms, int(os.environ.get("T480_NPROC", "8")))
    elapsed = time.time() - t0
    # ② 的生产函数(tilt_targets)逐日核对:只在前 TGT_CHECK_DRAWS 个抽样上做
    _set_globals(ctx["arr"], days, sched, arm, True, prep["actual_tgt"], prep["actual_rank"],
                 prep["sig_days"], prep["actual_held"], True)
    res_tgt = _run_draws(perms[:TGT_CHECK_DRAWS], int(os.environ.get("T480_NPROC", "8")))
    nulls = [r[0] for r in res]
    turns = [r[1] for r in res]
    diffs = [x - bench_t for x in nulls]
    logs = [float(np.log1p(x) - np.log1p(bench_t)) for x in nulls]
    actual_diff = act_t - bench_t
    actual_log = t479._log_excess(act_t, bench_t)
    guard_diff = t479._apparatus_guard(diffs, n, seed, actual_diff)
    guard_log = t479._apparatus_guard(logs, n, seed, actual_log)
    st_diff = t479._pct_and_null(actual_diff, guard_diff)
    st_log = t479._pct_and_null(actual_log, guard_log)
    tn = float(np.mean(turns)) if turns else None
    # ② 汇总
    n_rank = sum(r[2] for r in res)
    n_rank_bad = sum(r[3] for r in res)
    tgt_max = max([r[4] for r in res_tgt] + [0.0])
    tgt_sum = sum(r[5] for r in res_tgt)
    tgt_n = sum(r[6] for r in res_tgt)
    held_max = max([r[7] for r in res] + [0.0])
    held_sum = sum(r[8] for r in res)
    held_n = sum(r[9] for r in res)
    # 实际臂 BTC 目标权重的水平(「少配 BTC」多少)
    tgt_vals = [v for d in prep["actual_tgt"] for v in d.values()]
    n_elig_mean = float(np.mean([len(v) for v in prep["elig_by_day"].values()])) if prep["elig_by_day"] else None
    return {
        "tag": tag, "arm": arm, "bench_arm": bench_arm, "sched": sched,
        "window": [str(start.date()), str(end.date())], "n_days": len(days),
        "n": n, "seed": seed, "cost_bps": 10.0,
        "book_total": round(act_t, 6), "benchmark_total": round(bench_t, 6),
        "diff": st_diff, "log": st_log,
        "turnover_real": round(turns_real, 6),
        "turnover_null_mean": (round(tn, 6) if tn is not None else None),
        "turnover_gap": (round(abs(tn - turns_real) / turns_real, 6) if (tn and turns_real > 0) else None),
        "btc_align": {
            "rank_checks": int(n_rank), "rank_mismatches": int(n_rank_bad),
            "tgt_checks": int(tgt_n), "tgt_max_abs_diff": float(f"{tgt_max:.3e}"),
            "tgt_mean_abs_diff": (round(tgt_sum / tgt_n, 12) if tgt_n else None),
            "held_max_abs_diff": float(f"{held_max:.6f}"),
            "held_mean_abs_diff": (round(held_sum / held_n, 8) if held_n else None),
            "actual_btc_target_mean": (round(float(np.mean(tgt_vals)), 6) if tgt_vals else None),
            "equal_weight_mean": (round(1.0 / n_elig_mean, 6) if n_elig_mean else None),
            "n_eligible_mean": (round(n_elig_mean, 3) if n_elig_mean else None),
        },
        "elapsed_s": round(elapsed, 1),
    }


# ── ⑥ 自检(合成数据)─────────────────────────────────────────────────────────
def _synth_world(seed: int, planted: bool) -> tuple:
    """合成世界:分数与收益独立(零信号)或分数里埋了信号(planted)。

    分数**不**来自 `combo_signal_60`(那是收益的函数,就不是「分数与收益独立」了);
    这里直接造分数矩阵。零信号世界的分数 = iid 均匀噪声;埋了信号的世界 = 一个持久的
    质量因子 + 噪声,同一个因子也进了价格的漂移 ⇒ 信号对收益有预测力。
    """
    rng = np.random.default_rng(seed)
    q = rng.normal(0.0, 1.0, ST_COINS)
    drift = 0.004 * q if planted else np.zeros(ST_COINS)
    steps = rng.normal(0.0, 0.03, size=(ST_HIST + ST_TRADE, ST_COINS)) + drift
    pxv = 100.0 * np.exp(np.cumsum(steps, axis=0))
    cols = [ANCHOR] + [f"C{i}" for i in range(1, ST_COINS)]
    idx = pd.date_range("2021-01-01", periods=ST_HIST + ST_TRADE, freq="D")
    px = pd.DataFrame(pxv, index=idx, columns=cols)
    hist = px.notna().cumsum()
    if planted:
        scores = q[None, :] + rng.normal(0.0, 0.3, size=(ST_HIST + ST_TRADE, ST_COINS))
    else:
        scores = rng.random((ST_HIST + ST_TRADE, ST_COINS))
    scores[:ST_HIST, :] = np.nan                    # 历史期没有分(与生产同形)
    sig = pd.DataFrame(scores, index=idx, columns=cols)
    days = list(idx[ST_HIST:])
    return px, hist, sig, days


def _synth_one(seed: int, arm: str, sched: str, planted: bool, m: int) -> dict:
    """一个种子:实际臂 vs m 次抽样 ⇒ 分位 + 换手 gap。"""
    px, hist, sig, days = _synth_world(seed, planted)
    arr = t479._make_arrays(px, hist, sig)
    arr["px_df"], arr["hist_df"] = px, hist
    arr["btc_pos"] = 0
    bench_t = t479._arm_total(t479._arm_books(px, hist, sig, days, sched, "bench", False))
    act_books = t479._arm_books(px, hist, sig, days, sched, "arm", True)
    act_t = t479._arm_total(act_books)
    turns_real = t479._arm_turnover(act_books)
    perms = t479._make_perms(list(px.columns), m, seed * 7919 + 13)
    held = _held_btc(act_books, days, ANCHOR)
    _set_globals(arr, days, sched, "arm", True, [], [], [], held, False)
    # 合成世界是 10 列,真实面板的 has_idx / elig_by_day 在这里不能用 ⇒ 清空
    _G.update(has_idx={}, elig_by_day={})
    res = _run_draws(perms, 1)
    nulls = [r[0] for r in res]
    turns = [r[1] for r in res]
    actual_log = t479._log_excess(act_t, bench_t)
    logs = [float(np.log1p(x) - np.log1p(bench_t)) for x in nulls]
    from src.data.evaluation.apparatus import percentile_of
    pct = percentile_of(actual_log, logs)
    tn = float(np.mean(turns)) if turns else None
    return {"seed": seed, "pct_log": None if pct is None else round(float(pct), 6),
            "pct_diff": round(float(percentile_of(act_t - bench_t,
                                                 [x - bench_t for x in nulls])), 6),
            "actual_log": round(actual_log, 6), "n_draws": len(nulls),
            "turnover_real": round(turns_real, 6),
            "turnover_null_mean": (round(tn, 6) if tn is not None else None),
            "turnover_gap": (round(abs(tn - turns_real) / turns_real, 6)
                             if (tn is not None and turns_real > 0) else None)}


def _ks_uniform(pcts: list) -> dict:
    """分位对均匀分布的 KS 检验(自检专用;不是零分布本身)。"""
    from scipy import stats
    arr = np.asarray([p for p in pcts if p is not None], dtype=float)
    if arr.size == 0:
        return {"n": 0, "ks_p": None, "n_ge_095": None}
    res = stats.kstest(arr, "uniform")
    return {"n": int(arr.size), "ks_stat": round(float(res.statistic), 6),
            "ks_p": round(float(res.pvalue), 6),
            "n_ge_095": int((arr >= 0.95).sum()),
            "mean": round(float(arr.mean()), 6)}


def _stage_S(ctx: dict) -> dict:
    """⑥ 自检:零信号世界(每臂 40 个种子)+ 埋了信号的世界 + 反向对照 + 换手 gap。"""
    from src.data.evaluation.apparatus import null_distribution
    out = {"stage": "S", "generated_at": datetime.now(timezone.utc).isoformat(),
           "coins": ST_COINS, "hist_days": ST_HIST, "trade_days": ST_TRADE,
           "draws_per_seed": ST_DRAWS, "seeds_per_arm": ST_SEEDS,
           "planted_seeds": ST_PLANTED_SEEDS, "turnover_gap_max": ST_TURNOVER_GAP_MAX,
           "arms": {}}
    for arm, bench_arm, sched, _seed in ARMS:
        t0 = time.time()
        zero = [_synth_one(10_000 + i, arm, sched, False, ST_DRAWS) for i in range(ST_SEEDS)]
        planted = [_synth_one(20_000 + i, arm, sched, True, ST_DRAWS)
                   for i in range(ST_PLANTED_SEEDS)]
        gaps = [z["turnover_gap"] for z in zero if z["turnover_gap"] is not None]
        gaps_sorted = sorted(gaps)
        med = (gaps_sorted[len(gaps_sorted) // 2] if gaps_sorted else None)
        n_ge = sum(1 for p in planted if (p["pct_log"] or 0) >= 0.95)
        out["arms"][arm] = {
            "zero_signal": {
                "per_seed": zero,
                "ks": _ks_uniform([z["pct_log"] for z in zero]),
                "max_turnover_gap": (round(max(gaps), 6) if gaps else None),
                "median_turnover_gap": (round(med, 6) if med is not None else None),
                "turnover_gap_ok": bool(gaps and max(gaps) <= ST_TURNOVER_GAP_MAX),
                "turnover_gap_ok_median": bool(med is not None and med <= ST_TURNOVER_GAP_MAX),
                "n_gap_over_max": sum(1 for g in gaps if g > ST_TURNOVER_GAP_MAX),
            },
            "planted_signal": {
                "per_seed": planted,
                "ks": _ks_uniform([p["pct_log"] for p in planted]),
                "min_pct": min([p["pct_log"] for p in planted]) if planted else None,
                "n_ge_095": n_ge,
                "planted_ok": bool(planted and n_ge == len(planted)),
            },
            "elapsed_s": round(time.time() - t0, 1),
        }
        a = out["arms"][arm]["zero_signal"]
        print(f"[t480] S {arm}: 零信号 KS p={a['ks']['ks_p']} ≥0.95 的种子 {a['ks']['n_ge_095']}"
              f" · 埋信号最小分位 {out['arms'][arm]['planted_signal']['min_pct']}"
              f" · 换手 gap {a['max_turnover_gap']}", flush=True)
    # 反向对照:把置换退化成恒等 ⇒ 零分布 = 实际值 ⇒ apparatus 必须喊 NoOpNull(自检不是空转)
    neg = {}
    try:
        px, hist, sig, days = _synth_world(10_000, False)
        it = iter([0.0] * 10)
        null_distribution(lambda rng: float(next(it)), 10, 1, actual=0.0)
        neg["raised"] = False
    except Exception as e:                                          # noqa: BLE001
        neg["raised"] = True
        neg["error"] = f"{type(e).__name__}: {str(e)[:160]}"
    neg["note"] = ("反向对照:零分布全部等于实际值 ⇒ apparatus 的 null_distribution 抛 NoOpNull "
                   "(≥99% 的抽样等于实际值)⇒ 自检会红,不是空转。")
    out["negative_control"] = neg
    return out


# ── 主流程 ──────────────────────────────────────────────────────────────────
async def run(stages: str, nproc: int) -> dict:
    os.environ["T480_NPROC"] = str(nproc)
    out_dir = _out_dir()
    print(f"[t480] 中间产物:{out_dir}", flush=True)
    ctx = await _load_all()
    print(f"[t480] 面板 {len(ctx['panel'])} 币 · px {ctx['px_first']} → {ctx['px_last']}"
          f"({ctx['px_days']} 天) · source {ctx['source']} · 锚点 {ANCHOR}", flush=True)
    want = [s.strip().upper() for s in stages.split(",") if s.strip()]

    def _have(stage: str) -> bool:
        return (out_dir / f"stage_{stage}.json").exists()

    def _save(stage: str, payload: dict) -> None:
        (out_dir / f"stage_{stage}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[t480] 阶段 {stage} 落盘 → {out_dir}/stage_{stage}.json", flush=True)

    if "A" in want:
        a = _stage_A(ctx)
        _save("A", a)
        if not a["all_within_1e-6"]:
            print("[t480] ① 对不上 T-479(>1e-6)—— 按卡停在这里,先报差。", flush=True)
            return {"stopped": "A", "stage_A": a}

    for stage, (arm, bench_arm, sched, seed) in zip(("B", "C"), ARMS):
        if stage not in want or _have(stage):
            continue
        res = _stage_window(ctx, arm, bench_arm, sched, seed, N_DRAWS, REPLAY_START, REPLAY_END, stage)
        _save(stage, res)
        print(f"[t480] {stage} {arm}: 分位(差) {res['diff']['pct_vs_random']} "
              f"分位(log) {res['log']['pct_vs_random']} · BTC 目标权重最大差 "
              f"{res['btc_align']['tgt_max_abs_diff']} · 用时 {res['elapsed_s']}s", flush=True)

    for stage, (arm, bench_arm, sched, seed) in zip(("E", "F"), ARMS):
        if stage not in want or _have(stage):
            continue
        res = _stage_window(ctx, arm, bench_arm, sched, seed, N_DRAWS, NO2021_START, REPLAY_END, stage)
        _save(stage, res)
        print(f"[t480] {stage} {arm}: 分位(差) {res['diff']['pct_vs_random']} "
              f"分位(log) {res['log']['pct_vs_random']} · 用时 {res['elapsed_s']}s", flush=True)

    if "S" in want and not _have("S"):
        s = _stage_S(ctx)
        _save("S", s)

    print("[t480] 全部指定阶段完成", flush=True)
    return {"ok": True, "out_dir": str(out_dir)}


VERDICT_TEXT = {
    "rules": "③④ 的对数口径两臂都 ≥ 0.95 ⇒「BTC 权重对齐后仍过随机本底」;"
             "③ 过而 ④ 任一臂 < 0.90 ⇒「过了,但集中在 2021 一年」;"
             "③ 任一臂 < 0.95 ⇒「对齐 BTC 权重后未过 —— T-479 的分位里有 BTC 权重的成分」",
    "note": "③ / ④ 的判语口径 = 对数口径 ln((1+账本)/(1+基准));总收益差口径同时报出。",
}


def _verdict(rep: dict) -> dict:
    """判语(规则写死,只按读数套)。"""
    st = rep.get("stages", {})
    arms = {}
    for arm, s3, s4 in (("momentum_60d_w", "B", "E"), ("momentum_60d_m", "C", "F")):
        w3 = st.get(s3, {})
        w4 = st.get(s4, {})
        arms[arm] = {
            "pct_log_3": w3.get("log", {}).get("pct_vs_random"),
            "pct_diff_3": w3.get("diff", {}).get("pct_vs_random"),
            "pct_log_4": w4.get("log", {}).get("pct_vs_random"),
            "pct_diff_4": w4.get("diff", {}).get("pct_vs_random"),
        }
    v3 = [a["pct_log_3"] for a in arms.values() if a["pct_log_3"] is not None]
    v4 = [a["pct_log_4"] for a in arms.values() if a["pct_log_4"] is not None]
    if len(v3) < 2:
        return {"verdict": "读数不全(还没跑完)", "arms": arms}
    ok3 = min(v3) >= 0.95
    if not ok3:
        text = "对齐 BTC 权重后未过 —— T-479 的分位里有 BTC 权重的成分"
        return {"verdict": text, "arms": arms, "pass_3": False, "rules": VERDICT_TEXT["rules"]}
    if len(v4) < 2:
        return {"verdict": "读数不全(④ 没跑完)", "arms": arms, "pass_3": True}
    if min(v4) < 0.90:
        text = "过了,但集中在 2021 一年"
    elif min(v4) >= 0.95:
        text = "BTC 权重对齐后仍过随机本底"
    else:
        text = ("③ 过;④ 落在 [0.90, 0.95) —— 卡上写死的三档没有这一档,"
                "按读数如实报出(不改判据)")
    return {"verdict": text, "arms": arms, "pass_3": ok3,
            "pass_4": (min(v4) >= 0.90), "min_pct_log_3": min(v3), "min_pct_log_4": min(v4),
            "rules": VERDICT_TEXT["rules"]}


def merge() -> dict:
    """把阶段产物合并成最终 JSON(卡上的交付路径)。"""
    out_dir = _out_dir()
    rep: dict = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "card": "T-480",
        "null_version": "BTC 锚定的固定列序置换(BTC 保留自己的分,只在其余当天合格且有分的币之间换分;"
                        "每次抽样一个置换、全程不变;其余币的分数多重集不变 ⇒ BTC 排名不变)",
        "n_draws": N_DRAWS, "seeds": {"momentum_60d_w": SEED_W, "momentum_60d_m": SEED_M},
        "anchor": ANCHOR, "t479_reference": T479_REF, "tolerance_ref": TOL_REF,
        "windows": {"replay": [str(REPLAY_START.date()), str(REPLAY_END.date())],
                    "no_2021": [str(NO2021_START.date()), str(REPLAY_END.date())]},
        "verdict": VERDICT_TEXT,
        "stages": {},
    }
    for stage in ("A", "B", "C", "E", "F", "S"):
        p = out_dir / f"stage_{stage}.json"
        if p.exists():
            rep["stages"][stage] = json.loads(p.read_text(encoding="utf-8"))
    # ⑤ 与 T-479 同窗读数并排
    t479_ref = {}
    if T479_JSON.exists():
        old = json.loads(T479_JSON.read_text(encoding="utf-8"))
        ost = old.get("stages", {})
        for arm, s3, s4 in (("momentum_60d_w", "B", "E"), ("momentum_60d_m", "C", "E")):
            b = ost.get(s3, {}) if arm == "momentum_60d_w" else ost.get("C", {})
            e = ost.get(s4, {}).get("arms", {}).get(arm, {})
            t479_ref[arm] = {
                "replay": {"pct_diff": b.get("diff", {}).get("pct_vs_random"),
                           "pct_log": b.get("log", {}).get("pct_vs_random"),
                           "random_p05": b.get("diff", {}).get("random_p05"),
                           "random_p50": b.get("diff", {}).get("random_p50"),
                           "random_p95": b.get("diff", {}).get("random_p95"),
                           "random_p50_log": b.get("log", {}).get("random_p50"),
                           "turnover_gap": b.get("turnover_gap")},
                "no_2021": {"pct_diff": e.get("diff", {}).get("pct_vs_random"),
                            "pct_log": e.get("log", {}).get("pct_vs_random"),
                            "random_p50": e.get("diff", {}).get("random_p50"),
                            "random_p50_log": e.get("log", {}).get("random_p50"),
                            "turnover_gap": e.get("turnover_gap")},
            }
    rep["t479_side_by_side"] = t479_ref
    # 与 T-480 自己的读数并排(差多少)
    side = {}
    for arm, s3, s4 in (("momentum_60d_w", "B", "E"), ("momentum_60d_m", "C", "F")):
        n3 = rep["stages"].get(s3, {})
        n4 = rep["stages"].get(s4, {})
        o = t479_ref.get(arm, {})
        side[arm] = {
            "replay": {
                "t480_pct_log": n3.get("log", {}).get("pct_vs_random"),
                "t479_pct_log": o.get("replay", {}).get("pct_log"),
                "delta_pct_log": _delta(n3.get("log", {}).get("pct_vs_random"),
                                        o.get("replay", {}).get("pct_log")),
                "t480_random_p50_log": n3.get("log", {}).get("random_p50"),
                "t479_random_p50_log": o.get("replay", {}).get("random_p50_log"),
                "delta_random_p50_log": _delta(n3.get("log", {}).get("random_p50"),
                                               o.get("replay", {}).get("random_p50_log")),
            },
            "no_2021": {
                "t480_pct_log": n4.get("log", {}).get("pct_vs_random"),
                "t479_pct_log": o.get("no_2021", {}).get("pct_log"),
                "delta_pct_log": _delta(n4.get("log", {}).get("pct_vs_random"),
                                        o.get("no_2021", {}).get("pct_log")),
                "t480_random_p50_log": n4.get("log", {}).get("random_p50"),
                "t479_random_p50_log": o.get("no_2021", {}).get("random_p50_log"),
                "delta_random_p50_log": _delta(n4.get("log", {}).get("random_p50"),
                                               o.get("no_2021", {}).get("random_p50_log")),
            },
        }
    rep["side_by_side"] = side
    rep["verdict"] = _verdict(rep)
    FINAL_JSON.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[t480] 最终 JSON → {FINAL_JSON}", flush=True)
    print(json.dumps(rep["verdict"], ensure_ascii=False, indent=1), flush=True)
    return rep


def _delta(a, b):
    if a is None or b is None:
        return None
    return round(float(a) - float(b), 6)


# ── 自检 ────────────────────────────────────────────────────────────────────
def selftest() -> dict:
    """自检(合成数据):置换实现对不对、BTC 有没有被换走、目标权重是否逐位相同。"""
    from src.data.evaluation.apparatus import null_distribution
    out: dict = {"generated_at": datetime.now(timezone.utc).isoformat()}
    rng = np.random.default_rng(7)
    idx = pd.date_range("2021-01-01", periods=400, freq="D")
    cols = [ANCHOR] + [f"C{i}" for i in range(1, 11)]
    pxv = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, size=(400, len(cols))), axis=0))
    px = pd.DataFrame(pxv, index=idx, columns=cols)
    px.iloc[5:9, 3] = np.nan
    hist = px.notna().cumsum()
    sig = BPM.combo_signal_60(px.ffill())
    arr = t479._make_arrays(px, hist, sig)
    arr["px_df"], arr["hist_df"] = px, hist
    arr["btc_pos"] = cols.index(ANCHOR)
    days = list(idx)
    is_sig = BPM._signal_days("W7")[0]
    perm = [str(s) for s in rng.permutation(np.array(cols, dtype=object))]
    # ① 向量化置换 == 朴素置换(逐位,含 NaN 位置)
    fast = _permute_sig_anchored(arr, days, is_sig, perm)
    fast_df = pd.DataFrame(fast, index=arr["index"], columns=cols)
    naive = _permute_sig_anchored_naive(px, hist, sig, days, is_sig, perm)
    a, b = fast_df.to_numpy(dtype=float), naive.to_numpy(dtype=float)
    same = bool(((a == b) | (np.isnan(a) & np.isnan(b))).all())
    o = sig.to_numpy(dtype=float)
    changed = int((((a != o) & ~np.isnan(a)) | (np.isnan(a) != np.isnan(o))).sum())
    # ② BTC 保留自己的分;其余币的分数多重集不变
    btc_col = ANCHOR
    btc_ok, multiset_ok, n_checked = True, True, 0
    for d in days[180:260]:
        if not is_sig(d) and d != days[0]:
            continue
        ri = arr["day_pos"][d]
        elig = [s for s in cols if hist.at[d, s] >= BPM.MIN_HIST and pd.notna(px.at[d, s])]
        has = [s for s in elig if pd.notna(sig.at[d, s])]
        if len(has) < 3:
            continue
        n_checked += 1
        if fast[ri][cols.index(btc_col)] != sig.at[d, btc_col]:
            btc_ok = False
        others = [s for s in has if s != btc_col]
        vo = sorted(float(sig.at[d, s]) for s in others)
        vn = sorted(float(fast_df.at[d, s]) for s in others)
        if vo != vn:
            multiset_ok = False
    # ③ 目标权重:生产 tilt_targets 与闭式(平均秩)逐位相同
    max_w_diff = 0.0
    for d in days[190:280]:
        elig = [s for s in cols if hist.at[d, s] >= BPM.MIN_HIST and pd.notna(px.at[d, s])]
        x = sig.loc[d, elig]
        w = BPM.tilt_targets(x, BPM.K)
        hidx = np.array([cols.index(s) for s in elig if pd.notna(sig.at[d, s])], dtype=int)
        if hidx.size < 2:
            continue
        v = sig.loc[d, elig].to_numpy(dtype=float)
        v = v[~np.isnan(v)]
        r = _avg_ranks(v)
        z = 2 * r / v.size - 1 - 1 / v.size
        z = z - z.mean()
        tgt = np.clip((1.0 / v.size) * (1.0 + z / np.abs(z).max()), 0, None)
        tgt = tgt / tgt.sum()
        closed = float(tgt[list(hidx).index(cols.index(btc_col))])
        max_w_diff = max(max_w_diff, abs(closed - float(w.get(btc_col, 0.0))))
    # ④ 零分布退化成恒等 ⇒ apparatus 必须喊 NoOpNull(自检不是空转)
    try:
        it = iter([0.0] * 10)
        null_distribution(lambda rg: float(next(it)), 10, 1, actual=0.0)
        noop = False
        noop_msg = ""
    except Exception as e:                                          # noqa: BLE001
        noop = True
        noop_msg = f"{type(e).__name__}: {str(e)[:120]}"
    # ⑤ 生产权重:只做多、合计 1
    x = sig.loc[days[300], [c for c in cols if pd.notna(sig.loc[days[300], c])]]
    w = BPM.tilt_targets(x, BPM.K)
    w_ok = bool((w >= 0).all() and abs(float(w.sum()) - 1.0) < 1e-12)
    out.update({
        "fast_equals_naive": same, "n_cells_changed": changed,
        "btc_keeps_own_score": btc_ok, "others_multiset_unchanged": multiset_ok,
        "n_days_checked": n_checked,
        "closed_form_vs_tilt_targets_max_abs_diff": float(f"{max_w_diff:.3e}"),
        "weights_long_only_sum1": w_ok,
        "noop_null_detected": noop, "noop_null_msg": noop_msg,
    })
    out["all_ok"] = bool(same and changed > 0 and btc_ok and multiset_ok
                         and max_w_diff <= 1e-12 and w_ok and noop)
    print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true", help="跑读数")
    ap.add_argument("--selftest", action="store_true", help="自检(合成数据)")
    ap.add_argument("--merge", action="store_true", help="合并阶段产物 → 最终 JSON")
    ap.add_argument("--stages", default="A,B,C,E,F,S", help="要跑的阶段")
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
