"""T-395 / S-890:「状态取长处 v2」纸面前向账 —— 内核与研究脚本逐日相同、开账一次、晚到的源要等、拿不到的写明、不进真钱路径。"""
from __future__ import annotations

import ast
import asyncio
import datetime as dt
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import src.data.universe.state_book as sb  # noqa: E402

D0 = dt.date(2023, 1, 1)


def _research():
    spec = importlib.util.spec_from_file_location("s869_research", ROOT / "docs/research/s869_strategy_state.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _synthetic(n_days: int = 900, seed: int = 395):
    rng = np.random.default_rng(seed)
    days = [D0 + dt.timedelta(days=i) for i in range(n_days)]
    t = np.sign(np.cumsum(rng.normal(0, 1, n_days)) + 1e-9)
    l = np.sign(np.sin(np.arange(n_days) / 37.0) + 1e-9)
    labs = {d: {"R": "升", "W": "好", "T": "线下" if t[i] < 0 else "线上", "L": "抽" if l[i] < 0 else "注"} for i, d in enumerate(days)}
    names = ("A", "B", "C", "D")
    panel = {}
    for j, k in enumerate(names):
        start = 30 * j                                          # 成员起点不同 ⇒ 有的日子「不足 60 个观测」不可持有
        panel[k] = {d: float(rng.normal(0.0004 * (j + 1), 0.01 * (j + 1))) for d in days[start:]}
    return days, labs, panel


def test_kernel_equals_the_research_walk_on_a_fixed_roster() -> None:
    """生产内核(scaled + step + 格子)与 `s869_strategy_state.walk` 在同一份输入上逐日相同(名单固定 = S-890 的做法)。"""
    m = _research()
    days, labs, panel = _synthetic()
    roster = {"T线下·L抽": ["A", "C"], "T线下·L注": [], "T线上·L抽": ["B"], "T线上·L注": ["A", "B", "C", "D"]}
    months = [d for i, d in enumerate(days) if (i == 0 or d.month != days[i - 1].month) and (d - days[0]).days >= 60]
    tables = {mm: {"strength": roster, "good": []} for mm in months}
    sc_r = m._scaled(panel)
    res = m.walk(labs, tables, sc_r, m.G2, "cond")["series"]
    sc = {k: sb.scaled(v) for k, v in panel.items()}
    assert all(abs(sc[k][d][0] - sc_r[k][d]) < 1e-15 for k in panel for d in sc_r[k]) and all(set(sc[k]) == set(sc_r[k]) for k in panel)
    mine_roster = {f"{c[1:3]}·{c[-1]}": tuple(v) for c, v in roster.items()}
    n = 0
    for d, r in res.items():
        lab = labs.get(d - dt.timedelta(days=1))
        c = sb.cell_of("TxL", -1.0 if lab["T"] == "线下" else 1.0, -1.0 if lab["L"] == "抽" else 1.0, None)
        mine, _ = sb.step(list(mine_roster.get(c, ())), sc, d)
        assert abs(mine - r) < 1e-15, (d, mine, r)
        n += 1
    assert n > 700


def test_lead_axis_uses_only_strictly_earlier_values_and_needs_365_of_them() -> None:
    vals = {D0 + dt.timedelta(days=i): float(np.sin(i / 9.0)) for i in range(500)}
    lab = sb.lead_labels(vals)
    first = D0 + dt.timedelta(days=365)
    assert min(lab) == first, "更早的值不足 365 个的日子没有状态"
    prior = [vals[D0 + dt.timedelta(days=i)] for i in range(365)]
    assert lab[first] == (vals[first] > np.mean(prior))
    later = {**vals, **{d: v + 100 for d, v in vals.items() if d > first + dt.timedelta(days=50)}}
    lab2 = sb.lead_labels(later)
    assert all(lab2[d] == lab[d] for d in lab if d <= first + dt.timedelta(days=50)), "后来的值不许改变更早的标签"


def test_cells_follow_the_registered_axes() -> None:
    assert sb.cell_of("TxLEAD", -0.13, None, True) == "线下·主流领"
    assert sb.cell_of("TxLEAD", 0.02, -0.04, False) == "线上·二线领"
    assert sb.cell_of("TxL", -0.13, None, True) is None, "需要的轴缺了 ⇒ 没有格子"
    assert sb.cell_of("TxL", -0.13, -0.05, None) == "线下·抽" and sb.cell_of("T_ONLY", 0.0, None, None) == "线上"
    assert sb.cell_of("HOLD_ALL", None, None, None) == "全部"


def test_rosters_are_the_frozen_november_ones_and_every_member_is_accounted_for() -> None:
    assert sb.ROSTER_MONTH == "2026-11-01" and sb.START == "2026-11-15"
    assert sb.ROSTERS["TxLEAD"]["线下·主流领"] == ("s823_r6",)
    assert sb.ROSTERS["TxLEAD"]["线上·主流领"] == ("X1V", "R-v2", "carry_b_top_rc")
    assert sb.ROSTERS["T_ONLY"]["线下"] == ("XAUUSD",)
    assert set(sb.ROSTERS["HOLD_ALL"]["全部"]) == set(sb.PANEL) and len(sb.PANEL) == 26
    for arm, cells in sb.ROSTERS.items():
        for c, names in cells.items():
            assert set(names) <= set(sb.PANEL), (arm, c)
    assert set(sb.SOURCES) | set(sb.UNAVAILABLE) | set(sb.EXCLUDED) == set(sb.PANEL)
    assert not (set(sb.SOURCES) & set(sb.UNAVAILABLE)) and "carry_b_top_rc" in sb.EXCLUDED
    assert {"s823_r6", "s819_short_s015", "s819_short_s030"} <= set(sb.SOURCES), "S-898:T-406 的三条已接"
    assert sb.SOURCES["s823_r6"][1] is True and sb.SOURCES["s819_short_s015"][1] is False, "R6 占本金扣现金;闸门空不扣"
    assert "S642" in sb.SOURCES and "S642" not in sb.UNAVAILABLE, "T-428:S-642 空头臂已接进纸面账"


def test_excess_and_weekend_legs() -> None:
    raw = {D0 + dt.timedelta(days=i): 0.01 for i in range(5)}
    cash = {D0 + dt.timedelta(days=1): 0.001, D0 + dt.timedelta(days=3): 0.002}
    ex = sb.excess(raw, cash, True)
    assert [round(ex[D0 + dt.timedelta(days=i)], 6) for i in range(5)] == [0.01, 0.009, 0.009, 0.008, 0.008], "向前沿用;最早一天之前 = 0"
    assert sb.excess(raw, cash, False) == raw, "R-v2 / 闸门空不扣现金"
    fri = dt.date(2026, 11, 13)
    r, known = sb.extend_weekend({fri - dt.timedelta(days=1): 0.01, fri: 0.02})
    assert known == fri + dt.timedelta(days=2) and r[fri + dt.timedelta(days=1)] == 0.0 and r[fri + dt.timedelta(days=2)] == 0.0
    _, known = sb.extend_weekend({dt.date(2026, 11, 11): 0.0})
    assert known == dt.date(2026, 11, 11)


def _inputs(cutoff: dt.date, late: dict | None = None, lead_majors: bool = True):
    days = [dt.date(2026, 5, 1) + dt.timedelta(days=i) for i in range((cutoff - dt.date(2026, 5, 1)).days + 1)]
    rng = np.random.default_rng(7)
    rets, known = {}, {}
    for k in sb.SOURCES:
        last = (late or {}).get(k, cutoff)
        rets[k] = {d: float(rng.normal(0.0005, 0.01)) for d in days if d <= last}
        known[k] = last
    t = {d: (-0.1 if d >= dt.date(2026, 11, 10) else 0.05) for d in days}           # 11-10 起线下
    l = {d: -0.04 for d in days}
    lead = {d: lead_majors for d in days}
    return {"t": t, "l": l, "lead": lead, "rets": rets, "known": known, "missing": {}}


def test_plan_opens_once_names_what_cannot_be_held_and_waits_for_late_sources(monkeypatch) -> None:
    monkeypatch.setattr(sb, "SOURCE_OUTAGES", ())           # 这里考平常的晚到规则;停供窗口另有一条测试
    cut = dt.date(2026, 11, 20)
    p = sb.plan_rows(_inputs(cut), {}, cut.isoformat())
    by = {}
    for r in p["nav"]:
        by.setdefault(r["arm"], []).append(r)
    assert set(by) == set(sb.ARMS)
    assert all(v[0]["d"] == sb.START and v[0]["nav"] == 1.0 and v[0]["ret"] is None for v in by.values())
    assert all(v[-1]["d"] == cut.isoformat() for v in by.values())
    st = [h for h in p["holdings"] if h["arm"] == "TxLEAD" and h["key"] == "_state"]
    assert st and all("线下·主流领;持有 1 / 名单 1" in h["note"] for h in st), "S-898:R6 接上之后这一格有东西可拿"
    r6 = [h for h in p["holdings"] if h["arm"] == "TxLEAD" and h["key"] == "s823_r6"]
    assert len(r6) == len(st) and all(0 < h["weight"] <= sb.MAX_SCALE for h in r6)
    assert any(r["ret"] not in (None, 0.0) for r in by["TxLEAD"])
    assert all(h["as_of"] < "2026-11-20" for h in p["holdings"]), "持仓行记在决定那天(d − 1)"
    t_only = [h for h in p["holdings"] if h["arm"] == "T_ONLY" and h["key"] == "XAUUSD"]
    assert t_only and all(0 < h["weight"] <= sb.MAX_SCALE for h in t_only), "线下 ⇒ 只拿金"
    assert p["now"]["TxLEAD"]["cell"] == "线下·主流领" and p["now"]["TxLEAD"]["cannot_hold"] == {}

    # 二线领那一格(T-428 接上 S642 之后):S736_published 拿不到要写明,S642 与闸门空两档拿得到
    q = sb.plan_rows(_inputs(cut, lead_majors=False), {}, cut.isoformat())
    st = [h for h in q["holdings"] if h["arm"] == "TxLEAD" and h["key"] == "_state"]
    assert st and all("线下·二线领;持有 3 / 名单 4;拿不到 S736_published" in h["note"] for h in st), st[0]["note"]
    assert {h["key"] for h in q["holdings"] if h["arm"] == "TxLEAD"} == {"_state", "S642", "s819_short_s015", "s819_short_s030"}
    assert set(q["now"]["TxLEAD"]["cannot_hold"]) == {"S736_published"}

    # 金晚到一天:T_ONLY 停在前一天等它;HOLD_ALL 也等;TxLEAD 不拿金,照写
    p2 = sb.plan_rows(_inputs(cut, late={"XAUUSD": cut - dt.timedelta(days=1)}), {}, cut.isoformat())
    last = {a: max(r["d"] for r in p2["nav"] if r["arm"] == a) for a in sb.ARMS}
    assert last["T_ONLY"] == "2026-11-19" and last["HOLD_ALL"] == "2026-11-19" and last["TxLEAD"] == "2026-11-20"
    # 晚到超过 LAG_GRACE_DAYS:按不可持有记、写明,不再等
    p3 = sb.plan_rows(_inputs(cut, late={"XAUUSD": cut - dt.timedelta(days=5)}), {}, cut.isoformat())
    assert max(r["d"] for r in p3["nav"] if r["arm"] == "T_ONLY") == "2026-11-17"
    assert any("XAUUSD" in n and "晚到" in n for n in p3["notes"])


def test_a_known_outage_waits_instead_of_writing_cash_into_the_record() -> None:
    """S-898:CoinGecko 11-20 起停供,「谁在领」「稳定币」两条轴和风格 / Tom / R6 的源都断了。照原规则 3 天后会把
    「状态缺 = 现金」「成员晚到 = 不可持有」永久写进账里。已知停供窗口里的日子一直等;恢复后按同一条规则顺序写出。"""
    assert [x[:3] for x in sb.SOURCE_OUTAGES] == [("2026-11-19", "2026-12-01", "CoinGecko 订阅停(Jazz 11-21;12-01 恢复)")], "加一行 = 改规则,先记台账"
    day = dt.date
    assert sb.outage_reason(day(2026, 11, 18), day(2026, 11, 19), day(2026, 11, 27), axes=("lead",))
    assert sb.outage_reason(day(2026, 11, 17), day(2026, 11, 18), day(2026, 11, 27), axes=("lead",)) is None, "窗口之前的日子照原规则"
    assert sb.outage_reason(day(2026, 12, 1), day(2026, 12, 2), day(2026, 12, 8), members=("style_ai",))
    assert sb.outage_reason(day(2026, 11, 20), day(2026, 11, 21), day(2026, 12, 9), axes=("l",)) is None, "回填宽限过了不再等"
    assert sb.outage_reason(day(2026, 12, 2), day(2026, 12, 3), day(2026, 12, 5), axes=("lead",)) is None
    # 只管读 CG 的输入:趋势轴(币安)、股 / 金(EODHD)晚到不归它管
    assert sb.outage_reason(day(2026, 11, 21), day(2026, 11, 22), day(2026, 11, 27), axes=("t",)) is None
    assert sb.outage_reason(day(2026, 11, 21), day(2026, 11, 22), day(2026, 11, 27), members=("XAUUSD", "ACWI", "X1V", "核心")) is None
    assert sb.outage_reason(day(2026, 11, 21), day(2026, 11, 22), day(2026, 11, 27), members=("XAUUSD", "s823_r6"))
    assert all(sb.outage_reason(day(2026, 11, 21), day(2026, 11, 22), day(2026, 11, 27), members=(k,))
               for k in ("style_meme", "tom_pd13_eth", "s819_short_s030", "R-v2"))

    cg = [k for k in sb.SOURCES if k.startswith(("style_", "tom_pd13", "s823", "s819"))]
    stop = dt.date(2026, 11, 19)                            # CG 的最后一天

    def outage_inputs(cut):
        x = _inputs(cut, late={k: stop for k in cg})
        x["lead"] = {d: v for d, v in x["lead"].items() if d <= stop}
        x["l"] = {d: v for d, v in x["l"].items() if d < stop}
        return x
    cut = dt.date(2026, 11, 27)
    p = sb.plan_rows(outage_inputs(cut), {}, cut.isoformat())
    last = {a: max(r["d"] for r in p["nav"] if r["arm"] == a) for a in sb.ARMS}
    assert last == {"TxLEAD": "2026-11-19", "TxL": "2026-11-19", "T_ONLY": "2026-11-27", "HOLD_ALL": "2026-11-19"}, last
    assert not p["notes"] and not any(h["note"].startswith("状态缺") for h in p["holdings"]), "停供期间一行「状态缺 / 晚到」都不许落"
    assert set(p["waiting"]) == {"TxLEAD", "TxL", "HOLD_ALL"} and all("CoinGecko" in w for w in p["waiting"].values())

    assert "s823_r6" in p["waiting"]["TxLEAD"] and "(l)" in p["waiting"]["TxL"]
    # 停供窗口里,金(EODHD)晚到不受保护:T_ONLY 照原规则等 3 天、之后按不可持有记并写明
    gold_late = outage_inputs(cut)
    gold_late["rets"]["XAUUSD"] = {d: v for d, v in gold_late["rets"]["XAUUSD"].items() if d <= dt.date(2026, 11, 21)}
    gold_late["known"]["XAUUSD"] = dt.date(2026, 11, 21)
    pg = sb.plan_rows(gold_late, {}, cut.isoformat())
    assert max(r["d"] for r in pg["nav"] if r["arm"] == "T_ONLY") == "2026-11-24" and "T_ONLY" not in pg["waiting"]
    assert any(n.startswith("T_ONLY") and "XAUUSD" in n and "晚到" in n for n in pg["notes"])

    # 恢复、回填之后:等着的那些天按顺序写出,主臂在「线下 · 主流领」拿 R6
    cut2 = dt.date(2026, 12, 3)
    have = {a: (dt.date.fromisoformat(d), next(r["nav"] for r in p["nav"] if r["arm"] == a and r["d"] == d)) for a, d in last.items()}
    p2 = sb.plan_rows(_inputs(cut2), have, cut2.isoformat())
    days = sorted(r["d"] for r in p2["nav"] if r["arm"] == "TxLEAD")
    assert days[0] == "2026-11-20" and days[-1] == "2026-12-03" and len(days) == 14 and not p2["waiting"]
    assert all(h["weight"] > 0 for h in p2["holdings"] if h["arm"] == "TxLEAD" and h["key"] == "s823_r6")

    # 恢复了却一直没回填:宽限(停供结束 + 7 天)过了才按原规则落账,并写明
    cut3 = dt.date(2026, 12, 9)
    p3 = sb.plan_rows(outage_inputs(cut3), have, cut3.isoformat())
    txl = [h for h in p3["holdings"] if h["arm"] == "TxL" and h["key"] == "_state"]
    assert txl and txl[0]["as_of"] == "2026-11-19" and txl[0]["note"].startswith("状态缺")
    assert any("晚到" in n for n in p3["notes"])


def test_state_missing_waits_then_is_recorded_as_cash(monkeypatch) -> None:
    monkeypatch.setattr(sb, "SOURCE_OUTAGES", ())
    cut = dt.date(2026, 11, 20)
    x = _inputs(cut)
    x["l"] = {d: v for d, v in x["l"].items() if d != cut - dt.timedelta(days=1)}
    p = sb.plan_rows(x, {}, cut.isoformat())
    assert max(r["d"] for r in p["nav"] if r["arm"] == "TxL") == "2026-11-19", "前一天的 L 还没出 ⇒ 等"
    x["l"] = {d: v for d, v in x["l"].items() if d != dt.date(2026, 11, 16)}
    p = sb.plan_rows(x, {}, cut.isoformat())
    r17 = [r for r in p["nav"] if r["arm"] == "TxL" and r["d"] == "2026-11-17"]
    assert r17 and r17[0]["ret"] == 0.0
    assert any(h["note"].startswith("状态缺") for h in p["holdings"] if h["arm"] == "TxL" and h["as_of"] == "2026-11-16")


class _DB:
    def __init__(self):
        self.tables = {"forward_book_holdings": [], "forward_book_nav": []}

    async def get_all(self, tail):
        return [dict(r) for r in self.tables.get(tail.split("?")[0], [])]

    async def upsert(self, table, rows, on_conflict):
        keys = on_conflict.split(",")
        cur = {tuple(r[k] for k in keys): r for r in self.tables[table]}
        for r in rows:
            cur[tuple(r[k] for k in keys)] = dict(r)
        self.tables[table] = list(cur.values())
        return SimpleNamespace(ok=True, why=None)


def test_run_writes_from_start_never_rewrites_and_is_cheap_when_up_to_date(monkeypatch) -> None:
    import src.api.store as store
    db = _DB()
    state = {"cut": dt.date(2026, 11, 20), "calls": 0}

    async def fake_inputs(cutoff):
        state["calls"] += 1
        return _inputs(dt.date.fromisoformat(cutoff))
    monkeypatch.setattr(sb, "_get_all", db.get_all)
    monkeypatch.setattr(sb, "load_inputs", fake_inputs)
    monkeypatch.setattr(store, "supabase_upsert_table", db.upsert)
    sb._LAST_FULL.clear()
    assert asyncio.run(sb.run_state_book("2026-11-14"))["waiting"]
    r = asyncio.run(sb.run_state_book(sb.START))
    assert r["ok"] and r["nav_written"] == 4 and {x["nav"] for x in db.tables["forward_book_nav"]} == {1.0}, "开账那天收盘就有第一行"
    sb._LAST_FULL.clear()
    r = asyncio.run(sb.run_state_book("2026-11-20"))
    assert r["ok"] and r["nav_written"] == 4 * 5, r
    before = {(x["arm"], x["d"]): x["nav"] for x in db.tables["forward_book_nav"]}
    assert asyncio.run(sb.run_state_book("2026-11-20")) == {"ok": True, "up_to_date": "2026-11-20"}
    assert state["calls"] == 2
    sb._LAST_FULL.clear()
    asyncio.run(sb.run_state_book("2026-11-23"))
    after = {(x["arm"], x["d"]): x["nav"] for x in db.tables["forward_book_nav"]}
    assert all(after[k] == v for k, v in before.items()), "写过的天不改"
    assert max(d for (_, d) in after) == "2026-11-23" and len(after) == 4 * 9
    # 落后的臂(等成员的源)⇒ 同一个 cutoff 3 小时内只整段读一次
    db.tables["forward_book_nav"] = [x for x in db.tables["forward_book_nav"] if not (x["arm"] == "HOLD_ALL" and x["d"] == "2026-11-23")]
    t0 = dt.datetime(2026, 11, 24, 1, tzinfo=dt.timezone.utc)
    sb._LAST_FULL.update({"cutoff": "2026-11-23", "at": t0})
    assert "throttled" in asyncio.run(sb.run_state_book("2026-11-23", now=t0 + dt.timedelta(hours=1)))


def test_wired_into_the_hourly_loop_and_never_into_a_real_money_path() -> None:
    mult = (ROOT / "src/data/signals/multiplier.py").read_text(encoding="utf-8")
    assert "run_state_book" in mult and "from src.data.universe.state_book import run_state_book" in mult
    paths = list((ROOT / "src/data/execution").rglob("*.py")) + [ROOT / "src/api/routers/executor.py"]
    for p in paths:
        if not p.exists():
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                mod = getattr(node, "module", "") or ""
                names = [a.name for a in node.names]
                assert "state_book" not in mod and not any("state_book" in n for n in names), f"{p} 不许读纸面账"


def test_load_inputs_reads_every_source_and_says_which_it_could_not(monkeypatch) -> None:
    import pandas as pd
    import src.data.universe.forward_books as fb
    sb._S642_CACHE.clear()          # T-456:S-642 的结果按 cutoff 缓存在进程里 ⇒ 这条测试要一个干净的缓存
    days = pd.date_range("2024-01-01", "2026-11-14", freq="D")
    rng = np.random.default_rng(11)
    px = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, len(days))))
    closes = {k: pd.Series(px * (1 + i), index=days) for i, k in enumerate(("BTC", "ETH", "CORE"))}
    fund = {k: pd.Series(0.05, index=days) for k in ("BTC", "ETH", "CORE")}

    async def tom_inputs(end):
        return closes, fund
    cal = [d.date() for d in days if d >= pd.Timestamp("2026-04-01")]
    tables = {
        "state_daily": ([{"d": d.isoformat(), "feature": f, "value": v} for d in cal
                         for f, v in (("dist_200", -0.1), ("stable_supply_30d", -0.04), ("stable_lend_apy_7d", 4.0))]),
        "r_money_daily": [{"d": d.isoformat(), "nav": 1 + 0.001 * i} for i, d in enumerate(cal) if d >= dt.date(2026, 10, 19)],
        "ohlcv_daily": [{"trade_date": d.isoformat(), "close": 100 + i} for i, d in enumerate(cal) if d.weekday() < 5],
        "style_index_pit_daily": [{"d": d.isoformat(), "style": s, "ret": 0.001} for d in cal for s in sb.STYLES if s != "meme"],
    }
    lead_rows = [{"d": (dt.date(2019, 1, 1) + dt.timedelta(days=i)).isoformat(), "value": float(np.sin(i / 30))} for i in range(2870)]

    # T-428:S-642 的输入 —— 把 T-412 的 fixture 往后挪三年(2020-01-01 → 2023-01-01),
    # 让它落在 S642_FROM(2025-01-01)之后,好让真的 `_s642_inputs` + `_s642_member` 在假库上跑一遍
    import json
    fx642 = json.loads((ROOT / "tests/fixtures/s642_fixture.json").read_text())
    k642 = ("trade_date", "open", "high", "low", "close", "volume")
    shift = dt.timedelta(days=1096)

    def _sd(d) -> str:
        return (dt.date.fromisoformat(str(d)[:10]) + shift).isoformat()
    rows642 = []
    for s_, rs in fx642["bars"].items():
        for r in rs:
            row = dict(zip(k642, r))
            row["symbol"] = s_
            row["trade_date"] = _sd(row["trade_date"])
            rows642.append(row)
    gate642 = [{"d": _sd(d), "ret": r} for d, r in fx642["gate"]]

    async def get_all(tail):
        name = tail.split("?")[0]
        if name == "state_daily" and "style_rel_majors_30d" in tail:
            return lead_rows
        if name == "ohlcv_daily" and "source=eq.binance_hist" in tail:      # T-428:S-642 的日线
            return rows642
        if name == "style_index_pit_daily" and "style=eq.majors" in tail:  # T-428:S-642 的闸门
            return gate642
        return [dict(r) for r in tables.get(name, [])]
    gate = pd.Series(np.arange(len(days)) % 50 < 20, index=days)          # 开 20 天、关 30 天地轮
    daily_fund = {k: pd.Series(0.0001, index=days) for k in ("BTC", "ETH")}

    async def state_arms_inputs(end):
        return {k: closes[k] for k in ("BTC", "ETH")}, daily_fund, gate
    monkeypatch.setattr(fb, "tom_inputs", tom_inputs)
    monkeypatch.setattr(fb, "state_arms_inputs", state_arms_inputs)
    monkeypatch.setattr(sb, "_get_all", get_all)
    x = asyncio.run(sb.load_inputs("2026-11-14"))
    assert set(x["rets"]) == set(sb.SOURCES) - {"style_meme"} and x["missing"] == {"style_meme": "style_index_pit_daily meme 读不到"}
    assert x["known"]["s823_r6"] == dt.date(2026, 11, 14) and x["known"]["s819_short_s015"] == dt.date(2026, 11, 14)
    r6 = x["rets"]["s823_r6"]
    assert abs(r6[d := dt.date(2026, 11, 10)] - (sb._state_arm_members({k: closes[k] for k in ("BTC", "ETH")}, daily_fund, gate)[0]["s823_r6"][d]
                                                 - 4.0 / 100 / 365)) < 1e-12, "R6 占本金 ⇒ 扣现金"
    s15, s30 = x["rets"]["s819_short_s015"], x["rets"]["s819_short_s030"]
    live = [k for k in s15 if abs(s15[k]) > 1e-9 and k in s30]
    assert live and all(abs(s30[k] / s15[k] - 2.0) < 1e-9 for k in live), "闸门空不扣现金;s = 0.30 是 0.15 的两倍"
    assert x["known"]["X1V"] == dt.date(2026, 11, 14) and x["known"]["ACWI"] == dt.date(2026, 11, 15), "11-14 是周六;周五收盘 ⇒ 周末已知"
    assert x["lead"] and x["t"][dt.date(2026, 11, 14)] == -0.1
    cash = 4.0 / 100 / 365
    d = dt.date(2026, 11, 10)
    assert abs(x["rets"]["style_ai"][d] - (0.001 - cash)) < 1e-12, "占本金的扣现金"
    assert abs(x["rets"]["R-v2"][d] - (tables["r_money_daily"][22]["nav"] / tables["r_money_daily"][21]["nav"] - 1)) < 1e-12, "R-v2 不扣"
    p = sb.plan_rows(x, {}, "2026-11-14")
    assert {r["arm"] for r in p["nav"]} == set(sb.ARMS)


