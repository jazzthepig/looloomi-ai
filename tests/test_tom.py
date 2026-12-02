"""S-596:Tom 仓位管理 —— 只在盈利上加仓、破位撤加仓、跌破长期趋势底仓 0.7;③ 的新臂与研究脚本同一个核。"""
import numpy as np
import pandas as pd

from src.data.signals import multiplier as mu
from src.data.signals.tom import tom_gross


def _series(vals, start="2023-01-01"):
    return pd.Series(vals, index=pd.date_range(start, periods=len(vals), freq="D"), dtype=float)


def test_adds_only_on_profit_and_drops_adds_on_a_20_day_low():
    up = list(np.linspace(100, 100, 60)) + [101.0] + [101 * 1.11] + [101 * 1.23] + [101 * 1.40]
    g = tom_gross(_series(up), defend=False)
    assert g.iloc[59] == 1.0, "没创新高不加"
    assert abs(g.iloc[60] - 1.1) < 1e-9, "55 日新高加 0.1"
    assert abs(g.iloc[61] - 1.2) < 1e-9 and abs(g.iloc[62] - 1.3) < 1e-9, "每再涨 10% 再加 0.1"
    assert abs(g.iloc[63] - 1.3) < 1e-9, "上限 1.3"
    crash = up + [90.0]
    g2 = tom_gross(_series(crash), defend=False)
    assert g2.iloc[-1] == 1.0, "破 20 日低 ⇒ 加的部分全撤,底仓不动"


def test_never_adds_to_a_loser():
    down = list(np.linspace(100, 60, 120))
    g = tom_gross(_series(down), defend=False)
    assert (g == 1.0).all()


def test_defence_cuts_the_base_below_the_200_day_line_and_restores_above():
    vals = list(np.linspace(100, 200, 250)) + list(np.linspace(199, 120, 60)) + list(np.linspace(121, 260, 80))
    g = tom_gross(_series(vals))
    assert g.min() >= 0.7 - 1e-9 and g.max() <= 1.3 + 1e-9
    assert (g.iloc[250:310] <= 0.7 + 1e-9).any(), "跌破 200 日线且破 20 日低 ⇒ 0.7"
    assert g.iloc[-1] >= 1.0, "重新站上 200 日线 ⇒ 底仓回 1.0"


def test_tom_arms_are_written_on_the_uncapped_core_with_the_shared_cost_model():
    days = pd.date_range("2023-01-02", "2026-10-20", freq="D")
    rng = np.random.default_rng(1)
    core_ret = pd.Series(rng.normal(0.001, 0.03, len(days)), index=days)
    state = pd.DataFrame(index=days)
    rows, ev = mu.build_rows_tom(core_ret, state, days[-1])
    arms = {r["arm"] for r in rows}
    assert arms == {mu.REPLAY_ARM_TOM, mu.ARM_TOM}
    fwd = [r for r in rows if r["arm"] == mu.ARM_TOM]
    assert fwd and min(r["d"] for r in fwd) > mu.INCEPTION_TOM.date().isoformat()
    m = pd.Series({r["d"]: r["m"] for r in rows if r["arm"] == mu.REPLAY_ARM_TOM})
    assert m.min() >= 0.7 - 1e-9 and m.max() <= 1.3 + 1e-9


def test_registry_carries_the_tom_book_as_a_third_layer_paper_book():
    from src.data.accounting.registry import BOOKS
    by = {x.id: x for x in BOOKS}
    b = by["tom_overlay"]
    assert b.layer == "③" and b.table == "multiplier_daily" and b.arm == mu.ARM_TOM and b.status == "retired_by_design"
    b10 = by["tom_overlay_10"]                      # S-961:同一规则封顶 1.0 的那条才是候选
    assert b10.layer == "③" and b10.arm == mu.ARM_TOM10 and b10.status == "paper" and not b10.cycle


def test_trading_layer_goes_flat_or_short_on_a_breakdown_not_to_seventy_percent():
    """S-600(Jazz 10-16「跌破就空仓,或者开空」):交易层跌破 200 日线且破 20 日低 ⇒ 全平 / 开空,不是 ③ 的 0.7。"""
    from src.data.signals.tom import trade_path
    vals = list(np.linspace(100, 200, 260)) + list(np.linspace(199, 110, 80))
    s = _series(vals)
    flat = trade_path(s, "flat")
    short = trade_path(s, "short", -0.5)
    assert flat.iloc[-1] == 0.0 and (flat.iloc[260:] == 0.0).any()
    assert (short.iloc[260:] == -0.5).any()
    assert flat.iloc[:200].eq(1.0).all(), "前 200 天持有 1.0"


def test_bear_rally_takes_profit_at_fifteen_percent():
    from src.data.signals.tom import trade_path
    down = list(np.linspace(200, 100, 300))
    pop = [101, 103, 106, 109, 113, 118, 126]                    # 109 破 20 日高 ⇒ 多 0.5;126 ≥ 109 × 1.15 ⇒ 止盈
    g = trade_path(_series(down + pop), "rally")
    tail = g.iloc[300:]
    assert (tail == 0.5).any() and tail.iloc[-1] == 0.0


def test_x1v_exits_on_a_20_day_low_and_scales_down_in_hot_volatility():
    """S-601:X1 破前 20 日低即全平(不等 200 日线);V 只在波动高于自己两年常态时降仓,永不放大。"""
    from src.data.signals.tom import trade_path, vol_scale
    rng = np.random.default_rng(7)
    calm = 100 * np.exp(np.cumsum(rng.normal(0.002, 0.01, 700)))
    hot = calm[-1] * np.exp(np.cumsum(rng.normal(0.0, 0.06, 60)))
    s = _series(list(calm) + list(hot))
    vs = vol_scale(s)
    assert vs.max() <= 1.0 + 1e-12 and vs.iloc[-1] < 0.5
    g_ma = trade_path(s, "rally")
    g_x1 = trade_path(s, "rally", exit_mode="l20")
    assert (g_x1.iloc[200:] == 0).sum() >= (g_ma.iloc[200:] == 0).sum(), "快出场不会比等 200 日线更晚离场"
    g_x1v = trade_path(s, "rally", exit_mode="l20", vol=True)
    assert (g_x1v <= g_x1 + 1e-12).all()
