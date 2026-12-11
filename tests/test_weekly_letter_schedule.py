"""周信的调度(12-11):该有的那封一定在、不重写;自动生成的坟场段说「还没补」;第 2 段不再印近邻基率。"""
from __future__ import annotations

import asyncio
import datetime as dt
import inspect

import src.api.main as M
import src.api.store as store
import src.data.ops.weekly_letter as wl
import src.data.style.header as hdr

UTC = dt.timezone.utc


def test_due_week_end_is_the_latest_sunday_whose_monday_one_am_has_passed():
    t = dt.datetime(2026, 11, 29, 0, 30, tzinfo=UTC)
    while t < dt.datetime(2026, 12, 21, tzinfo=UTC):
        we = dt.date.fromisoformat(wl.due_week_end(t))
        assert we.weekday() == 6, (t, we)
        due_at = dt.datetime.combine(we + dt.timedelta(days=1), dt.time(1, 0), UTC)
        assert due_at <= t < due_at + dt.timedelta(days=7), (t, we)
        t += dt.timedelta(minutes=37)


def test_the_boundary_hours():
    assert wl.due_week_end(dt.datetime(2026, 12, 14, 0, 59, tzinfo=UTC)) == "2026-12-06"     # 周一 00:59:还是上上周日
    assert wl.due_week_end(dt.datetime(2026, 12, 14, 1, 0, tzinfo=UTC)) == "2026-12-13"      # 周一 01:00:上周日
    assert wl.due_week_end(dt.datetime(2026, 12, 13, 23, 0, tzinfo=UTC)) == "2026-12-06"     # 周日晚上:这一周还没过完


def _fakes(monkeypatch, have):
    built, ups = [], []

    async def read_all(table, params):
        assert table == wl.TABLE
        return [{"week_end": params["week_end"][3:]}] if have else []

    async def build(we, graveyard=None, note=""):
        built.append((we, graveyard, note))
        return {"ok": True, "data": {"unreadable": []}}

    monkeypatch.setattr(hdr, "_read_all", read_all)
    monkeypatch.setattr(wl, "build", build)
    return built


def test_a_due_letter_is_built_once_and_its_graveyard_is_marked_unfilled(monkeypatch):
    now = dt.datetime(2026, 12, 11, 17, 0, tzinfo=UTC)
    built = _fakes(monkeypatch, have=False)
    r = asyncio.run(wl.run_once(now))
    assert r["ok"] and r["week_end"] == "2026-12-06" and built == [("2026-12-06", None, wl.AUTO_NOTE)]
    built = _fakes(monkeypatch, have=True)
    r = asyncio.run(wl.run_once(now))
    assert r["status"] == "already_done" and built == []


def test_unfilled_is_not_the_same_as_nothing_refuted():
    args = ("2026-12-06", {"ok": False, "why": "x"}, None, [], {}, {})
    assert "还没补" in wl.compose(*args, None) and "没有新的否定" not in wl.compose(*args, None)
    assert "没有新的否定" in wl.compose(*args, []) and "- 证伪了 X" in wl.compose(*args, ["证伪了 X"])


def test_the_decision_table_no_longer_prints_neighbour_base_rates():
    d = [{"d": "2026-12-01", "rule_exposure": 1.0, "probs": {"down": .2, "flat": .5, "up": .3}, "bucket": "up|RISK_ON", "n_bucket": 99,
          "inputs": {"probs_knn": {"down": .9, "flat": .05, "up": .05}}}]
    md = wl.compose("2026-12-06", {"ok": False, "why": "x"}, None, d, {}, {}, [])
    sec = md.split("## 2")[1].split("\n## ")[0]
    assert "近邻" not in sec and "90%" not in sec and "20%/50%/30%" in sec


def test_the_loop_is_scheduled():
    src = inspect.getsource(M)
    assert "_weekly_letter_loop()" in src and "weekly_letter import run_once" in src
