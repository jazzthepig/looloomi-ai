"""S-953:这个底(RB + 清单 / RB + X1V)能不能扛 3 – 5 倍杠杆、只在流动性好的时候放大(Jazz 12-01)。模拟,研究用,不进任何账、不动钱。
口径与判据见台账 S-953(先登记后计算)。

杠杆加在**组合层**(整个账户的日收益 × L,DECISIONS 11-12:组合层 ≤ 5 倍):
  账户日收益 = e·r − (e − 1)·借钱成本/365 − |Δe|·10bp;e = 上一个周日定、作用一周
  e = L 当(门开)否则 1;借钱成本 = BTC 永续资金费年化(× 365,缺值 10%),下限 5%/年(借 USDC 不会比这便宜)
  门 G1 = 稳定币 30 日供应 > 0(流动性好);G2 = G1 且 面板在 200 日线上(流动性好且趋势在)
  账户净值 ≤ 0 那天 = 爆仓,之后记 0(不复活)
底 = S-952 的两条账户(生产内核 + RBv2):RB + ① D1 清单、RB + X1V;同一份数据(s952_data)。

用法(仓库根目录):
    python3 docs/research/s953_leverage_liquidity.py --selftest
    python3 docs/research/s953_leverage_liquidity.py --from-json s952_data.json
"""
from __future__ import annotations

import json
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
from src.data.evaluation.house_rules import PORTFOLIO, luw_le  # noqa: E402
from src.data.signals.tom import trade_path, trade_returns  # noqa: E402
from src.data.universe import cis_default as CD  # noqa: E402
from src.data.universe import flex_alloc as FA  # noqa: E402
import s952_attribution_style as A  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md;CI 查,含第 3 问 `rulings`;回本时间只用 house_rules.luw_le)
HOUSE_RULES = {
    "layer": "组合层杠杆(PORTFOLIO:≤ 5 倍)× 流动性门;底 = RB + 清单 / RB + X1V",
    "ruler": "账户口径:回本时间(house_rules.luw_le)、ln、最大回撤、最差一日 / 一周、爆仓与否;按 S-951 事件段报",
    "uses": ["PORTFOLIO"],
    "rulings": {"① 只做多现货": "碰到 ⇒ 杠杆只加在组合层(DECISIONS 11-12:杠杆只在组合层、≤ 5 倍);① 的持仓本身仍是现货,放大的是整个账户的敞口",
                "条件 = 盯不是单": "碰到 ⇒ 门(稳定币流入 / 且在 200 日线上)只是 ⓪ 的替身;真钱加杠杆要 Jazz 签",
                "空单是票、要 ⓪ 签名": "没碰:不做空",
                "不提前止盈": "没碰"},
    "varies": {"组合层杠杆": "S-953:门开时整个账户 × L(L = 2 / 3 / 4 / 5),门关时 1 倍;周日定、作用一周",
               "门": "S-953:G1 稳定币 30 日 > 0;G2 = G1 且面板在 200 日线上",
               "借钱成本": "S-953:BTC 永续资金费年化,下限 5%/年;杠杆变化 10bp",
               "底": "S-952:RB + ① D1 清单 / RB + X1V(生产内核 + RBv2,① = cap_pit24)"},
}
assert PORTFOLIO["leverage_max"] == 5

OUT = "docs/research/s953_results.json"
LS = (1, 2, 3, 4, 5)
FLOOR, SWITCH = 0.05, 0.001
START = pd.Timestamp("2020-02-02")          # 稳定币读数 2020-01-30 起,第一个周日之后


def levered(base_ret: pd.Series, gate: pd.Series, L: float, cost_ann: pd.Series) -> tuple[pd.Series, pd.Series]:
    e = gate.reindex(base_ret.index).fillna(False).map(lambda g: L if g else 1.0).astype(float)
    c = cost_ann.reindex(base_ret.index).ffill().fillna(0.10).clip(lower=FLOOR) / 365
    r = e * base_ret - (e - 1) * c - e.diff().abs().fillna(0.0) * SWITCH
    nav, v, dead = [], 1.0, False
    for x in r.to_numpy():
        if not dead:
            v *= 1 + x
            if v <= 0:
                v, dead = 0.0, True
        nav.append(v)
    return pd.Series(nav, index=base_ret.index), e


def stats(nav: pd.Series) -> dict:
    nav = nav / nav.iloc[0]
    dead = bool((nav <= 0).any())
    yrs = (nav.index[-1] - nav.index[0]).days / 365.25
    end = float(nav.iloc[-1])
    peak_v, peak_d, best = -1.0, None, 0
    for d, v in nav.items():
        if v >= peak_v:
            if peak_d is not None:
                best = max(best, (d - peak_d).days)
            peak_v, peak_d = v, d
    tail = (nav.index[-1] - peak_d).days
    luw = {"days": int(tail), "censored_from": str(peak_d.date())} if tail > 0 and tail >= best else {"days": int(best), "censored_from": None}
    r = nav.pct_change().dropna()
    w = nav.resample("W").last().pct_change().dropna()
    return {"total": round(end - 1, 3), "cagr": (round(end ** (1 / yrs) - 1, 4) if end > 0 else -1.0),
            "max_dd": round(float((nav / nav.cummax() - 1).min()), 4), "luw": luw,
            "worst_day": round(float(r.min()), 4), "worst_week": round(float(w.min()), 4), "wiped_out": dead,
            "ln": (round(math.log(end), 4) if end > 0 else None)}


