"""S-933:S-932 的读法在没看过的币上验 —— 研究用,不进任何账、不动钱。口径与判据见台账 S-933(先登记后计算)。

宇宙:`perp_bv_daily` 里第一根日线在 2021-01-02 → 2023-12-31 之间的全部 Binance USDT 永续(S-932 一个都没碰过),
每个币从第一根日线到 2026-11-19。三条臂(每个币):
- BASE = X1V 现货版(同 S-932:生产 `tom.trade_path(close, 'rally', 0, 'l20', vol=True)`,截在 1.0)。
- W    = BASE + 只看周线的否决:该币自己的周线坏 ⇒ 防守;周线不坏 ⇒ 退出(不看稳定币、不看主动买盘)。
- WL   = BASE + S-932 原样的 ⓪ 否决(周线坏 × 稳定币抽;退出 = 周线不坏 且(稳定币 > 0 或 主动买盘 ≥ 0.5))。
不加票。周线、日历日 d+1 的否决、崩塌 / 上涨 / LUW 的算式全部从 `s932_multi_asset` 导入(S-935 修正后的版本),不重写。

用法(仓库根目录):
    python3 docs/research/s933_unseen_coins.py --selftest
    python3 docs/research/s933_unseen_coins.py --from-json s933_data.json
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

#: 研究前三问(docs/RULEBOOK.md;CI 查)
HOUSE_RULES = {
    "layer": "③ 每个币一条腿:X1V 现货版 + 否决(只多不空,净敞口 g ∈ [0, 1])",
    "ruler": "跨币:几成币崩塌亏得少 / 上涨不让 / 回本不更慢;稳定币一维的增量 = WL 对 W(DECISIONS 11-11 / 11-15)",
    "uses": ["EXPOSURE"],
    "varies": {"⓪ 否决层": "S-931:防守日把 X1V 的 g 清零、不做反弹单",
               "⓪ 的周线": "S-932:用该币自己的周线",
               "X1V 上限": "S-932:截在 1.0(TRADE_PATH §3c 现货版)",
               "X1V 的输入": "S-932:内核用在单币收盘上(生产 CORE_X1V 的输入是 ① NAV)",
               "⓪ 签名": "S-932:用机械的否决代理 Jazz 的签名",
               "W 臂只看周线": "S-933:去掉稳定币与主动买盘两维,检验它们有没有增量",
               "稳定币维度(WL 臂)": "S-932:全球稳定币当流动性温度计"},
}
assert EXPOSURE["allowed"][0] <= 0.0 and EXPOSURE["allowed"][1] >= 1.0      # g ∈ [0, 1] 落在现行允许区间里

OUT = "docs/research/s933_results.json"
END = dt.date(2026, 11, 19)
NEED = {"h1": 0.70, "h2": 0.80, "h3": 0.70, "h4": 0.60}


def weekly_flag_states(days: list, close: dict) -> dict:
    """W 臂:周日 → {defend = 周线坏, ready}。「周线坏」的算式与 `s932_multi_asset.weekly_states` 逐字相同(selftest 钉住)。"""
    first, last = days[0], days[-1]
    sun = first + dt.timedelta(days=(6 - first.weekday()) % 7)
    out, wk = {}, []
    while sun <= last:
        i = bisect.bisect_right(days, sun) - 1
        if i >= 0:
            wk.append(close[days[i]])
            if len(wk) >= 10:
                flag = wk[-1] < np.mean(wk[-10:]) and wk[-1] < wk[-5]
                out[sun] = {"defend": bool(flag), "ready": True}
            else:
                out[sun] = {"defend": False, "ready": False}
        sun += dt.timedelta(days=7)
    return out


def run_coin(name: str, close: dict, stable: dict, taker: dict) -> dict:
    days = sorted(d for d in close if d <= END)
    close = {d: close[d] for d in days}
    s = pd.Series({pd.Timestamp(d): v for d, v in close.items()}).sort_index()
    g0 = M.x1v(s)
    assert g0.min() >= 0.0 and g0.max() <= 1.0 + 1e-12
    r0 = trade_returns(s, g0)
    cal = M.calendar(days)
    wk_w = weekly_flag_states(days, close)
    wk_l = M.weekly_states(days, close, stable, taker, True)
    dd_w, dd_l = M.daily_defend(cal, wk_w), M.daily_defend(cal, wk_l)
    nav_b = M.leg_nav(days, r0)
    nav_w = M.leg_nav(days, trade_returns(s, M.veto(g0, dd_w)))
    nav_l = M.leg_nav(days, trade_returns(s, M.veto(g0, dd_l)))
    # 可评崩塌:峰不早于该币周线第一次能判的周日(两条臂同一个起点,WL 对 W 才可比)
    first_ready = min((x for x, v in wk_w.items() if v["ready"] and x >= days[0]), default=days[-1])
    rw = M.asset_report(name, "crypto", days, close, {"BASE": nav_b, "V1": nav_w}, first_ready)
    rl = M.asset_report(name, "crypto", days, close, {"BASE": nav_b, "V1": nav_l}, first_ready)
    ev = [(cw, cl) for cw, cl in zip(rw["crash"], rl["crash"]) if cw["evaluable"]]
    assert all(cw["peak"] == cl["peak"] and cw["BASE"] == cl["BASE"] for cw, cl in zip(rw["crash"], rl["crash"]))
    return {"asset": name, "window": rw["window"], "n_days": rw["n_days"],
            "stats": {"BASE": rw["stats"]["BASE"], "W": rw["stats"]["V1"], "WL": rl["stats"]["V1"]},
            "crash": [{**{k: cw[k] for k in ("peak", "trough", "px", "evaluable", "BASE")}, "W": cw["V1"], "WL": cl["V1"]}
                      for cw, cl in zip(rw["crash"], rl["crash"])],
            "rally": [{**{k: a[k] for k in ("trough", "peak", "BASE")}, "W": a["V1"], "WL": b["V1"]} for a, b in zip(rw["rally"], rl["rally"])],
            "W": {"d_crash": rw["d_crash"], "d_cap": rw["d_cap"], "d_luw": rw["d_luw"]},
            "WL": {"d_crash": rl["d_crash"], "d_cap": rl["d_cap"], "d_luw": rl["d_luw"]},
            "wl_vs_w": float(np.mean([cl["V1"] - cw["V1"] for cw, cl in ev])) if ev else None,
            "defend_days": {"W": int(sum(1 for d in days if dd_w.get(d))), "WL": int(sum(1 for d in days if dd_l.get(d)))}}


def share(xs: list, ok) -> tuple:
    xs = [x for x in xs if x is not None]
    return (round(sum(1 for x in xs if ok(x)) / len(xs), 3) if xs else None), len(xs)


def judge(reps: list) -> dict:
    out = {}
    for arm in ("W", "WL"):
        s1, n1 = share([r[arm]["d_crash"] for r in reps], lambda x: x > 0)
        s2, n2 = share([r[arm]["d_cap"] for r in reps], lambda x: x >= -0.10)
        s3, n3 = share([r[arm]["d_luw"] for r in reps], lambda x: x >= 0)
        out[arm] = {"h1_share": s1, "n_crash": n1, "h2_share": s2, "n_rally": n2, "h3_share": s3, "n": n3,
                    "median_d_crash": round(float(np.median([r[arm]["d_crash"] for r in reps if r[arm]["d_crash"] is not None])), 4),
                    "median_d_luw": float(np.median([r[arm]["d_luw"] for r in reps])),
                    "median_total_base": round(float(np.median([r["stats"]["BASE"]["total"] for r in reps])), 3),
                    "median_total_arm": round(float(np.median([r["stats"][arm]["total"] for r in reps])), 3)}
    w = out["W"]
    out["h1"] = bool(w["h1_share"] is not None and w["h1_share"] >= NEED["h1"])
    out["h2"] = bool(w["h2_share"] is not None and w["h2_share"] >= NEED["h2"])
    out["h3"] = bool(w["h3_share"] >= NEED["h3"])
    s4, n4 = share([r["wl_vs_w"] for r in reps], lambda x: x > 0)
    out["h4_share"], out["h4_n"] = s4, n4
    out["median_wl_vs_w"] = round(float(np.median([r["wl_vs_w"] for r in reps if r["wl_vs_w"] is not None])), 4)
    out["h4"] = bool(s4 is not None and s4 >= NEED["h4"])
    out["w_candidate"] = out["h1"] and out["h2"] and out["h3"]
    return out


def run(data: dict) -> dict:
    reps = [run_coin(n, data["close"][n], data["stable"], data["taker"]) for n in sorted(data["close"])]
    return {"n_coins": len(reps), "judge": judge(reps), "assets": reps}


def load(path: str) -> dict:
    j = json.load(open(path))
    close = {s: {M.D(a): c for a, c in rows} for s, rows in j["close"].items()}
    stable = {M.D(a): s for a, s, t, y in j["fm"] if s is not None}
    taker = {M.D(a): t for a, s, t, y in j["fm"] if t is not None}
    return {"close": close, "stable": stable, "taker": taker}


def synthetic() -> dict:
    rng = np.random.default_rng(933)
    d0, n = dt.date(2021, 3, 1), 2000
    days = [d0 + dt.timedelta(days=i) for i in range(n)]
    close = {}
    for k, s in enumerate(("AAA", "BBB", "CCC", "DDD")):
        p, rows = 10.0 * (k + 1), {}
        for i, d in enumerate(days[60 * k:]):
            p = max(0.01, p * np.exp(0.005 * np.sin(i / (120 + 25 * k)) + 0.04 * rng.standard_normal()))
            rows[d] = p
        close[s] = rows
    stable = {d: float(np.sin(i / 140)) for i, d in enumerate(days)}
    taker = {d: 0.5 + 0.02 * np.cos(i / 90) for i, d in enumerate(days)}
    return {"close": close, "stable": stable, "taker": taker}


if __name__ == "__main__":
    selftest = "--selftest" in sys.argv
    data = synthetic() if selftest else load(sys.argv[sys.argv.index("--from-json") + 1])
    out = run(data)
    for r in out["assets"]:
        print("COIN", r["asset"], r["window"][0], json.dumps({"W": r["W"], "WL": r["WL"], "wl_vs_w": r["wl_vs_w"], "defend": r["defend_days"]}), flush=True)
    print("JUDGE", json.dumps(out["judge"]), flush=True)
    if selftest:
        # W 的「周线坏」与 S-932 的算式是同一个:稳定币恒抽、没有主动买盘时,S-932 一进防守就不再出来,
        # 所以 W 每个防守的周日,S-932 也在防守;S-932 第一次进防守的周日 = W 第一次周线坏的周日。
        c = data["close"]["AAA"]
        days = sorted(c)
        w = weekly_flag_states(days, c)
        drain = {d: -1.0 for d in M.calendar(days)}
        l = M.weekly_states(days, c, drain, {}, False)
        assert all(l[x]["defend"] for x in w if w[x]["defend"])
        first_w = min(x for x in w if w[x]["defend"])
        assert first_w == min(x for x in l if l[x]["defend"])
        assert 0 < sum(v["defend"] for v in w.values()) < len(w)             # 守卫要会咬人:有防守也有不防守
        assert set(out["judge"]) >= {"W", "WL", "h1", "h2", "h3", "h4", "w_candidate"}
        print("SELFTEST OK")
    else:
        json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
        print("WROTE", OUT)
