"""S-1005:到期的资产流预测要真的结算进去 —— 库对「要插入的行」先查非空,只带主键和结果去 upsert 会整批被拒。"""
from __future__ import annotations

import asyncio
import datetime as dt
from types import SimpleNamespace

import src.api.store as store
import src.data.state.asset_flow_forecast as AF
import src.data.style.header as hdr
import src.data.vector.market_state_writer as msw

NOW = dt.datetime(2026, 12, 11, 9, 0, tzinfo=dt.timezone.utc)
NOT_NULL = ("d", "symbol", "model", "pred", "code_ref")          # 库里这张表的非空列(12-11 实测)


def _row(d, sym):
    return {"d": d, "symbol": sym, "model": AF.MODEL, "pred": 0.01, "pct": 0.5, "n_train": 1000, "x30": None,
            "code_ref": "ref", "settled_at": None, "created_at": "2026-11-09T02:00:00+00:00"}


def _world(monkeypatch, *, db_accepts=True, view=None):
    pend = [_row("2026-11-09", s) for s in ("AAA", "BBB", "CCC")] + [_row("2026-12-07", "AAA")]
    view = {"AAA": 0.05, "BBB": -0.02} if view is None else view      # CCC 的结果还没出来
    ups: list[list[dict]] = []

    async def read_all(table, params):
        if table == AF.TABLE and params.get("x30") == "is.null":
            cols = [c.strip() for c in params["select"].split(",")]
            return [dict(r) if cols == ["*"] else {c: r[c] for c in cols} for r in pend]
        if table == "asset_flow_daily":
            return [{"symbol": s, "x30": x} for s, x in view.items()] if params["d"] == "eq.2026-11-09" else []
        if table == AF.TABLE:                                         # 已经预测过的周一:全都有,这一轮不用再预测
            return [{"d": d} for d in AF.mondays_due("2026-12-07", set())]
        raise AssertionError((table, params))

    async def sb_get(table, params):
        return SimpleNamespace(ok=True, rows=[{"d": "2026-12-07"}], reason="")

    async def upsert(table, rows, on_conflict=None):
        assert table == AF.TABLE and on_conflict == "d,symbol,model"
        if not db_accepts or any(r.get(k) is None for r in rows for k in NOT_NULL):
            return False                                              # 和库一样:要插入的行缺非空列 ⇒ 整批拒
        ups.append(rows)
        return True

    monkeypatch.setattr(hdr, "_read_all", read_all)
    monkeypatch.setattr(msw, "_sb_get", sb_get)
    monkeypatch.setattr(store, "supabase_upsert_table", upsert)
    return asyncio.run(AF.run_once(NOW)), ups


def test_due_forecasts_are_settled_with_rows_the_database_will_accept(monkeypatch):
    r, ups = _world(monkeypatch)
    assert r["ok"] and r["settled"] == 2, r
    assert len(ups) == 1 and {x["symbol"]: x["x30"] for x in ups[0]} == {"AAA": 0.05, "BBB": -0.02}
    assert all(x["d"] == "2026-11-09" and x["settled_at"] == NOW.isoformat() and x["pred"] == 0.01 and x["code_ref"] == "ref" for x in ups[0])


def test_what_is_not_due_or_has_no_outcome_yet_is_left_alone(monkeypatch):
    r, ups = _world(monkeypatch, view={})
    assert r["ok"] and r["settled"] == 0 and ups == [], "结果还没出来不是失败"


def test_a_settlement_the_database_rejects_is_not_ok(monkeypatch):
    r, ups = _world(monkeypatch, db_accepts=False)
    assert not r["ok"] and r["settled"] == 0 and "2026-11-09" in r["why"] and ups == []
