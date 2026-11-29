"""S-937:只用价格的 ⓪ 否决(WP)—— 研究用,不进任何账、不动钱。口径与判据见台账 S-937(先登记后计算)。

WP:该资产自己的「周线坏」× 自己「线下」进防守;「周线不坏」×「线上」出。
- 周收盘与「周线坏」与 S-932 逐字相同(≤ 周日的最近一根收盘;10 周均线以下 且 低于 4 周前)。
- 线下 = 那根收盘 < 截至那根(含)的最近 200 根日线收盘均值;不足 200 根 ⇒ 未就绪、不防守。
- 逐日状态 = 上一个周日的判定;否决 = 日历日 d+1 在防守里 ⇒ g[d] 清零(S-935)。
宇宙 A:第一根日线在 2024-01-01 → 2025-03-31 的 183 个 Binance USDT 永续;臂 BASE / WL(S-932 原样)/ WP。
宇宙 B:BTC、ETH 现货 2015 → 2026-11-19(2017-08-17 前 coingecko,对齐按登记规则选定);臂 BASE / WP。
周线、否决、崩塌 / 上涨 / LUW 全部从 `s932_multi_asset` / `s933_unseen_coins` 导入,不重写。

用法(仓库根目录):
    python3 docs/research/s937_price_only_veto.py --selftest
    python3 docs/research/s937_price_only_veto.py --from-json s937_data.json
"""
from __future__ import annotations

import bisect
import datetime as dt
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)
from src.data.evaluation.house_rules import EXPOSURE  # noqa: E402
from src.data.signals.tom import trade_returns  # noqa: E402
import s932_multi_asset as M  # noqa: E402
import s933_unseen_coins as U  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md;CI 查)
HOUSE_RULES = {
    "layer": "③ 每个资产一条腿:X1V 现货版 + 否决(只多不空,净敞口 g ∈ [0, 1]);⓪ 的机械代理",
    "ruler": "跨币:几成崩塌少亏 / 上涨不让 / 回本不更慢;⓪ 的尺:2018 / 2022 / 2025-26 三段崩塌(RULEBOOK「尺」)",
    "uses": ["EXPOSURE"],
    "varies": {"⓪ 否决层": "S-931:防守日把 X1V 的 g 清零",
               "⓪ 的周线": "S-932:用该资产自己的周线",
               "X1V 上限": "S-932:截在 1.0(TRADE_PATH §3c 现货版)",
               "X1V 的输入": "S-932:内核用在单资产收盘上(生产 CORE_X1V 的输入是 ① NAV)",
               "⓪ 签名": "S-932:用机械的否决代理 Jazz 的签名",
               "流动性那一维": "S-937:稳定币换成该资产自己的 200 日线(被检验的变量)"},
}
assert EXPOSURE["allowed"][0] <= 0.0 and EXPOSURE["allowed"][1] >= 1.0

OUT = "docs/research/s937_results.json"
END = U.END
SLOW = 200
NEED = {"k1": 0.70, "k2": 0.80, "k3": 0.70, "k4_crash": -0.01, "k4_cap": -0.02, "k5": 2}
B_PEAKS = {"2018": lambda p: (p.year, p.month) == (2017, 12), "2022": lambda p: (p.year, p.month) == (2021, 11),
           "2025-26": lambda p: p.year == 2025}


def wp_states(days: list, close: dict) -> dict:
    """周日 → {defend, ready}。进 = 不在防守 且 周线坏 且 线下;出 = 在防守 且 周线不坏 且 线上;否则沿用。"""
    first, last = days[0], days[-1]
    cl = np.array([close[d] for d in days])
    csum = np.concatenate([[0.0], np.cumsum(cl)])
    sun = first + dt.timedelta(days=(6 - first.weekday()) % 7)
    out, wk, defend = {}, [], False
    while sun <= last:
        i = bisect.bisect_right(days, sun) - 1
        if i >= 0:
            wk.append(close[days[i]])
            ready = len(wk) >= 10 and i + 1 >= SLOW
            if ready:
                flag = wk[-1] < np.mean(wk[-10:]) and wk[-1] < wk[-5]
                below = cl[i] < (csum[i + 1] - csum[i + 1 - SLOW]) / SLOW
                if defend:
                    defend = not ((not flag) and (not below))
                else:
                    defend = bool(flag and below)
                out[sun] = {"defend": bool(defend), "ready": True}
            else:
                out[sun] = {"defend": False, "ready": False}
        sun += dt.timedelta(days=7)
    return out


