"""S-932:把 S-931 的结构推到别的资产 —— 研究用,不进任何账、不动钱。口径与算式见台账 S-932(先登记后计算)。

每个资产一条独立的腿:
- BASE = X1V 现货版:生产 `tom.trade_path(close, 'rally', 0, 'l20', vol=True)`,截在 1.0(TRADE_PATH §3c)。
- V1 = BASE + ⓪ 否决:该资产**自己的**周线坏 × `stable_supply_30d` ≤ 0 ⇒ 防守,防守日 g 清零;退出 = 周线不坏 且(稳定币 > 0 或 主动买盘 ≥ 0.5)。
- V2 = V1 + T-370 v1 票(只加密;`house_rules.T370`,触发调生产 `setup_watch.trigger_1`,名义 = 该腿净值 10%)。
宇宙:2021-01-01 以前就有日线的 72 个 Binance USDT 永续 + XAUUSD / ACWI / QQQ / SPY。

用法(仓库根目录):
    python3 docs/research/s932_multi_asset.py --selftest
    python3 docs/research/s932_multi_asset.py --from-json s932_data.json
"""
from __future__ import annotations

import bisect
import datetime as dt
import importlib.util
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from src.data.evaluation.house_rules import EXPOSURE, T370  # noqa: E402
from src.data.evaluation.setup_watch import trigger_1  # noqa: E402
from src.data.signals.tom import trade_path, trade_returns  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md;CI 查)
HOUSE_RULES = {
    "layer": "③ 每个资产一条腿:X1V 现货版 + ⓪ 否决 +(加密)空头票",
    "ruler": "跨资产:几成资产崩塌亏得少 / 上涨不让 / 回本不更慢;票:占名义 % 的均值与盈亏比(DECISIONS 11-11 / 11-15)",
    "uses": ["T370", "EXPOSURE"],
    "varies": {"X1V 上限": "S-932:截在 1.0(TRADE_PATH §3c 现货版),生产 BTC_X1V / ETH_X1V 臂不截",
               "⓪ 的周线": "S-932:用该资产自己的周线(S-928 / S-931 用 BTC 的)",
               "稳定币维度": "S-932:当全球流动性温度计用到非加密资产(S-850)",
               "⓪ 签名": "S-932:用机械的 ⓪ 代理 Jazz 的签名(同 S-929 / S-931)",
               "⓪ 否决层": "S-931:新加的一层 —— 防守日把 X1V 的 g 清零、不做反弹单(S-932 推到每个资产)",
               "X1V 的输入": "S-932:内核用在单资产收盘上(生产 CORE_X1V 的输入是 ① NAV)"},
}

OUT = "docs/research/s932_results.json"
START, SPLIT, END = dt.date(2020, 2, 1), dt.date(2023, 1, 1), dt.date(2026, 11, 19)
CRASH = {"crypto": 0.30, "tradfi": 0.15}
RALLY = {"crypto": 0.80, "tradfi": 0.30}
NOTIONAL = T370["tiers"][1] / 2      # 档位 2 = 空头总名义 20%,均分到两个币(同 S-929);每条腿一张票
COST = 0.001
#: 净敞口 = X1V 的 g ∈ [0, 1] − 票的名义 ∈ [0, NOTIONAL] —— 必须落在现行允许区间里(S-935:EXPOSURE 按值用)
assert EXPOSURE["allowed"][0] <= -NOTIONAL and EXPOSURE["allowed"][1] >= 1.0
N_SHIFT, SEED, MIN_SHIFT = 200, 932, 60


def D(s: str) -> dt.date:
    return dt.datetime.strptime(s, "%y%m%d").date()


def asof(series: dict, d: dt.date, max_age: int):
    for k in range(max_age + 1):
        v = series.get(d - dt.timedelta(days=k))
        if v is not None:
            return v
    return None


# ── ⓪(每个资产自己的周线)──────────────────────────────────────────────────