def test_the_daily_loops_run_off_the_event_loop() -> None:
    """S-862:每小时循环里的逐日 Python 循环要进线程,不然会卡住整个应用的事件循环。"""
    src = (ROOT / "src/data/universe/state_book.py").read_text(encoding="utf-8")
    assert "asyncio.to_thread(_kernel_members" in src and "asyncio.to_thread(plan_rows" in src


def test_state_arm_members_never_turn_a_missing_price_into_a_zero_return() -> None:
    """S-898 / I1:价格停在某一天、资金费与闸门照常往后走 ⇒ 闸门空与 R6 都只给到价格的最后一天(之后 = 等源,不是 0);
    闸门停得更早 ⇒ 闸门空只到「闸门最后一天 + 1」(用前一天的闸门),R6 不受影响。"""
    import pandas as pd
    days = pd.date_range("2024-01-01", "2026-11-22", freq="D")
    rng = np.random.default_rng(5)
    px = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.02, len(days)))), index=days)
    fund = {k: pd.Series(0.0001, index=days) for k in ("BTC", "ETH")}
    gate = pd.Series(False, index=days)                                   # 闸门一直关 ⇒ 每天都有空头收益
    stop = pd.Timestamp("2026-11-19")
    closes = {"BTC": px[px.index <= stop], "ETH": (px * 1.3)[px.index <= stop]}
    raw, missing = sb._state_arm_members(closes, fund, gate)
    assert not missing and {k: max(v) for k, v in raw.items()} == {k: stop.date() for k in ("s823_r6", "s819_short_s015", "s819_short_s030")}
    assert abs(raw["s819_short_s015"][stop.date()]) > 1e-6, "最后一个有价的日子是真收益"
    raw2, _ = sb._state_arm_members({"BTC": px, "ETH": px * 1.3}, fund, gate[gate.index <= pd.Timestamp("2026-11-15")])
    assert max(raw2["s819_short_s015"]) == dt.date(2026, 11, 16) and max(raw2["s823_r6"]) == dt.date(2026, 11, 22)
    _, miss = sb._state_arm_members({"BTC": px}, fund, gate)
    assert set(miss) == {"s819_short_s015", "s819_short_s030"} and "s823_r6" not in miss, "缺 ETH ⇒ 闸门空写进 missing,不是 0"


