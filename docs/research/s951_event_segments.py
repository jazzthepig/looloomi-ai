"""S-951:按市场关键事件切段看系统(Jazz 12-01「看市场关键事件为分水岭作为切割点看」)。描述,不判;研究用,不进任何账、不动钱。
切点在台账 S-951 里先写死(看数之前),这里原样抄;每段报各臂的收益与段内最大回撤,以及段首 D1 清单的状态。

账户 = 生产 RB_T25(RBv2:`flex_alloc.rb_weights`,BASE_T25 / BOUNDS;21 个共同日调仓、20bp、现金 0),股 ACWI / 金 XAUUSD 持有,
只换加密腿:X1V(生产,`tom.trade_path(core,'rally',0,'l20',vol=True)` + BTC 资金费)· 持有 ① · ① + D1 清单(`cis_default` 原样)。
① = cap_pit24(含死币、按时点;S-940 同一份)。另报 ① / ACWI / 黄金单独。

用法(仓库根目录):
    python3 docs/research/s951_event_segments.py --selftest
    python3 docs/research/s951_event_segments.py --from-json s951_data.json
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
    "layer": "组合层(生产 RB_T25)× ③ 加密腿的三种写法;按市场关键事件切段描述",
    "ruler": "每段:收益、段内最大回撤;段首 D1 清单状态 —— 描述,不判(没有过 / 不过)",
    "uses": ["EXPOSURE", "PORTFOLIO"],
    "rulings": {"① 只做多现货": "没碰:加密腿只在持有与现金之间(X1V 照生产,>1 的部分付资金费)",
                "条件 = 盯不是单": "X1V 是价格一到就动(机械对照,S-949);清单臂是 ⓪ 的替身,真钱要 Jazz 签",
                "空单是票、要 ⓪ 签名": "没碰:不做空",
                "不提前止盈": "没碰"},
    "varies": {"切段": "S-951:按台账里写死的市场关键事件切段(不按日历年)",
               "加密腿": "S-950:X1V / 持有 ① / ① + D1 清单(同一个 RBv2 账户)",
               "① 的序列": "S-940:① 用 cap_pit24(生产前向读 core_u_replay,不是同一条)"},
}
assert EXPOSURE["production"][0] == 0.0 and PORTFOLIO["leverage_max"] >= 1

OUT = "docs/research/s951_results.json"
J0, END = pd.Timestamp("2019-07-22"), pd.Timestamp("2026-11-27")
#: 切点 —— 与台账 S-951 逐字同(date, 名字, 类别)。前 10 个是公开、有日期的事件;最后两个是数据里的转折(原因 Seth 不确定,标出来)。
CUTS = (
    ("2020-03-12", "新冠崩盘(黑色星期四)", "宏观冲击"),
    ("2021-11-10", "本轮周期顶 / 美联储开始缩减购债", "周期 / 货币"),
    ("2022-05-09", "Terra / UST 脱锚崩塌", "信用"),
    ("2022-11-08", "FTX 倒闭", "交易所倒闭"),
    ("2023-03-10", "SVB 倒闭 / USDC 脱锚", "银行危机"),
    ("2024-01-11", "美国现货比特币 ETF 开始交易", "结构性资金"),
    ("2024-08-05", "日元套息平仓", "宏观冲击"),
    ("2024-11-05", "美国大选", "政治"),
    ("2025-04-02", "美国「解放日」关税", "宏观冲击"),
    ("2025-10-10", "关税威胁引发的最大一次连环爆仓(10-06 创历史新高之后)", "杠杆爆仓"),
    ("2026-02-05", "数据里的单日暴跌(① −14%;原因待核)", "数据转折"),
    ("2026-08-19", "数据里的三日急涨(① +23%;原因待核)", "数据转折"),
)
REB, COST = 21, 20 / 1e4


def D(s: str) -> pd.Timestamp:
    return pd.Timestamp(dt.datetime.strptime(s, "%y%m%d"))


def ser(rows) -> pd.Series:
    return pd.Series({D(a): float(v) for a, v in rows}).sort_index()


def rb(crypto, eq, gold, start) -> pd.Series:
    nav, _ = FA.dynamic_mix_nav({"crypto": crypto, "equity": eq, "gold": gold},
                                lambda h, d: FA.rb_weights(h, dict(FA.BASE_T25)), reb=REB, cost=COST, start=start)
    return nav


def seg_stats(nav: pd.Series, a, b) -> dict | None:
    x = nav[(nav.index >= a) & (nav.index <= b)].dropna()
    if len(x) < 2:
        return None
    x = x / x.iloc[0]
    return {"ret": round(float(x.iloc[-1] - 1), 4), "max_dd": round(float((x / x.cummax() - 1).min()), 4)}


def segments(cuts: tuple, j0, end) -> list[tuple]:
    pts = [j0] + [pd.Timestamp(c[0]) for c in cuts if j0 < pd.Timestamp(c[0]) < end] + [end]
    names = ["起点"] + [c[1] for c in cuts if j0 < pd.Timestamp(c[0]) < end]
    return [(pts[i], pts[i + 1], names[i]) for i in range(len(pts) - 1)]


def run(j: dict) -> dict:
    core = ser(j["pit24"])
    core = core[core.index >= pd.Timestamp("2019-01-01")]
    fund = ser(j["fund"]) * 365
    eq, gold = ser(j["eodhd:ACWI"]), ser(j["eodhd:XAUUSD"])
    stable = {dt.datetime.strptime(a, "%y%m%d").date(): s for a, s, t, y in j["fm"] if s is not None}
    taker = {dt.datetime.strptime(a, "%y%m%d").date(): t for a, s, t, y in j["fm"] if t is not None}
    g = trade_path(core, "rally", 0.0, "l20", True)
    x1v = pd.concat([pd.Series([1.0], index=[core.index[0]]), (1 + trade_returns(core, g, fund)).cumprod()])
    cal = core.resample("D").last().ffill()
    wk = CD.chk_weekly(cal, stable, taker)
    chk = CD.leg_nav(cal, CD.chk_position(cal.index, wk))
    common = pd.concat({"c": core, "e": eq, "g": gold}, axis=1).dropna().index
    j0 = common[common >= J0][0]
    end = common[common <= END][-1]
    arms = {"RB + X1V(生产)": rb(x1v, eq, gold, j0), "RB + 持有 ①": rb(core, eq, gold, j0), "RB + ① 清单": rb(chk, eq, gold, j0),
            "① 单独": core, "ACWI": eq, "黄金": gold}
    rows = []
    for a, b, name in segments(CUTS, j0, end):
        st = [v for d, v in wk.items() if d <= a and v.get("ready")]
        rows.append({"from": str(a.date()), "to": str(b.date()), "opens_with": name, "days": (b - a).days,
                     "chk_state_at_start": (None if not st else ("防守" if st[-1]["defend"] else "持有")),
                     "x1v_exposure_at_start": round(float(g[g.index <= a].iloc[-1]), 2) if (g.index <= a).any() else None,
                     **{k: seg_stats(v, a, b) for k, v in arms.items()}})
    whole = {k: seg_stats(v, j0, end) for k, v in arms.items()}
    return {"window": [str(j0.date()), str(end.date())], "cuts": [list(c) for c in CUTS], "segments": rows, "whole": whole}


def selftest() -> None:
    rng = np.random.default_rng(951)
    cal = pd.date_range("2015-01-01", "2026-11-30", freq="D")
    bd = cal[cal.weekday < 5]

    def walk(ix, mu, sd):
        return [[d.strftime("%y%m%d"), float(v)] for d, v in zip(ix, 100 * np.exp(np.cumsum(mu + sd * rng.standard_normal(len(ix)))))]
    j = {"pit24": [r for r in walk(cal, 0.0008, 0.035) if r[0] >= "190101"], "fund": [[d.strftime("%y%m%d"), 0.0003] for d in cal if d >= pd.Timestamp("2020-01-01")],
         "eodhd:ACWI": walk(bd, 0.0003, 0.01), "eodhd:XAUUSD": walk(bd, 0.0002, 0.009),
         "fm": [[d.strftime("%y%m%d"), float(np.sin(i / 80)), 0.5, None] for i, d in enumerate(cal) if d >= pd.Timestamp("2020-01-30")]}
    out = run(j)
    segs = out["segments"]
    assert len(segs) == len(CUTS) + 1 and segs[0]["opens_with"] == "起点"
    assert all(segs[i]["to"] == segs[i + 1]["from"] for i in range(len(segs) - 1))          # 段首尾相接,不漏天
    # 段收益连乘 = 全段收益(同一条净值切开再接上,守卫会咬人)
    prod = float(np.prod([1 + s["ACWI"]["ret"] for s in segs]))
    assert abs(prod - (1 + out["whole"]["ACWI"]["ret"])) < 1e-3
    print("SELFTEST OK", len(segs), "段")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    out = run(json.load(open(sys.argv[sys.argv.index("--from-json") + 1])))
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print("WROTE", OUT)
