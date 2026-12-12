"""前向记录的「停了」按表的日期口径判(12-12):打标日表 1 天就算停,收盘日表多容 1 天。

7 天里 `_forward_record_loop` 5 次 error,全是 04:2x UTC 的「depth-divergence 停了」—— 那张表的 d 是收盘日,
要等上游收盘落库(常在次日上午)才写,凌晨看天然是「前天」;同一天 10:43 之前就自己写上了。每天一条假警报会教人忽略真警报。
"""
import asyncio

import src.data.signals.forward_record_keeper as frk


def _run(monkeypatch, ages):
    async def days_since(table, col):
        return ages[table]

    pages = []

    async def page(table, msg):
        pages.append(table)

    monkeypatch.setattr(frk, "_days_since", days_since)
    monkeypatch.setattr(frk, "_page", page)
    res = asyncio.run(frk.check_book_continuity())
    return {r["table"]: r["status"] for r in res}, pages


def test_closed_day_table_gets_one_more_day_marked_day_table_does_not(monkeypatch):
    st, pages = _run(monkeypatch, {"beta_core_nav": 1, "depth_divergence_log": 2})
    assert st == {"beta_core_nav": "ok", "depth_divergence_log": "ok"} and pages == []
    st, pages = _run(monkeypatch, {"beta_core_nav": 2, "depth_divergence_log": 3})
    assert st == {"beta_core_nav": "stalled", "depth_divergence_log": "stalled"}
    assert sorted(pages) == ["beta_core_nav", "depth_divergence_log"]


def test_unreadable_is_unknown_never_ok(monkeypatch):
    st, pages = _run(monkeypatch, {"beta_core_nav": None, "depth_divergence_log": None})
    assert set(st.values()) == {"unknown"} and pages == []


def test_the_tolerance_only_widens_for_closed_day_tables():
    assert frk.MAX_SILENT_DAYS == 1
    assert frk.MAX_SILENT_DAYS_BY_TABLE == {"depth_divergence_log": 2}
