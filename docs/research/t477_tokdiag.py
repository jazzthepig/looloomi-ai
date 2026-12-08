#!/usr/bin/env python3
"""T-477 诊断:tokenization 本底在纯噪声面板上的分位为什么偏低(0.225 vs 期望 ~0.5)。

只做诊断,不产生任何结论。三个变体跑同一块噪声面板(9 个种子):
  A 现状:随机篮子 = 从「面板 ∪ 篮子」(40 币)里按一次优先序取前 7(卡里的本底 v2),带成本
  B 同 A 但两臂成本 = 0(看是不是成本/换手把零分布整体上移)
  C 剂量对齐:随机篮子 = 从**非面板候选池**(21 币)里按一次优先序取 7
    —— 面板腿与力度(75% / 25%)完全不动,只换「选哪几个」;真篮子也在候选池里
用法: python3 docs/research/t477_tokdiag.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location("t477", HERE / "t477_selection_null.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

from src.data.evaluation.apparatus import null_distribution, percentile_of  # noqa: E402

N_DRAWS = 120
N_SEEDS = 9
PANEL_N = 33
BASKET_N = 7
EXTRA_N = 14          # 候选池比真篮子多出来的非面板币
COST = float(m.SELFTEST_COST_BPS) if hasattr(m, "SELFTEST_COST_BPS") else 10.0


def _panel(px, panel, days, cost):
    bk = m._nav_book(px, m._tok_benchmark(px, panel, days), days, cost, 0.90, "panel_hold")
    return float(bk[-1]["nav"] - 1.0)


def _actual(px, panel, basket, days, cost):
    bbd = {d: list(basket) for i, d in enumerate(days) if i == 0 or d.day == 1}
    bk = m._nav_book(px, m._tok_orders(px, panel, days, bbd), days, cost, 0.90, "tok")
    return float(bk[-1]["nav"] - 1.0), m._nav_turnover(bk), m._nav_cost(bk)


def _null_orders_dose(rng, px, panel, days, candidates, n_basket=7):
    """剂量对齐版:75% 面板腿不动,25% 篮子腿从非面板候选池里按一次优先序取 7。"""
    prio = [str(x) for x in rng.permutation(np.array(sorted(candidates), dtype=object))]
    by_day = {}
    for i, d in enumerate(days):
        if not (i == 0 or d.day == 1):
            continue
        avail = m._tok_avail(px, d)
        by_day[d] = [s for s in prio if s in avail][:n_basket]
    return m._tok_orders(px, panel, days, by_day)


def run_variant(variant: str, seed_panel: int, seed_null: int):
    n_coins = PANEL_N + BASKET_N + (EXTRA_N if variant == "C" else 0)
    px = m._synth(drift=0.0, drift_coins=(), seed=seed_panel, n_coins=n_coins)
    names = [f"C{j:02d}" for j in range(n_coins)]
    panel = tuple(names[:PANEL_N])
    basket = tuple(names[PANEL_N:PANEL_N + BASKET_N])
    candidates = tuple(names[PANEL_N:]) if variant == "C" else None
    days = list(px.index)
    cost = 0.0 if variant == "B" else COST
    bench_t = _panel(px, panel, days, cost)
    act_t, t_real, c_real = _actual(px, panel, basket, days, cost)
    draws, turns, costs, in_panel_counts = [], [], [], []

    def _draw(rng):
        if variant == "C":
            o = _null_orders_dose(rng, px, panel, days, candidates)
        else:
            o = m._tok_null_orders(rng, px, panel, days, extra_pool=set(basket), mode="v2")
        bk = m._nav_book(px, o, days, cost, 0.90, "null")
        turns.append(m._nav_turnover(bk))
        costs.append(m._nav_cost(bk))
        for d, w in o.items():
            in_panel_counts.append(sum(1 for s in w if s in panel) / max(1, len(w)))
        return float(bk[-1]["nav"] - 1.0) - bench_t

    ds = null_distribution(_draw, N_DRAWS, seed_null, actual=act_t - bench_t)
    return {
        "pct": round(float(percentile_of(act_t - bench_t, ds)), 4),
        "actual_excess": round(act_t - bench_t, 6),
        "null_mean": round(float(np.mean(ds)), 6),
        "null_sd": round(float(np.std(ds)), 6),
        "turn_real": round(t_real, 4), "turn_null": round(float(np.mean(turns)), 4),
        "cost_real": round(c_real, 6), "cost_null": round(float(np.mean(costs)), 6),
        "null_basket_panel_share": round(float(np.mean(in_panel_counts)), 4),
    }


def synth_bias(n_seeds: int = 200) -> None:
    """纯 RNG 层:「篮子腿 − 面板腿」这个差在合成面板上是不是零均值?
    (篮子 = 后生成的 7 个币;若合成面板本身有偏,噪声判据就量的是这个偏,不是本底。)"""
    from scipy.stats import norm  # noqa: F401  (只为对照;不依赖判据)
    gaps = []
    for k in range(n_seeds):
        px = m._synth(drift=0.0, drift_coins=(), seed=99100 + k, n_coins=40)
        names = [f"C{j:02d}" for j in range(40)]
        tot = px.iloc[-1] / px.iloc[0] - 1.0
        gaps.append(float(tot[names[33:]].mean() - tot[names[:33]].mean()))
    g = np.array(gaps)
    sd = float(g.std(ddof=1))
    print(json.dumps({
        "n_seeds": n_seeds,
        "mean_gap": round(float(g.mean()), 6),
        "sd_gap": round(sd, 6),
        "z_mean": round(float(g.mean() / sd), 4),
        "z_of_mean": round(float(g.mean() / (sd / np.sqrt(n_seeds))), 4),
        "first10": [round(float(x), 4) for x in g[:10]],
    }, ensure_ascii=False, indent=1))


def decompose() -> None:
    """把一条臂的 NAV 超额拆成「账本 vs 解析式」:0.25×(篮子腿 − 面板腿) − 成本。"""
    out = []
    for k in range(4):
        seed = 99100 + k
        px = m._synth(drift=0.0, drift_coins=(), seed=seed, n_coins=40)
        names = [f"C{j:02d}" for j in range(40)]
        panel, basket = tuple(names[:33]), tuple(names[33:])
        days = list(px.index)
        cost = COST
        bench_t = _panel(px, panel, days, cost)
        act_t, t_real, c_real = _actual(px, panel, basket, days, cost)
        tot = px.iloc[-1] / px.iloc[0] - 1.0
        r_p33 = float(tot[list(panel)].mean())
        r_b7 = float(tot[list(basket)].mean())
        out.append({
            "seed": seed,
            "nav_excess": round(act_t - bench_t, 6),
            "analytic_0.25*(Rb7-Rp33)": round(0.25 * (r_b7 - r_p33), 6),
            "gap": round((act_t - bench_t) - 0.25 * (r_b7 - r_p33), 6),
            "cost": round(c_real, 6), "turn": round(t_real, 4),
            "R_p33": round(r_p33, 6), "R_b7": round(r_b7, 6),
        })
    print(json.dumps(out, ensure_ascii=False, indent=1))


def main() -> None:
    if "--synth" in sys.argv:
        synth_bias()
        return
    if "--decomp" in sys.argv:
        decompose()
        return
    out = {}
    for variant in ("A", "B", "C"):
        rows = [run_variant(variant, 99100 + k, 9781 + k) for k in range(N_SEEDS)]
        pcts = [r["pct"] for r in rows]
        out[variant] = {
            "pcts": pcts,
            "median": round(float(np.median(pcts)), 4),
            "mean": round(float(np.mean(pcts)), 4),
            "n_ge_095": int(sum(1 for p in pcts if p >= 0.95)),
            "row0": rows[0],
        }
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
