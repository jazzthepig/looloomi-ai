"""S-950:③ 的默认该是哪一条加密腿 —— 模拟(Jazz 12-01「测试模拟一下」;问题:12-05 CIS select 若没过 L3,默认是否回到持有 ①)。
研究用,不进任何账、不动钱。口径与判据见台账 S-950(先登记后计算)。

账户 = 生产 `cis_default` 的写法:多资产固定 T25(加密 30 / ACWI 30 / XAUUSD 20 / 现金 20,现金收益 0),
核 = 生产 `flex_alloc.dynamic_mix_nav`(21 个共同日调仓、20bp);股 / 金持有(S-948)。只换加密腿:
- CORE = 持有 ①(`multiplier_daily.core_u_replay`)· CIS = CIS select(`cis_tilt_daily.cis_a1_u_replay`)· FUND = 资金费倾斜(`fund_a1_u_replay`)
- *_CHK = 同一条腿再按 S-928 D1 清单在场 / 现金(`cis_default.chk_weekly` 原样,逐字同 S-928;进出 10bp)
另做 L3 的前向预览:`allocator.evidence`(l3-v3:超额的任意时刻有效下界 > 0 才放进去),cis_a1_u / fund_a1_u 前向对 ①。

用法(仓库根目录):
    python3 docs/research/s950_default_sim.py --selftest
    python3 docs/research/s950_default_sim.py --from-json s950_data.json
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from src.data.allocation.allocator import MIN_DAYS, evidence  # noqa: E402
from src.data.evaluation.house_rules import PORTFOLIO, luw_le  # noqa: E402
from src.data.universe import cis_default as CD  # noqa: E402
from src.data.universe import flex_alloc as FA  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md;CI 查,含第 3 问 `rulings`;回本时间只用 `house_rules.luw_le`)
HOUSE_RULES = {
    "layer": "② / ③:⓪ 没有选择时加密腿的默认(持有 ① / CIS select / 资金费倾斜),以及 D1 清单加在默认腿上",
    "ruler": "账户口径:ln 末值(分段)、回本时间(house_rules.luw_le)、最大回撤;② 对「持有 ①」(§5b);L3 前向 = l3-v3 的任意时刻下界",
    "uses": ["PORTFOLIO"],
    "rulings": {"① 只做多现货": "没碰:加密腿只在持有与现金之间",
                "条件 = 盯不是单": "碰到 ⇒ *_CHK 臂是 ⓪ 的替身(照清单做的基率);动真仓要 Jazz 签,这里只量清单本身",
                "空单是票、要 ⓪ 签名": "没碰:不做空",
                "不提前止盈": "没碰:持有腿没有目标价"},
    "varies": {"加密腿": "S-950:持有 ① / CIS select / 资金费倾斜三选一(同一个 T25 账户)",
               "D1 清单": "S-928:周日周线结构坏 且 稳定币 30 日 ≤ 0 ⇒ 下周一起现金(用在各条加密腿自己的净值上,同 cis_default)",
               "窗口与分段": "S-950:2023-01-02 → 2026-11-20;D = 2023 – 2024,H = 2025-01-01 起(= L3 的留出段起点)",
               "股 / 金腿": "S-948:持有"},
}
assert PORTFOLIO["leverage_max"] >= 1

OUT = "docs/research/s950_results.json"
START, SPLIT, END = pd.Timestamp("2023-01-02"), pd.Timestamp("2025-01-01"), pd.Timestamp("2026-11-20")
REB, COST = 21, 20 / 1e4
BASE = {"crypto": 0.30, "equity": 0.30, "gold": 0.20}
TOL = 0.02


def ser(rows) -> pd.Series:
    return pd.Series({pd.Timestamp(dt.datetime.strptime(a, "%y%m%d")): float(v) for a, v in rows}).sort_index()


def luw(nav: pd.Series) -> dict:
    """最长水下(日历天),右截断;截断时给出那段的起点。与 S-940 同式(只算,比较交给 house_rules.luw_le)。"""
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


def stats(nav: pd.Series) -> dict:
    nav = nav / nav.iloc[0]
    yrs = (nav.index[-1] - nav.index[0]).days / 365.25
    ln = float(math.log(nav.iloc[-1]))
    return {"ln": round(ln, 4), "ann": round(math.exp(ln / yrs) - 1, 4) if yrs > 0 else None,
            "max_dd": round(float((nav / nav.cummax() - 1).min()), 4), "luw": luw(nav)}


def seg(nav: pd.Series, a, b) -> pd.Series:
    x = nav[(nav.index >= a) & (nav.index <= b)]
    return x / x.iloc[0]


def account(crypto: pd.Series, eq: pd.Series, gold: pd.Series) -> pd.Series:
    nav, _ = FA.dynamic_mix_nav({"crypto": crypto, "equity": eq, "gold": gold}, lambda h, d: dict(BASE),
                                reb=REB, cost=COST, start=START)
    return nav[nav.index <= END]


def with_chk(leg: pd.Series, stable: dict, taker: dict) -> tuple[pd.Series, list]:
    cal = leg.resample("D").last().ffill()                     # 清单按日历日的周日判(同 cis_default 读的日历日净值)
    wk = CD.chk_weekly(cal, stable, taker)
    pos = CD.chk_position(cal.index, wk)
    nav = CD.leg_nav(cal, pos)
    runs, cur = [], None
    for d in sorted(wk):
        if not wk[d].get("ready"):
            continue
        if wk[d]["defend"] and cur is None:
            cur = d
        elif not wk[d]["defend"] and cur is not None:
            runs.append([str(cur.date()), str(d.date())])
            cur = None
    if cur is not None:
        runs.append([str(cur.date()), "至今"])
    return nav, runs


def report(arms: dict) -> dict:
    return {k: {"D": stats(seg(v, START, SPLIT - pd.Timedelta(days=1))), "H": stats(seg(v, SPLIT, END)), "ALL": stats(seg(v, START, END))}
            for k, v in arms.items()}


def beats(rep: dict, a: str, b: str) -> dict:
    A, B_ = rep[a], rep[b]
    j = {"all_ln": bool(A["ALL"]["ln"] >= B_["ALL"]["ln"]), "h_ln": bool(A["H"]["ln"] >= B_["H"]["ln"]),
         "luw": luw_le(A["ALL"]["luw"], B_["ALL"]["luw"])}
    j["pass"] = tri([j["all_ln"], j["h_ln"], j["luw"]])
    return j


def helps(rep: dict, a: str, b: str) -> dict:
    A, B_ = rep[a], rep[b]
    j = {"luw": luw_le(A["ALL"]["luw"], B_["ALL"]["luw"]), "ln": bool(A["ALL"]["ln"] >= B_["ALL"]["ln"] - TOL)}
    j["pass"] = tri([j["luw"], j["ln"]])
    return j


def tri(vals: list):
    if any(v is False for v in vals):
        return False
    if any(v is None for v in vals):
        return None
    return True


def l3_preview(fwd: pd.Series, core: pd.Series) -> dict:
    ev = evidence(fwd, core.reindex(fwd.index))
    ev["admitted"] = bool(ev.get("n_days", 0) >= MIN_DAYS and ev.get("mu_lo_cs") is not None and ev["mu_lo_cs"] > 0)
    return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in ev.items()}


def run(j: dict) -> dict:
    core, cis, fund = ser(j["core"]), ser(j["cis"]), ser(j["fund"])
    eq, gold = ser(j["eodhd:ACWI"]), ser(j["eodhd:XAUUSD"])
    stable = {dt.datetime.strptime(a, "%y%m%d").date(): s for a, s, t, y in j["fm"] if s is not None}
    taker = {dt.datetime.strptime(a, "%y%m%d").date(): t for a, s, t, y in j["fm"] if t is not None}
    legs = {"CORE": core, "CIS": cis, "FUND": fund}
    runs = {}
    for k in list(legs):
        legs[f"{k}_CHK"], runs[k] = with_chk(legs[k], stable, taker)
    arms = {f"T25_{k}": account(v, eq, gold) for k, v in legs.items()}
    rep = report(arms)
    leg_rep = report({k: v[v.index <= END] for k, v in legs.items()})
    jd = {"q1_cis_is_beta_plus": beats(rep, "T25_CIS", "T25_CORE"),
          "q2_fund_is_beta_plus": beats(rep, "T25_FUND", "T25_CORE"),
          "q3_chk_on_core": helps(rep, "T25_CORE_CHK", "T25_CORE"),
          "q3_chk_on_cis": helps(rep, "T25_CIS_CHK", "T25_CIS")}
    l3 = {"cis_a1_u": l3_preview(ser(j["cis_fwd"]), core), "fund_a1_u": l3_preview(ser(j["fund_fwd"]), core)}
    return {"window": [str(START.date()), str(SPLIT.date()), str(END.date())], "judge": jd, "l3_preview": l3,
            "account": rep, "crypto_leg_alone": leg_rep, "chk_defense_runs": {k: [r for r in v if r[0] >= "2023-01-01"] for k, v in runs.items()}}


def selftest() -> None:
    rng = np.random.default_rng(950)
    cal = pd.date_range("2022-06-01", "2026-11-30", freq="D")
    bd = cal[cal.weekday < 5]

    def walk(ix, mu, sd, seed_shift=0.0):
        return [[d.strftime("%y%m%d"), float(v)] for d, v in zip(ix, 100 * np.exp(np.cumsum(mu + seed_shift + sd * rng.standard_normal(len(ix)))))]
    core = walk(cal, 0.0007, 0.03)
    j = {"core": core, "cis": [[a, v * (1 + 0.0001 * i)] for i, (a, v) in enumerate(core)], "fund": walk(cal, 0.0007, 0.03),
         "eodhd:ACWI": walk(bd, 0.0003, 0.01), "eodhd:XAUUSD": walk(bd, 0.0002, 0.009),
         "fm": [[d.strftime("%y%m%d"), float(np.sin(i / 80)), 0.5 + 0.02 * float(np.cos(i / 40)), None] for i, d in enumerate(cal)],
         "cis_fwd": [r for r in core if r[0] >= "261012"], "fund_fwd": [r for r in core if r[0] >= "261026"]}
    out = run(j)
    # 守卫:CIS = CORE × 单调上漂 ⇒ 账户上 CIS 必须不差于 CORE(q1 的方向不能写反)
    assert out["account"]["T25_CIS"]["ALL"]["ln"] > out["account"]["T25_CORE"]["ALL"]["ln"]
    assert out["judge"]["q1_cis_is_beta_plus"]["all_ln"] is True
    # 守卫:前向与 ① 同一条 ⇒ 超额 0 ⇒ L3 不放
    assert out["l3_preview"]["cis_a1_u"]["admitted"] is False
    assert any(out["chk_defense_runs"].values())
    print("SELFTEST OK", json.dumps({k: v["pass"] for k, v in out["judge"].items()}, ensure_ascii=False))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    out = run(json.load(open(sys.argv[sys.argv.index("--from-json") + 1])))
    print("JUDGE", json.dumps(out["judge"], ensure_ascii=False))
    print("L3", json.dumps(out["l3_preview"], ensure_ascii=False))
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print("WROTE", OUT)
