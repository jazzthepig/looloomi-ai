"""前端升级 P0(12-07):/api/v1/today —— 今天的决策回执。

守四件事:① 句子从状态码生成,和 12-06 的真实记录对得上;② 不出人名、不出金额、不出交易指令式的词、不出内部痕迹;
③ 归因桥首尾相接(三步之和 = 真钱 − 基准);④ 每一段各自降级,读不到不填 0。
"""
import json
import re

import pytest

from src.api.contracts import public_text as pt
from src.data.execution import today_view as tv

#: 12-06 的真实形状(decision_day / allocation_daily 核心行 / allocation_nav_daily / system_account_daily,12-07 取样)
DAY = {
    "d": "2026-12-06", "computed_at": "2026-12-07T03:33:51+00:00",
    "case_file": {
        "missing": ["liquidity"],
        "checklist": {"as_of": "2026-12-06", "since": "2026-11-29", "state": "defend",
                      "readings": "周线结构坏=True;稳定币30日=-0.0266421244727255;主动买盘30日=0.495387073557827"},
        "leverage": {"d": "2026-12-06", "state": "neutral", "oi_chg_30d": -0.2607, "funding_7d_ann": 0.0081},
        "narrative": {"d": "2026-12-06", "state": "quiet", "surging": [], "total_headlines": 37},
        "red_flags": [{"d": "2026-12-06", "flag": "core_below_200d", "dist_200": -0.3315, "note": "红旗:…"}],
        "cross_asset": {"d": "2026-12-04", "leader": "global_equities",
                        "ret_91d": {"gold": -0.1458, "crypto_core": -0.4236, "global_equities": -0.0649}},
        "crypto_style": {"d": "2026-12-06", "state": "alts_lead", "alts_91d": -0.3341, "majors_91d": -0.4237},
    },
    "zero_call": {"id": 3, "note": "PQC + 流动性在抽", "state": "short", "source": "jazz", "conviction": 2,
                  "expires_at": "2026-12-20T03:28:52+00:00", "battlefield": ["BTC", "ETH"], "effective_d": "2026-12-06"},
    "real_money": {
        "targets": {
            "rv2": {"kind": "gross_cap", "target_w": 0.8, "executable": True},
            "cash": {"kind": "weight", "target_w": 0.2035446838, "executable": True},
            "gold": {"kind": "weight", "target_w": 0.21997617982003, "executable": False, "why": "Jazz 11-23:…"},
            "equity": {"kind": "weight", "target_w": 0.278881632839736, "executable": False},
            "crypto_x1v": {"kind": "weight", "target_w": 0.297597503521343, "executable": True, "why": "东京执行器在跑(X1V)"},
        },
        "benchmark": {"d": "2026-12-06", "windows": {
            "1d": {"from": "2026-12-05", "total": {"core": 0.07535, "desk": 0.07535, "exec": 0.07797, "real": 0.00307,
                                                     "benchmark": 0.05661}},
            "since_real_start": {"from": "2026-11-30", "total": {"core": -0.20213, "desk": -0.20213, "exec": -0.20991,
                                                                   "real": 0.0078, "benchmark": -0.16852}},
            "30d": {"from": "2026-11-06", "total": {"core": -0.37411, "desk": -0.37411, "exec": -0.38341, "real": -0.26427,
                                                      "benchmark": -0.31897}}}},
    },
}
CORE = {"d": "2026-12-06", "weight": 1, "exposure": 0,
        "evidence": {"desk": {"cash": {"why": "…", "sleeve": "lend"}, "zero": "short", "red_flag": True, "zero_source": "jazz"}}}
NAV = {"d": "2026-12-06", "exposure": 0, "cash_sleeve": "lend"}
ACCT = {"d": "2026-12-06", "cash_usd": 351, "tokens_usd": {"SPYX": 139.6294, "XAUT0": 112.8799}, "perp_mark_usd": 0,
        "equity_usd": 603.5093}


def _out(**kw):
    a = dict(day=DAY, core_alloc=CORE, nav_row=NAV, acct=ACCT, follows_desk=True) | kw
    return tv.build(**a)


