"""S-429 — ② β+ 动量 + 52 周高点前向账本:预注册被钉住,账本与回测同一内核,价格进 NAV,读不到就拒绝。"""
import math

import numpy as np
import pandas as pd
import pytest

from src.data.signals import beta_plus_momentum as bp

PANEL = tuple(f"C{i}" for i in range(8))


def _prices(end="2026-10-10", seed=0, trend=None):
    """起点前 400 天的合成价格;trend: {币: 日漂移}。"""
    days = pd.date_range(pd.Timestamp("2026-09-25") - pd.Timedelta(days=400), end, freq="D")
    rng = np.random.default_rng(seed)
    cols = {}
    for i, s in enumerate(PANEL):
        mu = (trend or {}).get(s, 0.0)
        cols[s] = 100 * np.exp(np.cumsum(mu + 0.02 * rng.standard_normal(len(days))))
    return pd.DataFrame(cols, index=days)


def _rows(rows, arm):
    return [r for r in rows if r["arm"] == arm]


def test_tilt_targets_long_only_full_and_bounded():
    x = pd.Series(np.arange(10, dtype=float), index=[f"A{i}" for i in range(10)])
    w = bp.tilt_targets(x, 1.0)
    assert math.isclose(w.sum(), 1.0) and (w >= 0).all()
    assert w.max() <= 2 / 10 + 1e-9                         # k=1 ⇒ 至多 2/N
    assert w.idxmax() == "A9" and w.idxmin() == "A0"        # 高分超配
    e = bp.tilt_targets(x, 0.0)
    assert np.allclose(e.values, 0.1)                       # k=0 ⇒ 等权 = 基准


def test_signal_prefers_winners_near_their_high():
    px = _prices(trend={"C0": 0.008, "C7": -0.008})
    sig = bp.combo_signal(px)
    d = pd.Timestamp("2026-09-25")
    assert sig.loc[d].idxmax() == "C0" and sig.loc[d].idxmin() == "C7"


def test_preregistration_is_pinned():
    assert set(bp.ARMS) == {"panel_hold_w", "momentum_52w_w", "panel_hold_m", "momentum_52w_m",
                            "panel_hold_60_w", "momentum_60d_w", "panel_hold_60_m", "momentum_60d_m"}
    assert bp.ARMS["momentum_52w_w"] == ("W7", True) and bp.TRANCHES == 7
    assert bp.K == 1.0 and bp.COST_BPS == 10.0 and bp.MIN_HIST == 180
    assert bp.INCEPTION == pd.Timestamp("2026-09-25") and bp.PRICE_SOURCE == "binance_hist"


def test_weekly_is_seven_tranches_trading_the_day_after_their_signal():
    """S-431:周频 = 7 份分批。起点(09-25 周五)全部建仓;09-26 各份刚出信号、无人成交;此后每天有一份成交。"""
    rows = bp.compute_path(_prices(), PANEL, "t")
    w = {r["d"]: r for r in _rows(rows, "momentum_52w_w")}
    assert w["2026-09-25"]["traded"]
    assert not w["2026-09-26"]["traded"]
    assert all(w[d.date().isoformat()]["traded"] for d in pd.date_range("2026-09-27", "2026-10-10"))
    # 每天只调约 1/7 的书:单日换手远小于整本调仓
    assert max(w[d.date().isoformat()]["turnover"] for d in pd.date_range("2026-09-27", "2026-10-10")) < 0.2


def test_monthly_signals_on_the_first_and_trades_the_next_day():
    rows = bp.compute_path(_prices(), PANEL, "t")
    m = {r["d"]: r for r in _rows(rows, "momentum_52w_m")}
    assert m["2026-10-01"]["signal"] is not None and not m["2026-10-01"]["traded"]
    assert m["2026-10-02"]["traded"]
    assert not any(m[d]["traded"] for d in ("2026-09-26", "2026-09-30", "2026-10-03"))


