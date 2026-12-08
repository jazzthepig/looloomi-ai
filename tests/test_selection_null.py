"""② 会不会「挑」(台账 S-975;T-069 的随机本底第一次接线)。

守:① 一个真能看见下周收益的信号,对「同一个力度、同一个底、只把当天信号在币之间打乱」的随机倾斜落在 ≥ 0.95;
② 一个纯噪声信号不会被判成会挑;③ 资金费臂里 BTC / ETH 在每一次随机里都钉在 ① 的权重上;④ 窗口不够 ⇒ 读不到(None,不是 0);
⑤ 证据面只给有本底的账本挂 `vs_random`,取最近一次;⑥ 迁移、写入端、证据面都接上了。
"""
from __future__ import annotations

import pathlib
import re

import numpy as np
import pandas as pd

from src.data.accounting import proof
from src.data.signals import cis_tilt as ct

ROOT = pathlib.Path(__file__).resolve().parents[1]
NAMES = ["BTC", "ETH"] + [f"A{i}" for i in range(10)]


def _panel(seed: int = 3, weeks: int = 40):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-01-06", periods=weeks * 7, freq="D")       # 2025-01-06 是周一
    rets = rng.normal(0.0, 0.02, (len(idx), len(NAMES)))
    px = pd.DataFrame(100 * np.exp(np.cumsum(rets, axis=0)), index=idx, columns=NAMES)
    mc = pd.DataFrame({s: [10.0 if s == "BTC" else 6.0 if s == "ETH" else 1.0] * len(idx) for s in NAMES}, index=idx)
    return px, mc, idx


def _next_week(px: pd.DataFrame, d: pd.Timestamp) -> dict[str, float]:
    e = min(d + pd.Timedelta(days=7), px.index[-1])
    return {s: float(px.loc[e, s] / px.loc[d, s] - 1) for s in px.columns}


def test_a_signal_that_sees_next_week_beats_random_picking():
    px, mc, idx = _panel()
    sig = {d: _next_week(px, d) for d in idx if d.weekday() == 0}
    r = ct.random_tilt_null(px, mc, sig, start=idx[0], end=idx[-1], mode="cis", n=120, seed=1)
    assert r["pct_vs_random"] >= 0.95 and r["actual_excess"] > r["random_p95"]
    assert r["n_rebal"] == len(sig) and r["window"] == [str(idx[0].date()), str(idx[-1].date())]


def test_a_noise_signal_is_not_called_a_picker():
    px, mc, idx = _panel()
    rng = np.random.default_rng(9)
    sig = {d: {s: float(rng.normal()) for s in NAMES} for d in idx if d.weekday() == 0}
    r = ct.random_tilt_null(px, mc, sig, start=idx[0], end=idx[-1], mode="cis", n=200, seed=2)
    assert 0.05 < r["pct_vs_random"] < 0.95, r


def test_the_funding_arm_keeps_btc_and_eth_pinned_in_every_draw():
    w_core = ct.capped_weights({s: (10.0 if s == "BTC" else 6.0 if s == "ETH" else 1.0) for s in NAMES}, 1.0, cap=1.0)
    z = ct.funding_z({s: float(i) for i, s in enumerate(NAMES)}, [s for s in NAMES if s not in ct.FUND_PINNED])
    rng = np.random.default_rng(0)
    for _ in range(20):
        keys = list(z)
        sh = dict(zip(keys, rng.permutation([z[k] for k in keys]).tolist()))
        w = ct.pinned_tilt(w_core, sh)
        assert abs(w["BTC"] - w_core["BTC"]) < 1e-12 and abs(w["ETH"] - w_core["ETH"]) < 1e-12
        assert abs(sum(w.values()) - 1.0) < 1e-9


def test_a_window_too_short_reads_as_unreadable_not_zero():
    px, mc, idx = _panel(weeks=2)
    r = ct.random_tilt_null(px, mc, {}, start=idx[-1], end=idx[-1], n=10)
    assert r["pct_vs_random"] is None and r["n"] == 0
    r = ct.random_tilt_null(px, mc, {}, start=idx[0] - pd.Timedelta(days=3), end=idx[-1], n=10)
    assert r["pct_vs_random"] is None, "起点那天没有面板行 ⇒ 不从别的日子悄悄开始"


def test_the_proof_surface_carries_the_latest_null_for_signal_tilts_only():
    rows = [{"id": "cis_tilt", "layer": "②"}, {"id": "beta_core", "layer": "②"}]
    sel = [{"d": "2026-11-30", "book": "cis_a1_u", "window": "replay", "pct_vs_random": 0.41, "random_p50": 0.0, "random_p95": 0.05,
            "actual_excess": 0.0, "n": 200, "n_rebal": 205, "window_start": "2023-01-02", "window_end": "2026-11-29"},
           {"d": "2026-12-07", "book": "cis_a1_u", "window": "replay", "pct_vs_random": 0.38, "random_p50": 0.0, "random_p95": 0.06,
            "actual_excess": -0.01, "n": 200, "n_rebal": 206, "window_start": "2023-01-02", "window_end": "2026-12-06"}]
    out = proof.attach_vs_random(rows, sel)
    assert out[0]["vs_random"]["replay"]["pct_vs_random"] == 0.38 and out[0]["vs_random"]["forward"] is None
    assert "vs_random" not in out[1]
    assert proof.attach_vs_random(rows, []) == rows
    assert "vs_random" in proof.HOW_TO_READ and "S-975" in proof.HOW_TO_READ["vs_random"]


def test_migration_writer_and_surface_are_wired():
    sql = (ROOT / "migrations/2026-12-07_selection_null.sql").read_text(encoding="utf-8")
    for col in ct.WRITES_COLUMNS["selection_null_weekly"]:
        assert re.search(rf'^\s+"?{col}"?\s', sql, re.M), col
    assert "revoke all on public.selection_null_weekly from anon, authenticated" in sql
    src = (ROOT / "src/data/signals/cis_tilt.py").read_text(encoding="utf-8")
    seg = src[src.index("async def run_once"):]
    assert "await _selection_null_weekly(px, mc, target, jobs)" in seg and "except Exception as e" in seg
    assert ct.SELECTION_N == {"replay": 200, "forward": 500} and ct.SELECTION_SEED == {"cis_a1_u": 975, "fund_a1_u": 976}
    oh = (ROOT / "src/api/routers/ohlcv.py").read_text(encoding="utf-8")
    assert "attach_vs_random(rows, sel)" in oh
