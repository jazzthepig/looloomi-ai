#!/usr/bin/env python3
"""T-478 — S-974(状态跳档)独立复核。

台账:REFUTATION_LEDGER.md「## S-974」(Seth 2026-12-07 16:20 UTC 预注册)。
本脚本**不 import** 生产代码(`src/data/state/state_shift.py`)、也不 import 研究脚本
(`docs/research/s974_state_shift.py`);速度与分位按登记的文字自己重写,再与公开接口
`https://looloomi.ai/api/v1/state/shifts?days=1500&compact=true` 的序列逐日比对。

登记文字(逐字,当判据):
  键 k、跨度 h ∈ {1, 5, 20} 天:Δ = x_t − x_{t−h}(两天都有值才算);
  z = Δ / sd(k, h),sd 用**严格更早**的同跨度变化(Welford,≥ 365 个才算)、z 截在 ±8。
  速度 v_h = √(均值 z²),某子空间 ≥ 70% 的键有 z 才算。
  分位 p_h = v_h 在自己**严格更早**的历史里的分位(≥ 365 个)。
  状态:p5 ≥ 0.95 = 剧烈,≥ 0.80 = 在动,其余 = 平静。
  因(29) / 反射(24) 两组键写死(登记原文列全;本脚本照抄,不用生产模块的 KEYS)。
  设计质量回看:① = multiplier_daily.core_u_replay;段 = ① 收盘相对此前 20 天最高收盘的回撤
    **第一次**跌破 −15% 的日子(两段间隔 ≥ 30 天);报:全空间「剧烈」在段起点 ±5 天内有没有亮;
    「剧烈」天数占全部天数的比例;事前:P1 ≥ 80% 的段亮;P2 ≤ 8%。
  S-974b:信号 = 因子空间 p5 ≥ 0.90 的日子(10 天内只取第一次);结果 = 信号日之后第 1–10 天内,
    反射子空间 p5 ≥ 0.90 出现过;基率 = 全样本里任一天之后 1–10 天内出现过的频率;
    零分布 = 信号序列环形平移(1,000 次,位移 ≥ 30 天);判据三条都要:
    (a) 条件频率 > 基率;(b) 单侧 p ≤ 0.10;(c) 样本前后两半同号。
    反方向(反射先动 → 之后 1–10 天因子空间跳档)同法另报,作对照。

零分布 / 分位只用 `src/data/evaluation/apparatus.py`(circular_shift / null_distribution /
p_upper / percentile_of)。

用法:
  python3 docs/research/t478_s974_recheck.py fetch     # 取数(带缓存)
  python3 docs/research/t478_s974_recheck.py recompute # 重写速度与分位 + 逐日比对
  python3 docs/research/t478_s974_recheck.py tests     # 设计质量回看 + S-974b(含反方向)
  python3 docs/research/t478_s974_recheck.py all       # 以上全部,写 _t478_results.json
"""
from __future__ import annotations

import bisect
import json
import math
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")))

from src.data.evaluation.apparatus import (  # noqa: E402
    circular_shift,
    null_distribution,
    p_upper,
    percentile_of,
)

HERE = os.path.dirname(os.path.abspath(__file__))
API_URL = "https://looloomi.ai/api/v1/state/shifts?days=1500&compact=true"
CACHE_FM = os.path.join(HERE, "_t478_fm.json")
CACHE_API = os.path.join(HERE, "_t478_api.json")
CACHE_MULT = os.path.join(HERE, "_t478_mult.json")
OUT_JSON = os.path.join(HERE, "_t478_results.json")