# ── T-428:S-642 空头臂(T-412 的生产纯函数 `s642_short`)接进这本账 ────────────────────────────
S642_FIXTURE = ROOT / "tests" / "fixtures" / "s642_fixture.json"


def _s642_fixture() -> tuple[dict, dict, list]:
    import json
    fx = json.loads(S642_FIXTURE.read_text())
    keys = ("trade_date", "open", "high", "low", "close", "volume")
    bars = {s: [dict(zip(keys, r)) for r in rows] for s, rows in fx["bars"].items()}
    return fx, bars, [{"d": d, "ret": r} for d, r in fx["gate"]]


def test_s642_member_reproduces_the_research_family_curve_day_by_day() -> None:
    """卡 T-428 验收 ⑤:fixture 的信号窗口上,`_s642_member` 整段重算的逐日净值与研究族曲线逐日相同(≤ 1e-9)。

    fixture 的覆盖在段尾是「票开了就停」的导出形状(2022-02-05 起每天只剩 9–16 个符号),
    不是源停供 ⇒ 覆盖规则的截断点显式给到段末;生产路径走 `_s642_known_to`(另有一条测试)。"""
    fx, bars, gate_rows = _s642_fixture()
    seg = fx["meta"]["segment"]
    m = sb._s642_member(bars, gate_rows, fx["meta"]["signal_to"],
                        d_from=fx["meta"]["signal_from"], known_to=seg[1])
    exp = {dt.date.fromisoformat(d): float(v) for d, v in fx["expected"]}   # fixture 的键是字符串,nav 的键是 date
    seg0 = dt.date.fromisoformat(seg[0])
    assert m["nav"], "没算出净值"
    assert set(exp) <= set(m["nav"]), f"缺 {len(set(exp) - set(m['nav']))} 天"
    worst = max(abs(m["nav"][d] - v) / max(1.0, abs(v)) for d, v in exp.items())
    assert worst <= 1e-9, f"逐日净值最大相对差 {worst:.3e}"
    assert abs(m["nav"][seg0] - exp[seg0]) <= 1e-9, "段首净值也要一样"
    assert m["rets"] and max(m["rets"]) == dt.date.fromisoformat(seg[1]), "收益序列到段末"


