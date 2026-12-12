"""loop_attempt 与心跳对「上游没到」说同一件事:status = skipped ⇒ refused 带原因(12-12);already_done 仍是 ok。"""
from __future__ import annotations

import asyncio

import src.api.main as M
from src.api.loop_beat import from_result


def _capture(monkeypatch):
    got = []

    async def rec(name, outcome, reason=None, detail=None, writer=None, **k):
        got.append((outcome, reason))

    async def ok(name):
        got.append(("ok", None))

    monkeypatch.setattr(M, "_record_loop_attempt", rec)
    monkeypatch.setattr(M, "_iteration_ok", ok)
    return got


def test_skipped_is_refused_with_its_reason_like_the_heartbeat(monkeypatch):
    got = _capture(monkeypatch)
    r = {"ok": True, "status": "skipped", "why": "12-11 的状态 / 收盘还没齐"}
    asyncio.run(M._iteration_result("_exposure_decision_loop", r))
    assert got == [("refused", "12-11 的状态 / 收盘还没齐")]
    ok, refused, _ = from_result(r)
    assert refused and ok is not None, "心跳那边本来就记拒绝 —— 两处现在一致"


def test_already_done_and_plain_ok_stay_ok(monkeypatch):
    got = _capture(monkeypatch)
    for r in ({"ok": True, "status": "already_done", "why": "已有决定"}, {"ok": True}, {"ok": True, "status": "posted_late"}):
        asyncio.run(M._iteration_result("x", r))
    assert got == [("ok", None)] * 3


def test_failures_are_unchanged(monkeypatch):
    got = _capture(monkeypatch)
    asyncio.run(M._iteration_result("x", {"ok": False, "why": "写失败"}))
    asyncio.run(M._iteration_result("x", {"ok": False, "status": "refused", "why": "冻结"}))
    assert got == [("error", "写失败"), ("refused", "冻结")]
