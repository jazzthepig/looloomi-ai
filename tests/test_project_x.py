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


def _wire(monkeypatch, closes_fn, have=()):
    import src.api.store as store
    written, calls = [], []

    async def get_all(tail):
        assert f"book=eq.{fb.PX_BOOK}" in tail                                   # 只读本账
        return list(have)

    async def basket(symbols, frm, cutoff, refresh=True):
        calls.append(refresh)
        return closes_fn(symbols), []

    async def upsert(table, rows, on_conflict):
        assert on_conflict == {"forward_book_nav": "book,arm,d", "forward_book_holdings": "book,arm,as_of,key"}[table]
        assert all(set(r) == set(fb.WRITES_COLUMNS[table]) for r in rows)       # 列 = 表的列,键 = 表的唯一约束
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


# ── T-454 (e):登记里的规则逐条钉住(lane-b 复核指出这些只有实现、没有测试)────────────────

def test_basket_is_s945s_equal_weight_daily_rebalanced_index_on_common_days():
    import importlib.util
    spec = importlib.util.spec_from_file_location("s945", ROOT / "docs" / "research" / "s945_semis_rebound.py")
    s945 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(s945)
    d = pd.bdate_range("2026-11-02", periods=8)
    a = pd.Series([10, 11, 12, 11, 13, 14, 13, 15], index=d, dtype=float)
    b = pd.Series([5, 5, 4, 6, 6, 7, 8, 8], index=d, dtype=float).drop(d[3])     # 一只缺一天 ⇒ 那天不进篮子
    mine = px.basket_index({"A": a, "B": b})
    ref, _ = s945.basket({"A": a, "B": b})
    assert np.allclose(mine.to_numpy(), ref.to_numpy()) and list(mine.index) == list(ref.index) and d[3] not in mine.index
    r = pd.DataFrame({"A": a, "B": b}).dropna().pct_change().iloc[1:].mean(axis=1)
    assert np.allclose(mine.iloc[1:].to_numpy(), (1 + r).cumprod().to_numpy())


def test_one_missing_name_means_wait_not_a_smaller_basket(monkeypatch):
    written, _ = _wire(monkeypatch, lambda syms: {s: (pd.Series(dtype=float) if s == "INTC" else _idx([1.0, 1.1, 1.2])) for s in syms})
    r = asyncio.run(px.run_extra("2026-12-03"))
    assert r["tickets"][0]["state"] == "等数据" and r["tickets"][0]["missing"] == ["INTC"] and not written


def test_no_ticket_days_earn_zero_and_a_later_ticket_sizes_from_the_nav_before_its_entry():
    days = list(pd.bdate_range("2026-11-30", periods=8))
    t1 = {"entry": "2026-12-01", "stop": -0.08, "target": 0.20, "horizon": 10, "risk": 0.05}
    p1 = px.ticket_path(pd.Series([1.0, 1.0, 1.25, 1.25, 1.25, 1.25, 1.25, 1.25], index=days), t1)   # 12-02 碰目标
    t2 = {**t1, "entry": "2026-12-04", "risk": 0.08}                                                 # f = 1.0
    p2 = px.ticket_path(pd.Series([1.0] * 5 + [1.1, 1.1, 1.1], index=days), t2)
    nav = px.z0_nav([p1, p2], days, pd.Timestamp("2026-11-30"))
    assert nav.iloc[0] == 1.0                                                  # 进场之前:现金收益 0
    n0 = 1 + 0.625 * 0.25 - 2 * px.Z0_COST * 0.625                               # 第一张平仓后冻结的净值
    assert abs(nav.loc[pd.Timestamp("2026-12-03")] - n0) < 1e-12
    assert abs(nav.loc[pd.Timestamp("2026-12-07")] - (n0 + 1.0 * n0 * 0.10 - px.Z0_COST * n0)) < 1e-12   # 名义 = f × 进场前净值
    assert abs(nav.loc[pd.Timestamp("2026-12-04")] - (n0 - px.Z0_COST * n0)) < 1e-12   # 第二张进场当天只付进场成本


def test_target_touch_is_scored_in_the_ticket_status(monkeypatch):
    _wire(monkeypatch, lambda syms: {s: _idx([1.0, 1.1, 1.21, 1.0]) for s in syms})
    t = asyncio.run(px.run_extra("2026-12-03"))["tickets"][0]
    assert t["state"] == "target" and t["touched_target"] is True and t["exit_d"] == "2026-12-02"


def test_nothing_after_the_cutoff_is_seen_or_written(monkeypatch):
    written, _ = _wire(monkeypatch, lambda syms: {s: _idx([1.0, 1.01, 1.02, 0.50]) for s in syms})   # 12-03 崩,cutoff 12-02 看不见
    t = asyncio.run(px.run_extra("2026-12-02"))["tickets"][0]
    assert t["state"] == "open"
    assert max(r["d"] for tb, r in written if tb == "forward_book_nav") == "2026-12-02"


def test_the_crypto_leg_is_this_books_px_core_x1_rows_through_the_production_kernel(monkeypatch):
    days = pd.date_range("2026-11-30", "2026-12-10", freq="D")
    have = [{"arm": "PX_CORE_X1", "d": d.date().isoformat(), "nav": 1 + 0.01 * i} for i, d in enumerate(days)]
    have += [{"arm": "CORE_X1V", "d": d.date().isoformat(), "nav": 9.0} for d in days]          # 别的臂的行不许混进来
    bd = days[days.weekday < 5]
    eq = pd.Series(np.linspace(100, 104, len(bd)), index=bd)
    gold = pd.Series(np.linspace(50, 49, len(bd)), index=bd)

    async def legs(cutoff):
        return {"equity": eq, "gold": gold}
    monkeypatch.setattr(fb, "_flex_tradfi_legs", legs)
    written, _ = _wire(monkeypatch, lambda syms: {s: pd.Series(dtype=float) for s in syms}, have=have)
    asyncio.run(px.run_extra("2026-12-10"))
    got = {r["d"]: r["nav"] for tb, r in written if tb == "forward_book_nav" and r["arm"] == px.FLEX_ARM}
    crypto = pd.Series({d: 1 + 0.01 * i for i, d in enumerate(days)})
    ref = px.flex_nav(crypto, eq, gold, pd.Timestamp(fb.PX_START), fb.FLEX_REB_DAYS, fb.COST_CRYPTO)
    assert got and all(abs(got[d.date().isoformat()] - v) < 1e-12 for d, v in ref.items())


def test_a_failing_extra_arm_never_breaks_the_trend_arm(monkeypatch):
    calls = []

    async def trend(cutoff, book, arms, start, rule):
        calls.append(book)
        return {"ok": True, "written": 3}

    async def boom(cutoff):
        raise RuntimeError("upstream exploded")
    monkeypatch.setattr(fb, "_trend_book", trend)
    monkeypatch.setattr(fb, "_px_extra", boom)
    r = asyncio.run(fb.run_project_x("2026-12-05"))
    assert calls == [fb.PX_BOOK] and r["written"] == 3 and r["extra"]["ok"] is False and "RuntimeError" in r["extra"]["why"]
