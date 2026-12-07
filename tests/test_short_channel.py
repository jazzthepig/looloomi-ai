"""T-370 做空通道(Jazz 12-05「好」;12-03 / 04 BTC 两天 −23%,系统 11-14 就记下了空头形态,却没有一段代码能开空单)。

守的东西:⓪ short 的判断只收 BTC / ETH、档位 = 空单合计 10 / 20 / 30%;空票按 T-370 v1(收盘破 20 日低 · 线下 · 稳定币抽 ·
资金费为正 ⇒ 次日开盘进;认错线 = 20 日低 × 1.01 且 ≤ 进场 × 1.08;28 天到期;不止盈;⓪ 不再是 short ⇒ 次日开盘平);
short 状态下多头票全平;计划里空票单独一段(只认多头的旧主机读不到);主机复核签名;卖出开空、买入减仓止损;空跑先行。
"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.evaluation.house_rules import T370  # noqa: E402
from src.data.execution import regime_call as RC  # noqa: E402
from src.data.execution import ticket_plan as TP  # noqa: E402
from src.exec_host import runner as rn  # noqa: E402
from src.exec_host import tickets, verify  # noqa: E402

NOW = dt.datetime(2026, 12, 5, 0, 50, tzinfo=dt.timezone.utc)
ASOF = "2026-12-04"
MASTER = "0x" + "cd" * 20
KEY = "ab" * 32


# ── Railway:判断 ────────────────────────────────────────────────────────────────────────────────────────
def test_a_short_call_takes_btc_eth_only_and_keeps_its_tier():
    now = dt.datetime(2026, 12, 5, 9, tzinfo=dt.timezone.utc)
    row, why = RC.validate_call({"state": "short", "conviction": 2, "battlefield": ["btc", "ETH"]}, ["BTC", "ETH", "HYPE"], now)
    assert not why and row["state"] == "short" and row["conviction"] == 2 and row["battlefield"] == ["BTC", "ETH"]
    assert RC.short_tier(row) == pytest.approx(0.20)
    _, why = RC.validate_call({"state": "short", "battlefield": ["HYPE"]}, ["BTC", "HYPE"], now)
    assert any("只收" in w for w in why)
    _, why = RC.validate_call({"state": "short"}, ["BTC"], now)
    assert any("要给 battlefield" in w for w in why)
    assert verify.SHORT_TIERS == tuple(T370["tiers"]), "主机与 Railway 的档位表必须同一张"


# ── Railway:空票状态机 ─────────────────────────────────────────────────────────────────────────────────
def _ind(closes: list[float], start="2026-11-01", lows=None, highs=None, opens=None):
    bars = []
    d0 = dt.date.fromisoformat(start)
    for i, c in enumerate(closes):
        lo = (lows or {}).get(i, c * 0.99)
        hi = (highs or {}).get(i, c * 1.01)
        o = (opens or {}).get(i, c)
        bars.append(((d0 + dt.timedelta(days=i)).isoformat(), o, hi, lo, c))
    return RC.indicators(bars)


CALL = {"id": 7, "state": "short", "conviction": 2, "battlefield": ["BTC"], "close_coins": [],
        "effective_d": "2026-11-01", "expires_at": "2026-12-31T00:00:00+00:00", "at": "2026-11-01T00:00:00+00:00"}


def _bear_inputs(days):
    panel = {d: {"dist_200": -0.2, "stable_supply_30d": -0.03} for d in days}
    funding = {"BTC": [{"funding_time": f"{d}T08:00:00+00:00", "funding_rate": 0.0001} for d in days]}
    return panel, funding


def test_short_ticket_opens_after_a_break_of_the_20d_low_and_closes_on_its_stop():
    closes = [100.0] * 25 + [90.0, 91.0, 92.0]                # 第 25 天收盘 90 < 此前 20 天最低 99 ⇒ 触发
    ind = {"BTC": _ind(closes, highs={27: 101.0})}
    days = sorted(ind["BTC"])
    panel, funding = _bear_inputs(days)
    changed, last = RC.j_scan_days({}, ind, [CALL], dt.date(2026, 11, 26), dt.date(2026, 11, 28), panel, funding)
    (t,) = changed.values()
    assert t["ticket_id"] == "JS:BTC:2026-11-26" and t["side"] == "short" and t["lo20"] == pytest.approx(99.0)
    assert t["notional_frac"] == pytest.approx(0.20)               # 档位 2 = 20%,名单只有一个币
    assert t["entry_d"] == "2026-11-27" and t["entry_px"] == 91.0
    assert t["stop_px"] == pytest.approx(min(99.0 * 1.01, 91.0 * 1.08))
    assert t["status"] == "closed" and t["exit_reason"] == "stop" and t["r_mult"] < -0.9   # 第 28 天高点 101 ≥ 认错线


def test_short_ticket_runs_to_expiry_without_taking_profit():
    closes = [100.0] * 25 + [90.0] + [80.0 - i * 0.5 for i in range(30)]
    ind = {"BTC": _ind(closes)}
    days = sorted(ind["BTC"])
    panel, funding = _bear_inputs(days)
    changed, _ = RC.j_scan_days({}, ind, [CALL], dt.date(2026, 11, 26), dt.date.fromisoformat(days[-1]), panel, funding)
    first = changed["JS:BTC:2026-11-26"]
    assert first["exit_reason"] == "expiry"
    assert (dt.date.fromisoformat(first["exit_d"]) - dt.date.fromisoformat(first["entry_d"])).days == T370["horizon_d"]
    assert first["r_mult"] > 1.0


def test_no_ticket_without_the_bear_state_or_positive_funding():
    closes = [100.0] * 25 + [90.0, 91.0]
    ind = {"BTC": _ind(closes)}
    days = sorted(ind["BTC"])
    panel, funding = _bear_inputs(days)
    panel["2026-11-26"]["stable_supply_30d"] = 0.01                # 稳定币在流入 ⇒ 不是 T-370 的状态
    assert not RC.j_scan_days({}, ind, [CALL], dt.date(2026, 11, 26), dt.date(2026, 11, 26), panel, funding)[0]
    panel, funding = _bear_inputs(days)
    funding["BTC"] = [{**r, "funding_rate": -0.0002} for r in funding["BTC"]]
    assert not RC.j_scan_days({}, ind, [CALL], dt.date(2026, 11, 26), dt.date(2026, 11, 26), panel, funding)[0]
    assert RC.short_inputs_missing(dt.date(2026, 11, 26), {"BTC"}, {}, {}) != []


def test_call_ending_flags_the_short_and_it_leaves_at_the_next_open():
    t = {"ticket_id": "JS:BTC:2026-11-26", "coin": "BTC", "side": "short", "status": "open", "entry_d": "2026-11-27",
         "entry_px": 91.0, "stop_px": 98.0, "bars_held": 1, "exit_flag": False, "call_id": 7}
    ind = {"BTC": _ind([90.0] * 40)}
    on = {**CALL, "id": 8, "state": "on", "battlefield": [], "at": "2026-11-28T00:00:00+00:00", "effective_d": "2026-11-28"}
    ch = RC.s_day({t["ticket_id"]: t}, ind, dt.date(2026, 11, 28), on, {}, {})
    assert ch[t["ticket_id"]]["exit_flag"] and ch[t["ticket_id"]]["exit_why"] == "call_ended"
    ch2 = RC.s_day(ch, ind, dt.date(2026, 11, 29), on, {}, {})
    assert ch2[t["ticket_id"]]["exit_reason"] == "call_ended" and ch2[t["ticket_id"]]["r_mult"] > 0


# ── Railway:计划 ────────────────────────────────────────────────────────────────────────────────────────
def test_short_state_flattens_longs_and_ships_shorts_in_their_own_section():
    call = {**CALL, "effective_d": ASOF}
    plan = {"asof": ASOF, "ready": True, "enter": [{"ticket_id": "R1", "symbol": "SOL"}],
            "hold": [{"ticket_id": "R0", "symbol": "UNI"}], "exit": []}
    js = [{"ticket_id": "JS:BTC:" + ASOF, "coin": "BTC", "side": "short", "status": "pending", "signal_d": ASOF,
           "lo20": 50000.0, "notional_frac": 0.2, "ref_close": 45500.0},
          {"ticket_id": "JS:ETH:2026-12-01", "coin": "ETH", "side": "short", "status": "open", "entry_d": "2026-12-02",
           "entry_px": 1800.0, "stop_px": 1900.0}]
    out = RC.overlay(plan, call, js)
    assert out["enter"] == [] and [b["ticket_id"] for b in out["blocked_by_call"]] == ["R1"]
    assert [x["ticket_id"] for x in out["exit"]] == ["R0"] and out["hold"] == []
    sh = out["short"]
    assert sh["state"] == "short" and sh["tier"] == pytest.approx(0.2)
    (e,) = sh["enter"]
    assert e["side"] == "short" and e["stop_ref"] == pytest.approx(50500.0) and e["stop_cap"] == 1.08
    assert [h["ticket_id"] for h in sh["hold"]] == ["JS:ETH:2026-12-01"]
    assert all(x.get("side") != "short" for x in out["enter"] + out["hold"]), "空票不进多头那几段(旧主机会当多头开)"
    scaled = TP.scale_to_system({**out, "risk_frac": 0.0075}, 300.0, 600.0)
    assert scaled["short"]["enter"][0]["notional_frac"] == pytest.approx(0.1)


def test_desk_and_paper_arms_treat_short_as_out_of_longs():
    from src.data.allocation import allocator as A
    from src.data.universe import cis_default as CD
    assert "short" in CD.Z0_OUT_STATES
    dec = A.decide(dt.date(2026, 12, 5), {A.CORE: {"layer": "①", "status": "paper", "caveat": "", "evidence": {}}}, [],
                   zero={"state": "short", "id": 9})
    assert dec["exposure"] == 0.0 and any("short" in w for w in dec["why"])


# ── 主机:复核与动作 ─────────────────────────────────────────────────────────────────────────────────────
def _signed_call(state="short", conviction=2, bf=("BTC", "ETH"), at=NOW - dt.timedelta(days=1)):
    p = {"state": state, "conviction": conviction, "battlefield": list(bf), "close": [], "days": 14, "note": "",
         "signed_at": at.replace(microsecond=0).isoformat(), "nonce": "00"}
    signed, sig = verify.sign(p, KEY)
    return {"state": state, "signed": signed, "sig": sig}


def _sentry(tid="JS:BTC:" + ASOF, sym="BTC", nf=0.1, stop_ref=50500.0):
    return {"ticket_id": tid, "symbol": sym, "side": "short", "signal_d": ASOF, "stop_ref": stop_ref, "stop_cap": 1.08,
            "notional_frac": nf}


def test_host_review_needs_a_signed_short_call_and_caps_the_tier_share():
    sp = {"ready": True, "enter": [_sentry(), _sentry("JS:ETH:" + ASOF, "ETH", nf=0.15)], "hold": [], "exit": []}
    out, s = verify.short_review(sp, _signed_call(), KEY)
    assert [e["ticket_id"] for e in out["enter"]] == ["JS:BTC:" + ASOF]
    assert "名义占比" in out["host_rejected"][0]["why"]                 # 档位 2 ÷ 2 个币 = 10%,给了 15%
    out, s = verify.short_review(sp, _signed_call(state="on"), KEY)
    assert not out["enter"] and s["call_signed"] is True
    out, s = verify.short_review(sp, {"state": "short"}, KEY)
    assert not out["enter"] and s["call_signed"] is False


def test_short_actions_size_by_notional_cap_the_total_and_reconcile():
    szd, mids = {"BTC": 5, "ETH": 4}, {"BTC": 45500.0, "ETH": 1400.0}
    sp = {"ready": True, "max_total_frac": 0.2, "enter": [_sentry(), _sentry("JS:ETH:" + ASOF, "ETH", 0.15, 1550.0)],
          "hold": [{"ticket_id": "OLD"}], "exit": []}
    book = {"OLD": {"coin": "SOL", "qty": 1.0, "entry_px": 10.0}, "GONE": {"coin": "XRP", "qty": 10.0, "stop_px": 2.0}}
    act = tickets.short_actions(sp, book, {"SOL": -1.0}, mids, szd, 600.0, set())
    assert [c["ticket_id"] for c in act["closed_on_venue"]] == ["GONE"]
    (e,) = act["entries"]                                               # ETH 那张会让合计超过 20%
    assert e["coin"] == "BTC" and e["notional"] == pytest.approx(60.0, rel=0.01) and e["est_stop_px"] > 45500.0
    assert "合计名义" in act["not_executable"][0]["why"]
    act = tickets.short_actions(None, book, {"SOL": -1.0}, mids, szd, 600.0, set())
    assert act["guard_only"] and not act["exits"] and not act["entries"], "没有 short 段 ⇒ 只守止损,不开不平"
    above = tickets.short_actions({"ready": True, "enter": [_sentry(stop_ref=45000.0)]}, {}, {}, mids, szd, 600.0, set())
    assert "已在认错线" in above["not_executable"][0]["why"]
    assert tickets.short_stop_px(45500.0, 50500.0, 1.08, 5) == 49140.0      # 8% 封顶比 20 日低 × 1.01 更近
    assert tickets.short_stop_breaches({"T": {"coin": "BTC", "stop_px": 45000.0}}, mids) == ["T"]


# ── 主机:执行器 ────────────────────────────────────────────────────────────────────────────────────────
class PerpVenue:
    def __init__(self, equity=600.0, fill=True):
        self.equity, self.fill, self.ok = equity, fill, True
        self.pos: dict[str, float] = {}
        self.m = {"BTC": 45500.0, "ETH": 1400.0}
        self.sent, self.triggers, self.cancels = [], [], []

    def perp_meta(self):
        return {"BTC": 5, "ETH": 4}

    def perp_mids(self):
        return dict(self.m)

    def perp_state(self):
        return {"ok": self.ok, "equity": self.equity, "positions": dict(self.pos)}

    def ticket_account(self):
        return tickets.account_for_tickets(self.perp_state(), "default", None)

    def order_perp(self, coin, side, qty, px, cloid, reduce_only):
        self.sent.append({"coin": coin, "side": side, "qty": qty, "px": px, "reduce_only": reduce_only})
        self.pos[coin] = self.pos.get(coin, 0.0) + (qty if side == "buy" else -qty)
        return {"status": "ok", "response": {"data": {"statuses": [{"filled": {"totalSz": str(qty), "avgPx": str(self.m[coin]), "oid": 9}}]}}}

    def stop_trigger(self, coin, qty, limit_px, order_type, cloid, is_buy=False):
        self.triggers.append({"coin": coin, "qty": qty, "px": limit_px, "type": order_type, "is_buy": is_buy})
        return {"status": "ok", "response": {"data": {"statuses": [{"resting": {"oid": 77}}]}}}

    def cancel(self, coin, oid):
        self.cancels.append((coin, oid))
        return {"status": "ok"}

    def fills_since(self, t_ms):
        return []


class Rw:
    def plan(self):
        return 200, {}

    def report(self, payload):
        return 200, {}


def _exe(tmp_path, smode, venue, monkeypatch):
    monkeypatch.setenv("JAZZ_CALL_KEY", KEY)
    cfg = rn.Config({"EXECUTOR_MODE": "dry_run", "EXECUTOR_TICKETS_MODE": "live", "EXECUTOR_SHORT_MODE": smode,
                     "HL_ACCOUNT_ADDRESS": MASTER, "EXECUTOR_TOKEN": "t", "EXECUTOR_STATE_DIR": str(tmp_path)})
    e = rn.Executor(cfg, venue, Rw(), clock=lambda: NOW)
    e.settle_s = 0
    e.state.set(ticket_plan={"asof": ASOF, "ready": True, "enter": [], "hold": [], "exit": [],
                             "regime_call": _signed_call(),
                             "short": {"ready": True, "state": "short", "max_total_frac": 0.2, "enter": [_sentry()],
                                       "hold": [], "exit": []}})
    return e


def _ob(e):
    return [json.loads(p.read_text()) for p in e.outbox.pending()]


def test_short_mode_defaults_to_dry_run():
    cfg = rn.Config({"EXECUTOR_MODE": "dry_run", "HL_ACCOUNT_ADDRESS": MASTER, "EXECUTOR_TOKEN": "t"})
    assert cfg.short_mode == "dry_run"
    with pytest.raises(SystemExit):
        rn.Config({"EXECUTOR_MODE": "dry_run", "HL_ACCOUNT_ADDRESS": MASTER, "EXECUTOR_TOKEN": "t", "EXECUTOR_SHORT_MODE": "yolo"})


def test_dry_run_short_fills_virtually_never_touches_the_exchange_and_stops_out_on_a_rise(tmp_path, monkeypatch):
    v = PerpVenue()
    e = _exe(tmp_path, "dry_run", v, monkeypatch)
    e._maybe_short_cycle(NOW)
    assert not v.sent and not v.triggers
    b = e.state.get("short_book")["JS:BTC:" + ASOF]
    assert b["side"] == "short" and b["entry_px"] == 45500.0 and b["stop_px"] == pytest.approx(49140.0)
    (rep,) = _ob(e)
    assert rep["book"] == "jazz_short" and rep["mode"] == "dry_run" and rep["intents"][0]["side"] == "sell"
    assert rep["intents"][0]["sleeve"] == "jazz_short_host_dry"
    e._maybe_short_cycle(NOW)
    assert len(_ob(e)) == 1, "同一个 asof 只跑一轮"
    v.m["BTC"] = 49500.0
    assert e.check_short_stops(NOW) == ["JS:BTC:" + ASOF]
    assert not e.state.get("short_book") and e.state.get("short_done")["JS:BTC:" + ASOF]["close_px"] == pytest.approx(49140.0)


def test_live_short_sells_to_open_then_hangs_a_buy_side_reduce_only_stop_and_buys_back_to_exit(tmp_path, monkeypatch):
    v = PerpVenue()
    e = _exe(tmp_path, "live", v, monkeypatch)
    e._maybe_short_cycle(NOW)
    (sell,) = v.sent
    assert sell["side"] == "sell" and not sell["reduce_only"] and sell["px"] < 45500.0
    (trg,) = v.triggers
    assert trg["is_buy"] and trg["type"]["trigger"]["triggerPx"] == pytest.approx(49140.0) and trg["px"] > 49140.0
    assert v.pos["BTC"] < 0 and e.state.get("short_book")["JS:BTC:" + ASOF]["trigger_oid"] == 77
    nxt = NOW + dt.timedelta(days=1)
    e.state.set(ticket_plan={**e.state.get("ticket_plan"), "asof": "2026-12-05",
                             "short": {"ready": True, "state": "on", "enter": [], "hold": [],
                                       "exit": [{"ticket_id": "JS:BTC:" + ASOF, "why": "call_ended"}]}})
    e.run_short_cycle(nxt)
    assert v.cancels == [("BTC", 77)]
    buy = v.sent[-1]
    assert buy["side"] == "buy" and buy["reduce_only"] and buy["qty"] == sell["qty"]
    assert not e.state.get("short_book") and abs(v.pos["BTC"]) < 1e-12


def test_live_backup_buy_when_price_crosses_the_stop_and_the_trigger_did_not_fire(tmp_path, monkeypatch):
    v = PerpVenue()
    e = _exe(tmp_path, "live", v, monkeypatch)
    e._maybe_short_cycle(NOW)
    v.m["BTC"] = 50000.0
    assert e.check_short_stops(NOW) == ["JS:BTC:" + ASOF]
    assert v.sent[-1]["side"] == "buy" and v.sent[-1]["reduce_only"] and not e.state.get("short_book")


def test_an_unsigned_call_opens_nothing_even_in_live(tmp_path, monkeypatch):
    v = PerpVenue()
    e = _exe(tmp_path, "live", v, monkeypatch)
    e.state.set(ticket_plan={**e.state.get("ticket_plan"), "regime_call": {"state": "short"}})
    r = e.run_short_cycle(NOW)
    assert not v.sent and not r["entries"] and "签名" in r["not_executable"][0]["why"]


def test_railway_accepts_short_reports_under_their_own_sleeves():
    from src.api.routers.executor import vet_report
    intent = {"intent_id": "i1", "ts_decision": NOW.isoformat(), "symbol": "BTC", "side": "sell", "target_notional_usd": 60.0,
              "decision_mid": 45500.0, "sleeve": "jazz_short_host_dry"}
    ok, why = vet_report({"mode": "dry_run", "kind": "cycle", "host": "h", "book": "jazz_short", "intents": [intent]})
    assert ok and not why
    _, why = vet_report({"mode": "dry_run", "kind": "cycle", "host": "h", "book": "jazz_short",
                              "intents": [{**intent, "sleeve": "r_v2_host_dry"}]})
    assert why


# ── 12-06 时序:面板晚到、扫描没推进到 asof ─────────────────────────────────────────────────────────────
def test_panel_state_is_read_as_of_three_days_and_the_short_section_waits_for_the_scan():
    panel = {"2026-12-04": {"dist_200": -0.35, "stable_supply_30d": -0.033}}
    assert RC.panel_asof(panel, dt.date(2026, 12, 6)) == {"dist_200": -0.35, "stable_supply_30d": -0.033}
    assert RC.panel_asof(panel, dt.date(2026, 12, 8)) == {}                 # 4 天前的不用
    fund = {"BTC": [{"funding_time": "2026-12-06T08:00:00+00:00", "funding_rate": 0.0001}]}
    assert RC.short_inputs_missing(dt.date(2026, 12, 6), {"BTC"}, panel, fund) == []
    call = {**CALL, "effective_d": "2026-12-06"}
    plan = {"asof": "2026-12-06", "ready": True, "enter": [], "hold": [], "exit": []}
    late = RC.overlay(plan, call, [], "2026-12-05")
    assert "short" not in late and "2026-12-05" in late["short_waiting"]     # 主机这一轮不跑空票,15 分钟后再取
    assert "short" in RC.overlay(plan, call, [], "2026-12-06")
    assert "short" not in RC.overlay(plan, call, [], None)                  # 读不到推进日 ⇒ 不给段(不开不平)


# ── 12-07 端到端:Railway 出的段原样交给主机,能开出票(之前段里没有 ready,主机只守止损)───────────────
def test_end_to_end_railway_section_opens_a_host_ticket_even_before_the_rv2_panel(tmp_path, monkeypatch):
    signed = _signed_call()
    call = {**CALL, "effective_d": ASOF, "signed": signed["signed"], "sig": signed["sig"], "battlefield": ["BTC", "ETH"]}
    rv2_waiting = {"asof": ASOF, "ready": False, "why": "r_tickets_scan 还没推进到", "enter": [], "hold": [], "exit": []}
    js = [{"ticket_id": f"JS:BTC:{ASOF}", "coin": "BTC", "side": "short", "status": "pending", "signal_d": ASOF,
           "lo20": 50000.0, "notional_frac": 0.1, "ref_close": 45500.0}]
    plan = TP.scale_to_system(RC.overlay(rv2_waiting, call, js, ASOF), 600.0, 600.0)
    sh = plan["short"]
    assert sh["ready"] is True and sh["asof"] == ASOF and not plan["ready"]     # R-v2 没 ready,空票段照样 ready
    assert "short" not in RC.overlay(rv2_waiting, call, js, "2026-12-03")       # J 扫描没到 ⇒ 不给段
    v = PerpVenue()
    e = _exe(tmp_path, "dry_run", v, monkeypatch)
    e.state.set(ticket_plan=plan)
    e._maybe_short_cycle(NOW)
    b = e.state.get("short_book")[f"JS:BTC:{ASOF}"]
    assert b["entry_px"] == 45500.0 and b["stop_px"] == pytest.approx(49140.0) and e.state.get("short_done_asof") == ASOF
    (rep,) = _ob(e)
    assert rep["detail"]["verify"]["call_signed"] is True and rep["detail"]["guard_only"] is False