# ── 登记写死的键分组(逐字抄自台账 S-974「分类」一条)────────────────────────────
CAUSE = (
    "chain:dex_to_total_vol", "channel:rwa_30d", "channel:tokenized_30d", "funding_7d_ann_binance",
    "macro:epu", "macro:gpr", "macro:gpr_act", "macro:gpr_threat", "pol:conflict", "pol:sanctions",
    "pol:trade_war", "pos:alt_crowd_median_ln", "pos:alt_smart_minus_crowd_median", "pos:alt_taker_median_ln",
    "pos:btc_crowd_ln", "pos:btc_smart_minus_crowd", "pos:btc_top_pos_ln", "stable_supply_30d",
    "stable:DAI_30d", "stable:USDC_30d", "stable:USDT_30d", "stablechain:arbitrum_30d", "stablechain:bsc_30d",
    "stablechain:ethereum_30d", "stablechain:solana_30d", "stablechain:tron_30d", "taker_buy_share_30d",
    "venue:coinbase_share_spot30", "venue:korea_share_spot30",
)
REFLECT = (
    "breadth_above_ma50", "chain:dex_30v30", "chain:fees_30v30", "chain:tvl_30d", "dist_200",
    "dvol:btc_pct_1y", "macro:fng", "mom_20", "mom_60", "mom_200", "spy_ret_21", "style_rel_majors_30d",
    "style:ai_rel30", "style:app_eq_minus_cap_30", "style:app_rel30", "style:defi_rel30",
    "style:infra_tokenization_rel30", "style:meme_rel30", "style:second_l1_l2_rel30", "style:top_l1_rel30",
    "vol_30", "vol_pct_3y", "vratio_30_180", "xasset:btc_qqq_corr60",
)
KEYS = CAUSE + REFLECT           # 29 + 24 = 53
SPANS = (1, 5, 20)
MIN_SD_N = 365                   # Welford 至少 365 个更早变化
MIN_HIST_N = 365                 # 分位至少 365 个更早的 v
COVER = 0.70                     # 子空间 ≥ 70% 的键有 z
Z_CAP = 8.0
JOLT, MOVING = 0.95, 0.80        # 状态门
THRESH = 0.90                    # S-974b 的跳档门
WINDOW_START, WINDOW_END = "2023-06-01", "2026-12-06"


# ── 取数 ──────────────────────────────────────────────────────────────────────
def http_get(url, headers=None, timeout=180):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "lane-c-t478/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()[:400]


def supabase_pages(table, columns, order):
    """按主键排序分页读(每页 ≤ 1000 行),带 order=。"""
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    if not url or not key:
        raise SystemExit("SUPABASE_URL / SUPABASE_KEY 缺失")
    base = url.rstrip("/") + "/rest/v1/" + table
    headers = {"apikey": key, "Authorization": "Bearer " + key, "Prefer": "count=exact"}
    out, start = [], 0
    while True:
        h = dict(headers)
        h["Range"] = f"{start}-{start + 999}"
        st, hd, body = http_get(f"{base}?select={columns}&order={order}", headers=h)
        if st not in (200, 206):
            raise SystemExit(f"{table} 分页失败 {st}: {body[:200]}")
        rows = json.loads(body)
        if not rows:
            break
        out.extend(rows)
        start += len(rows)
        if len(rows) < 1000:
            break
    return out


def stage_fetch():
    if not os.path.exists(CACHE_FM):
        rows = supabase_pages("feature_matrix_daily", "d,f", "d.asc")
        with open(CACHE_FM, "w") as fh:
            json.dump(rows, fh)
        print(f"[fetch] feature_matrix_daily {len(rows)} 行 → {CACHE_FM}")
    if not os.path.exists(CACHE_API):
        st, _, raw = http_get(API_URL)
        if st != 200:
            raise SystemExit(f"API {st}")
        with open(CACHE_API, "w") as fh:
            json.dump(json.loads(raw), fh)
        print(f"[fetch] API {len(json.loads(raw)['rows'])} 行 → {CACHE_API}")
    if not os.path.exists(CACHE_MULT):
        rows = supabase_pages("multiplier_daily", "d,arm,nav,m,ret,inception,code_ref", "d.asc,arm.asc")
        with open(CACHE_MULT, "w") as fh:
            json.dump(rows, fh)
        print(f"[fetch] multiplier_daily {len(rows)} 行 → {CACHE_MULT}")


def load_fm():
    rows = json.load(open(CACHE_FM))
    return [{"d": r["d"], "f": r.get("f") or {}} for r in rows]


