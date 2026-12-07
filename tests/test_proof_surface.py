"""T-053:证据面与配置层同一口径;读不到 ≠ 0;不满 60 天只描述;有警示 / 退役单列;对外文字不下结论。"""
import json

import numpy as np
import pandas as pd

from src.data.accounting.proof import HOW_TO_READ, evidence_class, proof_rows
from src.data.accounting.registry import Book
from src.data.allocation import allocator as al


def _nav(days, drift, seed):
    r = np.random.default_rng(seed).normal(drift, 0.02, len(days))
    return pd.Series(np.cumprod(1 + r), index=days)


def test_classes():
    assert evidence_class("retired_by_design", "", 200) == "retired"
    assert evidence_class("paper", "数字不可信", 200) == "caveat"
    assert evidence_class("paper", "", al.MIN_DAYS) == "forward"
    assert evidence_class("paper", "", al.MIN_DAYS - 1) == "forward_young"


def test_rows_share_the_allocation_window_and_bound():
    days = pd.date_range(pd.Timestamp(al.INCEPTION) - pd.Timedelta(days=20), periods=120, freq="D")
    core = _nav(days, 0.001, 1)
    books = [Book("core_cap", "①", "core", "c", "t", "arms"), Book("x", "②", "x", "c", "t", "arms"),
             Book("dead", "④", "d", "c", "t", "plain", status="retired_by_design"),
             Book("gone", "②", "g", "c", "t", "arms")]
    navs = {"x": _nav(days, 0.002, 2), "dead": _nav(days, 0.0, 3)}
    rows = {r["id"]: r for r in proof_rows(books, navs, core, {"x": {"weight": 0.0, "d": "2026-12-01"}}, days[-1])}
    assert rows["x"]["window"][0] == al.INCEPTION
    ev = al.evidence(al.forward_window(navs["x"], days[-1]), al.forward_window(core, days[-1]))
    assert rows["x"]["anytime_lower_bound_ann"] == ev["mu_lo_cs"] and rows["x"]["forward_days"] == ev["n_days"]
    assert rows["dead"]["evidence_class"] == "retired"
    assert rows["gone"]["evidence_class"] == "no_record"
    assert rows["core_cap"]["l3_weight"] is None
    json.dumps(list(rows.values()), allow_nan=False)


def test_young_books_get_no_annualised_figures():
    """12-07:4 天的书在接口里写着 +558%/年 —— 页面不年化,但 agent 读的是接口。不满 MIN_DAYS ⇒ 年化三项一律 None,
    期间数字(total / excess_vs_core)照给;满 MIN_DAYS 的书不受影响。"""
    days = pd.date_range(pd.Timestamp(al.INCEPTION) - pd.Timedelta(days=5), periods=al.MIN_DAYS + 40, freq="D")
    core = _nav(days, 0.001, 1)
    books = [Book("core_cap", "①", "core", "c", "t", "arms"), Book("old", "②", "o", "c", "t", "arms"),
             Book("young", "②", "y", "c", "t", "arms")]
    young_nav = _nav(days, 0.01, 4)
    young_nav[young_nav.index < days[-5]] = np.nan                 # 只有最后 5 天 ⇒ 4 个前向日
    rows = {r["id"]: r for r in proof_rows(books, {"old": _nav(days, 0.002, 2), "young": young_nav}, core, {}, days[-1])}
    y, o = rows["young"], rows["old"]
    assert y["evidence_class"] == "forward_young" and y["forward_days"] < al.MIN_DAYS
    assert y["excess_ann"] is None and y["excess_vol_ann"] is None and y["anytime_lower_bound_ann"] is None
    assert y["excess_vs_core"] is not None and y["total_return"] is not None
    assert o["evidence_class"] == "forward" and o["excess_ann"] is not None and o["anytime_lower_bound_ann"] is not None
    # 判据是天数不是等级:带警示的书只有 4 天,也不给年化(上线当天 r_v4 是 caveat、5 天、+1525%/年)
    cav = {r["id"]: r for r in proof_rows([Book("core_cap", "①", "core", "c", "t", "arms"),
                                           Book("cav", "单票", "c", "c", "t", "arms", caveat="比法事先写死")],
                                          {"cav": young_nav}, core, {}, days[-1])}["cav"]
    assert cav["evidence_class"] == "caveat" and cav["excess_ann"] is None and cav["anytime_lower_bound_ann"] is None
    assert "whatever its evidence class" in HOW_TO_READ["excess_ann"]


def test_public_text_has_no_verdicts():
    text = json.dumps(HOW_TO_READ, ensure_ascii=False).lower()
    for w in ("outperforms", "beats", "positive edge", "buy", "sell"):
        assert w not in text


def test_public_text_describes_the_core_as_it_is_now():
    """S-556:10-12 收盘起 ① 不设单币上限;对外说明不能还写「单币 ≤ 40%」而不注明日期。"""
    t = HOW_TO_READ["excess_vs_core"]
    assert "uncapped since" in t and "2026-10-12" in t
