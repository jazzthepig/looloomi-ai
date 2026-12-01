"""S-952:认真的归因 + 风格周期的辨别(Jazz 12-01「再做认真的归因 做好风格周期的辨别」)。描述,不判;研究用,不进任何账、不动钱。
口径见台账 S-952(先登记后计算)。

**归因**(逐日、算术,Brinson 式;区间里加总 = 近似,复利的总差另报):
  账户 A = 生产 RB_T25(RBv2 权重,加密腿 = X1V)或其变体(加密腿 = ① + D1 清单);基准 B = 固定 T25 持有 ①(30 / 30 / 20 / 现金 20)。
  g_A − g_B = Σ_i (h_A,i − h_B,i)·r_B,i  【配比效应:权重不同,同样的腿】
            + h_A,crypto·(r_A,crypto − r_B,crypto)  【加密腿择时效应:X1V / 清单 对 持有】
            − (调仓成本_A − 调仓成本_B)
  h = 当天开盘时的漂移后权重(与生产 `dynamic_mix_nav` 同一套记账,逐位校验);现金收益 0。

**风格周期**(全部按时点:每周日收盘读,作用于之后一周;切点事先写死,不按结果调):
  W 天气 = 生产 `flex_alloc.weather_of`(面板距 200 日线 × 30/180 波动比)→ up_cold / up_hot / down_cold / down_hot
  S 加密内部 = 大币(PIT 风格指数 majors,市值加权)与山寨(top_l1、second_l1_l2 的日收益均值)近 91 天收益之差 → 大币领先 / 山寨领先
  X 跨资产领先 = ① / ACWI / 黄金 近 91 天收益最高的那一个
  L 流动性 = 稳定币 30 日供应 > 0 → 流入 / 否则 流出

用法(仓库根目录):
    python3 docs/research/s952_attribution_style.py --selftest
    python3 docs/research/s952_attribution_style.py --from-json s952_data.json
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
from src.data.evaluation.house_rules import EXPOSURE, PORTFOLIO  # noqa: E402
from src.data.signals.tom import trade_path, trade_returns  # noqa: E402
from src.data.universe import cis_default as CD  # noqa: E402
from src.data.universe import flex_alloc as FA  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md;CI 查,含第 3 问 `rulings`)
HOUSE_RULES = {
    "layer": "组合层(生产 RB_T25)对固定 T25 持有 ① 的归因:配比效应 × 加密腿择时效应;按风格周期(天气 / 大币山寨 / 跨资产领先 / 流动性)切开",
    "ruler": "逐日算术归因,按状态与事件段加总;描述,不判",
    "uses": ["EXPOSURE", "PORTFOLIO"],
    "rulings": {"① 只做多现货": "没碰:各腿只在持有与现金之间",
                "条件 = 盯不是单": "X1V 是机械对照(S-949);清单是 ⓪ 的替身;这里只归因,不提规则",
                "空单是票、要 ⓪ 签名": "没碰:不做空",
                "不提前止盈": "没碰"},
    "varies": {"基准": "S-952:固定 T25 持有 ①(配比与择时都拿掉的那一个)",
               "风格周期": "S-952:W 天气(生产 weather_of)/ S 大币 vs 山寨 91 天 / X 跨资产 91 天领先 / L 稳定币 30 日,周日读、作用一周",
               "加密腿": "S-950:X1V / ① + D1 清单",
               "事件段": "S-951:与 S-951 同 12 个切点",
               "① 的序列": "S-940:① 用 cap_pit24"},
}
assert EXPOSURE["production"][0] == 0.0 and PORTFOLIO["leverage_max"] >= 1

OUT = "docs/research/s952_results.json"
J0, END = pd.Timestamp("2019-07-22"), pd.Timestamp("2026-11-27")
REB, COST = 21, 20 / 1e4
LOOK = 91
BASE = dict(FA.BASE_T25)


def D(s: str) -> pd.Timestamp:
    return pd.Timestamp(dt.datetime.strptime(s, "%y%m%d"))


def ser(rows) -> pd.Series:
    return pd.Series({D(a): float(v) for a, v in rows}).sort_index()


# ── 记账(与生产 dynamic_mix_nav 同式,另吐出每天开盘的权重与调仓成本)────────────────

def mix_with_weights(legs: dict, weights_fn, start) -> tuple[pd.Series, pd.DataFrame, pd.Series, pd.DataFrame]:
    df = pd.concat(legs, axis=1).dropna().sort_index()
    rets = df.pct_change()
    idx = [d for d in df.index if d >= start]
    first = idx[0]
    names = list(FA.LEGS)
    tgt = pd.Series(weights_fn(rets.loc[:first].iloc[1:], first), dtype=float).reindex(names).fillna(0.0)
    hold = tgt.copy()
    nav, out, H, C = 1.0, {first: 1.0}, {}, {}
    for i, d in enumerate(idx[1:], start=1):
        row = rets.loc[d, names]
        H[d] = hold.copy()
        g = float((hold * row).sum())
        nav *= 1 + g
        hold = hold * (1 + row) / (1 + g)
        c = 0.0
        if i % REB == 0:
            new = pd.Series(weights_fn(rets.loc[:d].iloc[1:], d), dtype=float).reindex(names).fillna(0.0)
            c = float((hold - new).abs().sum()) * COST
            nav *= 1 - c
            hold = new.copy()
        C[d] = c
        out[d] = nav
    return pd.Series(out), pd.DataFrame(H).T, pd.Series(C), rets.loc[idx[1:], names]


def attribution(A: tuple, B: tuple) -> pd.DataFrame:
    """A、B = mix_with_weights 的输出。逐日:配比效应(按腿)、加密腿择时效应、成本差、账户与基准日收益。"""
    _, hA, cA, rA = A
    _, hB, cB, rB = B
    days = hA.index.intersection(hB.index)
    hA, hB, rA, rB, cA, cB = hA.loc[days], hB.loc[days], rA.loc[days], rB.loc[days], cA.loc[days], cB.loc[days]
    out = pd.DataFrame(index=days)
    for k in FA.LEGS:
        out[f"alloc_{k}"] = (hA[k] - hB[k]) * rB[k]
    out["timing_crypto"] = hA["crypto"] * (rA["crypto"] - rB["crypto"])
    out["cost"] = -(cA - cB)
    out["gA"] = (hA * rA).sum(axis=1) - cA
    out["gB"] = (hB * rB).sum(axis=1) - cB
    return out


# ── 风格周期 ──────────────────────────────────────────────────────────────

def weekly_state(daily: pd.Series, index) -> pd.Series:
    """周日收盘的读数作用于之后一周(下周一起),按日展开到 index。"""
    s = daily.dropna()
    suns = s[s.index.weekday == 6]
    out = pd.Series(index=index, dtype=object)
    vals = suns.reindex(pd.DatetimeIndex(sorted(set(index) | set(suns.index)))).ffill()
    for d in index:
        prev = vals[vals.index < d]
        prev = prev[prev.index.weekday == 6]
        out[d] = prev.iloc[-1] if len(prev) else None
    return out


def ret_over(level: pd.Series, n: int = LOOK) -> pd.Series:
    cal = level.resample("D").last().ffill()
    return cal / cal.shift(n) - 1


def states(j: dict, days, core, eq, gold) -> pd.DataFrame:
    dist = ser(j["state:dist_200"]).resample("D").last().ffill()
    vr = ser(j["state:vratio_30_180"]).resample("D").last().ffill()
    w = pd.Series({d: FA.weather_of(dist.get(d), vr.get(d)) for d in dist.index})
    maj = ser(j["style:majors"])
    alt_r = pd.concat([ser(j["style:top_l1"]).pct_change(), ser(j["style:second_l1_l2"]).pct_change()], axis=1).mean(axis=1)
    alt = (1 + alt_r.fillna(0)).cumprod()
    s_ = (ret_over(maj) - ret_over(alt)).dropna().map(lambda x: "大币领先" if x > 0 else "山寨领先")
    rx = pd.concat({"加密": ret_over(core), "股票": ret_over(eq), "黄金": ret_over(gold)}, axis=1).dropna()
    x_ = rx.idxmax(axis=1)
    st = ser(j["state:stable_supply_30d"]).resample("D").last().ffill()
    l_ = st.map(lambda v: "流入" if v > 0 else "流出")
    return pd.DataFrame({"W": weekly_state(w, days), "S": weekly_state(s_, days), "X": weekly_state(x_, days), "L": weekly_state(l_, days)}, index=days)


def summarize(att: pd.DataFrame, labels: pd.Series) -> dict:
    out = {}
    for lab, g in att.groupby(labels):
        if lab is None or (isinstance(lab, float) and np.isnan(lab)):
            continue
        n = len(g)
        out[str(lab)] = {"days": n,
                         "acct_ann": round(float(g["gA"].mean() * 252), 4), "bench_ann": round(float(g["gB"].mean() * 252), 4),
                         "alloc_ann": round(float(g[[f"alloc_{k}" for k in FA.LEGS]].sum(axis=1).mean() * 252), 4),
                         "alloc_by_leg_ann": {k: round(float(g[f"alloc_{k}"].mean() * 252), 4) for k in FA.LEGS},
                         "timing_ann": round(float(g["timing_crypto"].mean() * 252), 4),
                         "cost_ann": round(float(g["cost"].mean() * 252), 4)}
    return out


def runs(labels: pd.Series, min_weeks: int = 0) -> list:
    r, cur, a = [], None, None
    for d, v in labels.items():
        if v != cur:
            if cur is not None:
                r.append([str(a.date()), str(d.date()), cur])
            cur, a = v, d
    if cur is not None:
        r.append([str(a.date()), "至今", cur])
    return r


def run(j: dict) -> dict:
    core = ser(j["pit24"])
    core = core[core.index >= pd.Timestamp("2019-01-01")]
    fund = ser(j["fund"]) * 365
    eq, gold = ser(j["eodhd:ACWI"]), ser(j["eodhd:XAUUSD"])
    stable = {k.date(): v for k, v in ser(j["state:stable_supply_30d"]).items()}
    taker = {k.date(): v for k, v in ser(j["state:taker_buy_share_30d"]).items()}
    g = trade_path(core, "rally", 0.0, "l20", True)
    x1v = pd.concat([pd.Series([1.0], index=[core.index[0]]), (1 + trade_returns(core, g, fund)).cumprod()])
    cal = core.resample("D").last().ffill()
    chk = CD.leg_nav(cal, CD.chk_position(cal.index, CD.chk_weekly(cal, stable, taker)))
    common = pd.concat({"c": core, "e": eq, "g": gold}, axis=1).dropna().index
    j0 = common[common >= J0][0]
    rbw = lambda h, d: FA.rb_weights(h, dict(BASE))  # noqa: E731
    fix = lambda h, d: dict(BASE)                     # noqa: E731
    A_x1v = mix_with_weights({"crypto": x1v, "equity": eq, "gold": gold}, rbw, j0)
    A_chk = mix_with_weights({"crypto": chk, "equity": eq, "gold": gold}, rbw, j0)
    A_rbh = mix_with_weights({"crypto": core, "equity": eq, "gold": gold}, rbw, j0)
    B = mix_with_weights({"crypto": core, "equity": eq, "gold": gold}, fix, j0)
    for acc, legs, fn in ((A_x1v, {"crypto": x1v, "equity": eq, "gold": gold}, rbw), (B, {"crypto": core, "equity": eq, "gold": gold}, fix)):
        ref, _ = FA.dynamic_mix_nav(legs, fn, reb=REB, cost=COST, start=j0)
        assert np.allclose(acc[0].to_numpy(), ref.to_numpy(), atol=1e-10), "记账与生产内核不一致"
    END_ = min(END, A_x1v[0].index[-1])
    att = {k: attribution(a, B) for k, a in (("RB_X1V", A_x1v), ("RB_CHK", A_chk), ("RB_HOLD", A_rbh))}
    att = {k: v[v.index <= END_] for k, v in att.items()}
    days = att["RB_X1V"].index
    st = states(j, days, core, eq, gold)
    st["WX"] = st["W"].astype(str) + " · " + st["X"].astype(str)
    out = {"window": [str(j0.date()), str(END_.date())]}
    tot = {}
    for k, a in att.items():
        tot[k] = {"acct_total": round(float((1 + a["gA"]).prod() - 1), 4), "bench_total": round(float((1 + a["gB"]).prod() - 1), 4),
                  "sum_alloc": round(float(a[[f"alloc_{x}" for x in FA.LEGS]].sum().sum()), 4),
                  "sum_alloc_by_leg": {x: round(float(a[f"alloc_{x}"].sum()), 4) for x in FA.LEGS},
                  "sum_timing": round(float(a["timing_crypto"].sum()), 4), "sum_cost": round(float(a["cost"].sum()), 4),
                  "sum_excess_arith": round(float((a["gA"] - a["gB"]).sum()), 4)}
    out["totals"] = tot
    out["by_state"] = {dim: {k: summarize(a, st[dim]) for k, a in att.items()} for dim in ("W", "S", "X", "L", "WX")}
    out["state_share"] = {dim: {str(k): round(float(v), 3) for k, v in st[dim].value_counts(normalize=True).items()} for dim in ("W", "S", "X", "L")}
    out["timeline"] = {dim: runs(st[dim]) for dim in ("W", "S", "X", "L")}
    out["today"] = {dim: (None if st[dim].iloc[-1] is None else str(st[dim].iloc[-1])) for dim in ("W", "S", "X", "L")}
    # 与 S-951 同一组事件段
    sys.path.insert(0, HERE)
    import s951_event_segments as E
    seg = []
    for a, b, name in E.segments(E.CUTS, j0, END_):
        m = (days > a) & (days <= b)
        row = {"from": str(a.date()), "to": str(b.date()), "opens_with": name,
               "dominant_W": st.loc[m, "W"].mode().iloc[0] if m.any() and st.loc[m, "W"].notna().any() else None,
               "dominant_X": st.loc[m, "X"].mode().iloc[0] if m.any() and st.loc[m, "X"].notna().any() else None}
        for k, a_ in att.items():
            x = a_.loc[m]
            row[k] = {"alloc": round(float(x[[f"alloc_{y}" for y in FA.LEGS]].sum().sum()), 4),
                      "timing": round(float(x["timing_crypto"].sum()), 4), "excess": round(float((x["gA"] - x["gB"]).sum()), 4)}
        seg.append(row)
    out["segments"] = seg
    return out


def selftest() -> None:
    rng = np.random.default_rng(952)
    cal = pd.date_range("2015-01-01", "2026-11-30", freq="D")
    bd = cal[cal.weekday < 5]

    def walk(ix, mu, sd):
        return [[d.strftime("%y%m%d"), float(v)] for d, v in zip(ix, 100 * np.exp(np.cumsum(mu + sd * rng.standard_normal(len(ix)))))]
    c19 = cal[cal >= pd.Timestamp("2019-01-01")]
    j = {"pit24": [r for r in walk(cal, 0.0008, 0.035) if r[0] >= "190101"], "fund": [[d.strftime("%y%m%d"), 0.0003] for d in cal if d >= pd.Timestamp("2020-01-01")],
         "eodhd:ACWI": walk(bd, 0.0003, 0.01), "eodhd:XAUUSD": walk(bd, 0.0002, 0.009),
         "state:dist_200": [[d.strftime("%y%m%d"), float(np.sin(i / 120))] for i, d in enumerate(c19)],
         "state:vratio_30_180": [[d.strftime("%y%m%d"), 1 + 0.3 * float(np.cos(i / 60))] for i, d in enumerate(c19)],
         "state:stable_supply_30d": [[d.strftime("%y%m%d"), float(np.sin(i / 90))] for i, d in enumerate(c19)],
         "state:taker_buy_share_30d": [[d.strftime("%y%m%d"), 0.5] for d in c19],
         "style:majors": walk(cal[cal >= pd.Timestamp("2020-01-01")], 0.0005, 0.03),
         "style:top_l1": walk(cal[cal >= pd.Timestamp("2020-01-01")], 0.0005, 0.04),
         "style:second_l1_l2": walk(cal[cal >= pd.Timestamp("2020-01-01")], 0.0005, 0.05)}
    out = run(j)
    t = out["totals"]["RB_X1V"]
    # 归因闭合:配比 + 择时 + 成本 = 算术超额(逐日恒等式加总)
    assert abs(t["sum_alloc"] + t["sum_timing"] + t["sum_cost"] - t["sum_excess_arith"]) < 1e-9
    # 基准对自己:RB_HOLD 的择时效应恒为 0(加密腿同一条)
    assert abs(out["totals"]["RB_HOLD"]["sum_timing"]) < 1e-12
    assert set(out["by_state"]["W"]["RB_X1V"]) <= set(FA.WEATHERS)
    print("SELFTEST OK", json.dumps(out["today"], ensure_ascii=False))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    out = run(json.load(open(sys.argv[sys.argv.index("--from-json") + 1])))
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print("TOTALS", json.dumps(out["totals"], ensure_ascii=False))
    print("TODAY", json.dumps(out["today"], ensure_ascii=False))
    print("WROTE", OUT)