def load_api():
    return json.load(open(CACHE_API))


def load_mult():
    return json.load(open(CACHE_MULT))


# ── ① 独立重写速度与分位(按登记文字)────────────────────────────────────────
def to_num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(float(v)) else None
    return None


SD_DDOF = 0          # sd 的分母:0 = 总体(n),1 = 样本(n−1) —— 登记没写死
PCT_CONV = "midrank"  # 分位约定:"midrank" = (小于 + 相等/2)/n;"strict" = 小于/n —— 登记没写死


def z_series(rows, key, h):
    """z(k, h) 逐日:Δ = x_t − x_{t−h};sd 用严格更早的同跨度变化(Welford,≥365);z 截 ±8。"""
    n = len(rows)
    x = [to_num(r["f"].get(key)) for r in rows]
    out = [None] * n
    cnt, mean, m2 = 0, 0.0, 0.0
    for i in range(n):
        if i - h < 0:
            continue
        a, b = x[i], x[i - h]
        if a is None or b is None:
            continue
        delta = a - b
        if cnt >= MIN_SD_N:
            sd = math.sqrt(m2 / (cnt - SD_DDOF) if cnt - SD_DDOF > 0 else cnt)
            if sd > 0:
                z = delta / sd
                out[i] = max(-Z_CAP, min(Z_CAP, z))
        cnt += 1
        d1 = delta - mean
        mean += d1 / cnt
        m2 += d1 * (delta - mean)
    return out


def v_and_p(zs_by_key, n, space_keys):
    """v_h(子空间)与 p_h:v = √(均值 z²)(≥70% 的键有 z 才算);p = v 在严格更早历史里的分位(≥365)。"""
    v_list = [None] * n
    p_list = [None] * n
    hist_sorted = []
    for i in range(n):
        zs = [zs_by_key[k][i] for k in space_keys if zs_by_key[k][i] is not None]
        if len(zs) < COVER * len(space_keys):
            continue
        v = math.sqrt(sum(z * z for z in zs) / len(zs))
        v_list[i] = v
        if len(hist_sorted) >= MIN_HIST_N:
            lo = bisect.bisect_left(hist_sorted, v)
            hi = bisect.bisect_right(hist_sorted, v)
            if PCT_CONV == "strict":
                p_list[i] = lo / len(hist_sorted)
            else:
                p_list[i] = (lo + 0.5 * (hi - lo)) / len(hist_sorted)
        bisect.insort(hist_sorted, v)
    return v_list, p_list


def state_of(p):
    if p is None:
        return None
    if p >= JOLT:
        return "jolt"
    if p >= MOVING:
        return "moving"
    return "calm"


def recompute(rows):
    n = len(rows)
    zs = {(k, h): z_series(rows, k, h) for k in KEYS for h in SPANS}
    spaces = {
        "all": KEYS,
        "cause": CAUSE,
        "reflect": REFLECT,
    }
    series = {}
    for name, sk in spaces.items():
        for h in SPANS:
            sub = {k: zs[(k, h)] for k in sk}
            series[(name, h)] = v_and_p(sub, n, sk)
    out = []
    for i, r in enumerate(rows):
        rec = {"d": r["d"]}
        for name in spaces:
            for h in SPANS:
                v_list, p_list = series[(name, h)]
                rec[f"v{h}_{name}"] = v_list[i]
                rec[f"p{h}_{name}"] = p_list[i]
        rec["state"] = state_of(rec["p5_all"])
        rec["cause_state"] = state_of(rec["p5_cause"])
        rec["reflect_state"] = state_of(rec["p5_reflect"])
        out.append(rec)
    return out


