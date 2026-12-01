"""S-957 / T-461:X1V(Tom)的 200 日线换角色 —— 整体升级里 lane-a 这一件
(Jazz 12-01「重新测,你和 abc 都一起跑,整体大升级」;「200 日线是红旗线,不是机会线 …… 最长就看 60 日」)。

回放,研究用,不进任何账、不动钱。口径与门见台账「S-956 — 整体升级」与「S-957 补正」(先登记后计算)。

**生产 P** = ① 的净值(`multiplier_daily` / `core_u_replay`)过 Tom 的交易层核:
`tom.trade_path(close, "rally", 0.0, "l20", vol=True)`(= `forward_books.TOM_ARMS["CORE_X1V"]`),
收益由 `tom.trade_returns` 记(永续,扣 BTC 资金费,|Δ敞口| × 10bp)。**HOLD = 持有 ①**(同一段净值,不择时)。

**升级版 U**(登记的唯一一版)= 同一个核,只改两处:
  ① 进场的「收盘 > 200 日线」→「60 日收益 > 0」(x / x[t−60] − 1 > 0);
  ② 200 日线(红旗)线下时敞口上限 0.5(只减不加)。
出场(破 20 日低即平)、加仓(55 日新高 / 每 +10% / 上限 1.3)、波动率缩放(730 天中位数 = risk_scale)原样不动。

**尺**:`cycle_report.report` / `cycle_report.gate`(同 S-956 预注册同式),回本时间只经它
(内部是 `house_rules.underwater` + `luw_le`)。不自己写尺。

用法(仓库根目录):
    python3 docs/research/s957_x1v_cycle.py --selftest
    python3 docs/research/s957_x1v_cycle.py --from-json /Volumes/CometCloudAI/cometcloud-local/research/s956_data/s957_data.json
"""
from __future__ import annotations

import hashlib
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from src.data.evaluation import cycle_report as CR  # noqa: E402
from src.data.evaluation.house_rules import CYCLE, EXPOSURE  # noqa: E402
from src.data.signals.tom import (  # noqa: E402
    CAP, MA_N, RALLY_SIZE, RALLY_TP, SHORT_TP, STEP, UNIT, WARM, trade_path, trade_returns, vol_scale,
)

HOUSE_RULES = {
    "layer": "pod:X1V(Tom 交易层)的一个新版本 —— 加密腿,真钱 T25 / flex_x1v 用它;③ 层的一个新版本,不另开账",
    "ruler": "cycle_report 成绩单(全窗口 / 2023-01-01 起当下周期 / S-951 事件段;对生产版与对持有 ① 的 ln 超额、"
             "回本时间、当下周期配对块自助)+ 门 cycle_report.gate",
    "uses": ["CYCLE", "EXPOSURE"],
    "rulings": {
        "① 只做多现货": "没碰到:这条腿加在 ① 的净值上,核里没有开空(bear 只用 rally/flat,short_size = 0);"
                        "敞口 0 – 1.3,不加杠杆",
        "条件 = 盯不是单": "碰到一半:回放里条件成立 = 记进出场(与生产同尺);但这一版过门才进名册前向纸面,"
                          "真钱改规则要 Jazz 签",
        "空单是票、要 ⓪ 签名": "没碰到:全程不做空",
        "不提前止盈": "没碰到:出场只有破 20 日低(生产同);rally 腿的 +15% 止盈是生产核里本来就有的",
    },
    "varies": {
        "进场挡": "S-957:生产「收盘 > 200 日线」→「60 日收益 > 0」(Jazz 12-01:200 日线是红旗线,机会回看 ≤ 60 天)",
        "200 日线的角色": "S-957:生产是进场的门 → 升级版只做红旗(线下敞口上限 0.5,只减不加)",
        "出场 / 加仓 / 波动率缩放": "S-957:同生产,一个字没改(破 20 日低即平;55 日新高、每 +10%、上限 1.3;"
                                   "730 天中位数 = risk_scale)",
        "窗口": "S-957:① 有数据起到最新(multiplier_daily / core_u_replay);P 与 U 同一段、同一输入",
    },
    "lookbacks": {
        "ma200_red_flag": (200, "reduce"),      # U:200 日线下的敞口上限 0.5(只减不加)
        "ma200_entry_gate": (200, "veto"),      # P(生产基线):200 日线挡在多头进场前 —— 线下不开新仓 = 挡,不是机会线
        "mom60_entry": (60, "enter"),            # U:60 日收益 > 0 替代 200 日线当进场挡
        "h20_entry": (20, "enter"),              # 破 20 日高(生产同)
        "h55_add": (55, "add"),                  # 55 日新高加仓(生产同)
        "l20_exit": (20, "exit"),                # 破 20 日低出场(生产同)
        "l10_rally_stop": (10, "exit"),          # rally 腿止损(生产同)
        "vol20": (20, "risk_scale"),             # 20 日实现波动(生产同)
        "vol730_median": (730, "risk_scale"),    # 730 天中位数 = risk_scale(生产同)
        "warm200": (200, "data_gate"),           # 前 200 根敞口 = 1.0(生产核自带)
    },
}
assert CYCLE["lookback_max_d"] == 60