def weekly_states(days: list, close: dict, stable: dict, taker: dict, use_taker: bool) -> dict:
    """周日 → {defend, ready}。周收盘 = ≤ 周日的最近一个收盘。"""
    first, last = days[0], days[-1]
    sun = first + dt.timedelta(days=(6 - first.weekday()) % 7)
    out, wk, defend = {}, [], False
    while sun <= last:
        i = bisect.bisect_right(days, sun) - 1
        if i >= 0:
            wk.append(close[days[i]])
            if len(wk) >= 10:
                flag = wk[-1] < np.mean(wk[-10:]) and wk[-1] < wk[-5]
                st = asof(stable, sun, 7)
                tk = asof(taker, sun, 7) if use_taker else None
                drain = st is not None and st <= 0
                leave = (not flag) and ((st is not None and st > 0) or (tk is not None and tk >= 0.5))
                defend = (defend and not leave) or ((not defend) and flag and drain)
                out[sun] = {"defend": bool(defend), "ready": st is not None}
            else:
                out[sun] = {"defend": False, "ready": False}
        sun += dt.timedelta(days=7)
    return out


def calendar(days: list) -> list:
    """从第一根到最后一根的后一天,逐个日历日(S-935:防守状态对周末也要有定义)。"""
    return [days[0] + dt.timedelta(days=k) for k in range((days[-1] - days[0]).days + 2)]


def daily_defend(days: list, weekly: dict) -> dict:
    """第 d 天的状态 = d 之前(不含 d)最近一个周日的判定。传入日历日(`calendar`),周末也有状态。"""
    suns = sorted(weekly)
    out = {}
    for d in days:
        j = bisect.bisect_left(suns, d) - 1
        out[d] = weekly[suns[j]]["defend"] if j >= 0 else False
    return out


# ── 腿 ────────────────────────────────────────────────────────────────────

def x1v(s: pd.Series) -> pd.Series:
    return trade_path(s, "rally", 0.0, "l20", True).clip(upper=1.0)


def veto(g: pd.Series, defend: dict) -> pd.Series:
    """g[d] = 从 d 收盘拿到下一根收盘的仓位;**日历日** d+1 在防守里 ⇒ 清零(S-935 / T-448 (b))。
    原来用序列里的下一根:只有交易日的资产,周五那一根会吃到「下一个周日」的判定(判定在周五收盘之后)。"""
    out = g.copy()
    for i, ts in enumerate(g.index):
        if defend.get(ts.date() + dt.timedelta(days=1)):
            out.iloc[i] = 0.0
    return out


def leg_nav(days: list, ret: pd.Series) -> np.ndarray:
    r = {ts.date(): float(v) for ts, v in ret.items()}
    return np.cumprod([1.0] + [1 + r.get(d, 0.0) for d in days[1:]])


def tickets_nav(days, base_ret: pd.Series, bars: dict, fund: dict, d200: dict, stable: dict, defend: dict, weekly: dict) -> tuple:
    """V2:V1 的日收益 + 该资产自己的 T-370 v1 票。bars[d] = (o, h, l, c)。"""
    r = {ts.date(): float(v) for ts, v in base_ret.items()}
    eq, nav, t, done = 1.0, [1.0], None, []
    hist = [{"d": d.isoformat(), "high": bars[d][1], "low": bars[d][2], "close": bars[d][3]} for d in days]
    for i in range(1, len(days)):
        d = days[i]
        pnl = eq * r.get(d, 0.0)
        if t is not None:
            o, h, l, c = bars[d]
            ex = why = None
            if o >= t["stop"]:
                ex, why = o, "stop"
            elif h >= t["stop"]:
                ex, why = t["stop"], "stop"
            elif (d - t["entry_d"]).days >= T370["horizon_d"]:
                ex, why = c, "time"
            mark = ex if ex is not None else c
            fd = fund.get(d, 0.0)
            pnl += t["n"] * (t["mark"] - mark) / t["entry"] + t["n"] * fd
            t["fund"] += fd
            t["mark"] = mark
            if ex is not None:
                pnl -= COST * t["n"]
                t.update(exit_d=d, exit=ex, why=why)
                done.append(t)
                t = None
        eq += pnl
        if t is not None and d in weekly and not weekly[d]["defend"]:
            eq -= COST * t["n"]
            t.update(exit_d=d, exit=t["mark"], why="reason_gone")
            done.append(t)
            t = None
        if t is None and i + 1 < len(days) and defend.get(d + dt.timedelta(days=1)):
            f7 = [fund.get(d - dt.timedelta(days=k)) for k in range(7)]
            f7 = float(np.mean([x for x in f7 if x is not None])) if fund.get(d) is not None else None
            hit = trigger_1(hist[max(0, i - 20):i + 1], d, asof(d200, d, 3), asof(stable, d, 3), f7)
            if hit:
                n = NOTIONAL * eq
                eq -= COST * n
                t = {"entry_d": d, "entry": hit["entry"], "stop": hit["stop"], "n": n, "mark": hit["entry"], "fund": 0.0}
        nav.append(eq)
    if t is not None:
        t.update(exit_d=None, exit=t["mark"], why="open")
        done.append(t)
    for x in done:
        x["pct"] = (x["entry"] - x["exit"]) / x["entry"] + x["fund"] - 2 * COST
    return np.array(nav), done