def compare(mine, api):
    by_mine = {r["d"]: r for r in mine}
    diffs = {"p5": [], "pc5": [], "pr5": []}
    stat = {"n_api": 0, "n_overlap": 0, "n_missing_mine": 0, "n_missing_api": 0,
            "n_state_mismatch": 0, "max_abs": 0.0, "sum_abs": 0.0, "count_gt_1e4": 0,
            "count_gt_1e3": 0, "count_gt_1e2": 0, "worst": []}
    for row in api["rows"]:
        stat["n_api"] += 1
        m = by_mine.get(row["d"])
        if m is None:
            stat["n_missing_mine"] += 1
            continue
        stat["n_overlap"] += 1
        for api_key, my_key in (("p5", "p5_all"), ("pc5", "p5_cause"), ("pr5", "p5_reflect")):
            a, b = row.get(api_key), m.get(my_key)
            if a is None and b is None:
                continue
            if a is None or b is None:
                stat["n_missing_api"] += 1
                continue
            d = abs(float(a) - float(b))
            diffs[api_key].append({"d": row["d"], "api": a, "mine": b, "abs": d})
            stat["sum_abs"] += d
            stat["max_abs"] = max(stat["max_abs"], d)
            if d > 1e-4:
                stat["count_gt_1e4"] += 1
            if d > 1e-3:
                stat["count_gt_1e3"] += 1
            if d > 1e-2:
                stat["count_gt_1e2"] += 1
        for api_key, my_key in (("state", "state"), ("cause_state", "cause_state"), ("reflect_state", "reflect_state")):
            a, b = row.get(api_key), m.get(my_key)
            if a is not None and b is not None and a != b:
                stat["n_state_mismatch"] += 1
    stat["mean_abs"] = stat["sum_abs"] / max(1, 3 * stat["n_overlap"])
    worst = sorted(diffs["p5"], key=lambda x: -x["abs"])[:10]
    return {"stat": stat, "worst_p5": worst,
            "n_diff_p5": len(diffs["p5"]), "n_diff_pc5": len(diffs["pc5"]), "n_diff_pr5": len(diffs["pr5"])}


# ── ② 设计质量回看 + S-974b(用接口序列)──────────────────────────────────────
def api_series(api, key):
    return [(r["d"], r.get(key)) for r in api["rows"]]


def drawdown_segments(nav_by_d, start, end, min_gap=30):
    """① 收盘相对此前 20 天最高收盘的回撤第一次跌破 −15% 的日子(两段间隔 ≥ 30 天)。"""
    days = sorted(d for d in nav_by_d if start <= d <= end)
    segs, last = [], None
    for i, d in enumerate(days):
        if i < 1:
            continue
        window = [nav_by_d[x] for x in days[max(0, i - 19): i + 1]]
        peak = max(window)
        if peak <= 0:
            continue
        dd = nav_by_d[d] / peak - 1.0
        if dd < -0.15 and (last is None or (i - last) >= min_gap):
            segs.append(d)
            last = i
    return segs


def thin(signals, gap=10):
    """10 天内只取第一次。"""
    out = []
    for i in signals:
        if not out or i - out[-1] >= gap:
            out.append(i)
    return out


def cond_freq(dates, outcome, sig_idx, lead_lo=1, lead_hi=10, require_full=True):
    """条件频率:信号日之后 lead_lo..lead_hi 天内结果出现过;基率 = 任一天之后同窗内出现过。

    require_full=True(默认):结果窗必须完整落在样本内(i+lead_hi ≤ n−1),否则该日不计
    (信号不计分、基率不进分母)—— 登记没写这条,这是复核里最要紧的一处未写死。
    """
    n = len(dates)
    scored = []
    hit = 0
    for i in sig_idx:
        lo, hi = i + lead_lo, i + lead_hi
        if require_full and hi > n - 1:
            continue
        hi = min(hi, n - 1)
        if lo > hi:
            continue
        scored.append(i)
        if any(outcome[j] for j in range(lo, hi + 1)):
            hit += 1
    base_hit = 0
    base_den = 0
    for i in range(n):
        lo, hi = i + lead_lo, i + lead_hi
        if require_full and hi > n - 1:
            continue
        hi = min(hi, n - 1)
        if lo > hi:
            continue
        base_den += 1
        if any(outcome[j] for j in range(lo, hi + 1)):
            base_hit += 1
    cond = hit / len(scored) if scored else None
    base = base_hit / base_den if base_den else None
    return cond, base, hit, base_hit, base_den, len(scored)


