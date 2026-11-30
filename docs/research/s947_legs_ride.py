"""S-947:多资产「乘浪」—— 股 / 金两条腿也走生产的 X1V 核(现在是持有),账户在现行的尺上是更好还是更差。研究用,不进任何账、不动钱。
口径与判据见台账 S-947(先登记后计算)。U1 = 生产账户(RB_T25:加密 X1V + ACWI + XAUUSD,RBv2 权重),窗口 / 分段 / 尺全部复用 S-940
(`s940_multi_asset`);U0 = 2015 – 2019 的两条腿 TradFi 账户(没有加密腿;已有的检验都没看过这一段的股 / 金趋势)。
Project X 的一对(常数 T25、X1 不缩放)只报不判。

用法(仓库根目录):
    python3 docs/research/s947_legs_ride.py --selftest
    python3 docs/research/s947_legs_ride.py --from-json s947_data.json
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
from src.data.evaluation.house_rules import EXPOSURE, PORTFOLIO  # noqa: E402
from src.data.signals.tom import WARM, trade_path, trade_returns  # noqa: E402
from src.data.universe import flex_alloc as FA  # noqa: E402
import s940_multi_asset as B  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md;CI 查)
HOUSE_RULES = {
    "layer": "③ 敞口层,用在多资产账户的股 / 金腿上(加密腿照旧 X1V)",
    "ruler": "账户口径(S-940 同尺):回本时间(右截断、同高点 ⇒ 不可评)、ln 末值、最大回撤、ACWI 在 200 日线下的 91 天块超额",
    "uses": ["EXPOSURE", "PORTFOLIO"],
    "varies": {"股 / 金腿的敞口": "S-947:生产 X1V 核用在 ACWI / XAUUSD 收盘上(原来是持有);空仓部分现金收益 0",
               "X1V 上限(股 / 金腿)": "S-932:现货版截在 1.0(TRADE_PATH §3c)",
               "U0 账户": "S-947:2015 – 2019 没有加密腿 ⇒ 两条腿按 T25 的 30 : 20 归一成 60 / 40 常数配比",
               "Project X 对照(只报)": "S-947:常数 T25、三条腿都走 X1(vol=False)",
               "① 的序列": "S-940:LIVE = 生产规则,但 ① 用 cap_pit24(生产前向读 core_u_replay,不是同一条)",
               "段边界与块": "S-940:D 段末 → H 段首那一笔不进任一段;块收益 = 块内首观测 → 末观测;状态为 None 的块不进 e4"},
}
assert (B.BEAR, B.SIZE, B.EXIT, B.VOL) == ("rally", 0.0, "l20", True)
assert EXPOSURE["production"][0] == 0.0 and PORTFOLIO["leverage_max"] >= 1.0

OUT = "docs/research/s947_results.json"
U0_FROM, U0_END = pd.Timestamp("2015-01-01"), pd.Timestamp("2019-07-21")
U0_W = {"equity": 0.6, "gold": 0.4}
TOL_LN = 0.02


def trend_leg(close: pd.Series, vol: bool) -> tuple[pd.Series, pd.Series]:
    """现货腿走生产核:g = trade_path(…, vol) 截在 1.0;收益 = trade_returns(无资金费,空仓 0)。返回 (腿净值, g)。"""
    c = close.dropna()
    g = trade_path(c, B.BEAR, B.SIZE, B.EXIT, vol).clip(upper=1.0)
    r = trade_returns(c, g)
    return pd.concat([pd.Series([1.0], index=[c.index[0]]), (1 + r).cumprod()]), g


def x1_leg(core: pd.Series, fund_ann: pd.Series) -> pd.Series:
    """Project X 的加密腿:与 S-946 / PX_CORE_X1 同 —— 生产核 vol=False,上限照旧 1.3、资金费照旧。"""
    g = trade_path(core, B.BEAR, B.SIZE, B.EXIT, False)
    r = trade_returns(core, g, fund_ann)
    return pd.concat([pd.Series([1.0], index=[core.index[0]]), (1 + r).cumprod()])


def flat_share(g: pd.Series, a: pd.Timestamp, b: pd.Timestamp) -> float:
    x = g[(g.index >= a) & (g.index <= b)]
    return round(float((x == 0).mean()), 3) if len(x) else float("nan")


def judge(rep: dict, u0: dict) -> dict:
    L, X = rep["LIVE"], rep["LEGS"]
    ex = [bl["ex"] for tag in ("D", "H") for bl in X[tag]["_blocks"] if bl["state"] and bl["state"].endswith("e↓")]
    m4 = round(float(np.mean(ex)), 5) if ex else None
    j = {"e1": B.luw_le(X["H"]["luw"], L["H"]["luw"]),
         "e2": bool(X["H"]["ln"] >= L["H"]["ln"] - TOL_LN),
         "e3": bool(X["D"]["max_dd"] >= L["D"]["max_dd"]),
         "e4": None if m4 is None else bool(m4 >= 0), "e4_mean": m4, "e4_blocks": len(ex),
         "e5": B.luw_le(u0["LEGS"]["luw"], u0["HOLD"]["luw"]),
         "e6": bool(u0["LEGS"]["ln"] >= u0["HOLD"]["ln"] - TOL_LN)}
    j["pass"] = B.tri_and([j[k] for k in ("e1", "e2", "e3", "e4", "e5", "e6")])
    return j


def run(j: dict) -> dict:
    core = B.ser(j["pit24"])
    core = core[core.index >= B.CORE_FROM]
    fund = B.ser(j["fund"]) * 365
    eq_all, gold_all = B.ser(j["eodhd:ACWI"]), B.ser(j["eodhd:XAUUSD"])
    eq_all, gold_all = eq_all[eq_all.index >= U0_FROM], gold_all[gold_all.index >= U0_FROM]
    x1v, _ = B.x1v_leg(core, fund)
    eq_t, g_eq = trend_leg(eq_all, True)
    gold_t, g_gold = trend_leg(gold_all, True)
    # ── U1:生产账户 ──
    held = {"crypto": x1v, "equity": eq_all, "gold": gold_all}
    common = pd.concat(held, axis=1).dropna().index
    j0 = common[common >= B.J0_FROM][0]
    end = common[common <= B.END][-1]
    base3, bounds3 = dict(FA.BASE_T25), dict(FA.BOUNDS)
    arms = {}
    arms["LIVE"], _ = B.run_rb(held, base3, bounds3, start=j0)
    arms["LEGS"], log_legs = B.run_rb({"crypto": x1v, "equity": eq_t, "gold": gold_t}, base3, bounds3, start=j0)
    arms["T25_K"], _ = B.run_mix(held, lambda h, d: dict(base3), start=j0)
    x1 = x1_leg(core, fund)
    eq_x1, _ = trend_leg(eq_all, False)
    gold_x1, _ = trend_leg(gold_all, False)
    arms["PX_T25_X1"], _ = B.run_mix({"crypto": x1, "equity": eq_all, "gold": gold_all}, lambda h, d: dict(base3), start=j0)
    arms["PX_T25_X1_LEGS"], _ = B.run_mix({"crypto": x1, "equity": eq_x1, "gold": gold_x1}, lambda h, d: dict(base3), start=j0)
    arms = {k: v[v.index <= end] for k, v in arms.items()}
    state_at = B.states(core, eq_all)
    rep = B.report({k: arms[k] for k in ("LIVE", "LEGS")}, "LIVE", state_at, j0, B.SPLIT, end)
    rep_px = B.report({k: arms[k] for k in ("PX_T25_X1", "PX_T25_X1_LEGS", "LIVE")}, "PX_T25_X1", state_at, j0, B.SPLIT, end)
    # ── U0:2015 – 2019,两条腿 TradFi ──
    u0_legs_h = {"equity": eq_all, "gold": gold_all}
    u0_common = pd.concat(u0_legs_h, axis=1).dropna().index
    u0_start = u0_common[u0_common >= eq_all.index[WARM]][0]
    u0_end = u0_common[u0_common <= U0_END][-1]
    with B.legs_override(("equity", "gold"), None):
        h0, _ = FA.dynamic_mix_nav(u0_legs_h, lambda h, d: dict(U0_W), reb=B.REB, cost=B.COST, start=u0_start)
        t0, _ = FA.dynamic_mix_nav({"equity": eq_t, "gold": gold_t}, lambda h, d: dict(U0_W), reb=B.REB, cost=B.COST, start=u0_start)
    h0, t0 = h0[h0.index <= u0_end], t0[t0.index <= u0_end]
    u0 = {"window": [str(u0_start.date()), str(u0_end.date())], "HOLD": B.stats(h0), "LEGS": B.stats(t0)}
    mean_w = {k: round(float(np.mean([r[k] for r in log_legs])), 3) for k in ("crypto", "equity", "gold")}
    out = {"window": {"j0": str(j0.date()), "split": str(B.SPLIT.date()), "end": str(end.date())},
           "judge": judge(rep, u0), "U1": strip(rep), "U0": u0, "PX_report_only": strip(rep_px),
           "flat_share": {"equity_D": flat_share(g_eq, j0, B.SPLIT), "equity_H": flat_share(g_eq, B.SPLIT, end),
                          "gold_D": flat_share(g_gold, j0, B.SPLIT), "gold_H": flat_share(g_gold, B.SPLIT, end),
                          "equity_U0": flat_share(g_eq, u0_start, u0_end), "gold_U0": flat_share(g_gold, u0_start, u0_end)},
           "LEGS_mean_weights": mean_w}
    return out


def strip(rep: dict) -> dict:
    return {a: {t: {k: v for k, v in x.items() if k != "_blocks"} for t, x in r.items()} for a, r in rep.items()}


def selftest() -> None:
    rng = np.random.default_rng(947)
    cal = pd.date_range("2015-01-01", "2026-11-30", freq="D")
    bd = cal[cal.weekday < 5]

    def walk(ix, mu, sd):
        return [[d.strftime("%y%m%d"), float(v)] for d, v in zip(ix, 100 * np.exp(np.cumsum(mu + sd * rng.standard_normal(len(ix)))))]
    j = {"pit24": [r for r in walk(cal, 0.0008, 0.035) if r[0] >= "190101"], "fund": [[d.strftime("%y%m%d"), 0.0003] for d in cal if d >= pd.Timestamp("2020-01-01")],
         "eodhd:ACWI": walk(bd, 0.0003, 0.01), "eodhd:XAUUSD": walk(bd, 0.0002, 0.009)}
    c = B.ser(j["eodhd:ACWI"])
    leg, g = trend_leg(c, True)
    assert g.max() <= 1.0 + 1e-12 and (g >= 0).all()                                         # 现货腿:截 1.0、只多不空
    assert np.allclose(g.to_numpy(), trade_path(c, "rally", 0.0, "l20", True).clip(upper=1.0).to_numpy())
    assert (g.iloc[:200] == 1.0).all() and (g == 0).any()                                    # 预热段 1.0;守卫会咬人:这段数据上确实空过仓
    out = run(j)
    assert set(out["judge"]) >= {"e1", "e2", "e3", "e4", "e5", "e6", "pass"}
    assert out["U0"]["window"][1] <= "2019-07-21" and out["window"]["j0"] >= "2019-07-22"   # U0 与 U1 不重叠
    print("SELFTEST OK", json.dumps(out["judge"], ensure_ascii=False))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    out = run(json.load(open(sys.argv[sys.argv.index("--from-json") + 1])))
    print("JUDGE", json.dumps(out["judge"], ensure_ascii=False))
    print("U0", json.dumps(out["U0"], ensure_ascii=False))
    print("FLAT", json.dumps(out["flat_share"]), "| W", json.dumps(out["LEGS_mean_weights"]))
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print("WROTE", OUT)
