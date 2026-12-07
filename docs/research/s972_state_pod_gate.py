"""S-972:状态 → pod —— 相似态场能不能说出「什么时候该在这本 pod 里」(口径与判据见台账 S-972,先登记后计算)。

S-962 只测了标的(全部没过);这里用**同一个冻结内核**(`src/data/state/state_prob.py`:53 键、K 150、收缩 k 5)
问风险台真正要的问题:pod 对 ① 的超额在 H 天后为正的概率,能不能比无条件频率说得准,按它开关 pod 能不能多挣。

用法(仓库根目录):
    python3 docs/research/s972_state_pod_gate.py --selftest
    python3 docs/research/s972_state_pod_gate.py --from-json ~/Projects/looloomi-private/research_data/s962_feature_matrix.json
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from src.data.state import state_prob as SP  # noqa: E402

HOUSE_RULES = {
    "layer": "状态层 → pod 预算(风险台);设计内核:pod 带「按状态的证据」",
    "ruler": "pod 对 ① 的超额:P(H 天后超额 > 0) 的 Brier 技巧分(H 天块自助 90% 区间)+ 门控超额曲线对一直持有的年化差(环形平移零分布)",
    "uses": ["CYCLE"],
    "rulings": {"① 只做多现货": "没碰:三本 pod 都是 ① 的持有方式,门控只在 pod 与 ① 之间换",
                "条件 = 盯不是单": "没碰:概率与纸面门控,不下单",
                "空单是票、要 ⓪ 签名": "没碰",
                "不提前止盈": "没碰"},
    "varies": {"目标": "S-972:从「标的会不会涨」(S-962)换成「pod 会不会跑赢 ①」(pod / ① 比值的 H 天变化)",
               "内核": "S-962 原样冻结(53 键、K 150、收缩 k 5),不调参"},
    "lookbacks": {"mom_20": (20, "describe"), "mom_60": (60, "describe"), "style_rel_30": (30, "describe"),
                  "stable_30d": (30, "describe"), "vol_pct_3y": (1095, "risk_scale"), "dvol_pct_1y": (365, "risk_scale"),
                  "zscore_history": (365, "data_gate"), "horizon": (60, "describe")},
}

OUT = "docs/research/s972_results.json"
START = "2023-07-01"
PODS = {"multiplier_c1": "mult_v2_c1_replay", "tom_overlay_10": "tom_pd10_replay", "cis_tilt": "cis_a1_u_replay"}
CORE = "core_u_replay"
GATE_P = 0.5
N_SHIFT = 1000
P_MAX = 0.10


def ratio_levels(pod: list[tuple[str, float]], core: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """纯函数。pod / ① 的比值序列(同日都有才算)—— 它的 H 天变化 > 0 ⇔ pod 这 H 天跑赢 ①。"""
    c = dict(core)
    return [(d, v / c[d]) for d, v in pod if d in c and c[d]]


def daily_excess(pod: list[tuple[str, float]], core: list[tuple[str, float]]) -> dict[str, float]:
    """纯函数。d 日 pod 日收益 − ① 日收益(d 与前一天都有才算)。"""
    p, c = dict(pod), dict(core)
    ds = sorted(set(p) & set(c))
    return {ds[i]: (p[ds[i]] / p[ds[i - 1]] - 1) - (c[ds[i]] / c[ds[i - 1]] - 1) for i in range(1, len(ds))}


def gated_ann_diff(rows: list[dict], ex: dict[str, float], gate: list[bool]) -> float:
    """纯函数。rows 的第 i 天收盘定门(gate[i]),作用于下一个有超额的日子;返回 门控 − 一直持有 的年化超额差(日均 × 365)。"""
    days = [r["d"] for r in rows]
    nxt = sorted(ex)
    pos = {d: i for i, d in enumerate(nxt)}
    tot_g, tot_a, n = 0.0, 0.0, 0
    for i, d in enumerate(days):
        j = pos.get(d)
        if j is None or j + 1 >= len(nxt):
            continue
        e = ex[nxt[j + 1]]
        tot_a += e
        tot_g += e if gate[i] else 0.0
        n += 1
    return (tot_g - tot_a) / n * 365 if n else float("nan")


def shift_null(rows: list[dict], ex: dict[str, float], gate: list[bool], h: int, n_shift: int = N_SHIFT, seed: int = 972) -> dict:
    """环形平移:门控序列整体平移 s 天(2H ≤ s ≤ n − 2H),保留门控的自相关与在场比例,打断它与超额的时间对应。单侧 p。"""
    real = gated_ann_diff(rows, ex, gate)
    n = len(gate)
    lo, hi = 2 * h, n - 2 * h
    if hi <= lo:
        return {"diff": real, "p": None, "why": "样本太短,不能平移"}
    rng = np.random.default_rng(seed)
    g = np.array(gate)
    null = [gated_ann_diff(rows, ex, list(np.roll(g, int(s)))) for s in rng.integers(lo, hi, size=n_shift)]
    p = (1 + sum(1 for x in null if x >= real)) / (1 + len(null))
    return {"diff": real, "p": p, "null_p50": float(np.median(null)), "null_p90": float(np.percentile(null, 90)),
            "in_share": float(g.mean())}


def run(path: str) -> dict:
    data = json.load(open(os.path.expanduser(path)))
    dates, X = SP.pit_matrix([{"d": r["d"], "f": {k: r["f"].get(k) for k in SP.KEYS}} for r in data["rows"]])
    t = data["targets"]
    core = [(d, float(v)) for d, v in t[CORE]]
    last = dates[-1]
    out: dict = {"start": START, "last_vector_day": last, "kernel": SP.CODE_REF, "pods": {}}
    for pod, arm in PODS.items():
        lv = [(d, float(v)) for d, v in t[arm]]
        ratio = ratio_levels(lv, core)
        ex = daily_excess(lv, core)
        res: dict = {}
        for h in SP.HORIZONS:
            fwd = SP.forward_returns(ratio, h)
            end = (dt.date.fromisoformat(min(last, ratio[-1][0])) - dt.timedelta(days=h)).isoformat()
            rows = SP.walk_forward(dates, X, fwd, h, START, end)
            cal = SP.brier_skill(rows, h)
            rev = SP.brier_skill([{**r, "p": 1.0 - r["p"]} for r in rows], h)          # 反号(探索性)
            gate = [r["p"] >= GATE_P for r in rows]
            econ = shift_null(rows, ex, gate, h)
            res[str(h)] = {"calibration": cal, "reversed_bss": rev.get("bss"), "reversed_ci90": rev.get("bss_ci90"),
                           "economic": econ, "first": rows[0]["d"] if rows else None, "last": rows[-1]["d"] if rows else None}
        c20, e20 = res["20"]["calibration"], res["20"]["economic"]
        pa = bool(c20.get("bss_ci90") and c20["bss_ci90"][0] > 0)
        pb = bool(e20.get("p") is not None and e20["diff"] > 0 and e20["p"] <= P_MAX)
        res["verdict"] = {"a_bss_lo_gt_0": pa, "b_gated_beats_always": pb, "pass": pa and pb}
        out["pods"][pod] = res
    return out


def selftest() -> None:
    days = [(dt.date(2023, 1, 1) + dt.timedelta(days=i)).isoformat() for i in range(400)]
    core = [(d, 100.0 * (1.001 ** i)) for i, d in enumerate(days)]
    pod = [(d, 100.0 * (1.002 ** i)) for i, d in enumerate(days)]
    r = ratio_levels(pod, core)
    assert all(b[1] > a[1] for a, b in zip(r, r[1:]))                                 # pod 一直跑赢 ⇒ 比值单调升
    ex = daily_excess(pod, core)
    assert all(abs(v - 0.001) < 1e-9 for v in ex.values())
    rows = [{"d": d} for d in days[:-1]]
    assert abs(gated_ann_diff(rows, ex, [True] * len(rows))) < 1e-12                  # 一直在场 = 一直持有
    assert gated_ann_diff(rows, ex, [False] * len(rows)) < 0                         # 永远不在场 ⇒ 少挣超额
    s = shift_null(rows, ex, [i % 2 == 0 for i in range(len(rows))], 20, n_shift=50)
    assert s["p"] is not None and 0 < s["p"] <= 1
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--from-json" in sys.argv:
        res = run(sys.argv[sys.argv.index("--from-json") + 1])
        json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
        print(json.dumps(res, ensure_ascii=False, indent=1, default=str)[:8000])
