"""S-954:小范围试跑 —— R-v2 去掉 200 日线这道机会门(Jazz 12-01「200 日线是 red flag 线而不是机会线」
「动量 / 机会回看最长 60 天」「是的,先小范围跑跑看」)。回放,研究用,不进任何账、不动钱。口径与判据见台账 S-954(先登记后计算)。

只改两处,其余与生产 `r_tickets_scan`(migrations/2026-10-20_r_tickets_paper.sql)逐字同:
  v2(对照)= 生产:单币 c > sma200,且大币 PIT 指数在 200 日线上才开票(否则记 blocked,不占位)
  v3       = 单币 c > sma60;不设 200 日线闸门(前向由 ⓪ 管;回放里没有历史 ⓪)
进场 = 信号日次日开盘;止损 = 进场 − 2.5 × ATR14[信号日](≤ 0 ⇒ void);每根:先止损(进场当根按止损价,之后跳空按开盘),
再「收盘 < SMA20 ⇒ 下一根开盘出」,再满 120 根按收盘出;10 天无新 bar ⇒ 按最后收盘出(no_data);同名同时只一张(pending / open)。
R = (出 − 进) / (进 − 止) − 0.004 · 进 / (进 − 止)。

数据 = SQL 在库里按同一段窗口函数算出候选信号与其后 122 根日线(只读),存私有数据 s954_rv2_candidates.json。

用法(仓库根目录):
    python3 docs/research/s954_rv2_no200.py --selftest
    python3 docs/research/s954_rv2_no200.py --from-json ~/Projects/looloomi-private/research_data/s954_rv2_candidates.json
    python3 docs/research/s954_rv2_no200.py --from-json ~/Projects/looloomi-private/research_data/s954_rv2_candidates_perp.json \
        --out docs/research/s954_results_perp.json      # 生产现行序列(11-05 起 perp_bv_daily;补登记,以这份为准)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from src.data.evaluation.house_rules import RV2, luw_le  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md 问题 0 + 三问;CI 查 rulings;回本时间只用 house_rules.luw_le)
HOUSE_RULES = {
    "layer": "pod:R-v2 多头单票(L3 名册里的真钱 pod);市场层开关从 200 日线门交给 ⓪",
    "ruler": "单票 R:票数、胜率、平均 R、合计 R、盈亏比(平均赢 R / |平均亏 R|)、最差一张;补报累计 R 曲线的回本时间(house_rules.luw_le)",
    "uses": ["RV2"],
    "rulings": {"① 只做多现货": "R-v2 是多头票、不是 ① 的持仓;这次只改进场过滤,不碰 ①",
                "条件 = 盯不是单": "碰到 ⇒ 回放里信号 = 开票(与生产同口径,为的是和 v2 同尺比);前向版本的闸门是 ⓪,真钱改规则要 Jazz 签",
                "空单是票、要 ⓪ 签名": "没碰:只做多",
                "不提前止盈": "没碰:出场与生产同(止损 / 破 SMA20 / 120 根),没有止盈"},
    "varies": {"单币趋势过滤": "S-954:c > sma200 → c > sma60(Jazz 12-01:机会回看 ≤ 60 天)",
               "市场闸门": "S-954:去掉大币指数 200 日线开票门(200 日线只做红旗);红旗亮时开的票单独报"},
}
assert RV2["slots"] == 10

OUT = "docs/research/s954_results.json"
COST = 0.004
K_STOP = 2.5
MAX_BARS = 120
NO_DATA_D = 9


def ticket_path(r: dict) -> dict:
    """纯函数:一张候选票从信号日之后的日线走到出场(与 r_tickets_scan 的逐日顺序同)。"""
    ds, os_, ls, cs, s20 = r["ds"] or [], r["os"] or [], r["ls"] or [], r["cs"] or [], r["s20"] or []
    if not ds:
        return {"status": "pending"}
    entry, entry_d = float(os_[0]), ds[0]
    stop = entry - K_STOP * float(r["atr14"])
    if stop <= 0:
        return {"status": "void", "entry_d": entry_d, "exit_d": entry_d}
    flag = False
    for k in range(len(ds)):
        d, o, lo, c, sma = ds[k], float(os_[k]), float(ls[k]), float(cs[k]), float(s20[k])
        if k > 0 and (dt.date.fromisoformat(d) - dt.date.fromisoformat(ds[k - 1])).days > NO_DATA_D + 1:   # 生产:last < 当天 − 9
            return _closed(entry, stop, entry_d, ds[k - 1], float(cs[k - 1]), "no_data", k)
        if flag:
            return _closed(entry, stop, entry_d, d, o, "sma20", k)
        if lo <= stop:
            px = o if (k > 0 and o <= stop) else stop
            return _closed(entry, stop, entry_d, d, px, "stop", k + 1)
        if c < sma:
            flag = True
            continue
        if k + 1 >= MAX_BARS:
            return _closed(entry, stop, entry_d, d, c, "time", k + 1)
    last_d, sym_last = ds[-1], r.get("sym_last_d") or ds[-1]
    if flag or len(ds) < MAX_BARS:
        if (dt.date.fromisoformat(r["window_end"]) - dt.date.fromisoformat(sym_last)).days > NO_DATA_D:
            return _closed(entry, stop, entry_d, last_d, float(cs[-1]), "no_data", len(ds))
        mark = float(cs[-1])
        return {"status": "open", "entry_d": entry_d, "entry_px": entry, "stop_px": stop, "mark_d": last_d,
                "r_mark": _r(entry, stop, mark), "bars": len(ds)}
    raise AssertionError("unreachable: 120 根内必出场")


def _r(entry: float, stop: float, px: float) -> float:
    risk = entry - stop
    return (px - entry) / risk - COST * entry / risk


def _closed(entry, stop, entry_d, exit_d, px, why, bars) -> dict:
    return {"status": "closed", "entry_d": entry_d, "entry_px": entry, "stop_px": stop, "exit_d": exit_d,
            "exit_px": px, "exit_reason": why, "r": _r(entry, stop, px), "bars": bars}


def book(cands: list[dict], variant: str) -> list[dict]:
    """同名同时只一张:信号日 < 上一张(pending / open)的出场日 ⇒ 不开;v2 闸门关 ⇒ blocked(不占位)。"""
    out, busy_until = [], {}
    for r in sorted(cands, key=lambda x: (x["signal_d"], x["symbol"])):
        if variant == "v2" and not r["a200"]:
            continue
        if variant == "v3" and not r["a60"]:
            continue
        free = busy_until.get(r["symbol"])
        if free is not None and (free == "open" or r["signal_d"] < free):
            continue
        if variant == "v2" and r.get("gate_open") is False:
            out.append({**_meta(r), "status": "blocked"})
            continue
        p = ticket_path(r)
        out.append({**_meta(r), **p})
        busy_until[r["symbol"]] = p.get("exit_d") or "open"
    return out


def _meta(r: dict) -> dict:
    return {"symbol": r["symbol"], "signal_d": r["signal_d"], "red_flag": r.get("gate_open") is False,
            "gate_dist": r.get("gate_dist"), "a200": r["a200"]}


def stats(ts: list[dict]) -> dict:
    rs = [t["r"] for t in ts if t["status"] == "closed"]
    opn = [t["r_mark"] for t in ts if t["status"] == "open"]
    if not rs:
        return {"n_closed": 0, "n_open": len(opn)}
    w, l_ = [x for x in rs if x > 0], [x for x in rs if x <= 0]
    top5 = sorted(rs)[:-5] if len(rs) > 5 else []
    return {"n_closed": len(rs), "n_open": len(opn), "n_void": sum(t["status"] == "void" for t in ts),
            "win_rate": len(w) / len(rs), "mean_r": sum(rs) / len(rs), "sum_r": sum(rs),
            "avg_win": sum(w) / len(w) if w else None, "avg_loss": sum(l_) / len(l_) if l_ else None,
            "payoff": (sum(w) / len(w)) / abs(sum(l_) / len(l_)) if w and l_ and sum(l_) else None,
            "profit_factor": sum(w) / abs(sum(l_)) if l_ and sum(l_) else None,
            "worst": min(rs), "best": max(rs), "mean_r_ex_top5": (sum(top5) / len(top5)) if top5 else None,
            "open_r_mark": sum(opn), "exit_reasons": {k: sum(1 for t in ts if t.get("exit_reason") == k)
                                                      for k in ("stop", "sma20", "time", "no_data")}}


def underwater(ts: list[dict], start: str, end: str) -> dict:
    """累计 R 曲线(按出场日记账)的最长水下天数;窗口末仍在水下 ⇒ censored_from = 那段的高点日。"""
    ev = sorted((t["exit_d"], t["r"]) for t in ts if t["status"] == "closed")
    cum, peak, peak_d, worst, cur_start = 0.0, 0.0, start, 0, None
    for d, r in ev:
        cum += r
        if cum >= peak - 1e-12:
            if cur_start is not None:
                worst = max(worst, (dt.date.fromisoformat(d) - dt.date.fromisoformat(cur_start)).days)
            peak, peak_d, cur_start = cum, d, None
        elif cur_start is None:
            cur_start = peak_d
    if cur_start is not None:
        open_days = (dt.date.fromisoformat(end) - dt.date.fromisoformat(cur_start)).days
        return {"days": max(worst, open_days), "censored_from": cur_start if open_days >= worst else None,
                "max_dd_r": _max_dd(ev)}
    return {"days": worst, "censored_from": None, "max_dd_r": _max_dd(ev)}


def _max_dd(ev) -> float:
    cum, peak, dd = 0.0, 0.0, 0.0
    for _, r in ev:
        cum += r
        peak = max(peak, cum)
        dd = min(dd, cum - peak)
    return dd


def max_concurrent(ts: list[dict], end: str) -> int:
    ev = []
    for t in ts:
        if t["status"] in ("closed", "open"):
            ev += [(t["entry_d"], 1), (t.get("exit_d") or end, -1)]
    n = m = 0
    for _, s in sorted(ev, key=lambda x: (x[0], x[1])):
        n += s
        m = max(m, n)
    return m


def run(path: str) -> dict:
    data = json.load(open(os.path.expanduser(path)))
    rows = data["rows"]
    end = max(d for r in rows for d in (r["ds"] or [r["signal_d"]]))
    for r in rows:
        r["window_end"] = end
    out = {"window": ["2025-01-01", "2026-11-29"], "bars_to": end, "n_candidates": len(rows)}
    books = {v: book(rows, v) for v in ("v2", "v3")}
    v2_real = [t for t in books["v2"] if t["status"] != "blocked"]
    out["v2"] = {**stats(v2_real), "n_blocked": sum(t["status"] == "blocked" for t in books["v2"]),
                 "underwater": underwater(v2_real, "2025-01-01", end), "max_concurrent": max_concurrent(v2_real, end)}
    v3 = books["v3"]
    out["v3"] = {**stats(v3), "underwater": underwater(v3, "2025-01-01", end), "max_concurrent": max_concurrent(v3, end)}
    out["v3_red_flag_on"] = stats([t for t in v3 if t["red_flag"]])
    out["v3_red_flag_off"] = stats([t for t in v3 if not t["red_flag"]])
    out["v3_only_sma60_not_200"] = stats([t for t in v3 if not t["a200"]])
    out["v3_also_above_200"] = stats([t for t in v3 if t["a200"]])
    out["v2_blocked_would_have"] = stats([t for t in v3 if t["red_flag"] and t["a200"]])
    out["luw_v3_le_v2"] = luw_le(out["v3"]["underwater"], out["v2"]["underwater"])
    s = out["v3"]
    out["gate"] = {"mean_r_pos": bool(s.get("mean_r", 0) > 0), "payoff_ge_1_5": bool((s.get("payoff") or 0) >= 1.5)}
    out["gate"]["pass"] = out["gate"]["mean_r_pos"] and out["gate"]["payoff_ge_1_5"]
    by_q = {}
    for t in v3:
        if t["status"] == "closed":
            q = t["signal_d"][:4] + "Q" + str((int(t["signal_d"][5:7]) - 1) // 3 + 1)
            by_q.setdefault(q, []).append(t["r"])
    out["v3_by_quarter"] = {q: {"n": len(v), "mean_r": sum(v) / len(v), "sum_r": sum(v)} for q, v in sorted(by_q.items())}
    out["tickets"] = {v: [{k: t.get(k) for k in ("symbol", "signal_d", "status", "entry_d", "exit_d", "exit_reason",
                                                 "r", "r_mark", "red_flag", "a200")} for t in ts] for v, ts in books.items()}
    return out


def selftest() -> None:
    base = {"symbol": "X", "signal_d": "2025-01-01", "atr14": 1.0, "a200": True, "a60": True, "gate_open": True,
            "sym_last_d": "2025-12-31", "window_end": "2025-12-31"}
    days = [(dt.date(2025, 1, 2) + dt.timedelta(days=i)).isoformat() for i in range(130)]
    # 进场当根就破止损 ⇒ 止损价出,R = −1 − 成本
    r = {**base, "ds": days[:3], "os": [10, 9, 9], "ls": [7.4, 9, 9], "cs": [8, 9, 9], "s20": [5, 5, 5]}
    p = ticket_path(r)
    assert p["exit_reason"] == "stop" and abs(p["r"] - (-1 - 0.004 * 10 / 2.5)) < 1e-12
    # 第二根跳空低开在止损下 ⇒ 按开盘出
    r = {**r, "ls": [9, 6, 6], "os": [10, 6.5, 6], "cs": [9.5, 6.5, 6]}
    assert ticket_path(r)["exit_px"] == 6.5
    # 收盘破 SMA20 ⇒ 下一根开盘出,那一根不再查止损
    r = {**base, "ds": days[:3], "os": [10, 11, 12], "ls": [9.5, 10.5, 1], "cs": [10.5, 11, 12], "s20": [9, 12, 12]}
    p = ticket_path(r)
    assert p["exit_reason"] == "sma20" and p["exit_d"] == days[2] and p["exit_px"] == 12
    # 满 120 根按收盘出;第 120 根收盘破 SMA20 ⇒ 先立旗,下一根开盘出
    n = 122
    r = {**base, "ds": days[:n], "os": [10] * n, "ls": [9.5] * n, "cs": [10.2] * n, "s20": [9] * n}
    p = ticket_path(r)
    assert p["exit_reason"] == "time" and p["bars"] == 120 and p["exit_d"] == days[119]
    r2 = {**r, "s20": [9] * 119 + [11, 9, 9]}
    p2 = ticket_path(r2)
    assert p2["exit_reason"] == "sma20" and p2["exit_d"] == days[120]
    # 同名不重叠;v2 闸门关 ⇒ blocked 且不占位
    a = {**base, "ds": days[:5], "os": [10] * 5, "ls": [9.5] * 5, "cs": [10.2] * 5, "s20": [9] * 5, "sym_last_d": days[4], "window_end": days[4]}
    b = {**a, "signal_d": days[1]}
    c = {**a, "signal_d": days[2], "gate_open": False}
    assert [t["status"] for t in book([a, b], "v3")] == ["open"]
    assert [t["status"] for t in book([c, a], "v2")] == ["open"]
    assert [t["status"] for t in book([{**a, "gate_open": False}, b], "v2")] == ["blocked", "open"]
    # 回本时间:窗口末仍在水下 ⇒ censored
    ts = [{"status": "closed", "exit_d": "2025-02-01", "r": 1.0}, {"status": "closed", "exit_d": "2025-03-01", "r": -2.0}]
    u = underwater(ts, "2025-01-01", "2025-06-01")
    assert u["censored_from"] == "2025-02-01" and u["days"] == 120 and u["max_dd_r"] == -2.0
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--from-json" in sys.argv:
        res = run(sys.argv[sys.argv.index("--from-json") + 1])
        out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else OUT
        json.dump(res, open(out, "w"), ensure_ascii=False, indent=1, default=str)
        print(json.dumps({k: v for k, v in res.items() if k != "tickets"}, ensure_ascii=False, indent=1, default=str))
