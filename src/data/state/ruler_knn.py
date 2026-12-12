"""状态向量上的三把尺(S-1001,2026-12-10)—— 只描述,不进敞口、不动钱。

## 为什么有这个模块
③ 的近邻臂(`exposure_decision.knn_rates`)在 `market_state_vectors.vec` 上取欧氏距离,空维当 0。量过(S-1000 补注 5):
78% 的历史只有 13–14 维,19 维只有最近 377 天 —— 距离把「像不像」和「那个年代有没有这一维」混在一起;一维 z = 5.3
就占掉大半距离。这里把另外两把尺和一条基率臂摆在旧尺旁边,**定义事先钉死**(台账 S-1001),让它们在同一批命题上
前向对照;同一套纯函数也能在历史上回放(`replay`)。

  K  旧尺:欧氏距离,空维当 0(与线上现行的近邻臂同一个选法)。
  M  掩码尺:只在两天都有读数的维上算,每维截到 ±CLIP,取均方根;共有维 < MIN_SHARED 不当候选。
  R  七组等权尺:21 个有源的维事先分成七组,组内掩码均方根,七组等权;共有组 < MIN_GROUPS 不当候选。
  U  基率:候选日里三档结果的频率,不看状态。

命题两种期限:30 天 ±10%(现行)与 7 天 ±5%。**改任何一个常数 = 新的臂名**,不是改这里的数。

## 调度与判活(规则 5b)
没有自己的循环:`exposure_decision.run_once` 每天调一次 `daily()`,结果进那一行的 `inputs["rulers"]`,命题进
`scenario_ledger`(作者见下)。判活:`select author, count(*), max(d) from scenario_ledger where author like
'seth:exposure-%' group by 1`。
"""
from __future__ import annotations

import asyncio
import datetime as dt
import random
from typing import Any, Callable, Optional, Sequence

from src.data.vector.market_state import DIMS

AUTHOR_MASKED = "seth:exposure-knn-masked"
AUTHOR_GROUP7 = "seth:exposure-knn-group7"
AUTHOR_UNCOND = "seth:exposure-uncond"
#: 12-11 起状态向量带资金费两维(G):M / R 自动带上(R 的「杠杆」组本来就留着它们的位置),K 不带。常数没有改,
#: 改的是输入 —— 所以臂名不变,`code_ref` 变;前向记录按它分段(12-10 那一天是不带资金费的)。
CODE_REF = "ruler_knn v1 (S-1001) + funding dims in M/R from 2026-12-11 (S-1000 G)"

CLIP = 3.0
MIN_SHARED = 10
MIN_GROUPS = 4
#: 期限(天)→ 带宽。7 天的 5% = 10% × √(7/30) ≈ 4.8% 取整。
HORIZONS: dict[int, float] = {30: 0.10, 7: 0.05}

GROUPS: dict[str, tuple[str, ...]] = {
    "trend": ("trend_strength", "trend_age_days", "breadth_200ma"),
    "vol": ("vol_mkt", "vol_of_vol", "downside_ratio"),
    "dispersion": ("disp_return", "corr_mean", "alt_btc_spread"),
    "leverage": ("oi_mcap", "funding_mean", "funding_disp"),
    "sentiment": ("fng",),
    "liquidity": ("stable_supply_chg", "volume_trend", "adv_concentration"),
    "quality": ("cis_mean", "cis_disp", "cis_skew", "pct_grade_A", "d_cis_mean"),
}
_IDX = {k: i for i, k in enumerate(DIMS)}
_FLAT = [k for ks in GROUPS.values() for k in ks]
assert set(_FLAT) <= set(DIMS) and len(_FLAT) == len(set(_FLAT)), "GROUPS:每一维在 DIMS 里,且只属于一组"
GROUP_IDX: tuple[tuple[int, ...], ...] = tuple(tuple(_IDX[k] for k in ks) for ks in GROUPS.values())

Vec = Sequence[Optional[float]]


# ── 结果 ──────────────────────────────────────────────────────────────────────

def outcome_bin(ret: float, band: float) -> str:
    return "down" if ret < -band else ("up" if ret > band else "flat")


def forward_returns(closes: dict[str, float], horizon: int) -> dict[str, float]:
    """{d: close} → {d: close(d+h)/close(d) − 1},按日历日找 d+h(没有那天就不算)。"""
    out: dict[str, float] = {}
    for d, c in closes.items():
        try:
            d2 = (dt.date.fromisoformat(d) + dt.timedelta(days=horizon)).isoformat()
        except ValueError:
            continue
        c2 = closes.get(d2)
        if c and c2:
            out[d] = c2 / c - 1.0
    return out


