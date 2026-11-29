"""S-938:解剖生产的 ① X1V(`TOM_ARMS['CORE_X1V']`)从高水位以来赔在哪 —— 描述,不是检验。口径见台账 S-938(先登记后计算)。

输入与生产 `forward_books.tom_inputs` 同口径:① 核 = `multiplier_daily` core_u_replay、BTC 币安永续资金费按天求和 × 365,
都从 `TOM_WARM_FROM` 起;敞口与收益直接调生产 `tom.trade_path` / `trade_returns`,一处不改。
另算一条不带波动率缩放的路径(同一个 `trade_path`,vol=False),只用来给每天标状态(0 = 空仓、0.5 = 熊市反弹、≥ 1 = 多头)
和量出「波动率缩放少拿 / 少亏了多少」。

T-450 复核之后的口径(S-938 修正):笔的收益 / 最大有利 / 最大不利 / 回吐一律按**复利**;平仓日那一次成本算进笔;
笔的进出日 = **决定日**(g 在那天收盘变);空仓期报「① 在空仓日的复利」;对照段按登记 ④ 用 2024-07 → 2025-08。
取数(Seth 沙盒,`execute_sql`,只读;落 `looloomi-private/research_data/s938_data.json`):
    core  = select d, nav from multiplier_daily where arm = 'core_u_replay' and d >= '2024-01-01' order by d
    fund  = select funding_time::date, sum(funding_rate) from funding_history
            where venue = 'binance_perp' and symbol = 'BTC' and funding_time >= '2019-09-01' group by 1   (脚本里再截到 TOM_WARM_FROM)
    fwd   = select d, nav from forward_book_nav where book = 'tom_trader' and arm = 'CORE_X1V' order by d
    fwd_w = select as_of, weight from forward_book_holdings where book = 'tom_trader' and arm = 'CORE_X1V' order by as_of

用法(仓库根目录):
    python3 docs/research/s938_x1v_anatomy.py --selftest
    python3 docs/research/s938_x1v_anatomy.py --from-json s938_data.json
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from src.data.evaluation.house_rules import EXPOSURE  # noqa: E402
from src.data.signals.tom import COST_BPS, LO_N, WARM, trade_path, trade_returns  # noqa: E402
from src.data.universe.forward_books import TOM_ARMS, TOM_START, TOM_WARM_FROM  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md;CI 查)
HOUSE_RULES = {
    "layer": "③ 敞口层:生产原样的 ① X1V(CORE_X1V),只描述不改",
    "ruler": "账户口径:回本时间、对「持有 ①」的差;回撤按来源拆(DECISIONS 11-11 / 11-12)",
    "uses": ["EXPOSURE"],
    "varies": {},
}

OUT = "docs/research/s938_results.json"
KEY, BEAR, SIZE, EXIT, VOL = TOM_ARMS["CORE_X1V"]
assert (KEY, BEAR, SIZE, EXIT, VOL) == ("CORE", "rally", 0.0, "l20", True)


def D(s: str) -> dt.date:
    return dt.datetime.strptime(s, "%y%m%d").date()


def inputs(j: dict) -> tuple[pd.Series, pd.Series]:
    """与 `tom_inputs` 同口径:核与资金费都从 TOM_WARM_FROM 起。"""
    w = pd.Timestamp(TOM_WARM_FROM)
    core = pd.Series({pd.Timestamp(D(a)): v for a, v in j["core"]}).sort_index()
    core = core[core.index >= w]
    f = pd.Series({pd.Timestamp(D(a)): v for a, v in j["fund"]}).sort_index()
    f = f[f.index >= w] * 365
    return core, f


def mode_of(g_raw: float) -> str:
    return "flat" if g_raw == 0 else ("rally" if abs(g_raw - 0.5) < 1e-9 else "long")


def anatomy(core: pd.Series, fund: pd.Series) -> dict:
    g = trade_path(core, BEAR, SIZE, EXIT, VOL)
    g_raw = trade_path(core, BEAR, SIZE, EXIT, False)
    assert EXPOSURE["production"][0] <= g.min() and g.max() <= max(EXPOSURE["production"][1], 1.3) + 1e-9
    r = trade_returns(core, g, fund)
    r_raw = trade_returns(core, g_raw, fund)
    px = core.pct_change().iloc[1:]
    idx = r.index
    gp = g.reindex(core.index).shift(1).loc[idx]
    gp_raw = g_raw.reindex(core.index).shift(1).loc[idx]
    prev = g.reindex(core.index).shift(2).fillna(1.0).loc[idx]
    f = fund.reindex(core.index).ffill().fillna(0.10).loc[idx] / 365
    pos = np.arange(len(core))
    warm_end = core.index[WARM] if len(core) > WARM else core.index[-1]
    comp = pd.DataFrame({"px": px, "gp": gp, "gp_raw": gp_raw, "r": r, "r_raw": r_raw,
                         "price": gp * px, "funding": -(gp - 1).clip(lower=0) * f + (-gp).clip(lower=0) * f,
                         "cost": -(gp - prev).abs() * COST_BPS / 1e4})
    assert np.allclose(comp["price"] + comp["funding"] + comp["cost"], comp["r"], atol=1e-12)
    comp["mode"] = [("warm" if d <= warm_end else mode_of(x)) for d, x in zip(idx, comp["gp_raw"])]
    nav = (1 + comp["r"]).cumprod()
    hold = (1 + comp["px"]).cumprod()
    hwm_d = nav.idxmax()
    out = {"window": [str(core.index[0].date()), str(core.index[-1].date())], "warm_end": str(warm_end.date()),
           "nav_end": round(float(nav.iloc[-1]), 4), "hold_end": round(float(hold.iloc[-1]), 4),
           "hwm": str(hwm_d.date()), "hwm_nav": round(float(nav.max()), 4),
           "underwater_days": int((idx[-1] - hwm_d).days),
           "dd_from_hwm_now": round(float(nav.iloc[-1] / nav.max() - 1), 4),
           "hold_same_window": round(float(hold.iloc[-1] / hold.loc[hwm_d] - 1), 4),
           "hold_hwm": str(hold.idxmax().date()), "hold_dd_now": round(float(hold.iloc[-1] / hold.max() - 1), 4)}
    out["after_warm"] = {"x1v": round(float(nav.iloc[-1] / nav.loc[warm_end] - 1), 4), "hold": round(float(hold.iloc[-1] / hold.loc[warm_end] - 1), 4)}
    out["trades"] = trades(comp)
    c_end = min(pd.Timestamp("2025-08-31"), idx[-1])
    out["windows"] = {"A_since_hwm": window(comp, hwm_d, idx[-1], out["trades"]),
                      "C_registered_2024-07_to_2025-08": window(comp, warm_end, c_end, out["trades"]),
                      "B_extra_warm_to_hwm": window(comp, warm_end, hwm_d, out["trades"])}
    out["g_now"] = round(float(g.iloc[-1]), 4)
    out["mode_now"] = mode_of(float(g_raw.iloc[-1]))
    return {"summary": out, "comp": comp, "g": g, "nav": nav}


def window(comp: pd.DataFrame, a, b, tr: list) -> dict:
    """(a, b](不含 a 当天、含 b 当天)里账户收益的来源。
    逐日加总(% of NAV,不复利):按状态日拆的价格部分(不含费)、资金费、成本、波动率缩放的差 —— 只用来看构成。
    复利:整段 X1V / 持有 ①;① 在空仓日的复利;每笔在段内那部分的复利(跨段的笔只算段内的行),按种类合计。"""
    w = comp[(comp.index > a) & (comp.index <= b)]
    per = []
    for t in tr:
        rr = t["_r"][(t["_r"].index > a) & (t["_r"].index <= b)]
        if len(rr):
            per.append((t, float((1 + rr).prod() - 1)))
    kinds = {}
    for name, f in (("false_breakout", lambda t: t["false_breakout"]), ("long_other", lambda t: t["kind"] == "long" and not t["false_breakout"]),
                    ("rally", lambda t: t["kind"] == "rally")):
        xs = [x for t, x in per if f(t)]
        kinds[name] = {"n": len(xs), "compound_product": round(float(np.prod([1 + x for x in xs]) - 1), 4) if xs else 0.0,
                       "each": [round(x, 4) for x in xs]}
    by = {m: round(float(w.loc[w["mode"] == m, "price"].sum()), 4) for m in ("long", "rally", "flat", "warm")}
    days = {m: int((w["mode"] == m).sum()) for m in ("long", "rally", "flat", "warm")}
    return {"from": str(a.date()), "to": str(b.date()), "n_days": len(w),
            "x1v_compound": round(float((1 + w["r"]).prod() - 1), 4), "hold_compound": round(float((1 + w["px"]).prod() - 1), 4),
            "sum_r": round(float(w["r"].sum()), 4), "price_by_mode": by, "days_by_mode": days,
            "funding": round(float(w["funding"].sum()), 4), "cost": round(float(w["cost"].sum()), 4),
            "vol_scaling": round(float((w["r"] - w["r_raw"]).sum()), 4),
            "core_compound_on_flat_days": round(float((1 + w.loc[w["gp"] == 0, "px"]).prod() - 1), 4),
            "core_compound_on_held_days": round(float((1 + w.loc[w["gp"] > 0, "px"]).prod() - 1), 4),
            "trades_in_window": kinds}


def trades(comp: pd.DataFrame) -> list:
    """一笔 = gp 从 0 变正到回 0(预热期不算笔)。平仓那天(第一个 gp = 0 的收益日)只有离场成本,算进这一笔(T-450 (d))。
    进出日报**决定日** = 收益日的前一天(g 在决定日收盘变,次日生效)。"""
    out, cur = [], None
    days = list(comp.index)
    for i, (d, row) in enumerate(comp.iterrows()):
        if row["mode"] == "warm":
            continue
        on = row["gp"] > 0
        if on and cur is None:
            cur = {"entry": days[i - 1] if i > 0 else d, "rows": [], "dates": []}
        if cur is not None:
            cur["rows"].append(row)
            cur["dates"].append(d)
            if not on:
                cur["exit"] = days[i - 1]
                out.append(_close(cur))
                cur = None
    if cur is not None:
        cur["exit"] = None
        out.append(_close(cur))
    return out


def _close(cur: dict) -> dict:
    rows = pd.DataFrame(cur["rows"], index=cur["dates"])
    held = rows[rows["gp"] > 0]
    eq = np.cumprod(1 + rows["r"].to_numpy())
    modes = held["mode"].value_counts().to_dict()
    res = float(eq[-1] - 1)
    peak = float(max(1.0, eq.max()))
    t = {"entry": str(cur["entry"].date()), "exit": str(cur["exit"].date()) if cur["exit"] is not None else None,
         "days_held": len(held), "modes": {k: int(v) for k, v in modes.items()},
         "kind": "long" if modes.get("long", 0) > 0 else "rally", "ret": round(res, 4),
         "price_sum": round(float(rows["price"].sum()), 4), "fees_sum": round(float((rows["funding"] + rows["cost"]).sum()), 4),
         "mae": round(float(min(0.0, eq.min() - 1)), 4), "mfe": round(peak - 1, 4),
         "giveback": round(1 - eq[-1] / peak, 4),
         "underlying": round(float((1 + held["px"]).prod() - 1), 4)}
    t["false_breakout"] = bool(t["kind"] == "long" and res < 0 and len(held) <= LO_N)
    t["_r"] = rows["r"]
    return t


def selftest() -> None:
    rng = np.random.default_rng(938)
    idx = pd.date_range(TOM_WARM_FROM, periods=900, freq="D")
    c = pd.Series(100 * np.exp(np.cumsum(0.001 + 0.03 * rng.standard_normal(900))), index=idx)
    fund = pd.Series(0.0001, index=idx) * 365
    a = anatomy(c, fund)
    s = a["summary"]
    # 逐日分解能加回生产的 trade_returns;每笔的 Σ 收益加起来 = 预热之后 g > 0 的日子的收益之和
    comp = a["comp"]
    # 每笔(含平仓那天)的收益逐日乘起来,再乘上空仓日的收益 = 预热之后的整段复利(无重无漏)
    post = comp[comp["mode"] != "warm"]
    in_tr = set().union(*[set(t["_r"].index) for t in s["trades"]]) if s["trades"] else set()
    rest = post[~post.index.isin(list(in_tr))]
    lhs = np.prod([1 + t["ret"] for t in s["trades"]]) * float((1 + rest["r"]).prod())
    assert abs(lhs - float((1 + post["r"]).prod())) < 1e-3, (lhs, float((1 + post["r"]).prod()))
    assert all(t["mae"] <= 0 <= t["mfe"] and 0 <= t["giveback"] < 1 for t in s["trades"])
    assert set(s["windows"]) == {"A_since_hwm", "C_registered_2024-07_to_2025-08", "B_extra_warm_to_hwm"}
    # 生产的前向:TOM_START 之后的收益就是这条路径的收益(同一个核、同一组输入)
    g = trade_path(c, BEAR, SIZE, EXIT, VOL)
    r = trade_returns(c, g, fund)
    assert np.allclose(r.to_numpy(), comp["r"].to_numpy())
    print("SELFTEST OK", json.dumps({k: s[k] for k in ("hwm", "underwater_days", "nav_end", "hold_end")}))


def check_forward(a: dict, fwd: list, fwd_w: list) -> dict:
    """前向行与重算逐日比:净值(TOM_START 之后的累计)与敞口 g(holdings 的 weight)。
    TOM_START 当天的净值行是开账的 1.0,不在收益序列里 ⇒ 净值少比一行。前向全程空仓时两样都是常数 ⇒ 报「无辨别力」(T-450 (e))。"""
    comp, g = a["comp"], a["g"]
    rr = comp[comp.index > pd.Timestamp(TOM_START)]["r"]
    nav = (1 + rr).cumprod()
    dn = [abs(float(nav.loc[pd.Timestamp(D(d))]) - v) for d, v in fwd if pd.Timestamp(D(d)) in nav.index]
    dw = [abs(float(g.loc[pd.Timestamp(dt.date.fromisoformat(d))]) - v) for d, v in fwd_w if pd.Timestamp(dt.date.fromisoformat(d)) in g.index]
    out = {"nav_rows": len(fwd), "nav_matched": len(dn), "nav_max_abs_diff": max(dn) if dn else None,
           "w_rows": len(fwd_w), "w_matched": len(dw), "w_max_abs_diff": max(dw) if dw else None,
           "discriminating": bool(len({round(v, 9) for _, v in fwd}) > 1 or len({round(v, 9) for _, v in fwd_w}) > 1)}
    assert out["nav_matched"] >= out["nav_rows"] - 1 and (out["nav_max_abs_diff"] or 0) <= 1e-9
    assert out["w_matched"] == out["w_rows"] and (out["w_max_abs_diff"] or 0) <= 1e-9
    return out


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    j = json.load(open(sys.argv[sys.argv.index("--from-json") + 1]))
    core, fund = inputs(j)
    a = anatomy(core, fund)
    s = a["summary"]
    s["forward_check"] = check_forward(a, j.get("fwd", []), j.get("fwd_w", []))
    s["core_last"] = j.get("core_last")
    print(json.dumps({k: v for k, v in s.items() if k != "trades"}, ensure_ascii=False, indent=1))
    for t in s["trades"]:
        t.pop("_r", None)
        print("TRADE", json.dumps(t, ensure_ascii=False))
    json.dump(s, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print("WROTE", OUT)
