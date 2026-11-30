"""山寨龙头腿(S-589)与灵活配置组合的前向账本:规则照预注册、开账前不写、开账后写一次不再改。"""
from __future__ import annotations

import asyncio
import math
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import src.data.universe.forward_books as fb  # noqa: E402


def _row(sym, f, o, mcap, vol, sup):
    return {"sym": sym, "f": f, "o": o, "mcap": mcap, "vol13": vol, "sup13": sup}


def test_alt_select_follows_the_preregistered_gates() -> None:
    rows = [_row("BTC", 90, 90, 2e12, 0.5, 0.0)]                                   # BTC 不进(在核心里)
    rows += [_row(f"A{i:02d}", 50 + i, 30 + i, 1e11 / (i + 1), 0.6, 0.0) for i in range(20)]
    rows += [_row("WILD", 99, 99, 9e10, 3.0, 0.0),                                  # 波动 > 中位数 × 1.5 ⇒ 出局
             _row("DILUTE", 99, 99, 8e10, 0.6, 0.25),                               # 13 周增发 25% ⇒ 出局
             _row("NOF", None, 50, 7e10, 0.6, 0.0)]                                 # 缺 F ⇒ 不算
    sel = fb.alt_select(rows)
    assert "BTC" not in sel["gate"] and "WILD" not in sel["gate"] and "DILUTE" not in sel["gate"] and "NOF" not in sel["gate"]
    assert len(sel["gate"]) <= fb.ALT_TOP_MCAP and len(sel["top"]) == fb.ALT_PICK
    assert set(sel["top"]) <= set(sel["gate"])
    best = max(sel["scores"], key=sel["scores"].get)
    assert best in sel["top"]
    assert set(sel["fo6"]) <= set(sel["gate"]) and len(sel["fo6"]) == fb.ALT_PICK


def test_fo6_ignores_size_and_vol_inside_the_gate() -> None:
    # S-591:门内最大最稳但 F / O 最差的名字,TOP6 会因为市值与波动把它选回来,FO6 不会
    rows = [_row("BIG", 10, 10, 1e12, 0.30, 0.0)]
    rows += [_row(f"S{i}", 60 + i, 60 + i, 1e10 / (i + 1), 0.60, 0.0) for i in range(7)]
    sel = fb.alt_select(rows)
    assert "BIG" in sel["gate"] and "BIG" not in sel["fo6"]
    assert sel["fo6"][0] == "S6"                                                    # F + O 最高
    assert sel["fo_scores"]["S6"] > sel["fo_scores"]["BIG"]


def test_vol_and_supply_from_price_and_mcap() -> None:
    from datetime import date, timedelta
    ser, p, units = [], 100.0, 1e6
    d0 = date(2026, 6, 1)
    for i in range(130):
        p *= math.exp(0.02 if i % 2 else -0.02)
        units *= 1.001                                                              # 每天 0.1% 增发
        ser.append(((d0 + timedelta(days=i)).isoformat(), p, p * units))
    vol, sup = fb.vol_and_supply(ser, ser[-1][0])
    assert vol and 0.3 < vol < 0.5                                                  # 每天 ±2% ⇒ 年化约 0.38
    assert sup and abs(sup - (1.001 ** 91 - 1)) < 0.01


def test_flex_step_is_the_weighted_sum_with_cash_at_zero() -> None:
    assert math.isclose(fb.flex_step(1.0, 0.10, -0.02), 1 + 0.35 * 0.10 - 0.50 * 0.02)
    assert math.isclose(sum(fb.FLEX_WEIGHTS.values()), 1.0)


class _DB:
    def __init__(self, extra=None):
        self.tables = {"forward_book_holdings": [], "forward_book_nav": [], **(extra or {})}

    async def get_all(self, tail):
        name = tail.split("?")[0]
        return [dict(r) for r in self.tables.get(name, [])]

    async def upsert(self, table, rows, on_conflict):
        keys = on_conflict.split(",")
        cur = {tuple(r[k] for k in keys): r for r in self.tables[table]}
        for r in rows:
            cur[tuple(r[k] for k in keys)] = dict(r)
        self.tables[table] = sorted(cur.values(), key=lambda r: (r.get("d") or r.get("as_of"), r["arm"]))
        return SimpleNamespace(ok=True, why=None)


