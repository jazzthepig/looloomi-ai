"""S-938:解剖生产的 ① X1V(`TOM_ARMS['CORE_X1V']`)从高水位以来赔在哪 —— 描述,不是检验。口径见台账 S-938(先登记后计算)。

输入与生产 `forward_books.tom_inputs` 同口径:① 核 = `multiplier_daily` core_u_replay、BTC 币安永续资金费按天求和 × 365,
都从 `TOM_WARM_FROM` 起;敞口与收益直接调生产 `tom.trade_path` / `trade_returns`,一处不改。
另算一条不带波动率缩放的路径(同一个 `trade_path`,vol=False),只用来给每天标状态(0 = 空仓、0.5 = 熊市反弹、≥ 1 = 多头)
和量出「波动率缩放少拿 / 少亏了多少」。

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
    out["windows"] = {"A_since_hwm": window(comp, hwm_d, idx[-1]), "B_warm_to_hwm": window(comp, warm_end, hwm_d)}
    out["trades"] = trades(comp)
    out["g_now"] = round(float(g.iloc[-1]), 4)
    out["mode_now"] = mode_of(float(g_raw.iloc[-1]))
    return {"summary": out, "comp": comp, "g": g, "nav": nav}


def window(comp: pd.DataFrame, a, b) -> dict:
    """(a, b] 里账户收益的来源:按状态拆价格部分,资金费、成本,波动率缩放的差,空仓期错过的 ① 收益。全是逐日加总(% of NAV),不复利。"""
    w = comp[(comp.index > a) & (comp.index <= b)]
    by = {m: round(float(w.loc[w["mode"] == m, "price"].sum()), 4) for m in ("long", "rally", "flat", "warm")}
    days = {m: int((w["mode"] == m).sum()) for m in ("long", "rally", "flat", "warm")}
    return {"from": str(a.date()), "to": str(b.date()), "n_days": len(w),
            "x1v_compound": round(float((1 + w["r"]).prod() - 1), 4), "hold_compound": round(float((1 + w["px"]).prod() - 1), 4),
            "sum_r": round(float(w["r"].sum()), 4), "price_by_mode": by, "days_by_mode": days,
            "funding": round(float(w["funding"].sum()), 4), "cost": round(float(w["cost"].sum()), 4),
            "vol_scaling": round(float((w["r"] - w["r_raw"]).sum()), 4),
            "missed_while_flat": round(float(w.loc[w["gp"] == 0, "px"].sum()), 4),
            "avoided_while_flat_down": round(float(w.loc[(w["gp"] == 0) & (w["px"] < 0), "px"].sum()), 4),
            "missed_while_flat_up": round(float(w.loc[(w["gp"] == 0) & (w["px"] > 0), "px"].sum()), 4)}


def trades(comp: pd.DataFrame) -> list:
    """一笔 = gp 从 0 变正到回 0(预热期不算笔)。每笔:进出日、状态构成、天数、Σ 账户收益、成本 + 资金费、最大不利 / 有利(笔内累计)。"""
    out, cur = [], None
    for d, row in comp.iterrows():
        if row["mode"] == "warm":
            continue
        on = row["gp"] > 0
        if on and cur is None:
            cur = {"entry": d, "rows": []}
        if cur is not None:
            if on:
                cur["rows"].append(row)
            else:
                cur["exit"] = d
                out.append(_close(cur))
                cur = None
    if cur is not None:
        cur["exit"] = None
        out.append(_close(cur))
    return out


def _close(cur: dict) -> dict:
    rows = pd.DataFrame(cur["rows"])
    cum = np.cumsum(rows["r"].to_numpy())
    modes = rows["mode"].value_counts().to_dict()
    long_days = int(modes.get("long", 0))
    res = float(rows["r"].sum())
    t = {"entry": str(cur["entry"].date()), "exit": str(cur["exit"].date()) if cur["exit"] is not None else None,
         "days": len(rows), "modes": {k: int(v) for k, v in modes.items()},
         "kind": "long" if long_days > 0 else "rally", "ret": round(res, 4),
         "price": round(float(rows["price"].sum()), 4), "fees": round(float((rows["funding"] + rows["cost"]).sum()), 4),
         "mae": round(float(min(0.0, cum.min())), 4), "mfe": round(float(max(0.0, cum.max())), 4),
         "underlying": round(float((1 + rows["px"]).prod() - 1), 4)}
    t["giveback"] = round(t["mfe"] - res, 4)
    t["false_breakout"] = bool(t["kind"] == "long" and res < 0 and len(rows) <= LO_N)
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
    on = comp[(comp["mode"] != "warm") & (comp["gp"] > 0)]
    assert abs(sum(t["ret"] for t in s["trades"]) - float(on["r"].sum())) < 1e-3
    assert all(t["mae"] <= 0 <= t["mfe"] for t in s["trades"])
    assert set(s["windows"]) == {"A_since_hwm", "B_warm_to_hwm"}
    # 生产的前向:TOM_START 之后的收益就是这条路径的收益(同一个核、同一组输入)
    g = trade_path(c, BEAR, SIZE, EXIT, VOL)
    r = trade_returns(c, g, fund)
    assert np.allclose(r.to_numpy(), comp["r"].to_numpy())
    print("SELFTEST OK", json.dumps({k: s[k] for k in ("hwm", "underwater_days", "nav_end", "hold_end")}))


def check_forward(a: dict, fwd: list) -> dict:
    """前向行(forward_book_nav tom_trader CORE_X1V)与重算逐日比:TOM_START 之后的累计净值。"""
    if not fwd:
        return {"rows": 0}
    comp = a["comp"]
    rr = comp[comp.index > pd.Timestamp(TOM_START)]["r"]
    nav = (1 + rr).cumprod()
    diffs = []
    for d, v in fwd:
        ts = pd.Timestamp(D(d))
        if ts in nav.index:
            diffs.append(abs(float(nav.loc[ts]) - v))
    return {"rows": len(fwd), "matched": len(diffs), "max_abs_diff": max(diffs) if diffs else None}


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    j = json.load(open(sys.argv[sys.argv.index("--from-json") + 1]))
    core, fund = inputs(j)
    a = anatomy(core, fund)
    s = a["summary"]
    s["forward_check"] = check_forward(a, j.get("fwd", []))
    s["core_last"] = j.get("core_last")
    print(json.dumps({k: v for k, v in s.items() if k != "trades"}, ensure_ascii=False, indent=1))
    for t in s["trades"]:
        print("TRADE", json.dumps(t, ensure_ascii=False))
    json.dump(s, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print("WROTE", OUT)
