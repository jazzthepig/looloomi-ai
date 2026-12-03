"""T-471 附:算前向预期四条命题的基率与当前值,并写 docs/research/scenarios/lane-b-T-471.json。

state_daily 是长表 (d, entity, feature, value);entity=panel。基率 = 条件频率
P(30 天后仍同号 | 现在同号),全样本 2019→2026-12-02。BTC 取 ohlcv_daily 的 binance_hist 口径。
"""
from __future__ import annotations

import asyncio
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

OUT = os.path.join(HERE, "scenarios", "lane-b-T-471.json")
HORIZON = "2026-12-31"
FEATS = ("dist_200", "mom_60", "taker_buy_share_30d", "vratio_30_180")


async def main():
    from src.data.style.header import _read_all
    st = await _read_all("state_daily", {"select": "d,entity,feature,value", "entity": "eq.panel", "order": "d.asc"})
    px = await _read_all("ohlcv_daily", {"select": "trade_date,close,source", "symbol": "eq.BTC",
                                         "source": "eq.binance_hist", "order": "trade_date.asc"})
    ser = {f: {} for f in FEATS}
    ds = []
    for r in st:
        d = str(r["d"])[:10]
        f = r.get("feature")
        if f in ser and r.get("value") is not None:
            ser[f][d] = float(r["value"])
        ds.append(d)
    ds = sorted(set(ds))
    btc = {str(r["trade_date"])[:10]: float(r["close"]) for r in px if r.get("close")}
    last = ds[-1]

    def cond_rate(series, sign, h=30):
        num = den = 0
        for i, d in enumerate(ds):
            j = i + h
            if j >= len(ds):
                break
            a, b = series.get(d), series.get(ds[j])
            if a is None or b is None:
                continue
            if sign * a > 0:
                den += 1
                if sign * b > 0:
                    num += 1
        return (round(num / den, 3) if den else None), den

    def cond_thresh(series, thr, below=True, h=30):
        num = den = 0
        for i, d in enumerate(ds):
            j = i + h
            if j >= len(ds):
                break
            a, b = series.get(d), series.get(ds[j])
            if a is None or b is None:
                continue
            if (a < thr) if below else (a > thr):
                den += 1
                if (b < thr) if below else (b > thr):
                    num += 1
        return (round(num / den, 3) if den else None), den

    r_d = cond_rate(ser["dist_200"], -1)
    r_m = cond_rate(ser["mom_60"], -1)
    r_t = cond_thresh(ser["taker_buy_share_30d"], 0.5, below=True)
    now = {f: ser[f].get(last) for f in FEATS}
    btc_now = btc.get(last)
    btc60 = sorted(v for _, v in [(d, btc[d]) for d in sorted(btc)[-60:]])
    # BTC:30 天后收盘落在今天 ±20% 的条件频率
    bd = sorted(btc)
    bnum = bden = 0
    for i, d in enumerate(bd):
        j = i + 30
        if j >= len(bd):
            break
        a, b = btc[d], btc[bd[j]]
        if not a:
            continue
        bden += 1
        if abs(b / a - 1.0) <= 0.20:
            bnum += 1
    r_b = (round(bnum / bden, 3), bden) if bden else (None, 0)
    info = {"last": last, "now": now, "rates": {"dist_200": r_d, "mom_60": r_m,
                                                "taker_below_half": r_t, "btc_pm20": r_b},
            "btc_now": btc_now, "btc_60d_min": btc60[0], "btc_60d_max": btc60[-1], "n_days": len(ds)}
    print(json.dumps(info, ensure_ascii=False, indent=1))

    entries = [
        {"id": "T-471-1", "scenario": "T-471 状态向量所读的面板状态(复核后的前向预期)",
         "statement": f"{HORIZON} 时面板的 200 日线距离(state_daily.dist_200)< 0 —— 大盘仍在 200 日线之下",
         "variable": "state:dist_200", "op": "lt", "hi": 0, "prob": 0.76, "horizon_d": HORIZON,
         "base_rate": f"条件频率 P(+30 天后仍 <0 | 现在 <0)={r_d[0]}(全样本 2019→{last},n={r_d[1]});当前值 {now['dist_200']:.4f}({last})。"},
        {"id": "T-471-2", "scenario": "T-471 状态向量所读的面板状态(复核后的前向预期)",
         "statement": f"{HORIZON} 时面板的 60 日动量(state_daily.mom_60)< 0",
         "variable": "state:mom_60", "op": "lt", "hi": 0, "prob": 0.65, "horizon_d": HORIZON,
         "base_rate": f"条件频率 P(+30 天后仍 <0 | 现在 <0)={r_m[0]}(全样本,n={r_m[1]});当前值 {now['mom_60']:.4f}({last})。"},
        {"id": "T-471-3", "scenario": "T-471 状态向量所读的面板状态(复核后的前向预期)",
         "statement": f"{HORIZON} 时面板的主动成交占比(state_daily.taker_buy_share_30d)< 0.5 —— 主动成交仍不过半",
         "variable": "state:taker_buy_share_30d", "op": "lt", "hi": 0.5, "prob": 0.78, "horizon_d": HORIZON,
         "base_rate": f"条件频率 P(+30 天后仍 <0.5 | 现在 <0.5)={r_t[0]}(全样本,n={r_t[1]});当前值 {now['taker_buy_share_30d']:.4f}({last})。"},
        {"id": "T-471-4", "scenario": "T-471 状态向量所读的面板状态(复核后的前向预期)",
         "statement": f"{HORIZON} 时 BTC 收盘落在 47000–71000 区间内({last} 收盘 {btc_now:.0f})",
         "variable": "close:BTC", "op": "between", "lo": 47000, "hi": 71000, "prob": 0.72, "horizon_d": HORIZON,
         "base_rate": f"条件频率 P(+30 天后收盘在今天 ±20% 内)= {r_b[0]}(全样本,n={r_b[1]},binance_hist);近 60 日收盘区间 {btc60[0]:.0f}–{btc60[-1]:.0f};当前 {btc_now:.0f}。"},
    ]
    doc = {
        "author": "lane-b", "card": "T-471", "ledger": "S-962 复核",
        "title": "S-962 状态概率校准复核后的前向预期(面板状态 + BTC 收盘)",
        "as_of": "2026-12-03", "data_cut": last,
        "reading": "本卡只复核不换参:三条命题读的是状态向量本身所依赖的面板量(200 日线距离、60 日动量、主动买入占比),"
                   "一条读 BTC 收盘。概率按各自的条件频率取,不含收益承诺;到期按 Brier 结算。",
        "note": "S-962 的结论是「相似态概率没有可用的边缘」(复核同意)。本文件登记的是**当时读到的状态会怎么走**,"
                "与那台装置无关 —— 装置本身的好坏由 T-471 的复核报告负责。",
        "entries": entries,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(doc, open(OUT, "w"), ensure_ascii=False, indent=1)
    json.dump(info, open(os.path.join(HERE, "t471_scenario_inputs.json"), "w"), ensure_ascii=False, indent=1)
    print("wrote", OUT)


if __name__ == "__main__":
    asyncio.run(main())
