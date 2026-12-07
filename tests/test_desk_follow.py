"""第 5 步(12-07 Jazz 签「清单当默认」⇒ 默认开):加密腿 = 风险台 ① 敞口 × BTC / ETH 市值份额,没有生效判断时清单当默认;
REAL_FOLLOWS_DESK=off 退回 X1V;读不到 ⇒ 不出计划。"""
from __future__ import annotations

import asyncio
import datetime as dt
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.execution import desk_follow as DF  # noqa: E402
from src.data.execution import host_plan as HP  # noqa: E402

CORE = {"ok": True, "asof": "2026-12-06", "targets": {"BTC": 0.5, "ETH": 0.0}, "stop_px": {"BTC": 40000.0}, "signal_ref": "x1v_spot_v1"}
MC = {"BTC": 840.0, "ETH": 160.0}


def test_exposure_follows_the_desk_and_todays_call_and_stays_spot():
    row = {"d": "2026-12-05", "weight": 1.0, "exposure": 1.0}
    assert DF.exposure_today(row, None)[0] == 1.0
    assert DF.exposure_today(row, "short")[0] == 0.0 and DF.exposure_today(row, "flat")[0] == 0.0
    e, why = DF.exposure_today({**row, "exposure": 1.3}, "on")
    assert e == 1.0 and "现货" in why                                        # 人工加杠杆偏置在真钱里截到 1
    assert DF.exposure_today({**row, "exposure": -0.3}, None)[0] == 0.0       # 真钱不做空(空单走空票)
    assert DF.exposure_today(None, None)[0] is None


def test_apply_replaces_targets_keeps_stops_and_fails_closed():
    out = DF.apply(CORE, 0.5, "x", MC)
    assert out["targets"] == {"BTC": pytest.approx(0.42), "ETH": pytest.approx(0.08)} and out["stop_px"] == CORE["stop_px"]
    assert out["x1v_targets"] == CORE["targets"] and out["signal_ref"] == DF.SIGNAL_REF and out["targets_source"] == "desk"
    assert DF.apply(CORE, None, "风险台读不到", MC)["ok"] is False
    assert DF.apply(CORE, 0.5, "x", {"BTC": 840.0})["ok"] is False
    assert DF.apply({"ok": False, "why": "收盘没齐"}, 0.5, "x", MC)["why"] == "收盘没齐"


def test_switch_is_off_by_default_and_the_host_plan_only_changes_when_on(monkeypatch):
    async def fake_core(asof):
        return dict(CORE)

    async def fake_halt():
        return False, "miss"

    async def fake_fields(today):
        return {}

    async def fake_tickets(asof):
        return {}

    async def fake_inputs(asof, today):
        return {"d": "2026-12-06", "weight": 1.0, "exposure": 0.0}, "short", MC, ("2026-12-06", True)
    import src.data.execution.portfolio_targets as PT
    monkeypatch.setattr(HP, "plan_core", fake_core)
    monkeypatch.setattr(HP, "read_halt", fake_halt)
    monkeypatch.setattr(HP, "ticket_section", fake_tickets)
    monkeypatch.setattr(PT, "plan_fields_live", fake_fields)
    monkeypatch.setattr(DF, "load_inputs", fake_inputs)
    now = dt.datetime(2026, 12, 7, 0, 40, tzinfo=dt.timezone.utc)
    monkeypatch.setenv(DF.ENV, "off")
    assert asyncio.run(HP.build_host_plan(now))["targets"] == CORE["targets"]              # off:X1V 照旧
    monkeypatch.delenv(DF.ENV, raising=False)                                              # 12-07 起默认开
    p = asyncio.run(HP.build_host_plan(now))
    assert p["targets"] == {"BTC": 0.0, "ETH": 0.0} and p["targets_source"] == "desk"      # 开:跟风险台(今天 ⓪ = short ⇒ 0)


def test_decision_record_says_who_decides_the_crypto_leg(monkeypatch):
    from src.data.execution import decision_record as DR
    t = {"sleeve": "crypto_x1v", "kind": "weight", "target_w": 0.25}
    monkeypatch.setenv(DF.ENV, "off")
    assert "要 Jazz 签" in DR.sleeve_row("2026-12-06", t, None)["why"]
    monkeypatch.delenv(DF.ENV, raising=False)
    r = DR.sleeve_row("2026-12-06", t, None)
    assert "中心风险台" in r["rule"] and "第 5 步已开" in r["why"]
    assert "要 Jazz 签" in DR.sleeve_row("2026-12-06", {"sleeve": "equity", "kind": "weight", "target_w": 0.3}, None)["why"]


def test_checklist_is_the_default_only_when_there_is_no_signed_call():
    row = {"d": "2026-12-07", "weight": 1.0, "exposure": 1.0}
    assert DF.exposure_today(row, None, ("2026-12-06", True))[0] == 0.0                     # 没有判断 + 清单防守 ⇒ 0
    assert DF.exposure_today(row, None, ("2026-12-06", False))[0] == 1.0                    # 清单持有 ⇒ 跟风险台
    assert DF.exposure_today(row, "on", ("2026-12-06", True))[0] == 1.0                     # 签了 on ⇒ 以签的为准
    assert DF.exposure_today(row, None, None)[0] == 1.0                                     # 清单读不到 ⇒ 不当默认