# ── 三把尺 ────────────────────────────────────────────────────────────────────

def _clip(x: float) -> float:
    return CLIP if x > CLIP else (-CLIP if x < -CLIP else x)


def dist_legacy(a: Vec, b: Vec) -> Optional[float]:
    """K:欧氏距离,空维当 0。长度不一致 ⇒ None。"""
    if len(a) != len(b):
        return None
    return sum(((x or 0.0) - (y or 0.0)) ** 2 for x, y in zip(a, b)) ** 0.5


def dist_masked(a: Vec, b: Vec) -> Optional[float]:
    """M:两天都有读数的维上,截尾后的均方根。共有维不足 ⇒ None(不当候选,而不是当成「很近」)。"""
    s, n = 0.0, 0
    for x, y in zip(a, b):
        if x is not None and y is not None:
            s += (_clip(x) - _clip(y)) ** 2
            n += 1
    return (s / n) ** 0.5 if n >= MIN_SHARED else None


def dist_group7(a: Vec, b: Vec) -> Optional[float]:
    """R:组内掩码均方,七组等权。一组在任一天整组没有读数 ⇒ 那一组不参加;共有组不足 ⇒ None。"""
    tot, g = 0.0, 0
    for idx in GROUP_IDX:
        s, n = 0.0, 0
        for i in idx:
            x, y = (a[i] if i < len(a) else None), (b[i] if i < len(b) else None)
            if x is not None and y is not None:
                s += (_clip(x) - _clip(y)) ** 2
                n += 1
        if n:
            tot += s / n
            g += 1
    return (tot / g) ** 0.5 if g >= MIN_GROUPS else None


RULERS: dict[str, Callable[[Vec, Vec], Optional[float]]] = {"K": dist_legacy, "M": dist_masked, "R": dist_group7}


def nearest(vectors: dict[str, Vec], today: Vec, eligible, ruler: Callable[[Vec, Vec], Optional[float]],
            k: int) -> Optional[list[str]]:
    """最近的 k 个候选日(按 (距离, 日期) 排,和旧臂同一个并列规则)。候选不足 k ⇒ None。"""
    cand = []
    for d in eligible:
        v = vectors.get(d)
        if v is None:
            continue
        x = ruler(v, today)
        if x is not None:
            cand.append((x, d))
    if len(cand) < k:
        return None
    return [d for _, d in sorted(cand)[:k]]


def uncond(fwd: dict[str, float], band: float) -> dict[str, float]:
    c = {"down": 0, "flat": 0, "up": 0}
    for r in fwd.values():
        c[outcome_bin(r, band)] += 1
    tot = sum(c.values()) or 1
    return {kk: v / tot for kk, v in c.items()}


def rates(near: Optional[list[str]], fwd: dict[str, float], *, band: float, horizon: int,
          shrink_k: float) -> tuple[dict[str, float], int, int]:
    """近邻之后的三档频率,按独立段数向基率收缩 → (概率, 近邻数, 段数)。没有近邻 ⇒ 基率、0、0。
    与 `exposure_decision.knn_rates` 同一个算法(`tests/test_ruler_knn.py` 逐位对拍),只是带宽与期限是参数。"""
    p_all = uncond(fwd, band)
    if not near:
        return {kk: round(v, 3) for kk, v in p_all.items()}, 0, 0
    counts = {"down": 0, "flat": 0, "up": 0}
    for d in near:
        counts[outcome_bin(fwd[d], band)] += 1
    k = len(near)
    segs, last = 0, None
    for d in sorted(dt.date.fromisoformat(x) for x in near):
        if last is None or (d - last).days >= horizon:
            segs += 1
        last = d
    probs = {kk: (segs * counts[kk] / k + shrink_k * p_all[kk]) / (segs + shrink_k) for kk in counts}
    tot = sum(probs.values()) or 1
    return {kk: round(v / tot, 3) for kk, v in probs.items()}, k, segs


def brier3(probs: dict[str, float], ret: float, band: float) -> float:
    """三条命题(跌破 / 区间内 / 涨破)的 Brier 均值 —— 和情景台账逐条结算再平均是同一个数。"""
    o = outcome_bin(ret, band)
    return sum((probs[kk] - (1.0 if kk == o else 0.0)) ** 2 for kk in ("down", "flat", "up")) / 3.0


# ── 一天:四条臂 × 两种期限 ─────────────────────────────────────────────────────