def test_the_12_06_record_reads_as_it_happened():
    o = _out()
    assert o["status"] == "ok" and o["d"] == "2026-12-06" and o["plan_for"] == "2026-12-07"
    d = o["desk"]
    assert d["crypto_exposure"] == 0 and d["set_by"] == "manager_call" and d["zero_state"] == "short"
    assert d["cash_sleeve"] == "lend" and d["real_money_follows_desk"] is True
    assert d["reason"]["en"] == ("Crypto exposure 0%. The manager's layer-zero call (in force 2026-12-06 to 2026-12-20) is "
                                 "out of the market, with a bearish stance. The crypto leg waits in the cash sleeve, which "
                                 "is placed in stablecoin lending.")
    assert "管理人的 ⓪ 判断是「空仓(偏空)」" in d["reason"]["zh"]
    g = o["zero"]["governing"]
    assert g == {"state": "short", "set_by": "manager_call", "effective": "2026-12-06", "expires": "2026-12-20",
                 "scope": ["BTC", "ETH"]}
    chk = o["zero"]["checklist"]
    assert chk["state"] == "defend" and chk["weekly_structure_broken"] is True and chk["stablecoin_supply_30d"] < 0
    assert o["zero"]["missing"] == ["liquidity"]


def test_legs_are_shares_of_net_value_not_dollars():
    legs = {r["leg"]: r for r in _out()["legs"]}
    assert legs["cash"]["actual"] == pytest.approx(351 / 603.5093, abs=1e-4)
    assert legs["equities"]["actual"] == pytest.approx(139.6294 / 603.5093, abs=1e-4)
    assert legs["gold"]["actual"] == pytest.approx(112.8799 / 603.5093, abs=1e-4)
    assert legs["crypto"]["actual"] == 0
    assert sum(r["actual"] for r in legs.values()) == pytest.approx(1.0, abs=1e-3)
    assert legs["crypto"]["status"] == "follows_desk" and legs["crypto"]["in_market_target"] == 0
    assert legs["equities"]["status"] == "held_not_rebalanced" and legs["cash"]["status"] == "residual"
    off = {r["leg"]: r for r in _out(follows_desk=False)["legs"]}
    assert off["crypto"]["status"] == "trend_rule" and "in_market_target" not in off["crypto"]


def test_windows_that_start_before_the_record_are_left_out():
    """12-07 Jazz「不算数。之前那个是试错盘」:起点在 11-30 之前的窗口(真钱一层含试错盘)不出,并写明拿掉了哪几个。"""
    b = _out()["bridge"]
    assert set(b["windows"]) == {"since_real_start", "1d"} and b["dropped_before_record"] == ["30d"]
    assert b["order"] == ["since_real_start", "1d"] and b["record_start"] == "2026-11-30"
    old = {**DAY, "real_money": {**DAY["real_money"], "benchmark": {"d": "2026-12-06", "windows": {
        "since_real_start": {"from": "2026-10-30", "total": {"core": -0.38, "desk": -0.38, "exec": -0.39, "real": -0.26,
                                                               "benchmark": -0.35}}}}}}
    o = _out(day=old)
    assert o["bridge"] is None and "bridge" in o["missing"], "只剩试错盘的窗口 ⇒ 整段不出,不拿别的顶替"


def test_the_bridge_adds_up_end_to_end():
    w = _out()["bridge"]["windows"]["since_real_start"]
    steps = {s["step"]: s["value"] for s in w["steps"]}
    lv = w["levels"]
    assert steps["weighting"] == pytest.approx(lv["core"] - lv["benchmark"])
    assert steps["liquidity"] == pytest.approx(lv["executable"] - lv["core"])
    assert sum(steps.values()) == pytest.approx(lv["real"] - lv["benchmark"], abs=1e-6)
    assert steps["account"] == pytest.approx(0.0078 + 0.20991, abs=1e-5) and w["desk_vs_core"] == 0
    assert w["from"] == "2026-11-30" and w["to"] == "2026-12-06"


def test_nothing_leaves_that_should_not():
    o = _out()
    text = json.dumps(o, ensure_ascii=False)
    low = text.lower()
    for name in ("jazz", "jev", "seth", "minimax", "tokyo", "东京", "pqc", "x1v"):
        assert name not in low, name
    assert "_usd" not in text and "$" not in text, "金额不出门"
    for w in (r"\bbuy\b", r"\bsell\b", r"\baccumulate\b", r"\bavoid\b", r"\breduce\b", r"\bexit\b", r"\bliquidate\b",
              r"\btrim\b", r"stop out", r"go long", r"go short", "买入", "卖出", "建仓", "清仓"):
        assert not re.search(w, low), w
    assert not pt.internal_findings(o) and not pt.wording_findings(o)