OUT = "docs/research/s957_results.json"
BEAR = "rally"            # 生产 forward_books.TOM_ARMS["CORE_X1V"] 的熊市档
BEAR_TEXT = "flat"        # 台账「S-957 补正」写的那一档(对账用,只报不判)
EXIT_MODE, VOL, SHORT_SIZE = "l20", True, 0.0
RED_FLAG_CAP = 0.5        # S-957:200 日线(红旗)线下敞口上限
MOM_N = 60                # S-957:进场的 60 日收益


# ── 核 ────────────────────────────────────────────────────────────────────────────────────────
def kernel(close: pd.Series, bear: str, exit_mode: str = "l20", vol: bool = True, short_size: float = 0.0,
           entry: str = "ma200", redflag_cap=None):
    """Tom 交易层核的逐行复制(生产 `tom.trade_path` 的同式):两处可切换 ——
    `entry` = 进场的挡("ma200" = 生产 / "mom60" = S-957 的 60 日收益);`redflag_cap` = 200 日线下的敞口上限
    (None = 生产)。另回一份逐日诊断(mode / k / ma / m60 / h20 / l20 / l10)。
    `entry="ma200"` 且 `redflag_cap=None` 时与生产 `tom.trade_path` 逐点相同(脚本里断言)。"""
    s = close.dropna().astype(float)
    c, n = s.to_numpy(), len(s)
    g = np.ones(n)
    mode, k, last_add, entry_px = "long", 0, None, None
    rows = []
    for t in range(WARM, n):
        x = c[t]
        ma = c[t - MA_N + 1:t + 1].mean()
        h20, l20, h55, l10 = c[t - 20:t].max(), c[t - 20:t].min(), c[t - 55:t].max(), c[t - 10:t].min()
        m60 = (x / c[t - MOM_N] - 1.0) if t >= MOM_N else float("nan")
        gate = bool(x > ma) if entry == "ma200" else bool(m60 > 0)
        long_entry = bool(gate and x > h20)
        if mode == "long":
            if exit_mode == "l20" and x < l20:                    # S-601 X1:多头破前 20 日低即全平
                mode, k, last_add = "flat", 0, None
                g[t] = 0.0
                rows.append({"d": s.index[t], "mode": "flat", "k": 0, "x": x, "ma": ma, "m60": m60,
                             "h20": h20, "l20": l20, "l10": l10, "g": 0.0})
                continue
            if k > 0 and x < l20:
                k, last_add = 0, None
            elif k == 0 and x > h55 and 1 + UNIT <= CAP + 1e-9:
                k, last_add = 1, x
            elif k > 0 and x >= last_add * STEP and 1 + UNIT * (k + 1) <= CAP + 1e-9:
                k, last_add = k + 1, x
            if x < ma and x < l20:
                k, last_add = 0, None
                mode, entry_px = ("short", x) if bear == "short" else ("flat", None)
        elif mode == "flat":
            if long_entry:
                mode, k = "long", 0
            elif bear == "rally" and x > h20:
                mode, entry_px = "rally", x
            elif bear == "short" and x < ma and x < l20:
                mode, entry_px = "short", x
        elif mode == "rally":
            if long_entry:
                mode, k = "long", 0
            elif x >= entry_px * RALLY_TP or x < l10:
                mode = "flat"
        elif mode == "short":
            if long_entry:
                mode, k = "long", 0
            elif x <= entry_px * SHORT_TP or x > h20:
                mode = "flat"
        g[t] = {"long": 1 + UNIT * k, "flat": 0.0, "rally": RALLY_SIZE, "short": short_size}[mode]
        if redflag_cap is not None and x < ma:                      # S-957:红旗线下敞口上限(只减不加)
            g[t] = min(g[t], redflag_cap)
        rows.append({"d": s.index[t], "mode": mode, "k": k, "x": x, "ma": ma, "m60": m60,
                     "h20": h20, "l20": l20, "l10": l10, "g": g[t]})
    out = pd.Series(g, index=s.index)
    if vol:                                                       # S-601 V:只在波动高于常态时降仓
        vs = vol_scale(s)
        out = out.where(np.arange(n) < WARM, out * vs)
    return out, pd.DataFrame(rows)