def test_s642_stops_at_the_last_day_with_prices_instead_of_inventing_zeros() -> None:
    """卡 T-428 验收 ③(S-898 / I1):价格停在某天、闸门照常往后走 ⇒ 最后一个给出的日子 = 价格的最后一天。

    缺价的日子不许记成 0 收益(那是「没测到」,纸面账要等源);闸门停得更早 ⇒ 只到闸门最后一天。"""
    fx, bars, gate_rows = _s642_fixture()
    cut = "2022-02-04"                                   # 假装日线只到这天;闸门照常到 2022-11-05
    trimmed = {s: [r for r in rows if str(r["trade_date"])[:10] <= cut] for s, rows in bars.items()}
    trimmed = {s: r for s, r in trimmed.items() if r}
    m = sb._s642_member(trimmed, gate_rows, "2022-11-05", d_from=fx["meta"]["signal_from"])
    assert m["known_to"] == cut, m["known_to"]
    assert m["rets"], "票还开着(OGN 2022-01-21 进)⇒ 收益非空"
    assert max(m["rets"]) <= dt.date.fromisoformat(cut), "缺价的日子不许进这条序列"
    g2 = [r for r in gate_rows if r["d"] <= "2022-01-30"]
    m2 = sb._s642_member(trimmed, g2, "2022-11-05", d_from=fx["meta"]["signal_from"])
    assert m2["known_to"] == "2022-01-30", m2["known_to"]