def gates(j: dict, days) -> dict:
    st = A.ser(j["state:stable_supply_30d"]).resample("D").last().ffill()
    dist = A.ser(j["state:dist_200"]).resample("D").last().ffill()
    g1 = A.weekly_state(st.map(lambda v: v > 0), days)
    up = A.weekly_state(dist.map(lambda v: v > 0), days)
    return {"G1": g1.fillna(False).astype(bool), "G2": (g1.fillna(False).astype(bool) & up.fillna(False).astype(bool))}


def run(j: dict) -> dict:
    core = A.ser(j["pit24"])
    core = core[core.index >= pd.Timestamp("2019-01-01")]
    fund = A.ser(j["fund"]) * 365
    eq, gold = A.ser(j["eodhd:ACWI"]), A.ser(j["eodhd:XAUUSD"])
    stable = {k.date(): v for k, v in A.ser(j["state:stable_supply_30d"]).items()}
    taker = {k.date(): v for k, v in A.ser(j["state:taker_buy_share_30d"]).items()}
    g = trade_path(core, "rally", 0.0, "l20", True)
    x1v = pd.concat([pd.Series([1.0], index=[core.index[0]]), (1 + trade_returns(core, g, fund)).cumprod()])
    cal = core.resample("D").last().ffill()
    chk = CD.leg_nav(cal, CD.chk_position(cal.index, CD.chk_weekly(cal, stable, taker)))
    rbw = lambda h, d: FA.rb_weights(h, dict(A.BASE))  # noqa: E731
    common = pd.concat({"c": core, "e": eq, "g": gold}, axis=1).dropna().index
    j0 = common[common >= A.J0][0]
    bases = {"RB+清单": A.mix_with_weights({"crypto": chk, "equity": eq, "gold": gold}, rbw, j0)[0],
             "RB+X1V": A.mix_with_weights({"crypto": x1v, "equity": eq, "gold": gold}, rbw, j0)[0]}
    out = {"window": None, "arms": {}, "segments": {}}
    sys.path.insert(0, HERE)
    import s951_event_segments as E
    for bname, nav in bases.items():
        nav = nav[(nav.index >= START) & (nav.index <= A.END)]
        out["window"] = [str(nav.index[0].date()), str(nav.index[-1].date())]
        br = nav.pct_change().dropna()
        gs = gates(j, br.index)
        for gname, gate in gs.items():
            for L in LS:
                if L == 1 and gname == "G2":
                    continue
                key = f"{bname} · {'1倍' if L == 1 else gname + ' ' + str(L) + '倍'}"
                lv, e = levered(br, gate, L, fund)
                lv = pd.concat([pd.Series([1.0], index=[nav.index[0]]), lv])
                s = stats(lv)
                s["share_levered"] = round(float((e > 1).mean()), 3)
                out["arms"][key] = s
                segs = []
                for a, b, name in E.segments(E.CUTS, lv.index[0], lv.index[-1]):
                    x = lv[(lv.index >= a) & (lv.index <= b)]
                    if len(x) > 1 and x.iloc[0] > 0:
                        segs.append({"from": str(a.date()), "opens_with": name, "ret": round(float(x.iloc[-1] / x.iloc[0] - 1), 3),
                                     "max_dd": round(float((x / x.cummax() - 1).min()), 3)})
                out["segments"][key] = segs
    # 判据(登记原样):每个 (底, 门, L≥2):k1 没爆仓 · k2 最大回撤不深于 −50% · k3 回本时间不长于同一个底的 1 倍(luw_le)· k4 ln ≥ 1 倍的 ln
    jd = {}
    for key, s in out["arms"].items():
        if "1倍" in key:
            continue
        base1 = out["arms"][key.split(" · ")[0] + " · 1倍"]
        k = {"k1": not s["wiped_out"], "k2": bool(s["max_dd"] >= -0.50), "k3": luw_le(s["luw"], base1["luw"]),
             "k4": (None if s["ln"] is None else bool(s["ln"] >= base1["ln"]))}
        k["pass"] = A_tri([k["k1"], k["k2"], k["k3"], k["k4"]])
        jd[key] = k
    out["judge"] = jd
    return out


def A_tri(vals):
    if any(v is False for v in vals):
        return False
    if any(v is None for v in vals):
        return None
    return True


def selftest() -> None:
    idx = pd.date_range("2021-01-01", periods=10, freq="D")
    br = pd.Series([0.01, -0.02, 0.0, 0.05, -0.3, 0.01, 0.0, 0.0, 0.0, 0.0], index=idx)
    gate = pd.Series(True, index=idx)
    nav, e = levered(br, gate, 4, pd.Series(0.0, index=idx))
    assert nav.iloc[4] == 0.0 and (nav.iloc[4:] == 0).all()                 # −30% × 4 ⇒ 爆仓,之后记 0
    nav1, _ = levered(br, pd.Series(False, index=idx), 4, pd.Series(0.0, index=idx))
    assert np.allclose(nav1.to_numpy(), (1 + br).cumprod().to_numpy())     # 门关 ⇒ 就是底本身
    navc, _ = levered(pd.Series(0.0, index=idx), gate, 3, pd.Series(0.365, index=idx))
    assert abs(navc.iloc[1] / navc.iloc[0] - (1 - 2 * 0.001)) < 1e-12       # 借两份、年 36.5% ⇒ 一天 0.2%
    print("SELFTEST OK")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    out = run(json.load(open(sys.argv[sys.argv.index("--from-json") + 1])))
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print("WROTE", OUT)
