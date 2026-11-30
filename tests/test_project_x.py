"""Project X(Jazz 11-30)的另外两条臂:组合臂 PX_T25_X1 与 ⓪ 票臂 PX_Z0 —— 纯函数钉住口径;生产规则一条不碰。"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.universe import flex_alloc as fa  # noqa: E402
from src.data.universe import forward_books as fb  # noqa: E402
from src.data.universe import project_x as px  # noqa: E402


def _idx(values, start="2026-11-30"):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype=float)


def test_the_first_ticket_is_jazzs_call_sized_from_its_stop():
    t = px.Z0_TICKETS[0]
    assert t["id"] == "PX-Z0-20261130-SEMI" and "半导体" in t["quote"] and t["entry"] == fb.PX_START
    assert all(x["signed"].startswith("Jazz") for x in px.Z0_TICKETS)          # ⓪ 票只能是 Jazz 签过的
    assert (t["stop"], t["target"], t["horizon"], t["risk"]) == (-0.08, 0.20, 10, 0.05)
    assert abs(px.notional_fraction(t) - 0.625) < 1e-12                       # 名义 = 风险 ÷ |认错线|
    assert px.notional_fraction({**t, "risk": 0.5}) == px.Z0_NOTIONAL_CAP       # 上限
    assert set(t["basket"]) == set(px.SEMI13) and len(px.SEMI13) == 13


def test_ticket_exits_on_stop_target_or_horizon_whichever_comes_first():
    t = {"entry": "2026-11-30", "stop": -0.08, "target": 0.20, "horizon": 10, "risk": 0.05}
    stop = px.ticket_path(_idx([1.0, 1.02, 0.95, 0.91, 1.5]), t)
    assert stop["reason"] == "stop" and stop["exit_d"] == pd.Timestamp("2026-12-03") and not stop["touched_target"]
    tgt = px.ticket_path(_idx([1.0, 1.1, 1.21, 0.5]), t)
    assert tgt["reason"] == "target" and tgt["touched_target"] and len(tgt["cum"]) == 2
    hz = px.ticket_path(_idx([1.0] + [1.01] * 12), t)
    assert hz["reason"] == "horizon" and len(hz["cum"]) == 10
    opn = px.ticket_path(_idx([1.0, 1.03]), t)
    assert opn["reason"] == "open" and opn["exit_d"] is None
    assert px.ticket_path(_idx([1.0, 1.1], start="2026-11-20"), t) is None           # 数据停在进场日之前 ⇒ 等


def test_account_nav_uses_the_stop_sized_notional_and_freezes_after_exit():
    t = {"entry": "2026-11-30", "stop": -0.08, "target": 0.20, "horizon": 10, "risk": 0.05}
    idx = _idx([1.0, 1.1, 1.25, 1.0, 0.8])                                    # 第二天收盘 +25% ⇒ 碰目标平仓
    p = px.ticket_path(idx, t)
    nav = px.z0_nav([p], list(idx.index), pd.Timestamp("2026-11-30"))
    f, c = 0.625, px.Z0_COST
    assert abs(nav.iloc[0] - (1 - c * f)) < 1e-12                               # 进场那天只付进场成本
    assert abs(nav.iloc[1] - (1 + f * 0.10 - c * f)) < 1e-12
    assert abs(nav.iloc[2] - (1 + f * 0.25 - 2 * c * f)) < 1e-12                # 平仓那天:盈亏 + 进出两次成本
    assert nav.iloc[3] == nav.iloc[2] == nav.iloc[4]                            # 平仓后冻结,篮子再跌也不关事


def test_flex_arm_is_the_production_kernel_with_constant_t25_weights():
    days = pd.date_range("2026-11-30", "2027-03-31", freq="D")
    bd = days[days.weekday < 5]
    rng = np.random.default_rng(7)
    crypto = pd.Series(np.exp(np.cumsum(0.03 * rng.standard_normal(len(days)))), index=days)
    eq = pd.Series(np.exp(np.cumsum(0.01 * rng.standard_normal(len(bd)))), index=bd)
    gold = pd.Series(np.exp(np.cumsum(0.008 * rng.standard_normal(len(bd)))), index=bd)
    nav = px.flex_nav(crypto, eq, gold, pd.Timestamp("2026-11-30"), fb.FLEX_REB_DAYS, fb.COST_CRYPTO)
    ref, log = fa.dynamic_mix_nav({"crypto": crypto, "equity": eq, "gold": gold}, lambda h, d: dict(fa.BASE_T25),
                                  reb=fb.FLEX_REB_DAYS, cost=fb.COST_CRYPTO, start=pd.Timestamp("2026-11-30"))
    assert np.allclose(nav.to_numpy(), ref.to_numpy())
    assert all(abs(r["crypto"] - 0.30) < 1e-12 and abs(r["equity"] - 0.30) < 1e-12 and abs(r["gold"] - 0.20) < 1e-12 for r in log)


def test_rows_are_append_only():
    nav = _idx([1.0, 1.01, 1.02, 1.03])
    rows = px.append_rows("project_x", "PX_Z0", nav, "2026-12-01", "2026-11-30", "r", "2026-12-02")
    assert [r["d"] for r in rows] == ["2026-12-02"]                             # 写过的不改,cutoff 之后的不写


class _W:
    ok = True
    why = None


def _wire(monkeypatch, closes_fn):
    import src.api.store as store
    written, calls = [], []

    async def get_all(tail):
        return []

    async def basket(symbols, frm, cutoff, refresh=True):
        calls.append(refresh)
        return closes_fn(symbols), []

    async def upsert(table, rows, on_conflict):
        written.extend((table, r) for r in rows)
        return _W()
    monkeypatch.setattr(fb, "_get_all", get_all)
    monkeypatch.setattr(px, "_basket_closes", basket)
    monkeypatch.setattr(store, "supabase_upsert_table", upsert)
    return written, calls


def test_run_extra_waits_before_start_and_names_what_it_waits_for(monkeypatch):
    assert asyncio.run(px.run_extra(fb.PX_START))["waiting"]
    written, _ = _wire(monkeypatch, lambda syms: {s: pd.Series(dtype=float) for s in syms})
    r = asyncio.run(px.run_extra("2026-12-05"))
    assert r["ok"] and r["nav_written"] == 0 and r["tickets"][0]["state"] == "等数据"
    assert set(r["tickets"][0]["missing"]) == set(px.SEMI13) and not written
    assert any("PX_CORE_X1" in n for n in r["notes"])                           # 组合臂:加密腿还没前向行 ⇒ 说出来,不算故障
    written, _ = _wire(monkeypatch, lambda syms: {s: _idx([1.0, 1.0], start="2026-11-20") for s in syms})
    assert asyncio.run(px.run_extra("2026-12-05"))["tickets"][0]["state"] == "等进场收盘"


def test_run_extra_writes_only_project_x_rows_and_stops_refetching_once_closed(monkeypatch):
    path = [1.0, 0.99, 0.90, 0.95]                                               # 第二天收盘 −10% ⇒ 认错线平仓
    written, calls = _wire(monkeypatch, lambda syms: {s: _idx(path) for s in syms})
    r = asyncio.run(px.run_extra("2026-12-03"))
    t = r["tickets"][0]
    assert t["state"] == "stop" and t["exit_d"] == "2026-12-02" and not t["touched_target"]
    assert calls == [False]                                                      # 已平仓 ⇒ 不再去补最新收盘
    assert all(row.get("book") == fb.PX_BOOK for _, row in written)
    nav = {row["d"]: row["nav"] for tb, row in written if tb == "forward_book_nav" and row["arm"] == px.Z0_ARM}
    assert sorted(nav) == ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"]
    assert abs(nav["2026-12-02"] - (1 + 0.625 * -0.10 - 2 * px.Z0_COST * 0.625)) < 1e-9
    assert nav["2026-12-03"] == nav["2026-12-02"]
    held = sorted(row["as_of"] for tb, row in written if tb == "forward_book_holdings")
    assert held == ["2026-11-30", "2026-12-01"]                                  # 持仓只记开着的日子(收盘定)
    _, calls = _wire(monkeypatch, lambda syms: {s: _idx(path[:2]) for s in syms})
    asyncio.run(px.run_extra("2026-12-03"))
    assert calls == [False, True]                                                # 还开着 ⇒ 才去补