# ── T-456:S-642 的并发片数 / 超时兜底 / 按 cutoff 缓存 ─────────────────────────────

CUT13 = "2026-11-13"


def test_s642_reads_with_at_most_four_shards() -> None:
    """卡 T-456 验收 ①:分片并发 ≤ 4(§Seth-1123i ①:同一个进程里还有三十多条循环用同一个库)。"""
    assert sb.S642_SHARDS <= 4, f"S642_SHARDS = {sb.S642_SHARDS}(> 4):并发读把库打满"


def _minimal_env(monkeypatch):
    """给 `load_inputs` 造一个最小可用的假库:状态轴 / 风格 / 收盘 / 净值都在。
    S-642 那条读由调用方自己接管(慢读 / 计数 / 假结果)。"""
    import pandas as pd
    import src.data.universe.forward_books as fb
    days = pd.date_range("2025-01-01", "2026-11-14", freq="D")
    rng = np.random.default_rng(3)
    px = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, len(days))))
    closes = {k: pd.Series(px * (1 + i), index=days) for i, k in enumerate(("BTC", "ETH", "CORE"))}
    fund = {k: pd.Series(0.0001, index=days) for k in ("BTC", "ETH", "CORE")}
    cal = [d.date() for d in days]
    tables = {
        "state_daily": ([{"d": d.isoformat(), "feature": f, "value": v} for d in cal
                         for f, v in (("dist_200", -0.1), ("stable_supply_30d", -0.04),
                                      ("stable_lend_apy_7d", 4.0))]),
        "r_money_daily": [{"d": d.isoformat(), "nav": 1 + 0.0005 * i} for i, d in enumerate(cal)],
        "ohlcv_daily": [{"trade_date": d.isoformat(), "close": 100 + i}
                        for i, d in enumerate(cal) if d.weekday() < 5],
        "style_index_pit_daily": [{"d": d.isoformat(), "style": s, "ret": 0.001}
                                  for d in cal for s in sb.STYLES],
    }
    lead_rows = [{"d": (dt.date(2019, 1, 1) + dt.timedelta(days=i)).isoformat(),
                  "value": float(np.sin(i / 30))} for i in range(2870)]

    async def tom_inputs(end):
        return closes, fund

    gate = pd.Series(np.arange(len(days)) % 50 < 20, index=days)
    daily_fund = {k: pd.Series(0.0001, index=days) for k in ("BTC", "ETH")}

    async def state_arms_inputs(end):
        return {k: closes[k] for k in ("BTC", "ETH")}, daily_fund, gate

    async def get_all(tail):
        name = tail.split("?")[0]
        if name == "state_daily" and "style_rel_majors_30d" in tail:
            return lead_rows
        return [dict(r) for r in tables.get(name, [])]

    monkeypatch.setattr(fb, "tom_inputs", tom_inputs)
    monkeypatch.setattr(fb, "state_arms_inputs", state_arms_inputs)
    monkeypatch.setattr(sb, "_get_all", get_all)
    sb._S642_CACHE.clear()
    return closes