def test_nothing_written_before_start_and_flex_combines_the_two_books(monkeypatch) -> None:
    import src.api.store as store
    from datetime import date, timedelta
    days = [(date(2026, 12, 24) + timedelta(days=i)).isoformat() for i in range(40)]
    core = [{"d": d, "nav": 1.0 + 0.01 * i} for i, d in enumerate(days)]
    w50 = [{"d": d, "nav": 1.0 + 0.002 * i} for i, d in enumerate(days) if d >= "2026-12-31"]
    db = _DB({"core_cap_daily": core, "world50_book_nav": w50})
    monkeypatch.setattr(fb, "_get_all", db.get_all)
    monkeypatch.setattr(store, "supabase_upsert_table", db.upsert)

    async def inputs(as_of):
        return [_row(s, 50 + i, 40 + i, 1e10 * (10 - i), 0.6, 0.0) for i, s in enumerate(["ETH", "SOL", "XRP", "BNB", "LINK", "AVAX", "UNI", "AAVE"])]

    async def px(keys, start, end):
        return {k: [(d, 100.0) for d in days if start <= d <= end] for k in keys}
    monkeypatch.setattr(fb, "alt_inputs", inputs)
    monkeypatch.setattr(fb, "prices", px)

    async def tom_stub(cutoff):
        return {"ok": True, "nav_written": 0}
    monkeypatch.setattr(fb, "run_tom_trader", tom_stub)
    r = asyncio.run(fb.run_forward_books(today="2026-10-16"))
    assert r["ok"] and r["preview"]["alt_top6"] and db.tables["forward_book_nav"] == []
    r = asyncio.run(fb.run_forward_books(today="2027-01-10"))
    assert r["ok"], r
    alt = [x for x in db.tables["forward_book_holdings"] if x["arm"] == "TOP6"]
    assert {x["as_of"] for x in alt} == {"2026-12-31"} and len(alt) == 6
    fo6 = [x for x in db.tables["forward_book_holdings"] if x["arm"] == "FO6"]
    assert len(fo6) == 6 and all(x["rule"] == fb.RULE_FO6 for x in fo6)
    assert {x["arm"] for x in db.tables["forward_book_nav"] if x["book"] == "alt_leaders"} == set(fb.ALT_ARMS)
    flex = [x for x in db.tables["forward_book_nav"] if x["book"] == "flex"]
    assert flex[0]["d"] == "2026-12-31" and flex[0]["nav"] == 1.0
    i0 = days.index("2026-12-31")
    d1 = flex[1]["d"]
    i1 = days.index(d1)
    want = 1 + 0.35 * (core[i1]["nav"] / core[i0]["nav"] - 1) + 0.50 * (w50[i1 - i0]["nav"] / w50[0]["nav"] - 1)
    assert math.isclose(flex[1]["nav"], want)
    before = {(x["book"], x["arm"], x["d"]): x["nav"] for x in db.tables["forward_book_nav"]}
    asyncio.run(fb.run_forward_books(today="2027-01-12"))
    after = {(x["book"], x["arm"], x["d"]): x["nav"] for x in db.tables["forward_book_nav"]}
    assert all(after[k] == v for k, v in before.items()), "写过的不再改"


