"""S-956:R-v2 单票的 200 日线换角色 —— 整体升级里 Seth 这一件(Jazz 12-01「重新测,你和 abc 都一起跑,整体大升级」)。
回放,研究用,不进任何账、不动钱。口径与门见台账「S-956 — 整体升级」(先登记后计算)。

生产 P = 单币 c > sma200 + 大币指数 200 日线闸门(r_tickets_scan,永续序列);升级版 U = 单币挡换成 **60 日相对强弱**
(币 60 日收益 > 大币指数 60 日收益),大币 200 日线保留为红旗挡。另报 3 × 2 格(单币:200 日线 / 60 日相对强弱 / 无 ×
大币红旗:有 / 无)作诊断,门只判 U 对 P(`cycle_report.gate`)。
S-954 之后补齐的:全历史(2020 起)、扣资金费、取数 SQL 存档(私有 s956_candidates.sql,sha 写在数据文件里)、
账户口径(10 个槽位先到先得、每票风险 0.75% 权益、名义上限 80%、来回 0.4%)、配对块自助、回本时间走 house_rules。

单票路径直接用 S-954 那一份(`s954_rv2_no200.ticket_path`,T-460 逐条对过生产)。资金费:持有到收盘的每一根扣当天
资金费(binance_perp 8h 平均 × 次数,多头付正费率);开盘出场那天不扣,按收盘出场(到期)那天扣。
持有基准 HOLD = 大币 PIT 市值指数(① 的回放只从 2023 起;全窗口用它当替身,当下周期另报对 ①)。

用法(仓库根目录):
    python3 docs/research/s956_rv2_cycle.py --selftest
    python3 docs/research/s956_rv2_cycle.py --from-json ~/Projects/looloomi-private/research_data/s956_candidates.json
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
from src.data.evaluation import cycle_report as CR  # noqa: E402
from src.data.evaluation.house_rules import CYCLE, RV2  # noqa: E402
import s954_rv2_no200 as K  # noqa: E402

HOUSE_RULES = {
    "layer": "pod:R-v2 多头单票(L3 名册里的真钱 pod);大币 200 日线 = 红旗挡,前向由 ⓪ 管",
    "ruler": "cycle_report 成绩单(全窗口 / 2023 起当下周期 / S-951 事件段;对生产版与对持有的 ln 超额、回本时间、配对块自助)+ 单票 R 表",
    "uses": ["RV2", "CYCLE"],
    "rulings": {"① 只做多现货": "R-v2 是多头票、不是 ① 的持仓;只改进场的挡,不碰 ①",
                "条件 = 盯不是单": "碰到 ⇒ 回放里信号 = 开票(与生产同尺);前向闸门是 ⓪,真钱改规则要 Jazz 签",
                "空单是票、要 ⓪ 签名": "没碰:只做多",
                "不提前止盈": "没碰:出场同生产(止损 / 破 SMA20 / 120 根)"},
    "varies": {"单币挡": "S-956:c > sma200 → 币 60 日收益 > 大币指数 60 日收益(Jazz 12-01:机会回看 ≤ 60 天)",
               "诊断格": "S-956:单币挡 {200 日线, 60 日相对强弱, 无} × 大币红旗 {有, 无},只报不判"},
    "lookbacks": {"sma200_coin": (200, "veto"), "majors_200d_gate": (200, "veto"), "r60_vs_m60": (60, "enter"),
                  "hh40_breakout": (40, "enter"), "adv40_volume": (40, "enter"), "adv30_liquidity": (30, "data_gate"),
                  "dd365_mindd120": (365, "data_gate"), "listed_220": (220, "data_gate"), "atr14_stop": (14, "risk_scale"),
                  "sma20_exit": (20, "exit")},
}
assert CYCLE["lookback_max_d"] == 60

OUT = "docs/research/s956_results.json"
END = "2026-11-30"
COIN = {"s200": lambda r: bool(r["a200"]), "rs60": lambda r: r["r60"] is not None and r["m60"] is not None and r["r60"] > r["m60"],
        "none": lambda r: True}
CELLS = [(c, m) for c in ("s200", "rs60", "none") for m in ("on", "off")]
P, U = ("s200", "on"), ("rs60", "on")
SLOTS, RISK, CAP, HALF_COST = RV2["slots"], RV2["risk_per_ticket"], RV2["notional_cap"], 0.002


def with_funding(r: dict, p: dict) -> dict:
    """在 ticket_path 的结果上扣资金费(R 与逐日两份)。"""
    if p.get("status") not in ("closed", "open"):
        return p
    ds, fu = r["ds"], r["fu"] or [0.0] * len(r["ds"])
    i_exit = ds.index(p["exit_d"]) if p.get("exit_d") in ds else len(ds)
    held = list(range(0, i_exit + (1 if p.get("exit_reason") in ("time", "no_data") else 0)))
    if p["status"] == "open":
        held = list(range(len(ds)))
    f = sum(float(fu[i]) for i in held if i < len(fu))
    risk = p["entry_px"] - p["stop_px"]
    out = {**p, "fund_sum": f, "fund_r": f * p["entry_px"] / risk, "held_idx": held}
    if p["status"] == "closed":
        out["r_net"] = p["r"] - out["fund_r"]
    return out


def book(cands: list[dict], coin: str, mkt: str) -> list[dict]:
    """纸面票(同名同时只一张;红旗挡下的记 blocked、不占位)—— 与 S-954 的 book 同式,只换挡。"""
    out, busy = [], {}
    for r in sorted(cands, key=lambda x: (x["signal_d"], x["symbol"])):
        if not COIN[coin](r):
            continue
        free = busy.get(r["symbol"])
        if free is not None and (free == "open" or r["signal_d"] < free):
            continue
        if mkt == "on" and r.get("gate_open") is False:
            out.append({"symbol": r["symbol"], "signal_d": r["signal_d"], "status": "blocked"})
            continue
        p = with_funding(r, K.ticket_path(r))
        out.append({"symbol": r["symbol"], "signal_d": r["signal_d"], "_row": r, **p})
        busy[r["symbol"]] = p.get("exit_d") or "open"
    return out


def account(tickets: list[dict], start: str, end: str = END) -> tuple[pd.Series, dict]:
    """账户:10 个槽位按纸面先到先得;每票风险 = 进场日权益 × 0.75%;总名义 ≤ 80% 权益(放不下就缩到放得下);
    进出各 0.2%;逐日按收盘记账,资金费按持有到收盘的那几根扣。返回 (日收益, 摘要)。"""
    tk = [t for t in tickets if t["status"] in ("closed", "open")]
    by_entry: dict[str, list] = {}
    for t in sorted(tk, key=lambda x: (x["signal_d"], x["symbol"])):
        by_entry.setdefault(t["entry_d"], []).append(t)
    days = pd.date_range(start, end, freq="D")
    eq, open_, rets, taken, skipped, scaled = 1.0, [], [], 0, 0, 0
    for day in days:
        d = day.date().isoformat()
        eq0, pnl = eq, 0.0
        for t in by_entry.get(d, []):
            if len(open_) >= SLOTS:
                skipped += 1
                continue
            units = RISK * eq0 / (t["entry_px"] - t["stop_px"])
            room = CAP * eq0 - sum(o["units"] * o["mark"] for o in open_)
            if units * t["entry_px"] > room:
                if room <= 0.01 * eq0:
                    skipped += 1
                    continue
                units, scaled = room / t["entry_px"], scaled + 1
            pnl -= units * t["entry_px"] * HALF_COST
            open_.append({"t": t, "units": units, "mark": t["entry_px"], "i": 0})
            taken += 1
        keep = []
        for o in open_:
            t, r = o["t"], o["t"]["_row"]
            ds = r["ds"]
            if o["i"] < len(ds) and ds[o["i"]] == d:
                i = o["i"]
                if t["status"] == "closed" and t["exit_d"] == d:
                    pnl += o["units"] * (t["exit_px"] - o["mark"]) - o["units"] * t["exit_px"] * HALF_COST
                    if i in t["held_idx"]:
                        pnl -= o["units"] * float(r["cs"][i]) * float((r["fu"] or [0])[i] if i < len(r["fu"] or []) else 0)
                    continue
                c = float(r["cs"][i])
                pnl += o["units"] * (c - o["mark"])
                if i in t["held_idx"]:
                    pnl -= o["units"] * c * float(r["fu"][i] if r["fu"] and i < len(r["fu"]) else 0)
                o["mark"], o["i"] = c, i + 1
            elif t["status"] == "closed" and t["exit_d"] <= d:            # no_data 出场(出场日早于今天的缺口)
                pnl += o["units"] * (t["exit_px"] - o["mark"]) - o["units"] * t["exit_px"] * HALF_COST
                continue
            keep.append(o)
        open_ = keep
        eq = eq0 + pnl
        rets.append(pnl / eq0)
    return pd.Series(rets, index=days), {"taken": taken, "skipped_slots_or_cap": skipped, "scaled_to_cap": scaled, "end_equity": eq}


def r_stats(ts: list[dict], frm: str = "0000") -> dict:
    rs = [t["r_net"] for t in ts if t["status"] == "closed" and t["signal_d"] >= frm]
    if not rs:
        return {"n": 0}
    w, l_ = [x for x in rs if x > 0], [x for x in rs if x <= 0]
    gross = [t["r"] for t in ts if t["status"] == "closed" and t["signal_d"] >= frm]
    return {"n": len(rs), "win": len(w) / len(rs), "mean_r_net": sum(rs) / len(rs), "sum_r_net": sum(rs),
            "mean_r_gross": sum(gross) / len(gross), "fund_r_mean": (sum(gross) - sum(rs)) / len(rs),
            "payoff": (sum(w) / len(w)) / abs(sum(l_) / len(l_)) if w and l_ else None,
            "pf": sum(w) / abs(sum(l_)) if l_ and sum(l_) else None, "worst": min(rs), "best": max(rs),
            "top1_share": max(rs) / sum(w) if w else None}


def run(path: str) -> dict:
    data = json.load(open(os.path.expanduser(path)))
    rows = [r for r in data["rows"] if r["ds"]]
    for r in rows:
        r["window_end"] = END
    books = {f"{c}_{m}": book(rows, c, m) for c, m in CELLS}
    start = min(r["signal_d"] for r in rows)
    accts, acct_meta = {}, {}
    for k, ts in books.items():
        accts[k], acct_meta[k] = account(ts, start)
    maj = pd.Series({pd.Timestamp(d): v for d, v in data["majors_ret"]}).sort_index()
    arms = {"P": accts["s200_on"], "U": accts["rs60_on"], "HOLD": maj.reindex(accts["s200_on"].index).fillna(0.0)}
    arms.update({k: v for k, v in accts.items() if k not in ("s200_on", "rs60_on")})
    rep = CR.report(arms, base="P", hold="HOLD")
    out = {"data_sql_sha12": data.get("sql_sha12"), "n_candidates": len(rows), "window": rep["window"],
           "gate_U": CR.gate(rep, "U"), "report": rep, "account": acct_meta,
           "tickets": {k: {"whole": r_stats(ts), "cycle": r_stats(ts, CR.CYCLE_FROM),
                           "blocked": sum(t["status"] == "blocked" for t in ts)} for k, ts in books.items()},
           "u_vs_p_diff": diff_tickets(books["s200_on"], books["rs60_on"])}
    out["ticket_list"] = {k: [{x: t.get(x) for x in ("symbol", "signal_d", "status", "entry_d", "exit_d", "exit_reason", "r", "r_net")}
                              for t in ts] for k, ts in books.items() if k in ("s200_on", "rs60_on")}
    return out


def diff_tickets(p: list[dict], u: list[dict]) -> dict:
    kp = {(t["symbol"], t["signal_d"]): t for t in p if t["status"] == "closed"}
    ku = {(t["symbol"], t["signal_d"]): t for t in u if t["status"] == "closed"}
    only_u = [ku[k]["r_net"] for k in ku.keys() - kp.keys()]
    only_p = [kp[k]["r_net"] for k in kp.keys() - ku.keys()]
    f = lambda xs: {"n": len(xs), "mean_r_net": sum(xs) / len(xs) if xs else None, "sum_r_net": sum(xs)}  # noqa: E731
    return {"only_in_U": f(only_u), "only_in_P": f(only_p), "both": len(kp.keys() & ku.keys())}


def selftest() -> None:
    days = [(dt.date(2025, 1, 2) + dt.timedelta(days=i)).isoformat() for i in range(10)]
    base = {"symbol": "X", "signal_d": "2025-01-01", "atr14": 1.0, "a200": True, "r60": 0.2, "m60": 0.1, "gate_open": True,
            "sym_last_d": days[-1], "window_end": days[-1], "ds": days[:4], "os": [10, 10, 11, 12], "ls": [9.5, 9.8, 10.5, 1],
            "cs": [10.5, 10.8, 11.5, 12], "s20": [9, 9, 12, 12], "fu": [0.001, 0.001, 0.001, 0.001]}
    p = with_funding(base, K.ticket_path(base))
    assert p["exit_reason"] == "sma20" and p["exit_d"] == days[3] and p["held_idx"] == [0, 1, 2]
    assert abs(p["fund_r"] - 0.003 * 10 / 2.5) < 1e-12 and abs(p["r_net"] - (p["r"] - p["fund_r"])) < 1e-12
    assert COIN["rs60"](base) and not COIN["rs60"]({**base, "r60": 0.05}) and COIN["none"]({})
    blocked = {**base, "signal_d": "2024-12-31", "gate_open": False}
    assert [t["status"] for t in book([blocked, base], "s200", "on")] == ["blocked", "closed"]
    assert [t["status"] for t in book([blocked, base], "s200", "off")] == ["closed"]      # 无红旗:先到的那张占位
    r, meta = account(book([base], "s200", "on"), "2025-01-01", days[-1])
    units = RISK / 2.5
    exp = units * (12 - 10) - units * 10 * HALF_COST - units * 12 * HALF_COST - units * (10.5 + 10.8 + 11.5) * 0.001
    assert meta["taken"] == 1 and abs(((1 + r).prod() - 1) - exp) < 1e-9, ((1 + r).prod() - 1, exp)
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--from-json" in sys.argv:
        res = run(sys.argv[sys.argv.index("--from-json") + 1])
        json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
        print(json.dumps({"gate_U": res["gate_U"], "account": res["account"], "u_vs_p_diff": res["u_vs_p_diff"]}, ensure_ascii=False, indent=1, default=str))
        for seg in ("whole", "cycle"):
            print("==", seg)
            for k, v in res["report"][seg].items():
                print(f"  {k:9s} total={v['total']:+.3f} ln={v['ln']:+.3f} vsP={v['ln_vs_base']:+.3f} vsHOLD={v['ln_vs_hold']:+.3f} "
                      f"mdd={v['max_dd']:+.3f} uw={v['underwater']} luwP={v['luw_le_base']}")
        for k, v in res["tickets"].items():
            print(k, "whole", {x: (round(y, 3) if isinstance(y, float) else y) for x, y in v["whole"].items()})
            print(k, "cycle", {x: (round(y, 3) if isinstance(y, float) else y) for x, y in v["cycle"].items()}, "blocked", v["blocked"])
        print("ab:", res["report"]["ab_cycle_vs_base"].get("U"))
