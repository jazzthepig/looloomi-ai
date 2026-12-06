"""S-968(Jazz 12-04「继续开发 回到高维」):⓪ 进名册 —— 系统的盯盘清单与 Jazz 的判断各一条 ① × 在场 / 现金的腿,
按 ⓪ 的尺记(削掉的回撤 + 水下天数,对 ①);永不从 ① 拨钱,动手是 Jazz 的签。"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.accounting import pods as P  # noqa: E402
from src.data.accounting.registry import BOOKS  # noqa: E402
from src.data.allocation import allocator as A  # noqa: E402
from src.data.universe import cis_default as CD  # noqa: E402


def _s(vals, start="2026-11-29"):
    return pd.Series(vals, index=pd.date_range(start, periods=len(vals), freq="D"))


def test_zero_books_are_in_the_roster_with_their_own_arms():
    by = {b.id: b for b in BOOKS}
    for bid, arm in (("zero_chk", CD.ARM_ZERO_CHK), ("zero_jazz", CD.ARM_ZERO_JAZZ)):
        b = by[bid]
        assert b.layer == "⓪" and b.status == "paper" and not b.cycle and b.arm == arm
        assert b.table == "forward_book_nav" and b.filters == {"book": f"eq.{CD.ZERO_BOOK}"}
        p = P.PODS[bid]
        assert p.role == "zero" and p.ruler == "zero" and p.stop_excess_dd is None and p.review_uw_days is None


def test_zero_view_measures_drawdown_cut_and_underwater_against_core():
    core = _s([1.0, 0.95, 0.90, 0.85, 0.88])
    leg = _s([1.0, 0.95, 0.95, 0.95, 1.01])                    # 第二天起现金,最后一天回到场里并创新高
    z = P.zero_view(leg, core)
    assert z["max_dd"] == pytest.approx(-0.05) and z["core_max_dd"] == pytest.approx(-0.15)
    assert z["dd_cut"] == pytest.approx(0.10) and z["uw_days"] == 0 and z["core_uw_days"] == 4
    assert z["excess"] == pytest.approx(1.01 / 0.88 - 1, abs=1e-5) and z["stop_state"] == "n/a"
    assert P.zero_view(_s([1.0, 0.95, 0.95]), core)["uw_days"] == 2
    assert P.zero_view(None, core)["stop_state"] == "unreadable"
    assert P.zero_view(_s([1.0], "2026-12-10"), core)["stop_state"] == "unreadable"


def test_zero_never_takes_capital_from_core_but_reports_its_ruler():
    assert "Jazz 的签" in A.pod_gate("zero_chk", {"role": "zero", "ruler": "zero"})
    navs = {"zero_chk": _s([1.0, 0.95, 0.95, 0.95, 0.95])}
    st = A.pod_state("zero_chk", navs, pd.Timestamp("2026-12-03"), _s([1.0, 0.95, 0.90, 0.85, 0.88]))
    assert st["role"] == "zero" and st["stop_state"] == "n/a" and st["dd_cut"] == pytest.approx(0.10)


def test_decision_record_and_proof_carry_the_zero_ruler():
    from src.data.accounting.proof import proof_rows
    from src.data.execution import decision_record as DR
    idx = pd.date_range("2026-10-01", "2026-12-03", freq="D")
    core = pd.Series([1.0 - 0.002 * i for i in range(len(idx))], index=idx)
    leg = core.where(idx < "2026-11-30", core.loc["2026-11-29"])
    leg = leg[leg.index >= "2026-11-30"] / float(leg.loc["2026-11-30"])
    navs = {"core_cap": core, "zero_chk": leg}
    v = DR.pod_views(navs, list(BOOKS), "2026-12-03")["zero_chk"]
    assert v["budget"] == 0.0 and v["check"]["dd_cut"] > 0 and "Jazz 的签" in v["sentence"]
    s = DR.pod_sentence(v["check"], v["spec"])
    assert "⓪ 的尺" in s and "浅" in s
    rows = {r["id"]: r for r in proof_rows([b for b in BOOKS if b.id in ("core_cap", "zero_chk")], navs, core, {},
                                           pd.Timestamp("2026-12-03"))}
    zr = rows["zero_chk"]["zero_ruler"]
    assert zr["dd_cut"] > 0 and zr["core_max_dd"] < zr["max_dd"] and "zero_ruler" not in rows["core_cap"]


def test_cis_default_rebases_zero_legs_at_start_and_writes_them_to_their_own_book():
    nav = _s([0.8, 0.9, 1.2, 1.1], "2026-11-28")
    seg = CD.from_start(nav, pd.Timestamp(CD.START))
    assert seg.index[0] == pd.Timestamp(CD.START) and seg.iloc[0] == 1.0 and seg.iloc[-1] == pytest.approx(1.1 / 1.2)
    src = (ROOT / "src/data/universe/cis_default.py").read_text(encoding="utf-8")
    assert "px.append_rows(ZERO_BOOK, arm" in src and "from_start(core_chk" in src


def test_registry_reads_filtered_arms_separately(monkeypatch):
    import asyncio

    import src.data.style.header as hdr
    from src.data.accounting import registry as R
    seen = []

    async def fake(table, params):
        seen.append((table, params.get("book")))
        if table == "forward_book_nav":
            return [{"d": "2026-11-30", "arm": "ZERO_CHK", "nav": 1.0}, {"d": "2026-12-01", "arm": "ZERO_CHK", "nav": 1.01}]
        return []

    async def no_core(*a, **k):
        return None
    monkeypatch.setattr(hdr, "_read_all", fake)
    monkeypatch.setattr(R, "core_nav", no_core)
    navs, _ = asyncio.run(R.load_navs())
    assert ("forward_book_nav", "eq.zero") in seen and float(navs["zero_chk"].iloc[-1]) == 1.01


def test_db_checks_accept_every_pod_role_and_ruler():
    """12-06:S-968 加了 role / ruler = zero,库里 decision_pods_daily 的 check 没跟上 ⇒ 决策记录 12-04 / 05 每小时 400。
    钉住:最近一次定义这两个 check 的迁移,要收下 pods.ROLES / RULERS 的每一个值。"""
    import re
    migs = sorted((ROOT / "migrations").glob("*.sql"))
    for name, values in (("decision_pods_daily_role_check", P.ROLES), ("decision_pods_daily_ruler_check", P.RULERS)):
        last = [m for m in migs if f"add constraint {name}" in m.read_text(encoding="utf-8")][-1]
        body = last.read_text(encoding="utf-8")
        seg = body[body.index(f"add constraint {name}"):]
        seg = seg[:seg.index(";")]
        got = set(re.findall(r"'([a-z_]+)'::text", seg))
        assert set(values) <= got, f"{last.name}: {name} 少了 {sorted(set(values) - got)}"
