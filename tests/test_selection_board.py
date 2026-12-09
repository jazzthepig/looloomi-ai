"""S-977 → 常设:② 的挑选力看板(selection_board_daily)—— 量法、本底、接线。"""
from __future__ import annotations

import datetime as dt
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.evaluation import selection_board as sb  # noqa: E402


def _names(n: int) -> list[str]:
    return [f"C{i:02d}" for i in range(n)]


def test_tercile_spread_reads_the_right_way_round_and_needs_enough_names():
    ns = _names(9)
    sc = {n: float(i) for i, n in enumerate(ns)}
    x = {n: 0.01 * i for i, n in enumerate(ns)}
    assert abs(sb.day_spread(sc, x, "continuous") - 0.06) < 1e-12, "顶三名均值 0.07 − 底三名 0.01"
    assert sb.day_spread({n: -v for n, v in sc.items()}, x, "continuous") < 0
    assert sb.day_spread({n: sc[n] for n in ns[:8]}, x, "continuous") is None, "不足 9 个名字不算"


def test_directional_spread_is_direction_times_excess():
    sc = {"A": 1.0, "B": -1.0, "C": 1.0, "D": 0.0}
    x = {"A": 0.05, "B": -0.02, "C": -0.01, "D": 0.5}
    assert abs(sb.day_spread(sc, x, "directional") - (0.05 + 0.02 - 0.01) / 3) < 1e-12, "中性的名字不进"
    assert sb.day_spread({"A": 1.0, "B": -1.0}, x, "directional") is None


def test_fixed_permutation_keeps_a_name_mapped_the_same_way_every_day():
    keys = {n: i * 0.37 % 1 for i, n in enumerate(_names(9))}
    day = {n: float(i) for i, n in enumerate(_names(9))}
    assert sb._permuted(day, keys) == sb._permuted(dict(day), keys), "同一组键 ⇒ 每天同一个映射(分的持续性保留)"
    assert sorted(sb._permuted(day, keys).values()) == sorted(day.values()), "只换主人,不改分布"


def test_a_real_signal_sits_at_the_top_of_its_null_and_an_inverted_one_at_the_bottom():
    rng = random.Random(7)
    ns = _names(15)
    days = []
    for k in range(20):
        sc = {n: rng.gauss(0, 1) for n in ns}
        x = {n: 0.02 * sc[n] + rng.gauss(0, 0.01) for n in ns}
        days.append((f"2026-10-{10 + k:02d}", sc, x))
    good = sb.window_stats(days, "continuous", n_null=100)
    bad = sb.window_stats([(d, {n: -v for n, v in sc.items()}, x) for d, sc, x in days], "continuous", n_null=100)
    assert good["spread_mean"] > 0 and good["null_pct"] >= 0.99 and good["pos_share"] == 1.0
    assert bad["spread_mean"] < 0 and bad["null_pct"] <= 0.01
    assert good["first_d"] == "2026-10-10" and good["last_d"] == "2026-10-29" and good["n_days"] == 20


def test_board_uses_only_resolved_published_days_and_flips_supply_overhang():
    ns = _names(9)
    outcomes = {"2026-10-12": {n: 0.01 * i for i, n in enumerate(ns)}, "2026-10-01": {n: 0.0 for n in ns}}
    cause = [{"symbol": n.lower(), "snapshot_date": "2026-10-12", "forward_supply_risk": 1 - i / 10, "positioning_pressure": None}
             for i, n in enumerate(ns)]
    sc = sb.scores_by_source([], cause, [], [])
    rows = sb.board_rows(outcomes, sc, dt.date(2026, 12, 8), n_null=20)
    fs = {r["window"]: r for r in rows if r["source"] == "forward_supply"}
    assert set(fs) == {"recent", "all"} and fs["all"]["n_days"] == 1, "10-01 早于已发布起点,不进"
    assert fs["all"]["spread_mean"] > 0, "压顶低(分 = −压顶 高)的名字 x 高 ⇒ 差为正"
    assert all(r["d"] == "2026-12-08" and r["code_ref"] == sb.CODE_REF for r in rows)


def test_funding_crowding_scores_crowded_longs_low():
    """S-640 的信号上同一把尺:7 日均资金费高(拥挤做多)⇒ 分低。"""
    sc = sb.scores_by_source([], [], [], [], {"2026-10-12": {"SOL": 0.0005, "ADA": -0.0001}})
    assert sc["funding_crowding"]["2026-10-12"]["ADA"] > sc["funding_crowding"]["2026-10-12"]["SOL"]
    assert "funding_crowding" in sb.CONTINUOUS


def test_momentum_uses_only_closes_before_the_day():
    closes = {"SOL": {"2026-10-11": 120.0, "2026-08-12": 100.0, "2026-10-12": 999.0}}
    sc = sb.scores_by_source([], [], [], [], {"2026-10-12": {"SOL": 0.0}}, closes)
    assert abs(sc["mom_60"]["2026-10-12"]["SOL"] - 0.2) < 1e-12, "d−1 收盘 / d−61 收盘 − 1;d 当天的收盘不进"


def test_wiring_table_loop_and_privacy():
    main = (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    assert "async def _selection_board_loop" in main and "selection_board import run_once" in main
    seg = main[main.index("async def _selection_board_loop"):]
    seg = seg[:seg.index("@app.on_event")]
    assert "_iteration_result(" in seg and "except Exception" in seg
    sql = (ROOT / "migrations/2026-12-08_selection_board.sql").read_text(encoding="utf-8")
    for col in sb.WRITES_COLUMNS["selection_board_daily"]:
        assert col in sql, col
    assert "revoke all on public.selection_board_daily from anon, authenticated" in sql


if __name__ == "__main__":
    import inspect
    fns = [f for n, f in sorted(globals().items()) if n.startswith("test_") and inspect.isfunction(f)]
    for f in fns:
        f()
        print(f"  ✓ {f.__name__}")
    print(f"\n✅ {len(fns)}/{len(fns)} passed")