def test_tom_trader_writes_once_from_its_start_and_never_rewrites(monkeypatch):
    """S-600:交易层前向 10-16 起;每轮整段重算敞口,只追加没写过的天;敞口在 −0.5 … 1.3。"""
    import pandas as pd
    import numpy as np
    import src.api.store as store
    days = pd.date_range("2024-01-01", "2026-11-10", freq="D")
    rng = np.random.default_rng(3)
    path = 100 * np.exp(np.cumsum(rng.normal(0, 0.03, len(days))))
    closes = {k: pd.Series(path * (1 + 0.1 * i), index=days) for i, k in enumerate(("BTC", "ETH", "CORE"))}
    fund = {"BTC": pd.Series(0.08, index=days), "ETH": pd.Series(0.08, index=days), "CORE": pd.Series(0.08, index=days)}
    db = _DB()

    async def inputs(end):
        e = pd.Timestamp(end)
        return {k: v[v.index <= e] for k, v in closes.items()}, fund
    monkeypatch.setattr(fb, "tom_inputs", inputs)
    monkeypatch.setattr(fb, "_get_all", db.get_all)
    monkeypatch.setattr(store, "supabase_upsert_table", db.upsert)
    assert asyncio.run(fb.run_tom_trader("2026-10-16"))["waiting"]
    r = asyncio.run(fb.run_tom_trader("2026-10-31"))
    assert r["ok"], r
    navs = [x for x in db.tables["forward_book_nav"] if x["book"] == "tom_trader"]
    assert {x["arm"] for x in navs} == set(fb.TOM_ARMS)
    assert min(x["d"] for x in navs) == fb.TOM_START and max(x["d"] for x in navs) == "2026-10-31"
    assert all(x["nav"] == 1.0 for x in navs if x["d"] == fb.TOM_START)
    w = [x["weight"] for x in db.tables["forward_book_holdings"] if x["book"] == "tom_trader"]
    assert w and min(w) >= -0.5 - 1e-9 and max(w) <= 1.3 + 1e-9
    before = {(x["arm"], x["d"]): x["nav"] for x in navs}
    closes = {k: v * 1.5 for k, v in closes.items()}                      # 源数据被改:写过的天不跟着改
    asyncio.run(fb.run_tom_trader("2026-11-05"))
    after = {(x["arm"], x["d"]): x["nav"] for x in db.tables["forward_book_nav"] if x["book"] == "tom_trader"}
    assert all(after[k] == v for k, v in before.items())
    assert max(d for (_, d) in after) == "2026-11-05"

    async def boom(end):
        raise AssertionError("已写到 cutoff 不该再读价格")
    monkeypatch.setattr(fb, "tom_inputs", boom)
    assert asyncio.run(fb.run_tom_trader("2026-11-05")) == {"ok": True, "up_to_date": "2026-11-05"}


def test_project_x_is_its_own_book_and_only_releases_volatility(monkeypatch):
    """Jazz 11-30:原有的系统、策略、规则不变;放开波动的版本叫 Project X —— 另一本账(book = project_x),
    臂与生产只差 vol 一个开关;PX_START 起只追加,写过的不改;tom_trader 一行都不碰。"""
    import pandas as pd
    import numpy as np
    import src.api.store as store
    assert fb.TOM_ARMS["CORE_X1V"][4] is True                                         # 生产不动
    assert set(fb.PX_ARMS) == {"PX_CORE_X1"}
    assert fb.PX_ARMS["PX_CORE_X1"][:4] == fb.TOM_ARMS["CORE_X1V"][:4] and fb.PX_ARMS["PX_CORE_X1"][4] is False
    days = pd.date_range("2024-01-01", "2026-12-31", freq="D")
    rng = np.random.default_rng(30)
    path = 100 * np.exp(np.cumsum(rng.normal(0.0005, 0.035, len(days))))
    closes = {"CORE": pd.Series(path, index=days)}
    fund = {"CORE": pd.Series(0.08, index=days)}
    db = _DB()

    async def inputs(end):
        e = pd.Timestamp(end)
        return {k: v[v.index <= e] for k, v in closes.items()}, fund
    monkeypatch.setattr(fb, "tom_inputs", inputs)
    monkeypatch.setattr(fb, "_get_all", db.get_all)
    monkeypatch.setattr(store, "supabase_upsert_table", db.upsert)

    async def no_extra(cutoff):
        return {"ok": True, "stub": True}
    monkeypatch.setattr(fb, "_px_extra", no_extra)                                    # 组合臂与 ⓪ 票臂另测(test_project_x.py)
    assert asyncio.run(fb.run_project_x(fb.PX_START))["waiting"]
    r = asyncio.run(fb.run_project_x("2026-12-15"))
    assert r["ok"], r
    navs = [x for x in db.tables["forward_book_nav"]]
    assert navs and {x["book"] for x in navs} == {"project_x"} and {x["arm"] for x in navs} == {"PX_CORE_X1"}
    assert min(x["d"] for x in navs) == fb.PX_START and max(x["d"] for x in navs) == "2026-12-15"
    assert all(x["nav"] == 1.0 for x in navs if x["d"] == fb.PX_START) and all(x["rule"] == fb.RULE_PX for x in navs)
    # 放开波动 ⇒ 每天的敞口不低于生产 X1V 在同一组输入上的敞口(缩放只降不加)
    from src.data.signals.tom import trade_path
    c = closes["CORE"][closes["CORE"].index <= pd.Timestamp("2026-12-15")]
    g_prod = trade_path(c, *fb.TOM_ARMS["CORE_X1V"][1:4], vol=True)
    hold = {x["as_of"]: x["weight"] for x in db.tables["forward_book_holdings"]}
    assert all(w >= float(g_prod.get(pd.Timestamp(d))) - 1e-12 for d, w in hold.items())
    before = {(x["arm"], x["d"]): x["nav"] for x in navs}
    asyncio.run(fb.run_project_x("2026-12-20"))
    after = {(x["arm"], x["d"]): x["nav"] for x in db.tables["forward_book_nav"]}
    assert all(after[k] == v for k, v in before.items()) and max(d for (_, d) in after) == "2026-12-20"