# ── 读数 ───────────────────────────────────────────────────────────────────────────────────────
def load(path: str) -> tuple[pd.Series, pd.Series, dict]:
    data = json.load(open(path, encoding="utf-8"))
    nav = pd.Series({pd.Timestamp(r["d"]): float(r["nav"]) for r in data["core_nav"]}).sort_index()
    fdf = pd.DataFrame(data["btc_funding"])
    fdf["d"] = pd.to_datetime(fdf["funding_time"].str[:10])
    fund = fdf.groupby("d")["funding_rate"].sum().astype(float) * 365      # 与生产 tom_inputs 同口径
    return nav, fund, data


def fwd30(nav: pd.Series, d: pd.Timestamp) -> dict:
    """之后 30 天 ① 的走势(描述已经发生的事,不是预测)。"""
    i = nav.index.get_loc(d)
    j = min(i + 30, len(nav) - 1)
    if j <= i:
        return {"fwd30_ret": None, "fwd30_days": 0}
    return {"fwd30_ret": float(nav.iloc[j] / nav.iloc[i] - 1.0), "fwd30_days": int(j - i),
            "fwd30_to": nav.index[j].date().isoformat()}


def spells(diff: pd.Series, min_days: int = 1) -> list[dict]:
    """Δg ≠ 0 的连续段(进出场差异的「一次」)。"""
    out, cur = [], None
    for d, v in diff.items():
        if v != 0:
            if cur is None:
                cur = {"from": d, "to": d, "days": 0, "sum": 0.0, "max": 0.0}
            cur["to"], cur["days"] = d, cur["days"] + 1
            cur["sum"] += float(v)
            cur["max"] = max(cur["max"], float(v))
        else:
            if cur is not None and cur["days"] >= min_days:
                out.append(cur)
            cur = None
    if cur is not None and cur["days"] >= min_days:
        out.append(cur)
    return out


def reason(d: pd.Timestamp, dp: pd.Series, du: pd.Series, nav: pd.Series) -> str:
    """那一天为什么两条腿的敞口不一样(用核的诊断字段说人话)。"""
    p, u = dp.loc[d], du.loc[d]
    below = bool(p["x"] < p["ma"])
    bits = [f"① 收盘 {p['x']:.4f}", f"200 日线 {p['ma']:.4f}({'线下' if below else '线上'})",
            f"60 日收益 {p['m60']:+.2%}", f"20 日高 {p['h20']:.4f}"]
    if p["mode"] != u["mode"]:
        bits.append(f"生产在 {p['mode']}、升级版在 {u['mode']}")
    if below and u["g"] < p["g"]:
        bits.append("升级版被红旗上限压到 0.5")
    elif u["g"] > p["g"]:
        bits.append("升级版的进场挡更早放行")
    else:
        bits.append("进场挡把生产放行的那次挡下(60 日收益 ≤ 0)")
    return ";".join(bits)


