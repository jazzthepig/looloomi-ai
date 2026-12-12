"""T-045 评估层 rr_matrix:B 的 13 个用例逐个断言(原来返回 (ok, msg),pytest 不会因 False 失败)+ S-496 的三处修正 + T-059 加 3 个零信号 bootstrap 用例(14/15/16 = §Seth-1010c 合并前必补)+ T-069 加 4 个随机组合基准 + outlier 用例(17/18/19/20)。"""
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import tests.rr_matrix_cases as cases
from src.data.evaluation import rr_matrix as rr

_CASES = sorted(n for n in dir(cases) if n.startswith("test_") and callable(getattr(cases, n)))


def test_all_twenty_three_cases_are_wired():
    """B 13 + T-068 3 + T-059 3 + T-069 4 = 23。T-059 = 3 个(原 2 个 + §Seth-1010c 必补的 n=80 iid 大样本覆盖率);T-069 = 4 个(零信号 KS / 埋信号 outlier / EQ 风格不记成信号 / outlier 判定)。"""
    assert len(_CASES) == 23, f"期望 23 用例,实际 {len(_CASES)} = {sorted(_CASES)[-5:]}"
    expected_t059 = {"test_rr_matrix_bootstrap_uses_all_days_20_40",
                     "test_rr_matrix_p_pos_not_binary_n_lt_40",
                     "test_rr_matrix_bootstrap_n80_iid_contains_true_mean"}
    expected_t068 = {"test_rr_matrix_trend_vol_six_cells",
                     "test_rr_matrix_trend_vol_no_lookahead",
                     "test_rr_matrix_vol_cutoffs_are_constants"}
    expected_t069 = {"test_random_baseline_zero_signal_uniform",
                     "test_random_baseline_embedded_signal_outlier",
                     "test_random_baseline_eq_style_not_recorded_as_signal",
                     "test_random_baseline_outlier_flag"}
    missing = (expected_t059 | expected_t068 | expected_t069) - set(_CASES)
    assert not missing, f"缺 T-059/T-068/T-069 用例:{missing}"


@pytest.mark.parametrize("name", _CASES)
def test_lane_b_case(name):
    ok, msg = getattr(cases, name)()
    assert ok, msg


def test_fomc_dates_are_the_decision_days():
    d = set(rr.FOMC_DECISION_DATES)
    assert date(2025, 12, 10) in d and date(2025, 12, 17) not in d
    assert date(2026, 10, 28) in d and date(2026, 11, 4) not in d
    assert date(2026, 12, 9) in d and date(2026, 12, 16) not in d
    assert len(d) == 40


def test_rel_maxdd_uses_the_books_own_window():
    """① 在账本开始之前跌了 60%:账本窗口里的相对回撤不该被那一段拖成 +0.5。"""
    idx = pd.date_range("2025-01-01", periods=300, freq="D")
    bench = pd.Series(np.r_[np.linspace(1, 0.4, 200), np.linspace(0.4, 0.5, 100)], index=idx)
    book = bench.iloc[200:] * 1.0
    df = rr.compute_rr_matrix({"x": book}, bench, None, rr.FOMC_DECISION_DATES, idx[-1], n_bootstrap=50)
    assert abs(df["rel_maxdd"].iloc[0]) < 1e-9


_SNIPPET = """
import json, numpy as np, pandas as pd
from src.data.evaluation import rr_matrix as rr
idx = pd.date_range("2026-01-01", periods=120, freq="D")
rng = np.random.default_rng(0)
bench = pd.Series(np.cumprod(1 + rng.normal(0, 0.02, 120)), index=idx)
book = bench * np.cumprod(1 + rng.normal(0.001, 0.01, 120))
df = rr.compute_rr_matrix({"x": book}, bench, None, rr.FOMC_DECISION_DATES, idx[-1], n_bootstrap=200)
print(json.dumps(df[["cell", "ci_lo", "ci_hi", "p_pos"]].round(12).to_dict("records")))
"""


