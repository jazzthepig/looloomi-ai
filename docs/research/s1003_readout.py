"""S-1003:换读出不换尺 —— 状态向量的近邻,用连续评分(CRPS)重问一遍;先拿已实现波动给仪器定标。

口径、判据与预期见台账 S-1003(先登记后计算)。尺、邻居、常数全部是 S-1001 的(`src/data/state/ruler_knn.py`),这里只换读法:
决定日 t 的预测分布 = 邻居的实际结果与全部已知结果的混合(邻居权重 = 段数 /(段数 + 5)),评分 = CRPS。

用法(仓库根目录):
    python3 docs/research/s1003_readout.py --selftest
    python3 docs/research/s1003_readout.py --fetch /tmp/s1003          # 从公开接口取两份数据
    python3 docs/research/s1003_readout.py --run /tmp/s1003            # 算,写 docs/research/s1003_results.json
    python3 docs/research/s1003_readout.py --ic /tmp/s1003             # 补注 1:邻居均值与实际结果的相关,并进同一份结果
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from src.data.state import ruler_knn as R  # noqa: E402

HOUSE_RULES = {
    "layer": "状态层 → ③ 近邻臂的读出(只描述,不进敞口)",
    "ruler": "之后 7 天 BTC 的已实现波动(对数)与对数收益:预测分布的 CRPS,对基率 / 对尾随波动回归的配对差(决定日自助 95% 区间)",
    "uses": ["CYCLE"],
    "rulings": {"① 只做多现货": "没碰:不产生任何仓位",
                "条件 = 盯不是单": "没碰:只算预测分布的评分",
                "空单是票、要 ⓪ 签名": "没碰",
                "不提前止盈": "没碰"},
    "varies": {"读出": "S-1003:三档 Brier 换成 CRPS(S-1001 量到三档 Brier 看不见相关 0.26 的信号)",
               "目标": "S-1003:加一个已知有信号的目标(之后 7 天已实现波动)给仪器定标",
               "尺与邻居": "S-1001 原样冻结(K 150、收缩 5、排除 31 天、截 ±3、共有维 ≥ 10、七组等权),不调参"},
    "lookbacks": {"horizon": (7, "describe"), "trailing_vol": (7, "describe"), "exclude": (31, "data_gate"),
                  "zscore_history": (180, "data_gate")},
}

OUT = "docs/research/s1003_results.json"
API = "https://looloomi.ai/api/v1/research"
START, STEP, K, SHRINK, EXCLUDE, H, SEED, N_BOOT = "2021-01-03", 7, 150, 5.0, 31, 7, 1003, 10000


# ── 评分 ──────────────────────────────────────────────────────────────────────

def crps(xs: list[float], ws: list[float], y: float) -> float:
    """加权经验分布的 CRPS = E|X − y| − ½ E|X − X′|(权重和为 1)。排序后一遍算完。"""
    e1 = sum(w * abs(x - y) for x, w in zip(xs, ws))
    c = e2 = 0.0
    for i in sorted(range(len(xs)), key=xs.__getitem__):
        w = ws[i]
        c += w
        e2 += w * xs[i] * (2.0 * c - w - 1.0)
    return e1 - e2


def mixture(near: list[float], everyone: list[float], w_near: float) -> tuple[list[float], list[float]]:
    xs = list(near) + list(everyone)
    ws = [w_near / len(near)] * len(near) + [(1.0 - w_near) / len(everyone)] * len(everyone) if near else [1.0 / len(everyone)] * len(everyone)
    return (xs, ws) if near else (list(everyone), ws)


def segments(dates: list[str], horizon: int) -> int:
    segs, last = 0, None
    for d in sorted(dt.date.fromisoformat(x) for x in dates):
        if last is None or (d - last).days >= horizon:
            segs += 1
        last = d
    return segs


# ── 目标 ──────────────────────────────────────────────────────────────────────

def targets(closes: dict[str, float]) -> dict[str, dict[str, float]]:
    """V = 之后 7 天已实现波动的对数;D = 7 天对数收益;TV = 截到当天的 7 天已实现波动的对数。缺任何一天就不出。"""
    days = sorted(closes)
    idx = {d: i for i, d in enumerate(days)}
    lr = {days[i]: math.log(closes[days[i]] / closes[days[i - 1]]) for i in range(1, len(days))
          if (dt.date.fromisoformat(days[i]) - dt.date.fromisoformat(days[i - 1])).days == 1}
    out: dict[str, dict[str, float]] = {"V": {}, "D": {}, "TV": {}}
    for d in days:
        i = idx[d]
        nxt, prev = days[i + 1:i + 1 + H], days[max(0, i - H + 1):i + 1]
        if len(nxt) == H and all(x in lr for x in nxt) and (dt.date.fromisoformat(nxt[-1]) - dt.date.fromisoformat(d)).days == H:
            s = sum(lr[x] ** 2 for x in nxt)
            if s > 0:
                out["V"][d] = 0.5 * math.log(s)
            out["D"][d] = math.log(closes[nxt[-1]] / closes[d])
        if len(prev) == H and all(x in lr for x in prev):
            s = sum(lr[x] ** 2 for x in prev)
            if s > 0:
                out["TV"][d] = 0.5 * math.log(s)
    return out


def known_before(t: str, d: str) -> bool:
    """d 的 7 天结果在决定日 t 之前已经出来(用到的最后一根日线 ≤ t − 1)。"""
    return (dt.date.fromisoformat(d) + dt.timedelta(days=H)).isoformat() < t


def persistence(tg: dict, t: str) -> tuple[list[float], list[float]] | None:
    """便宜的参照 P:已知样本上「之后的对数波动 ~ 之前的对数波动」一元回归;预测分布 = 拟合值 + 全部已知残差。"""
    xs = [(tg["TV"][d], tg["V"][d]) for d in tg["V"] if d in tg["TV"] and known_before(t, d)]
    if len(xs) < 60 or t not in tg["TV"]:
        return None
    n = len(xs)
    mx, my = sum(a for a, _ in xs) / n, sum(b for _, b in xs) / n
    sxx = sum((a - mx) ** 2 for a, _ in xs)
    b = sum((a - mx) * (y - my) for a, y in xs) / sxx if sxx > 0 else 0.0
    a0 = my - b * mx
    fit = a0 + b * tg["TV"][t]
    return [fit + (y - (a0 + b * a)) for a, y in xs], [1.0 / n] * n


# ── 回放 ──────────────────────────────────────────────────────────────────────

def paired(diffs: list[float], seed: int = SEED, n_boot: int = N_BOOT) -> dict:
    return R.paired_ci(diffs, n_boot=n_boot, seed=seed)


def run(closes: dict[str, float], legacy: dict, full: dict, *, start: str = START, k: int = K, n_boot: int = N_BOOT) -> dict:
    tg = targets(closes)
    rows: dict[str, list[dict]] = {"V": [], "D": []}
    t, last = dt.date.fromisoformat(start), max(closes)
    while t.isoformat() <= last:
        d = t.isoformat()
        known = {x: c for x, c in closes.items() if x < d}
        fwd30 = R.forward_returns(known, 30)
        cutoff = (t - dt.timedelta(days=EXCLUDE)).isoformat()
        near = {}
        for name, (vecs, ruler) in {"K": (legacy, R.dist_legacy), "M": (full, R.dist_masked), "R": (full, R.dist_group7)}.items():
            vd = max((x for x in vecs if x <= d and (t - dt.date.fromisoformat(x)).days <= 3), default=None)
            near[name] = R.nearest(vecs, vecs[vd], [x for x in vecs if x <= cutoff and x in fwd30], ruler, k) if vd else None
        for tgt in ("V", "D"):
            if d not in tg[tgt] or any(v is None for v in near.values()):
                continue
            everyone = [v for x, v in tg[tgt].items() if known_before(d, x)]
            if len(everyone) < 200:
                continue
            y = tg[tgt][d]
            row = {"d": d, "U": crps(everyone, [1.0 / len(everyone)] * len(everyone), y)}
            for name, nd in near.items():
                vals = [tg[tgt][x] for x in nd if x in tg[tgt]]
                segs = segments([x for x in nd if x in tg[tgt]], H)
                xs, ws = mixture(vals, everyone, segs / (segs + SHRINK))
                row[name] = crps(xs, ws, y)
            if tgt == "V":
                p = persistence(tg, d)
                if p is None:
                    continue
                row["P"] = crps(p[0], p[1], y)
            rows[tgt].append(row)
        t += dt.timedelta(days=STEP)
    out: dict = {}
    for tgt, rs in rows.items():
        arms = ("U", "P", "K", "M", "R") if tgt == "V" else ("U", "K", "M", "R")
        o = {"n": len(rs), "from": rs[0]["d"] if rs else None, "to": rs[-1]["d"] if rs else None,
             "crps": {a: sum(r[a] for r in rs) / len(rs) for a in arms} if rs else {}}
        pairs = [(a, "U") for a in arms if a != "U"] + ([(a, "P") for a in ("K", "M", "R")] if tgt == "V" else [])
        for a, b in pairs:
            o[f"{a}-{b}"] = paired([r[a] - r[b] for r in rs], n_boot=n_boot)
        out[tgt] = o
    return out


def load(folder: str) -> tuple[dict, dict, dict]:
    msv = json.load(open(os.path.join(folder, "msv.json"), encoding="utf-8"))["data"]
    full = {r["d"][:10]: [None if x is None else float(x) for x in r["vec_full"]] for r in msv}
    legacy = {d: [round(x or 0.0, 4) for x in v] for d, v in full.items()}
    closes = {r["trade_date"][:10]: float(r["close"]) for r in json.load(open(os.path.join(folder, "btc.json"), encoding="utf-8"))["data"] if r.get("close")}
    return closes, legacy, full


def controls(closes: dict, legacy: dict, full: dict) -> dict:
    """D 上的对照:埋一个与之后 7 天收益相关约 0.26 / 0.15 的假维;再把真向量按日期打乱。"""
    tg = targets(closes)
    vals = [v for d, v in tg["D"].items() if d >= "2020-06-01"]
    sd = (sum(v * v for v in vals) / len(vals) - (sum(vals) / len(vals)) ** 2) ** 0.5
    out = {}
    for label, corr in (("corr_0.26", 0.26), ("corr_0.15", 0.15)):
        rng = random.Random(5)
        noise = sd * (1.0 / corr ** 2 - 1.0) ** 0.5
        lf = {d: [(tg["D"].get(d, 0.0) + rng.gauss(0, noise)) / sd] * 12 + [None] * 12 for d in full}
        o = run(closes, {d: [x or 0.0 for x in v] for d, v in lf.items()}, lf, n_boot=2000)["D"]
        out[label] = {"n": o["n"], "M-U": o["M-U"], "K-U": o["K-U"]}
    ds = sorted(full)
    sh = ds[:]
    random.Random(9).shuffle(sh)
    pf = {d: full[s] for d, s in zip(ds, sh)}
    o = run(closes, {d: [x or 0.0 for x in v] for d, v in pf.items()}, pf, n_boot=2000)
    out["shuffled_dates"] = {"D": {"n": o["D"]["n"], "M-U": o["D"]["M-U"]}, "V": {"n": o["V"]["n"], "M-U": o["V"]["M-U"]}}
    return out


# ── 补注 1:邻居均值与实际结果的相关(分辨率 ≈ 1.96/√n)──────────────────────────────

def _near_by_day(closes: dict, legacy: dict, full: dict, *, start: str = START, k: int = K):
    t, last = dt.date.fromisoformat(start), max(closes)
    while t.isoformat() <= last:
        d = t.isoformat()
        fwd30 = R.forward_returns({x: c for x, c in closes.items() if x < d}, 30)
        cutoff = (t - dt.timedelta(days=EXCLUDE)).isoformat()
        near = {}
        for name, (vecs, ruler) in {"K": (legacy, R.dist_legacy), "M": (full, R.dist_masked), "R": (full, R.dist_group7)}.items():
            vd = max((x for x in vecs if x <= d and (t - dt.date.fromisoformat(x)).days <= 3), default=None)
            near[name] = R.nearest(vecs, vecs[vd], [x for x in vecs if x <= cutoff and x in fwd30], ruler, k) if vd else None
        yield d, near
        t += dt.timedelta(days=STEP)


def pearson(a: list[float], b: list[float]) -> float:
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    sa = sum((x - ma) ** 2 for x in a) ** 0.5
    sb = sum((y - mb) ** 2 for y in b) ** 0.5
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb) if sa > 0 and sb > 0 else 0.0


def _ranks(v: list[float]) -> list[float]:
    order = sorted(range(len(v)), key=v.__getitem__)
    r = [0.0] * len(v)
    for k_, i in enumerate(order):
        r[i] = float(k_)
    return r


def corr_ci(pairs: list[tuple[float, float]], n_boot: int = N_BOOT, seed: int = SEED) -> dict:
    a, b = [x for x, _ in pairs], [y for _, y in pairs]
    n, rng = len(pairs), random.Random(seed)
    boots = []
    for _ in range(n_boot):
        idx = [rng.randrange(n) for _ in range(n)]
        boots.append(pearson([a[i] for i in idx], [b[i] for i in idx]))
    boots.sort()
    return {"n": n, "r": pearson(a, b), "lo": boots[int(0.025 * n_boot)], "hi": boots[int(0.975 * n_boot) - 1], "rank": pearson(_ranks(a), _ranks(b))}


def ic_run(closes: dict, legacy: dict, full: dict, *, n_boot: int = N_BOOT) -> dict:
    tg = targets(closes)
    rows: dict[str, list[dict]] = {"V": [], "D": []}
    for d, near in _near_by_day(closes, legacy, full):
        if any(v is None for v in near.values()):
            continue
        for tgt in ("V", "D"):
            if d not in tg[tgt]:
                continue
            row = {"y": tg[tgt][d]}
            for name, nd in near.items():
                vals = [tg[tgt][x] for x in nd if x in tg[tgt]]
                row[name] = sum(vals) / len(vals)
            if tgt == "V":
                p = persistence(tg, d)
                if p is None:
                    continue
                row["P"] = sum(p[0]) / len(p[0])
            rows[tgt].append(row)
    return {tgt: {a: corr_ci([(r[a], r["y"]) for r in rs], n_boot) for a in (("P", "K", "M", "R") if tgt == "V" else ("K", "M", "R"))}
            for tgt, rs in rows.items()}


def ic_controls(closes: dict, legacy: dict, full: dict) -> dict:
    tg = targets(closes)
    vals = [v for d, v in tg["D"].items() if d >= "2020-06-01"]
    sd = (sum(v * v for v in vals) / len(vals) - (sum(vals) / len(vals)) ** 2) ** 0.5
    out = {}
    for label, corr in (("corr_0.26", 0.26), ("corr_0.15", 0.15)):
        rng = random.Random(5)
        noise = sd * (1.0 / corr ** 2 - 1.0) ** 0.5
        lf = {d: [(tg["D"].get(d, 0.0) + rng.gauss(0, noise)) / sd] * 12 + [None] * 12 for d in full}
        out[label] = ic_run(closes, {d: [x or 0.0 for x in v] for d, v in lf.items()}, lf, n_boot=2000)["D"]
    ds = sorted(full)
    sh = ds[:]
    random.Random(9).shuffle(sh)
    pf = {d: full[s] for d, s in zip(ds, sh)}
    out["shuffled_dates"] = ic_run(closes, {d: [x or 0.0 for x in v] for d, v in pf.items()}, pf, n_boot=2000)
    return out


def selftest() -> None:
    rng = random.Random(1)
    for _ in range(200):                                              # CRPS 的排序算法 = 定义式(逐对)
        n = rng.randint(1, 30)
        xs = [rng.gauss(0, 1) for _ in range(n)]
        raw = [rng.random() + 0.01 for _ in range(n)]
        ws = [w / sum(raw) for w in raw]
        y = rng.gauss(0, 1)
        brute = sum(w * abs(x - y) for x, w in zip(xs, ws)) - 0.5 * sum(wi * wj * abs(xi - xj) for xi, wi in zip(xs, ws) for xj, wj in zip(xs, ws))
        assert abs(crps(xs, ws, y) - brute) < 1e-9
    assert crps([2.0], [1.0], 2.0) == 0.0 and abs(crps([0.0], [1.0], 3.0) - 3.0) < 1e-12
    xs, ws = mixture([1.0, 1.0], [0.0] * 8, 0.5)
    assert abs(sum(ws) - 1) < 1e-12 and abs(sum(w for x, w in zip(xs, ws) if x == 1.0) - 0.5) < 1e-12
    assert mixture([], [0.0, 1.0], 0.7)[1] == [0.5, 0.5]
    assert segments(["2024-01-01", "2024-01-09", "2024-01-12"], 7) == 2
    days = [(dt.date(2023, 1, 1) + dt.timedelta(days=i)).isoformat() for i in range(40)]
    closes = {d: 100.0 * math.exp(0.01 * i) for i, d in enumerate(days)}
    tg = targets(closes)
    assert abs(tg["D"][days[10]] - 0.07) < 1e-9 and abs(tg["V"][days[10]] - 0.5 * math.log(7 * 0.01 ** 2)) < 1e-9
    assert days[-1] not in tg["D"] and days[3] not in tg["TV"] and abs(tg["TV"][days[10]] - tg["V"][days[10]]) < 1e-9
    assert abs(pearson([1.0, 2.0, 3.0], [2.0, 4.0, 6.5]) - 0.9972) < 1e-3 and _ranks([3.0, 1.0, 2.0]) == [2.0, 0.0, 1.0]
    assert known_before("2023-01-20", "2023-01-12") and not known_before("2023-01-20", "2023-01-13")
    c2 = dict(closes)
    c2[days[25]] *= 3
    assert targets(c2)["V"][days[10]] == tg["V"][days[10]], "之后第 8 天以后的价格不进目标"
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--fetch" in sys.argv:
        import urllib.request
        folder = sys.argv[sys.argv.index("--fetch") + 1]
        os.makedirs(folder, exist_ok=True)
        for name, url in (("msv.json", f"{API}/market-state?start=2019-01-01"), ("btc.json", f"{API}/ohlcv/BTC?source=binance_hist&start=2019-11-01")):
            urllib.request.urlretrieve(url, os.path.join(folder, name))
        print("fetched", folder)
    elif "--run" in sys.argv:
        closes, legacy, full = load(sys.argv[sys.argv.index("--run") + 1])
        res = run(closes, legacy, full)
        res["controls"] = controls(closes, legacy, full)
        res["meta"] = {"vector_days": len(full), "close_days": len(closes), "last": max(closes), "seed": SEED, "n_boot": N_BOOT}
        json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        for tgt in ("V", "D"):
            o = res[tgt]
            print(f"== {tgt}  n={o['n']}  {o['from']} → {o['to']}   CRPS " + "  ".join(f"{a}={v:.5f}" for a, v in o["crps"].items()))
            for key, c in o.items():
                if isinstance(c, dict) and "mean" in c:
                    print(f"   {key}: {c['mean']:+.5f}  [{c['lo']:+.5f}, {c['hi']:+.5f}]")
        print(json.dumps(res["controls"], ensure_ascii=False)[:900])
    elif "--ic" in sys.argv:
        closes, legacy, full = load(sys.argv[sys.argv.index("--ic") + 1])
        res = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {}
        res["ic"] = ic_run(closes, legacy, full)
        res["ic_controls"] = ic_controls(closes, legacy, full)
        json.dump(res, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        fmt = lambda c: f"{c['r']:+.3f} [{c['lo']:+.3f}, {c['hi']:+.3f}] rank {c['rank']:+.3f} n={c['n']}"   # noqa: E731
        for tgt, o in res["ic"].items():
            print(f"== {tgt}  " + "   ".join(f"{a}: {fmt(c)}" for a, c in o.items()))
        for label, o in res["ic_controls"].items():
            oo = o if "K" in o else o["D"]
            print(f"   {label} (D): " + "   ".join(f"{a}: {fmt(c)}" for a, c in oo.items()))
    else:
        print(__doc__)