def pick(sp: list[dict], key: str, top: int = 3) -> list[dict]:
    """挑 3 次:按 |Δg| × 天数 排(差异最实的先)。"""
    return sorted(sp, key=lambda x: (-abs(x[key]) * x["days"], x["from"]))[:top]


# ── 主流程 ────────────────────────────────────────────────────────────────────────────────────
def run(path: str) -> dict:
    nav, fund, data = load(path)
    # 生产 P(直接调生产函数)与本脚本核的对照(诊断用):两者必须逐点相同
    g_P = trade_path(nav, BEAR, SHORT_SIZE, EXIT_MODE, VOL)
    g_P_chk, diag_P = kernel(nav, BEAR, EXIT_MODE, VOL, SHORT_SIZE, entry="ma200", redflag_cap=None)
    assert np.allclose(g_P.to_numpy(), g_P_chk.to_numpy()), "本脚本的核与生产 tom.trade_path 不一致"
    # 升级版 U:同一个核,只改两处
    g_U, diag_U = kernel(nav, BEAR, EXIT_MODE, VOL, SHORT_SIZE, entry="mom60", redflag_cap=RED_FLAG_CAP)
    r_P, r_U = trade_returns(nav, g_P, fund), trade_returns(nav, g_U, fund)
    hold = nav.pct_change()
    idx = r_P.index
    arms = {"P": r_P.reindex(idx).fillna(0.0), "U": r_U.reindex(idx).fillna(0.0),
            "HOLD": hold.reindex(idx).fillna(0.0)}
    rep = CR.report(arms, base="P", hold="HOLD")
    gate = CR.gate(rep, "U")

    # 对账一:台账「S-957 补正」写 bear="flat",生产代码写 bear="rally" —— 两档都出,门只判生产那一档
    g_Pf = trade_path(nav, BEAR_TEXT, SHORT_SIZE, EXIT_MODE, VOL)
    g_Uf, _ = kernel(nav, BEAR_TEXT, EXIT_MODE, VOL, SHORT_SIZE, entry="mom60", redflag_cap=RED_FLAG_CAP)
    r_Pf, r_Uf = trade_returns(nav, g_Pf, fund), trade_returns(nav, g_Uf, fund)
    rep_flat = CR.report({"P": r_Pf.reindex(idx).fillna(0.0), "U": r_Uf.reindex(idx).fillna(0.0),
                           "HOLD": hold.reindex(idx).fillna(0.0)}, base="P", hold="HOLD")
    gate_flat = CR.gate(rep_flat, "U")

    # 对账二:登记没写红旗上限与波动率缩放的先后 —— 两种次序都出,只报不判
    # 边界与主臂一致:用核自己的 ma(t ≥ WARM)。nav.rolling(MA_N) 会把 t=199 那根预热也算成"线下的日子",
    # 而核从 t=WARM 才开始决策(预热敞口 = 1.0,生产约定) —— 两个臂用同一条边界。
    g_U_after, diag_after = kernel(nav, BEAR, EXIT_MODE, VOL, SHORT_SIZE, entry="mom60", redflag_cap=None)
    dd_a = diag_after.set_index("d")
    below = (dd_a["x"] < dd_a["ma"]).reindex(g_U_after.index).fillna(False)
    g_U_after = g_U_after.where(~below, g_U_after.clip(upper=RED_FLAG_CAP))
    r_U_after = trade_returns(nav, g_U_after, fund)
    rep_after = CR.report({"P": arms["P"], "U": r_U_after.reindex(idx).fillna(0.0), "HOLD": arms["HOLD"]},
                           base="P", hold="HOLD")
    gate_after = CR.gate(rep_after, "U")

    # U 比 P 多 / 少的进出场(逐日敞口差)
    diff = (g_U - g_P).reindex(idx).fillna(0.0)
    sp_all = spells(diff)
    more = [s for s in sp_all if s["sum"] > 0]
    less = [s for s in sp_all if s["sum"] < 0]
    dp = diag_P.set_index("d")
    du = diag_U.set_index("d")

    def ex(sp: dict) -> dict:
        d0 = sp["from"]
        return {"from": d0.date().isoformat(), "to": sp["to"].date().isoformat(), "days": sp["days"],
                "sum_delta_g": round(sp["sum"], 4), "max_delta_g": round(sp["max"], 4),
                "g_P": float(g_P.get(d0, float("nan"))), "g_U": float(g_U.get(d0, float("nan"))),
                "reason": reason(d0, dp, du, nav), **fwd30(nav, d0)}

    more3, less3 = [ex(s) for s in pick(more, "max")], [ex(s) for s in pick(less, "max")]

    # 敞口与触发的汇总(说明两处改动各自在做什么)
    below_s = (du["x"] < du["ma"]).reindex(idx).fillna(False)   # 同一条边界:核自己的 ma(t ≥ WARM)
    summary = {
        "days": int(len(idx)), "window": [idx[0].date().isoformat(), idx[-1].date().isoformat()],
        "days_below_ma200": int(below_s.reindex(idx).fillna(False).sum()),
        "mean_g_P": float(g_P.reindex(idx).mean()), "mean_g_U": float(g_U.reindex(idx).mean()),
        "days_U_gt_P": int((diff > 0).sum()), "days_U_lt_P": int((diff < 0).sum()), "days_equal": int((diff == 0).sum()),
        "sum_delta_g": float(diff.sum()), "spells_total": len(sp_all), "spells_U_more": len(more), "spells_U_less": len(less),
    }
    out = {
        "card": "T-461", "claim": "S-957", "reviewed": False,
        "data_sha12": data.get("data_sha12"), "queries": data.get("queries"),
        "window": rep["window"], "gate_U": gate, "report": rep, "summary": summary,
        "u_vs_p": {"more": more3, "less": less3},
        "reconciliation_flat": {"gate_U": gate_flat, "cycle": rep_flat["cycle"], "whole": rep_flat["whole"]},
        "sensitivity_cap_after_vol": {"gate_U": gate_after, "cycle": rep_after["cycle"]["U"]},
        "note_bear": ("生产 forward_books.TOM_ARMS['CORE_X1V'] 的熊市档是 'rally'(代码);"
                      "台账「S-957 补正」与卡上写 'flat'。门判 'rally'(生产),'flat' 只报不判。"),
    }
    return out


