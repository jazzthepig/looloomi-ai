"""S-956 的同一张成绩单:新旧版本、持有 ① 同一组日期;回本时间走 house_rules 的唯一实现;门与预注册同式。"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.evaluation import cycle_report as C  # noqa: E402


def _arms():
    idx = pd.date_range("2022-06-01", "2026-11-30", freq="D")
    rng = np.random.default_rng(956)
    hold = pd.Series(rng.normal(0.0005, 0.03, len(idx)), index=idx)
    base = hold * 0.8
    new = hold.copy()
    new[new.index >= "2025-10-10"] = new[new.index >= "2025-10-10"].clip(lower=-0.01)    # 新版在最近一段少跌
    return {"P": base, "U": new, "HOLD": hold}


def test_report_aligns_dates_and_reads_the_one_ruler():
    arms = _arms()
    arms["U"] = arms["U"].drop(arms["U"].index[5])                 # 缺一天 ⇒ 三条臂那天都不计
    rep = C.report(arms, base="P", hold="HOLD")
    assert rep["whole"]["P"]["days"] == rep["whole"]["U"]["days"] == len(arms["U"])
    assert rep["cycle_from"] == "2023-01-01" and rep["cycle"]["HOLD"]["ln_vs_hold"] == 0.0
    assert [s["from"] for s in rep["segments"]][:2] == ["2022-06-01", "2022-11-08"]
    for k in ("P", "U", "HOLD"):
        uw = rep["whole"][k]["underwater"]
        assert set(uw) == {"days", "censored_from"}
    assert "U" in rep["ab_cycle_vs_base"] and "P" not in rep["ab_cycle_vs_base"]


def test_gate_is_the_preregistered_formula():
    rep = C.report(_arms(), base="P", hold="HOLD")
    g = C.gate(rep, "U")
    c = rep["cycle"]["U"]
    assert g["pass"] == ((c["ln_vs_base"] >= 0) and (c["luw_le_base"] is not False))
    assert C.gate(rep, "P")["cycle_ln_vs_base_ge_0"] is True        # 自己对自己 = 0
    assert C.is_finite_report(rep)


def test_monthly_series_get_monthly_blocks():
    """T-463:月度臂不能沿用日频的块长(20)与年化(365)。"""
    idx = pd.DatetimeIndex([pd.Timestamp(y, m, 1) + pd.offsets.MonthEnd(0) for y in range(2016, 2027) for m in range(1, 13)])
    idx = idx[idx <= "2026-09-30"]
    rng = np.random.default_rng(12)
    h = pd.Series(rng.normal(0.01, 0.04, len(idx)), index=idx)
    rep = C.report({"P": h * 0.9, "U": h, "HOLD": h}, base="P", hold="HOLD", periods_per_year=12)
    assert rep["mean_block"] == 3 and rep["periods_per_year"] == 12
    assert C.report(_arms(), base="P", hold="HOLD")["mean_block"] == 20


def test_report_refuses_missing_base_or_hold():
    arms = _arms()
    try:
        C.report({"U": arms["U"], "HOLD": arms["HOLD"]}, base="P", hold="HOLD")
    except ValueError:
        return
    raise AssertionError("缺 base 应该报错")


if __name__ == "__main__":
    test_report_aligns_dates_and_reads_the_one_ruler()
    test_gate_is_the_preregistered_formula()
    test_report_refuses_missing_base_or_hold()
    print("ok")