# ── 尺 ────────────────────────────────────────────────────────────────────

def luw(days, nav, mask=None) -> int:
    idx = [i for i in range(len(days)) if mask is None or mask[i]]
    if not idx:
        return 0
    peak, pd_, longest = -1.0, None, 0
    for i in idx:
        if nav[i] >= peak:
            if pd_ is not None:
                longest = max(longest, (days[i] - pd_).days)
            peak, pd_ = nav[i], days[i]
    return max(longest, (days[idx[-1]] - pd_).days)


def episodes(days, close, thr_c, thr_r) -> tuple:
    cl = [close[d] for d in days]
    crashes, peak_i, i = [], 0, 1
    while i < len(cl):
        if cl[i] >= cl[peak_i]:
            peak_i, i = i, i + 1
            continue
        j = i
        while j < len(cl) and cl[j] < cl[peak_i]:
            j += 1
        tr = min(range(peak_i, j), key=lambda k: cl[k])
        if 1 - cl[tr] / cl[peak_i] >= thr_c:
            crashes.append((days[peak_i], days[tr]))
        if j >= len(cl):
            break
        peak_i, i = j, j + 1
    rallies = []
    for k, (p, t) in enumerate(crashes):
        nxt = crashes[k + 1][0] if k + 1 < len(crashes) else days[-1]
        if close[nxt] / close[t] - 1 >= thr_r:
            rallies.append((t, nxt))
    return crashes, rallies


def asset_report(name, cls, days, close, navs, first_ready) -> dict:
    pos = {d: i for i, d in enumerate(days)}
    crashes, rallies = episodes(days, close, CRASH[cls], RALLY[cls])
    ct = [{"peak": str(p), "trough": str(t), "px": round(close[t] / close[p] - 1, 4), "evaluable": p >= first_ready,
           **{k: round(float(nv[pos[t]] / nv[pos[p]] - 1), 4) for k, nv in navs.items()}} for p, t in crashes]
    rt = []
    for t, p in rallies:
        base = np.log(close[p] / close[t])
        rt.append({"trough": str(t), "peak": str(p), **{k: round(float(np.log(nv[pos[p]] / nv[pos[t]]) / base), 3) for k, nv in navs.items()}})
    m = np.array([d < SPLIT for d in days])
    stats = {k: {"total": round(float(nv[-1] - 1), 3), "luw_all": luw(days, nv), "luw_disc": luw(days, nv, m), "luw_hold": luw(days, nv, ~m)}
             for k, nv in navs.items()}
    top = "V2" if "V2" in navs else "V1"
    ev = [c for c in ct if c["evaluable"]]
    d_crash = float(np.mean([c[top] - c["BASE"] for c in ev])) if ev else None
    d_cap = float(np.mean([r[top] - r["BASE"] for r in rt])) if rt else None
    d_luw = stats["BASE"]["luw_all"] - stats[top]["luw_all"]
    d_crash_v1 = float(np.mean([c["V1"] - c["BASE"] for c in ev])) if ev else None
    return {"asset": name, "class": cls, "window": [str(days[0]), str(days[-1])], "n_days": len(days), "stats": stats, "crash": ct, "rally": rt,
            "d_crash": d_crash, "d_crash_v1": d_crash_v1, "d_cap": d_cap, "d_luw": d_luw}


