"""③ 的默认形态(Jazz 11-30「没有主观选择前按 CIS select」):纸面前向 book `cis_default` —— 清单与 S-928 D1 逐字同式、只写本账、只追加。"""
from __future__ import annotations

import asyncio
import datetime as dt
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.universe import cis_default as cd  # noqa: E402
from src.data.universe import forward_books as fb  # noqa: E402
from src.data.universe import project_x as px  # noqa: E402


def _s928():
    spec = importlib.util.spec_from_file_location("s928", ROOT / "docs" / "research" / "s928_bear_playbook.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _synthetic(seed=7, start="2024-01-01", end="2026-12-20"):
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    close = pd.Series(100 * np.exp(np.cumsum(0.0005 + 0.03 * rng.standard_normal(len(days)))), index=days)
    stable = {d.date(): float(np.sin(i / 70)) for i, d in enumerate(days)}
    taker = {d.date(): 0.5 + 0.03 * float(np.cos(i / 40)) for i, d in enumerate(days)}
    return close, stable, taker


def test_the_checklist_is_s928_d1_word_for_word():
    P = _s928()
    close, stable, taker = _synthetic()
    mine = cd.chk_weekly(close, stable, taker)
    ref = P.weekly_states([d.date() for d in close.index], {d.date(): float(v) for d, v in close.items()}, stable, taker, {}, "D1")
    assert [mine[k]["defend"] for k in sorted(mine)] == [ref[k.date()]["defend"] for k in sorted(mine)]
    assert any(v["defend"] for v in mine.values()) and not all(v["defend"] for v in mine.values() if v["ready"])
    pos = cd.chk_position(close.index, mine)
    ref_pos = P.daily_defend([d.date() for d in close.index], ref)
    assert all((pos.loc[d] == 0.0) == ref_pos[d.date()] for d in close.index)


def test_defense_starts_the_day_after_the_sunday_and_the_leg_is_flat_meanwhile():
    close, stable, taker = _synthetic()
    wk = cd.chk_weekly(close, stable, taker)
    sun = next(d for d in sorted(wk) if wk[d]["defend"])
    pos = cd.chk_position(close.index, wk)
    assert pos.loc[sun] == 1.0 and pos.loc[sun + pd.Timedelta(days=1)] == 0.0
    nav = cd.leg_nav(close, pos)
    off = pos[pos == 0].index
    run = off[: next((i for i in range(1, len(off)) if (off[i] - off[i - 1]).days > 1), len(off))]
    assert len(run) > 2 and np.allclose(nav.loc[run[1:]].to_numpy(), nav.loc[run[1]])
    assert abs(nav.loc[run[0]] / nav.loc[run[0] - pd.Timedelta(days=1)] - (1 - cd.SWITCH)) < 1e-12   # 离场那天只付 10bp


class _W:
    ok = True
    why = None


def _wire(monkeypatch, cis, feats, eq, gold):
    import src.api.store as store
    written = []

    async def get_all(tail):
        if tail.startswith("forward_book_nav"):
            assert f"book=eq.{cd.BOOK}" in tail or f"book=eq.{cd.ZERO_BOOK}" in tail      # S-968:⓪ 的两条腿另一本
            return []
        if tail.startswith("cis_tilt_daily"):
            assert f"arm=eq.{cd.CIS_ARM}" in tail
            return [{"d": d.date().isoformat(), "nav": float(v)} for d, v in cis.items()]
        if tail.startswith("state_daily"):
            return feats
        if tail.startswith("allocation_nav_daily"):                     # 12-06 第 5 步孪生:风险台纸面 NAV
            return [{"d": d.date().isoformat(), "nav": 1.0 + 0.001 * i} for i, d in enumerate(cis.index) if d >= pd.Timestamp(cd.START)]
        if tail.startswith("multiplier_daily"):
            assert f"arm=eq.{cd.CORE_ARM}" in tail
            return [{"d": d.date().isoformat(), "nav": float(v) * 1.01} for d, v in cis.items()]
        raise AssertionError(tail)

    async def legs(cutoff):
        return {"equity": eq, "gold": gold}

    async def upsert(table, rows, on_conflict):
        assert on_conflict == {"forward_book_nav": "book,arm,d", "forward_book_holdings": "book,arm,as_of,key"}[table]
        assert all(set(r) == set(fb.WRITES_COLUMNS[table]) and r["book"] in (cd.BOOK, cd.ZERO_BOOK) for r in rows)
        written.extend((table, r) for r in rows)
        return _W()
    async def calls():
        return [{"id": 1, "at": "2026-12-03T08:00:00+00:00", "state": "off", "effective_d": "2026-12-03",
                 "expires_at": "2026-12-08T00:00:00+00:00"}]
    monkeypatch.setattr(fb, "_get_all", get_all)
    monkeypatch.setattr(fb, "_flex_tradfi_legs", legs)
    monkeypatch.setattr(cd, "_calls", calls)
    monkeypatch.setattr(store, "supabase_upsert_table", upsert)
    return written


def test_waits_before_start_and_without_a_cis_leg(monkeypatch):
    assert asyncio.run(cd.run_cis_default(cd.START))["waiting"]
    close, stable, taker = _synthetic(end="2026-11-20")
    bd = close.index[close.index.weekday < 5]
    written = _wire(monkeypatch, close, [], pd.Series(1.0, index=bd), pd.Series(1.0, index=bd))
    assert "waiting" in asyncio.run(cd.run_cis_default("2026-12-05")) and not written


def test_writes_both_arms_append_only_and_the_weekly_checklist(monkeypatch):
    close, stable, taker = _synthetic()
    feats = [{"d": d.isoformat(), "feature": "stable_supply_30d", "value": v} for d, v in stable.items()]
    feats += [{"d": d.isoformat(), "feature": "taker_buy_share_30d", "value": v} for d, v in taker.items()]
    bd = close.index[close.index.weekday < 5]
    eq = pd.Series(np.linspace(100, 110, len(bd)), index=bd)
    gold = pd.Series(np.linspace(50, 52, len(bd)), index=bd)
    written = _wire(monkeypatch, close, feats, eq, gold)
    r = asyncio.run(cd.run_cis_default("2026-12-15"))
    assert r["ok"] and r["checklist"]["state"] in ("防守", "持有")
    nav = {(row["arm"], row["d"]): row["nav"] for t, row in written if t == "forward_book_nav" and row["book"] == cd.BOOK}
    zero = {(row["arm"], row["d"]): row["nav"] for t, row in written if t == "forward_book_nav" and row["book"] == cd.ZERO_BOOK}
    # S-968:⓪ 的两条只有加密腿的臂,START = 1;Jazz 12-03 的 off 从 12-04 起把 ① 换成现金,清单臂 = ① 清单腿重定基
    assert {a for a, _ in zero} == {cd.ARM_ZERO_CHK, cd.ARM_ZERO_JAZZ} and min(d for _, d in zero) == cd.START
    assert zero[(cd.ARM_ZERO_CHK, cd.START)] == 1.0 and zero[(cd.ARM_ZERO_JAZZ, cd.START)] == 1.0
    zj = [zero[(cd.ARM_ZERO_JAZZ, d)] for d in ("2026-12-04", "2026-12-05", "2026-12-06")]
    assert zj[1] == zj[2] and zero[(cd.ARM_ZERO_JAZZ, "2026-12-03")] == pytest.approx(close.loc["2026-12-03"] / close.loc[cd.START])
    assert min(d for _, d in nav) == cd.START and max(d for _, d in nav) <= "2026-12-15"
    c = close[close.index <= pd.Timestamp("2026-12-15")]
    from src.data.universe import flex_alloc as fa
    ref, _ = fa.dynamic_mix_nav({"crypto": c, "equity": eq, "gold": gold}, lambda h, d: fa.rb_weights(h, dict(fa.BASE_T25)),
                                reb=fb.FLEX_REB_DAYS, cost=fb.COST_CRYPTO, start=pd.Timestamp(cd.START))   # 配比 = 生产 RB_T25,不是固定 T25
    assert all(abs(nav[(cd.ARM_HOLD, d.date().isoformat())] - v) < 1e-12 for d, v in ref.items() if d <= pd.Timestamp("2026-12-15"))
    assert {a for a, _ in nav} == {cd.ARM_HOLD, cd.ARM_CHK, cd.ARM_Z0, cd.ARM_CORE, cd.ARM_CORE_CHK, cd.ARM_DESK}   # 基准臂、清单臂、第 5 步孪生
    assert max(d for a, d in nav if a == cd.ARM_DESK) <= "2026-12-14"                            # 风险台只用已冻结的(cutoff − 1)
    assert {h['arm'] for t_, h in written if t_ == 'forward_book_holdings'} == {cd.ARM_CHK, cd.ARM_CORE_CHK} and cd.CHECKLIST_ARM == cd.ARM_CORE_CHK
    z0 = {d: v for (a, d), v in nav.items() if a == cd.ARM_Z0}
    hold = {d: v for (a, d), v in nav.items() if a == cd.ARM_HOLD}
    assert z0["2026-12-03"] == hold["2026-12-03"] and z0["2026-12-07"] != hold["2026-12-07"]   # 12-03 的 off 从 12-04 起才作用到加密腿
    holds = [row for t, row in written if t == "forward_book_holdings"]
    assert holds and all(pd.Timestamp(h["as_of"]).weekday() == 6 and h["weight"] in (0.0, 1.0) and h["key"] == "crypto_leg" for h in holds)


def test_jazz_call_governs_the_crypto_leg_from_the_next_day_and_expires():
    idx = pd.date_range("2026-12-01", "2026-12-12", freq="D")
    calls = [{"id": 1, "at": "2026-12-03T08:00:00+00:00", "state": "flat", "effective_d": "2026-12-03", "expires_at": "2026-12-08T00:00:00+00:00"},
             {"id": 2, "at": "2026-12-10T08:00:00+00:00", "state": "on", "effective_d": "2026-12-10", "expires_at": "2026-12-20T00:00:00+00:00"}]
    pos = cd.call_position(idx, calls)
    out = [d.date().isoformat() for d in idx if pos.loc[d] == 0.0]
    assert out == ["2026-12-04", "2026-12-05", "2026-12-06", "2026-12-07"]      # 12-03 判 ⇒ 12-04 起;12-07 那天管的判断到期在 12-08 00:00 前
    assert (cd.call_position(idx, []) == 1.0).all()                             # 没有判断 ⇒ 系统默认 = 持有 CIS select


def test_the_default_book_uses_the_production_rb_weights_not_fixed_t25():
    """12-01(Jazz「按照我们的系统和矢量配比不可能这么差」):这本账开账前写的是固定 T25,把系统的配比拿掉了。钉住:配比 = RBv2。"""
    import inspect
    src = inspect.getsource(cd.run_cis_default) + inspect.getsource(cd.rb_nav)
    assert "rb_weights" in src and "px.flex_nav" not in src