def test_s642_read_timeout_writes_missing_and_leaves_the_other_members_alone(monkeypatch) -> None:
    """卡 T-456 验收 ②:读 + 算超过预算 ⇒ 当轮 S642 进 `missing`(读不到 ≠ 收益 0),其它成员照常。

    假的慢输入:`_s642_inputs` 睡到超时 ⇒ `asyncio.wait_for` 兜住 ⇒ S642 当不可持有,
    不许进 `rets`(那就是把「读不到」写成收益 0)。"""
    _minimal_env(monkeypatch)

    async def slow_inputs(cutoff):
        await asyncio.sleep(30)
        return {}, []

    monkeypatch.setattr(sb, "_s642_inputs", slow_inputs)
    monkeypatch.setattr(sb, "S642_TIMEOUT_S", 0.05)
    x = asyncio.run(sb.load_inputs(CUT13))
    assert "S642" not in x["rets"], "超时的 S-642 不许进 rets(不许写成收益 0)"
    assert "S642" in x["missing"] and "读 + 算超过" in x["missing"]["S642"], x["missing"]
    assert set(x["missing"]) == {"S642"}, f"只有 S642 该缺:{x['missing']}"
    for k in ("核心", "X1V", "ACWI", "XAUUSD", "R-v2", "style_ai", "s823_r6", "s819_short_s015"):
        assert k in x["rets"], f"超时不该影响 {k}"
    assert x["missing"]["S642"].endswith("下一轮再试"), "超时要写明下一轮再试"