def test_the_checklist_default_is_named_as_such():
    core = {**CORE, "evidence": {"desk": {"zero": "flat", "zero_source": "checklist", "red_flag": True,
                                          "cash": {"sleeve": "lend"}}}}
    o = _out(core_alloc=core, day={**DAY, "zero_call": None})
    assert o["desk"]["set_by"] == "system_checklist" and "expires" not in o["zero"]["governing"]
    assert "the system checklist is the default" in o["desk"]["reason"]["en"] and "since 2026-11-29" in o["desk"]["reason"]["en"]


def test_red_flag_alone_caps_and_does_not_lower():
    core = {**CORE, "exposure": 1, "evidence": {"desk": {"zero": "on", "zero_source": "system_default", "red_flag": True}}}
    o = _out(core_alloc=core, nav_row={**NAV, "exposure": 1})
    assert o["desk"]["set_by"] == "none" and o["desk"]["crypto_exposure"] == 1
    assert "red flag" in o["desk"]["reason"]["en"].lower() and "does not lower" in o["desk"]["reason"]["en"]


def test_each_section_degrades_alone():
    o = tv.build(None, None, None, None, False)
    assert o["status"] == "unavailable" and o["d"] is None
    assert {"decision_record", "risk_desk", "account_marks", "leg_targets", "bridge"} <= set(o["missing"])
    assert all(r["actual"] is None for r in o["legs"]), "读不到账户 ⇒ 实际权重是 None,不是 0"
    json.dumps(o, allow_nan=False)
    o2 = _out(acct=None)
    assert o2["status"] == "ok" and "account_marks" in o2["missing"] and o2["desk"]["crypto_exposure"] == 0


def test_tokens_outside_the_four_legs_are_shown_not_dropped():
    acct = {**ACCT, "tokens_usd": {**ACCT["tokens_usd"], "HYPE": 30.0}, "equity_usd": 633.5093, "perp_mark_usd": 4.0}
    other = {r["what"]: r["actual"] for r in _out(acct=acct)["legs_other"]}
    assert other["HYPE"] == pytest.approx(30 / 633.5093, abs=1e-4) and "perpetual tickets (mark)" in other


#: decision_pods_daily(kind = book)12-06 的几行,形状照抄;why / desk_reason 带人名与内部说法,必须不出门
PODS = [
    {"pod": "zero_jazz", "kind": "book", "layer": "⓪", "role": "zero", "ruler": "zero", "budget": 0, "desk_weight": 0,
     "stop_state": "n/a", "pod_dd": -0.2032, "max_dd_stop": None, "pod_uw_days": 5, "review_days": None, "status": "paper",
     "pod_spec": {"evidence": {"n_days": 6}}, "why": "⓪ · Jazz 的签 …", "desk_reason": "Jazz …"},
    {"pod": "hl_jev", "kind": "book", "layer": "①+③", "role": "execution", "ruler": "excess", "budget": 0.4, "desk_weight": 0,
     "stop_state": "ok", "pod_dd": 0.0, "max_dd_stop": 0.15, "pod_uw_days": 0, "review_days": 180, "status": "paper",
     "pod_spec": {"evidence": {"n_days": 64}}, "why": "Jev 的人工判断"},
    {"pod": "core_cap", "kind": "book", "layer": "①", "role": "core", "ruler": "excess", "budget": 1, "desk_weight": 1,
     "stop_state": "n/a", "pod_dd": None, "max_dd_stop": None, "pod_uw_days": None, "review_days": None, "status": "paper",
     "pod_spec": {"evidence": {"n_days": 65}}},
    {"pod": "cis_tilt", "kind": "book", "layer": "②", "role": "source", "ruler": "excess", "budget": 0.4, "desk_weight": 0,
     "stop_state": "ok", "pod_dd": -0.0044, "max_dd_stop": 0.1129, "pod_uw_days": 1, "review_days": 1291, "status": "paper",
     "pod_spec": {"evidence": {"n_days": 61}}},
    {"pod": "zero_chk", "kind": "book", "layer": "⓪", "role": "zero", "ruler": "zero", "budget": 0, "desk_weight": 0,
     "stop_state": "n/a", "pod_dd": 0.0, "max_dd_stop": None, "pod_uw_days": 0, "review_days": None, "status": "paper",
     "pod_spec": {"evidence": {"n_days": 6}}},
    {"pod": "brand_new_book", "kind": "book", "layer": "②", "role": "source", "ruler": "excess", "budget": 0.4},
]
HIST = {"first": "2026-12-03", "latest": "2026-12-06"}


