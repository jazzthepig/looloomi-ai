"""S-936:稳定币那一维让否决「不让上涨」,靠的是时点还是只是让门更稀 —— 平移检验。研究用,不进任何账、不动钱。
口径与判据见台账 S-936(先登记后计算)。

宇宙 = S-932 的 72 个 + S-933 的 163 个 Binance USDT 永续,每个币从第一根日线到 2026-11-19。
W(只看周线)与 WL(周线 × 稳定币,S-932 原样)都从 `s933_unseen_coins` / `s932_multi_asset` 导入,不重写;
这里只做一件事:把 `stable_supply_30d` 整条循环平移,W 不变、WL 重算,看「WL 比 W 少让的上涨」还在不在。

用法(仓库根目录):
    python3 docs/research/s936_stable_rally_placebo.py --selftest
    python3 docs/research/s936_stable_rally_placebo.py --from-json s932_data.json s933_data.json
"""
from __future__ import annotations

import json
import os
import sys
from multiprocessing import Pool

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
    "layer": "③ 每个币一条腿:X1V 现货版 + 否决(只多不空,净敞口 g ∈ [0, 1])",
    "ruler": "上涨段 capture 的差:WL 对 W,实测对平移零分布(DECISIONS 11-11 / 11-15)",
    "uses": ["EXPOSURE"],
    "varies": {"⓪ 否决层": "S-931:防守日把 X1V 的 g 清零",
               "⓪ 的周线": "S-932:用该币自己的周线",
               "X1V 上限": "S-932:截在 1.0(TRADE_PATH §3c 现货版)",
               "X1V 的输入": "S-932:内核用在单币收盘上(生产 CORE_X1V 的输入是 ① NAV)",
               "⓪ 签名": "S-932:用机械的否决代理 Jazz 的签名",
               "稳定币序列": "S-936:循环平移(被检验的变量)"},
}
assert EXPOSURE["allowed"][0] <= 0.0 and EXPOSURE["allowed"][1] >= 1.0

OUT = "docs/research/s936_results.json"
N_SHIFT, SEED, MIN_SHIFT, NEED = 200, 936, 60, 0.90

_COINS: list = []          # 子进程里共用:[(name, days, close, s, g0, nav_w, rallies, cal)]
_TAKER: dict = {}


def prep(name: str, close: dict) -> tuple:
    days = sorted(d for d in close if d <= U.END)
    close = {d: close[d] for d in days}
    s = pd.Series({pd.Timestamp(d): v for d, v in close.items()}).sort_index()
    g0 = M.x1v(s)
    cal = M.calendar(days)
    nav_w = M.leg_nav(days, trade_returns(s, M.veto(g0, M.daily_defend(cal, U.weekly_flag_states(days, close)))))
    _, rallies = M.episodes(days, close, M.CRASH["crypto"], M.RALLY["crypto"])
    return name, days, close, s, g0, nav_w, rallies, cal


def capture(days, close, nav, t, p) -> float:
    pos = {d: i for i, d in enumerate(days)}
    return float(np.log(nav[pos[p]] / nav[pos[t]]) / np.log(close[p] / close[t]))


def wl_stats(coin: tuple, stable: dict, taker: dict) -> dict:
    """一个币在给定稳定币序列下:WL 对 W 的 cap_diff、WL 对 BASE 的 Δcap、WL 的防守天数。"""
    name, days, close, s, g0, nav_w, rallies, cal = coin
    dd = M.daily_defend(cal, M.weekly_states(days, close, stable, taker, True))
    nav_l = M.leg_nav(days, trade_returns(s, M.veto(g0, dd)))
    out = {"defend": int(sum(1 for d in days if dd.get(d)))}
    if rallies:
        nav_b = M.leg_nav(days, trade_returns(s, g0))
        out["cap_diff"] = float(np.mean([capture(days, close, nav_l, t, p) - capture(days, close, nav_w, t, p) for t, p in rallies]))
        out["d_cap"] = float(np.mean([capture(days, close, nav_l, t, p) - capture(days, close, nav_b, t, p) for t, p in rallies]))
    return out


