"""S-962 状态 = 相似态概率(整体交易升级第 2 步):时点纪律、只取结果已实现的近邻、校准判定与研究结果一致。"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.state import fused_knn  # noqa: E402
from src.data.state import state_prob as SP  # noqa: E402


def _rows(n: int = 300):
    start = dt.date(2020, 1, 1)
    rng = np.random.default_rng(962)
    return [{"d": (start + dt.timedelta(days=i)).isoformat(), "f": {k: float(rng.normal()) for k in SP.KEYS}} for i in range(n)]


def test_vector_is_point_in_time_and_drops_the_long_price_windows():
    assert set(SP.DROPPED) == {"dist_200", "mom_200", "vratio_30_180"}
    assert not set(SP.DROPPED) & set(SP.KEYS) and set(SP.KEYS) < set(fused_knn.KEYS)
    rows = _rows()
    d1, X1 = SP.pit_matrix(rows, min_hist=60)
    later = [dict(r) for r in rows]
    later[-1] = {"d": later[-1]["d"], "f": {k: 1e6 for k in SP.KEYS}}          # 改最后一天 ⇒ 之前每一天的 z 不变
    d2, X2 = SP.pit_matrix(later, min_hist=60)
    assert d1 == d2 and np.allclose(X1[:-1], X2[:-1], equal_nan=True)
    assert np.isnan(X1[:60]).all()                                               # 历史不够 ⇒ 读不到,不是 0
    assert np.nanmax(np.abs(X2)) <= 6.0


def test_neighbours_only_use_outcomes_known_on_the_day():
    rows = _rows()
    dates, X = SP.pit_matrix(rows, min_hist=60)
    lv = [(d, 100.0 + i) for i, d in enumerate(dates)]
    for h in SP.HORIZONS:
        f = SP.forward_returns(lv, h)
        nb = SP.neighbors(dates, X, dates[-1], f, h, k=50)
        assert not nb.get("why")
        cutoff = (dt.date.fromisoformat(dates[-1]) - dt.timedelta(days=h)).isoformat()
        assert max(nb["near"]) <= cutoff and max(nb["eligible"]) <= cutoff
        s = SP.summarize(nb["near"], nb["eligible"], f, h)
        assert 0 <= s["p_pos"] <= 1 and s["n"] == 50


def test_forward_returns_and_shrink():
    lv = [("2024-01-01", 100.0), ("2024-01-21", 110.0), ("2024-02-10", 99.0)]
    f = SP.forward_returns(lv, 20)
    assert abs(f["2024-01-01"] - 0.10) < 1e-12 and abs(f["2024-01-21"] - (99 / 110 - 1)) < 1e-12
    assert "2024-02-10" not in f                                                 # 还没有结果 ⇒ 不写
    assert abs(SP.shrink(0.8, 5, 0.5) - 0.65) < 1e-12
    assert SP.segments(["2024-01-01", "2024-01-05", "2024-02-15"], 20) == 2


def test_state_rows_write_why_instead_of_numbers_when_a_target_has_no_series():
    rows = _rows()
    dates, X = SP.pit_matrix(rows, min_hist=60)
    lv = [(d, 100.0 + i) for i, d in enumerate(dates)]
    out = SP.state_rows(dates[-1], dates, X, {"crypto_core": lv, "majors": lv})
    gold = [r for r in out if r["target"] == "gold"]
    assert gold and all(r["n"] == 0 and r["nearest"].get("why") and "p_pos" not in r for r in gold)
    cols = set(SP.WRITES_COLUMNS["state_prob_daily"])
    assert all(set(r) <= cols for r in out)
    assert all(r["calibration"] == SP.CALIBRATION for r in out)


def test_rows_sent_to_the_table_all_carry_the_same_keys():
    """12-03 第一轮 PGRST102「All object keys must match」:读不到的标的只有 why、pod 行多 ex_* ⇒ 批量写被拒。"""
    rows = _rows()
    dates, X = SP.pit_matrix(rows, min_hist=60)
    lv = [(d, 100.0 + i) for i, d in enumerate(dates)]
    out = SP.table_rows(SP.state_rows(dates[-1], dates, X, {"crypto_core": lv, "multiplier_c1": lv}), "2026-12-03T00:00:00+00:00")
    keys = {tuple(r) for r in out}
    assert len(keys) == 1 and set(next(iter(keys))) == set(SP.WRITES_COLUMNS["state_prob_daily"])
    assert any(r["ex_p_pos"] is not None for r in out) and any(r["n"] == 0 for r in out)


def test_calibration_flag_matches_the_s962_result():
    """S-962 的门没过 ⇒ 写入标 failed,风险台不读。改这个常量必须同时有一份过了门的结果。"""
    res = json.loads((ROOT / "docs/research/s962_results.json").read_text(encoding="utf-8"))
    assert res["gate"]["pass"] is False and SP.CALIBRATION == "failed"
    assert SP.CALIBRATION in ("pending", "passed", "failed")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
