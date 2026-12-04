"""系统子账(Jazz 12-04「留在主账户,系统按固定额度下单」;12-03 的 $1,567 是主动交易的本金):
系统现金只随系统袖子的成交变;代币只认系统的;手动 = 账户 − 系统;资本与 R-v2 计划都从子账取,不从账户总额取。"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.accounting import system_account as SA  # noqa: E402
from src.data.execution import portfolio_targets as PT  # noqa: E402
from src.data.execution import ticket_plan as TP  # noqa: E402


def test_cash_moves_only_with_system_fills():
    fills = [{"sleeve": "t25_legs_live", "symbol": "XAUT0", "side": "buy", "notional": 50.0, "fee": 0.05},
             {"sleeve": "manual", "symbol": "IONQ", "side": "buy", "notional": 999.0, "fee": 1.0},       # 不是系统袖子
             {"sleeve": "r_v2_live", "symbol": "SOL", "side": "buy", "notional": 20.0, "qty": 0.2, "fee": 0.01},
             {"sleeve": "r_v2_live", "symbol": "SOL", "side": "sell", "notional": 22.0, "qty": 0.2, "fee": 0.01}]
    cash, pos, n = SA.cash_after(fills, 100.0)
    assert cash == pytest.approx(100 - 50.05 - 20.01 + 21.99) and pos == {} and n == 3


def test_day_row_counts_only_system_tokens_and_splits_manual():
    live = {"equity_usd": 2972.6, "spot_usd": {"SPYX": 141.26, "XAUT0": 110.96, "IONQX": 30.0}}
    prev = {"equity_usd": 459.7852, "nav": 0.72907408}
    r = SA.day_row("2026-12-03", live, SA.BASE_CASH, {}, {}, prev, 0)
    assert r["equity_usd"] == pytest.approx(SA.BASE_CASH + 141.26 + 110.96, abs=1e-3)
    assert r["manual_equity_usd"] == pytest.approx(2972.6 - r["equity_usd"], abs=1e-3)
    assert "IONQX" in r["note"] and abs(r["ret"]) < 0.02                      # 不再是 +202%
    assert set(r) <= set(SA.WRITES_COLUMNS["system_account_daily"])
    assert SA.day_row("2026-12-03", {}, 1.0, {}, {}, prev, 0) is None         # 快照读不到 ⇒ 不写
    assert SA.day_row("2026-12-03", live, 1.0, {"SOL": 1.0}, {}, prev, 1) is None   # 永续读不到收盘 ⇒ 不写


def test_capital_comes_from_the_system_ledger_not_the_account():
    cap, flow, src = PT.system_capital({"d": "2026-12-03", "equity_usd": 463.47}, "2026-12-04")
    assert cap == 463.47 and flow is False and "系统子账" in src
    cap, _, src = PT.system_capital(None, "2026-12-04")
    assert cap == round(SA.BASE_EQUITY, 2) and "读不到" in src
    assert SA.SYSTEM_FLOWS == {}                                               # Jazz 12-04:12-03 的入金不是系统的


def test_resolve_capital_switches_to_the_ledger_after_the_split(monkeypatch):
    async def fake_latest(d):
        return {"d": "2026-12-03", "equity_usd": 470.0}
    monkeypatch.setattr(SA, "latest_equity", fake_latest)
    cap, flow, _ = asyncio.run(PT.resolve_capital("2026-12-04"))
    assert cap == 470.0 and flow is False


def test_ticket_plan_scales_to_system_capital_and_only_shrinks():
    plan = {"risk_frac": 0.0075, "gross_cap_frac": 0.8, "crypto_gross_cap_frac": 0.9, "enter": [1]}
    out = TP.scale_to_system(plan, 466.0, 2998.94)                             # 主机按 min(2998.94, 1000) = 1000 记
    s = out["system_capital"]["scale"]
    assert s == pytest.approx(0.466) and out["risk_frac"] == pytest.approx(0.0075 * 0.466, rel=1e-4)
    assert out["gross_cap_frac"] == pytest.approx(0.8 * 0.466, rel=1e-4)
    assert TP.scale_to_system(plan, 5000.0, 2998.94)["risk_frac"] == 0.0075      # 只缩不放
    assert TP.scale_to_system(plan, 466.0, None)["system_capital"]["host_equity_basis_usd"] == TP.HOST_TICKETS_EQUITY_CAP


def test_wiring():
    main = (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    assert "from src.data.accounting.system_account import run_once" in main
    assert "scale_to_system(plan" in (ROOT / "src/data/execution/ticket_plan.py").read_text(encoding="utf-8")


def test_loader_scales_after_the_split_and_fails_closed_when_capital_is_unreadable(monkeypatch):
    import src.data.style.header as hdr
    asof = "2026-12-03"

    def make(fail_capital: bool):
        async def fake(table, params):
            if table == "r_tickets_paper":
                return [{"ticket_id": "P1", "symbol": "UNI", "signal_d": asof, "atr14": 0.4, "status": "pending"}]
            if table == "r_tickets_state":
                return [{"last_d": asof}]
            if table == "ohlcv_daily":
                return [{"symbol": "UNI", "trade_date": asof, "close": 8.0}]
            if table in ("regime_calls", "j_tickets", "oi_lev_snapshot_daily", "events", "delisting_watch"):
                return []
            if table == "system_account_daily":
                if fail_capital:
                    raise RuntimeError("read failed")
                return [{"d": asof, "equity_usd": 470.0}]
            if table == "loop_attempt":
                return [{"detail": {"kind": "heartbeat", "account": {"ticket_equity": 2998.94}}}]
            raise AssertionError(table)
        return fake
    monkeypatch.delenv("R_V2_RISK_FRAC", raising=False)
    monkeypatch.setattr(hdr, "_read_all", make(False))
    p = asyncio.run(TP.load_ticket_plan(asof))
    assert p["system_capital"]["scale"] == pytest.approx(0.47) and p["risk_frac"] == pytest.approx(0.0075 * 0.47, rel=1e-4)
    monkeypatch.setattr(hdr, "_read_all", make(True))
    p = asyncio.run(TP.load_ticket_plan(asof))
    assert p["enter"] == [] and "读不到" in p["system_capital"]["why"]


# ── 12-04 搬进子账户(Jazz:「开了 sub account(to-infininity),可以把实盘策略在那里跑了」)────────────────────

def test_live_account_restarts_on_account_switch_and_stores_only_a_fingerprint():
    from src.data.accounting import live_account as LA
    fp = LA.account_fp("0xABCDEF0000000000000000000000000000000001")
    assert fp and len(fp) == 10 and "0x" not in fp
    assert LA.switched_account({"subaccount": None}, fp, True) is True          # 历史行没有标记 = 主账户
    assert LA.switched_account({"subaccount": True, "account_fp": fp}, fp, True) is False
    assert LA.switched_account({"subaccount": True, "account_fp": "x" * 10}, fp, True) is True
    beats = [{"at": "2026-12-05T23:00:00Z", "detail": {"balances": {"USDC": 211.25, "XAUT0": 0.03},
                                                       "account": {"spot_values": {"XAUT0": 111.0}, "mode": "unifiedAccount"}}}]
    prev = {"d": "2026-12-04", "equity_usd": 2972.6, "nav": 2.23}
    r = LA.snapshot_row("2026-12-05", beats, {}, 322.25, [], prev, switched=True)
    assert r["nav"] == 1.0 and r["ret"] is None and "换了" in r["note"]
    assert "account_fp" in LA.WRITES_COLUMNS["live_account_daily"] and "subaccount" in LA.WRITES_COLUMNS["live_account_daily"]


def test_system_ledger_treats_the_move_as_internal_then_follows_the_subaccount():
    prev = {"d": "2026-12-04", "equity_usd": 463.47, "nav": 0.7349, "cash_usd": 211.25, "perp_mark_usd": 0.0}
    live = {"equity_usd": 465.0, "usdc": 211.25, "spot_usd": {"SPYX": 142.0, "XAUT0": 111.75}, "perp_upnl": 0.0, "flows_usd": 463.0}
    r = SA.sub_row("2026-12-05", live, prev, first_day=True)
    assert r["flows_usd"] == pytest.approx(0.0, abs=1e-6) and r["ret"] == pytest.approx(465.0 / 463.47 - 1, abs=1e-7)
    assert r["source"] == "subaccount" and r["manual_equity_usd"] is None and "搬家" in r["note"]
    bad = SA.sub_row("2026-12-05", {**live, "equity_usd": 465.0, "spot_usd": {"SPYX": 142.0}}, prev, first_day=True)
    assert "对不上" in bad["note"]                                              # 代币少转 ⇒ 写明
    nxt = SA.sub_row("2026-12-06", {**live, "equity_usd": 570.0, "flows_usd": 100.0}, r, first_day=False)
    assert nxt["flows_usd"] == 100.0 and nxt["ret"] == pytest.approx((570.0 - 100.0) / 465.0 - 1, abs=1e-7)
    assert set(r) | {"written_at"} == set(SA.WRITES_COLUMNS["system_account_daily"])


def test_capital_rebalances_when_capital_is_added_to_the_subaccount():
    cap, flow, src = PT.system_capital({"d": "2026-12-06", "equity_usd": 570.0, "recent_flows": [("2026-12-06", 100.0)]},
                                       "2026-12-07")
    assert cap == 570.0 and flow is True and "再平衡" in src


def test_switch_day_extra_cash_is_capital_not_return_with_the_real_12_04_numbers():
    """12-04 自检:子账户 USDC 351.0 + SPYX 140.92 + XAUT0 110.18;系统子账 12-03 现金 211.25、净值 463.47。"""
    prev = {"d": "2026-12-03", "equity_usd": 463.4742, "nav": 0.73492348, "cash_usd": 211.252, "perp_mark_usd": 0.0}
    live = {"equity_usd": 351.0 + 140.92 + 110.18, "usdc": 351.0, "spot_usd": {"SPYX": 140.92, "XAUT0": 110.18}, "flows_usd": None}
    r = SA.sub_row("2026-12-04", live, prev, first_day=True)
    assert r["flows_usd"] == pytest.approx(351.0 - 211.252, abs=1e-3)               # +139.75 是加的资本
    assert abs(r["ret"]) < 0.01 and "多" in r["note"]                                # 不是 +30% 的收益
    assert r["cash_usd"] == pytest.approx(351.0)


def test_standard_mode_subaccount_counts_the_perp_account():
    from src.data.accounting import live_account as LA
    beats = [{"at": "2026-12-05T23:00:00Z", "detail": {"balances": {"USDC": 151.0, "XAUT0": 0.03},
                                                       "account": {"spot_values": {"XAUT0": 110.0}, "mode": "default",
                                                                   "ticket_equity": 200.0, "upnl": 3.0}}}]
    r = LA.snapshot_row("2026-12-05", beats, {}, 0.0, [], {"d": "2026-12-04", "equity_usd": 461.0, "nav": 1.0})
    assert r["equity_usd"] == pytest.approx(151.0 + 110.0 + 200.0)                   # 永续净值另算进,不再加 upnl
