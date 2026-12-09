#!/usr/bin/env python3
"""T-481 —— BTC 锚定随机本底的**检验力曲线**:「多大的信号这把尺才看得见」。

问题 0(先答,再写代码):
0a 这落在组合的哪一层 —— pod 的**随机本底这把尺**本身。名册里 β+ 60 日两本 ② 账
    (momentum_60d_w / momentum_60d_m)的前向证据要靠这把尺判强弱;本卡不建仓、不调权重、
    不改任何生产表,只量**尺的检验力**(在合成世界里),把「多大的信号才看得见」写成一条曲线。
0b 读因还是反射 —— 这把尺不读市场,读的是**尺自己的读数**(合成世界里的分位);不碰价、不碰仓位。
0c 传统资管的老路吗 —— 不是:不选规则机器、不回测挑参数、不做资产类别分桶。
    判据(VERDICT_RULES)写死在跑之前;哪一档都不改规则、不改生产、不回头改 T-480 的判语。

本卡不读库、不写任何生产表、不改 src/。合成世界:24 币(一枚当 BTC 锚)· 历史 180 天 +
交易 720 天 · 日噪声 0.03 · 成本 10bp(生产)· 周频(W7 7 份)与月频两臂。
信号强度 = 每天按**上一日分数**的截面排名给的漂移(最高名 +k、最低名 −k、中间线性);
k 分 5 档:0 / 0.0005 / 0.001 / 0.002 / 0.004 每日。
分数 = 生产的 `combo_signal_60`(在合成面板上算);账本走生产的 `tilt_targets` / `_simulate`;
本底 = T-480 的 BTC 锚定固定列序置换;分位只用 `src/data/evaluation/apparatus.py`。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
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


def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# 自己的 T-479 / T-480 脚本(卡上允许;不 import lane-b 的脚本)
t479 = _load_mod("t479_beta60_null_recheck", HERE / "t479_beta60_null_recheck.py")
t480 = _load_mod("t480_beta60_btc_aligned_null", HERE / "t480_beta60_btc_aligned_null.py")

from src.data.signals import beta_plus_momentum as BPM          # noqa: E402
from src.data.evaluation import apparatus                        # noqa: E402

HOUSE_RULES = {
    "layer": "pod:名册里 β+ 60 日两本 ② 账(momentum_60d_w / momentum_60d_m)的随机本底这把尺 —— "
             "本卡只量尺的检验力(合成世界),不建仓、不改权重、不改任何生产表、不改任何规则",
    "ruler": "T-480 的 BTC 锚定固定列序置换本底 + apparatus.percentile_of 的分位;"
             "判据在跑之前写死(VERDICT_RULES),不因读数改档",
    "uses": ["CYCLE"],
    "rulings": {
        "① 只做多现货": "碰到但不改:两臂都只做多(tilt_targets clip(lower=0) 后归一);"
                        "本底只把当天的信号在**其余合格币**之间打乱,不改多空方向",
        "条件 = 盯不是单": "碰到 ⇒ 回放里信号 = 建仓(只为与生产同尺比);前向换规则要 Jazz 点头,⓪ 仍是动手的那一层",
        "空单是票、要 ⓪ 签名": "没碰:两臂都只做多,没有空头",
        "不提前止盈": "没碰:两臂都没有出场 / 止盈规则(只调权重)",
        "200 日线是红旗线": "没碰:本卡只量检验力,不碰 200 日线;回看窗口全部 ≤ 60 天(生产 60 日臂)",
    },
    "varies": {
        "合成世界的信号强度 k": "T-481:漂移按**上一日分数的截面排名**给(最高名 +k、最低名 −k、中间线性);"
                               "k 分 5 档(0 / 0.0005 / 0.001 / 0.002 / 0.004 每日)—— 这是本卡唯一变化的东西;"
                               "世界大小(24 币 / 180 + 720 天 / 噪声 0.03)、成本 10bp、"
                               "分批(W7 / 月)、k=1 的倾斜、基准臂全部不动",
    },
    "lookbacks": {
        "mom14": (14, "tilt"), "mom28": (28, "tilt"), "mom56": (56, "tilt"), "hh60": (60, "tilt"),
        "eligible_180d": (180, "data_gate"),
    },
}

# ── 常量(写死在跑任何一次抽样之前)──────────────────────────────────────────────
SRC_BIN = "binance_hist"                       # 只用于说明:价格口径与生产同源(本卡不读库)
N_COINS = 24                                   # 24 币,一枚当 BTC 锚
N_HIST = 180                                   # 历史期(= MIN_HIST,过门)
N_TRADE = 720                                  # 交易日(卡上写死 ≥ 720)
NOISE = 0.03                                   # 日噪声
COST_BPS = 10.0                                # 生产成本(两臂同扣)
K_BUCKETS = (0.0, 0.0005, 0.001, 0.002, 0.004)  # 5 档信号强度(每日)
SEEDS_PER_BUCKET = 24                          # 每档每臂 ≥ 24 个种子
DRAWS_PER_SEED = 200                           # 每种子 ≥ 200 次抽样
SEED_BASE = 481000                             # 种子 = 481000 + 1000·i + 100·j + n
TURNOVER_GAP_MAX = 0.20                        # 换手 gap > 20% 的种子单列
ARMS = (("momentum_60d_w", "panel_hold_60_w", "W7", 0),
        ("momentum_60d_m", "panel_hold_60_m", "M", 1))
#: T-480 的真实账本读数(整窗 / 2022 起)· 用来把真实账本放到曲线上(卡上写死)
REAL_LEDGER = {
    "replay": {"days": 2167, "momentum_60d_w": 0.663840, "momentum_60d_m": 0.740754},
    "no_2021": {"days": 1802, "momentum_60d_w": 0.439951, "momentum_60d_m": 0.317887},
}
#: 判据在跑之前写死(§④ 的真实量级取最小的那个:月频 2022 起)
VERDICT_RULES = {
    "take": "月频 2022 起(真实对数超额 0.317887 / 1802 天)的每 720 天折算量级",
    "loose_null": "① 任一臂零信号档(分位 ≥ 0.95 的种子占比)的二项 95% 区间**下沿** > 0.10 ⇒ "
                  "「本底偏松」—— 优先于下面三档,先报",
    "visible": "该量级处内插检验力两臂都 ≥ 0.80 ⇒ "
               "「这把尺在本账量级的信号上看得见 —— T-480 ⑥ 的缺口来自合成世界太短」",
    "blind": "任一臂内插检验力 < 0.50 ⇒ "
             "「这把尺在本账量级上检验力不足 —— 自检不能给 T-480 的分位背书」",
    "border": "其间 ⇒ 「边界」",
    "never": "哪一档都不改规则、不改生产、不回头改 T-480 的判语",
}
#: ⑥ 复现 T-480 阶段 S(世界大小与种子都取 T-480 的)
REGRESS = {"coins": 10, "hist": 180, "trade": 120, "draws": 60, "seeds": 12,
           "seed_base": 20000, "k": 0.004,
           "expect_w": 9, "expect_m": 8}

_OUT_CANDIDATES = (Path("/Volumes/CometCloudAI/cometcloud-local/research/t481"), HERE / "_t481_out")
FINAL_JSON = HERE / "T-481_btc_anchored_null_power_results.json"
REPORT_MD = HERE / "T-481_btc_anchored_null_power.md"


def _out_dir() -> Path:
    for c in _OUT_CANDIDATES:
        try:
            c.mkdir(parents=True, exist_ok=True)
            probe = c / f".w_{os.getpid()}"     # 带 pid:两个实例并发时探针不互相 unlink
            probe.write_text("x", encoding="utf-8")
            probe.unlink()
            return c
        except Exception:                                            # noqa: BLE001
            continue
    raise SystemExit("中间产物目录都写不了 —— 退出。")


def _seed_for(bucket_i: int, arm_j: int, n: int) -> int:
    """卡上写死的种子公式。"""
    return SEED_BASE + 1000 * bucket_i + 100 * arm_j + n


# ── 合成世界 ──────────────────────────────────────────────────────────────────
def _score_row(P: np.ndarray, t: int) -> np.ndarray | None:
    """第 t 行(0-based)的 `combo_signal_60` 分数 —— 与生产逐位相同(自检里核对)。

    生产的 `combo_signal_60` 是**因果**的(只看 t 之前的价格),所以在生成的每一天
    用同一套算式取当日分数,不会与事后在全面板上算的结果有差。
    """
    n = P.shape[1]
    if t < 59:                        # 60 日高点需要 60 行
        return None

    def rk(x: np.ndarray) -> np.ndarray:
        return t480._avg_ranks(x) / n          # = pandas rank(axis=1, pct=True)(无缺失时)

    p_t = P[t]
    mom14 = p_t / P[t - 14] - 1.0
    mom28 = p_t / P[t - 28] - 1.0
    mom56 = p_t / P[t - 56] - 1.0
    mom_combo = (rk(mom14) + rk(mom28) + rk(mom56)) / 3.0
    high60 = p_t / P[t - 59:t + 1].max(axis=0)
    return (rk(mom_combo) + rk(high60)) / 2.0


def _drift_from_score(score: np.ndarray, k: float) -> np.ndarray:
    """按分数的截面排名给漂移:最高名 +k、最低名 −k、中间线性。"""
    n = len(score)
    r = t480._avg_ranks(score)                # 1..n 平均秩
    pos = (r - 1.0) / (n - 1.0)               # 0(最低) .. 1(最高)
    return k * (2.0 * pos - 1.0)


def build_world(seed: int, k: float, n_coins: int = N_COINS, n_hist: int = N_HIST,
                n_trade: int = N_TRADE, noise: float = NOISE) -> tuple:
    """合成世界:24 币(BTC 锚 + 23 个 C<i>)· 历史 n_hist 天 + 交易 n_trade 天。

    漂移在第 t 天由**第 t−1 天**的分数排名定(不含未来);分数 = 生产的 combo_signal_60。
    """
    rng = np.random.default_rng(seed)
    total = n_hist + n_trade
    noise_mat = rng.normal(0.0, noise, size=(total, n_coins))
    P = np.zeros((total, n_coins))
    P[0] = 100.0
    for t in range(1, total):
        drift = np.zeros(n_coins)
        if k > 0.0:
            s = _score_row(P, t - 1)
            if s is not None:
                drift = _drift_from_score(s, k)
        P[t] = P[t - 1] * np.exp(drift + noise_mat[t])
    cols = ["BTC"] + [f"C{i}" for i in range(1, n_coins)]
    idx = pd.date_range("2021-01-01", periods=total, freq="D")
    px = pd.DataFrame(P, index=idx, columns=cols)
    hist = px.notna().cumsum()
    days = list(idx[n_hist:])
    return px, hist, days


def prepare_world(px: pd.DataFrame, hist: pd.DataFrame) -> tuple:
    """生产信号 + 本底置换用的数组。"""
    sig = BPM.combo_signal_60(px.ffill())
    arr = t479._make_arrays(px, hist, sig)
    arr["px_df"], arr["hist_df"] = px, hist
    arr["sig_df"] = sig
    arr["btc_pos"] = 0                    # BTC 保留自己的分的那个币
    return sig, arr


# ── 账本(生产函数)─────────────────────────────────────────────────────────────
def _arm_books(arr: dict, days: list, sched: str, arm: str, tilted: bool) -> list:
    return [BPM._simulate(arr["px_df"], days, arr["hist_df"], arr["sig_df"], tilted, is_sig, arm)
            for is_sig in BPM._signal_days(sched)]


def _actual_arm(arr: dict, days: list, sched: str, arm: str) -> tuple:
    books = _arm_books(arr, days, sched, arm, True)
    return t479._arm_total(books), t479._arm_turnover(books)


_G: dict = {}


def _draw_one(perm: list) -> tuple:
    """一次抽样:BTC 锚定固定置换后的信号 → 倾斜臂重算 ⇒ (总收益, 累计换手)。"""
    arr, days = _G["arr"], _G["days"]
    books = []
    for is_sig in BPM._signal_days(_G["sched"]):
        sv = t480._permute_sig_anchored(arr, days, is_sig, perm)
        sig_df = pd.DataFrame(sv, index=arr["index"], columns=arr["cols"])
        books.append(BPM._simulate(arr["px_df"], days, arr["hist_df"], sig_df,
                                   True, is_sig, _G["arm"]))
    return t479._arm_total(books), t479._arm_turnover(books)


def _make_perms(cols: list, n: int, seed: int) -> list:
    """n 个列序置换(同一个 rng 连续抽 ⇒ 与串行等价、可复现)。与 T-479/T-480 同口径。"""
    rng = np.random.default_rng(seed)
    return [[str(s) for s in rng.permutation(np.array(list(cols), dtype=object))]
            for _ in range(n)]


# ── 一个 (档, 臂, 种子) 的读数 ───────────────────────────────────────────────
def run_cell(world: str, bucket_i: int, arm_j: int, n: int,
             draws: int = DRAWS_PER_SEED, lo: int = 0, hi: int | None = None) -> dict:
    """跑一个格子的抽样段(lo..hi),返回可落盘的读数。

    `world="curve"`:合成世界(本卡的 24 币 / 720 天);`world="regress"`:T-480 阶段 S 的
    埋信号世界(复现 9/12 与 8/12);`world="shrink"`:本卡世界缩到 T-480 阶段 S 的大小。
    """
    arm, bench_arm, sched, _ = ARMS[arm_j]
    if hi is None:
        hi = draws
    if world == "curve":
        seed = _seed_for(bucket_i, arm_j, n)
        k = K_BUCKETS[bucket_i]
        px, hist, days = build_world(seed, k)
        sig, arr = prepare_world(px, hist)
    elif world == "regress":
        seed = REGRESS["seed_base"] + n
        k = REGRESS["k"]
        px, hist, sig, days = t480._synth_world(seed, True)
        arr = t479._make_arrays(px, hist, sig)
        arr["px_df"], arr["hist_df"] = px, hist
        arr["sig_df"] = sig
        arr["btc_pos"] = 0
    elif world == "shrink":
        seed = _seed_for(bucket_i, arm_j, n)
        k = K_BUCKETS[bucket_i]
        px, hist, days = build_world(seed, k, n_coins=REGRESS["coins"],
                                     n_hist=REGRESS["hist"], n_trade=REGRESS["trade"])
        sig, arr = prepare_world(px, hist)
    else:
        raise ValueError(f"未知 world: {world}")

    act_total, act_turn = _actual_arm(arr, days, sched, arm)
    bench_books = _arm_books(arr, days, sched, bench_arm, False)
    bench_total = t479._arm_total(bench_books)
    actual_log = float(np.log1p(act_total) - np.log1p(bench_total))

    perms = _make_perms(list(px.columns), draws, seed * 7919 + 13)
    _G.update(arr=arr, days=days, sched=sched, arm=arm)
    res = [_draw_one(p) for p in perms[lo:hi]]
    nulls = [float(np.log1p(t) - np.log1p(bench_total)) for t, _ in res]
    turns = [float(t) for _, t in res]
    return {
        "world": world, "bucket_i": bucket_i, "arm_j": arm_j, "n": n, "seed": seed,
        "k": K_BUCKETS[bucket_i] if world != "regress" else REGRESS["k"],
        "arm": arm, "bench_arm": bench_arm, "sched": sched,
        "lo": lo, "hi": hi, "draws_total": draws,
        "actual_log": round(actual_log, 8),
        "actual_total": round(act_total, 8), "bench_total": round(bench_total, 8),
        "turnover_real": round(act_turn, 6),
        "nulls": [round(x, 8) for x in nulls],
        "turns": [round(x, 6) for x in turns],
    }


def _job(args: tuple) -> dict:
    """池里的一个任务(参数可 pickle)。"""
    try:
        return run_cell(*args)
    except Exception as e:                                          # noqa: BLE001
        return {"error": f"{type(e).__name__}: {str(e)[:300]}", "args": list(map(str, args))}


# ── 跑 ────────────────────────────────────────────────────────────────────────
def run_curve(nproc: int, only_bucket: int | None = None,
              only_arm: int | None = None) -> dict:
    out_dir = _out_dir()
    tasks: list[tuple] = []
    buckets = range(len(K_BUCKETS)) if only_bucket is None else [only_bucket]
    arms = range(len(ARMS)) if only_arm is None else [only_arm]
    for bucket_i in buckets:
        for arm_j in arms:
            for n in range(SEEDS_PER_BUCKET):
                mid = DRAWS_PER_SEED // 2
                tasks.append(("curve", bucket_i, arm_j, n, DRAWS_PER_SEED, 0, mid))
                tasks.append(("curve", bucket_i, arm_j, n, DRAWS_PER_SEED, mid, DRAWS_PER_SEED))
    # 重的(周频)先排,尾部轻任务填空
    tasks.sort(key=lambda t: (t[2], t[1], t[3], t[4]))
    # 续跑:已经有落盘的任务跳过(每轮被 kill 后再跑不重复算)
    # 注意:t = (world, bucket_i, arm_j, n, draws, lo, hi) —— 落盘文件名用的是 **lo**(t[5]),
    # 早前写成 t[4](draws)会让续跑判据永远对不上 ⇒ 每次都重算全部。
    def _done_path(t):
        return out_dir / f"curve_b{t[1]}_a{t[2]}_s{t[3]}_c{t[5]}.json"
    todo = [t for t in tasks if not _done_path(t).exists()]
    print(f"[t481] 曲线任务 {len(tasks)} 个(已落盘 {len(tasks) - len(todo)} 个,本次跑 {len(todo)} 个;"
          f"每任务 {DRAWS_PER_SEED // 2} 次抽样)· {nproc} 进程 · 产物 {out_dir}", flush=True)
    tasks = todo
    t0 = time.time()
    done = 0
    import multiprocessing as mp
    ctx = mp.get_context("fork")
    with ctx.Pool(nproc) as pool:
        for res in pool.imap_unordered(_job, tasks, chunksize=1):
            done += 1
            if "error" in res:
                print(f"[t481] 任务出错:{res['error']}", flush=True)
                continue
            path = out_dir / (f"curve_b{res['bucket_i']}_a{res['arm_j']}"
                              f"_s{res['n']}_c{res['lo']}.json")
            path.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
            if done % 20 == 0 or done == len(tasks):
                el = time.time() - t0
                print(f"[t481] {done}/{len(tasks)} 任务 · 用时 {el:.0f}s · "
                      f"预计还剩 {el / max(done, 1) * (len(tasks) - done):.0f}s", flush=True)
    print(f"[t481] 曲线跑完 · 用时 {time.time() - t0:.0f}s", flush=True)
    return {"ok": True, "tasks": len(tasks), "elapsed_s": round(time.time() - t0, 1)}


def run_regress(nproc: int) -> dict:
    """⑥:复现 T-480 阶段 S(同一脚本、同一 k=0.004)—— 流水线回归 + 「缩到同尺寸」对照。"""
    out_dir = _out_dir()
    tasks = []
    for arm_j in range(len(ARMS)):
        for n in range(REGRESS["seeds"]):
            mid = REGRESS["draws"] // 2
            tasks.append(("regress", 4, arm_j, n, REGRESS["draws"], 0, mid))
            tasks.append(("regress", 4, arm_j, n, REGRESS["draws"], mid, REGRESS["draws"]))
            tasks.append(("shrink", 4, arm_j, n, REGRESS["draws"], 0, mid))
            tasks.append(("shrink", 4, arm_j, n, REGRESS["draws"], mid, REGRESS["draws"]))
    tasks.sort(key=lambda t: (t[0], t[2], t[3], t[4]))
    def _done_path(t):
        return out_dir / f"{t[0]}_a{t[2]}_s{t[3]}_c{t[5]}.json"
    todo = [t for t in tasks if not _done_path(t).exists()]
    print(f"[t481] ⑥ 任务 {len(tasks)} 个(已落盘 {len(tasks) - len(todo)},本次跑 {len(todo)})· "
          f"{nproc} 进程", flush=True)
    tasks = todo
    t0 = time.time()
    import multiprocessing as mp
    ctx = mp.get_context("fork")
    with ctx.Pool(nproc) as pool:
        for res in pool.imap_unordered(_job, tasks, chunksize=1):
            if "error" in res:
                print(f"[t481] ⑥ 任务出错:{res['error']}", flush=True)
                continue
            path = out_dir / (f"{res['world']}_a{res['arm_j']}_s{res['n']}"
                              f"_c{res['lo']}.json")
            path.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    print(f"[t481] ⑥ 跑完 · 用时 {time.time() - t0:.0f}s", flush=True)
    return {"ok": True, "tasks": len(tasks), "elapsed_s": round(time.time() - t0, 1)}


# ── 读数(分位只用 apparatus)──────────────────────────────────────────────────
def _binom_ci(k: int, n: int, alpha: float = 0.05) -> tuple:
    """二项比例的 Clopper-Pearson 95% 区间。"""
    if n == 0:
        return (None, None)
    try:
        from scipy import stats
        lo = float(stats.beta.ppf(alpha / 2, k, n - k + 1)) if k > 0 else 0.0
        hi = float(stats.beta.ppf(1 - alpha / 2, k + 1, n - k)) if k < n else 1.0
        return (round(lo, 6), round(hi, 6))
    except Exception:                                                # noqa: BLE001
        return (None, None)


def _ks_uniform(pcts: list) -> dict:
    """分位对均匀分布的 KS 检验(自检专用;不是零分布本身)。"""
    arr = np.asarray([p for p in pcts if p is not None], dtype=float)
    if arr.size == 0:
        return {"n": 0, "ks_p": None, "n_ge_095": None}
    try:
        from scipy import stats
        res = stats.kstest(arr, "uniform")
        return {"n": int(arr.size), "ks_stat": round(float(res.statistic), 6),
                "ks_p": round(float(res.pvalue), 6),
                "n_ge_095": int((arr >= 0.95).sum()),
                "mean": round(float(arr.mean()), 6)}
    except Exception as e:                                            # noqa: BLE001
        return {"n": int(arr.size), "ks_p": None, "error": f"{type(e).__name__}: {str(e)[:120]}"}


def _assemble(cells: list) -> dict:
    """把一个 (世界, 档, 臂) 的所有种子合成读数。"""
    by_seed: dict = {}
    for c in cells:
        by_seed.setdefault(c["n"], {"n": c["n"], "seed": c["seed"], "actual_log": c["actual_log"],
                                    "turnover_real": c["turnover_real"], "nulls": [], "turns": []})
        by_seed[c["n"]]["nulls"].extend(c["nulls"])
        by_seed[c["n"]]["turns"].extend(c["turns"])
    seeds_out = []
    for n in sorted(by_seed):
        s = by_seed[n]
        nulls = np.asarray(s["nulls"], dtype=float)
        actual = float(s["actual_log"])
        pct = apparatus.percentile_of(actual, nulls)
        guard = {"no_op_null": False, "error": None}
        try:
            it = iter(list(nulls))
            apparatus.null_distribution(lambda rng: float(next(it)), int(nulls.size),
                                        seed=int(s["seed"]) % 100000 + 1, actual=actual)
        except apparatus.NoOpNull as e:
            guard["no_op_null"] = True
            guard["error"] = str(e)[:200]
        except Exception as e:                                        # noqa: BLE001
            guard["error"] = f"{type(e).__name__}: {str(e)[:160]}"
        turns = np.asarray(s["turns"], dtype=float)
        tr = float(s["turnover_real"])
        tnull = float(turns.mean()) if turns.size else None
        gap = (abs(tnull - tr) / tr) if (tnull is not None and tr > 0) else None
        seeds_out.append({
            "n": n, "seed": s["seed"], "actual_log": round(actual, 8),
            "pct_log": (None if pct is None else round(float(pct), 6)),
            "n_draws": int(nulls.size),
            "null_mean": (round(float(nulls.mean()), 6) if nulls.size else None),
            "null_p05": (round(float(np.percentile(nulls, 5)), 6) if nulls.size else None),
            "null_p95": (round(float(np.percentile(nulls, 95)), 6) if nulls.size else None),
            "turnover_real": round(tr, 6),
            "turnover_null_mean": (round(tnull, 6) if tnull is not None else None),
            "turnover_gap": (round(gap, 6) if gap is not None else None),
            "apparatus_guard": guard,
        })
    return {"seeds": seeds_out}


def _cell_stats(asm: dict) -> dict:
    pcts = [s["pct_log"] for s in asm["seeds"]]
    logs = [s["actual_log"] for s in asm["seeds"]]
    gaps = [s["turnover_gap"] for s in asm["seeds"] if s["turnover_gap"] is not None]
    n = len(pcts)
    k_ge = sum(1 for p in pcts if p is not None and p >= 0.95)
    power = (k_ge / n) if n else None
    gaps_sorted = sorted(gaps)
    over = [s for s in asm["seeds"] if (s["turnover_gap"] or 0) > TURNOVER_GAP_MAX]
    return {
        "n_seeds": n, "n_ge_095": k_ge, "power": (round(power, 6) if power is not None else None),
        "power_ci95": list(_binom_ci(k_ge, n)),
        "pct_median": (round(float(np.median(pcts)), 6) if pcts else None),
        "pct_min": (round(float(np.min(pcts)), 6) if pcts else None),
        "pct_max": (round(float(np.max(pcts)), 6) if pcts else None),
        "ks": _ks_uniform(pcts),
        "actual_log_median": (round(float(np.median(logs)), 6) if logs else None),
        "actual_log_min": (round(float(np.min(logs)), 6) if logs else None),
        "actual_log_max": (round(float(np.max(logs)), 6) if logs else None),
        "actual_log_per_day_median": (round(float(np.median(logs)) / N_TRADE, 9) if logs else None),
        "turnover_gap_max": (round(max(gaps), 6) if gaps else None),
        "turnover_gap_median": (round(gaps_sorted[len(gaps_sorted) // 2], 6) if gaps else None),
        "turnover_gap_over_max": [{"n": s["n"], "gap": s["turnover_gap"]} for s in over],
        "n_turnover_gap_over_max": len(over),
        "no_op_null_seeds": [s["n"] for s in asm["seeds"] if s["apparatus_guard"]["no_op_null"]],
    }


def _interp_power(ks: list, powers: list, k_star: float) -> dict:
    """在 k 档之间线性内插检验力(写明是内插)。"""
    pts = [(k, p) for k, p in zip(ks, powers) if p is not None]
    if not pts:
        return {"k_star": k_star, "power": None, "bracket": None, "method": "linear_interp"}
    if k_star <= pts[0][0]:
        return {"k_star": round(k_star, 9), "power": pts[0][1], "bracket": [pts[0][0], pts[0][0]],
                "method": "linear_interp(clamped_at_lowest_bucket)"}
    if k_star >= pts[-1][0]:
        return {"k_star": round(k_star, 9), "power": pts[-1][1],
                "bracket": [pts[-1][0], pts[-1][0]], "method": "linear_interp(clamped_at_highest_bucket)"}
    for (k0, p0), (k1, p1) in zip(pts, pts[1:]):
        if k0 <= k_star <= k1:
            w = 0.0 if k1 == k0 else (k_star - k0) / (k1 - k0)
            return {"k_star": round(k_star, 9), "power": round(p0 + w * (p1 - p0), 6),
                    "bracket": [k0, k1], "method": "linear_interp"}
    return {"k_star": round(k_star, 9), "power": None, "bracket": None, "method": "linear_interp"}


def _interp_k_for_rate(ks: list, rates: list, rate: float) -> dict:
    """把「每 720 天的对数超额」映射到 k 轴(线性内插,单调段)。"""
    pts = [(k, r) for k, r in zip(ks, rates) if r is not None]
    if not pts:
        return {"k_star": None, "bracket": None, "method": "linear_interp"}
    if rate <= pts[0][1]:
        return {"k_star": pts[0][0], "bracket": [pts[0][0], pts[0][0]],
                "method": "linear_interp(clamped)"}
    if rate >= pts[-1][1]:
        return {"k_star": pts[-1][0], "bracket": [pts[-1][0], pts[-1][0]],
                "method": "linear_interp(clamped)"}
    for (k0, r0), (k1, r1) in zip(pts, pts[1:]):
        if r0 <= rate <= r1:
            w = 0.0 if r1 == r0 else (rate - r0) / (r1 - r0)
            return {"k_star": round(k0 + w * (k1 - k0), 9), "bracket": [k0, k1],
                    "method": "linear_interp"}
    return {"k_star": None, "bracket": None, "method": "linear_interp"}


def verdict_of(rep: dict) -> dict:
    """判据(写死在跑之前):① 本底偏松优先;其次 ④ 里最小的真实量级(月频 2022 起)内插检验力。"""
    curve = rep.get("curve", {})
    arms = curve.get("arms", {})
    # ① 本底偏松
    loose = []
    for arm, per_k in arms.items():
        z = per_k.get("0.0", {})
        ci = z.get("power_ci95") or [None, None]
        if ci[0] is not None and ci[0] > 0.10:
            loose.append({"arm": arm, "zero_power": z.get("power"), "ci_low": ci[0]})
    if loose:
        return {"verdict": "本底偏松", "branch": "loose_null",
                "detail": loose,
                "text": "本底偏松 —— 零信号档的 ≥0.95 种子占比的二项区间下沿 > 0.10,先报",
                "rules": VERDICT_RULES}
    # ④ 真实量级(取最小的:月频 2022 起)
    place = rep.get("real_placement", {})
    take = place.get("taken", "no_2021/momentum_60d_m")
    entry = place.get("items", {}).get(take, {})
    k_star = entry.get("k_star")
    per_arm = {}
    # 两臂的内插检验力在 placement["per_arm"] 里(按臂聚合),不在单个 item 里 ——
    # 早前写成 entry.get("per_arm") ⇒ 恒空 ⇒ 判语永远落到「边界」兜底。
    for arm, it in (place.get("per_arm") or {}).items():
        per_arm[arm] = it.get("power_interp")
    if k_star is None or not per_arm or any(v is None for v in per_arm.values()):
        return {"verdict": "边界", "branch": "border",
                "detail": {"take": take, "k_star": k_star, "per_arm": per_arm},
                "text": "边界(真实量级没能映射到 k 轴上,按最保守的一档)", "rules": VERDICT_RULES}
    vals = list(per_arm.values())
    if all(v >= 0.80 for v in vals):
        return {"verdict": "看得见", "branch": "visible", "detail": {"take": take, "k_star": k_star,
                                                                    "per_arm": per_arm},
                "text": "这把尺在本账量级的信号上看得见 —— T-480 ⑥ 的缺口来自合成世界太短",
                "rules": VERDICT_RULES}
    if any(v < 0.50 for v in vals):
        return {"verdict": "检验力不足", "branch": "blind", "detail": {"take": take, "k_star": k_star,
                                                                        "per_arm": per_arm},
                "text": "这把尺在本账量级上检验力不足 —— 自检不能给 T-480 的分位背书",
                "rules": VERDICT_RULES}
    return {"verdict": "边界", "branch": "border", "detail": {"take": take, "k_star": k_star,
                                                              "per_arm": per_arm},
            "text": "边界", "rules": VERDICT_RULES}


# ── 汇总 ──────────────────────────────────────────────────────────────────────
def merge() -> dict:
    out_dir = _out_dir()
    raw = list(out_dir.glob("curve_*.json")) + list(out_dir.glob("regress_*.json")) \
        + list(out_dir.glob("shrink_*.json"))
    buckets: dict = {}
    for p in raw:
        try:
            c = json.loads(p.read_text(encoding="utf-8"))
        except Exception:                                            # noqa: BLE001
            continue
        if "error" in c:
            continue
        key = (c["world"], c["bucket_i"], c["arm_j"])
        buckets.setdefault(key, []).append(c)

    curve_arms: dict = {}
    for (world, bucket_i, arm_j), cells in sorted(buckets.items()):
        arm = ARMS[arm_j][0]
        asm = _assemble(cells)
        st = _cell_stats(asm)
        st.update({"world": world, "bucket_i": bucket_i, "k": K_BUCKETS[bucket_i]
                   if world != "regress" else REGRESS["k"], "arm": arm, "seeds": asm["seeds"]})
        if world == "curve":
            curve_arms.setdefault(arm, {})[str(K_BUCKETS[bucket_i])] = st
        elif world == "regress":
            curve_arms.setdefault(f"__regress__{arm}", {})["regress"] = st
        elif world == "shrink":
            curve_arms.setdefault(f"__shrink__{arm}", {})["shrink"] = st

    # ④ 真实账本放到曲线上
    items: dict = {}
    for window, w in REAL_LEDGER.items():
        for arm, _bench, _sched, _ in ARMS:
            log_excess = w[arm]
            per720 = log_excess * 720.0 / w["days"]
            per_day = log_excess / w["days"]
            arm_st = curve_arms.get(arm, {})
            ks = [float(k) for k in sorted(arm_st.keys(), key=float)]
            rates = [arm_st[k]["actual_log_median"] for k in sorted(arm_st.keys(), key=float)]
            powers = [arm_st[k]["power"] for k in sorted(arm_st.keys(), key=float)]
            kmap = _interp_k_for_rate(ks, rates, per720)
            pinc = _interp_power(ks, powers, kmap["k_star"]) if kmap["k_star"] is not None else \
                {"k_star": None, "power": None, "bracket": None, "method": "linear_interp"}
            items[f"{window}/{arm}"] = {
                "window": window, "arm": arm, "real_log_excess": log_excess,
                "real_days": w["days"], "real_log_excess_per_720d": round(per720, 8),
                "real_log_excess_per_day": round(per_day, 10),
                "k_star": kmap["k_star"], "k_bracket": kmap["bracket"],
                "k_map_method": kmap["method"], "power_interp": pinc["power"],
                "power_bracket": pinc["bracket"], "power_method": pinc["method"],
            }
    # 判据取的那个:月频 2022 起(最小)
    taken = "no_2021/momentum_60d_m"
    per_arm = {}
    if taken in items:
        for arm, _b, _s, _ in ARMS:
            e = items.get(f"no_2021/{arm}", {})
            per_arm[arm] = {"power_interp": e.get("power_interp"),
                            "k_star": e.get("k_star"), "k_bracket": e.get("k_bracket"),
                            "real_log_excess_per_720d": e.get("real_log_excess_per_720d")}
    placement = {"taken": taken, "items": items, "per_arm": per_arm,
                 "note": "内插:把真实账本的每 720 天对数超额映射到 k 轴(线性),再在检验力曲线上线性内插"}

    # ③ 最小可见强度
    min_visible: dict = {}
    for arm, per_k in curve_arms.items():
        if arm.startswith("__"):
            continue
        first = None
        for k in sorted(per_k.keys(), key=float):
            if (per_k[k]["power"] or 0) >= 0.80:
                first = float(k)
                break
        min_visible[arm] = {"first_k_with_power_ge_080": first}
    joint = None
    arms_list = [a for a in curve_arms if not a.startswith("__")]
    if arms_list:
        for k in sorted(set().union(*[set(curve_arms[a].keys()) for a in arms_list]), key=float):
            ps = [curve_arms[a].get(k, {}).get("power") for a in arms_list]
            if all((p is not None and p >= 0.80) for p in ps):
                joint = float(k)
                break
    min_visible["joint_both_arms"] = {"first_k_with_power_ge_080": joint}

    # ⑥ 与 T-480 实测(9/12、8/12)的对照:本卡读数是否落在那两个比例的二项区间内
    regress_check: dict = {}
    for arm, expect in ((ARMS[0][0], REGRESS["expect_w"]), (ARMS[1][0], REGRESS["expect_m"])):
        exp_ci = _binom_ci(expect, REGRESS["seeds"])
        entry: dict = {}
        for world, label in (("regress", "⑥a"), ("shrink", "⑥b")):
            st = curve_arms.get(f"__{world}__{arm}", {}).get(world)
            if not st or not st.get("n_seeds"):
                continue
            k_ge, n = st["n_ge_095"], st["n_seeds"]
            prop = k_ge / n
            inside = (exp_ci[0] is not None and exp_ci[1] is not None
                      and exp_ci[0] <= prop <= exp_ci[1])
            entry[label] = {"n_ge_095": k_ge, "n_seeds": n, "power": st["power"],
                             "power_ci95": st["power_ci95"],
                             "t480_expect_n": expect, "t480_expect_prop": expect / REGRESS["seeds"],
                             "t480_expect_ci95": list(exp_ci),
                             "inside_t480_binomial": bool(inside)}
        regress_check[arm] = entry

    rep = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "card": "T-481",
        "world": {"coins": N_COINS, "hist_days": N_HIST, "trade_days": N_TRADE,
                  "daily_noise": NOISE, "cost_bps": COST_BPS, "k_buckets": list(K_BUCKETS),
                  "seeds_per_bucket": SEEDS_PER_BUCKET, "draws_per_seed": DRAWS_PER_SEED,
                  "seed_formula": "481000 + 1000·i + 100·j + n"},
        "null_version": "T-480 的 BTC 锚定固定列序置换(BTC 保留自己的分)",
        "arms": {a[0]: {"bench_arm": a[1], "sched": a[2]} for a in ARMS},
        "curve": {"arms": curve_arms},
        "min_visible_strength": min_visible,
        "regress_check": regress_check,
        "real_placement": placement,
        "real_ledger_reference": REAL_LEDGER,
        "house_rules": HOUSE_RULES,
        "verdict_rules": VERDICT_RULES,
    }
    rep["verdict"] = verdict_of(rep)
    FINAL_JSON.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    write_report(rep)
    return rep


def _fmt(v, nd=6):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def write_report(rep: dict) -> None:
    """从结果 JSON 生成报告(检验 / 挖掘两半)。"""
    curve = rep["curve"]["arms"]
    arms = [a[0] for a in ARMS]
    L: list[str] = []
    L.append("# T-481 —— BTC 锚定随机本底的检验力曲线:多大的信号这把尺才看得见")
    L.append("")
    L.append(f"*生成:{rep['generated_at']} · 卡 T-481 · 作者 lane-c*")
    L.append("")
    L.append("## 问题 0(先答)")
    L.append("")
    L.append("- **0a 落在哪一层**:pod 的**随机本底这把尺**本身。名册里 β+ 60 日两本 ② 账"
             "(momentum_60d_w / momentum_60d_m)的前向证据要靠这把尺判强弱;本卡不建仓、不调权重、"
             "不改生产表,只量尺的检验力。")
    L.append("- **0b 读因还是反射**:这把尺不读市场,读的是**尺自己的读数**(合成世界里的分位);不碰价。")
    L.append("- **0c 传统资管老路吗**:不是 —— 不选规则机器、不回测挑参数、不做资产类别分桶;"
             "判据在跑之前写死,哪一档都不改规则、不改生产、不回头改 T-480 的判语。")
    L.append("")
    L.append("## 世界与口径(写死在跑之前)")
    L.append("")
    w = rep["world"]
    L.append(f"- 合成世界:{w['coins']} 币(一枚当 BTC 锚)· 历史 {w['hist_days']} 天 + 交易 "
             f"{w['trade_days']} 天 · 日噪声 {w['daily_noise']} · 成本 {w['cost_bps']}bp(生产)")
    L.append(f"- 信号强度 k:{w['k_buckets']}(每日);分数 = 生产 `combo_signal_60`;"
             f"漂移按**上一日分数**的截面排名给(最高名 +k、最低名 −k、中间线性)")
    L.append(f"- 每档每臂 {w['seeds_per_bucket']} 个种子 × 每种子 {w['draws_per_seed']} 次抽样;"
             f"种子 = `{w['seed_formula']}`")
    L.append(f"- 本底:{rep['null_version']};分位只用 `src/data/evaluation/apparatus.py`")
    L.append("")
    L.append("## 第一半 · 检验:这把尺的检验力曲线")
    L.append("")
    L.append("## ① 零信号档(k=0):本底自检")
    L.append("")
    L.append("| 臂 | 种子数 | 分位 ≥ 0.95 的种子 | 占比 | 二项 95% 区间 | 分位中位 | 分位最小 | KS p |")
    L.append("|---|---|---|---|---|---|---|---|")
    for arm in arms:
        z = curve.get(arm, {}).get("0.0")
        if not z:
            continue
        L.append(f"| {arm} | {z['n_seeds']} | {z['n_ge_095']} | {_fmt(z['power'])} | "
                 f"[{_fmt((z['power_ci95'] or [None, None])[0])}, "
                 f"{_fmt((z['power_ci95'] or [None, None])[1])}] | {_fmt(z['pct_median'])} | "
                 f"{_fmt(z['pct_min'])} | {_fmt((z['ks'] or {}).get('ks_p'))} |")
    L.append("")
    L.append("(期望占比 0.05;区间下沿 > 0.10 ⇒「本底偏松」,见 §⑦ 判语)")
    L.append("")
    L.append("## ② 检验力曲线(每档每臂)")
    L.append("")
    L.append("| k | 臂 | 种子数 | 检验力(分位 ≥ 0.95 占比) | 二项 95% 区间 | 分位中位 | 分位最小 | "
             "实际对数超额中位(每 720 天) | 每天 |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for k in [str(x) for x in rep["world"]["k_buckets"]]:
        for arm in arms:
            s = curve.get(arm, {}).get(k)
            if not s:
                continue
            ci = s["power_ci95"] or [None, None]
            L.append(f"| {k} | {arm} | {s['n_seeds']} | {_fmt(s['power'])} | "
                     f"[{_fmt(ci[0])}, {_fmt(ci[1])}] | {_fmt(s['pct_median'])} | "
                     f"{_fmt(s['pct_min'])} | {_fmt(s['actual_log_median'])} | "
                     f"{_fmt(s['actual_log_per_day_median'], 9)} |")
    L.append("")
    L.append("## ③ 最小可见强度")
    L.append("")
    mv = rep["min_visible_strength"]
    for arm in arms:
        kv = mv.get(arm, {}).get("first_k_with_power_ge_080")
        st = curve.get(arm, {}).get(str(kv)) if kv is not None else None
        ex = (f"该档实际对数超额中位 = {_fmt(st['actual_log_median'])}"
              f"(每 720 个交易日 —— 曲线世界本身就是 720 天,不再折算)") if st else "该档读数缺"
        L.append(f"- {arm}:检验力第一次 ≥ 0.80 的 k 档 = **{_fmt(kv)}** · {ex}")
    jkv = mv.get("joint_both_arms", {}).get("first_k_with_power_ge_080")
    jex = []
    for arm in arms:
        st = curve.get(arm, {}).get(str(jkv)) if jkv is not None else None
        jex.append(f"{arm} {_fmt(st['actual_log_median']) if st else '—'}")
    L.append(f"- 两臂都 ≥ 0.80 的最小 k 档 = **{_fmt(jkv)}** · 该档实际对数超额中位(每 720 天):"
             + "; ".join(jex))
    L.append("")
    L.append("## 第二半 · 挖掘:用这条曲线看真实账本")
    L.append("")
    L.append("## ④ 把真实账本放到这条曲线上(T-480 的实测)")
    L.append("")
    L.append("| 窗 | 臂 | 真实对数超额 | 天数 | 折成每 720 天 | 落在哪两档之间 | k* | 内插检验力 |")
    L.append("|---|---|---|---|---|---|---|---|")
    for key, it in rep["real_placement"]["items"].items():
        br = it.get("k_bracket")
        brs = f"{_fmt(br[0])} – {_fmt(br[1])}" if br else "—"
        L.append(f"| {it['window']} | {it['arm']} | {_fmt(it['real_log_excess'])} | {it['real_days']} | "
                 f"{_fmt(it['real_log_excess_per_720d'], 6)} | {brs} | {_fmt(it['k_star'], 6)} | "
                 f"{_fmt(it['power_interp'])} |")
    L.append("")
    L.append(f"判据取的是 **{rep['real_placement']['taken']}**(最小的那个真实量级)。"
             f"映射与内插都是**线性内插**({rep['real_placement']['note']})。")
    L.append("")
    L.append("## ⑤ 换手 gap(实际臂 vs 抽样臂)")
    L.append("")
    L.append("| k | 臂 | 最大 | 中位 | > 20% 的种子数 |")
    L.append("|---|---|---|---|---|")
    for k in [str(x) for x in rep["world"]["k_buckets"]]:
        for arm in arms:
            s = curve.get(arm, {}).get(k)
            if not s:
                continue
            L.append(f"| {k} | {arm} | {_fmt(s['turnover_gap_max'])} | "
                     f"{_fmt(s['turnover_gap_median'])} | {s['n_turnover_gap_over_max']} |")
    L.append("")
    over = []
    for k in [str(x) for x in rep["world"]["k_buckets"]]:
        for arm in arms:
            s = curve.get(arm, {}).get(k)
            if s and s.get("turnover_gap_over_max"):
                for item in s["turnover_gap_over_max"]:
                    over.append(f"k={k} / {arm} / 种子 n={item['n']}:gap {_fmt(item['gap'])}")
    L.append(f"换手 gap > 20% 的种子(单列):{'; '.join(over) if over else '无'}")
    L.append("")
    L.append("## ⑥ 复现 T-480 阶段 S(同一脚本、同一 k=0.004)")
    L.append("")
    reg = {k: v for k, v in curve.items() if k.startswith("__regress__")}
    shr = {k: v for k, v in curve.items() if k.startswith("__shrink__")}
    L.append("| 读数 | 臂 | 分位 ≥ 0.95 的种子 | 占 12 个种子的比例 | 二项 95% 区间 |")
    L.append("|---|---|---|---|---|")
    for arm in arms:
        r = reg.get(f"__regress__{arm}", {}).get("regress")
        if r:
            ci = r["power_ci95"] or [None, None]
            L.append(f"| ⑥a 复现 T-480 埋信号世界(10 币 / 120 天 / 60 次抽样) | {arm} | "
                     f"{r['n_ge_095']} / {r['n_seeds']} | {_fmt(r['power'])} | "
                     f"[{_fmt(ci[0])}, {_fmt(ci[1])}] |")
        s = shr.get(f"__shrink__{arm}", {}).get("shrink")
        if s:
            ci = s["power_ci95"] or [None, None]
            L.append(f"| ⑥b 本卡世界缩到同尺寸(k=0.004) | {arm} | {s['n_ge_095']} / {s['n_seeds']} | "
                     f"{_fmt(s['power'])} | [{_fmt(ci[0])}, {_fmt(ci[1])}] |")
    L.append("")
    L.append(f"T-480 实测:周频 {REGRESS['expect_w']} / 12、月频 {REGRESS['expect_m']} / 12。"
             "⑥a 是**流水线回归**(同一世界、同一置换、同一分位口径);⑥b 是本卡的世界构造"
             "(排名漂移)缩到同尺寸后的对照。")
    L.append("")
    rc = rep.get("regress_check", {})
    expect_by_arm = {ARMS[0][0]: REGRESS["expect_w"], ARMS[1][0]: REGRESS["expect_m"]}
    for arm in arms:
        e = rc.get(arm, {})
        exp = expect_by_arm.get(arm)
        expc = _binom_ci(exp, REGRESS["seeds"]) if exp is not None else (None, None)
        seg = [f"- {arm}:T-480 实测 {exp} / {REGRESS['seeds']}"
               f"(比例 {_fmt(exp / REGRESS['seeds']) if exp is not None else None},"
               f"二项 95% 区间 [{_fmt(expc[0])}, {_fmt(expc[1])}])"]
        for label in ("⑥a", "⑥b"):
            d = e.get(label)
            if not d:
                continue
            ins = "落在区间内" if d["inside_t480_binomial"] else "**落在区间外**"
            seg.append(f"{label} 本卡读数 {d['n_ge_095']} / {d['n_seeds']}"
                       f"(比例 {_fmt(d['power'])}){ins}")
        L.append("; ".join(seg) + "。")
    L.append("")
    L.append("两个合成世界的差别(若 ⑥b 与 ⑥a 不一致,这是原因):漂移定义 —— T-480 是 0.004·q 的"
             "因子线性漂移,本卡是**上一日分数排名的线性漂移**;分数来源 —— T-480 是 q+噪声,"
             "本卡是生产的 `combo_signal_60`。**⑥b 若落在区间外,按卡先报**:它只说明两个合成世界"
             "不同,不用来给尺的检验力下结论(⑥a 才是同一把尺的流水线回归)。")
    L.append("")
    L.append("## ⑦ 判语(判据在跑之前写死)")
    L.append("")
    v = rep["verdict"]
    L.append(f"**{v['verdict']}** —— {v['text']}")
    L.append("")
    for kk, vv in (v.get("rules") or {}).items():
        L.append(f"- `{kk}`: {vv}")
    L.append("")
    L.append("## ⑧ 探索性发现(假设之外)")
    L.append("")
    L.append("见 SYNC 的最终回复。")
    L.append("")
    REPORT_MD.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"[t481] 报告 → {REPORT_MD}", flush=True)


# ── 自检 ──────────────────────────────────────────────────────────────────────
def selftest() -> dict:
    out = {"ok": True, "checks": {}}
    # (a) 分数与生产逐位相同
    px, hist, days = build_world(999_001, 0.002, n_coins=6, n_hist=200, n_trade=60)
    sig_prod = BPM.combo_signal_60(px.ffill())
    mine = np.full((len(px), px.shape[1]), np.nan)
    for t in range(len(px)):
        s = _score_row(px.to_numpy(), t)
        if s is not None:
            mine[t] = s
    m = np.isfinite(mine) & np.isfinite(sig_prod.to_numpy())
    dmax = float(np.max(np.abs(mine[m] - sig_prod.to_numpy()[m]))) if m.any() else None
    out["checks"]["score_matches_production"] = {"max_abs_diff": dmax, "ok": dmax is not None and dmax < 1e-12}
    # (b) 漂移规格:最高名 +k、最低名 −k、中间线性
    sc = np.array([0.1, 0.2, 0.3, 0.4, 0.5, 0.6])
    dr = _drift_from_score(sc, 0.004)
    ok = abs(dr[-1] - 0.004) < 1e-12 and abs(dr[0] + 0.004) < 1e-12
    lin = np.allclose(np.diff(dr), 0.004 * 2 / (len(sc) - 1))
    out["checks"]["drift_spec"] = {"top": float(dr[-1]), "bottom": float(dr[0]),
                                   "linear": bool(lin), "ok": bool(ok and lin)}
    # (c) 本底:BTC 保留自己的分、其余币分数多重集不变、置换全程固定
    px2, hist2, days2 = build_world(999_002, 0.001, n_coins=8, n_hist=200, n_trade=60)
    sig2, arr2 = prepare_world(px2, hist2)
    perm = _make_perms(list(px2.columns), 1, 7)[0]
    sv = t480._permute_sig_anchored(arr2, days2, lambda d: True, perm)
    sig_arr = arr2["sig"]
    ok_btc, ok_multi = True, True
    for i, d in enumerate(days2):
        if not np.isfinite(sig_arr[i]).all():
            continue
        if not (np.isclose(sv[i][0], sig_arr[i][0], equal_nan=True)):
            ok_btc = False
        if not np.allclose(np.sort(sv[i][1:]), np.sort(sig_arr[i][1:])):
            ok_multi = False
    out["checks"]["null_anchored"] = {"btc_keeps_own_score": bool(ok_btc),
                                      "others_multiset_unchanged": bool(ok_multi),
                                      "ok": bool(ok_btc and ok_multi)}
    # (d) apparatus 的 NoOpNull 反向对照
    neg = {"raised": False}
    try:
        it = iter([0.0] * 10)
        apparatus.null_distribution(lambda rng: float(next(it)), 10, 1, actual=0.0)
    except Exception as e:                                           # noqa: BLE001
        neg["raised"] = True
        neg["error"] = f"{type(e).__name__}: {str(e)[:120]}"
    out["checks"]["apparatus_no_op_null"] = neg
    # (e) 端到端小跑
    t0 = time.time()
    cell = run_cell("curve", 1, 0, 0, draws=4, lo=0, hi=4)
    out["checks"]["end_to_end"] = {"ok": bool(cell.get("nulls")), "actual_log": cell.get("actual_log"),
                                   "n_nulls": len(cell.get("nulls") or []),
                                   "elapsed_s": round(time.time() - t0, 2)}
    # (f) 种子公式
    out["checks"]["seed_formula"] = {"sample": _seed_for(4, 1, 7),
                                     "expect": 481000 + 1000 * 4 + 100 * 1 + 7}
    out["checks"]["seed_formula"]["ok"] = out["checks"]["seed_formula"]["sample"] == \
        out["checks"]["seed_formula"]["expect"]
    # (g) 判据分支(用假读数跑一遍三条分支)
    def _fake(pw, pm):
        # 形状照 merge() 真正产出的结果:per_arm 在 placement 层(按臂聚合),
        # items[arm] 里只有该臂自己的 k_star / power_interp。
        rep = {"curve": {"arms": {a: {"0.0": {"power": 0.05, "power_ci95": [0.0, 0.15]}}
                                 for a in ("momentum_60d_w", "momentum_60d_m")}},
               "real_placement": {"taken": "no_2021/momentum_60d_m",
                                  "items": {"no_2021/momentum_60d_m": {"k_star": 0.0006}},
                                  "per_arm": {"momentum_60d_w": {"power_interp": pw},
                                              "momentum_60d_m": {"power_interp": pm}}}}
        return verdict_of(rep)["branch"]
    out["checks"]["verdict_branches"] = {"visible": _fake(0.9, 0.85), "blind": _fake(0.4, 0.6),
                                         "border": _fake(0.6, 0.7),
                                         "ok": (_fake(0.9, 0.85) == "visible"
                                                and _fake(0.4, 0.6) == "blind"
                                                and _fake(0.6, 0.7) == "border")}
    out["ok"] = all(c.get("ok", True) for c in out["checks"].values())
    print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
    return out


# ── 主流程 ────────────────────────────────────────────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser(description="T-481 BTC 锚定随机本底的检验力曲线")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--bench", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--regress", action="store_true")
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--nproc", type=int, default=min(12, os.cpu_count() or 4))
    ap.add_argument("--bucket", type=int, default=None)
    ap.add_argument("--arm", type=int, default=None,
                    help="只跑某一臂(0=周频 1=月频);用于把两臂拆到两个进程里并行")
    args = ap.parse_args()

    if args.selftest:
        r = selftest()
        return 0 if r["ok"] else 1
    if args.bench:
        return _bench(args.nproc)
    if args.run:
        run_curve(args.nproc, args.bucket, args.arm)
        run_regress(args.nproc)
        print("[t481] --merge 出结果 JSON 与报告", flush=True)
        return 0
    if args.regress:
        run_regress(args.nproc)
        return 0
    if args.merge or args.report:
        rep = merge()
        print(json.dumps(rep["verdict"], ensure_ascii=False, indent=1), flush=True)
        return 0
    ap.print_help()
    return 0


def _bench(nproc: int) -> int:
    """计时 + 效果量探针:一次抽样要多久、一档的真实超额有多大。"""
    t0 = time.time()
    px, hist, days = build_world(481000, 0.002)
    t_world = time.time() - t0
    t0 = time.time()
    sig, arr = prepare_world(px, hist)
    t_sig = time.time() - t0
    t0 = time.time()
    act, turn = _actual_arm(arr, days, "W7", "momentum_60d_w")
    t_act = time.time() - t0
    t0 = time.time()
    _G.update(arr=arr, days=days, sched="W7", arm="momentum_60d_w")
    _draw_one(_make_perms(list(px.columns), 1, 1)[0])
    t_draw = time.time() - t0
    print(json.dumps({"world_build_s": round(t_world, 2), "signal_s": round(t_sig, 3),
                      "actual_w7_s": round(t_act, 3), "one_draw_w7_s": round(t_draw, 3),
                      "n_days": len(days), "n_coins": px.shape[1]}, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
