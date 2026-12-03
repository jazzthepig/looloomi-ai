"""T-471:查 S-962 的三处可能的错 + 已知污染(2026-10-12 血脉台阶)对 crypto_core 两格的影响。

(a) pit_matrix 是否真的只用严格更早的值(造一个未来值改动,看过去的 z 不变);
(b) neighbors 的候选是否全部 ≤ d − H 且有 H 天结果 —— 逐条查每个候选的**实现日**;
(c) 无条件频率 p_unc 是否也只用 d 之前已实现的日子 —— 逐日算「诚实」的 p_unc(只含实现日 ≤ d 的日子)并比;
③ 污染:crypto_core 的水平序列来自 core_u_replay,2026-10-12 有一次 +8.2% 的血脉台阶 —— 量它对 20/60 两格的影响。

产物: docs/research/t471_checks.json
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from t471_spref import load_sp  # noqa: E402

SP, SP_SHA = load_sp()
OUT = os.path.join(HERE, "t471_checks.json")
START = "2022-01-01"
STEP_D = "2026-10-12"          # T-469 指出的血脉台阶位置


def fwd_with_dates(levels, h):
    """SP.forward_returns 的同款实现,但同时给每个 d 的**实现日**(用于查有没有偷看未来)。"""
    ds = [d for d, _ in levels]
    vs = dict(levels)
    out = {}
    j = 0
    for i, d in enumerate(ds):
        target = (dt.date.fromisoformat(d) + dt.timedelta(days=h)).isoformat()
        j = max(j, i)
        while j < len(ds) and ds[j] < target:
            j += 1
        if j < len(ds) and (dt.date.fromisoformat(ds[j]) - dt.date.fromisoformat(target)).days <= 5 and vs[d]:
            out[d] = (vs[ds[j]] / vs[d] - 1.0, ds[j])
    return out


def bss(rows, h=20, seed=962, n_boot=1000):
    if not rows:
        return {"n": 0}
    p = np.array([r["p"] for r in rows]); q = np.array([r["p_unc"] for r in rows]); y = np.array([r["y"] for r in rows])
    a, b = (p - y) ** 2, (q - y) ** 2
    rng = np.random.default_rng(seed)
    n, blk = len(y), max(1, h)
    starts = np.arange(0, max(1, n - blk + 1))
    boots = []
    for _ in range(n_boot):
        idx = np.concatenate([np.arange(s, min(n, s + blk)) for s in rng.choice(starts, size=math_ceil(n / blk))])[:n]
        boots.append(1 - a[idx].mean() / b[idx].mean())
    lo, hi = np.percentile(boots, [5, 95])
    return {"n": n, "bs_knn": round(float(a.mean()), 5), "bs_unc": round(float(b.mean()), 5),
            "bss": round(float(1 - a.mean() / b.mean()), 4),
            "bss_ci90": [round(float(lo), 4), round(float(hi), 4)]}


def math_ceil(x):
    return int(-(-x // 1))


async def build():
    from src.data.style.header import _read_all
    fm = await _read_all("feature_matrix_daily", {"select": "d,f", "d": "gte.2019-01-01", "order": "d.asc"})
    levels = await SP.load_levels()
    return fm, levels


def check_a(fm, dates_ref=None):
    """(a) pit_matrix 的 z 值只用严格更早的行:改未来某行的取值,过去的 z 必须逐位不变。"""
    rows = [{"d": r["d"], "f": {k: (r.get("f") or {}).get(k) for k in SP.KEYS}} for r in fm]
    d0, X0 = SP.pit_matrix(rows)
    j = len(rows) // 2
    mod = [dict(r) for r in rows]
    f = dict(mod[j].get("f") or {})
    for k in f:
        v = f[k]
        if isinstance(v, (int, float)) and np.isfinite(v):
            f[k] = v + 100.0
    mod[j] = {**mod[j], "f": f}
    d1, X1 = SP.pit_matrix(mod)
    same_past = bool(np.array_equal(np.nan_to_num(X0[:j], nan=-999), np.nan_to_num(X1[:j], nan=-999)))
    changed_at = bool(not np.array_equal(np.nan_to_num(X0[j:], nan=-999), np.nan_to_num(X1[j:], nan=-999)))
    return {"rows": len(rows), "perturbed_index": j, "perturbed_date": d0[j],
            "past_z_unchanged": same_past, "at_or_after_changed": changed_at,
            "verdict": "z 只用严格更早的值 ✓" if same_past and changed_at else "✗ 有未来泄漏"}


def main():
    fm, levels = asyncio.run(build())
    dates, X = SP.pit_matrix([{"d": r["d"], "f": {k: (r.get("f") or {}).get(k) for k in SP.KEYS}} for r in fm])
    last = dates[-1]
    out = {"built_at": dt.datetime.now(dt.timezone.utc).isoformat(), "state_prob_sha256": SP_SHA,
           "vector_days": len(dates), "last_vector_date": last,
           "level_span": {k: [v[0][0], v[-1][0], len(v)] for k, v in levels.items()}}

    # ── (a) ──
    out["check_a_pit_matrix"] = check_a(fm)
    print("a:", out["check_a_pit_matrix"]["verdict"], flush=True)

    # ── (b)(c):逐测试日查近邻候选与 p_unc 的实现日 ──
    per_target = {}
    for tgt in ("majors", "alts", "global_equities", "gold", "crypto_core"):
        for h in SP.HORIZONS:
            t0 = time.time()
            fwd_d = fwd_with_dates(levels[tgt], h)
            fwd = {k: v[0] for k, v in fwd_d.items()}
            end = (dt.date.fromisoformat(last) - dt.timedelta(days=h)).isoformat()
            nb_future = 0          # 近邻里实现日晚于 d 的条数
            nb_total = 0
            nb_maxlag = 0
            unc_future_days = []   # p_unc 里实现日晚于 d 的日子
            unc_honest_gap = []    # 诚实 p_unc 与代码 p_unc 的差
            rows_honest = []
            rows_coded = []
            rows_raw = []
            segs_l = []
            near_span = []
            age_l = []
            for d in dates:
                if d < START or d > end or d not in fwd:
                    continue
                nb = SP.neighbors(dates, X, d, fwd, h)
                if nb.get("why"):
                    continue
                near, elig = nb["near"], nb["eligible"]
                nb_total += len(near)
                for x in near:
                    lag = (dt.date.fromisoformat(d) - dt.date.fromisoformat(fwd_d[x][1])).days
                    if lag < 0:
                        nb_future += 1
                        nb_maxlag = max(nb_maxlag, -lag)
                fut = [x for x in elig if (dt.date.fromisoformat(d) - dt.date.fromisoformat(fwd_d[x][1])).days < 0]
                unc_future_days.append(len(fut))
                honest = [x for x in elig if fwd_d[x][1] <= d]
                p_unc = float((np.array([fwd[x] for x in elig]) > 0).mean())
                p_unc_h = float((np.array([fwd[x] for x in honest]) > 0).mean()) if honest else p_unc
                unc_honest_gap.append(p_unc_h - p_unc)
                s = SP.summarize(near, elig, fwd, h)
                y = 1.0 if fwd[d] > 0 else 0.0
                rows_honest.append({"d": d, "p": s["p_pos"], "p_unc": p_unc_h, "y": y})
                rows_coded.append({"d": d, "p": s["p_pos"], "p_unc": p_unc, "y": y})
                rows_raw.append({"d": d, "p": s["p_pos_raw"], "p_unc": p_unc, "y": y})
                segs_l.append(s["segs"])
                near_span.append((near[0], near[-1]))
                ages = np.array([(dt.date.fromisoformat(d) - dt.date.fromisoformat(x)).days for x in near])
                age_l.append({"median": float(np.median(ages)), "min": int(ages.min()), "max": int(ages.max()),
                              "within_365d": int((ages <= 365).sum())})
            per_target[f"{tgt}_{h}"] = {
                "test_days": len(rows_honest),
                "neighbors_total": nb_total,
                "neighbors_realized_after_d": nb_future,
                "neighbors_realized_after_d_max_lag_days": nb_maxlag,
                "p_unc_eligible_days_realized_after_d": {"max": max(unc_future_days), "mean": round(float(np.mean(unc_future_days)), 3),
                                                          "days_with_any": int(sum(1 for x in unc_future_days if x > 0))},
                "p_unc_honest_minus_coded": {"max": round(float(np.max(unc_honest_gap)), 5),
                                             "min": round(float(np.min(unc_honest_gap)), 5),
                                             "mean": round(float(np.mean(unc_honest_gap)), 6),
                                             "abs_max": round(float(np.max(np.abs(unc_honest_gap))), 5)},
                "bss_coded_baseline": bss(rows_coded, h),
                "bss_with_honest_p_unc": bss(rows_honest, h),
                "bss_with_raw_p_no_shrink": bss(rows_raw, h),
                "segs_median": int(np.median(segs_l)), "segs_min": int(np.min(segs_l)), "segs_max": int(np.max(segs_l)),
                "nearest_span_example": near_span[-1] if near_span else None,
                "neighbor_age_days": {"median_of_medians": float(np.median([a["median"] for a in age_l])),
                                      "median_min": int(np.median([a["min"] for a in age_l])),
                                      "median_max": int(np.median([a["max"] for a in age_l])),
                                      "median_within_365d": int(np.median([a["within_365d"] for a in age_l])),
                                      "example": age_l[-1] if age_l else None},
                "secs": round(time.time() - t0, 1),
            }
            r1 = per_target[f"{tgt}_{h}"]["bss_coded_baseline"]
            r2 = bss(rows_honest, h)
            r3 = bss(rows_raw, h)
            print(f"{tgt}_{h}: nb_future={nb_future}/{nb_total} unc_future_max={max(unc_future_days)} "
                  f"p_unc_gap max={per_target[f'{tgt}_{h}']['p_unc_honest_minus_coded']['abs_max']} "
                  f"bss_coded={r2['bss']} bss_raw={r3['bss']} segs_med={per_target[f'{tgt}_{h}']['segs_median']} "
                  f"{time.time()-t0:.0f}s", flush=True)
    out["check_bc"] = per_target

    # ── ③ 污染:crypto_core 的 +8.2% 血脉台阶 ──
    core = levels["crypto_core"]
    jumps = []
    for i in range(1, len(core)):
        a, b = core[i - 1][1], core[i][1]
        if a:
            jumps.append((core[i][0], b / a - 1.0))
    jumps.sort(key=lambda t: -abs(t[1]))
    arms_jumps = {}
    for key in ("crypto_core", "multiplier_c1", "tom_overlay_10", "cis_tilt"):
        lv = levels.get(key) or []
        jj = [(lv[i][0], lv[i][1] / lv[i - 1][1] - 1.0) for i in range(1, len(lv)) if lv[i - 1][1]]
        at = next((round(r, 5) for d, r in jj if d == STEP_D), None)
        jj.sort(key=lambda t: -abs(t[1]))
        arms_jumps[key] = {"jump_at_2026_10_12": at, "top5": [(d, round(r, 5)) for d, r in jj[:5]],
                           "n_days": len(lv), "last": lv[-1][0] if lv else None}
    out["contamination"] = {"largest_jumps": [(d, round(r, 5)) for d, r in jumps[:8]],
                             "jump_at_2026_10_12": next((round(r, 5) for d, r in jumps if d == STEP_D), None),
                             "by_arm": arms_jumps}

    # ③ 重算 crypto_core 两格:去掉「前向窗口跨过血脉台阶」的日子(候选与测试日)
    cont = {}
    for h in SP.HORIZONS:
        fwd_d = fwd_with_dates(levels["crypto_core"], h)
        bad = {d for d, (_, r) in fwd_d.items() if d <= STEP_D and r >= STEP_D}
        fwd_clean = {k: v[0] for k, v in fwd_d.items() if k not in bad}
        end = (dt.date.fromisoformat(last) - dt.timedelta(days=h)).isoformat()
        rows_clean = []
        for d in dates:
            if d < START or d > end or d not in fwd_clean or d in bad:
                continue
            nb = SP.neighbors(dates, X, d, fwd_clean, h)
            if nb.get("why"):
                continue
            s = SP.summarize(nb["near"], nb["eligible"], fwd_clean, h)
            rows_clean.append({"d": d, "p": s["p_pos"], "p_unc": s["p_unc"], "y": 1.0 if fwd_clean[d] > 0 else 0.0})
        # 对照:同一套代码,但不清洗
        rows_dirty = []
        fwd_all = {k: v[0] for k, v in fwd_d.items()}
        for d in dates:
            if d < START or d > end or d not in fwd_all:
                continue
            nb = SP.neighbors(dates, X, d, fwd_all, h)
            if nb.get("why"):
                continue
            s = SP.summarize(nb["near"], nb["eligible"], fwd_all, h)
            rows_dirty.append({"d": d, "p": s["p_pos"], "p_unc": s["p_unc"], "y": 1.0 if fwd_all[d] > 0 else 0.0})
        cont[f"crypto_core_{h}"] = {
            "contaminated_days": sorted(bad), "n_contaminated": len(bad),
            "bss_dirty": bss(rows_dirty, h), "bss_clean": bss(rows_clean, h),
            "bss_delta": round(bss(rows_clean, h)["bss"] - bss(rows_dirty, h)["bss"], 4),
            "n_dirty": len(rows_dirty), "n_clean": len(rows_clean),
        }
        print(f"contam crypto_core_{h}: dirty bss={bss(rows_dirty,h)['bss']} clean bss={bss(rows_clean,h)['bss']} "
              f"dropped_days={len(bad)}", flush=True)
    out["contamination"]["cells"] = cont

    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print("jumps:", out["contamination"]["largest_jumps"][:4], flush=True)
    print("wrote", OUT, flush=True)


if __name__ == "__main__":
    main()
