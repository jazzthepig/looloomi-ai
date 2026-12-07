"""交易决策记录(整体交易升级第 1 步):每本 paper 书 / 每条真钱腿一行,写明风险台、状态、真钱由谁定;读不到写明。"""
from __future__ import annotations

import pytest

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.accounting.registry import BOOKS  # noqa: E402
from src.data.execution import decision_record as DR  # noqa: E402

ALLOC = {"book": "core_cap", "weight": 1.0, "why": [
    "① core_cap: 100.0% —— 默认持有,其余权重从这里拨出",
    "tom_overlay_10: 0 —— 超额 +58.9%/年,任意时刻下界 -55.6% 不 > 0(39 天)",
    "multiplier: 0 —— 状态 retired_by_design",
    "敞口 1.00 —— 默认;无人工偏置",
]}
TARGETS = [
    {"sleeve": "crypto_x1v", "kind": "weight", "target_w": 0.246, "why": "东京执行器在跑(X1V)"},
    {"sleeve": "equity", "kind": "weight", "target_w": 0.325, "executable": False, "why": "持有不动"},
    {"sleeve": "rv2", "kind": "gross_cap", "target_w": 0.8},
]
STATE = [{"target": "crypto_core", "h": 20, "n": 150, "p_pos": 0.43, "p_unc": 0.53, "mean": -0.03, "calibration": "failed"},
         {"target": "tom_overlay_10", "h": 20, "n": 150, "p_pos": 0.5, "p_unc": 0.5, "ex_p_pos": 0.57, "calibration": "failed"}]
CALL = {"state": "on", "conviction": 1, "source": "system_default", "why": "没有生效的 Jazz 判断", "sig": "x", "signed": {"a": 1}}


def _run(**kw):
    args = dict(d="2026-12-02", case={"missing": ["liquidity"]}, call=CALL, state_rows=STATE, alloc=ALLOC,
                books=list(BOOKS), targets=TARGETS, tickets={"r_v2_paper": {"open_or_pending": 3}})
    args.update(kw)
    return DR.assemble(**args)


def test_one_row_per_paper_book_and_per_real_sleeve():
    day, pods = _run()
    books = [p for p in pods if p["kind"] == "book"]
    assert {p["pod"] for p in books} == {b.id for b in BOOKS if b.status == "paper"}
    assert {p["pod"] for p in pods if p["kind"] == "real_sleeve"} == {"real:crypto_x1v", "real:equity", "real:rv2"}
    cols = {"decision_day": set(DR.WRITES_COLUMNS["decision_day"]), "decision_pods_daily": set(DR.WRITES_COLUMNS["decision_pods_daily"])}
    assert set(day) <= cols["decision_day"] and all(set(p) <= cols["decision_pods_daily"] for p in pods)
    assert all(p["why"] for p in pods)


def test_pod_rows_share_one_key_set():
    _, pods = _run()
    assert len({tuple(sorted(p)) for p in pods}) == 1                    # PostgREST 批量写要求键一致(PGRST102)


def test_desk_weight_and_reason_come_from_the_allocator_line():
    _, pods = _run()
    by = {p["pod"]: p for p in pods}
    assert by["core_cap"]["desk_weight"] == 1.0 and by["core_cap"]["desk_reason"].startswith("默认持有")
    assert by["tom_overlay_10"]["desk_weight"] == 0.0 and by["tom_overlay_10"]["desk_reason"].startswith("超额 +58.9%")
    assert "跑赢 ① 的概率 57%" in by["tom_overlay_10"]["why"] and "校准未过" in by["tom_overlay_10"]["why"]
    assert by["core_cap"]["budget"] is None and by["core_cap"]["max_dd_stop"] is None      # 第 3 步才填


def test_real_money_rows_say_which_rule_sets_them(monkeypatch):
    """12-07 第 5 步开(Jazz 签)⇒ 加密腿写「中心风险台」;其余腿仍写各自的规则、「还不是风险台的结果」。"""
    _, pods = _run()
    by = {p["pod"]: p for p in pods}
    x = by["real:crypto_x1v"]
    assert x["real_weight"] == 0.246 and "中心风险台" in x["rule"] and "第 5 步已开" in x["why"]
    assert "还不是风险台的结果" in by["real:equity"]["why"]
    monkeypatch.setenv("REAL_FOLLOWS_DESK", "off")
    _, pods = _run()
    x = {p["pod"]: p for p in pods}["real:crypto_x1v"]
    assert "X1V" in x["rule"] and "还不是风险台的结果" in x["why"]
    assert "名义上限 80%" in by["real:rv2"]["why"]
    assert by["real:equity"]["desk_weight"] is None


def test_unreadable_inputs_are_named_not_zeroed_and_signature_is_not_copied():
    day, pods = _run(state_rows=[], targets=[], alloc=None)
    notes = " ".join(day["notes"])
    assert "真钱目标读不到" in notes and "状态概率读不到" in notes and "风险台读不到" in notes and "liquidity" in notes
    assert all(p["state"] is None for p in pods) and not [p for p in pods if p["kind"] == "real_sleeve"]
    assert "sig" not in day["zero_call"] and "signed" not in day["zero_call"] and day["zero_call"]["state"] == "on"
    day2, _ = _run()
    assert any("敞口 1.00" in n for n in day2["notes"]) and any("名册里不进配置的书" in n for n in day2["notes"])


