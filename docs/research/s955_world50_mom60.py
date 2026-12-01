"""S-955:小范围试跑 —— World50 的动量回看 6 / 12 个月 → 1 / 2 个月(≤ 60 天;Jazz 12-01「动量最长就看 60 日」
「是的,先小范围跑跑看」)。回放,研究用,不动 10-28 开账的前向账本。口径与判据见台账 S-955(先登记后计算)。

只改一处:MSCI 式打分的两个回看。其余照 `t099_world50_replay.py`(S-581)原样 —— 直接调它的 run_arm,
只把动量那一步换成这里的 `mom60_weights`(同一套 z 分 / 合成 / 截断 / 1 + z,同一个波动尺度与资格)。

用法(仓库根目录):
    python3 docs/research/s955_world50_mom60.py --selftest
    python3 docs/research/s955_world50_mom60.py --from-json ~/Projects/looloomi-private/research_data/t099_panel.json
"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import math
import os
import sys
from typing import Optional, Sequence

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
from src.data.evaluation.house_rules import luw_le  # noqa: E402
from src.data.universe.world50 import momentum_scores, tilt_weights  # noqa: E402
import t099_world50_replay as T  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md 问题 0 + 三问;CI 查 rulings;回本时间只用 house_rules.luw_le)
HOUSE_RULES = {
    "layer": "pod:World50(② 面板内倾斜,等权为底 × 动量分;基准 = 等权)",
    "ruler": "对等权的 ln 超额、回本时间(house_rules.luw_le)、最大回撤、年化换手;主段 2023-01 → 2026-09,全窗口同报",
    "uses": ["none"],
    "rulings": {"① 只做多现货": "没碰:World50 是只做多的全球资产篮子,这次只改倾斜的回看",
                "条件 = 盯不是单": "没碰:季末按规则重设权重是指数编制,不是条件下单;改前向版本要 Jazz 点头",
                "空单是票、要 ⓪ 签名": "没碰:不做空",
                "不提前止盈": "没碰"},
    "varies": {"动量回看": "S-955:6 / 12 个月 → 1 / 2 个月(Jazz 12-01:动量回看 ≤ 60 天);波动尺度(≤ 36 个月)、资格(≥ 7 个连续月末)不动"},
}

OUT = "docs/research/s955_results.json"
MAIN = ("2023-01", "2026-09")


def momentum_values_60(month_end_closes: Sequence[float]) -> tuple[Optional[float], Optional[float]]:
    """与 world50.momentum_values 同一个写法,只换回看:(2 个月, 1 个月) 各除以月收益年化波动(最多 36 个月、至少 6 个)。
    资格同原版(≥ 7 个月末),两版的中性名单一样。"""
    p = [float(x) for x in month_end_closes if x is not None and math.isfinite(float(x)) and float(x) > 0]
    if len(p) < 7:
        return None, None
    r = np.diff(np.log(p))[-36:]
    vol = float(np.std(r, ddof=1) * math.sqrt(12)) if len(r) >= 6 else float("nan")
    if not vol > 0:
        return None, None
    return (p[-1] / p[-3] - 1) / vol, (p[-1] / p[-2] - 1) / vol


def mom60_weights(members, closes, i):
    """T.mom_weights 的同构版本,只换 momentum_values。"""
    vals = {}
    for k in members:
        tail: list[float] = []
        for c in reversed(closes.get(k, [])[: i + 1]):
            if c is None:
                break
            tail.append(c)
        vals[k] = momentum_values_60(list(reversed(tail))) if len(tail) >= 7 else (None, None)
    scores = momentum_scores(vals)
    neutral = [k for k in members if k not in scores]
    for k in neutral:
        scores[k] = 1.0
    return tilt_weights(members, scores), len(neutral)


def month_end(m: str) -> dt.date:
    y, mm = int(m[:4]), int(m[5:7])
    return dt.date(y, mm, calendar.monthrange(y, mm)[1])


def underwater(months: list[str], rets: list[float]) -> dict:
    """月末净值的最长水下(日历天);窗口末仍在水下 ⇒ censored_from = 那段的高点月末。起点 = 第一个月之前的月末(净值 1)。"""
    first = month_end(months[0]) - dt.timedelta(days=month_end(months[0]).day)
    nav, peak, peak_d, worst, open_from = 1.0, 1.0, first, 0, None
    for m, r in zip(months, rets):
        nav *= 1 + r
        d = month_end(m)
        if nav >= peak - 1e-12:
            if open_from is not None:
                worst = max(worst, (d - open_from).days)
            peak, peak_d, open_from = nav, d, None
        elif open_from is None:
            open_from = peak_d
    if open_from is not None:
        od = (month_end(months[-1]) - open_from).days
        if od >= worst:
            return {"days": od, "censored_from": open_from.isoformat()}
    return {"days": worst, "censored_from": None}


def seg(months: list[str], rets: list[float], a: str, b: str) -> tuple[list[str], list[float]]:
    xs = [(m, r) for m, r in zip(months, rets) if a <= m <= b]
    return [m for m, _ in xs], [r for _, r in xs]


def summary(months, rets, base_rets) -> dict:
    ln = float(sum(math.log1p(r) for r in rets))
    ln_b = float(sum(math.log1p(r) for r in base_rets))
    return {**T.stats(rets), "ln": round(ln, 4), "ln_excess_vs_EW": round(ln - ln_b, 4),
            "underwater": underwater(months, rets), "per_year": T.per_year(months, rets)}


def run(panel_path: str) -> dict:
    p = json.load(open(os.path.expanduser(panel_path)))
    months = p["months"]
    rets = {k: [None if v is None else float(v) for v in vs] for k, vs in p["ret"].items()}
    mcap_q = {m: {k: float(v) for k, v in snap.items() if v} for m, snap in p["mcap"].items()}
    closes = {k: T.closes_from_returns(v) for k, v in rets.items()}
    arms = {a: T.run_arm(a, months, rets, mcap_q, p["cls"], closes) for a in ("EW", "EWxMom")}
    orig = T.mom_weights
    try:
        T.mom_weights = mom60_weights
        arms["EWxMom60"] = T.run_arm("EWxMom", months, rets, mcap_q, p["cls"], closes)
    finally:
        T.mom_weights = orig
    span = arms["EW"]["months"]
    out = {"window": [span[0], span[-1]], "main": list(MAIN), "arms": {}}
    for name, (a, b) in {"full": (span[0], span[-1]), "main": MAIN}.items():
        _, ew = seg(span, arms["EW"]["ret"], a, b)
        out[name] = {}
        for k, res in arms.items():
            ms, rs = seg(span, res["ret"], a, b)
            out[name][k] = summary(ms, rs, ew)
    for k, res in arms.items():
        out["arms"][k] = {"max_weight": round(float(res["max_weight"]), 4), "avg_eff_n": round(res["avg_eff_n"], 1),
                          "annual_turnover": round(float(res["annual_turnover"]), 2), "neutral_scores": res["neutral_scores"]}
    m = out["main"]
    out["luw_main"] = {"Mom60_le_EW": luw_le(m["EWxMom60"]["underwater"], m["EW"]["underwater"]),
                       "Mom60_le_Mom612": luw_le(m["EWxMom60"]["underwater"], m["EWxMom"]["underwater"])}
    out["luw_full"] = {"Mom60_le_EW": luw_le(out["full"]["EWxMom60"]["underwater"], out["full"]["EW"]["underwater"]),
                       "Mom60_le_Mom612": luw_le(out["full"]["EWxMom60"]["underwater"], out["full"]["EWxMom"]["underwater"])}
    out["gate"] = {"ln_excess_pos": m["EWxMom60"]["ln_excess_vs_EW"] > 0, "luw_not_false": out["luw_main"]["Mom60_le_EW"] is not False}
    out["gate"]["pass"] = out["gate"]["ln_excess_pos"] and out["gate"]["luw_not_false"]
    out["ab_Mom60_vs_EW_full"] = T.ab_test(arms["EW"]["ret"], arms["EWxMom60"]["ret"], mean_block=3, days_per_year=12)
    return out


def selftest() -> None:
    p = [1.0, 1.1, 1.0, 1.2, 1.1, 1.3, 1.2, 1.5]
    m2, m1 = momentum_values_60(p)
    r = np.diff(np.log(p))
    vol = float(np.std(r, ddof=1) * math.sqrt(12))
    assert abs(m2 - (1.5 / 1.3 - 1) / vol) < 1e-12 and abs(m1 - (1.5 / 1.2 - 1) / vol) < 1e-12
    assert momentum_values_60(p[:6]) == (None, None)                     # 资格与原版同:≥ 7 个月末
    from src.data.universe.world50 import momentum_values
    assert (momentum_values(p[:7])[0] is None) == (momentum_values_60(p[:7])[0] is None)
    u = underwater(["2025-01", "2025-02", "2025-03"], [0.1, -0.2, 0.05])
    assert u["censored_from"] == "2025-01-31" and u["days"] == (dt.date(2025, 3, 31) - dt.date(2025, 1, 31)).days
    u = underwater(["2025-01", "2025-02", "2025-03"], [0.1, -0.1, 0.2])
    assert u == {"days": (dt.date(2025, 3, 31) - dt.date(2025, 1, 31)).days, "censored_from": None}
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--from-json" in sys.argv:
        res = run(sys.argv[sys.argv.index("--from-json") + 1])
        json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
        for seg_name in ("main", "full"):
            print("==", seg_name)
            for k, s in res[seg_name].items():
                print(f"  {k:9s} cagr={s['cagr']:+.3f} vol={s['vol']:.3f} mdd={s['max_dd_monthly']:+.3f} ln={s['ln']:+.3f} "
                      f"exc={s['ln_excess_vs_EW']:+.3f} uw={s['underwater']}")
        print(json.dumps({k: res[k] for k in ("arms", "luw_main", "luw_full", "gate")}, ensure_ascii=False, default=str))
        print("per_year main:", {k: res["main"][k]["per_year"] for k in res["main"]})
        print("ab full:", {k: v for k, v in res["ab_Mom60_vs_EW_full"].items() if not isinstance(v, (list, dict))})