def test_prices_move_nav_and_arms_differ():
    """fusion 那种「只扣成本不记价格」在这里不可能:NAV 随价格变,倾斜臂 ≠ 基准臂。"""
    px = _prices(trend={"C0": 0.01, "C1": 0.006, "C7": -0.01})
    rows = bp.compute_path(px, PANEL, "t")
    last = {r["arm"]: r["nav"] for r in rows if r["d"] == "2026-10-10"}
    assert len({round(v, 6) for v in last.values()}) >= 3
    assert last["momentum_52w_w"] > last["panel_hold_w"]    # 这条合成路径上赢家一直赢
    rets = {r["ret"] for r in _rows(rows, "panel_hold_w")}
    assert len(rets) > 5


def test_benchmark_arms_are_equal_weight():
    rows = bp.compute_path(_prices(), PANEL, "t")
    r0 = next(r for r in rows if r["arm"] == "panel_hold_w" and r["d"] == "2026-09-25")
    assert all(math.isclose(v, 1 / 8, abs_tol=1e-5) for v in r0["weights"].values())


def test_missing_quotes_refuse():
    px = _prices()
    px.loc["2026-09-26", ["C0", "C1", "C2"]] = np.nan
    with pytest.raises(ValueError, match="读不到"):
        bp.compute_path(px, PANEL, "t")


def test_no_silent_start_elsewhere():
    px = _prices().loc[:"2026-09-24"]
    with pytest.raises(ValueError, match="起点"):
        bp.compute_path(px, PANEL, "t")


def test_research_uses_the_same_kernel():
    """回测里的权重就是账本那天会算出的权重。"""
    import inspect
    from src.research.validation import s428_beta_plus_factor_tilt as research
    assert "tilt_targets" in inspect.getsource(research.backtest)


def test_a_missing_calendar_day_does_not_stretch_the_windows():
    """binance_hist 整天缺 41 天(S-429 实测)。缺一天的行被整行拿掉,信号不应改变多少(窗口按自然日)。"""
    px = _prices(trend={"C0": 0.003, "C3": -0.002})
    full = bp.compute_path(px, PANEL, "t")
    holed = bp.compute_path(px.drop(index=pd.date_range("2026-07-01", "2026-07-20")), PANEL, "t")
    a = next(r for r in full if r["arm"] == "momentum_52w_w" and r["d"] == "2026-09-25")["signal"]
    b = next(r for r in holed if r["arm"] == "momentum_52w_w" and r["d"] == "2026-09-25")["signal"]
    assert list(a) == list(b)                 # 同样的排序



# ── S-961(Jazz 12-02「整体升级」):周期口径下的 60 日臂 ────────────────────────────────────────────

def test_60d_arms_start_on_their_own_inception_and_leave_the_old_arms_untouched():
    from src.data.evaluation.house_rules import lookback_problems
    assert lookback_problems(bp.LOOKBACKS_60) == []                       # 全部 ≤ 60 天(180 天是数据门)
    px = _prices(end="2026-12-20", trend={"C0": 0.006, "C7": -0.006})
    rows = bp.compute_path(px, PANEL, "t")
    early = bp.compute_path(px, PANEL, "t", end=pd.Timestamp("2026-12-01"))
    assert not [r for r in early if r["arm"] in bp.ARM_INCEPTION], "起点 12-02 之前一行不写"
    w60 = {r["d"]: r for r in _rows(rows, "momentum_60d_w")}
    assert min(w60) == "2026-12-02" and abs(w60["2026-12-02"]["nav"] - 1.0) < 0.002 and w60["2026-12-02"]["inception"] == "2026-12-02"
    assert set(_rows(rows, "panel_hold_60_m")[0]) == set(w60["2026-12-02"])
    old = {(r["d"], r["arm"]): r["nav"] for r in rows if r["arm"] not in bp.ARM_INCEPTION and r["d"] <= "2026-12-01"}
    assert old == {(r["d"], r["arm"]): r["nav"] for r in early}          # 老四臂一位不变
    s60, s365 = bp.combo_signal_60(px), bp.combo_signal(px)
    d = pd.Timestamp("2026-12-10")
    assert not np.allclose(s60.loc[d].values, s365.loc[d].values)
    assert w60["2026-12-20"]["code_ref"].startswith("S-961")
