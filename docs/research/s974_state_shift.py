#!/usr/bin/env python3
"""S-974 / S-974b 的登记检验(台账 S-974,2026-12-07 16:25 UTC 预注册;写于算任何一天的速度之前)。

读数 = 生产 `state_shift_daily`(同一份纯函数 `src/data/state/state_shift.py` 算的,经公开接口 `/api/v1/state/shifts` 取);
① = `multiplier_daily.core_u_replay`(私有导出 s962_feature_matrix.json 的 targets + 之后几天的补充文件)。

    python3 docs/research/s974_state_shift.py --selftest
    python3 docs/research/s974_state_shift.py --shifts shifts.json --core s962_feature_matrix.json [--core-extra extra.json] --out s974_results.json

一、设计质量回看(只报):段 = ① 收盘相对此前 20 天最高收盘的回撤**第一次**跌破 −15% 的日子(两段间隔 ≥ 30 天);
    P1 = 全空间「剧烈」(p5 ≥ 0.95)在段起点 ±5 天内亮过的段的比例(事前 ≥ 80%);P2 = 「剧烈」天数占比(事前 ≤ 8%)。
二、S-974b「因先动」:信号 = 因子空间 pc5 ≥ 0.90(10 天内只取第一次);结果 = 之后第 1–10 天反射空间 pr5 ≥ 0.90 出现过;
    基率 = 任一天之后 1–10 天出现过的频率;零分布 = 信号序列环形平移 1,000 次(位移 ≥ 30 天);判据 (a) 条件频率 > 基率、
    (b) 单侧 p ≤ 0.10、(c) 前后两半同号,三条都要。反方向(反射先动 → 因子跳档)同法另报;探索:因子跳档后 ① 10 天收益 − 基率。
样本 = 2023-06-01 → 最后一天(三个读数都有的日子)。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import statistics
from typing import Optional

HOUSE_RULES = {
    "layer": "状态 → ⓪ 案卷(描述读数:场移动得多快、哪几维在动;不进规则、不动钱、不进风险台)",
    "ruler": "设计质量:回撤段起点 ±5 天内「剧烈」亮的比例与剧烈天数占比;S-974b:因子维跳档之后 1–10 天反射维跳档的条件频率对基率"
             "(信号序列环形平移零分布、前后两半同号)",
    "uses": ["CYCLE"],
    "rulings": {"① 只做多现货": "没碰:只描述场的移动,不持仓、不改持仓",
                "条件 = 盯不是单": "没碰:输出是 ⓪ 案卷的一段与一条提醒,不是单;签字是人的",
                "空单是票、要 ⓪ 签名": "没碰",
                "不提前止盈": "没碰"},
    "varies": {"状态读法": "S-974:在相似态概率(S-962)与周期向量(cycle_vector,慢)之外加快的一层 —— 53 键 1 / 5 / 20 天变化对"
                           "各自历史的速度分位,因子维 / 反射维分开"},
    "lookbacks": {"speed_1d": (1, "describe"), "speed_5d": (5, "describe"), "speed_20d": (20, "describe"),
                  "zscore_history": (365, "data_gate"), "speed_percentile_history": (365, "data_gate"),
                  "episode_high": (20, "describe"), "lead_window": (10, "describe"),
                  "field_keys_mom_200_dist_200": (200, "describe"), "dist_200_crossing": (200, "warn")},
}

START = "2023-06-01"
JOLT, SIG = 0.95, 0.90
EP_DD, EP_LOOK, EP_GAP, EP_WIN = -0.15, 20, 30, 5
LAG_MAX, REFRACTORY, N_SHIFT, MIN_SHIFT = 10, 10, 1000, 30
SEED = 974


def episodes(core: dict[str, float], days: list[str]) -> list[str]:
    """段起点:收盘相对此前 EP_LOOK 天(含当天之前)最高收盘的回撤第一次 ≤ EP_DD;两段间隔 ≥ EP_GAP 天。"""
    out: list[str] = []
    cd = sorted(core)
    for i, d in enumerate(cd):
        if d < days[0] or d > days[-1]:
            continue
        lo = dt.date.fromisoformat(d) - dt.timedelta(days=EP_LOOK)
        prior = [core[x] for x in cd[:i] if dt.date.fromisoformat(x) >= lo]
        if not prior:
            continue
        dd = core[d] / max(prior) - 1.0
        if dd <= EP_DD and (not out or (dt.date.fromisoformat(d) - dt.date.fromisoformat(out[-1])).days >= EP_GAP):
            out.append(d)
    return out


def first_signals(flags: list[bool], refractory: int = REFRACTORY) -> list[int]:
    out, last = [], -10**9
    for i, f in enumerate(flags):
        if f and i - last >= refractory:
            out.append(i)
            last = i
    return out


def hit_after(sig_idx: list[int], target: list[bool], lag_max: int = LAG_MAX) -> list[bool]:
    n = len(target)
    return [any(target[j] for j in range(i + 1, min(n, i + lag_max + 1))) for i in sig_idx if i + lag_max < n]


def lead_test(signal: list[bool], target: list[bool], rng: random.Random) -> dict:
    n = len(signal)
    sig = first_signals(signal)
    hits = hit_after(sig, target)
    base_hits = hit_after(list(range(n)), target)
    cond = sum(hits) / len(hits) if hits else None
    base = sum(base_hits) / len(base_hits) if base_hits else None
    null = []
    for _ in range(N_SHIFT):
        k = rng.randrange(MIN_SHIFT, n - MIN_SHIFT) if n > 2 * MIN_SHIFT else 0
        sh = signal[k:] + signal[:k]
        h = hit_after(first_signals(sh), target)
        null.append(sum(h) / len(h) if h else 0.0)
    p = (sum(1 for x in null if x >= cond) + 1) / (len(null) + 1) if cond is not None else None
    half = n // 2
    halves = []
    for lo, hi in ((0, half), (half, n)):
        s_idx = [i for i in sig if lo <= i < hi]
        hh = hit_after(s_idx, target)
        bb = hit_after(list(range(lo, hi)), target)
        halves.append(None if not hh or not bb else round(sum(hh) / len(hh) - sum(bb) / len(bb), 4))
    ok = (cond is not None and base is not None and cond > base and p is not None and p <= 0.10
          and all(x is not None and x > 0 for x in halves))
    return {"n_signals": len(sig), "n_scored": len(hits), "cond": None if cond is None else round(cond, 4),
            "base": None if base is None else round(base, 4), "p_shift": None if p is None else round(p, 4),
            "halves_diff": halves, "pass": bool(ok)}


def fwd_ret(core: dict[str, float], d: str, h: int = 10) -> Optional[float]:
    e = (dt.date.fromisoformat(d) + dt.timedelta(days=h)).isoformat()
    return core[e] / core[d] - 1.0 if d in core and e in core else None


def evaluate(shifts: list[dict], core: dict[str, float]) -> dict:
    rows = [r for r in sorted(shifts, key=lambda r: r["d"]) if r["d"] >= START]
    rows = [r for r in rows if r.get("p5") is not None and r.get("pc5") is not None and r.get("pr5") is not None]
    days = [r["d"] for r in rows]
    if len(days) < 200:
        return {"ok": False, "why": f"only {len(days)} days with all three readings"}
    jolt = [r["p5"] >= JOLT for r in rows]
    eps = episodes(core, days)
    pos = {d: i for i, d in enumerate(days)}
    lit = []
    for e in eps:
        lo, hi = dt.date.fromisoformat(e) - dt.timedelta(days=EP_WIN), dt.date.fromisoformat(e) + dt.timedelta(days=EP_WIN)
        lit.append(any(jolt[pos[d]] for d in days if lo <= dt.date.fromisoformat(d) <= hi))
    p1 = sum(lit) / len(lit) if lit else None
    p2 = sum(jolt) / len(jolt)
    cause = [r["pc5"] >= SIG for r in rows]
    refl = [r["pr5"] >= SIG for r in rows]
    rng = random.Random(SEED)
    fwd = lead_test(cause, refl, rng)
    rev = lead_test(refl, cause, random.Random(SEED + 1))
    sig = first_signals(cause)
    r_sig = [fwd_ret(core, days[i]) for i in sig]
    r_all = [fwd_ret(core, d) for d in days]
    r_sig = [x for x in r_sig if x is not None]
    r_all = [x for x in r_all if x is not None]
    explore = {"core_10d_after_cause_jolt": round(statistics.mean(r_sig), 4) if r_sig else None,
               "core_10d_all_days": round(statistics.mean(r_all), 4) if r_all else None, "n": len(r_sig)}
    return {"ok": True, "window": [days[0], days[-1]], "n_days": len(days),
            "design_check": {"episodes": [{"start": e, "jolt_within_5d": b} for e, b in zip(eps, lit)],
                             "P1_share_of_episodes_lit": None if p1 is None else round(p1, 4), "P1_expected": ">= 0.80",
                             "P2_share_of_days_in_jolt": round(p2, 4), "P2_expected": "<= 0.08"},
            "S974b_cause_then_reflection": fwd, "reverse_reflection_then_cause": rev, "exploratory": explore,
            "verdict_S974b": "pass" if fwd["pass"] else "fail"}


def _selftest() -> None:
    rng = random.Random(1)
    days = [(dt.date(2023, 1, 1) + dt.timedelta(days=i)).isoformat() for i in range(1200)]
    core, lvl = {}, 1.0
    shifts = []
    cause_hot = set()
    for i, d in enumerate(days):
        crash = 700 <= i < 706
        lvl *= (0.95 if crash else 1 + rng.gauss(0, 0.01))
        core[d] = lvl
        pc = 0.97 if (i % 97 == 0) else rng.random() * 0.85
        if pc >= SIG:
            cause_hot.add(i)
        pr = 0.97 if any((i - k) in cause_hot for k in range(1, 4)) else rng.random() * 0.85
        p5 = 0.99 if crash else rng.random() * 0.9
        shifts.append({"d": d, "p5": p5, "pc5": pc, "pr5": pr})
    res = evaluate(shifts, core)
    assert res["ok"] and res["design_check"]["episodes"], res
    assert res["design_check"]["episodes"][0]["jolt_within_5d"] is True
    assert res["S974b_cause_then_reflection"]["pass"] is True, res["S974b_cause_then_reflection"]
    assert res["reverse_reflection_then_cause"]["cond"] <= res["S974b_cause_then_reflection"]["cond"]
    shuffled = [dict(s, pr5=rng.random() * 0.95) for s in shifts]
    assert evaluate(shuffled, core)["S974b_cause_then_reflection"]["pass"] is False
    print("selftest ok")


def _load_core(path: str, extra: Optional[str]) -> dict[str, float]:
    j = json.load(open(path))
    core = {d: float(v) for d, v in j["targets"]["core_u_replay"]}
    if extra:
        for d, v in json.load(open(extra)):
            core[d] = float(v)
    return core


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--shifts")
    ap.add_argument("--core")
    ap.add_argument("--core-extra")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.selftest:
        _selftest()
        return
    shifts = json.load(open(a.shifts))
    shifts = shifts.get("rows", shifts) if isinstance(shifts, dict) else shifts
    res = evaluate(shifts, _load_core(a.core, a.core_extra))
    txt = json.dumps(res, ensure_ascii=False, indent=1)
    if a.out:
        open(a.out, "w").write(txt)
    print(txt)


if __name__ == "__main__":
    main()
