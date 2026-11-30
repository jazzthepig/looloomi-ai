"""S-940 – S-943:多资产这一层 —— 研究用,不进任何账、不动钱。口径、臂与判据见台账「S-940 – S-943 共用口径」与各条预注册(先登记后计算)。

- S-940 基线(描述,定基准):LIVE(生产 RBv2)/ T25_K / HOLD(同样的腿、加密 = 持有 ①)/ G6040 / ACWI / ①。
- S-941 现金按代币化国债计息(量级):LIVE_Y(账户现金 × y)/ LIVE_Y2(再加 X1V 空仓部分 × y)。
- S-942 加久期腿(判):DUR4 = 加密 X1V / ACWI / XAUUSD / AGG 的 RBv2,对 LIVE_Y;另「只报」TLT / TIP / EEM / XAGUSD 作第四条腿。
- S-943 风险平价 + 组合层杠杆(判):RP10 / RP15,对 LIVE_Y。

全部用生产的核:`tom.trade_path` / `trade_returns`(加密腿)、`flex_alloc.dynamic_mix_nav` / `rb_weights`(组合);
多于三条腿时临时覆盖 `flex_alloc.LEGS / BOUNDS`(S-801 的先例,不改 src),用完还原(selftest 钉住)。

用法(仓库根目录):
    python3 docs/research/s940_multi_asset.py --selftest
    python3 docs/research/s940_multi_asset.py --from-json s940_data.json
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from src.data.evaluation.house_rules import EXPOSURE, PORTFOLIO  # noqa: E402
from src.data.signals.tom import trade_path, trade_returns  # noqa: E402
from src.data.universe import flex_alloc as FA  # noqa: E402
from src.data.universe.forward_books import TOM_ARMS  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md;CI 查)
HOUSE_RULES = {
    "layer": "组合层(账户):加密 X1V 腿 + 链上可交易的股票 / 黄金 / 久期 / 现金",
    "ruler": "账户口径:ln 末值、回本时间(右截断、同高点截断 ⇒ 不可评)、状态(① × ACWI 各对 200 日线)× 91 天块超额(DECISIONS 11-11 / 11-12)",
    "uses": ["EXPOSURE", "PORTFOLIO"],
    "varies": {"多资产的基准": "S-940:HOLD = 同样的腿、同样的常数配比、加密腿持有 ①",
               "现金收益": "S-941:账户现金(与 X1V 空仓部分)按 fed funds − 0.30pp 计息(代币化国债)",
               "第四条腿(久期)": "S-942:RBv2 加 AGG,底 30/30/20/20、边界 (0.10, 0.30)",
               "权重算法与组合层杠杆": "S-943:波动倒数 + 加密 ≤ 0.40 + 缩放到 LIVE_Y 的事前波动,杠杆上限 1.0 / 1.5,利差 1%/年",
               # T-452 (e) 补写(实现本来如此,登记没写死;台账「S-940 – S-943 复核补注」)
               "① 的序列": "S-940:LIVE = 生产规则,但 ① 用 cap_pit24(生产前向读 core_u_replay,不是同一条)",
               "段边界与块": "S-940:D 段末 → H 段首那一笔不进任一段;块收益 = 块内首观测 → 末观测;状态为 None 的块不进 n4 / r4",
               "接缝门槛": "S-942:重叠 < 60 天 ⇒ 不可用(另加在中位 / 离散度两条之上)",
               "r4 的状态数": "S-943:只数窗口里出现过的状态",
               "RP 的冷启动": "S-943:63 日有效观测 < 40 ⇒ 回退到 LIVE 的底配比(久期 0、不乘 k、不截断)"},
}
KEY, BEAR, SIZE, EXIT, VOL = TOM_ARMS["CORE_X1V"]
assert (BEAR, SIZE, EXIT, VOL) == ("rally", 0.0, "l20", True)
assert PORTFOLIO["leverage_max"] >= 1.5 and EXPOSURE["production"][0] == 0.0

OUT = "docs/research/s940_results.json"
CORE_FROM = pd.Timestamp("2019-01-01")
J0_FROM, SPLIT, END = pd.Timestamp("2019-07-22"), pd.Timestamp("2023-01-01"), pd.Timestamp("2026-11-27")
FEE_PP, SPREAD, BLOCK = 0.30, 0.01, 91
REB, COST = 21, 20 / 1e4
CRYPTO_CAP = 0.40
SPLICE_MED, SPLICE_SPREAD = 0.005, 0.01


def D(s: str) -> pd.Timestamp:
    return pd.Timestamp(dt.datetime.strptime(s, "%y%m%d"))


def ser(rows) -> pd.Series:
    return pd.Series({D(a): float(v) for a, v in rows}).sort_index()


# ── 腿 ────────────────────────────────────────────────────────────────────

def cash_yield(fed_funds: pd.Series, end: pd.Timestamp) -> pd.Series:
    """日历日的现金日收益:max(0, fed funds − 0.30pp)/ 365。"""
    cal = pd.date_range(fed_funds.index.min(), end, freq="D")
    ff = fed_funds.reindex(cal).ffill()
    return ((ff - FEE_PP).clip(lower=0) / 100 / 365).rename("y")


def x1v_leg(core: pd.Series, fund_ann: pd.Series, y: pd.Series | None = None) -> tuple[pd.Series, pd.Series]:
    """生产口径的 ① X1V:返回 (腿净值, 敞口 g)。y 给了 ⇒ 空仓部分按 y 计息(S-941 LIVE_Y2)。"""
    g = trade_path(core, BEAR, SIZE, EXIT, VOL)
    r = trade_returns(core, g, fund_ann)
    if y is not None:
        idle = (1 - g.reindex(core.index).shift(1)).clip(lower=0, upper=1).loc[r.index].fillna(0)
        r = r + idle * y.reindex(r.index).fillna(0)
    nav = pd.concat([pd.Series([1.0], index=[core.index[0]]), (1 + r).cumprod()])
    return nav, g


def splice(yf: pd.Series | None, eo: pd.Series | None, at: pd.Timestamp = pd.Timestamp("2022-09-01")) -> tuple[pd.Series | None, dict]:
    """登记的接缝规则:重叠段 eodhd / yfinance 比值的中位数偏离 1 ≤ 0.5% 且 q90 − q10 ≤ 1% 才接。"""
    if yf is None or eo is None:
        return None, {"ok": False, "why": "缺一边"}
    ov = (eo / yf).dropna()
    ov = ov[ov.index >= at]
    if len(ov) < 60:
        return None, {"ok": False, "why": f"重叠 {len(ov)} 天"}
    med, spr = float(ov.median()), float(ov.quantile(0.9) - ov.quantile(0.1))
    info = {"n": len(ov), "median_ratio": round(med, 5), "q90_q10": round(spr, 5)}
    if abs(med - 1) > SPLICE_MED or spr > SPLICE_SPREAD:
        return None, {**info, "ok": False, "why": "接缝不过(两边复权口径不同)"}
    return pd.concat([yf[yf.index < at] * med, eo[eo.index >= at]]), {**info, "ok": True}


# ── 核(覆盖腿数)───────────────────────────────────────────────────────────

@contextlib.contextmanager
def legs_override(legs: tuple, bounds: dict | None = None):
    """临时把 flex_alloc 的 LEGS / BOUNDS 换成 legs / bounds(BOUNDS 原地改,因为 clip_to_budget 的默认参数绑着这个 dict)。"""
    old_legs, old_bounds = FA.LEGS, dict(FA.BOUNDS)
    FA.LEGS = tuple(legs)
    if bounds is not None:
        FA.BOUNDS.clear()
        FA.BOUNDS.update(bounds)
    try:
        yield
    finally:
        FA.LEGS = old_legs
        FA.BOUNDS.clear()
        FA.BOUNDS.update(old_bounds)


def run_mix(legs: dict, weights_fn, cash_ret=None, overlay_ret=None, start=None) -> tuple[pd.Series, list]:
    with legs_override(tuple(legs), None):
        return FA.dynamic_mix_nav(legs, weights_fn, reb=REB, cost=COST, start=start, cash_ret=cash_ret, overlay_ret=overlay_ret)


def run_rb(legs: dict, base: dict, bounds: dict, cash_ret=None, start=None) -> tuple[pd.Series, list]:
    with legs_override(tuple(legs), bounds):
        return FA.dynamic_mix_nav(legs, lambda h, d: FA.rb_weights(h, base), reb=REB, cost=COST, start=start, cash_ret=cash_ret)


def ex_ante_vol(cov: np.ndarray, w: np.ndarray) -> float:
    return float(math.sqrt(max(float(w @ cov @ w), 0.0)))


def rp_weights_fn(names: tuple, live_base: dict, live_bounds: dict, lev: float):
    """S-943:波动倒数 → 加密 ≤ 0.40 → 乘 k = min(L, σ_LIVE / σ_RP);σ_LIVE = 同一份协方差下 LIVE_Y 当天目标权重的事前波动。"""
    live_names = tuple(live_base)

    def fn(hist: pd.DataFrame, d) -> dict:
        win = hist[list(names)].dropna().tail(FA.VOL_WINDOW)
        if len(win) < FA.MIN_OBS:
            return {k: (live_base.get(k, 0.0)) for k in names}
        cov = win.cov().values
        sig = np.maximum(np.sqrt(np.diag(cov)), FA.SIGMA_FLOOR)
        w = (1 / sig) / (1 / sig).sum()
        i = names.index("crypto")
        if w[i] > CRYPTO_CAP:
            extra = w[i] - CRYPTO_CAP
            w[i] = CRYPTO_CAP
            others = [j for j in range(len(names)) if j != i]
            w[others] += extra * w[others] / w[others].sum()
        with legs_override(live_names, live_bounds):
            lw = FA.rb_weights(hist[list(live_names)], live_base)
        lv = np.array([lw.get(k, 0.0) if k in lw else 0.0 for k in names])
        s_live, s_rp = ex_ante_vol(cov, lv), ex_ante_vol(cov, w)
        k = min(lev, s_live / s_rp) if s_rp > 0 else 1.0
        return dict(zip(names, (w * k).tolist()))
    return fn


# ── 尺 ────────────────────────────────────────────────────────────────────

def seg(nav: pd.Series, a: pd.Timestamp, b: pd.Timestamp) -> pd.Series:
    x = nav[(nav.index >= a) & (nav.index <= b)]
    return x / x.iloc[0]


def luw(nav: pd.Series) -> dict:
    """最长水下(日历天),右截断;截断时给出那段的起点(高点日)。"""
    peak_v, peak_d, best = -1.0, None, 0
    for d, v in nav.items():
        if v >= peak_v:
            if peak_d is not None:
                best = max(best, (d - peak_d).days)
            peak_v, peak_d = v, d
    tail = (nav.index[-1] - peak_d).days
    if tail > 0 and tail >= best:
        return {"days": int(tail), "censored_from": str(peak_d.date())}
    return {"days": int(best), "censored_from": None}


def luw_le(a: dict, b: dict):
    """a 的回本时间 ≤ b 的?两边都从同一个高点日被截断 ⇒ None(不可评)。"""
    if a["censored_from"] and a["censored_from"] == b["censored_from"]:
        return None
    return bool(a["days"] <= b["days"])


def stats(nav: pd.Series) -> dict:
    yrs = (nav.index[-1] - nav.index[0]).days / 365.25
    ln = float(math.log(nav.iloc[-1]))
    dd = float((nav / nav.cummax() - 1).min())
    return {"ln": round(ln, 4), "ann": round(math.exp(ln / yrs) - 1, 4) if yrs > 0 else None, "max_dd": round(dd, 4), "luw": luw(nav)}


def states(core: pd.Series, acwi: pd.Series) -> callable:
    c_ma, a_ma = core.rolling(200).mean(), acwi.rolling(200).mean()

    def at(d: pd.Timestamp) -> str | None:
        ci, ai = core.index[core.index <= d], acwi.index[acwi.index <= d]
        if not len(ci) or not len(ai) or pd.isna(c_ma.loc[ci[-1]]) or pd.isna(a_ma.loc[ai[-1]]):
            return None
        return ("c↑" if core.loc[ci[-1]] > c_ma.loc[ci[-1]] else "c↓") + ("e↑" if acwi.loc[ai[-1]] > a_ma.loc[ai[-1]] else "e↓")
    return at


def blocks(nav: pd.Series, ref: pd.Series, state_at, a: pd.Timestamp, b: pd.Timestamp) -> list[dict]:
    out, s = [], a
    while s + pd.Timedelta(days=BLOCK) <= b:
        e = s + pd.Timedelta(days=BLOCK)

        def ret(x):
            w = x[(x.index >= s) & (x.index <= e)]
            return float(w.iloc[-1] / w.iloc[0] - 1) if len(w) > 1 else 0.0
        ra, rr = ret(nav), ret(ref)
        out.append({"from": str(s.date()), "state": state_at(s), "arm": round(ra, 5), "ref": round(rr, 5), "ex": round((1 + ra) / (1 + rr) - 1, 5)})
        s = e
    return out


def by_state(bl: list[dict]) -> dict:
    out = {}
    for b in bl:
        out.setdefault(b["state"], []).append(b["ex"])
    return {k: {"n": len(v), "mean_ex": round(float(np.mean(v)), 5)} for k, v in out.items()}


def report(arms: dict, ref_name: str, state_at, j0, split, end) -> dict:
    out = {}
    for name, nav in arms.items():
        r = {}
        for tag, a, b in (("D", j0, split - pd.Timedelta(days=1)), ("H", split, end), ("ALL", j0, end)):
            x = seg(nav, a, b)
            r[tag] = stats(x)
            if name != ref_name:
                ref = seg(arms[ref_name], a, b)
                bl = blocks(x, ref, state_at, x.index[0], x.index[-1])
                r[tag]["vs_ref_by_state"] = by_state(bl)
                r[tag]["_blocks"] = bl
        out[name] = r
    return out


def tri_and(vals: list) -> object:
    if any(v is False for v in vals):
        return False
    if any(v is None for v in vals):
        return None
    return True


# ── 主流程 ────────────────────────────────────────────────────────────────

def build(j: dict) -> dict:
    core = ser(j["pit24"])
    core = core[core.index >= CORE_FROM]
    fund = ser(j["fund"]) * 365
    ff = ser(j["fed_funds"])
    y = cash_yield(ff, END + pd.Timedelta(days=3))
    eq, gold, agg, xag = (ser(j[f"eodhd:{s}"]) for s in ("ACWI", "XAUUSD", "AGG", "XAGUSD"))
    x1v, g = x1v_leg(core, fund)
    x1v_y, _ = x1v_leg(core, fund, y)
    extra = {}
    notes = {}
    for s in ("TLT", "TIP", "EEM"):
        sp, info = splice(ser(j[f"yf:{s}"]) if f"yf:{s}" in j else None, ser(j[f"eodhd:{s}"]) if f"eodhd:{s}" in j else None)
        notes[s] = info
        if sp is not None:
            extra[s] = sp
    extra["XAGUSD"] = xag
    return {"core": core, "x1v": x1v, "x1v_y": x1v_y, "g": g, "eq": eq, "gold": gold, "agg": agg, "y": y, "extra": extra, "splice": notes}


def run(j: dict) -> dict:
    B = build(j)
    base3, bounds3 = dict(FA.BASE_T25), dict(FA.BOUNDS)
    legs3 = {"crypto": B["x1v"], "equity": B["eq"], "gold": B["gold"]}
    common = pd.concat(legs3, axis=1).dropna().index
    j0 = common[common >= J0_FROM][0]
    end = common[common <= END][-1]
    y = B["y"]
    arms = {}
    # S-940
    arms["LIVE"], logL = run_rb(legs3, base3, bounds3, start=j0)
    arms["T25_K"], _ = run_mix(legs3, lambda h, d: dict(base3), start=j0)
    arms["HOLD"], _ = run_mix({"crypto": B["core"], "equity": B["eq"], "gold": B["gold"]}, lambda h, d: dict(base3), start=j0)
    arms["G6040"], _ = run_mix({"equity": B["eq"], "dur": B["agg"]}, lambda h, d: {"equity": 0.6, "dur": 0.4}, start=j0)
    idx = arms["LIVE"].index
    for name, s in (("ACWI", B["eq"]), ("CORE", B["core"])):
        x = s.reindex(idx).ffill()
        arms[name] = x / x.iloc[0]
    # S-941
    arms["LIVE_Y"], _ = run_rb(legs3, base3, bounds3, cash_ret=y, start=j0)
    arms["LIVE_Y2"], _ = run_rb({"crypto": B["x1v_y"], "equity": B["eq"], "gold": B["gold"]}, base3, bounds3, cash_ret=y, start=j0)
    # S-942
    base4 = {**base3, "dur": 0.20}
    bounds4 = {**bounds3, "dur": (0.10, 0.30)}
    arms["DUR4"], logD = run_rb({**legs3, "dur": B["agg"]}, base4, bounds4, cash_ret=y, start=j0)
    explo = {}
    for s, ser_ in B["extra"].items():
        nav, _ = run_rb({**legs3, "dur": ser_}, base4, bounds4, cash_ret=y, start=j0)
        explo[f"4TH_{s}"] = nav
    # S-943
    names = ("crypto", "equity", "gold", "dur")
    legs4 = {**legs3, "dur": B["agg"]}
    rp_logs = {}
    for name, lev in (("RP10", 1.0), ("RP15", 1.5)):
        fn = rp_weights_fn(names, base3, bounds3, lev)
        tgt_sum = {}

        def wrapped(h, d, fn=fn, tgt_sum=tgt_sum):
            w = fn(h, d)
            tgt_sum[d] = sum(w.values())
            return w
        nav0, log = run_mix(legs4, wrapped, cash_ret=y, start=j0)
        # 利差:按目标权重的借款部分,日历日
        ts = pd.Series(tgt_sum).sort_index()
        cal = pd.date_range(j0, end, freq="D")
        borrow = ts.reindex(cal, method="ffill").fillna(1.0).sub(1.0).clip(lower=0)
        ov = -(borrow * SPREAD / 365)
        nav, log = run_mix(legs4, fn, cash_ret=y, overlay_ret=ov, start=j0)
        arms[name] = nav
        rp_logs[name] = {"mean_gross": round(float(np.mean([sum(v for k, v in r.items() if k != 'd') for r in log])), 3),
                         "max_gross": round(float(max(sum(v for k, v in r.items() if k != 'd') for r in log)), 3),
                         "mean_w": {k: round(float(np.mean([r[k] for r in log])), 3) for k in names}}
    state_at = states(B["core"], B["eq"])
    rep940 = report({k: arms[k] for k in ("LIVE", "T25_K", "HOLD", "G6040", "ACWI", "CORE")}, "HOLD", state_at, j0, SPLIT, end)
    rep940_g = report({k: arms[k] for k in ("LIVE", "G6040")}, "G6040", state_at, j0, SPLIT, end)
    rep941 = report({k: arms[k] for k in ("LIVE", "LIVE_Y", "LIVE_Y2")}, "LIVE", state_at, j0, SPLIT, end)
    rep942 = report({"LIVE_Y": arms["LIVE_Y"], "DUR4": arms["DUR4"], **explo}, "LIVE_Y", state_at, j0, SPLIT, end)
    rep943 = report({k: arms[k] for k in ("LIVE_Y", "RP10", "RP15")}, "LIVE_Y", state_at, j0, SPLIT, end)
    yseg = {tag: round(float(y[(y.index >= a) & (y.index <= b)].mean() * 365 * 100), 3)
            for tag, a, b in (("D", j0, SPLIT - pd.Timedelta(days=1)), ("H", SPLIT, end))}

    def below_acwi_mean(rep, arm):
        ex = [bl["ex"] for tag in ("D", "H") for bl in rep[arm][tag]["_blocks"] if bl["state"] and bl["state"].endswith("e↓")]
        return (round(float(np.mean(ex)), 5) if ex else None), len(ex)

    m4, n4 = below_acwi_mean(rep942, "DUR4")
    L, Dd = rep942["LIVE_Y"], rep942["DUR4"]
    j942 = {"n1": luw_le(Dd["H"]["luw"], L["H"]["luw"]), "n2": bool(Dd["H"]["ln"] >= L["H"]["ln"] - 0.02),
            "n3": bool(Dd["D"]["max_dd"] >= L["D"]["max_dd"]), "n4": (None if m4 is None else bool(m4 >= 0)), "n4_mean": m4, "n4_blocks": n4}
    j942["pass"] = tri_and([j942[k] for k in ("n1", "n2", "n3", "n4")])
    j943 = {}
    for name in ("RP10", "RP15"):
        R = rep943[name]
        st = {}
        for tag in ("D", "H"):
            for bl in R[tag]["_blocks"]:
                if bl["state"]:
                    st.setdefault(bl["state"], []).append(bl["ex"])
        ok_states = sum(1 for v in st.values() if np.mean(v) >= 0)
        jj = {"r1": luw_le(R["H"]["luw"], rep943["LIVE_Y"]["H"]["luw"]), "r2": bool(R["H"]["ln"] >= rep943["LIVE_Y"]["H"]["ln"]),
              "r3": bool(all(R[t]["max_dd"] >= rep943["LIVE_Y"][t]["max_dd"] - 0.03 for t in ("D", "H"))),
              "r4": bool(ok_states >= 3), "r4_states_ok": ok_states, "r4_by_state": {k: round(float(np.mean(v)), 5) for k, v in st.items()}}
        jj["pass"] = tri_and([jj[k] for k in ("r1", "r2", "r3", "r4")])
        j943[name] = jj

    def strip(rep):
        return {a: {t: {k: v for k, v in x.items() if k != "_blocks"} for t, x in r.items()} for a, r in rep.items()}
    return {"window": {"j0": str(j0.date()), "split": str(SPLIT.date()), "end": str(end.date())},
            "S940": strip(rep940), "S940_vs_G6040": strip(rep940_g), "S941": strip(rep941), "S941_y_pct": yseg,
            "S942": strip(rep942), "S942_judge": j942, "S943": strip(rep943), "S943_judge": j943, "S943_weights": rp_logs,
            "live_weights_mean": {k: round(float(np.mean([r[k] for r in logL])), 3) for k in ("crypto", "equity", "gold")},
            "dur4_weights_mean": {k: round(float(np.mean([r[k] for r in logD])), 3) for k in ("crypto", "equity", "gold", "dur")},
            "splice": B["splice"], "blocks_942": {a: {t: rep942[a][t].get("_blocks") for t in ("D", "H")} for a in rep942 if a != "LIVE_Y"}}


def selftest() -> None:
    # 覆盖用完要还原;核在三条腿时与生产一字不差
    legs0, b0 = FA.LEGS, dict(FA.BOUNDS)
    with legs_override(("a", "b"), {"a": (0, 1), "b": (0, 1)}):
        assert FA.LEGS == ("a", "b") and set(FA.BOUNDS) == {"a", "b"}
    assert FA.LEGS == legs0 and FA.BOUNDS == b0
    # 回本时间:右截断与同高点
    idx = pd.date_range("2020-01-01", periods=10, freq="D")
    a = pd.Series([1, 2, 1, 1, 2, 3, 2, 2, 2, 2], index=idx, dtype=float)
    la = luw(a)
    assert la["days"] == 4 and la["censored_from"] == "2020-01-06"
    b = pd.Series([1, 2, 1, 1, 2.5, 3, 2.9, 2.8, 2.7, 2.9], index=idx, dtype=float)
    assert luw_le(la, luw(b)) is None                                   # 同一个高点被截断 ⇒ 不可评
    c = pd.Series([1, 2, 1, 1, 1, 1, 1, 1.5, 2.1, 2.2], index=idx, dtype=float)
    assert luw(c) == {"days": 7, "censored_from": None}
    assert tri_and([True, None]) is None and tri_and([True, False, None]) is False and tri_and([True, True]) is True
    # 合成数据跑一遍全流程
    rng = np.random.default_rng(940)
    days = pd.date_range("2018-01-01", "2026-11-30", freq="D")
    bd = days[days.weekday < 5]

    def walk(ix, mu, sd):
        return np.exp(np.cumsum(mu + sd * rng.standard_normal(len(ix))))
    fmt = lambda ix, v: [[d.strftime("%y%m%d"), float(x)] for d, x in zip(ix, v)]
    j = {"pit24": fmt(days[days >= "2019-01-01"], walk(days[days >= "2019-01-01"], 0.001, 0.035)),
         "fund": fmt(days[days >= "2020-01-01"], np.full((days >= "2020-01-01").sum(), 0.0003)),
         "fed_funds": fmt(days, np.full(len(days), 2.0)),
         "eodhd:ACWI": fmt(bd, walk(bd, 0.0003, 0.01)), "eodhd:XAUUSD": fmt(bd, walk(bd, 0.0002, 0.008)),
         "eodhd:AGG": fmt(bd, walk(bd, 0.0001, 0.003)), "eodhd:XAGUSD": fmt(bd, walk(bd, 0.0001, 0.015))}
    out = run(j)
    assert set(out["S942_judge"]) >= {"n1", "n2", "n3", "n4", "pass"} and set(out["S943_judge"]) == {"RP10", "RP15"}
    assert out["S940"]["LIVE"]["ALL"]["ln"] is not None
    # 现金计息只会多不会少(y ≥ 0)
    assert out["S941"]["LIVE_Y"]["ALL"]["ln"] >= out["S941"]["LIVE"]["ALL"]["ln"] - 1e-9
    assert FA.LEGS == legs0 and FA.BOUNDS == b0
    print("SELFTEST OK", json.dumps({k: out["S940"][k]["ALL"]["ln"] for k in out["S940"]}))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    j = json.load(open(sys.argv[sys.argv.index("--from-json") + 1]))
    out = run(j)
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    for s in ("S940", "S941", "S942", "S943"):
        print(s, json.dumps({a: {t: {k: v for k, v in x.items() if k in ("ln", "ann", "max_dd", "luw")} for t, x in r.items()} for a, r in out[s].items()}, ensure_ascii=False))
    print("S942_judge", json.dumps(out["S942_judge"], ensure_ascii=False))
    print("S943_judge", json.dumps(out["S943_judge"], ensure_ascii=False))
    print("WROTE", OUT)