def arms_for_day(d: str, closes: dict[str, float], legacy: dict[str, Vec], full: dict[str, Vec], *,
                 k: int, shrink_k: float, exclude_days: int, max_lag_days: int = 3) -> dict[str, Any]:
    """纯函数。决定日 d 的各臂概率:键 = 臂名(30 天)或 臂名+"7"(7 天)。只用 d 之前已经出来的结果。

    `legacy` = `vec`(空维已是 0),`full` = `vec_full`(空维是 None)。状态向量取 ≤ d、最近 `max_lag_days` 天内的那条。
    30 天的 K 臂不在这里出(线上现行的那条原样不动);这里出 K7。"""
    cutoff = (dt.date.fromisoformat(d) - dt.timedelta(days=exclude_days)).isoformat()
    known = {x: c for x, c in closes.items() if x < d}
    out: dict[str, Any] = {"arms": {}, "vector_d": {}}
    near: dict[str, Optional[list[str]]] = {}
    fwd30 = forward_returns(known, 30)                       # 候选集按 30 天结果已出来定:两种期限用同一批邻居
    for name, (vecs, ruler) in {"K": (legacy, dist_legacy), "M": (full, dist_masked), "R": (full, dist_group7)}.items():
        vd = max((x for x in vecs if x <= d and (dt.date.fromisoformat(d) - dt.date.fromisoformat(x)).days <= max_lag_days),
                 default=None)
        out["vector_d"][name] = vd
        near[name] = nearest(vecs, vecs[vd], [x for x in vecs if x <= cutoff and x in fwd30], ruler, k) if vd else None
    for h, band in HORIZONS.items():
        fwd = fwd30 if h == 30 else forward_returns(known, h)
        sfx = "" if h == 30 else str(h)
        out["arms"]["U" + sfx] = {"probs": {kk: round(v, 3) for kk, v in uncond(fwd, band).items()}, "n": len(fwd), "segments": 0}
        for name in ("K", "M", "R"):
            if name == "K" and h == 30:
                continue
            nd = [x for x in (near[name] or []) if x in fwd]
            p, n, s = rates(nd if near[name] and len(nd) == len(near[name]) else None, fwd, band=band, horizon=h, shrink_k=shrink_k)
            out["arms"][name + sfx] = {"probs": p if n else None, "n": n, "segments": s}
    return out


def entries(d: str, close: float, probs: dict[str, float], prefix: str, *, horizon: int, band: float, label: str) -> list[dict]:
    """情景台账的三条命题(形状与 `exposure_decision.scenario_entries` 相同;带宽与期限写进文字)。"""
    h = (dt.date.fromisoformat(d) + dt.timedelta(days=horizon)).isoformat()
    lo, hi, pct = round(close * (1 - band), 2), round(close * (1 + band), 2), f"{band:.0%}"
    base = {"scenario": f"③ 日决定 {d}({label} · {horizon} 天)", "variable": "close:BTC", "horizon_d": h}
    return [{**base, "id": f"{prefix}-{d}-down", "statement": f"BTC {h} 收盘 < {lo}(较 {d} 跌超 {pct})", "op": "lt", "hi": lo, "prob": probs["down"]},
            {**base, "id": f"{prefix}-{d}-flat", "statement": f"BTC {h} 收盘在 {lo}–{hi}(±{pct} 内)", "op": "between", "lo": lo, "hi": hi, "prob": probs["flat"]},
            {**base, "id": f"{prefix}-{d}-up", "statement": f"BTC {h} 收盘 > {hi}(较 {d} 涨超 {pct})", "op": "gt", "lo": hi, "prob": probs["up"]}]


#: 臂 → (作者, 标签)。K7 记在旧近邻臂的作者名下(同一把尺,多一种期限)。
ARM_AUTHOR: dict[str, tuple[str, str]] = {
    "K": ("seth:exposure-knn", "近邻臂"), "M": (AUTHOR_MASKED, "掩码近邻"), "R": (AUTHOR_GROUP7, "七组近邻"),
    "U": (AUTHOR_UNCOND, "基率"),
}


def submissions(d: str, close: float, arms: dict[str, Any]) -> list[tuple[str, list[dict]]]:
    """纯函数。各臂要写进台账的命题,按作者分批。概率是 None 的臂(候选不足)不写。"""
    by_author: dict[str, list[dict]] = {}
    for key, a in arms.items():
        if not a.get("probs"):
            continue
        name, h = key[0], (int(key[1:]) if len(key) > 1 else 30)
        author, label = ARM_AUTHOR[name]
        by_author.setdefault(author, []).extend(entries(d, close, a["probs"], key, horizon=h, band=HORIZONS[h], label=label))
    return sorted(by_author.items())