def test_mix_nav_is_a_constant_mix_with_drift_and_periodic_rebalance():
    """S-604 / Jazz 10-18:灵活组合前向 = 三条腿 + 现金的恒定配比,每 21 个共同日期回到目标。"""
    import pandas as pd
    days = pd.date_range("2026-10-16", periods=30, freq="B")
    flat = pd.Series(1.0, index=days)
    up = pd.Series([1.0] + [2.0] * 29, index=days)               # 第二天翻倍,之后不动
    nav = fb.mix_nav({"crypto": up, "equity": flat, "gold": flat}, {"crypto": 0.3, "equity": 0.3, "gold": 0.2})
    assert nav.iloc[0] == 1.0 and abs(nav.iloc[1] - 1.3) < 1e-12, "30% 的加密翻倍 ⇒ +30%"
    drift = {"crypto": 0.6 / 1.3, "equity": 0.3 / 1.3, "gold": 0.2 / 1.3}
    tv = sum(abs(drift[k] - w) for k, w in {"crypto": 0.3, "equity": 0.3, "gold": 0.2}.items())
    assert abs(nav.iloc[-1] - 1.3 * (1 - tv * fb.COST_CRYPTO)) < 1e-12, "第 21 天回到目标,付一次换手成本"
    assert abs(fb.mix_nav({"crypto": flat, "equity": flat, "gold": flat}, {"crypto": 0.3, "equity": 0.3, "gold": 0.2}).iloc[-1] - 1.0) < 1e-12
    assert set(fb.FLEX_X1V_ARMS) == {"T25", "T35", "H_T25"}
    for w, _ in fb.FLEX_X1V_ARMS.values():
        assert 0.3 <= sum(w.values()) <= 1.0 and 0.1 <= w["crypto"] <= 0.7


def test_flex_tradfi_legs_refresh_only_when_behind_the_last_weekday(monkeypatch):
    """10-18:ACWI / XAUUSD 只有周更,灵活组合三条臂一行都写不出来。腿落后于最后一个工作日 ⇒ 就地整段重取一次。"""
    import src.data.market.tradfi_history as th
    assert fb.last_weekday("2026-10-17") == "2026-10-16" and fb.last_weekday("2026-10-18") == "2026-10-16"
    assert fb.last_weekday("2026-10-19") == "2026-10-19"
    have = {"ACWI": ["2026-10-15"], "XAUUSD": ["2026-10-15", "2026-10-16"]}
    calls = []

    async def get_all(tail):
        sym = tail.split("symbol=eq.")[1].split("&")[0]
        return [{"trade_date": d, "close": 100.0} for d in have[sym]]

    async def refresh(c, start):
        calls.append((c.key, start))
        have[c.key] = have[c.key] + ["2026-10-16"]
        return {"ok": True}
    monkeypatch.setattr(fb, "_get_all", get_all)
    monkeypatch.setattr(th, "refresh_one", refresh)
    tf = asyncio.run(fb._flex_tradfi_legs("2026-10-17"))
    assert calls == [("ACWI", "2026-10-09")], "只重取落后的那条,从开账前一周起"
    assert tf["equity"].index[-1].date().isoformat() == "2026-10-16"
    calls.clear()
    asyncio.run(fb._flex_tradfi_legs("2026-10-18"))
    assert calls == [], "腿已到最后一个工作日 ⇒ 不再取"