def halves(dates, sig_idx, outcome):
    """前后两半:把样本(日子)按时间切两半,各半里信号日的条件频率减该半的基率。"""
    n = len(dates)
    mid = n // 2
    out = []
    for lo, hi in ((0, mid), (mid, n)):
        sigs = [i for i in sig_idx if lo <= i < hi]
        c, _, _, _, _, n_scored = cond_freq(dates, outcome, sigs, 1, 10)
        b = base_rate(dates, outcome, lo, hi)
        out.append({"n_signals": len(sigs), "n_scored": n_scored, "cond": c, "base": b,
                    "diff": (c - b) if (c is not None and b is not None) else None})
    return out


def base_rate(dates, outcome, lo, hi):
    """基率:该段日子里,之后 1–10 天内结果出现过的比例(结果窗必须完整)。"""
    n = len(dates)
    hit = den = 0
    for i in range(lo, hi):
        j0, j1 = i + 1, i + 10
        if j1 > n - 1:
            continue
        den += 1
        if any(outcome[j] for j in range(j0, j1 + 1)):
            hit += 1
    return hit / den if den else None


def s974b(dates, cause_p5, refl_p5, seed=974, n_null=1000, shift_variant="indicator"):
    """S-974b 正方向 + 反方向对照。零分布 = 信号序列环形平移(位移 ≥ 30 天)。"""
    res = {}
    for direction in ("forward", "reverse"):
        sig_src = cause_p5 if direction == "forward" else refl_p5
        out_src = refl_p5 if direction == "forward" else cause_p5
        sig_flag = [bool(p is not None and p >= THRESH) for p in sig_src]
        out_flag = [bool(p is not None and p >= THRESH) for p in out_src]
        sig_idx = thin([i for i, f in enumerate(sig_flag) if f], 10)
        cond, base, hit, base_hit, base_den, n_scored = cond_freq(dates, out_flag, sig_idx, 1, 10)
        actual = cond

        def stat_fn(rng):
            """零分布:把信号序列环形平移(位移 ≥ 30 天)后重算条件频率。"""
            if shift_variant == "indicator":
                rolled = circular_shift(np_bool(sig_flag), rng, block=1, min_shift=30)
                idx = thin([i for i, f in enumerate(rolled) if f], 10)
            else:
                rolled = circular_shift(np_int(sig_idx), rng, block=1, min_shift=30)
                idx = sorted(int(x) for x in rolled)
            if not idx:
                return float("nan")
            c, _, _, _, _, _ = cond_freq(dates, out_flag, idx, 1, 10)
            return c

        null = null_distribution(stat_fn, n_null, seed, actual=actual)
        p = p_upper(actual, null)
        pct = percentile_of(actual, null)
        hs = halves(dates, sig_idx, out_flag)
        res[direction] = {
            "n_signal": len(sig_idx),
            "n_scored": n_scored,
            "cond_freq": cond, "base_rate": base,
            "p_upper": p, "percentile": pct,
            "null_mean": float(null.mean()), "null_p95": float(sorted(null)[int(0.95 * len(null)) - 1]),
            "halves": hs,
            "criterion_a": cond is not None and base is not None and cond > base,
            "criterion_b": p is not None and p <= 0.10,
            "criterion_c": (all(h["diff"] is not None and h["diff"] > 0 for h in hs) or
                            all(h["diff"] is not None and h["diff"] < 0 for h in hs)),
        }
        res[direction]["all_three"] = bool(res[direction]["criterion_a"] and res[direction]["criterion_b"]
                                           and res[direction]["criterion_c"])
    return res


def np_bool(seq):
    import numpy as np
    return np.asarray(seq, dtype=bool)


def np_int(seq):
    import numpy as np
    return np.asarray(seq, dtype=int)