def legs(close: dict, arms: dict) -> tuple:
    days = sorted(d for d in close if d <= END)
    close = {d: close[d] for d in days}
    s = pd.Series({pd.Timestamp(d): v for d, v in close.items()}).sort_index()
    g0 = M.x1v(s)
    assert g0.min() >= 0.0 and g0.max() <= 1.0 + 1e-12
    cal = M.calendar(days)
    navs, wks = {"BASE": M.leg_nav(days, trade_returns(s, g0))}, {}
    for k, f in arms.items():
        wks[k] = f(days, close)
        dd = M.daily_defend(cal, wks[k])
        navs[k] = M.leg_nav(days, trade_returns(s, M.veto(g0, dd)))
        wks[k + "_days"] = int(sum(1 for d in days if dd.get(d)))
    return days, close, navs, wks


def coin_a(name: str, close: dict, stable: dict, taker: dict) -> dict:
    days, close, navs, wks = legs(close, {"WP": wp_states, "WL": lambda d, c: M.weekly_states(d, c, stable, taker, True)})
    ready = [min((x for x, v in wks[k].items() if v["ready"] and x >= days[0]), default=days[-1]) for k in ("WP", "WL")]
    first_ready = max(ready)
    rp = M.asset_report(name, "crypto", days, close, {"BASE": navs["BASE"], "V1": navs["WP"]}, first_ready)
    rl = M.asset_report(name, "crypto", days, close, {"BASE": navs["BASE"], "V1": navs["WL"]}, first_ready)
    ev = [(a["V1"], b["V1"]) for a, b in zip(rp["crash"], rl["crash"]) if a["evaluable"]]
    return {"asset": name, "window": rp["window"], "first_ready": str(first_ready),
            "WP": {"d_crash": rp["d_crash"], "d_cap": rp["d_cap"], "d_luw": rp["d_luw"], "defend_days": wks["WP_days"]},
            "WL": {"d_crash": rl["d_crash"], "d_cap": rl["d_cap"], "d_luw": rl["d_luw"], "defend_days": wks["WL_days"]},
            "wp_vs_wl_crash": float(np.mean([p - l for p, l in ev])) if ev else None,
            "wp_vs_wl_cap": float(np.mean([a["V1"] - b["V1"] for a, b in zip(rp["rally"], rl["rally"])])) if rp["rally"] else None,
            "stats": {"BASE": rp["stats"]["BASE"], "WP": rp["stats"]["V1"], "WL": rl["stats"]["V1"]}}


def spot_b(name: str, close: dict) -> dict:
    days, close, navs, wks = legs(close, {"WP": wp_states})
    first_ready = min(x for x, v in wks["WP"].items() if v["ready"])
    r = M.asset_report(name, "crypto", days, close, {"BASE": navs["BASE"], "V1": navs["WP"]}, first_ready)
    eps = {}
    for tag, f in B_PEAKS.items():
        hit = [c for c in r["crash"] if f(dt.date.fromisoformat(c["peak"]))]
        eps[tag] = ({"peak": hit[0]["peak"], "trough": hit[0]["trough"], "px": hit[0]["px"], "BASE": hit[0]["BASE"], "WP": hit[0]["V1"],
                     "evaluable": hit[0]["evaluable"], "wp_better": bool(hit[0]["evaluable"] and hit[0]["V1"] > hit[0]["BASE"])} if hit else None)
    n_better = sum(1 for e in eps.values() if e and e["wp_better"])
    return {"asset": name, "window": r["window"], "first_ready": str(first_ready), "episodes": eps, "n_better": n_better,
            "d_luw": r["d_luw"], "stats": {"BASE": r["stats"]["BASE"], "WP": r["stats"]["V1"]}, "crash": r["crash"], "rally": r["rally"],
            "defend_days": wks["WP_days"], "k5": bool(n_better >= NEED["k5"] and r["d_luw"] >= 0)}