def test_s797_shadow_arms_run_through_the_same_kernel_and_append_only(monkeypatch):
    """11-10 S-797:灵活组合多三条影子臂(T25_K / RB_T25 / STYLE_T25),同一个核;腿历史不够 ⇒ RB = T25;
    没有冻结风格表 ⇒ STYLE = T25;已写过的天不重写。"""
    import numpy as np
    import pandas as pd
    days = [d.date().isoformat() for d in pd.bdate_range("2026-10-16", periods=30)]
    rng = np.random.default_rng(797)
    cn = np.cumprod(1 + rng.normal(0, 0.03, 30))
    crypto = {d: float(v) for d, v in zip(days, cn)}
    tf = {"equity": pd.Series({pd.Timestamp(d): 100 + i for i, d in enumerate(days)}),
          "gold": pd.Series({pd.Timestamp(d): 50 + 0.5 * i for i, d in enumerate(days)})}

    async def get_all(tail):
        assert tail.startswith("state_daily?") and "order=" in tail
        return [{"d": d, "feature": "dist_200", "value": 0.05} for d in days] + \
               [{"d": d, "feature": "vratio_30_180", "value": 0.9} for d in days]
    monkeypatch.setattr(fb, "_get_all", get_all)
    monkeypatch.setattr(fb, "STYLE_TABLE_FROZEN", None)
    out = asyncio.run(fb._flex_dynamic_rows(crypto, tf, {}, days[-1]))
    by = {}
    for r in out["rows"]:
        by.setdefault(r["arm"], []).append(r)
    assert set(by) == set(fb.FLEX_DYN_ARMS_ALL) and all(len(v) == 30 for v in by.values())
    navs = {a: [r["nav"] for r in v] for a, v in by.items()}
    assert navs["RB_T25"] == navs["T25_K"] and navs["STYLE_T25"] == navs["T25_K"], "历史不够 / 没有冻结表 ⇒ 与常数臂逐日相同"
    assert out["weights"]["RB_T25"]["crypto"] == 0.30
    have = {(r["arm"], r["d"]): r["nav"] for r in out["rows"] if r["d"] <= days[20]}
    again = asyncio.run(fb._flex_dynamic_rows(crypto, tf, have, days[-1]))
    assert {r["d"] for r in again["rows"]} == set(days[21:]), "只追加没写过的天"
    monkeypatch.setattr(fb, "STYLE_TABLE_FROZEN", {"crypto": {"all": 0.0, "up_cold": 0.01}, "equity": {"all": 0.0, "up_cold": -0.01},
                                                   "gold": {"all": 0.0}})
    monkeypatch.setattr(fb, "STYLE_FROM", days[21])
    tilted = asyncio.run(fb._flex_dynamic_rows(crypto, tf, {}, days[-1]))
    t_nav = [r["nav"] for r in tilted["rows"] if r["arm"] == "STYLE_T25"]
    assert t_nav[:21] == navs["T25_K"][:21], "STYLE_FROM 之前一律 T25 ⇒ 已写的行与重算的路径接得上"
    assert t_nav[-1] != navs["T25_K"][-1], "生效日那次调仓起才倾斜(当天扣换手成本)"
    assert tilted["weights"]["STYLE_T25"]["crypto"] == 0.40 and tilted["weights"]["STYLE_T25"]["equity"] == 0.20, \
        "冻结表一放进来,STYLE 就按此刻天气(up_cold)倾斜"