def stage_tests(api, mult, seed=974):
    dates_all = [r["d"] for r in api["rows"]]
    cause = [r.get("pc5") for r in api["rows"]]
    refl = [r.get("pr5") for r in api["rows"]]
    full = [r.get("p5") for r in api["rows"]]
    # 窗口:三个读数都有的日子,登记写 2023-06-01 → 2026-12-06
    keep = [i for i, d in enumerate(dates_all)
            if WINDOW_START <= d <= WINDOW_END and full[i] is not None and cause[i] is not None and refl[i] is not None]
    dates = [dates_all[i] for i in keep]
    cause_w = [cause[i] for i in keep]
    refl_w = [refl[i] for i in keep]
    full_w = [full[i] for i in keep]
    out = {"window": {"start": dates[0], "end": dates[-1], "n": len(dates)}}

    # ① 手臂:multiplier_daily 的 core_u_replay
    arms = {}
    for r in mult:
        arms.setdefault(r.get("arm"), []).append(r)
    arm_used = None
    for cand in ("core_u_replay", "core_replay"):
        if cand in arms:
            arm_used = cand
            break
    out["arms_available"] = sorted(arms.keys())
    nav_by_d = {}
    if arm_used:
        for r in arms[arm_used]:
            if r.get("nav") is not None:
                nav_by_d[r["d"]] = float(r["nav"])
    out["arm_used"] = arm_used
    out["arm_rows"] = len(nav_by_d) if arm_used else 0
    segs = drawdown_segments(nav_by_d, WINDOW_START, WINDOW_END)
    out["segments"] = segs
    out["n_segments"] = len(segs)
    # 逐日回撤(诊断:与私有导出的段数差)
    dd_series = {}
    for i, d in enumerate(sorted(nav_by_d)):
        if not (WINDOW_START <= d <= WINDOW_END):
            continue
        win = [nav_by_d[x] for x in sorted(nav_by_d)[max(0, i - 19): i + 1]]
        peak = max(win)
        dd_series[d] = (nav_by_d[d] / peak - 1.0) if peak > 0 else None
    out["dd_2024-04-30"] = dd_series.get("2024-04-30")
    segs_sorted = sorted(segs)
    out["dd_min_between_episodes"] = {
        f"{a}..{b}": min(v for d, v in dd_series.items() if a < d <= b and v is not None)
        for a, b in zip(segs_sorted, segs_sorted[1:])
    }
    jolt = {d for d, p in zip(dates, full_w) if p is not None and p >= JOLT}
    lit, unlit = [], []
    for s in segs:
        idx = dates.index(s) if s in dates else None
        if idx is None:
            continue
        lo, hi = max(0, idx - 5), min(len(dates) - 1, idx + 5)
        (lit if any(dates[j] in jolt for j in range(lo, hi + 1)) else unlit).append(s)
    out["segments_lit"] = lit
    out["segments_unlit"] = unlit
    out["P1_frac"] = (len(lit) / (len(lit) + len(unlit))) if (lit or unlit) else None
    out["P2_jolt_frac"] = sum(1 for d in dates if d in jolt) / len(dates)
    out["P1_pass"] = out["P1_frac"] is not None and out["P1_frac"] >= 0.80
    out["P2_pass"] = out["P2_jolt_frac"] <= 0.08

    # S-974b(接口序列)
    out["s974b_seed974"] = s974b(dates, cause_w, refl_w, seed=seed)
    out["s974b_seed2026"] = s974b(dates, cause_w, refl_w, seed=2026)
    out["s974b_seed478"] = s974b(dates, cause_w, refl_w, seed=478)
    # 变体:把**事件列表**(信号日)环形平移 —— 登记写「位移 ≥ 30 天」,而 apparatus 的 circular_shift
    # 要求序列长度 ≥ 2×min_shift;信号只有 52 个 ⇒ 这条读法在登记下不可行,记下来(不算判据)。
    try:
        out["s974b_variant_eventlist"] = s974b(dates, cause_w, refl_w, seed=seed, shift_variant="eventlist")
    except ValueError as exc:
        out["s974b_variant_eventlist"] = {"not_admissible": str(exc)}

    # 探索(不判):因子跳档之后 ① 的 10 天收益减基率
    nav_days = sorted(nav_by_d)
    nav_idx = {d: i for i, d in enumerate(nav_days)}
    ret10 = {}
    for d in nav_days:
        i = nav_idx[d]
        if i + 10 < len(nav_days):
            ret10[d] = nav_by_d[nav_days[i + 10]] / nav_by_d[d] - 1.0
    sig_days = thin([i for i, p in enumerate(cause_w) if p is not None and p >= THRESH], 10)
    sig_ds = [dates[i] for i in sig_days]
    sig_rets = [ret10[d] for d in sig_ds if d in ret10]
    all_rets = [v for d, v in ret10.items() if WINDOW_START <= d <= WINDOW_END]
    out["explore_factor_jolt_ret10"] = {
        "n_signal_with_nav": len(sig_rets),
        "n_signal_total": len(sig_ds),
        "mean_signal": (sum(sig_rets) / len(sig_rets)) if sig_rets else None,
        "mean_all": (sum(all_rets) / len(all_rets)) if all_rets else None,
        "excess": ((sum(sig_rets) / len(sig_rets)) - (sum(all_rets) / len(all_rets)))
                  if (sig_rets and all_rets) else None,
    }
    return out


