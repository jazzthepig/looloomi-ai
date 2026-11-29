"""S-939:X1V 的两个漏洞各配一条修法 —— 研究用,不进任何账、不动钱。口径与判据见台账 S-939(先登记后计算)。

- H(半仓先行):生产新开的多头笔先拿一半;收盘 ≥ 进场收盘 × `tom.STEP`(1.10)才补满。治顶部假突破(S-938)。
- R(趋势里回去):多头笔破 20 日低出场时仍在 200 日线上 ⇒「趋势未坏」;之后生产空仓期间收盘 > 前 10 日最高且在 200 日线上
  ⇒ 半仓(`tom.RALLY_SIZE`)回去;破前 20 日低或跌回 200 日线下即出(仍在线上就重新记「未坏」);生产自己转多 / 转反弹时让给生产。
  治空仓错过上涨(S-938 的对照段)。
- HR = 两者合用;HALF = X1V 的敞口整条 × 0.5(对照,看 H 是不是只是降仓)。
改法写成**叠在生产路径上**的一层:先用生产 `trade_path(..., vol=False)` 得到每天的状态(0 / 0.5 / ≥ 1),改完再乘生产的
`vol_scale`(与生产 `trade_path(..., vol=True)` 同一个乘法);改法全关时与生产逐日相同(selftest 钉住)。

宇宙(全部截到 2023-12-31,不碰生产窗口):U1 = ① 历史锚 cap_pit24(2019-01-01 起);U2 = S-932 的 72 个永续 + BTC / ETH 现货。

用法(仓库根目录):
    python3 docs/research/s939_x1v_entries.py --selftest
    python3 docs/research/s939_x1v_entries.py --from-json s938_data.json s932_data.json s937_data.json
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
sys.path.insert(0, HERE)
from src.data.evaluation.house_rules import EXPOSURE  # noqa: E402
from src.data.signals.tom import CAP, MA_N, RALLY_SIZE, STEP, WARM, trade_path, trade_returns, vol_scale  # noqa: E402
from src.data.universe.forward_books import TOM_ARMS  # noqa: E402
import s932_multi_asset as M  # noqa: E402

#: 研究前三问(docs/RULEBOOK.md;CI 查)
HOUSE_RULES = {
    "layer": "③ 敞口层:生产 ① X1V(CORE_X1V)的两条改法,只多不空",
    "ruler": "账户口径:回本时间 + 总收益,按「状态 × 3 个月」分块对生产 X1V(DECISIONS 11-11 / 11-15)",
    "uses": ["EXPOSURE"],
    "varies": {"H 半仓先行": "S-939:新开多头笔先拿一半,收盘 ≥ 进场 × STEP(1.10)才补满(教义「只在盈利上加仓、错时少伤」)",
               "R 趋势里回去": "S-939:200 日线上破 20 日低出场后,收盘 > 前 10 日最高且在线上 ⇒ 半仓回去,破 20 日低或跌破线即出",
               "X1V 上限(U2)": "S-932:单资产现货版截在 1.0(TRADE_PATH §3c)",
               "X1V 的输入(U2)": "S-932:内核用在单资产收盘上(生产 CORE_X1V 的输入是 ① NAV)"},
}
KEY, BEAR, SIZE, EXIT, VOL = TOM_ARMS["CORE_X1V"]
assert (BEAR, SIZE, EXIT, VOL) == ("rally", 0.0, "l20", True)
assert EXPOSURE["allowed"][0] <= 0.0 and EXPOSURE["allowed"][1] >= CAP

OUT = "docs/research/s939_results.json"
END = pd.Timestamp("2023-12-31")
U1_FROM = pd.Timestamp("2019-01-01")
BLOCK, MIN_BARS = 91, 400
ARMS = ("X1V", "H", "R", "HR", "HALF")


def overlay(c: pd.Series, g_raw: pd.Series, half_first: bool, reentry: bool) -> pd.Series:
    """在生产的状态路径(vol=False)上叠改法;返回改过的「缩放前」敞口。两个都关 ⇒ 原样返回。"""
    x_, g = c.to_numpy(dtype=float), g_raw.reindex(c.index).to_numpy(dtype=float)
    out = g.copy()
    half, entry_px, armed, rpos = False, None, False, False
    for t in range(WARM, len(x_)):
        x = x_[t]
        ma = x_[t - MA_N + 1:t + 1].mean()
        prod, prev = g[t], g[t - 1]
        if reentry:
            if prev >= 1 and prod == 0 and x > ma:          # 生产的多头笔在 200 日线上被 20 日低打出
                armed = True
            if prod != 0:                                   # 生产自己转多 / 转反弹 ⇒ 让给生产
                armed, rpos = False, False
            else:
                if rpos:
                    if x < x_[t - 20:t].min() or x < ma:
                        rpos, armed = False, bool(x > ma)
                elif armed:
                    if x < ma:
                        armed = False
                    elif x > x_[t - 10:t].max():
                        rpos = True
                if rpos:
                    out[t] = RALLY_SIZE
        if half_first:
            if g[t] >= 1 and not g[t - 1] >= 1:             # 生产新开一笔多头(预热期的满仓不算新开)
                half, entry_px = True, x
            if g[t] >= 1:
                if half and x >= entry_px * STEP:
                    half = False
                if half:
                    out[t] = g[t] * 0.5
            else:
                half = False
    return pd.Series(out, index=c.index)


def paths(c: pd.Series, clip1: bool) -> dict:
    g_raw = trade_path(c, BEAR, SIZE, EXIT, False)
    vs = vol_scale(c).reindex(c.index).to_numpy()
    n = len(c)

    def scale(o: pd.Series) -> pd.Series:
        s = o.where(np.arange(n) < WARM, o * vs)
        return s.clip(upper=1.0) if clip1 else s

    out = {"X1V": scale(overlay(c, g_raw, False, False)), "H": scale(overlay(c, g_raw, True, False)),
           "R": scale(overlay(c, g_raw, False, True)), "HR": scale(overlay(c, g_raw, True, True))}
    out["HALF"] = out["X1V"] * 0.5
    return out


def blocks(idx: pd.DatetimeIndex, c: pd.Series, rets: dict) -> list:
    """每 91 个日历天一块(从判的窗口第一天起;最后不足一块的丢掉);块的状态 = 块首日(≤ 那天的最近一根)收盘对 200 日均线。"""
    ma = c.rolling(MA_N).mean()
    start, end = idx[0], idx[-1]
    out, b = [], start
    while b + pd.Timedelta(days=BLOCK) <= end:
        e = b + pd.Timedelta(days=BLOCK)
        k = c.index[c.index <= b][-1]
        st = "up" if c.loc[k] > ma.loc[k] else "down"
        seg = {a: float((1 + r[(r.index > b) & (r.index <= e)]).prod() - 1) for a, r in rets.items()}
        out.append({"from": str(b.date()), "state": st, **{a: round(v, 5) for a, v in seg.items()},
                    **{f"ex_{a}": round((1 + seg[a]) / (1 + seg["X1V"]) - 1, 5) for a in seg if a != "X1V"}})
        b = e
    return out


def run_asset(name: str, c: pd.Series, fund: pd.Series | None, clip1: bool) -> dict | None:
    c = c[c.index <= END].dropna()
    if len(c) < MIN_BARS:
        return None
    g = paths(c, clip1)
    start = c.index[WARM]
    rets = {}
    for a, ga in g.items():
        r = trade_returns(c, ga, fund) if fund is not None else trade_returns(c, ga)
        rets[a] = r[r.index > start]
    days = [start.date()] + [d.date() for d in rets["X1V"].index]
    navs = {a: np.concatenate([[1.0], np.cumprod(1 + r.to_numpy())]) for a, r in rets.items()}
    st = {a: {"total": round(float(nv[-1] - 1), 4), "ln": round(float(np.log(nv[-1])), 4), "luw": int(M.luw(days, nv))} for a, nv in navs.items()}
    hold = float(c.iloc[-1] / c.loc[start] - 1)
    bl = blocks(pd.DatetimeIndex([start] + list(rets["X1V"].index)), c, rets)
    exp = {a: round(float(ga[ga.index > start].mean()), 3) for a, ga in g.items()}
    return {"asset": name, "window": [str(start.date()), str(c.index[-1].date())], "stats": st, "hold": round(hold, 4),
            "mean_exposure": exp, "blocks": bl}


def judge(u1: dict, u2: list) -> dict:
    out = {}
    s = u1["stats"]
    for a in ("H", "R", "HR"):
        up = [b[f"ex_{a}"] for b in u1["blocks"] if b["state"] == "up"]
        dn = [b[f"ex_{a}"] for b in u1["blocks"] if b["state"] == "down"]
        dl = [r["stats"]["X1V"]["luw"] - r["stats"][a]["luw"] for r in u2]
        dln = [r["stats"][a]["ln"] - r["stats"]["X1V"]["ln"] for r in u2]
        j = {"m1": bool(s[a]["luw"] < s["X1V"]["luw"]),
             "m2": bool(s[a]["ln"] >= s["X1V"]["ln"] - 0.05),
             "up_mean": round(float(np.mean(up)), 5) if up else None, "n_up": len(up),
             "down_mean": round(float(np.mean(dn)), 5) if dn else None, "n_down": len(dn),
             "u2_share_dluw_ge0": round(float(np.mean([x >= 0 for x in dl])), 3),
             "u2_share_dln_ge0": round(float(np.mean([x >= 0 for x in dln])), 3),
             "u2_median_dluw": float(np.median(dl)), "u2_median_dln": round(float(np.median(dln)), 4),
             "m5": bool(s[a]["ln"] > s["HALF"]["ln"])}
        j["m3"] = bool(up and dn and j["up_mean"] >= 0 and j["down_mean"] >= -0.005)
        j["m4"] = bool(j["u2_share_dluw_ge0"] >= 0.60 and j["u2_share_dln_ge0"] >= 0.50)
        j["pass"] = all(j[k] for k in ("m1", "m2", "m3", "m4", "m5"))
        out[a] = j
    passed = [a for a in ("H", "R", "HR") if out[a]["pass"]]
    out["candidate"] = min(passed, key=lambda a: s[a]["luw"]) if passed else None
    return out


def series(rows: list, fmt: str = "%y%m%d") -> pd.Series:
    return pd.Series({pd.Timestamp(dt.datetime.strptime(a, fmt)): float(v) for a, v in rows}).sort_index()


def run(p938: str, p932: str, p937: str) -> dict:
    j8, j2, j7 = json.load(open(p938)), json.load(open(p932)), json.load(open(p937))
    pit = series(j8["pit24"])
    pit = pit[pit.index >= U1_FROM]
    fund = series(j8["fund"]) * 365
    u1 = run_asset("CORE_cap_pit24", pit, fund, clip1=False)
    u2 = []
    for s_, rows in sorted(j2["px"].items()):
        r = run_asset(s_, pd.Series({pd.Timestamp(dt.datetime.strptime(a, "%y%m%d")): c for a, o, h, l, c in rows}).sort_index(), None, True)
        if r:
            u2.append(r)
    for s_, rows in sorted(j7["spot"].items()):
        r = run_asset(f"{s_}_spot", series(rows), None, True)
        if r:
            u2.append(r)
    return {"judge": judge(u1, u2), "U1": u1, "n_U2": len(u2), "U2": u2}


def selftest() -> None:
    rng = np.random.default_rng(939)
    idx = pd.date_range("2019-01-01", periods=1500, freq="D")
    c = pd.Series(100 * np.exp(np.cumsum(0.0008 + 0.03 * rng.standard_normal(1500))), index=idx)
    g = paths(c, clip1=False)
    # 改法全关 ⇒ 与生产 trade_path(vol=True) 逐日相同
    assert np.allclose(g["X1V"].to_numpy(), trade_path(c, BEAR, SIZE, EXIT, VOL).to_numpy())
    g_raw = trade_path(c, BEAR, SIZE, EXIT, False)
    h, r = overlay(c, g_raw, True, False), overlay(c, g_raw, False, True)
    # H 只会在生产多头的日子里减半,别处不动;R 只会在生产空仓的日子里改成 0.5,别处不动
    gr = g_raw.to_numpy()
    assert all((h.iloc[t] == gr[t]) or (gr[t] >= 1 and abs(h.iloc[t] - gr[t] * 0.5) < 1e-12) for t in range(len(gr)))
    assert all((r.iloc[t] == gr[t]) or (gr[t] == 0 and r.iloc[t] == RALLY_SIZE) for t in range(len(gr)))
    assert (h != g_raw).any() and (r != g_raw).any()            # 守卫要会咬人:两条改法在这段数据上都确实动过
    out = run_asset("SYN", c, None, False)
    assert out and set(out["stats"]) == set(ARMS) and out["blocks"]
    print("SELFTEST OK", json.dumps({a: out["stats"][a] for a in ARMS}))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
        sys.exit(0)
    i = sys.argv.index("--from-json")
    out = run(sys.argv[i + 1], sys.argv[i + 2], sys.argv[i + 3])
    print("U1", json.dumps({k: out["U1"][k] for k in ("window", "stats", "hold", "mean_exposure")}), flush=True)
    print("JUDGE", json.dumps(out["judge"]), "| n_U2", out["n_U2"], flush=True)
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print("WROTE", OUT)