def test_s797_frozen_style_table_is_the_t318_replay_and_tilts_inside_the_budget():
    """11-10:S-797 后果条款「无论判定都冻结」—— 表来自 T-318(2023-01-03 → 2026-10-30);四种天气下的权重都在偏离预算里。"""
    from src.data.universe import flex_alloc as fa
    t = fb.STYLE_TABLE_FROZEN
    assert set(t) == set(fa.LEGS) and all("all" in t[k] for k in fa.LEGS)
    for w in fa.WEATHERS:
        x = fa.style_weights(t, w)
        assert all(fa.BOUNDS[k][0] - 1e-9 <= x[k] <= fa.BOUNDS[k][1] + 1e-9 for k in fa.LEGS) and sum(x.values()) <= 1 + 1e-9
    assert fa.style_weights(t, "down_hot")["gold"] > fa.BASE_T25["gold"], "回放里黄金在「跌 + 热」里最有优势"


def test_t327_t20k_constant_arm_is_pinned_and_survives_rb_v2_changes(monkeypatch):
    """T-327:常数对照臂 T20_K(加密 0.20 / 股 0.30 / 金 0.20,余 30% 现金)—— 权重与建臂日写死;
    RBv2(BASE_T25 / rb_weights / 预算)怎么改,这条臂一行都不动;与 T25_K 同起点、逐日并排。"""
    import numpy as np
    import pandas as pd
    from src.data.universe import flex_alloc as fa

    # 参数与建臂日写死在代码里(这里再钉一遍)
    assert fb.T20_K_WEIGHTS == {"crypto": 0.20, "equity": 0.30, "gold": 0.20}
    assert fb.T20_K_FROM == "2026-10-16" == fb.TOM_START, "建臂日写死,且与 T25_K 同一起点(要改就代码与测试一起改)"
    assert fb.FLEX_DYN_ARMS_ALL[:3] == fb.FLEX_DYN_ARMS and fb.FLEX_DYN_ARMS_ALL[-1] == "T20_K"

    days = [d.date().isoformat() for d in pd.bdate_range("2026-10-16", periods=45)]
    rng = np.random.default_rng(327)
    cn = np.cumprod(1 + rng.normal(0, 0.03, len(days)))
    crypto = {d: float(v) for d, v in zip(days, cn)}
    eq = pd.Series({pd.Timestamp(d): 100 + i for i, d in enumerate(days)})
    gd = pd.Series({pd.Timestamp(d): 50 + 0.5 * i for i, d in enumerate(days)})
    tf = {"equity": eq, "gold": gd}

    async def get_all(tail):
        assert tail.startswith("state_daily?") and "order=" in tail
        return []
    monkeypatch.setattr(fb, "_get_all", get_all)

    out = asyncio.run(fb._flex_dynamic_rows(crypto, tf, {}, days[-1]))
    by: dict[str, list] = {}
    for r in out["rows"]:
        by.setdefault(r["arm"], []).append(r)
    assert set(by) == set(fb.FLEX_DYN_ARMS_ALL)
    t20 = by["T20_K"]
    assert t20[0]["d"] == fb.T20_K_FROM and t20[0]["nav"] == 1.0, "建臂日那天开账,净值 1.0"
    assert all(r["rule"] == fb.RULE_FLEX_T20K for r in t20), "这条臂的行带自己的规则串"
    w = out["weights"]["T20_K"]
    assert (w["crypto"], w["equity"], w["gold"]) == (0.2, 0.3, 0.2), "每次调仓都是同一份常数权重"

    # 现金处理照 T25_K 一字不改:余下 30% 收益 0 ⇒ 第二天净值 = 1 + 0.20·r_crypto + 0.30·r_equity + 0.20·r_gold
    want = 1 + 0.20 * (cn[1] / cn[0] - 1) + 0.30 * float(eq.iloc[1] / eq.iloc[0] - 1) \
        + 0.20 * float(gd.iloc[1] / gd.iloc[0] - 1)
    assert math.isclose(t20[1]["nav"], want, rel_tol=1e-12)

    # 与 T25_K 并排:日期逐日相同(同一起点、同一条腿),净值不同(常数不同)
    assert [r["d"] for r in by["T25_K"]] == [r["d"] for r in t20]
    assert [r["nav"] for r in by["T25_K"]] != [r["nav"] for r in t20]

    # RBv2 改了(BASE_T25 与 rb_weights 都动)⇒ T20_K 的行与权重一行都不动
    base = [r["nav"] for r in t20]
    monkeypatch.setattr(fa, "BASE_T25", {"crypto": 0.90, "equity": 0.05, "gold": 0.05})
    monkeypatch.setattr(fa, "rb_weights", lambda hist, base=None: {"crypto": 0.45, "equity": 0.45, "gold": 0.10})
    out2 = asyncio.run(fb._flex_dynamic_rows(crypto, tf, {}, days[-1]))
    t20b = [r["nav"] for r in out2["rows"] if r["arm"] == "T20_K"]
    assert t20b == base, "T20_K 的权重不随 RBv2 变"
    w2 = out2["weights"]["T20_K"]
    assert (w2["crypto"], w2["equity"], w2["gold"]) == (0.2, 0.3, 0.2)

    # 建臂日写死:把它挪到第 11 个共同日,这条臂就一条早于那天的行都不写
    monkeypatch.setattr(fb, "T20_K_FROM", days[10])
    out3 = asyncio.run(fb._flex_dynamic_rows(crypto, tf, {}, days[-1]))
    d3 = [r["d"] for r in out3["rows"] if r["arm"] == "T20_K"]
    assert d3[0] == days[10] and all(d >= days[10] for d in d3)