def stage_diag():
    """诊断残差:是我写的分位约定不同,还是速度/数据不同?
    方法一:把接口给的 p5 反解成「我自己的 v5 历史里的位置」,看反解出的速度是否等于我算的 v5。
    方法二:试各种分位约定,数哪种能逐位复现接口的 p5。"""
    mine = json.load(open(os.path.join(HERE, "_t478_mine.json")))
    api = load_api()
    by_mine = {r["d"]: r for r in mine}
    hist = []          # 我自己的 v5 历史(排序)
    stat = {k: {"n": 0, "sum_signed": 0.0, "n_neg": 0, "n_pos": 0, "max_abs": 0.0}
            for k in ("p5", "pc5", "pr5")}
    conv = {k: {"n_match": 0, "n": 0, "max_abs": 0.0, "sum_abs": 0.0} for k in ("p5", "pc5", "pr5")}
    implied = {"n": 0, "sum_rel": 0.0, "max_rel": 0.0, "worst": []}
    state_mismatch = []
    for row in api["rows"]:
        m = by_mine.get(row["d"])
        if m is None:
            continue
        for api_key, my_key, v_key in (("p5", "p5_all", "v5_all"),
                                       ("pc5", "p5_cause", "v5_cause"),
                                       ("pr5", "p5_reflect", "v5_reflect")):
            a, b = row.get(api_key), m.get(my_key)
            if a is None or b is None:
                continue
            d = b - a
            s = stat[api_key]
            s["n"] += 1
            s["sum_signed"] += d
            s["max_abs"] = max(s["max_abs"], abs(d))
            if d < 0:
                s["n_neg"] += 1
            elif d > 0:
                s["n_pos"] += 1
        # 反解 + 约定(只用 p5 / 全空间)
        a5 = row.get("p5")
        v5 = m.get("v5_all")
        if a5 is None or v5 is None:
            continue
        n = len(hist)
        if n >= MIN_HIST_N:
            lt = bisect.bisect_left(hist, v5)
            eq = bisect.bisect_right(hist, v5) - lt
            cands = {
                "A_midrank": (lt + 0.5 * eq) / n,
                "B_weak": (lt + eq) / n,
                "C_lt+1": (lt + 1) / n,
                "D_self": (lt + 1) / (n + 1),
                "E_midrank_self": (lt + 0.5 * eq + 0.5) / (n + 1),
                "F_rank_self": (lt + eq + 1) / (n + 1),
            }
            c = conv["p5"]
            c["n"] += 1
            for name, pv in cands.items():
                dd = abs(pv - float(a5))
                if name == "A_midrank":
                    c["sum_abs"] += dd
                    c["max_abs"] = max(c["max_abs"], dd)
                    if dd <= 5e-5:
                        c["n_match"] += 1
            # 反解:接口的 p5 在我的历史里对应的速度
            pos = float(a5) * n
            j = min(n - 1, max(0, int(round(pos))))
            implied_v = hist[j]
            rel = (implied_v - v5) / v5 if v5 else 0.0
            implied["n"] += 1
            implied["sum_rel"] += rel
            implied["max_rel"] = max(implied["max_rel"], abs(rel))
            implied["worst"].append({"d": row["d"], "api_p": a5, "mine_v": v5, "implied_v": implied_v, "rel": rel})
        if row.get("state") is not None and m.get("state") is not None and row["state"] != m["state"]:
            state_mismatch.append({"d": row["d"], "api": row.get("state"), "mine": m.get("state"),
                                   "api_p5": row.get("p5"), "my_p5": m.get("p5_all")})
        if v5 is not None:
            bisect.insort(hist, v5)
    for k in stat:
        s = stat[k]
        s["mean_signed"] = s["sum_signed"] / max(1, s["n"])
        s["frac_neg"] = s["n_neg"] / max(1, s["n"])
    implied["mean_rel"] = implied["sum_rel"] / max(1, implied["n"])
    implied["worst"] = sorted(implied["worst"], key=lambda x: -abs(x["rel"]))[:8]
    out = {"signed": stat, "convention_match_p5": conv["p5"], "implied": implied,
           "state_mismatch": state_mismatch}
    print(json.dumps(out, ensure_ascii=False, indent=1)[:4000])
    with open(os.path.join(HERE, "_t478_diag.json"), "w") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    return out


