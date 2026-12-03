"""状态 = 相似态概率(整体交易升级第 2 步;Jazz 12-03「好的,非常好,直接开始吧」;台账 S-962)。

设计内核:状态是高维场里的**概率**(向量库里的相似态),不是手切的标签。这里给「今天」找历史上最像的日子,
把它们之后 20 / 60 天发生了什么,写成每个标的、每个 pod 的条件分布 —— 第 1 步的决策记录读它,第 4 步的风险台
只有在 S-962 的校准过了之后才读它(`CALIBRATION`)。**S-962 没过(12-03):相似态给的上涨概率不比无条件频率准,
大币 20 天还更差 ⇒ 今天它只是描述,不进任何权重。**

- **向量**:`feature_matrix_daily` 的融合键(`fused_knn.KEYS`)去掉三个长窗口价格读数(`DROPPED`,周期口径)= 53 键;
  每个键在每一天只用**严格更早**的值标准化(≥ 365 天),截 ±6。
- **距离**:两天都有值的维度上的欧氏距离 × √(D / 重合);重合 < 70% 不比。
- **相似态**:K = 150 个最近的历史日,**只取结果在当天之前已实现的**(近邻日 ≤ d − H)。
- **输出**:近邻之后 H 天收益的 P(> 0)(按独立段数向「当天之前已实现的全部日子」的无条件频率收缩,k = 5)、均值、
  10 / 50 / 90 分位;pod 另报对 ① 的超额。读不到 ⇒ 写明原因,不填 0。
研究与每日写入是同一组函数(`docs/research/s962_state_prob_calibration.py` 直接调这里)。
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any, Optional

import numpy as np

from src.data.state import fused_knn

TABLE = "state_prob_daily"
WRITES_TABLES = (TABLE,)
WRITES_COLUMNS = {"state_prob_daily": ("d", "target", "h", "kind", "n", "segs", "p_pos", "p_pos_raw", "p_unc", "mean", "p10", "p50", "p90",
                          "ex_mean", "ex_p_pos", "nearest", "vector_d", "calibration", "code_ref", "computed_at")}
CODE_REF = "S-962 state_prob v1 (53 keys, K 150, H 20/60)"
DROPPED = ("dist_200", "mom_200", "vratio_30_180")
KEYS = tuple(k for k in fused_knn.KEYS if k not in DROPPED)
K = 150
MIN_HIST = 365
MIN_OVERLAP = 0.7
HORIZONS = (20, 60)
SHRINK_K = 5.0
#: 周期口径申报:状态向量里的窗口(机会回看 ≤ 60 天;更长的只做风险尺度 / 描述)
LOOKBACKS = {"style_rel_30": (30, "describe"), "stable_30d": (30, "describe"), "taker_30d": (30, "describe"),
             "mom_20": (20, "describe"), "mom_60": (60, "describe"), "vol_pct_3y": (1095, "risk_scale"),
             "dvol_pct_1y": (365, "risk_scale"), "zscore_history": (365, "data_gate"), "horizons": (60, "describe")}
#: 标的(资产 / 腿)与 pod(名册书 → 回放臂),各自的水平序列来源
ASSETS = ("crypto_core", "majors", "alts", "global_equities", "gold")
PODS = {"multiplier_c1": "mult_v2_c1_replay", "tom_overlay_10": "tom_pd10_replay", "cis_tilt": "cis_a1_u_replay"}
#: S-962 的校准判定(与台账同一次提交;pending / passed / failed)。12-03 跑完:**failed** —— 6 个标的 × 2 个期限,
#: Brier 技能分全部 ≤ +0.004,大币 / 加密核心 20 天的 90% 区间整段 < 0(比「当天之前的无条件频率」更差)。
#: ⇒ 写入只作描述,标 `calibration = failed`;风险台不读;不在这一版上调键、调 K 再测(那是在同一份数据上挑)。
CALIBRATION = "failed"


# ── 纯函数 ──────────────────────────────────────────────────────────────────

def _num(v: Any) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def pit_matrix(rows: list[dict], keys: tuple[str, ...] = KEYS, min_hist: int = MIN_HIST) -> tuple[list[str], np.ndarray]:
    """feature_matrix 行(d, f)→ (日期, N × D 的 z 矩阵,读不到 = nan)。每个键只用严格更早的值算均值 / 标准差。"""
    rows = sorted(rows, key=lambda r: str(r["d"]))
    n = np.zeros(len(keys))
    mu = np.zeros(len(keys))
    m2 = np.zeros(len(keys))
    dates, out = [], np.full((len(rows), len(keys)), np.nan)
    for i, r in enumerate(rows):
        f = r.get("f") or {}
        x = np.array([np.nan if _num(f.get(k)) is None else _num(f.get(k)) for k in keys])
        ok = n >= min_hist
        sd = np.sqrt(np.where(n > 1, m2 / np.maximum(n - 1, 1), 0.0))
        z = np.where(ok & (sd > 0) & ~np.isnan(x), (x - mu) / np.where(sd > 0, sd, 1.0), np.nan)
        out[i] = np.clip(z, -6.0, 6.0)
        has = ~np.isnan(x)
        n = n + has
        d1 = np.where(has, x - mu, 0.0)
        mu = mu + np.where(has, d1 / np.maximum(n, 1), 0.0)
        m2 = m2 + np.where(has, d1 * (np.where(has, x, 0.0) - mu), 0.0)
        dates.append(str(r["d"])[:10])
    return dates, out


def distances(X: np.ndarray, i: int, cand: np.ndarray) -> np.ndarray:
    """第 i 天与候选行的距离;两边都有值的维度 < MIN_OVERLAP × D ⇒ nan。"""
    a = X[i]
    B = X[cand]
    both = ~np.isnan(B) & ~np.isnan(a)
    cnt = both.sum(axis=1)
    diff = np.where(both, B - np.nan_to_num(a), 0.0)
    sq = (diff ** 2).sum(axis=1)
    d = np.sqrt(sq * X.shape[1] / np.maximum(cnt, 1))
    return np.where(cnt >= MIN_OVERLAP * X.shape[1], d, np.nan)


def forward_returns(levels: list[tuple[str, float]], h: int) -> dict[str, float]:
    """水平序列 → {d: 第一个 ≥ d + h 日历天(5 天内)的水平 / 当天水平 − 1}。"""
    ds = [d for d, _ in levels]
    vs = dict(levels)
    out: dict[str, float] = {}
    j = 0
    for i, d in enumerate(ds):
        target = (dt.date.fromisoformat(d) + dt.timedelta(days=h)).isoformat()
        j = max(j, i)
        while j < len(ds) and ds[j] < target:
            j += 1
        if j < len(ds) and (dt.date.fromisoformat(ds[j]) - dt.date.fromisoformat(target)).days <= 5 and vs[d]:
            out[d] = vs[ds[j]] / vs[d] - 1.0
    return out


def segments(dates: list[str], h: int) -> int:
    segs, last = 0, None
    for x in sorted(dt.date.fromisoformat(d) for d in dates):
        if last is None or (x - last).days >= h:
            segs += 1
        last = x
    return segs


def shrink(p_raw: float, segs: int, p_unc: float) -> float:
    return (segs * p_raw + SHRINK_K * p_unc) / (segs + SHRINK_K)


def neighbors(dates: list[str], X: np.ndarray, d: str, fwd: dict[str, float], h: int, k: int = K) -> dict[str, Any]:
    """d 当天(或之前 3 天内最近一个有向量的日子)的 k 个相似历史日 —— 只取近邻日 ≤ d − h 且有 h 天结果的。"""
    day = dt.date.fromisoformat(d)
    idx = {x: i for i, x in enumerate(dates)}
    vd = max((x for x in dates if x <= d and (day - dt.date.fromisoformat(x)).days <= 3
              and not np.isnan(X[idx[x]]).all()), default=None)
    if vd is None:
        return {"why": "当天没有状态向量"}
    cutoff = (day - dt.timedelta(days=h)).isoformat()
    cand_dates = [x for x in dates if x <= cutoff and x in fwd]
    if not cand_dates:
        return {"why": "没有结果已实现的历史日", "vector_d": vd}
    cand = np.array([idx[x] for x in cand_dates])
    dist = distances(X, idx[vd], cand)
    ok = ~np.isnan(dist)
    if ok.sum() < k:
        return {"why": f"可比的历史日只有 {int(ok.sum())} 个(< {k})", "vector_d": vd}
    order = np.argsort(np.where(ok, dist, np.inf))[:k]
    near = [cand_dates[j] for j in order]
    return {"vector_d": vd, "near": near, "eligible": cand_dates, "why": None}


def summarize(near: list[str], eligible: list[str], fwd: dict[str, float], h: int) -> dict[str, Any]:
    r = np.array([fwd[x] for x in near])
    allr = np.array([fwd[x] for x in eligible])
    segs = segments(near, h)
    p_raw = float((r > 0).mean())
    p_unc = float((allr > 0).mean())
    return {"n": len(near), "segs": segs, "p_pos_raw": round(p_raw, 4), "p_unc": round(p_unc, 4),
            "p_pos": round(shrink(p_raw, segs, p_unc), 4), "mean": round(float(r.mean()), 5),
            "p10": round(float(np.percentile(r, 10)), 5), "p50": round(float(np.percentile(r, 50)), 5),
            "p90": round(float(np.percentile(r, 90)), 5)}


def state_rows(d: str, dates: list[str], X: np.ndarray, levels: dict[str, list[tuple[str, float]]]) -> list[dict]:
    """一天的全部行:每个资产 × H,每个 pod × H(另报对 ① 的超额)。读不到的标的写 why,不写数。"""
    rows: list[dict] = []
    for h in HORIZONS:
        fwd = {k: forward_returns(v, h) for k, v in levels.items() if v}
        core = fwd.get("crypto_core", {})
        for tgt in ASSETS + tuple(PODS):
            kind = "pod" if tgt in PODS else "asset"
            f = fwd.get(tgt) or {}
            nb = neighbors(dates, X, d, f, h) if f else {"why": "这个标的没有水平序列"}
            row: dict[str, Any] = {"d": d, "target": tgt, "h": h, "kind": kind, "vector_d": nb.get("vector_d"),
                                   "calibration": CALIBRATION, "code_ref": CODE_REF}
            if nb.get("why"):
                rows.append({**row, "n": 0, "nearest": {"why": nb["why"]}})
                continue
            row.update(summarize(nb["near"], nb["eligible"], f, h))
            row["nearest"] = {"top5": nb["near"][:5]}
            if kind == "pod":
                pairs = [(x, f[x] - core[x]) for x in nb["near"] if x in core]
                if pairs:
                    ex = np.array([v for _, v in pairs])
                    all_ex = [f[x] - core[x] for x in nb["eligible"] if x in core]
                    p_unc = float(np.mean(np.array(all_ex) > 0)) if all_ex else 0.5
                    row["ex_mean"] = round(float(ex.mean()), 5)
                    row["ex_p_pos"] = round(shrink(float((ex > 0).mean()), segments([x for x, _ in pairs], h), p_unc), 4)
            rows.append(row)
    return rows


def walk_forward(dates: list[str], X: np.ndarray, fwd: dict[str, float], h: int, start: str, end: str,
                 k: int = K) -> list[dict]:
    """S-962 的校准:每个测试日只用当时可知的信息给 P(H 天后 > 0),对照同日的无条件频率。"""
    out = []
    for d in dates:
        if d < start or d > end or d not in fwd:
            continue
        nb = neighbors(dates, X, d, fwd, h, k)
        if nb.get("why"):
            continue
        s = summarize(nb["near"], nb["eligible"], fwd, h)
        out.append({"d": d, "p": s["p_pos"], "p_unc": s["p_unc"], "y": 1.0 if fwd[d] > 0 else 0.0})
    return out


def brier_skill(rows: list[dict], h: int, n_boot: int = 1000, seed: int = 962) -> dict[str, Any]:
    """BSS = 1 − BS_近邻 / BS_无条件;H 天块自助的 90% 区间。"""
    if not rows:
        return {"n": 0}
    p = np.array([r["p"] for r in rows])
    q = np.array([r["p_unc"] for r in rows])
    y = np.array([r["y"] for r in rows])
    a, b = (p - y) ** 2, (q - y) ** 2
    bss = 1 - a.mean() / b.mean()
    rng = np.random.default_rng(seed)
    n, blk = len(y), max(1, h)
    starts = np.arange(0, max(1, n - blk + 1))
    boots = []
    for _ in range(n_boot):
        idx = np.concatenate([np.arange(s, min(n, s + blk)) for s in rng.choice(starts, size=math.ceil(n / blk))])[:n]
        boots.append(1 - a[idx].mean() / b[idx].mean())
    lo, hi = np.percentile(boots, [5, 95])
    return {"n": n, "bs_knn": round(float(a.mean()), 5), "bs_unc": round(float(b.mean()), 5), "bss": round(float(bss), 4),
            "bss_ci90": [round(float(lo), 4), round(float(hi), 4)], "base_rate": round(float(y.mean()), 4)}


def table_rows(rows: list[dict], computed_at: str) -> list[dict]:
    """写库前把每行补成同一组键(读不到的格 = None)。PostgREST 的批量写要求每个对象的键完全一致(PGRST102):
    12-03 第一轮就是这样失败的 —— 读不到的标的只有 why、pod 行多了 ex_*。"""
    cols = WRITES_COLUMNS[TABLE]
    return [{c: (computed_at if c == "computed_at" else r.get(c)) for c in cols} for r in rows]


# ── 读库 / 写库 ─────────────────────────────────────────────────────────────

async def load_levels() -> dict[str, list[tuple[str, float]]]:
    from src.data.style.header import _read_all
    out: dict[str, list[tuple[str, float]]] = {}
    for key, style in (("majors", "majors"), ("alts", "second_l1_l2")):
        rows = await _read_all("style_index_pit_daily", {"select": "d,ret", "style": f"eq.{style}", "weighting": "eq.cap",
                                                         "dimension": "eq.tier", "order": "d.asc"})
        lvl, ser = 1.0, []
        for r in rows:
            v = _num(r.get("ret"))
            if v is None or v <= -0.95:
                continue
            lvl *= 1 + v
            ser.append((r["d"], lvl))
        out[key] = ser
    for key, sym in (("global_equities", "ACWI"), ("gold", "XAUUSD")):
        rows = await _read_all("ohlcv_daily", {"select": "trade_date,close", "source": "eq.eodhd", "symbol": f"eq.{sym}",
                                               "trade_date": "gte.2019-01-01", "order": "trade_date.asc"})
        out[key] = [(r["trade_date"], float(r["close"])) for r in rows if _num(r.get("close"))]
    arms = {"crypto_core": ("multiplier_daily", "core_u_replay")} | {p: ("multiplier_daily", a) for p, a in PODS.items()}
    arms["cis_tilt"] = ("cis_tilt_daily", PODS["cis_tilt"])
    for key, (table, arm) in arms.items():
        rows = await _read_all(table, {"select": "d,nav", "arm": f"eq.{arm}", "order": "d.asc"})
        out[key] = [(r["d"], float(r["nav"])) for r in rows if _num(r.get("nav"))]
    return out


async def run_once() -> dict[str, Any]:
    """最新一个有状态向量的日子写一遍(已写过就跳过);过去的日子不补、不改(那不是事前的读数)。"""
    from src.api.store import supabase_upsert_table
    from src.data.style.header import _read_all
    last = await _read_all("feature_matrix_daily", {"select": "d", "order": "d.desc", "limit": "1"})
    if not last:
        return {"ok": False, "why": "feature_matrix_daily 读不到"}
    d_last = str(last[0]["d"])[:10]
    done = await _read_all(TABLE, {"select": "d", "d": f"eq.{d_last}", "limit": "1"})
    if done:
        return {"ok": True, "status": "already_done", "why": f"{d_last} 已写过", "d": d_last}
    fm = await _read_all("feature_matrix_daily", {"select": "d,f", "d": "gte.2019-01-01", "order": "d.asc"})
    dates, X = pit_matrix([{"d": r["d"], "f": {k: (r.get("f") or {}).get(k) for k in KEYS}} for r in fm])
    d = dates[-1]
    levels = await load_levels()
    rows = state_rows(d, dates, X, levels)
    rows = table_rows(rows, dt.datetime.now(dt.timezone.utc).isoformat())
    w = await supabase_upsert_table(TABLE, rows, on_conflict="d,target,h")
    if not w.ok:
        return {"ok": False, "why": f"写 {TABLE} 失败:{(w.why or '')[:200]}", "d": d}
    core20 = next((r for r in rows if r["target"] == "crypto_core" and r["h"] == 20), {})
    return {"ok": True, "d": d, "written": len(rows), "keys": len(KEYS), "calibration": CALIBRATION,
            "crypto_core_20": {k: core20.get(k) for k in ("p_pos", "mean", "p10", "p90", "segs")}}