def run_asset(name, cls, data, stable, cache, want_tickets=True) -> tuple:
    if cls == "crypto":
        bars = {d: v for d, v in data["px"][name].items() if START <= d <= END}
        close = {d: v[3] for d, v in bars.items()}
    else:
        bars = None
        close = {d: v for d, v in data["tradfi"][name].items() if START <= d <= END}
    days = sorted(close)
    full = sorted(data["px"][name] if cls == "crypto" else data["tradfi"][name])
    full_close = {d: (data["px"][name][d][3] if cls == "crypto" else data["tradfi"][name][d]) for d in full if d <= END}
    if name not in cache:
        s = pd.Series({pd.Timestamp(d): v for d, v in full_close.items()}).sort_index()
        g0 = x1v(s)
        cache[name] = (s, g0, trade_returns(s, g0))
    s, g0, r0 = cache[name]
    wk = weekly_states(sorted(full_close), full_close, stable, data["taker"], cls == "crypto")
    dd_full = daily_defend(calendar(sorted(full_close)), wk)
    g1 = veto(g0, dd_full)
    r1 = trade_returns(s, g1)
    navs = {"BASE": leg_nav(days, r0), "V1": leg_nav(days, r1)}
    tk = []
    if cls == "crypto" and want_tickets:
        wkw = {x: v for x, v in wk.items() if x in set(days)}
        navs["V2"], tk = tickets_nav(days, r1, bars, data["fund"].get(name, {}), data["d200"], stable, dd_full, wkw)
    first_ready = min((x for x, v in wk.items() if v["ready"] and x >= days[0]), default=days[-1])
    rep = asset_report(name, cls, days, close, navs, first_ready)
    rep["defend_days"] = int(sum(1 for d in days if dd_full.get(d)))
    return rep, tk


def judge(reps: list, tickets: list, shift_pct) -> dict:
    out = {}
    for cls in ("crypto", "tradfi"):
        rs = [r for r in reps if r["class"] == cls]
        ev = [r for r in rs if r["d_crash"] is not None]
        g1 = sum(1 for r in ev if r["d_crash"] > 0) / max(len(ev), 1)
        cap = [r for r in rs if r["d_cap"] is not None]
        g2 = sum(1 for r in cap if r["d_cap"] >= -0.10) / max(len(cap), 1)
        g3 = sum(1 for r in rs if r["d_luw"] >= 0) / max(len(rs), 1)
        need1 = 0.70 if cls == "crypto" else 0.75
        out[cls] = {"n": len(rs), "n_with_crash": len(ev), "g1_share": round(g1, 3) if ev else None, "g1": bool(g1 >= need1) if ev else None,
                    "n_with_rally": len(cap), "g2_share": round(g2, 3) if cap else None, "g2": bool(g2 >= 0.80) if cap else None,
                    "g3_share": round(g3, 3), "g3": bool(g3 >= 0.70),
                    "median_d_crash": round(float(np.median([r["d_crash"] for r in ev])), 4) if ev else None,
                    "median_d_luw": float(np.median([r["d_luw"] for r in rs])) if rs else None}
    seg = {}
    for name, m in (("disc", lambda t: t["entry_d"] < SPLIT), ("hold", lambda t: t["entry_d"] >= SPLIT)):
        x = np.array([t["pct"] for t in tickets if m(t)])
        w, lo = x[x > 0], x[x <= 0]
        seg[name] = {"n": int(len(x)), "mean_pct": round(float(x.mean()), 4) if len(x) else None,
                     "payoff": round(float(w.mean() / -lo.mean()), 2) if len(w) and len(lo) and lo.mean() < 0 else None, "win": round(float((x > 0).mean()), 3) if len(x) else None}
    g5 = all(seg[s]["n"] and seg[s]["mean_pct"] > 0 and (seg[s]["payoff"] or 0) >= 2 for s in seg)
    out["tickets"] = seg
    out["g4_shift_pct"] = shift_pct
    out["g4"] = bool(shift_pct is not None and shift_pct >= 0.90)
    out["g5"] = bool(g5)
    out["crypto_pass"] = all(out["crypto"][k] is True for k in ("g1", "g2", "g3")) and out["g4"] and out["g5"]
    out["tradfi_pass"] = all(out["tradfi"][k] is True for k in ("g1", "g2", "g3"))       # None = 没有可评的段 ⇒ 判不了,不算过
    return out