def test_pod_views_fill_budget_stop_and_check_from_the_roster_navs():
    import pandas as pd
    idx = pd.date_range("2026-10-01", "2026-12-02", freq="D")
    core = pd.Series([1.0 + 0.001 * i for i in range(len(idx))], index=idx)
    navs = {"core_cap": core, "tom_overlay_10": core * 0.999, "multiplier_c1": core.where(idx < "2026-11-20", core * 0.85)}
    views = DR.pod_views(navs, list(BOOKS), "2026-12-02")
    assert views["core_cap"]["budget"] == 1.0 and views["core_cap"]["check"]["stop_state"] == "n/a"
    assert views["core_cap_c40"]["budget"] == 0.0
    assert views["multiplier_c1"]["check"]["stop_state"] == "stopped"
    assert views["tom_overlay_10"]["check"]["stop_state"] == "ok"
    assert views["treatment_tilt"]["check"]["stop_state"] == "unreadable"            # 没给 NAV ⇒ 读不到,不是 ok
    day, pods = _run(pods=views)
    by = {p["pod"]: p for p in pods}
    m = by["multiplier_c1"]
    assert m["role"] == "execution" and m["stop_state"] == "stopped" and m["max_dd_stop"] == 0.1042 and m["budget"] == 0.4
    assert "触发止损" in m["why"] and "执行细节" in m["why"] and m["ruler"] == "excess" and m["pod_dd"] < -0.1
    assert by["treatment_tilt"]["role"] == "source" and "读因" in by["treatment_tilt"]["why"]
    assert any("pod 到线" in n and "multiplier_c1(stopped)" in n for n in day["notes"])
    assert len({tuple(sorted(p)) for p in pods}) == 1


def test_benchmark_block_attributes_layer_by_layer_and_refuses_a_suspect_real_day():
    import pandas as pd
    idx = pd.date_range("2026-10-29", "2026-12-03", freq="D")
    n = len(idx)
    lv = lambda g: pd.Series([(1 + g) ** i for i in range(n)], index=idx)          # noqa: E731
    real = lv(0.0).copy()
    real.loc["2026-12-03"] = 3.0                                                   # 一天 +200%:出入金没扣全
    b = DR.benchmark_block({"benchmark": lv(-0.004), "core": lv(-0.003), "desk": lv(-0.003), "exec": lv(-0.0035), "real": real},
                           "2026-12-03")
    w = b["windows"]["since_real_start"]
    assert w["total"]["benchmark"] < w["total"]["core"] < 0
    assert w["attribution"]["加权方式(① − 基准)"] > 0 and w["attribution"]["风险台(风险台 − ①)"] == 0.0
    assert w["attribution"]["流动性 / infra(可执行 − ①)"] < 0
    assert w["total"]["real"] is None and w["attribution"]["执行与规则(真钱 − 可执行)"] is None
    assert any("疑似出入金" in x for x in b["notes"])
    b2 = DR.benchmark_block({"benchmark": None, "core": lv(0.0)}, "2026-12-03")
    assert b2["windows"]["30d"]["total"]["benchmark"] is None                       # 读不到 ⇒ None,不当 0


def test_texts_use_positioning_language_only():
    _, pods = _run()
    banned = ("BUY", "SELL", "ACCUMULATE", "AVOID", "REDUCE", "买入", "卖出")
    assert not [p["pod"] for p in pods if any(w in p["why"].upper() for w in banned)]


def test_loop_endpoint_and_liveness_are_wired():
    main = (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    i_sp, i_dr = main.index("from src.data.state.state_prob import run_once"), main.index("from src.data.execution.decision_record import run_once")
    assert i_sp < i_dr and main.count('"_decision_record_loop"') >= 3
    assert '@router.get("/internal/decision/today")' in (ROOT / "src/api/routers/executor.py").read_text(encoding="utf-8")
    from src.api.liveness import LIVENESS_SLOS
    assert DR.LOOP_NAME in LIVENESS_SLOS


def test_step5_twin_compares_on_the_same_last_day_and_names_who_decides():
    fw = [{"arm": "RB_DESK", "d": "2026-11-30", "nav": 1.0}, {"arm": "RB_DESK", "d": "2026-12-04", "nav": 0.99},
          {"arm": "RB_CORE", "d": "2026-11-30", "nav": 1.0}, {"arm": "RB_CORE", "d": "2026-12-04", "nav": 0.95},
          {"arm": "RB_CORE", "d": "2026-12-05", "nav": 0.94}]
    sysn = [{"d": "2026-11-30", "nav": 0.73}, {"d": "2026-12-05", "nav": 0.7325}]
    t = DR.step5_twin(fw, sysn, "2026-11-30")
    assert t["end"] == "2026-12-04"                                   # 风险台晚两天 ⇒ 都比到 12-04
    assert t["ret"]["RB_DESK"] == pytest.approx(-0.01) and t["ret"]["RB_CORE"] == pytest.approx(-0.05)
    assert t["ret"]["RB_CORE_CHK"] is None and "要 Jazz 签" in t["line"] and "跟风险台 -1.0%" in t["line"]
    assert DR.step5_twin([], [], "2026-11-30")["line"] is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
