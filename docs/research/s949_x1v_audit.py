"""S-949:审生产 ③ 的 X1V(Jazz 11-30「先重做然后审」)—— 同一个 ① 面板、同一个账户,机械的 X1V 对按我们标准写的清单版(S-928 的 D1 原样)。
研究用,不进任何账、不动钱。口径与判据见台账 S-949(先登记后计算)。

- X1V = 生产 `tom.trade_path(core, 'rally', 0, 'l20', vol=True)` + `trade_returns`(BTC 资金费 × 365):价格一到就动。
- CHK = S-928 的 D1(`s928_bear_playbook.weekly_states` 原样,换成用在 ① 的净值上):收盘破位只开盯;周日收盘
  周线结构坏(< 10 周均线 且 < 4 周前)**且** 稳定币 30 日供应 ≤ 0 ⇒ 下周一起 ① 换成现金;结构修好且(稳定币转正 或 主动买盘 ≥ 0.5)才回。
- HOLD = 持有 ①。账户 = 生产 RB_T25(股 ACWI / 金 XAUUSD 持有 —— S-948:两条腿持有最好),只换加密腿。

用法(仓库根目录):
    python3 docs/research/s949_x1v_audit.py --selftest
    python3 docs/research/s949_x1v_audit.py --from-json s949_data.json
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
from src.data.evaluation.house_rules import EXPOSURE, PORTFOLIO  # noqa: E402
from src.data.universe import flex_alloc as FA  # noqa: E402
import s928_bear_playbook as P  # noqa: E402
import s940_multi_asset as B  # noqa: E402
import s947_legs_ride as M  # noqa: E402
import s948_legs_watch as W  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md;CI 查,含第 3 问 `rulings`)
HOUSE_RULES = {
    "layer": "③ 敞口(① 的多头书:持有 / 现金)—— 审生产的 X1V 对标准版清单(⓪ 的替身);只多不空",
    "ruler": "账户口径(S-940 同尺,回本时间按 S-940 的 luw_le;T-447 读法另报)+ ① 上的崩塌削掉几成 / 上涨拿到几成 + 清单防守序列平移零分布",
    "uses": ["EXPOSURE", "PORTFOLIO"],
    "rulings": {"① 只做多现货": "没碰:① 只在持有与现金之间(X1V 照生产,>1 的部分付资金费)",
                "条件 = 盯不是单": "碰到 —— 这正是被审的那一条:X1V 是价格一到就动;CHK 把价格破位降为盯、只在周日两样齐的确认后动(⓪ 的替身)",
                "空单是票、要 ⓪ 签名": "没碰:不做空(S-928 的票不在这次审的范围)",
                "不提前止盈": "① 多头书本身没有目标价;但被审的 X1V 线下反弹半仓带 +15% 止盈(tom.py RALLY_TP)—— 按台账 S-949「一、对标准」记为相抵、不判(那条写给空头票与 R-v2)",
                # T-489(lane-c T-458 复核 A2):11-13 那一问不只 CI 查的四条;另三条在台账正文答了,这里补成机器可读
                "确认要市场本身、情绪、派发走完": "X1V ✗:只有价格一个来源;CHK 用周线结构 × 边际流动性两样齐才动,情绪 / 派发在股金上库里没有历史,只在前向并排记(S-948)",
                "每周按趋势 × 边际流动性 × 舆论重判": "X1V ✗:日线、每天动;CHK 只在周日收盘重判",
                "⓪ 在最上面、动手是人的判断": "X1V ✗:没有签名位;CHK 是 ⓪ 的替身(回放里没有人),真实使用时动手要 ⓪ 签"},
    "varies": {"③ 的规则": "S-949:X1V(生产)对 CHK(S-928 D1 用在 ① 净值上)对 HOLD",
               "CHK 的对象": "S-949:S-928 用 BTC 价格代 ①,这里直接用 ① 的净值(cap_pit24);稳定币与主动买盘读数原样",
               "窗口": "S-949:2020-07-01 → 2026-11-22(稳定币读数 2020-01-30 起;feature_matrix 截到 11-22)",
               "股 / 金腿": "S-948:持有",
               "① 的序列": "S-940:LIVE = 生产规则,但 ① 用 cap_pit24(生产前向读 core_u_replay,不是同一条)",
               "段边界与块": "S-940:D 段末 → H 段首那一笔不进任一段;块收益 = 块内首观测 → 末观测"},
}
assert EXPOSURE["production"][0] == 0.0 and PORTFOLIO["leverage_max"] >= 1.0

OUT = "docs/research/s949_results.json"
WIN_FROM, SPLIT = pd.Timestamp("2020-07-01"), pd.Timestamp("2023-01-01")
SWITCH, ZIG, RALLY_MIN = 0.001, 0.30, 0.80
N_SHIFT, SEED, TOL_LN, TOL_CUT = 300, 949, 0.02, 0.10


def swings(hold: pd.Series, arm: pd.Series) -> dict:
    """① 上的摆动(收盘 30% 反转):崩塌 = 每一段下跌,削掉几成;上涨 = 谷到峰 ≥ 80% 的那些,拿到几成(S-928 的门槛)。"""
    rows = {"crash": [], "rally": []}
    for s in W.zigzag(hold, ZIG):
        ra = float(arm.loc[s["b"]] / arm.loc[s["a"]] - 1)
        if s["kind"] == "down":
            rows["crash"].append({"from": str(s["a"].date()), "to": str(s["b"].date()), "hold": round(s["move"], 4),
                                  "arm": round(ra, 4), "cut": round(1 - ra / s["move"], 3)})
        elif s["move"] >= RALLY_MIN:
            rows["rally"].append({"from": str(s["a"].date()), "to": str(s["b"].date()), "hold": round(s["move"], 4),
                                  "arm": round(ra, 4), "capture": round(ra / s["move"], 3)})
    return rows


def chk_weekly(core: pd.Series, stable: dict, taker: dict) -> dict:
    days = [d.date() for d in core.index]
    close = {d.date(): float(v) for d, v in core.items()}
    return P.weekly_states(days, close, stable, taker, {}, "D1")


def chk_pos(core: pd.Series, weekly: dict) -> pd.Series:
    days = [d.date() for d in core.index]
    dd = P.daily_defend(days, weekly)                      # 第 t 天是否在防守 = t 之前最近一个周日的判定
    return pd.Series([0.0 if dd[d] else 1.0 for d in days], index=core.index)


def shifted_weekly(weekly: dict, start: dt.date, k: int) -> dict:
    keys = sorted(d for d in weekly if d >= start)
    vals = np.roll(np.array([bool(weekly[d].get("defend")) for d in keys]), k)
    out = {d: dict(v) for d, v in weekly.items()}
    for d, v in zip(keys, vals):
        out[d]["defend"] = bool(v)
    return out


def run(j: dict, n_shift: int = N_SHIFT) -> dict:
    core = B.ser(j["pit24"])
    core = core[core.index >= B.CORE_FROM]
    fund = B.ser(j["fund"]) * 365
    eq, gold = B.ser(j["eodhd:ACWI"]), B.ser(j["eodhd:XAUUSD"])
    stable = {P.D(a): s for a, s, t, y in j["fm"] if s is not None}
    taker = {P.D(a): t for a, s, t, y in j["fm"] if t is not None}
    fm_end = pd.Timestamp(max(P.D(r[0]) for r in j["fm"]))
    x1v, _ = B.x1v_leg(core, fund)
    wk = chk_weekly(core, stable, taker)
    chk = W.leg_nav(core, chk_pos(core, wk))
    legs_c = {"X1V": x1v, "CHK": chk, "HOLD": core / core.iloc[0]}
    common = pd.concat({"c": core, "e": eq, "g": gold}, axis=1).dropna().index
    j0 = common[common >= WIN_FROM][0]
    end = common[common <= min(B.END, fm_end)][-1]
    base3, bounds3 = dict(FA.BASE_T25), dict(FA.BOUNDS)

    def acct(c):
        nav, _ = B.run_rb({"crypto": c, "equity": eq, "gold": gold}, base3, bounds3, start=j0)
        return nav[nav.index <= end]
    arms = {k: acct(v) for k, v in legs_c.items()}
    state_at = B.states(core, eq)
    rep = B.report(arms, "X1V", state_at, j0, SPLIT, end)
    seg = lambda s: s[(s.index >= j0) & (s.index <= end)]  # noqa: E731
    tab = {k: swings(seg(core), seg(v)) for k, v in legs_c.items() if k != "HOLD"}
    med = lambda xs: float(np.median(xs)) if xs else None  # noqa: E731
    cap = {k: med([r["capture"] for r in t["rally"]]) for k, t in tab.items()}
    cut = {k: med([r["cut"] for r in t["crash"]]) for k, t in tab.items()}
    rng = np.random.default_rng(SEED)
    null = []
    for _ in range(n_shift):
        k = int(rng.integers(1, max(2, sum(1 for d in wk if d >= j0.date()))))
        null.append(B.luw(acct(W.leg_nav(core, chk_pos(core, shifted_weekly(wk, j0.date(), k)))))["days"])
    C, X = rep["CHK"], rep["X1V"]
    q = float(np.mean([x < C["ALL"]["luw"]["days"] for x in null])) if null else None
    jd = {"a1": B.luw_le(C["H"]["luw"], X["H"]["luw"]),
          "a2": bool(C["H"]["ln"] >= X["H"]["ln"] - TOL_LN),
          "a3": None if cap["CHK"] is None or cap["X1V"] is None else bool(cap["CHK"] >= cap["X1V"]),
          "a4": None if cut["CHK"] is None or cut["X1V"] is None else bool(cut["CHK"] >= cut["X1V"] - TOL_CUT),
          "a5": None if q is None else bool(q <= 0.10),
          "capture_median": cap, "cut_median": cut, "a5_q": q,
          "a1_t447": False if (C["H"]["luw"]["censored_from"] and C["H"]["luw"]["censored_from"] == X["H"]["luw"]["censored_from"]) else B.luw_le(C["H"]["luw"], X["H"]["luw"])}
    jd["pass"] = B.tri_and([jd[k] for k in ("a1", "a2", "a3", "a4", "a5")])
    leg_stats = {k: {"D": B.stats(B.seg(v, j0, SPLIT - pd.Timedelta(days=1))), "H": B.stats(B.seg(v, SPLIT, end)),
                     "ALL": B.stats(B.seg(v, j0, end))} for k, v in legs_c.items()}
    runs = []
    cur = None
    for d in sorted(wk):
        if d < j0.date() or not wk[d].get("ready"):
            continue
        if wk[d]["defend"] and cur is None:
            cur = d
        elif not wk[d]["defend"] and cur is not None:
            runs.append([str(cur), str(d)])
            cur = None
    if cur is not None:
        runs.append([str(cur), "今天仍在防守"])
    return {"window": {"j0": str(j0.date()), "split": str(SPLIT.date()), "end": str(end.date())},
            "judge": jd, "account": M.strip(rep), "leg_alone": leg_stats, "swings": tab, "chk_defense_runs": runs,
            "null_luw_all": {"n": n_shift, "q_shorter_than_actual": q, "median": float(np.median(null)) if null else None}}


def selftest() -> None:
    rng = np.random.default_rng(949)
    cal = pd.date_range("2015-01-01", "2026-11-30", freq="D")
    bd = cal[cal.weekday < 5]

    def walk(ix, mu, sd):
        return [[d.strftime("%y%m%d"), float(v)] for d, v in zip(ix, 100 * np.exp(np.cumsum(mu + sd * rng.standard_normal(len(ix)))))]
    fm_days = pd.date_range("2019-06-01", "2026-11-22", freq="D")
    st = np.cumsum(rng.standard_normal(len(fm_days))) * 0.01
    j = {"pit24": [r for r in walk(cal, 0.0008, 0.035) if r[0] >= "190101"], "fund": [[d.strftime("%y%m%d"), 0.0003] for d in cal if d >= pd.Timestamp("2020-01-01")],
         "eodhd:ACWI": walk(bd, 0.0003, 0.012), "eodhd:XAUUSD": walk(bd, 0.0002, 0.01),
         "fm": [[d.strftime("%y%m%d"), (float(np.sin(i / 90)) if d >= pd.Timestamp("2020-01-30") else None), 0.5 + 0.02 * float(np.cos(i / 50)), None]
                for i, d in enumerate(fm_days)]}
    core = B.ser(j["pit24"])
    core = core[core.index >= B.CORE_FROM]
    stable = {P.D(a): s for a, s, t, y in j["fm"] if s is not None}
    taker = {P.D(a): t for a, s, t, y in j["fm"] if t is not None}
    wk = chk_weekly(core, stable, taker)
    pos = chk_pos(core, wk)
    assert set(pos.unique()) <= {0.0, 1.0} and (pos == 0).any()          # 守卫会咬人:合成数据上确实防守过
    # 防守从周日之后的那一天起;周日当天还是前一个判定
    sun = next(d for d in sorted(wk) if wk[d].get("defend"))
    assert pos.loc[pd.Timestamp(sun)] == 1.0 and pos.loc[pd.Timestamp(sun) + pd.Timedelta(days=1)] == 0.0
    # 平移零分布的移位只动窗口内、且不改防守周数
    s2 = shifted_weekly(wk, dt.date(2021, 1, 1), 7)
    a = sum(1 for d in wk if d >= dt.date(2021, 1, 1) and wk[d].get("defend"))
    b = sum(1 for d in s2 if d >= dt.date(2021, 1, 1) and s2[d].get("defend"))
    assert a == b
    out = run(j, n_shift=5)
    assert set(out["judge"]) >= {"a1", "a2", "a3", "a4", "a5", "pass"}
    print("SELFTEST OK", json.dumps({k: out["judge"][k] for k in ("a1", "a2", "a3", "a4", "a5", "pass")}, ensure_ascii=False))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    out = run(json.load(open(sys.argv[sys.argv.index("--from-json") + 1])))
    print("JUDGE", json.dumps(out["judge"], ensure_ascii=False, default=str))
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print("WROTE", OUT)