def run(data: dict, n_shift: int = N_SHIFT) -> dict:
    stable = data["stable"]
    cache, reps, tickets = {}, [], []
    assets = [(a, "crypto") for a in sorted(data["px"])] + [(a, "tradfi") for a in sorted(data["tradfi"])]
    for name, cls in assets:
        rep, tk = run_asset(name, cls, data, stable, cache)
        reps.append(rep)
        tickets += [{**t, "asset": name} for t in tk]
    # 平移零分布:只对 V1、只对加密;把稳定币整条序列循环平移
    sd = sorted(stable)
    sv = [stable[d] for d in sd]
    rng = np.random.default_rng(SEED)
    crypto = [r for r in reps if r["class"] == "crypto" and r["d_crash_v1"] is not None]
    real = float(np.mean([r["d_crash_v1"] for r in crypto])) if crypto else None
    null = []
    for _ in range(n_shift):
        o = int(rng.integers(MIN_SHIFT, len(sd) - MIN_SHIFT))
        sh = dict(zip(sd, np.roll(sv, o)))
        vals = []
        for r in crypto:
            rep, _ = run_asset(r["asset"], "crypto", data, sh, cache, want_tickets=False)
            if rep["d_crash_v1"] is not None:
                vals.append(rep["d_crash_v1"])
        if vals:
            null.append(float(np.mean(vals)))
    pct = float((np.array(null) < real).mean()) if null and real is not None else None
    return {"assets": reps, "n_tickets": len(tickets), "judge": judge(reps, tickets, pct),
            "shift": {"real_mean_d_crash_v1": real, "null_median": float(np.median(null)) if null else None,
                      "null_q90": float(np.quantile(null, 0.90)) if null else None},
            "open_tickets": [{"asset": t["asset"], "entry_d": str(t["entry_d"]), "entry": t["entry"], "stop": t["stop"], "pct": round(t["pct"], 4)}
                             for t in tickets if t["why"] == "open"]}


def load(path: str) -> dict:
    j = json.load(open(path))
    px = {s: {D(a): (o, h, l, c) for a, o, h, l, c in v} for s, v in j["px"].items()}
    fund = {s: {D(a): v for a, v in rows} for s, rows in j["fd"].items()}
    tradfi = {s: {D(a): v for a, v in rows} for s, rows in j["tradfi"].items()}
    stable = {D(a): s for a, s, t, y in j["fm"] if s is not None}
    taker = {D(a): t for a, s, t, y in j["fm"] if t is not None}
    d200 = {D(a): v for a, v in j["dist200"]}
    return {"px": px, "fund": fund, "tradfi": tradfi, "stable": stable, "taker": taker, "d200": d200}