def test_s642_timeout_does_not_cache_so_the_next_round_tries_again(monkeypatch) -> None:
    """超时不缓存:下一轮还要再试(§Seth-1123i ①:当轮写 missing,下一轮再试)。"""
    _minimal_env(monkeypatch)
    calls = {"n": 0}

    async def slow_inputs(cutoff):
        calls["n"] += 1
        await asyncio.sleep(30)
        return {}, []

    monkeypatch.setattr(sb, "_s642_inputs", slow_inputs)
    monkeypatch.setattr(sb, "S642_TIMEOUT_S", 0.05)
    asyncio.run(sb.load_inputs(CUT13))
    asyncio.run(sb.load_inputs(CUT13))
    assert calls["n"] == 2, f"超时的结果不该缓存(读了 {calls['n']} 次)"
    assert CUT13 not in sb._S642_CACHE


def test_s642_result_is_cached_per_cutoff_so_the_same_day_is_not_read_twice(monkeypatch) -> None:
    """§Seth-1123j ③:同一个 cutoff 不重读 —— 缓存命中不发第二次读。"""
    _minimal_env(monkeypatch)
    calls = {"n": 0}

    async def fake_inputs(cutoff):
        calls["n"] += 1
        return {}, []

    def fake_member(bars, gate_rows, cutoff, d_from=None, known_to=None):
        return {"rets": {dt.date(2026, 11, 12): 0.001}, "nav": {}, "known_to": CUT13, "reason": ""}

    monkeypatch.setattr(sb, "_s642_inputs", fake_inputs)
    monkeypatch.setattr(sb, "_s642_member", fake_member)
    x1 = asyncio.run(sb.load_inputs(CUT13))
    x2 = asyncio.run(sb.load_inputs(CUT13))
    assert calls["n"] == 1, f"同一个 cutoff 读了 {calls['n']} 次(缓存没命中)"
    assert "S642" in x1["rets"] and "S642" in x2["rets"], "缓存命中也要给 S642 的收益"
    assert x1["rets"]["S642"] == x2["rets"]["S642"]
    assert CUT13 in sb._S642_CACHE
    sb._S642_CACHE.clear()

