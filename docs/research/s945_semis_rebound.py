"""S-945:Jazz 的 ⓪ 判断「未来几天 AI – 半导体反弹,指数有 +20% 的机会」—— 基率、路径风险、载具对照。**描述,不判,不下单。**
口径见台账 S-945(先登记后计算)。SEMI13 = 13 只美股上市的半导体,eodhd 复权收盘,等权、每日再平衡。

用法(仓库根目录):
    python3 docs/research/s945_semis_rebound.py --selftest
    python3 docs/research/s945_semis_rebound.py --from-json s945_data.json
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
from src.data.evaluation.house_rules import PORTFOLIO, RV2  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md;CI 查)
HOUSE_RULES = {
    "layer": "⓪(Jazz 的方向判断):系统只给基率、路径风险与载具的算术",
    "ruler": "类比日的前向收益与最大不利;载具按「先有认错线、再反算名义、强平价在认错线外」(S-934)看",
    "uses": ["RV2", "PORTFOLIO"],
    "varies": {"对象": "S-945:一个行业篮子(SEMI13)而不是 ① 面板;描述,不判"},
}
assert RV2["risk_per_ticket"] > 0 and PORTFOLIO["leverage_max"] >= 3

OUT = "docs/research/s945_results.json"
SEMI13 = ("NVDA", "AVGO", "TSM", "AMD", "ASML", "MU", "AMAT", "LRCX", "KLAC", "MRVL", "QCOM", "TXN", "INTC")
TARGET, STOP, H_MAX, DECLUMP, BAND = 0.20, -0.08, 20, 10, 0.05
FEE3X = 0.03 / 252
LIQ_V2 = -0.30          # 3 倍杠杆 ETF 再开 3 倍逐仓:ETF 跌 30% ⇒ 保证金只剩约 10% ⇒ 强平(记 −100%)


def basket(closes: dict) -> tuple[pd.Series, pd.Series]:
    df = pd.DataFrame(closes).dropna().sort_index()
    r = df.pct_change().iloc[1:].mean(axis=1)
    idx = pd.concat([pd.Series([1.0], index=[df.index[0]]), (1 + r).cumprod()])
    return idx, r


def state(idx: pd.Series) -> dict:
    hi = idx.rolling(252, min_periods=60).max()
    ma = idx.rolling(200).mean()
    lr = np.log(idx).diff()
    d = idx.index[-1]
    return {"date": str(d.date()), "dd_252": round(float(idx.iloc[-1] / hi.iloc[-1] - 1), 4),
            "r5": round(float(idx.iloc[-1] / idx.iloc[-6] - 1), 4), "r10": round(float(idx.iloc[-1] / idx.iloc[-11] - 1), 4),
            "r20": round(float(idx.iloc[-1] / idx.iloc[-21] - 1), 4), "dist_200": round(float(idx.iloc[-1] / ma.iloc[-1] - 1), 4),
            "vol20_ann": round(float(lr.tail(20).std() * np.sqrt(252)), 4)}


def fwd_table(idx: pd.Series, days: list) -> dict:
    a = idx.values
    pos = {d: i for i, d in enumerate(idx.index)}
    out = {}
    for H in (5, 10, 20):
        fw, hit = [], []
        for d in days:
            i = pos[d]
            if i + H >= len(a):
                continue
            seg = a[i + 1:i + H + 1] / a[i] - 1
            fw.append(seg[-1])
            hit.append(seg.max() >= TARGET)
        if fw:
            out[f"H{H}"] = {"n": len(fw), "p_hit_20": round(float(np.mean(hit)), 4),
                            "q10": round(float(np.quantile(fw, 0.1)), 4), "median": round(float(np.median(fw)), 4),
                            "q90": round(float(np.quantile(fw, 0.9)), 4), "p_up": round(float(np.mean(np.array(fw) > 0)), 4)}
    return out


def analogs(idx: pd.Series, st: dict) -> list:
    hi = idx.rolling(252, min_periods=60).max()
    ma = idx.rolling(200).mean()
    dd = idx / hi - 1
    above_now = st["dist_200"] > 0
    cand = [d for d in idx.index[:-1] if not np.isnan(dd.loc[d]) and not np.isnan(ma.loc[d])
            and abs(dd.loc[d] - st["dd_252"]) <= BAND and (idx.loc[d] > ma.loc[d]) == above_now]
    out, last = [], None
    pos = {d: i for i, d in enumerate(idx.index)}
    for d in cand:
        if last is None or pos[d] - pos[last] >= DECLUMP:
            out.append(d)
            last = d
    return out


def path(idx: pd.Series, r: pd.Series, d) -> tuple[np.ndarray, np.ndarray]:
    i = idx.index.get_loc(d)
    cum = idx.values[i + 1:i + H_MAX + 1] / idx.values[i] - 1
    rr = r.reindex(idx.index[i + 1:i + H_MAX + 1]).values
    return cum, rr


def vehicles(cum: np.ndarray, rr: np.ndarray) -> dict:
    hit = np.where(cum >= TARGET)[0]
    k = int(hit[0]) if len(hit) else len(cum) - 1
    c, x = cum[:k + 1], rr[:k + 1]
    out = {"exit_day": k + 1, "hit": bool(len(hit)), "mae": round(float(min(0.0, c.min())), 4)}
    out["V1_spot"] = float(c[-1])
    v2 = np.cumprod(1 + 3 * x - FEE3X) - 1
    out["V2_3x"] = float(max(v2[-1], -1.0))
    liq = np.where(v2 <= LIQ_V2)[0]
    out["V3_3x_on_3x_margin"] = -1.0 if len(liq) else float(3 * v2[-1])
    out["V3_liquidated"] = bool(len(liq))
    stop = np.where(c <= STOP)[0]
    if len(stop):
        out["V4_2x_perp_stop8"], out["V5_spot_stop8"], out["stopped"] = float(2 * c[stop[0]]), float(c[stop[0]]), True
    else:
        out["V4_2x_perp_stop8"], out["V5_spot_stop8"], out["stopped"] = float(2 * c[-1]), float(c[-1]), False
    return out


def summarize(rows: list) -> dict:
    out = {}
    for v in ("V1_spot", "V2_3x", "V3_3x_on_3x_margin", "V4_2x_perp_stop8", "V5_spot_stop8"):
        x = np.array([r[v] for r in rows])
        out[v] = {"median": round(float(np.median(x)), 4), "mean": round(float(x.mean()), 4), "q10": round(float(np.quantile(x, 0.1)), 4),
                  "q90": round(float(np.quantile(x, 0.9)), 4), "p_loss": round(float((x < 0).mean()), 4)}
    out["p_hit_20_within_20d"] = round(float(np.mean([r["hit"] for r in rows])), 4)
    out["p_liquidated_V3"] = round(float(np.mean([r["V3_liquidated"] for r in rows])), 4)
    out["p_stopped_8"] = round(float(np.mean([r["stopped"] for r in rows])), 4)
    out["mae_median"] = round(float(np.median([r["mae"] for r in rows])), 4)
    out["mae_q10"] = round(float(np.quantile([r["mae"] for r in rows], 0.1)), 4)
    hits = [r for r in rows if r["hit"]]
    out["hits_mae_median"] = round(float(np.median([r["mae"] for r in hits])), 4) if hits else None
    out["hits_mae_worst"] = round(float(min(r["mae"] for r in hits)), 4) if hits else None
    out["hits_days_median"] = float(np.median([r["exit_day"] for r in hits])) if hits else None
    return out


def biggest_runs(idx: pd.Series, H: int = 5, top: int = 10) -> list:
    a = idx.values
    g = pd.Series([a[i + 1:i + H + 1].max() / a[i] - 1 if i + H < len(a) else np.nan for i in range(len(a))], index=idx.index).dropna()
    out, used = [], []
    for d, v in g.sort_values(ascending=False).items():
        i = idx.index.get_loc(d)
        if all(abs(i - u) > H for u in used):
            out.append({"from": str(d.date()), "max_gain": round(float(v), 4)})
            used.append(i)
        if len(out) >= top:
            break
    return out


def run(j: dict) -> dict:
    closes = {s: pd.Series({pd.Timestamp(dt.datetime.strptime(a, "%y%m%d")): float(v) for a, v in j[f"eodhd:{s}"]}).sort_index() for s in SEMI13}
    idx, r = basket(closes)
    st = state(idx)
    all_days = list(idx.index[252:-1])
    an = analogs(idx, st)
    rows = []
    for d in an:
        cum, rr = path(idx, r, d)
        if len(cum) == H_MAX:
            rows.append({"date": str(d.date()), **vehicles(cum, rr)})
    qqq = pd.Series({pd.Timestamp(dt.datetime.strptime(a, "%y%m%d")): float(v) for a, v in j["eodhd:QQQ"]}).sort_index()
    return {"state_semi13": st, "state_qqq": state(qqq), "unconditional": fwd_table(idx, all_days),
            "analog_rule": {"dd_band": BAND, "same_side_of_200d": True, "declump_days": DECLUMP},
            "n_analogs": len(an), "analogs_fwd": fwd_table(idx, an), "vehicles": summarize(rows) if rows else None,
            "analog_rows": rows, "biggest_5d_runs": biggest_runs(idx, 5), "biggest_10d_runs": biggest_runs(idx, 10)}


def selftest() -> None:
    rng = np.random.default_rng(945)
    days = pd.bdate_range("2015-01-02", "2026-11-27")
    j = {f"eodhd:{s}": [[d.strftime("%y%m%d"), float(v)] for d, v in zip(days, 100 * np.exp(np.cumsum(0.0006 + 0.025 * rng.standard_normal(len(days)))))]
         for s in SEMI13 + ("QQQ",)}
    out = run(j)
    assert out["n_analogs"] > 0 and out["vehicles"] is not None
    v = out["vehicles"]
    assert v["V3_3x_on_3x_margin"]["q10"] >= -1.0 and 0 <= v["p_liquidated_V3"] <= 1
    # 强平只会比不加保证金更差:同一路径上,V3 被强平的那些,V2 也一定是亏的
    assert all(r["V2_3x"] < 0 for r in out["analog_rows"] if r["V3_liquidated"])
    print("SELFTEST OK", json.dumps(out["state_semi13"]))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    j = json.load(open(sys.argv[sys.argv.index("--from-json") + 1]))
    out = run(j)
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print(json.dumps({k: v for k, v in out.items() if k != "analog_rows"}, ensure_ascii=False, indent=1))
    print("WROTE", OUT)
