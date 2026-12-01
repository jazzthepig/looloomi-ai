"""同一张成绩单(S-956 整体升级,Jazz 12-01「重新测,你和 abc 都一起跑,整体大升级」)。

一次升级里每条 pod 的新旧版本都用这一份报:同一组日期上的日收益 → 全窗口 / 当下周期 / S-951 事件段的
总收益、ln、对生产版与对「持有 ①」的 ln 超额、最大回撤、回本时间(`house_rules.underwater` + `luw_le`)、
当下周期的配对块自助(`apparatus.ab_test`)。门写死在 `gate()`,与台账 S-956 的预注册同式。
**纯函数**:不读库、不写库;输入是 {臂名: pd.Series(日收益,DatetimeIndex)}。
"""
from __future__ import annotations

import math
from typing import Any, Optional

import numpy as np
import pandas as pd

from src.data.evaluation.apparatus import ab_test
from src.data.evaluation.house_rules import luw_le, underwater

#: 当下周期(Jazz 12-01:加密 + AI 主导的周期)从这天算;周期换了由 Jazz 改。
CYCLE_FROM = "2023-01-01"
#: S-951 的事件切点(docs/research/s951_event_segments.py CUTS 原样);段 = 相邻两个切点之间。
EVENT_CUTS = ("2020-03-12", "2021-11-10", "2022-05-09", "2022-11-08", "2023-03-10", "2024-01-11", "2024-08-05",
              "2024-11-05", "2025-04-02", "2025-10-10", "2026-02-05", "2026-08-19")


def _ln(r: pd.Series) -> float:
    r = r.dropna()
    return float(np.log1p(r.clip(lower=-0.999999)).sum())


def _max_dd(r: pd.Series) -> float:
    nav = (1 + r.fillna(0.0)).cumprod()
    return float((nav / nav.cummax() - 1).min()) if len(nav) else 0.0


def _uw(r: pd.Series) -> dict:
    r = r.fillna(0.0)
    if r.empty:
        return {"days": 0, "censored_from": None}
    start = (r.index[0] - pd.Timedelta(days=1)).date().isoformat()
    nav = (1 + r).cumprod()
    return underwater([(start, 1.0)] + [(d.date().isoformat(), float(v)) for d, v in nav.items()])


def block(arms: dict[str, pd.Series], base: str, hold: str, a: Optional[str] = None, b: Optional[str] = None) -> dict:
    """一段:每条臂的数字;base = 生产版,hold = 持有 ①(都必须在 arms 里)。"""
    cut = {k: v.loc[(v.index >= pd.Timestamp(a)) if a else slice(None)] for k, v in arms.items()}
    cut = {k: v.loc[v.index <= pd.Timestamp(b)] if b else v for k, v in cut.items()}
    out = {}
    for k, r in cut.items():
        uw = _uw(r)
        out[k] = {"days": int(r.notna().sum()), "total": float((1 + r.fillna(0)).prod() - 1), "ln": _ln(r),
                  "ln_vs_base": _ln(r) - _ln(cut[base]), "ln_vs_hold": _ln(r) - _ln(cut[hold]),
                  "max_dd": _max_dd(r), "underwater": uw,
                  "luw_le_base": luw_le(uw, _uw(cut[base])), "luw_le_hold": luw_le(uw, _uw(cut[hold]))}
    return out


def report(arms: dict[str, pd.Series], base: str, hold: str, cycle_from: str = CYCLE_FROM,
           periods_per_year: int = 365) -> dict[str, Any]:
    """整张成绩单。所有臂先对齐到同一组日期(任一臂缺 ⇒ 那天都不计)。
    periods_per_year:日频 365(默认)/ 月频 12 —— 决定配对块自助的块长(日频 20 天、月频 3 个月)与年化口径
    (T-463 lane-c 指出:月度臂沿用日频默认值,块长 20 个月、年化按 365 —— p 值方向不变但 MDE 不可读)。"""
    if base not in arms or hold not in arms:
        raise ValueError("base 与 hold 都必须是 arms 里的臂")
    df = pd.DataFrame(arms).sort_index().dropna()
    al = {k: df[k] for k in df.columns}
    first, last = df.index[0].date().isoformat(), df.index[-1].date().isoformat()
    cuts = [c for c in EVENT_CUTS if first < c < last]
    edges = [first] + cuts + [last]
    segs = []
    for i in range(len(edges) - 1):
        segs.append({"from": edges[i], "to": edges[i + 1], **{"arms": block(al, base, hold, edges[i], edges[i + 1])}})
    cyc = {k: v.loc[v.index >= pd.Timestamp(cycle_from)] for k, v in al.items()}
    mb = 20 if periods_per_year >= 250 else max(2, round(periods_per_year / 4))
    ab = {k: ab_test(cyc[base].values, cyc[k].values, mean_block=mb, days_per_year=periods_per_year) for k in al if k != base}
    return {"window": [first, last], "cycle_from": cycle_from, "periods_per_year": periods_per_year, "mean_block": mb,
            "whole": block(al, base, hold),
            "cycle": block(al, base, hold, cycle_from), "segments": segs,
            "ab_cycle_vs_base": {k: {x: v.get(x) for x in ("log_diff_total", "ci95_log_diff", "p_b_le_a", "p_b_ge_a", "verdict", "underpowered")}
                                 for k, v in ab.items()}}


def gate(rep: dict[str, Any], arm: str) -> dict[str, Any]:
    """S-956 的门(预注册同式):当下周期 ln(新) − ln(生产) ≥ 0,且 luw_le(新, 生产) ≠ False。全窗口只报不判。"""
    c = rep["cycle"][arm]
    g1, g2 = c["ln_vs_base"] >= 0, c["luw_le_base"] is not False
    return {"cycle_ln_vs_base_ge_0": bool(g1), "cycle_luw_not_false": bool(g2), "pass": bool(g1 and g2),
            "whole_ln_vs_base": rep["whole"][arm]["ln_vs_base"], "cycle_ln_vs_hold": c["ln_vs_hold"]}


def is_finite_report(rep: dict[str, Any]) -> bool:
    return all(math.isfinite(v["ln"]) for v in rep["whole"].values())