def synthetic() -> dict:
    rng = np.random.default_rng(7)
    d0, n = dt.date(2019, 6, 1), 2500
    days = [d0 + dt.timedelta(days=i) for i in range(n)]
    px, fund = {}, {}
    for k, s in enumerate(("AAA", "BBB", "CCC")):
        p, rows = 50.0 * (k + 1), {}
        for i, d in enumerate(days):
            o = p
            p = max(0.5, p * np.exp(0.004 * np.sin(i / (150 + 20 * k)) + 0.035 * rng.standard_normal()))
            rows[d] = (o, max(o, p) * 1.01, min(o, p) * 0.99, p)
        px[s] = rows
        fund[s] = {d: 0.0003 for d in days}
    tradfi = {"TTT": {d: 100 * np.exp(0.0003 * i + 0.01 * np.sin(i / 200)) for i, d in enumerate(days) if d.weekday() < 5}}
    stable = {d: float(np.sin(i / 160)) for i, d in enumerate(days)}
    taker = {d: 0.5 for d in days}
    d200 = {d: float(np.sin(i / 160 + 1)) for i, d in enumerate(days)}
    return {"px": px, "fund": fund, "tradfi": tradfi, "stable": stable, "taker": taker, "d200": d200}


if __name__ == "__main__":
    selftest = "--selftest" in sys.argv
    data = synthetic() if selftest else load(sys.argv[sys.argv.index("--from-json") + 1])
    out = run(data, n_shift=4 if selftest else N_SHIFT)
    for r in out["assets"]:
        print("ASSET", r["asset"], r["class"], json.dumps({k: r[k] for k in ("window", "defend_days", "d_crash", "d_crash_v1", "d_cap", "d_luw")}),
              "| BASE", json.dumps(r["stats"]["BASE"]), "| top", json.dumps(r["stats"].get("V2", r["stats"]["V1"])), flush=True)
    print("JUDGE", json.dumps(out["judge"]), flush=True)
    print("SHIFT", json.dumps(out["shift"]), "| tickets", out["n_tickets"], "| open", len(out["open_tickets"]), flush=True)
    if selftest:
        # 否决只会清零;防守以外的日子与 X1V 现货版一致;X1V 不超过 1.0
        s = pd.Series({pd.Timestamp(d): v[3] for d, v in data["px"]["AAA"].items()}).sort_index()
        g0 = x1v(s)
        assert g0.max() <= 1.0 + 1e-12
        wk = weekly_states(sorted(data["px"]["AAA"]), {d: v[3] for d, v in data["px"]["AAA"].items()}, data["stable"], data["taker"], True)
        dd = daily_defend(calendar(sorted(data["px"]["AAA"])), wk)
        g1 = veto(g0, dd)
        idx = list(g0.index)
        assert all((g1.iloc[i] == g0.iloc[i]) or (g1.iloc[i] == 0 and dd[idx[i].date() + dt.timedelta(days=1)]) for i in range(len(idx)))
        # S-935:只有交易日的资产,周五那根跟的是上一个周日的判定,不是周五收盘之后才做出的那个
        tc = data["tradfi"]["TTT"]
        twk = {x: {"defend": k % 3 == 0, "ready": True} for k, x in enumerate(sorted(weekly_states(sorted(tc), tc, data["stable"], data["taker"], False)))}
        tdd = daily_defend(calendar(sorted(tc)), twk)
        ts = pd.Series({pd.Timestamp(d): v for d, v in tc.items()}).sort_index()
        tg = veto(pd.Series(1.0, index=ts.index), tdd)
        suns = sorted(twk)
        for f in [x for x in sorted(tc) if x.weekday() == 4][20:]:
            prev_sun = max(x for x in suns if x < f)
            assert (tg[pd.Timestamp(f)] == 0.0) == twk[prev_sun]["defend"], f
        assert 0 < int((tg == 0).sum()) < len(tg)        # 守卫要会咬人:造出来的状态有防守、也有不防守
        # 周日当天的状态来自上一个周日
        sun = next(x for x in sorted(wk) if wk[x]["ready"])
        assert dd.get(sun) == (wk[max(x for x in wk if x < sun)]["defend"] if any(x < sun for x in wk) else False)
        assert set(out["judge"]) >= {"crypto", "tradfi", "tickets", "g4", "g5"}
        print("SELFTEST OK")
    else:
        json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
        print("WROTE", OUT)