def selftest() -> None:
    """本脚本的核在没有两处改动时必须逐点等于生产 `tom.trade_path`。"""
    rng = np.random.default_rng(7)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0006, 0.02, 900)))
    s = pd.Series(c, index=pd.date_range("2020-01-01", periods=900, freq="D"))
    for bear in ("rally", "flat"):
        g_prod = trade_path(s, bear, 0.0, "l20", True)
        g_mine, _ = kernel(s, bear, "l20", True, 0.0, entry="ma200", redflag_cap=None)
        assert np.allclose(g_prod.to_numpy(), g_mine.to_numpy()), f"{bear}:核与生产不一致"
    # U 的两处改动必须真的改到东西:进场挡与红旗上限各自能生效
    g_u, d = kernel(s, "rally", "l20", True, 0.0, entry="mom60", redflag_cap=RED_FLAG_CAP)
    assert (d["mode"] == "long").any(), "U 里应当有多头"
    assert float(g_u.max()) <= 1.3 + 1e-9 and float(g_u.min()) >= 0.0
    # 60 日收益的算法:x / x[t−60] − 1
    assert abs(d["m60"].iloc[0] - (s.iloc[WARM] / s.iloc[WARM - MOM_N] - 1)) < 1e-12
    # 登记的约束:200 日线(红旗)线下的敞口 ≤ 0.5,只减不加。
    # 红旗判据必须用**核自己的** ma(d["ma"],t ≥ WARM),不能用 s.rolling(MA_N):
    # rolling(200) 从 t=199 就有值,而核从 t=WARM=200 才开始决策 —— t=199 那一天核根本没管
    # (敞口按生产约定 = 1.0,HOUSE_RULES.lookbacks.warm200)。用 rolling 会把这一天错算成"核没压住"。
    dd = d.set_index("d")
    below = dd["x"] < dd["ma"]
    g_below = g_u.reindex(dd.index)[below]
    assert len(g_below) > 0 and (g_below <= RED_FLAG_CAP + 1e-9).all(), "红旗线下敞口应当 ≤ 0.5"
    # 预热段(前 200 根)按生产约定恒为 1.0,两臂一致 —— 明确写出来,别靠"没检查"蒙过去
    assert np.allclose(g_u.iloc[:WARM].to_numpy(), 1.0), "预热段敞口应当按生产约定 = 1.0"
    # 上限要真的咬到,否则上面那条约束是空的;且只减不加(不减之后又加回去)
    g_unc = kernel(s, "rally", "l20", True, 0.0, entry="mom60", redflag_cap=None)[0].reindex(dd.index)
    assert int(((dd["x"] < dd["ma"]) & (g_unc > RED_FLAG_CAP + 1e-9)).sum()) > 0, "红旗上限应当真的咬到"
    assert (g_u.reindex(dd.index) <= g_unc + 1e-9).all(), "红旗上限只减不加"
    # 缩放顺序:vol_scale ≤ 1(见 tom.vol_scale),所以「先压上限、后缩放」与反过来等价;
    # 上面断言的是缩放之后的净值 g_u,两条顺序都被盖住。
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--from-json" in sys.argv:
        res = run(sys.argv[sys.argv.index("--from-json") + 1])
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1, default=str)
        print(json.dumps({"gate_U": res["gate_U"], "summary": res["summary"]}, ensure_ascii=False, indent=1, default=str))
        for seg in ("whole", "cycle"):
            print("==", seg)
            for k, v in res["report"][seg].items():
                print(f"  {k:5s} total={v['total']:+.4f} ln={v['ln']:+.4f} vsP={v['ln_vs_base']:+.4f} "
                      f"vsHOLD={v['ln_vs_hold']:+.4f} mdd={v['max_dd']:+.4f} uw={v['underwater']} luwP={v['luw_le_base']}")
        print("ab:", res["report"]["ab_cycle_vs_base"].get("U"))
        # ── 报告用的紧凑块(只打印汇总,不打印整张数据表) ──
        print("SEG", json.dumps([{ "f": s["from"], "t": s["to"],
                                   "P_ln": round(s["arms"]["P"]["ln"], 4),
                                   "U_ln": round(s["arms"]["U"]["ln"], 4),
                                   "U_vsP": round(s["arms"]["U"]["ln_vs_base"], 4),
                                   "U_vsHOLD": round(s["arms"]["U"]["ln_vs_hold"], 4),
                                   "P_mdd": round(s["arms"]["P"]["max_dd"], 4),
                                   "U_mdd": round(s["arms"]["U"]["max_dd"], 4)}
                                  for s in res["report"]["segments"]], ensure_ascii=False))
        print("EV_MORE", json.dumps(res["u_vs_p"]["more"], ensure_ascii=False, default=str))
        print("EV_LESS", json.dumps(res["u_vs_p"]["less"], ensure_ascii=False, default=str))
        print("RECON_FLAT", json.dumps({"gate": res["reconciliation_flat"]["gate_U"],
                                        "whole_P_ln": res["reconciliation_flat"]["whole"]["P"]["ln"],
                                        "whole_U_ln": res["reconciliation_flat"]["whole"]["U"]["ln"],
                                        "cycle_P_ln": res["reconciliation_flat"]["cycle"]["P"]["ln"],
                                        "cycle_U_ln": res["reconciliation_flat"]["cycle"]["U"]["ln"],
                                        "cycle_U_vsP": res["reconciliation_flat"]["cycle"]["U"]["ln_vs_base"]},
                                       ensure_ascii=False, default=str))
        print("SENS_CAP_AFTER_VOL", json.dumps(res["sensitivity_cap_after_vol"], ensure_ascii=False, default=str))
        print("SUMMARY", json.dumps(res["summary"], ensure_ascii=False, default=str))
    else:
        print(__doc__)