async def load_full() -> dict[str, list[Optional[float]]]:
    """`market_state_vectors.vec_full`(空维 = None)。一天读一次,不缓存。"""
    from src.data.style.header import _read_all
    rows = await _read_all("market_state_vectors", {"select": "d,vec_full", "order": "d.asc"})
    return {str(r["d"])[:10]: [None if x is None else float(x) for x in r["vec_full"]] for r in rows if r.get("vec_full")}


async def daily(d: str, closes: dict[str, float], legacy: dict[str, Vec], *, k: int, shrink_k: float,
                exclude_days: int) -> dict[str, Any]:
    """一天的全部:读 `vec_full`,算各臂(放进线程 —— 两千多天 × 三把尺的纯 Python 循环不占事件循环)。"""
    full = await load_full()
    res = await asyncio.to_thread(arms_for_day, d, closes, legacy, full, k=k, shrink_k=shrink_k, exclude_days=exclude_days)
    res["code_ref"] = CODE_REF
    return res


# ── 历史回放(离线工具;线上不调)──────────────────────────────────────────────────

def paired_ci(diffs: list[float], *, n_boot: int = 10000, seed: int = 1001) -> dict[str, float]:
    """配对差的均值与自助 95% 区间(对决定日重抽)。"""
    n = len(diffs)
    if not n:
        return {"n": 0}
    rng = random.Random(seed)
    means = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_boot))
    return {"n": n, "mean": sum(diffs) / n, "lo": means[int(0.025 * n_boot)], "hi": means[int(0.975 * n_boot) - 1]}


def replay(closes: dict[str, float], legacy: dict[str, Vec], full: dict[str, Vec], *, start: str = "2021-01-03",
           step: int = 7, k: int = 150, shrink_k: float = 5.0, exclude_days: int = 31, n_boot: int = 10000,
           seed: int = 1001) -> dict[str, Any]:
    """按时点回放:每 `step` 天一个决定日,只用那天之前已经出来的结果。→ 每个期限每条臂的 Brier 与对基率的配对差。
    7 天期限用全部决定日;30 天期限每 5 个取 1 个(相隔 35 天,窗口互不重叠)。这里 30 天的 K 也算(对拍用)。"""
    last = max(closes)
    t = dt.date.fromisoformat(start)
    per: dict[int, list[dict[str, float]]] = {h: [] for h in HORIZONS}
    i = 0
    while t.isoformat() <= last:
        d = t.isoformat()
        res = arms_for_day(d, closes, legacy, full, k=k, shrink_k=shrink_k, exclude_days=exclude_days)
        known = {x: c for x, c in closes.items() if x < d}
        near_k = None
        vd = res["vector_d"].get("K")
        if vd:
            cutoff = (t - dt.timedelta(days=exclude_days)).isoformat()
            fwd30 = forward_returns(known, 30)
            near_k = nearest(legacy, legacy[vd], [x for x in legacy if x <= cutoff and x in fwd30], dist_legacy, k)
            p, n, s = rates(near_k, fwd30, band=HORIZONS[30], horizon=30, shrink_k=shrink_k)
            res["arms"]["K"] = {"probs": p if n else None, "n": n, "segments": s}
        for h, band in HORIZONS.items():
            if h == 30 and i % 5:
                continue
            d2 = (t + dt.timedelta(days=h)).isoformat()
            if d not in closes or d2 not in closes:
                continue
            ret = closes[d2] / closes[d] - 1.0
            sfx = "" if h == 30 else str(h)
            row = {"d": d}
            for name in ("U", "K", "M", "R"):
                a = res["arms"].get(name + sfx)
                if a and a.get("probs"):
                    row[name] = brier3(a["probs"], ret, band)
            if all(name in row for name in ("U", "K", "M", "R")):
                per[h].append(row)
        t += dt.timedelta(days=step)
        i += 1
    out: dict[str, Any] = {}
    for h, rows in per.items():
        o: dict[str, Any] = {"n": len(rows), "from": rows[0]["d"] if rows else None, "to": rows[-1]["d"] if rows else None,
                             "brier": {name: (sum(r[name] for r in rows) / len(rows) if rows else None) for name in ("U", "K", "M", "R")}}
        for a, b in (("K", "U"), ("M", "U"), ("R", "U"), ("M", "K"), ("R", "K")):
            o[f"{a}-{b}"] = paired_ci([r[a] - r[b] for r in rows], n_boot=n_boot, seed=seed)
        out[str(h)] = o
    return out
