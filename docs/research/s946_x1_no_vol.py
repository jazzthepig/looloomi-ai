"""S-946:「不惧波动」放到我们自己的系统上 —— X1V 去掉波动率缩放(X1)在现行的尺上是更好还是更差。研究用,不进任何账、不动钱。
口径与判据见台账 S-946(先登记后计算)。宇宙、窗口、块、读数全部复用 S-939(`s939_x1v_entries`)与 S-940(`s940_multi_asset`)的函数;
两条臂都是生产 `tom.trade_path(close, 'rally', 0, 'l20', vol=…)` + `trade_returns`,只差 vol。

用法(仓库根目录):
    python3 docs/research/s946_x1_no_vol.py --selftest
    python3 docs/research/s946_x1_no_vol.py --from-json s938_data.json s932_data.json s937_data.json
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
from src.data.evaluation.house_rules import EXPOSURE  # noqa: E402
from src.data.signals.tom import CAP, WARM, trade_path, trade_returns  # noqa: E402
from src.data.universe.forward_books import TOM_ARMS  # noqa: E402
import s939_x1v_entries as E  # noqa: E402
import s940_multi_asset as B  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md;CI 查)
HOUSE_RULES = {
    "layer": "③ 敞口层:生产 ① X1V 的「V」(波动率缩放)拿掉,只多不空",
    "ruler": "回本时间(右截断、同高点 ⇒ 不可评)、ln 末值、① 对 200 日线 × 91 天块(DECISIONS 11-11 / 11-15)",
    "uses": ["EXPOSURE"],
    "varies": {"波动率缩放": "S-946:vol=False(其余规则一字不动;加仓上限 1.3、资金费照旧)",
               "X1V 上限(U2)": "S-932:单资产现货版截在 1.0(TRADE_PATH §3c)",
               "X1V 的输入(U2)": "S-932:内核用在单资产收盘上(生产 CORE_X1V 的输入是 ① NAV)"},
}
KEY, BEAR, SIZE, EXIT, VOL = TOM_ARMS["CORE_X1V"]
assert (BEAR, SIZE, EXIT, VOL) == ("rally", 0.0, "l20", True)
assert EXPOSURE["allowed"][1] >= CAP

OUT = "docs/research/s946_results.json"


def arms(c: pd.Series, clip1: bool) -> dict:
    g1v = trade_path(c, BEAR, SIZE, EXIT, True)
    g1 = trade_path(c, BEAR, SIZE, EXIT, False)
    if clip1:
        g1v, g1 = g1v.clip(upper=1.0), g1.clip(upper=1.0)
    return {"X1V": g1v, "X1": g1}


def run_asset(name: str, c: pd.Series, fund, clip1: bool) -> dict | None:
    c = c[c.index <= E.END].dropna()
    if len(c) < E.MIN_BARS:
        return None
    g = arms(c, clip1)
    start = c.index[WARM]
    rets = {}
    for a, ga in g.items():
        r = trade_returns(c, ga, fund) if fund is not None else trade_returns(c, ga)
        rets[a] = r[r.index > start]
    navs = {a: pd.concat([pd.Series([1.0], index=[start]), (1 + r).cumprod()]) for a, r in rets.items()}
    st = {a: B.stats(nv) for a, nv in navs.items()}
    bl = E.blocks(pd.DatetimeIndex([start] + list(rets["X1V"].index)), c, rets)
    exp = {a: round(float(ga[ga.index > start].mean()), 3) for a, ga in g.items()}
    return {"asset": name, "window": [str(start.date()), str(c.index[-1].date())], "stats": st, "mean_exposure": exp, "blocks": bl}


def judge(u1: dict, u2: list) -> dict:
    s = u1["stats"]
    up = [b["ex_X1"] for b in u1["blocks"] if b["state"] == "up"]
    dn = [b["ex_X1"] for b in u1["blocks"] if b["state"] == "down"]
    dln = [r["stats"]["X1"]["ln"] - r["stats"]["X1V"]["ln"] for r in u2]
    dl = [B.luw_le(r["stats"]["X1"]["luw"], r["stats"]["X1V"]["luw"]) for r in u2]
    dl_eval = [x for x in dl if x is not None]
    j = {"w1": bool(s["X1"]["ln"] >= s["X1V"]["ln"]),
         "w2": B.luw_le(s["X1"]["luw"], s["X1V"]["luw"]),
         "up_mean": round(float(np.mean(up)), 5) if up else None, "n_up": len(up),
         "down_mean": round(float(np.mean(dn)), 5) if dn else None, "n_down": len(dn),
         "u2_share_dln_ge0": round(float(np.mean([x >= 0 for x in dln])), 3),
         "u2_share_dluw_ge0": round(float(np.mean(dl_eval)), 3) if dl_eval else None,
         "u2_luw_not_evaluable": int(sum(1 for x in dl if x is None)), "u2_n": len(u2),
         "u2_median_dln": round(float(np.median(dln)), 4)}
    j["w3"] = bool(up and dn and j["up_mean"] >= 0 and j["down_mean"] >= -0.01)
    j["w4"] = None if j["u2_share_dluw_ge0"] is None else bool(j["u2_share_dln_ge0"] >= 0.5 and j["u2_share_dluw_ge0"] >= 0.5)
    j["pass"] = B.tri_and([j[k] for k in ("w1", "w2", "w3", "w4")])
    return j


def run(p938: str, p932: str, p937: str) -> dict:
    j8, j2, j7 = json.load(open(p938)), json.load(open(p932)), json.load(open(p937))
    pit = E.series(j8["pit24"])
    pit = pit[pit.index >= E.U1_FROM]
    fund = E.series(j8["fund"]) * 365
    u1 = run_asset("CORE_cap_pit24", pit, fund, clip1=False)
    u2 = []
    for s_, rows in sorted(j2["px"].items()):
        r = run_asset(s_, pd.Series({pd.Timestamp(dt.datetime.strptime(a, "%y%m%d")): c for a, o, h, l, c in rows}).sort_index(), None, True)
        if r:
            u2.append(r)
    for s_, rows in sorted(j7["spot"].items()):
        r = run_asset(f"{s_}_spot", E.series(rows), None, True)
        if r:
            u2.append(r)
    return {"judge": judge(u1, u2), "U1": u1, "n_U2": len(u2), "U2": u2}


def selftest() -> None:
    rng = np.random.default_rng(946)
    idx = pd.date_range("2019-01-01", periods=1500, freq="D")
    c = pd.Series(100 * np.exp(np.cumsum(0.0008 + 0.03 * rng.standard_normal(1500))), index=idx)
    g = arms(c, clip1=False)
    assert np.allclose(g["X1V"].to_numpy(), trade_path(c, BEAR, SIZE, EXIT, True).to_numpy())   # X1V = 生产原样
    assert (g["X1"] >= g["X1V"] - 1e-12).all()                                                   # 缩放只降不加 ⇒ X1 处处不低于 X1V
    assert (g["X1"] != g["X1V"]).any()                                                           # 守卫会咬人:这段数据上缩放确实动过
    r = run_asset("SYN", c, None, False)
    assert r and set(r["stats"]) == {"X1V", "X1"}
    print("SELFTEST OK", json.dumps({a: r["stats"][a]["ln"] for a in r["stats"]}))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    i = sys.argv.index("--from-json")
    out = run(sys.argv[i + 1], sys.argv[i + 2], sys.argv[i + 3])
    print("U1", json.dumps({k: out["U1"][k] for k in ("window", "stats", "mean_exposure")}, ensure_ascii=False))
    print("JUDGE", json.dumps(out["judge"], ensure_ascii=False), "| n_U2", out["n_U2"])
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print("WROTE", OUT)