def test_s815_house_arm_pays_interest_on_idle_cash_and_never_writes_a_day_without_its_rate(monkeypatch):
    """11-11 S-815:整合臂 = RB 的权重 + 现金按借贷利率计息。那天的利率还没出 ⇒ 那天不写;借贷读不到 ⇒ 这条臂不写并说明。"""
    import numpy as np
    import pandas as pd
    days = [d.date().isoformat() for d in pd.bdate_range("2026-10-16", periods=30)]
    rng = np.random.default_rng(815)
    crypto = {d: float(v) for d, v in zip(days, np.cumprod(1 + rng.normal(0, 0.02, 30)))}
    tf = {"equity": pd.Series({pd.Timestamp(d): 100.0 for d in days}), "gold": pd.Series({pd.Timestamp(d): 50.0 for d in days})}
    cal = [d.date().isoformat() for d in pd.date_range(fb.HOUSE_FROM, days[-3])]          # 最后两个交易日的利率还没写

    async def get_all(tail):
        if tail.startswith("carry_hl_daily?"):
            assert "arm=eq.stable_lend" in tail and "order=" in tail
            return [{"d": d, "ret": 0.0002} for d in cal]
        return [{"d": d, "feature": "dist_200", "value": 0.05} for d in days] + [{"d": d, "feature": "vratio_30_180", "value": 0.9} for d in days]
    monkeypatch.setattr(fb, "_get_all", get_all)
    out = asyncio.run(fb._flex_dynamic_rows(crypto, tf, {}, days[-1]))
    house = [r for r in out["rows"] if r["arm"] == fb.HOUSE_ARM]
    rb = {r["d"]: r["nav"] for r in out["rows"] if r["arm"] == "RB_T25"}
    assert house and house[0]["d"] >= fb.HOUSE_FROM and house[0]["nav"] == 1.0 and house[0]["rule"] == fb.RULE_FLEX_HOUSE
    assert house[-1]["d"] == days[-3], "利率只到倒数第三天 ⇒ 之后两天不写"
    d0, d1 = house[0]["d"], house[-1]["d"]
    assert house[-1]["nav"] > rb[d1] / rb[d0], "同样的权重,多出来的是现金利息"

    async def no_lend(tail):
        if tail.startswith("carry_hl_daily?"):
            raise RuntimeError("down")
        return await get_all(tail)
    monkeypatch.setattr(fb, "_get_all", no_lend)
    out2 = asyncio.run(fb._flex_dynamic_rows(crypto, tf, {}, days[-1]))
    assert not [r for r in out2["rows"] if r["arm"] == fb.HOUSE_ARM] and any(fb.HOUSE_ARM in n for n in out2["notes"])
