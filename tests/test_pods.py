"""第 3 步 pod 规格(S-963):名册里每本 paper 书都有规格;角色与读数一致(问题 0b);止损 / 复查 / 退场按写死的口径算。"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.accounting import pods as P  # noqa: E402
from src.data.accounting.registry import BOOKS  # noqa: E402


def test_every_paper_book_has_a_pod_spec_and_nothing_else_does():
    paper = {b.id for b in BOOKS if b.status == "paper"}
    assert set(P.PODS) == paper, f"缺:{sorted(paper - set(P.PODS))} 多:{sorted(set(P.PODS) - paper)}"


def test_roles_follow_question_0b():
    for p in P.PODS.values():
        assert p.role in P.ROLES and p.reads and p.hypothesis
        assert all(k in P.READ_KINDS for _, k in p.reads)
        if p.role == "source":
            assert p.reads_cause, f"{p.id}:来源 pod 必须至少读一个因 / 论点"
        if p.role == "execution":
            assert not any(k == "cause" for _, k in p.reads), f"{p.id}:读到因的不该标成执行细节"
    assert [p.id for p in P.PODS.values() if p.role == "core"] == ["core_cap"]


def test_stops_come_from_the_replay_or_say_they_are_defaults():
    for p in P.PODS.values():
        if p.role in ("core", "control", "zero"):                 # S-968:⓪ 不设止损,停不停是 Jazz 的签
            assert p.stop_excess_dd is None and p.review_uw_days is None
            continue
        assert 0 < p.stop_excess_dd < 1 and p.review_uw_days > 0
        assert p.ruler in P.RULERS
        if p.replay and "sim" in p.replay:
            assert p.ruler == "own" and abs(p.stop_excess_dd + p.replay["worst_own_dd"]) < 1e-9
        elif p.replay:
            assert abs(p.stop_excess_dd + p.replay["worst_excess_dd"]) < 1e-9
            assert p.review_uw_days == p.replay["longest_excess_uw_days"] and p.replay["window"] == P.REPLAY_WINDOW
        else:
            assert p.stop_excess_dd == P.DEFAULT_STOP_EXCESS_DD and p.basis == P.DEFAULT_BASIS


def _series(vals, start="2026-10-01"):
    return pd.Series(vals, index=pd.date_range(start, periods=len(vals), freq="D"))


def test_check_states():
    pod = P.PODS["multiplier_c1"]
    core = _series([1.0] * 10)
    up = P.excess_curve(_series([1.0 + 0.001 * i for i in range(10)]), core)
    assert P.check(pod, up, {"mu_hi_cs": 0.5})["stop_state"] == "ok"
    crash = P.excess_curve(_series([1.0, 1.0, 0.95, 0.88, 0.85, 0.85, 0.86, 0.86, 0.86, 0.86]), core)
    c = P.check(pod, crash, {"mu_hi_cs": 0.1})
    assert c["stop_state"] == "stopped" and c["dd"] < -pod.stop_excess_dd and c["uw_days"] == 8
    mild = P.excess_curve(_series([1.0, 0.99, 0.985, 0.99]), _series([1.0] * 4))
    assert P.check(pod, mild, {"mu_hi_cs": -0.01})["stop_state"] == "review"               # 前向上界 < 0 ⇒ 提请退场
    assert P.check(pod, None, {})["stop_state"] == "unreadable"
    assert P.check(P.PODS["core_cap_c40"], up, {})["stop_state"] == "n/a"


def test_market_neutral_and_ticket_books_use_their_own_curve():
    """套息 / 单票对 ① 的「超额」主要是 ① 自己的涨跌(① 跌 ⇒ 平着的书「超额」为正):用自己的 NAV。"""
    assert {p.id for p in P.PODS.values() if p.ruler == "own"} == {"carry_hl", "r_v2", "r_v4"}
    flat = _series([1.0] * 5)
    assert P.check(P.PODS["r_v2"], P.own_curve(flat), {})["dd"] == 0.0


def test_role_sentences_say_reflection_is_execution_detail():
    assert "执行细节" in P.role_sentence(P.PODS["tom_overlay_10"])
    assert "读因" in P.role_sentence(P.PODS["treatment_tilt"])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
