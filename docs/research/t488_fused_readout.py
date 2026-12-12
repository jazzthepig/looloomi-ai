#!/usr/bin/env python3
"""T-488:融合场(56 键)的近邻,对 BTC 之后 7 天的波动与方向,比基率 / 比尾随波动回归多知道什么?

**问题 0(先答,再量)**
- 0a 落在哪一层:③ 状态层的**描述臂** —— 与线上融合近邻臂 `seth:exposure-knn-fused` 同一把尺、同一份向量;
  不产生仓位、不进敞口、不进名册。
- 0b 读因还是反射:融合场读的是**因**(流动性 / 拥挤 / 实体 / 风格 / 宏观的按时点 z),
  BTC 之后的波动与收益是**反射**。本卡把因当解释变量,量它对反射的分辨力;
  但近邻的「像」是按同一批因的 z 值定义的,不是因果结构 —— 读出的相关不是因果。
- 0c 是不是传统资管的老路:不是。不设仓位、不分资产桶、不风险平价、不门控加杠杆、不拿回测挑规则机器;
  量的是一把**已定标**的尺在一个具体场上分辨不分辨得出来。

**用法**
    python3 docs/research/t488_fused_readout.py --selftest
    python3 docs/research/t488_fused_readout.py --fetch     # 取数(两份原始数据落 Mac 数据根)
    python3 docs/research/t488_fused_readout.py --run       # 算:结果 JSON 进仓库

**仪器不许改、不许复制重写**:评分与目标(crps / mixture / segments / targets / known_before /
persistence / pearson / corr_ci / paired)从 `docs/research/s1003_readout.py` import;
向量与距离(pit_vectors / distance / KEYS / K / MIN_HIST / MIN_OVERLAP)从
`src/data/state/fused_knn.py` import。两者都是仓库里已经在跑的代码。
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import math
import os
import random
import sys
from typing import Optional

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from src.data.state import fused_knn as F  # noqa: E402
from src.data.state import ruler_knn as R  # noqa: E402
from s1003_readout import (  # noqa: E402
    crps, mixture, segments, targets, known_before, persistence, corr_ci, paired,
)

HOUSE_RULES = {
    "layer": "状态层 → ③ 近邻臂的读出(只描述,不进敞口)",
    "ruler": "之后 7 天 BTC 的已实现波动(对数)与对数收益:预测分布的 CRPS,对基率 / 对尾随波动回归的配对差(决定日自助 95% 区间)",
    "uses": ["CYCLE"],
    "rulings": {"① 只做多现货": "没碰:不产生任何仓位",
                "条件 = 盯不是单": "没碰:只算预测分布的评分",
                "空单是票、要 ⓪ 签名": "没碰",
                "不提前止盈": "没碰"},
    "varies": {"场": "T-488:融合场(feature_matrix_daily,56 键)而不是 24 维 market_state_vectors",
               "邻居": "T-488:距离用 fused_knn.distance(共有维 ≥ 70%,按 √(D/共有) 放大)",
               "尺与目标": "S-1003 原样冻结(CRPS / 混合 / 收缩 5 / 排除 31 天 / 7 天目标 / K 150),不调参"},
    "lookbacks": {"horizon": (7, "describe"), "trailing_vol": (7, "describe"), "exclude": (31, "data_gate"),
                  "zscore_history": (365, "data_gate")},
}

OUT = "docs/research/T-488_fused_readout_results.json"
DATA_DIR = "/Volumes/CometCloudAI/cometcloud-local/research/t488"
S1003_JSON = "docs/research/s1003_results.json"
START, STEP, SHRINK, EXCLUDE, H, SEED, N_BOOT = "2021-01-03", 7, 5.0, 31, 7, 1003, 10000
N_BOOT_CTRL = 2000
K = F.K                                   # 150 —— 卡上定的邻居数


# ── 取数(只经仓库既有的 _read_all;另做一次 count=exact 核总行数)────────────────

def _count_exact(path: str, params: dict) -> tuple[Optional[int], str]:
    """一次 count=exact 的头读:回 (总行数, 说明)。读不到就 (None, 原因) —— 不猜。"""
    import urllib.error
    import urllib.parse
    import urllib.request
    base = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
    key = os.environ.get("SUPABASE_KEY") or ""
    if not base or not key:
        return None, "环境里没有 SUPABASE_URL / SUPABASE_KEY"
    q = urllib.parse.urlencode({**params, "limit": "1"})
    req = urllib.request.Request(f"{base}/rest/v1/{path}?{q}", method="GET", headers={
        "apikey": key, "Authorization": f"Bearer {key}", "Prefer": "count=exact"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            cr = resp.headers.get("Content-Range", "")
    except urllib.error.HTTPError as ex:
        return None, f"HTTP {ex.code}"
    except Exception as ex:                                     # noqa: BLE001 —— 网络/传输
        return None, f"传输失败 {type(ex).__name__}"
    if "/" not in cr:
        return None, f"Content-Range 读不到: {cr!r}"
    tail = cr.rsplit("/", 1)[1].strip()
    return (int(tail), "") if tail.isdigit() else (None, f"Content-Range 不是数字: {tail!r}")


async def fetch() -> tuple[list[dict], dict[str, float], dict]:
    """读 feature_matrix_daily(全史)与 ohlcv_daily(BTC, binance_hist);核总行数。"""
    from src.data.style.header import _read_all
    rows = await _read_all("feature_matrix_daily", {"select": "d,f", "d": "gte.2019-01-01", "order": "d.asc"})
    bars = await _read_all("ohlcv_daily", {"select": "symbol,trade_date,close", "symbol": "eq.BTC",
                                           "source": "eq.binance_hist", "order": "trade_date.asc"})
    closes: dict[str, float] = {}
    for r in bars:
        c = r.get("close")
        if c is not None:
            closes[str(r["trade_date"])[:10]] = float(c)
    n_fm, why_fm = await asyncio.to_thread(
        _count_exact, "feature_matrix_daily", {"select": "d", "d": "gte.2019-01-01"})
    n_oh, why_oh = await asyncio.to_thread(
        _count_exact, "ohlcv_daily", {"select": "trade_date", "symbol": "eq.BTC", "source": "eq.binance_hist"})
    meta = {"feature_matrix_rows": len(rows), "feature_matrix_count_exact": n_fm, "feature_matrix_count_why": why_fm,
            "ohlcv_rows": len(bars), "ohlcv_count_exact": n_oh, "ohlcv_count_why": why_oh,
            "fm_min_d": str(rows[0]["d"])[:10] if rows else None,
            "fm_max_d": str(rows[-1]["d"])[:10] if rows else None,
            "fm_distinct_d": len({str(r["d"])[:10] for r in rows}),
            "close_days": len(closes), "close_first": min(closes) if closes else None,
            "close_last": max(closes) if closes else None, "close_last_value": closes[max(closes)] if closes else None}
    return rows, closes, meta


# ── 回放(臂 F = 融合近邻;U = 基率;P = 尾随波动回归,只对 V)─────────────────────────

def day_rows(closes: dict[str, float], vectors: dict, k: int = K, days: Optional[set[str]] = None) -> list[dict]:
    """逐个决定日跑一遍:候选 = 决定日之前 31 天以上、且 7 天结果在决定日之前已经出来。

    `days` 给了就只跑这些决定日(对照用:与主结果同一批决定日,免得两边的样本不同)。
    """
    tg = targets(closes)
    last = max(closes)
    out: list[dict] = []
    t = dt.date.fromisoformat(START)
    while t.isoformat() <= last:
        d = t.isoformat()
        if days is not None and d not in days:
            t += dt.timedelta(days=STEP)
            continue
        rec: dict = {"d": d}
        vd = max((x for x in vectors if x <= d and (t - dt.date.fromisoformat(x)).days <= 3), default=None)
        if vd is None:
            rec["why"] = "no_vector"
            out.append(rec)
            t += dt.timedelta(days=STEP)
            continue
        known = {x: c for x, c in closes.items() if x < d}
        fwd30 = R.forward_returns(known, 30)
        cutoff = (t - dt.timedelta(days=EXCLUDE)).isoformat()
        elig = [x for x in vectors if x <= cutoff and x in fwd30 and known_before(d, x)]
        near = R.nearest(vectors, vectors[vd], elig, F.distance, k)
        rec.update({"vd": vd, "n_cand": len(elig)})
        if near is None:
            rec["why"] = "few_neighbours"
            out.append(rec)
            t += dt.timedelta(days=STEP)
            continue
        rec["n_near"] = len(near)
        for tgt in ("V", "D"):
            if d not in tg[tgt]:
                continue
            everyone = [v for x, v in tg[tgt].items() if known_before(d, x)]
            if len(everyone) < 200:
                rec.setdefault("skip_target", []).append(tgt)
                continue
            y = tg[tgt][d]
            vals = [tg[tgt][x] for x in near if x in tg[tgt]]
            if not vals:
                continue
            segs = segments([x for x in near if x in tg[tgt]], H)
            xs, ws = mixture(vals, everyone, segs / (segs + SHRINK))
            row = {"y": y, "U": crps(everyone, [1.0 / len(everyone)] * len(everyone), y),
                   "F": crps(xs, ws, y), "F_mean": sum(vals) / len(vals), "segs": segs, "n_near_val": len(vals)}
            if tgt == "V":
                p = persistence(tg, d)
                if p is None:
                    continue
                row["P"] = crps(p[0], p[1], y)
                row["P_mean"] = sum(p[0]) / len(p[0])
            rec[tgt] = row
        out.append(rec)
        t += dt.timedelta(days=STEP)
    return out


def summarise(recs: list[dict], n_boot: int = N_BOOT) -> dict:
    """把逐日结果压成 CRPS 配对差与相关(两把读数)。"""
    out: dict = {}
    for tgt in ("V", "D"):
        rs = [r for r in recs if tgt in r]
        o: dict = {"n": len(rs), "from": rs[0]["d"] if rs else None, "to": rs[-1]["d"] if rs else None,
                   "crps": {}, "paired": {}, "corr": {}}
        if rs:
            for a in ("U", "P", "F"):
                vals = [r[tgt][a] for r in rs if a in r[tgt]]
                if vals:
                    o["crps"][a] = sum(vals) / len(vals)
            for a, b in (("F", "U"), ("F", "P")):
                diffs = [r[tgt][a] - r[tgt][b] for r in rs if a in r[tgt] and b in r[tgt]]
                if diffs:
                    o["paired"][f"{a}-{b}"] = paired(diffs, n_boot=n_boot)
            for a in ("F", "P"):
                pr = [(r[tgt][a + "_mean"], r[tgt]["y"]) for r in rs if r[tgt].get(a + "_mean") is not None]
                if pr:
                    o["corr"][a] = corr_ci(pr, n_boot=n_boot)
            o["segs_mean"] = sum(r[tgt]["segs"] for r in rs) / len(rs)
        out[tgt] = o
    return out


def skip_counts(recs: list[dict]) -> dict:
    why: dict = {}
    tgt_skip: dict = {}
    for r in recs:
        if r.get("why"):
            why[r["why"]] = why.get(r["why"], 0) + 1
        for t in r.get("skip_target", []):
            tgt_skip[t] = tgt_skip.get(t, 0) + 1
    return {"decided": len(recs), "skipped_days": dict(sorted(why.items())),
            "skipped_targets": dict(sorted(tgt_skip.items())),
            "used_days": len([r for r in recs if not r.get("why")]),
            "used_days_V": len([r for r in recs if "V" in r]), "used_days_D": len([r for r in recs if "D" in r])}


# ── 对照(做法照 S-1003)──────────────────────────────────────────────────────────

def plant(closes: dict[str, float], vectors: dict, corr: float, seed: int = 5) -> dict:
    """D 上埋一个与之后 7 天收益相关约 `corr` 的假信号:56 个键全填这个值(距离完全由它决定)。"""
    tg = targets(closes)
    vals = [v for d, v in tg["D"].items() if d >= "2020-06-01"]
    sd = (sum(v * v for v in vals) / len(vals) - (sum(vals) / len(vals)) ** 2) ** 0.5
    rng = random.Random(seed)
    noise = sd * (1.0 / corr ** 2 - 1.0) ** 0.5
    return {d: [(tg["D"].get(d, 0.0) + rng.gauss(0, noise)) / sd] * len(F.KEYS) for d in vectors}


def paired_fu(recs: list[dict], tgt: str) -> dict[str, float]:
    """逐日 (F − U) 的 CRPS 配对差(逐日配对,才能在两个场之间再配对)。"""
    return {r["d"]: r[tgt]["F"] - r[tgt]["U"] for r in recs if tgt in r and "F" in r[tgt] and "U" in r[tgt]}


def controls(closes: dict[str, float], vectors: dict, days: set[str], n_boot: int = N_BOOT_CTRL) -> dict:
    """三个对照:埋 0.26 / 0.15 的假信号 + 按日期打乱向量。都在主结果的同一批决定日上跑。

    外加一条**零场基线**:同一个打乱场在它能跑通的那批决定日上,把真场也拿到同一批日上再比 ——
    分清「F 胜基率」里有多少是机械的(任何 150 个近邻都比无条件分布准),有多少是融合场自己的内容。
    """
    out: dict = {}
    for label, corr in (("corr_0.26", 0.26), ("corr_0.15", 0.15)):
        recs = day_rows(closes, plant(closes, vectors, corr), K, days=days)
        s = summarise(recs, n_boot=n_boot)
        out[label] = {"planted_corr": corr, "D": {"n": s["D"]["n"], "corr_F": s["D"]["corr"].get("F"),
                                                  "crps": s["D"]["crps"], "F-U": s["D"]["paired"].get("F-U")},
                      "V": {"n": s["V"]["n"], "corr_F": s["V"]["corr"].get("F"), "crps": s["V"]["crps"]}}
    ds = sorted(vectors)
    sh = ds[:]
    random.Random(9).shuffle(sh)
    pf = {d: vectors[s] for d, s in zip(ds, sh)}
    recs = day_rows(closes, pf, K, days=days)
    s = summarise(recs, n_boot=n_boot)
    out["shuffled_dates"] = {"D": {"n": s["D"]["n"], "corr_F": s["D"]["corr"].get("F"),
                                    "crps": s["D"]["crps"], "F-U": s["D"]["paired"].get("F-U")},
                              "V": {"n": s["V"]["n"], "corr_F": s["V"]["corr"].get("F"), "crps": s["V"]["crps"]}}
    # 零场基线:打乱场能跑通的那批决定日上,真场 vs 打乱场,逐日配对
    same = sorted({r["d"] for r in recs if not r.get("why")})
    real = day_rows(closes, vectors, K, days=set(same))
    nc: dict = {"days": len(same)}
    for tgt in ("V", "D"):
        fu_real, fu_shuf = paired_fu(real, tgt), paired_fu(recs, tgt)
        common = sorted(set(fu_real) & set(fu_shuf))
        if common:
            diffs = [fu_real[d] - fu_shuf[d] for d in common]
            nc[tgt] = {"n": len(common),
                       "F-U_real": sum(fu_real[d] for d in common) / len(common),
                       "F-U_shuffled": sum(fu_shuf[d] for d in common) / len(common),
                       "diff_real_minus_shuffled": paired(diffs, n_boot=n_boot)}
    out["null_calibration"] = nc
    return out


# ── 自测 ────────────────────────────────────────────────────────────────────────

def selftest() -> None:
    # 1) 距离:共有维不足 70% 不比;够则按 √(D/共有) 放大
    a = [0.0] * len(F.KEYS)
    b = [1.0] * len(F.KEYS)
    assert F.distance(a, b) is not None and abs(F.distance(a, b) - math.sqrt(len(F.KEYS))) < 1e-9
    c = [None] * (len(F.KEYS) - 30) + [1.0] * 30        # 共有 30 < 0.7*56
    assert F.distance(a, c) is None
    # 2) 邻居:候选不足 k ⇒ None;够则按距离取最近的 k 个(距离小的一定在里面)
    vs = {f"2021-01-{i:02d}": [float(i)] * len(F.KEYS) for i in range(1, 29)}
    today = vs["2021-01-20"]
    near = R.nearest(vs, today, sorted(vs), F.distance, 5)
    assert near is not None and near == ["2021-01-20", "2021-01-19", "2021-01-21", "2021-01-18", "2021-01-22"]
    assert R.nearest(vs, today, sorted(vs)[:3], F.distance, 5) is None
    # 3) 候选:决定日之前 31 天以上 + 7 天结果已经出来
    t = "2021-03-01"
    assert known_before(t, "2021-02-20") and not known_before(t, "2021-02-25")
    # 4) 埋信号:56 个键全填同一个值 ⇒ 距离只由它决定
    fake = {d: [0.5] * len(F.KEYS) for d in ("2021-01-01", "2021-01-02")}
    assert F.distance(fake["2021-01-01"], fake["2021-01-02"]) == 0.0
    # 5) 一个合成的 300 天收盘序列跑一遍:两个目标各出一行,跳过数能被报出来
    days = [(dt.date(2021, 1, 1) + dt.timedelta(days=i)).isoformat() for i in range(400)]
    closes = {d: 100.0 * math.exp(0.01 * i + 0.05 * math.sin(i / 5.0)) for i, d in enumerate(days)}
    vecs = {d: [math.sin(i / 7.0 + j) for j in range(len(F.KEYS))] for i, d in enumerate(days)}
    recs = day_rows(closes, vecs, k=5)
    sk = skip_counts(recs)
    assert sk["decided"] == len(recs)
    assert sum(sk["skipped_days"].values()) + sk["used_days"] == len(recs)
    assert any("V" in r for r in recs) and any("D" in r for r in recs)
    # 6) 汇总:CRPS 配对差与相关都能算出来
    s = summarise(recs, n_boot=200)
    assert s["V"]["n"] > 0 and "F-U" in s["V"]["paired"] and "F" in s["V"]["corr"]
    print("selftest ok")


# ── 跑 ──────────────────────────────────────────────────────────────────────────

def s1003_reference() -> dict:
    """24 维那张表的同一组数(读 s1003_results.json,不重算)。"""
    try:
        j = json.load(open(S1003_JSON, encoding="utf-8"))
    except Exception as ex:                                     # noqa: BLE001
        return {"why": f"读不到 {S1003_JSON}: {type(ex).__name__}"}
    out: dict = {}
    for tgt in ("V", "D"):
        o = j.get(tgt) or {}
        out[tgt] = {"n": o.get("n"), "from": o.get("from"), "to": o.get("to"), "crps": o.get("crps"),
                    "paired": {k: v for k, v in o.items() if isinstance(v, dict) and "mean" in v}}
    ic = j.get("ic") or {}
    for tgt in ("V", "D"):
        if tgt in ic:
            out.setdefault("ic", {})[tgt] = ic[tgt]
    return out


def load_cache() -> tuple[Optional[list[dict]], Optional[dict[str, float]], dict]:
    """读 Mac 数据根里的缓存(取数与计算分开:取数完了先写前向预期,再算)。"""
    fm = os.path.join(DATA_DIR, "feature_matrix_daily.json")
    oh = os.path.join(DATA_DIR, "btc_closes.json")
    meta_p = os.path.join(DATA_DIR, "fetch_meta.json")
    if not (os.path.exists(fm) and os.path.exists(oh)):
        return None, None, {}
    rows = json.load(open(fm, encoding="utf-8"))
    closes = {k: float(v) for k, v in json.load(open(oh, encoding="utf-8")).items()}
    meta = json.load(open(meta_p, encoding="utf-8")) if os.path.exists(meta_p) else {}
    return rows, closes, meta


def do_fetch() -> dict:
    os.makedirs(DATA_DIR, exist_ok=True)
    rows, closes, meta = asyncio.run(fetch())
    json.dump(rows, open(os.path.join(DATA_DIR, "feature_matrix_daily.json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(closes, open(os.path.join(DATA_DIR, "btc_closes.json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(meta, open(os.path.join(DATA_DIR, "fetch_meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(meta, ensure_ascii=False, indent=1))
    return meta


def main_run() -> None:
    rows, closes, meta = load_cache()
    if rows is None or closes is None:
        meta = do_fetch()
        rows, closes, meta = load_cache()
    vectors = F.pit_vectors([{"d": str(r["d"])[:10], "f": r.get("f") or {}} for r in rows])
    vec_days = sorted(vectors)
    recs = day_rows(closes, vectors, K)
    sk = skip_counts(recs)
    s = summarise(recs)
    days = {r["d"] for r in recs if not r.get("why")}
    ctrl = controls(closes, vectors, days) if days else {}
    res = {
        "card": "T-488",
        "house_rules": HOUSE_RULES,
        "meta": {**meta, "vector_days": len(vectors), "vector_first": vec_days[0] if vec_days else None,
                 "vector_last": vec_days[-1] if vec_days else None, "keys": len(F.KEYS), "K": K,
                 "exclude_days": EXCLUDE, "shrink": SHRINK, "horizon": H, "seed": SEED, "n_boot": N_BOOT,
                 "start": START, "step": STEP, "skips": sk,
                 "tables_read": ["feature_matrix_daily", "ohlcv_daily(symbol=BTC,source=binance_hist)"],
                 "instrument": {"score_target": "docs/research/s1003_readout.py",
                                "vector_distance": "src/data/state/fused_knn.py"}},
        "V": s["V"], "D": s["D"], "controls": ctrl, "s1003_reference": s1003_reference(),
    }
    json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    fmt = lambda c: f"r={c['r']:+.3f} [{c['lo']:+.3f},{c['hi']:+.3f}] rank {c['rank']:+.3f} n={c['n']}"  # noqa: E731
    for tgt in ("V", "D"):
        o = res[tgt]
        print(f"== {tgt}  n={o['n']}  {o['from']} → {o['to']}  CRPS " + "  ".join(f"{a}={v:.5f}" for a, v in o["crps"].items()))
        for k, c in o["paired"].items():
            print(f"   {k}: {c['mean']:+.5f} [{c['lo']:+.5f},{c['hi']:+.5f}]")
        for a, c in o["corr"].items():
            print(f"   corr {a}: {fmt(c)}")
    print("skips:", json.dumps(sk, ensure_ascii=False))
    print("controls:", json.dumps({k: (v["D"].get("corr_F") or {}) for k, v in ctrl.items()}, ensure_ascii=False)[:600])


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--fetch" in sys.argv:
        do_fetch()
    elif "--run" in sys.argv:
        main_run()
    else:
        print(__doc__)