def stage_variants():
    """变体扫描:登记没写死的两处约定(sd 分母、分位取法)各两种,看哪种逐位复现接口的 p5/pc5/pr5。"""
    global SD_DDOF, PCT_CONV
    rows = load_fm()
    api = load_api()
    api_by = {r["d"]: r for r in api["rows"]}
    out = {}
    for ddof, conv in ((0, "midrank"), (0, "strict"), (1, "midrank"), (1, "strict")):
        SD_DDOF, PCT_CONV = ddof, conv
        mine = recompute(rows)
        stat = {"n": 0, "match_5e5": 0, "match_1e6": 0, "max_abs": 0.0, "sum_abs": 0.0, "state_mismatch": 0}
        for m in mine:
            a = api_by.get(m["d"])
            if a is None:
                continue
            for api_key, my_key in (("p5", "p5_all"), ("pc5", "p5_cause"), ("pr5", "p5_reflect")):
                av, mv = a.get(api_key), m.get(my_key)
                if av is None or mv is None:
                    continue
                d = abs(float(av) - float(mv))
                stat["n"] += 1
                stat["sum_abs"] += d
                stat["max_abs"] = max(stat["max_abs"], d)
                if d <= 5e-5:
                    stat["match_5e5"] += 1
                if d <= 1e-6:
                    stat["match_1e6"] += 1
            if a.get("state") and m.get("state") and a["state"] != m["state"]:
                stat["state_mismatch"] += 1
        stat["mean_abs"] = stat["sum_abs"] / max(1, stat["n"])
        out[f"ddof={ddof},pct={conv}"] = stat
    SD_DDOF, PCT_CONV = 0, "midrank"
    print(json.dumps(out, ensure_ascii=False, indent=1))
    with open(os.path.join(HERE, "_t478_variants.json"), "w") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    return out


def stage_recompute():
    rows = load_fm()
    mine = recompute(rows)
    api = load_api()
    cmp = compare(mine, api)
    with open(CACHE_FM.replace("_t478_fm.json", "_t478_mine.json"), "w") as fh:
        json.dump(mine, fh)
    print(json.dumps(cmp, ensure_ascii=False, indent=1)[:3000])
    return cmp, mine


def main():
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    if stage in ("fetch", "all"):
        stage_fetch()
    if stage == "fetch":
        return
    if stage in ("recompute", "all"):
        stage_recompute()
    if stage == "diag":
        stage_diag()
        return
    if stage == "variants":
        stage_variants()
        return
    if stage in ("tests", "all"):
        api, mult = load_api(), load_mult()
        res = stage_tests(api, mult)
        print(json.dumps(res, ensure_ascii=False, indent=1)[:6000])
        with open(OUT_JSON, "w") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
    return


if __name__ == "__main__":
    main()
