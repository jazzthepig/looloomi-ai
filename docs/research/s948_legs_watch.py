"""S-948:多资产「乘浪」按我们自己的标准重做(S-947 是机械单信号版,Jazz 11-30「也是傻瓜交易吧」)。研究用,不进任何账、不动钱。
口径与判据见台账 S-948(先登记后计算);先例是 S-928(⓪ 周线 × 边际流动性确认才防守)。

- **价格破位只开盯**(X1V 的触发:收盘破前 20 日低;或流动性刚转成在抽)—— 只记,不动仓位。
- **确认 = ⓪ 的替身**(周收盘判,下一个交易日起生效):周线结构坏(周收盘 < 10 周均线 且 < 4 周前收盘,S-844)
  **且** 这条腿的边际流动性在抽(股:美联储净流动性 13 周变化 ≤ 0;金:10 年期实际利率高于 13 周前)⇒ 这条腿换成现金。
- **回来**(周收盘判):结构不再坏 **且**(流动性不再抽 **或** 收盘站回 200 日线)。
- 账户 = 生产 RB_T25(加密 X1V 腿照旧,股 / 金腿换成上面这条);对照 LIVE(持有)与 S-947 的机械版。
宏观序列用 `macro_daily` 的可得日(没有前视);库里从 2018 起 ⇒ 2015 – 2019 的窗口外段不可评。

用法(仓库根目录):
    python3 docs/research/s948_legs_watch.py --selftest
    python3 docs/research/s948_legs_watch.py --from-json s948_data.json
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
from src.data.universe import flex_alloc as FA  # noqa: E402
import s940_multi_asset as B  # noqa: E402
import s947_legs_ride as M  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md;CI 查,含第 3 问 `rulings`)
HOUSE_RULES = {
    "layer": "⓪ 的替身 × ③ 敞口,用在多资产账户的股 / 金腿上(加密腿照旧 X1V);只多不空,腿只在持有与现金之间",
    "ruler": "账户口径(S-940 同尺,回本时间按 S-940 的 luw_le:同一高点截断 ⇒ 不可评)+ 腿上的崩塌削掉几成 / 上涨拿到几成(S-928 同表)+ 防守序列按周循环平移的零分布",
    "uses": ["EXPOSURE", "PORTFOLIO"],
    "rulings": {"① 只做多现货": "没碰:股 / 金腿只在持有与现金之间,不做空、不加杠杆",
                "条件 = 盯不是单": "碰到 ⇒ 改了设计:价格破位只开盯;动仓位只在周线结构 × 边际流动性两样齐的周收盘确认之后;"
                                  "这份确认是 ⓪ 的替身,量的是『照清单做』的基率,前向时由 Jazz 签",
                "空单是票、要 ⓪ 签名": "没碰:不做空",
                "不提前止盈": "没碰:持有腿没有目标价;防守是整腿离场,不是止盈"},
    "varies": {"股 / 金腿的敞口": "S-948:周线结构 × 边际流动性两样齐才换成现金,结构修好且(流动性不再抽 或 站回 200 日线)才回;价格破位只开盯",
               "股腿的边际流动性": "S-948:美联储净流动性(WALCL − TGA − RRP)13 周变化 ≤ 0",
               "金腿的边际流动性": "S-948:10 年期实际利率高于 13 周前",
               "D2(只报)": "S-948:两条腿都再加「美元广义指数高于 13 周前」",
               "周线结构": "S-844:周收盘 < 10 周均线 且 < 4 周前收盘",
               "换档成本": "S-948:腿上每次进出 10bp",
               "窗口外段": "S-948:宏观序列库里从 2018 起 ⇒ 2015 – 2019 不可评",
               "① 的序列": "S-940:LIVE = 生产规则,但 ① 用 cap_pit24(生产前向读 core_u_replay,不是同一条)",
               "段边界与块": "S-940:D 段末 → H 段首那一笔不进任一段;块收益 = 块内首观测 → 末观测"},
}
assert EXPOSURE["production"][0] == 0.0 and PORTFOLIO["leverage_max"] >= 1.0

OUT = "docs/research/s948_results.json"
WK_MA, WK_BACK, LIQ_D, MA_D, LOW_D = 10, 4, 91, 200, 20
SWITCH = 0.001
ZIG, RALLY_MIN = 0.15, 0.30
WATCH_TTL_D = 91
N_SHIFT, SEED = 300, 948
TOL_LN = 0.02


# ── 纯函数 ──────────────────────────────────────────────────────────────────

def asof(s: pd.Series, d) -> float:
    x = s[s.index <= d]
    return float(x.iloc[-1]) if len(x) else float("nan")


def rising(s: pd.Series, d) -> bool | None:
    """可得日口径:d 当天已知的最新值 > 91 天前已知的最新值?两头有一头没有 ⇒ None。"""
    a, b = asof(s, d), asof(s, d - pd.Timedelta(days=LIQ_D))
    if np.isnan(a) or np.isnan(b):
        return None
    return bool(a > b)


def drain_equity(nl: pd.Series, usd: pd.Series | None):
    def f(d):
        r = rising(nl, d)
        x = None if r is None else (not r)                       # 净流动性 13 周没增 = 在抽
        if usd is not None and x:
            u = rising(usd, d)
            x = None if u is None else bool(u)
        return x
    return f


def drain_gold(ry: pd.Series, usd: pd.Series | None):
    def f(d):
        x = rising(ry, d)                                        # 实际利率在升 = 在抽
        if usd is not None and x:
            u = rising(usd, d)
            x = None if u is None else bool(u)
        return x
    return f


def week_ends(c: pd.Series) -> pd.Series:
    return c.groupby(c.index.to_period("W-FRI")).tail(1)


def defense(c: pd.Series, drain) -> tuple[pd.Series, list[dict]]:
    """周收盘判;返回 (每个周末的状态 1 = 持有 / 0 = 防守, 换档记录)。流动性读不到 ⇒ 不能确认(留在持有)。"""
    c = c.dropna()
    wk = week_ends(c)
    ma10, back4 = wk.rolling(WK_MA).mean(), wk.shift(WK_BACK)
    ma200 = c.rolling(MA_D).mean()
    st, out, ev = 1, {}, []
    for d in wk.index:
        if pd.isna(ma10[d]) or pd.isna(back4[d]) or pd.isna(ma200[d]):
            out[d] = st
            continue
        broken = bool(wk[d] < ma10[d] and wk[d] < back4[d])
        dr = drain(d)
        if st == 1 and broken and dr is True:
            st = 0
            ev.append({"d": str(d.date()), "to": "防守"})
        elif st == 0 and not broken and (dr is False or c[d] > ma200[d]):
            st = 1
            ev.append({"d": str(d.date()), "to": "持有"})
        out[d] = st
    return pd.Series(out), ev


def daily_pos(c: pd.Series, weekly: pd.Series) -> pd.Series:
    """周末收盘定的状态,从下一个交易日的收益起生效。"""
    s = pd.Series(np.nan, index=c.index)
    s.loc[weekly.index] = weekly.values
    return s.ffill().shift(1).fillna(1.0)


def leg_nav(c: pd.Series, pos: pd.Series) -> pd.Series:
    r = c.pct_change().fillna(0.0)
    p = pos.reindex(c.index).fillna(1.0)
    cost = p.diff().abs().fillna(0.0) * SWITCH
    nav = (1 + p * r - cost).cumprod()
    return nav / nav.iloc[0]


def zigzag(c: pd.Series, th: float = ZIG) -> list[dict]:
    """收盘价摆动:从极值反向走 ≥ th 才算一段。返回 [{a, b, kind, move}]。"""
    c = c.dropna()
    v, ix = c.to_numpy(), c.index
    out, i0, ext, k, up = [], 0, v[0], 0, None
    for i in range(1, len(v)):
        if up is None:
            if v[i] / v[i0] - 1 >= th:
                up, ext, k = True, v[i], i
            elif v[i] / v[i0] - 1 <= -th:
                up, ext, k = False, v[i], i
            continue
        if up:
            if v[i] > ext:
                ext, k = v[i], i
            elif v[i] / ext - 1 <= -th:
                out.append({"a": ix[i0], "b": ix[k], "kind": "up", "move": float(ext / v[i0] - 1)})
                i0, up, ext, k = k, False, v[i], i
        else:
            if v[i] < ext:
                ext, k = v[i], i
            elif v[i] / ext - 1 >= th:
                out.append({"a": ix[i0], "b": ix[k], "kind": "down", "move": float(ext / v[i0] - 1)})
                i0, up, ext, k = k, True, v[i], i
    return out


def swing_table(hold: pd.Series, arm: pd.Series) -> dict:
    """hold 上的摆动 ⇒ 崩塌(down)削掉几成、上涨(up ≥ 30%)拿到几成。"""
    rows = {"crash": [], "rally": []}
    for s in zigzag(hold):
        ra = float(arm.loc[s["b"]] / arm.loc[s["a"]] - 1)
        if s["kind"] == "down":
            rows["crash"].append({"from": str(s["a"].date()), "to": str(s["b"].date()), "hold": round(s["move"], 4),
                                  "arm": round(ra, 4), "cut": round(1 - ra / s["move"], 3)})
        elif s["move"] >= RALLY_MIN:
            rows["rally"].append({"from": str(s["a"].date()), "to": str(s["b"].date()), "hold": round(s["move"], 4),
                                  "arm": round(ra, 4), "capture": round(ra / s["move"], 3)})
    return rows


def watches(c: pd.Series, drain, ev: list[dict], start) -> dict:
    """盯:收盘破前 20 日低,或流动性刚转成在抽(按周末读)。盯开着时新的触发不另开;91 天内确认 = 走到确认,否则过期。"""
    c = c.dropna()
    low20 = c.shift(1).rolling(LOW_D).min()
    entries = [pd.Timestamp(e["d"]) for e in ev if e["to"] == "防守"]
    wk = set(week_ends(c).index)
    prev_dr, open_at, rows = None, None, []
    for d in c.index[c.index >= start]:
        trig = bool(c[d] < low20[d]) if not pd.isna(low20[d]) else False
        if d in wk:
            dr = drain(d)
            trig = trig or (dr is True and prev_dr is False)
            prev_dr = dr
        if open_at is not None and (d - open_at).days > WATCH_TTL_D:
            rows.append({"open": open_at, "confirmed": None})
            open_at = None
        if open_at is None and trig:
            open_at = d
        if open_at is not None:
            hit = [e for e in entries if open_at <= e <= d]
            if hit:
                rows.append({"open": open_at, "confirmed": hit[0]})
                open_at = None
    conf = [r for r in rows if r["confirmed"] is not None]
    lead = [(r["confirmed"] - r["open"]).days for r in conf]
    return {"n_watch": len(rows), "n_confirmed": len(conf), "n_expired": len(rows) - len(conf),
            "lead_days_median": float(np.median(lead)) if lead else None}


def shifted(weekly: pd.Series, start, k: int) -> pd.Series:
    """防守序列在窗口内按周循环平移 k 周(零分布)。"""
    w = weekly[weekly.index >= start]
    out = weekly.copy()
    out.loc[w.index] = np.roll(w.to_numpy(), k)
    return out


# ── 主流程 ──────────────────────────────────────────────────────────────────

def build(j: dict) -> dict:
    core = B.ser(j["pit24"])
    core = core[core.index >= B.CORE_FROM]
    fund = B.ser(j["fund"]) * 365
    eq = B.ser(j["eodhd:ACWI"])
    gold = B.ser(j["eodhd:XAUUSD"])
    nl, ry, usd = (B.ser(j[f"macro:{k}"]) for k in ("fed_net_liquidity", "ust_10y_real", "usd_broad"))
    x1v, _ = B.x1v_leg(core, fund)
    return {"core": core, "x1v": x1v, "eq": eq, "gold": gold, "nl": nl, "ry": ry, "usd": usd, "fund": fund}


def run(j: dict, n_shift: int = N_SHIFT) -> dict:
    X = build(j)
    eq, gold = X["eq"], X["gold"]
    dre, drg = drain_equity(X["nl"], None), drain_gold(X["ry"], None)
    dre2, drg2 = drain_equity(X["nl"], X["usd"]), drain_gold(X["ry"], X["usd"])
    w_eq, ev_eq = defense(eq, dre)
    w_g, ev_g = defense(gold, drg)
    w_eq2, _ = defense(eq, dre2)
    w_g2, _ = defense(gold, drg2)
    eq_s, gold_s = leg_nav(eq, daily_pos(eq, w_eq)), leg_nav(gold, daily_pos(gold, w_g))
    eq_s2, gold_s2 = leg_nav(eq, daily_pos(eq, w_eq2)), leg_nav(gold, daily_pos(gold, w_g2))
    eq_m, _ = M.trend_leg(eq, True)
    gold_m, _ = M.trend_leg(gold, True)
    held = {"crypto": X["x1v"], "equity": eq, "gold": gold}
    common = pd.concat(held, axis=1).dropna().index
    j0 = common[common >= B.J0_FROM][0]
    end = common[common <= B.END][-1]
    base3, bounds3 = dict(FA.BASE_T25), dict(FA.BOUNDS)

    def acct(e, g):
        nav, _ = B.run_rb({"crypto": X["x1v"], "equity": e, "gold": g}, base3, bounds3, start=j0)
        return nav[nav.index <= end]
    arms = {"LIVE": acct(eq, gold), "STD": acct(eq_s, gold_s), "STD_D2": acct(eq_s2, gold_s2), "MECH_S947": acct(eq_m, gold_m)}
    state_at = B.states(X["core"], eq)
    rep = B.report(arms, "LIVE", state_at, j0, B.SPLIT, end)
    seg = lambda s: s[(s.index >= j0) & (s.index <= end)]  # noqa: E731
    legs = {"equity": swing_table(seg(eq), seg(eq_s)), "gold": swing_table(seg(gold), seg(gold_s))}
    legs_mech = {"equity": swing_table(seg(eq), seg(eq_m)), "gold": swing_table(seg(gold), seg(gold_m))}
    # 零分布:两条腿的防守序列各自按周循环平移
    rng = np.random.default_rng(SEED)
    n_e, n_g = int((w_eq.index >= j0).sum()), int((w_g.index >= j0).sum())
    luw_null = []
    for _ in range(n_shift):
        ke, kg = int(rng.integers(1, n_e)), int(rng.integers(1, n_g))
        e = leg_nav(eq, daily_pos(eq, shifted(w_eq, j0, ke)))
        g = leg_nav(gold, daily_pos(gold, shifted(w_g, j0, kg)))
        luw_null.append(B.luw(acct(e, g))["days"])
    act = rep["STD"]["ALL"]["luw"]["days"]
    q = float(np.mean([x < act for x in luw_null]))
    caps = [r["capture"] for leg in legs.values() for r in leg["rally"]]
    cuts = [r["cut"] for leg in legs.values() for r in leg["crash"]]
    S, L = rep["STD"], rep["LIVE"]
    jd = {"s1": B.luw_le(S["H"]["luw"], L["H"]["luw"]),
          "s2": bool(S["H"]["ln"] >= L["H"]["ln"] - TOL_LN),
          "s3": None if not caps else bool(np.median(caps) >= 0.9), "s3_median_capture": float(np.median(caps)) if caps else None,
          "s4": None if not cuts else bool(np.median(cuts) >= 0.3), "s4_median_cut": float(np.median(cuts)) if cuts else None,
          "s5": bool(q <= 0.10), "s5_q": round(q, 3), "s5_luw_all": act,
          # T-447 的读法(只报):两边从同一高点截断 ⇒ 天数相等 ⇒ 判 ✗(不是不可评)
          "s1_t447": False if (S["H"]["luw"]["censored_from"] and S["H"]["luw"]["censored_from"] == L["H"]["luw"]["censored_from"]) else B.luw_le(S["H"]["luw"], L["H"]["luw"])}
    jd["pass"] = B.tri_and([jd[k] for k in ("s1", "s2", "s3", "s4", "s5")])
    def_share = {k: round(float((daily_pos(c, w)[(c.index >= j0) & (c.index <= end)] == 0).mean()), 3)
                 for k, c, w in (("equity", eq, w_eq), ("gold", gold, w_g))}
    return {"window": {"j0": str(j0.date()), "split": str(B.SPLIT.date()), "end": str(end.date())},
            "judge": jd, "U1": M.strip(rep), "legs_STD": legs, "legs_MECH_S947": legs_mech,
            "defense_events": {"equity": [e for e in ev_eq if e["d"] >= "2019-01-01"], "gold": [e for e in ev_g if e["d"] >= "2019-01-01"]},
            "defense_share": def_share,
            "watch": {"equity": watches(eq, dre, ev_eq, j0), "gold": watches(gold, drg, ev_g, j0)},
            "null_luw_all": {"n": n_shift, "q_shorter_than_actual": round(q, 3), "median": float(np.median(luw_null))},
            "today": {"equity": "防守" if w_eq.iloc[-1] == 0 else "持有", "gold": "防守" if w_g.iloc[-1] == 0 else "持有"}}


def selftest() -> None:
    rng = np.random.default_rng(948)
    cal = pd.date_range("2015-01-01", "2026-11-30", freq="D")
    bd = cal[cal.weekday < 5]

    def walk(ix, mu, sd):
        return [[d.strftime("%y%m%d"), float(v)] for d, v in zip(ix, 100 * np.exp(np.cumsum(mu + sd * rng.standard_normal(len(ix)))))]
    j = {"pit24": [r for r in walk(cal, 0.0008, 0.035) if r[0] >= "190101"], "fund": [[d.strftime("%y%m%d"), 0.0003] for d in cal if d >= pd.Timestamp("2020-01-01")],
         "eodhd:ACWI": walk(bd, 0.0003, 0.012), "eodhd:XAUUSD": walk(bd, 0.0002, 0.01),
         "macro:fed_net_liquidity": [r for r in walk(bd, 0.0, 0.01) if r[0] >= "180101"],
         "macro:ust_10y_real": [r for r in walk(bd, 0.0, 0.02) if r[0] >= "180101"],
         "macro:usd_broad": [r for r in walk(bd, 0.0, 0.004) if r[0] >= "180101"]}
    X = build(j)
    # 守卫一:流动性读不到 ⇒ 永远不能确认(留在持有)
    w0, ev0 = defense(X["eq"], lambda d: None)
    assert (w0 == 1).all() and not ev0
    # 守卫二:确认之后下一个交易日才生效;防守那段腿是平的
    w, ev = defense(X["eq"], drain_equity(X["nl"], None))
    assert ev, "合成数据上应该至少确认过一次(守卫会咬人)"
    d0 = pd.Timestamp(ev[0]["d"])
    pos = daily_pos(X["eq"], w)
    assert pos.loc[d0] == 1.0 and pos[pos.index > d0].iloc[0] == 0.0
    nav = leg_nav(X["eq"], pos)
    off = pos[pos == 0].index
    assert len(off) > 5 and np.allclose(nav.loc[off[1:5]].to_numpy(), nav.loc[off[1]])
    # 守卫三:摆动表 —— 持有对自己:削掉 0、拿到 1
    t = swing_table(X["eq"], X["eq"])
    assert all(abs(r["cut"]) < 1e-9 for r in t["crash"]) and all(abs(r["capture"] - 1) < 1e-9 for r in t["rally"])
    out = run(j, n_shift=5)
    assert set(out["judge"]) >= {"s1", "s2", "s3", "s4", "s5", "pass"}
    print("SELFTEST OK", json.dumps({k: out["judge"][k] for k in ("s1", "s2", "s3", "s4", "s5", "pass")}, ensure_ascii=False))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    out = run(json.load(open(sys.argv[sys.argv.index("--from-json") + 1])))
    print("JUDGE", json.dumps(out["judge"], ensure_ascii=False))
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print("WROTE", OUT)