def test_bootstrap_is_reproducible_across_processes():
    """B 版用 hash() 做种子:字符串 hash 每个进程随机,跨天重算的区间会抖。改 crc32 后两种 PYTHONHASHSEED 结果一致。"""
    root = Path(__file__).resolve().parents[1]
    outs = []
    for seed in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": str(root)}
        r = subprocess.run([sys.executable, "-c", _SNIPPET], cwd=root, env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stderr[-500:]
        outs.append(json.loads(r.stdout.strip().splitlines()[-1]))
    assert outs[0] == outs[1]


def test_rows_for_db_are_strict_json():
    idx = pd.date_range("2026-01-01", periods=60, freq="D")
    bench = pd.Series(np.linspace(1, 1.2, 60), index=idx)
    df = rr.compute_rr_matrix({"x": bench * 1.01}, bench, None, rr.FOMC_DECISION_DATES, idx[-1], n_bootstrap=50)
    rows = rr.rows_for_db(df, idx[-1])
    json.dumps(rows, allow_nan=False)
    assert all(r["d"] == "2026-03-01" for r in rows)


def test_run_once_reads_the_price_features_it_slices_on(monkeypatch):
    """10-16:run_once 只读了 regime 份额,没读 dist_200 / vol_pct_3y ⇒ T-068 的 6 格上线后一行没有。"""
    import asyncio
    import src.data.accounting.registry as reg
    import src.data.style.header as hdr
    import src.api.store as store
    idx = pd.date_range("2026-01-01", periods=120, freq="D")
    bench = pd.Series(np.linspace(1, 1.3, 120), index=idx)
    seen: dict = {}

    async def navs():
        return {"x": bench * np.linspace(1, 1.05, 120)}, None

    async def core(start=None):
        return bench

    async def read_all(table, params):
        seen[table] = params
        rows = []
        for d in idx:
            rows += [{"d": d.date().isoformat(), "entity": "panel", "feature": "dist_200", "value": 0.1},
                     {"d": d.date().isoformat(), "entity": "panel", "feature": "vol_pct_3y", "value": 0.5},
                     {"d": d.date().isoformat(), "entity": "panel", "feature": "regime_coverage_30d", "value": 1.0}]
        return rows

    written: list = []

    async def upsert(table, rows, on_conflict):
        written.extend(rows)
        from types import SimpleNamespace
        return SimpleNamespace(ok=True, why=None)
    monkeypatch.setattr(reg, "load_navs", navs)
    monkeypatch.setattr(reg, "core_nav", core)
    monkeypatch.setattr(hdr, "_read_all", read_all)
    monkeypatch.setattr(store, "supabase_upsert_table", upsert)
    out = asyncio.run(rr.run_once())
    assert out["ok"], out
    feats = seen["state_daily"]["feature"]
    assert rr.STATE_DIST_200_FEATURE in feats and rr.STATE_VOL_PCT_3Y_FEATURE in feats
    assert any(r["cell"] == "trend_vol=UP_MID" for r in written), sorted({r["cell"] for r in written})


# ── S-984:随机组合模拟换了实现(每段不再新建三个 pandas 对象),判据是「和写法最直白的那一版给出同一条净值」 ──
def _reference_simulate(rets, n_positions, weighting, single_name_cap=0.40, market_caps=None, turnover_days=7, rng=None):
    """规格版:按名字抽成员、按名字对齐权重 —— 慢,但每一步都能对着 T-069 的文字读。只在测试里用。"""
    n_cols, n_days = rets.shape[1], len(rets)
    if n_cols == 0 or n_days == 0:
        return pd.Series(dtype=float)
    n_pos = max(1, min(n_positions, n_cols))
    cuts = list(range(0, n_days, turnover_days))
    if cuts[-1] != n_days:
        cuts.append(n_days)
    parts = []
    for start, end in zip(cuts[:-1], cuts[1:]):
        members = rng.choice(rets.columns, size=n_pos, replace=False)
        if weighting == "equal":
            w = pd.Series(1.0 / n_pos, index=members)
        elif weighting == "market_cap":
            if market_caps is None:
                w = pd.Series(1.0 / n_pos, index=members)
            else:
                mc = pd.Series({m: float(market_caps.get(m, 1.0)) for m in members})
                w = (mc / mc.sum()).clip(upper=single_name_cap)
                excess = 1.0 - w.sum()
                if excess > 0 and not w.empty:
                    w = w + excess * (1.0 / n_pos)
            w = pd.Series(1.0 / n_pos, index=members) if w.sum() <= 0 else w / w.sum()
        else:
            raise ValueError(f"unknown weighting: {weighting!r}")
        seg = rets.iloc[start:end].fillna(0.0)
        parts.append(pd.Series(seg.values @ w.reindex(seg.columns).fillna(0.0).values, index=seg.index))
    return (1 + pd.concat(parts).sort_index()).cumprod()


def _random_panel(rng):
    n_days, n_cols = int(rng.integers(1, 160)), int(rng.integers(1, 20))
    x = rng.normal(0.0005, 0.03, (n_days, n_cols))
    if rng.random() < 0.6:
        x[rng.random((n_days, n_cols)) < rng.choice([0.01, 0.1, 0.5])] = np.nan
    if rng.random() < 0.1:
        x[:, int(rng.integers(0, n_cols))] = np.nan
    cols = [f"A{i:02d}" for i in range(n_cols)]
    rets = pd.DataFrame(x, index=pd.date_range("2025-01-01", periods=n_days, freq="D"), columns=cols)
    weighting = "equal" if rng.random() < 0.5 else "market_cap"
    caps = None
    if weighting == "market_cap" and rng.random() < 0.8:
        caps = pd.Series({c: float(np.exp(rng.normal(20, 2))) for c in cols if rng.random() < 0.85}, dtype=float)
        if rng.random() < 0.1 and len(caps):
            caps.iloc[0] = 0.0
    return (rets, int(rng.integers(1, n_cols + 4)), weighting, float(rng.choice([0.05, 0.2, 0.4, 1.0])), caps,
            int(rng.choice([1, 3, 7, 14, 30, 500])))


def test_property_the_fast_simulation_is_the_reference_simulation():
    """300 个随机面板(两种加权、有无市值、缺市值的名字、市值为 0、单币上限咬住 / 不咬、整列缺、持仓数超过列数、
    周期 1 天到比样本还长):同一个种子下,两版净值逐日相差不超过 1e-12,索引相同。
    不要求逐位相同:规格版自己的最后一位取决于那一段有没有缺口(补 0 复不复制 → 内存对齐),量到的最大差是 1.8e-15。"""
    rng = np.random.default_rng(984)
    for case in range(300):
        rets, n_pos, weighting, cap, caps, td = _random_panel(rng)
        seed = int(rng.integers(0, 10**9))
        want = _reference_simulate(rets, n_pos, weighting, cap, caps, td, np.random.default_rng(seed))
        got = rr.simulate_random_portfolio(rets, n_pos, weighting, cap, caps, td, np.random.default_rng(seed))
        assert got.index.equals(want.index), case
        assert np.allclose(got.to_numpy(), want.to_numpy(), rtol=0, atol=1e-12, equal_nan=True), (case, weighting, td)


def test_the_random_draws_are_the_same_draws():
    """换实现不换抽样:同一个种子,基准分布的每一个样本都在 1e-12 以内 —— 已经落库的 p99 与离群判定不因这次改动而变。"""
    rng = np.random.default_rng(7)
    rets = pd.DataFrame(rng.normal(0, 0.02, (200, 24)), index=pd.date_range("2026-01-01", periods=200),
                        columns=[f"A{i:02d}" for i in range(24)])
    fast = rr.compute_random_baseline(rets, 8, "equal", 0.4, None, 14, n_random=60, seed=8888)
    keep = rr.simulate_random_portfolio
    rr.simulate_random_portfolio = _reference_simulate
    try:
        ref = rr.compute_random_baseline(rets, 8, "equal", 0.4, None, 14, n_random=60, seed=8888)
    finally:
        rr.simulate_random_portfolio = keep
    assert np.allclose(fast["distribution"], ref["distribution"], rtol=0, atol=1e-12)
    assert abs(fast["p99"] - ref["p99"]) < 1e-12 and fast["n_valid"] == ref["n_valid"] == 60


def test_empty_unknown_and_duplicate_inputs():
    one = np.random.default_rng(1)
    assert rr.simulate_random_portfolio(pd.DataFrame(), 3, "equal", rng=one).empty
    assert rr.simulate_random_portfolio(pd.DataFrame(columns=["A", "B"], dtype=float), 3, "equal", rng=one).empty
    with pytest.raises(ValueError):
        rr.simulate_random_portfolio(pd.DataFrame({"A": [0.1, 0.2]}), 1, "by_vibes", rng=one)
    dup = pd.DataFrame([[0.01, 0.02], [0.0, 0.01]], columns=["A", "A"])
    with pytest.raises(ValueError, match="重复"):          # 以前:有时抛错,有时两列都按满权重算(权重和 > 1)
        rr.simulate_random_portfolio(dup, 1, "equal", rng=one)