def test_pods_come_out_in_layer_order_with_public_names_only():
    o = _out(pods=PODS, history=HIST)
    p = o["pods"]
    assert [r["layer"] for r in p] == ["⓪", "⓪", "①", "①+③", "②"]
    keys = [r["key"] for r in p]
    assert "zero_manager" in keys and "hl_discretionary" in keys and "brand_new_book" not in keys, "没有对外名字的书不出门"
    assert {r["name"] for r in p} >= {"Manager's cycle call (layer zero)", "Core holding", "CIS tilt"}
    cis = next(r for r in p if r["key"] == "cis_tilt")
    assert cis["max_dd_stop"] == 0.1129 and cis["forward_days"] == 61 and cis["stop_state"] == "ok"
    text = json.dumps(o, ensure_ascii=False).lower()
    for name in ("jazz", "jev"):
        assert name not in text, name
    assert all(not ({"why", "desk_reason", "rule", "pod_spec"} & set(r)) for r in p), "内部理由与规格的文字不出门"
    assert not pt.internal_findings(o) and not pt.wording_findings(o)


def test_the_time_machine_knows_whether_it_is_looking_at_the_latest_day():
    assert _out(pods=PODS, history=HIST)["is_latest"] is True
    old = _out(day={**DAY, "d": "2026-12-04"}, pods=PODS, history=HIST)
    assert old["is_latest"] is False and old["history"] == HIST and old["plan_for"] == "2026-12-05"
    assert "pods" in _out(pods=None)["missing"]


def test_the_account_curve_starts_at_the_record_and_refuses_unnetted_flows():
    """12-07 Jazz「之前那个是试错盘」:曲线只从系统子账的基准日 11-30(= 1)画起,试错盘那一个月不取;
    回撤与水下天数都在这一段上算。"""
    rows = [{"d": "2026-10-30", "nav": 1.0}, {"d": "2026-11-15", "nav": 0.9}, {"d": "2026-11-30", "nav": 0.72},
            {"d": "2026-12-03", "nav": 0.74}, {"d": "2026-12-06", "nav": 0.7347}]
    c = tv.curve_section(rows)
    assert c["from"] == "2026-11-30" and c["to"] == "2026-12-06" and [p["d"] for p in c["points"]][0] == "2026-11-30"
    assert c["points"][0] == {"d": "2026-11-30", "index": 1.0, "dd": 0.0}
    assert c["total"] == pytest.approx(0.7347 / 0.72 - 1, abs=1e-5)
    assert c["max_dd"] == pytest.approx(0.7347 / 0.74 - 1, abs=1e-5) and c["uw_days"] == 1
    assert tv.curve_section(rows, upto="2026-11-15") is None, "时光机:记录开账之前的日子没有曲线"
    assert tv.curve_section(rows, upto="2026-12-03")["to"] == "2026-12-03", "时光机:曲线截在那一天"
    assert tv.curve_section(rows + [{"d": "2026-12-07", "nav": 1.5}]) is None, "单日 +100% = 没扣掉的入金,不画"
    assert tv.curve_section([r for r in rows if r["d"] != "2026-11-30"]) is None, "没有基准日 ⇒ 不画"
    o = _out(nav_rows=rows)
    assert o["account_curve"]["to"] == "2026-12-06" and "account_curve" not in o["missing"]
    assert "account_curve" in _out()["missing"]


def test_the_endpoint_takes_a_day_and_rejects_anything_else():
    import asyncio

    import pytest as _pt
    with _pt.raises(ValueError):
        asyncio.run(tv.load("12/04/2026"))


def test_the_endpoint_is_public_and_registered():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "src/api/routers/agent.py").read_text(encoding="utf-8")
    i = src.index('@router.get("/api/v1/today")')
    body = src[i:i + 1400]
    assert "require_internal_token" not in body.split("\n\n\n")[0], "今天这一页是公开的"