def judge(a: list, b: list) -> dict:
    out = {}
    s1, n1 = U.share([r["WP"]["d_crash"] for r in a], lambda x: x > 0)
    s2, n2 = U.share([r["WP"]["d_cap"] for r in a], lambda x: x >= -0.10)
    s3, n3 = U.share([r["WP"]["d_luw"] for r in a], lambda x: x >= 0)
    l1, _ = U.share([r["WL"]["d_crash"] for r in a], lambda x: x > 0)
    l2, _ = U.share([r["WL"]["d_cap"] for r in a], lambda x: x >= -0.10)
    l3, _ = U.share([r["WL"]["d_luw"] for r in a], lambda x: x >= 0)
    kc = [r["wp_vs_wl_crash"] for r in a if r["wp_vs_wl_crash"] is not None]
    kr = [r["wp_vs_wl_cap"] for r in a if r["wp_vs_wl_cap"] is not None]
    out["A"] = {"n": n3, "n_crash": n1, "n_rally": n2, "WP": {"k1": s1, "k2": s2, "k3": s3}, "WL_same_ruler": {"k1": l1, "k2": l2, "k3": l3},
                "wp_vs_wl_crash_mean": round(float(np.mean(kc)), 4) if kc else None,
                "wp_vs_wl_cap_mean": round(float(np.mean(kr)), 4) if kr else None,
                "defend_median": {"WP": float(np.median([r["WP"]["defend_days"] for r in a])), "WL": float(np.median([r["WL"]["defend_days"] for r in a]))}}
    out["k1"] = bool(s1 is not None and s1 >= NEED["k1"])
    out["k2"] = bool(s2 is not None and s2 >= NEED["k2"])
    out["k3"] = bool(s3 is not None and s3 >= NEED["k3"])
    out["k4"] = bool(kc and kr and np.mean(kc) >= NEED["k4_crash"] and np.mean(kr) >= NEED["k4_cap"])
    out["k5"] = {r["asset"]: r["k5"] for r in b}
    out["wp_candidate"] = out["k1"] and out["k2"] and out["k3"] and out["k4"]
    return out


def run(data: dict) -> dict:
    a = [coin_a(n, data["close"][n], data["stable"], data["taker"]) for n in sorted(data["close"])]
    b = [spot_b(n, data["spot"][n]) for n in sorted(data["spot"])]
    return {"judge": judge(a, b), "B": b, "A": a}


def load(path: str) -> dict:
    j = json.load(open(path))
    return {"close": {s: {M.D(x): c for x, c in rows} for s, rows in j["close"].items()},
            "spot": {s: {M.D(x): c for x, c in rows} for s, rows in j["spot"].items()},
            "stable": {M.D(x): s for x, s, t, y in j["fm"] if s is not None},
            "taker": {M.D(x): t for x, s, t, y in j["fm"] if t is not None}}


def synthetic() -> dict:
    syn = U.synthetic()
    rng = np.random.default_rng(937)
    d0 = dt.date(2015, 7, 1)
    spot, p = {}, 300.0
    for i in range(4000):
        p = max(1.0, p * np.exp(0.002 + 0.03 * np.sin(i / 300) * 0.1 + 0.035 * rng.standard_normal()))
        spot[d0 + dt.timedelta(days=i)] = p
    return {"close": syn["close"], "spot": {"BTC": spot}, "stable": syn["stable"], "taker": syn["taker"]}


if __name__ == "__main__":
    selftest = "--selftest" in sys.argv
    data = synthetic() if selftest else load(sys.argv[sys.argv.index("--from-json") + 1])
    out = run(data)
    for r in out["B"]:
        print("SPOT", r["asset"], json.dumps({k: r[k] for k in ("first_ready", "episodes", "n_better", "d_luw", "stats", "defend_days", "k5")}), flush=True)
    print("JUDGE", json.dumps(out["judge"]), flush=True)
    if selftest:
        c = data["close"]["AAA"]
        days = sorted(c)
        w = wp_states(days, c)
        f = U.weekly_flag_states(days, c)
        # WP 只会在「周线坏」的周日进防守;就绪要 200 根日线;有防守也有不防守(守卫会咬人)
        prev = False
        for x in sorted(w):
            if w[x]["defend"] and not prev:
                assert f[x]["defend"], x
            prev = w[x]["defend"]
        assert not any(w[x]["ready"] for x in w if bisect.bisect_right(days, x) < SLOW)
        assert 0 < sum(v["defend"] for v in w.values()) < len(w)
        # 防守期间「周线不坏 且 线上」那一周一定出来
        cl = np.array([c[d] for d in days])
        for x in sorted(w)[1:]:
            i = bisect.bisect_right(days, x) - 1
            if w[x]["ready"] and i + 1 >= SLOW and not f[x]["defend"] and cl[i] >= cl[i + 1 - SLOW:i + 1].mean():
                assert not w[x]["defend"], x
        print("SELFTEST OK")
    else:
        json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
        print("WROTE", OUT)