def summarize(rows: list) -> dict:
    cd = [r["cap_diff"] for r in rows if "cap_diff" in r]
    dc = [r["d_cap"] for r in rows if "d_cap" in r]
    return {"R": float(np.mean(cd)) if cd else None, "n_rally_coins": len(cd),
            "h2_share": float(np.mean([x >= -0.10 for x in dc])) if dc else None,
            "defend_median": float(np.median([r["defend"] for r in rows]))}


def _init(coins, taker):
    global _COINS, _TAKER
    _COINS, _TAKER = coins, taker


def _one_shift(sh: dict) -> dict:
    return summarize([wl_stats(c, sh, _TAKER) for c in _COINS])


def shifted(stable: dict, offsets: list) -> list:
    sd = sorted(stable)
    sv = [stable[d] for d in sd]
    return [dict(zip(sd, np.roll(sv, o))) for o in offsets]


def offsets_for(stable: dict, n: int) -> list:
    rng = np.random.default_rng(SEED)
    return [int(rng.integers(MIN_SHIFT, len(stable) - MIN_SHIFT)) for _ in range(n)]


def run(closes: dict, stable: dict, taker: dict, n_shift: int = N_SHIFT, procs: int = 4) -> dict:
    coins = [prep(n, c) for n, c in sorted(closes.items())]
    real_rows = [wl_stats(c, stable, taker) for c in coins]
    real = summarize(real_rows)
    offs = offsets_for(stable, n_shift)
    with Pool(procs, initializer=_init, initargs=(coins, taker)) as pool:
        null = pool.map(_one_shift, shifted(stable, offs), chunksize=1)
    nR = np.array([x["R"] for x in null if x["R"] is not None])
    pct = float((nR < real["R"]).mean()) if len(nR) and real["R"] is not None else None
    return {"n_coins": len(coins), "real": real, "pct": pct, "keep_stable": bool(pct is not None and pct >= NEED),
            "null": {"R_median": float(np.median(nR)), "R_q90": float(np.quantile(nR, 0.90)),
                     "h2_median": float(np.median([x["h2_share"] for x in null])),
                     "defend_median_of_medians": float(np.median([x["defend_median"] for x in null]))},
            "offsets": offs, "null_rows": null,
            "per_coin": [{"asset": c[0], **r} for c, r in zip(coins, real_rows)]}


def load(p932: str, p933: str) -> tuple:
    j2, j3 = json.load(open(p932)), json.load(open(p933))
    closes = {s: {M.D(a): c for a, o, h, l, c in v} for s, v in j2["px"].items()}
    for s, rows in j3["close"].items():
        assert s not in closes, s
        closes[s] = {M.D(a): c for a, c in rows}
    stable = {M.D(a): s for a, s, t, y in j2["fm"] if s is not None}
    taker = {M.D(a): t for a, s, t, y in j2["fm"] if t is not None}
    return closes, stable, taker


if __name__ == "__main__":
    selftest = "--selftest" in sys.argv
    if selftest:
        syn = U.synthetic()
        closes, stable, taker = syn["close"], syn["stable"], syn["taker"]
    else:
        i = sys.argv.index("--from-json")
        closes, stable, taker = load(sys.argv[i + 1], sys.argv[i + 2])
    out = run(closes, stable, taker, n_shift=4 if selftest else N_SHIFT, procs=2 if selftest else 4)
    print("REAL", json.dumps(out["real"]), "| PCT", out["pct"], "| keep_stable", out["keep_stable"], "| NULL", json.dumps(out["null"]), flush=True)
    if selftest:
        # 平移 0 天 = 实测;WL 用的就是 S-933 的 WL(同一个币、同一组稳定币,防守天数一致)
        coins = [prep(n, c) for n, c in sorted(closes.items())]
        assert summarize([wl_stats(c, shifted(stable, [0])[0], taker) for c in coins]) == out["real"]
        r33 = U.run_coin("AAA", closes["AAA"], stable, taker)
        assert r33["defend_days"]["WL"] == wl_stats(coins[0], stable, taker)["defend"]
        assert len(set(offsets_for(stable, 4))) > 1 and offsets_for(stable, 4) == out["offsets"]
        print("SELFTEST OK")
    else:
        json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
        print("WROTE", OUT)
