"""S-944:第四条腿的其余候选 —— TLT / TIP / SLV 判,EEM / EFA / IWM 只报。研究用,不进任何账、不动钱。
口径、核、窗口、尺、判定语义全部照台账「S-940 – S-943 共用口径」与 S-942;直接复用 `s940_multi_asset` 的函数,不重写。
数据 = eodhd 复权(11-30 起由 tradfi_history 每周 2015 起整段重取;不接 yfinance)。

用法(仓库根目录):
    python3 docs/research/s944_ma_fourth_leg.py --selftest
    python3 docs/research/s944_ma_fourth_leg.py --from-json s944_data.json
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
import s940_multi_asset as B  # noqa: E402
from src.data.universe import flex_alloc as FA  # noqa: E402  (B 用的同一个核)

#: 研究前三问(docs/RULEBOOK.md;CI 查)
HOUSE_RULES = {
    "layer": "组合层(账户):RBv2 的第四条腿换成候选 ETF(链上有代币化版本)",
    "ruler": "账户口径,对 LIVE_Y:同 S-942 n1 – n4(DECISIONS 11-11 / 11-12)",
    "uses": ["EXPOSURE", "PORTFOLIO"],
    "varies": {"第四条腿": "S-944:TLT / TIP / SLV 判,EEM / EFA / IWM 只报;底 30/30/20/20、边界 (0.10, 0.30)(同 S-942)",
               "现金收益": "S-941:截断后的现金按 fed funds − 0.30pp 计息"},
}
JUDGED = ("TLT", "TIP", "SLV")
#: T-453 (d):判了但不是盲样的臂(台账 S-944:S-942 的只报里看过白银现货 XAGUSD 作第四条腿)
SEEN_KIN = {"SLV": "看过近亲:S-942 只报里看过 XAGUSD 作第四条腿的全窗口结果"}
REPORT_ONLY = ("EEM", "EFA", "IWM")
OUT = "docs/research/s944_results.json"


def judge(rep: dict, arm: str) -> dict:
    L, X = rep["LIVE_Y"], rep[arm]
    ex = [bl["ex"] for tag in ("D", "H") for bl in X[tag]["_blocks"] if bl["state"] and bl["state"].endswith("e↓")]
    m4 = round(float(np.mean(ex)), 5) if ex else None
    j = {"n1": B.luw_le(X["H"]["luw"], L["H"]["luw"]), "n2": bool(X["H"]["ln"] >= L["H"]["ln"] - 0.02),
         "n3": bool(X["D"]["max_dd"] >= L["D"]["max_dd"]), "n4": None if m4 is None else bool(m4 >= 0), "n4_mean": m4, "n4_blocks": len(ex)}
    j["pass"] = B.tri_and([j[k] for k in ("n1", "n2", "n3", "n4")])
    return j


def run(j: dict) -> dict:
    S = B.build(j)
    base3, bounds3 = dict(FA.BASE_T25), dict(FA.BOUNDS)
    legs3 = {"crypto": S["x1v"], "equity": S["eq"], "gold": S["gold"]}
    common = pd.concat(legs3, axis=1).dropna().index
    j0 = common[common >= B.J0_FROM][0]
    end = common[common <= B.END][-1]
    y = S["y"]
    arms = {"LIVE_Y": B.run_rb(legs3, base3, bounds3, cash_ret=y, start=j0)[0]}
    base4 = {**base3, "dur": 0.20}
    bounds4 = {**bounds3, "dur": (0.10, 0.30)}
    wts = {}
    for s in JUDGED + REPORT_ONLY:
        leg = B.ser(j[f"eodhd:{s}"])
        nav, log = B.run_rb({**legs3, "dur": leg}, base4, bounds4, cash_ret=y, start=j0)
        arms[s] = nav
        wts[s] = round(float(np.mean([r["dur"] for r in log])), 3)
    state_at = B.states(S["core"], S["eq"])
    rep = B.report(arms, "LIVE_Y", state_at, j0, B.SPLIT, end)
    judges = {s: judge(rep, s) for s in JUDGED}
    # T-453 (d):只报臂照同一把尺报 n1 – n4,但不下判定(登记:不判、不挑)⇒ 没有 pass,标 judged=False
    only = {s: {**{k: v for k, v in judge(rep, s).items() if k != "pass"}, "judged": False} for s in REPORT_ONLY}

    def strip(r):
        return {a: {t: {k: v for k, v in x.items() if k != "_blocks"} for t, x in rr.items()} for a, rr in r.items()}
    return {"window": {"j0": str(j0.date()), "end": str(end.date())}, "report": strip(rep), "judge": judges,
            "report_only_same_ruler": only, "seen_kin": dict(SEEN_KIN), "mean_fourth_leg_weight": wts}


def selftest() -> None:
    rng = np.random.default_rng(944)
    days = pd.date_range("2018-01-01", "2026-11-30", freq="D")
    bd = days[days.weekday < 5]

    def walk(ix, mu, sd):
        return np.exp(np.cumsum(mu + sd * rng.standard_normal(len(ix))))
    fmt = lambda ix, v: [[d.strftime("%y%m%d"), float(x)] for d, x in zip(ix, v)]
    j = {"pit24": fmt(days[days >= "2019-01-01"], walk(days[days >= "2019-01-01"], 0.001, 0.035)),
         "fund": fmt(days[days >= "2020-01-01"], np.full((days >= "2020-01-01").sum(), 0.0003)),
         "fed_funds": fmt(days, np.full(len(days), 2.0)),
         **{f"eodhd:{s}": fmt(bd, walk(bd, 0.0002, 0.01)) for s in ("ACWI", "XAUUSD", "AGG", "XAGUSD") + JUDGED + REPORT_ONLY}}
    out = run(j)
    assert set(out["judge"]) == set(JUDGED) and set(out["report_only_same_ruler"]) == set(REPORT_ONLY)
    assert all(set(v) >= {"n1", "n2", "n3", "n4", "pass"} for v in out["judge"].values())
    assert all("pass" not in v and v["judged"] is False for v in out["report_only_same_ruler"].values())
    assert set(out["seen_kin"]) <= set(JUDGED)
    assert FA.LEGS == ("crypto", "equity", "gold")
    print("SELFTEST OK", json.dumps({s: out["judge"][s]["pass"] for s in JUDGED}))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    j = json.load(open(sys.argv[sys.argv.index("--from-json") + 1]))
    out = run(j)
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print(json.dumps({a: {t: {k: v for k, v in x.items() if k in ("ln", "ann", "max_dd", "luw")} for t, x in r.items()}
                      for a, r in out["report"].items()}, ensure_ascii=False))
    print("JUDGE", json.dumps(out["judge"], ensure_ascii=False))
    print("ONLY", json.dumps(out["report_only_same_ruler"], ensure_ascii=False))
    print("W4", out["mean_fourth_leg_weight"])
    print("WROTE", OUT)
