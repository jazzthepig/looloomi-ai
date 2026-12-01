"""S-958(T-462, lane-b):③ 敞口族 —— 200 日线的「机会用法」换成 E60。

登记:台账「S-956 — 整体升级」S-958 行(预注册先于计算)。本脚本只跑登记的那一个升级版,不搜窗口、不调参数。

**问题 0**:0a 落在组合的 ③ 层(敞口族的一个新版本),不进名册 —— 通过才作为新 pod 版本进名册纸面前向(⓪ 当闸),真钱改规则要 Jazz 签。
0b 读的是因,不是反射:稳定币 30 日(边际流动性)与 ① 的 60 日收益(方向)+ 200 日线只作**减**用的红旗;生产 P 的 200 日线当机会线(1.3)正是这次要换掉的违规版。
0c 不是传统资管老路:不是资产类别分桶 / 风险平价 / 门控加杠杆(敞口 ≤ 1,不加杠杆),是一个事先写死的敞口函数。

生产版 P = 生产 `multiplier()`(mult_v1 规则:200 日线上 + 平静 ⇒ 1.3;下行 + 不平静 ⇒ 0.7;其余 1.0),d 收盘定、d+1 生效,
    作用在 ①(cap_a1_u,`multiplier_daily` arm `core_u_replay`)上,成本 / 资金费同生产 `apply_multiplier`。
升级版 U = **E60**:敞口 ∈ {0, 0.5, 1} —— d 收盘:① 的 60 日收益 < 0 且 稳定币 30 日 ≤ 0 ⇒ 0;否则 1;① 在 200 日线(红旗)下再 × 0.5(只减);
    d+1 生效;换敞口 10bp;敞口 ≤ 1。**红旗读 ① 自己的 200 日净值均线**(nav.rolling(200, min_periods=200).mean(),
    d 收盘定、d+1 生效;窗未满 200 天 ⇒ 读不到 ⇒ 不当成红旗(同生产 `multiplier()`「读不到状态 ⇒ 不当成信号」的读法))。
对照(只报不判):q_slow(ⓠ q 的慢闸)、R6(三态敞口,−0.3 空头照生产)、D1 清单(S-928 周线结构 + 稳定币 30 日)、
    U_state200(上一版的读法 —— 红旗读 state 的 dist_200;只报不判,是读法对照不是候选)。
尺:同一张成绩单 `cycle_report.report(arms, base='P', hold='HOLD')` + `gate(rep, 'U')`;回本时间只经 house_rules(不自己写尺)。

用法(仓库根目录):python3 docs/research/s958_exposure_e60.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

from src.data.evaluation import cycle_report as CR  # noqa: E402
from src.data.evaluation.house_rules import CYCLE  # noqa: E402
from src.data.signals import multiplier as MUL  # noqa: E402
from src.data.signals.state_arms import r6_exposure, r6_returns  # noqa: E402
from src.data.universe.cis_default import chk_weekly, chk_position  # noqa: E402

HOUSE_RULES = {
    "layer": "③:敞口族的一个新版本(敞口 ∈ {0, 0.5, 1});不进名册,过门后由 Seth 进名册纸面前向(⓪ 当闸)",
    "ruler": "cycle_report 成绩单(全窗口 / 2023 起当下周期 / S-951 事件段;对生产版与对持有的 ln 超额、回本时间、配对块自助)",
    "uses": ["CYCLE", "EXPOSURE"],
    "rulings": {
        "① 只做多现货": "只动 ③ 的敞口系数,① 的持仓与现货口径一字不改(24 名、市值加权、现货);E60 的 0 = 不持有(现金腿 4%/yr),不是卖空",
        "条件 = 盯不是单": "E60 的两个条件在本轮只用来量敞口(回放记分),不是下单;前向由 ⓪ 的判断签名",
        "空单是票、要 ⓪ 签名": "E60 敞口 ∈ {0, 0.5, 1},不做空;R6 对照含 −0.3(生产原样),只报不判,前向要 ⓪ 签名",
        "不提前止盈": "没有出场规则:敞口每日本身按条件重算,没有止盈 / 止损提前平仓的机制",
    },
    "varies": {
        "③ 敞口规则": "S-958:E60 —— 敞口 ∈ {0, 0.5, 1}(① 的 60 日收益 < 0 且 稳定币 30 日 ≤ 0 ⇒ 0;否则 1;200 日线(红旗)下再 × 0.5);换掉生产 mult_v1 的 0.7/1.0/1.3",
        "U 的红旗读法": "S-958(§Seth-1201f 第 2 条 · 修读法不是调参数):红旗读 **① 自己的 200 日净值均线**(nav.rolling(200, min_periods=200).mean()),"
                        "d 收盘定、d+1 生效;state 的 dist_200 降为只报不判的对照臂 U_state200",
        "P 的长窗口(只读)": "S-956:P = 生产 mult_v1 原样(200 日线上 ⇒ 1.3、3 年分位定平静)—— 那是登记要换掉的违规版;本脚本不新增 > 60 天的机会用窗口",
    },
    "lookbacks": {
        "r60_①": (60, "reduce"),
        "stable30": (30, "reduce"),
        "own_ma200_①": (200, "reduce"),
    },
    "base_lookbacks": {
        "base_p_dist_200": (200, "add"),
        "base_p_vol_pct_3y": (1095, "risk_scale"),
    },
    "base_lookbacks_note": "报不判:被测基线 P 自己的长窗口(state 的 dist_200 200 天当机会线 ⇒ 1.3「add」;3 年波动分位 1095 天定平静「risk_scale」)"
                            "申报在 base_lookbacks,不进 lookbacks 的 CI 咬合(T-465 §需要@seth 第 4 条:这不等于 P 没问题 —— "
                            "P 本人仍在周期裁定的违规类里,只是这次不判);state 的 dist_200 在本脚本里只出现在只报不判的对照臂 "
                            "U_state200(读法对照,不是候选)",
}
assert CYCLE["lookback_max_d"] == 60

#: 取数(Mac 数据根,私有;不进仓库)。查询原文进报告。
CACHE = "/Volumes/CometCloudAI/cometcloud-local/research/s956_data"
OUT_JSON = os.path.join(HERE, "s958_results.json")
OUT_MD = os.path.join(HERE, "S-958_report.md")
QUERIES = {
    "core_u_replay": ("multiplier_daily", {"select": "d,arm,ret,nav", "arm": "eq.core_u_replay", "order": "d.asc"}),
    "state": ("state_daily", {"select": "d,feature,value", "entity": "eq.panel",
                              "feature": "in.(dist_200,vol_pct_3y,stable_supply_30d,funding_7d_ann,mom_60,taker_buy_share_30d)",
                              "order": "d.asc"}),
}
FEATURES = ("dist_200", "vol_pct_3y", "stable_supply_30d", "funding_7d_ann", "mom_60", "taker_buy_share_30d")


# ── 取数(仓库的读路径 `src.data.style.header._read_all`,分页 + 确定顺序)────────

async def pull(name: str) -> list[dict]:
    path = os.path.join(CACHE, f"{name}.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    from src.data.style.header import _read_all
    table, params = QUERIES[name]
    rows = await _read_all(table, params)
    os.makedirs(CACHE, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f)
    return rows


# ── E60(登记的那一个升级版;只此一处新写规则)──────────────────────────────

def e60_exposure(r60: pd.Series, stable30: pd.Series, red: pd.Series) -> pd.Series:
    """E60:d 收盘定的敞口 ∈ {0, 0.5, 1}。读不到状态 ⇒ 不当成信号(同生产 `multiplier()` 的读法)。

    ① 的 60 日收益 < 0 且 稳定币 30 日 ≤ 0 ⇒ 0;否则 1。红旗只减(× 0.5)。
    `red` 由调用方按**读法**给(TRUE = 在 200 日线下):
      - 判定版:① 自己的 200 日净值均线(nav < nav.rolling(200, min_periods=200).mean());
      - 只报不判的对照 U_state200:state 的 dist_200 < 0。
    """
    drain = (r60.notna() & (r60 < 0) & stable30.notna() & (stable30 <= 0))
    base = pd.Series(np.where(drain, 0.0, 1.0), index=r60.index, dtype=float)
    flag = red.reindex(r60.index).fillna(False).astype(bool)
    return (base * np.where(flag, 0.5, 1.0)).astype(float)


def main() -> None:
    from src.data.signals.multiplier import _majors_gate

    core_rows = asyncio.run(pull("core_u_replay"))
    state_rows = asyncio.run(pull("state"))
    gate_up = asyncio.run(_majors_gate())          # 生产读法:majors 指数收盘在自己的 200 日线上方

    # ①(cap_a1_u):`multiplier_daily` arm core_u_replay
    core = pd.DataFrame(core_rows)
    core["d"] = pd.to_datetime(core["d"])
    core = core.sort_values("d")
    days = pd.DatetimeIndex(core["d"])
    core_ret = pd.Series(core["ret"].values.astype(float), index=days)
    nav = pd.Series(core["nav"].values.astype(float), index=days)

    # 状态面板(state_daily, entity='panel')
    st: dict[str, pd.Series] = {}
    for f in FEATURES:
        vals = {pd.Timestamp(r["d"]): (np.nan if r["value"] is None else float(r["value"]))
                for r in state_rows if r["feature"] == f}
        st[f] = pd.Series(vals).sort_index()
    dist_200 = st["dist_200"]
    vol_pct = st["vol_pct_3y"]
    stable30 = st["stable_supply_30d"]
    funding = st["funding_7d_ann"]
    mom60_state = st["mom_60"]
    taker = st["taker_buy_share_30d"]

    # ── 臂 ──
    # HOLD = 持有 ①
    hold = core_ret.copy()

    # ① 的 60 日收益(用我们持有的这条 ① 的净值;日历日)
    r60 = (nav / nav.shift(60) - 1.0)

    # ① 自己的 200 日净值均线(红旗;d 收盘定、d+1 生效;窗未满 200 天 ⇒ 读不到 ⇒ 不当成红旗)
    own_ma200 = nav.rolling(200, min_periods=200).mean()
    red_own = (nav < own_ma200) & own_ma200.notna()

    # P = 生产 mult_v1 规则作用在 ① 上
    m_prod_at = pd.Series({d: MUL.multiplier(st["dist_200"].get(d, np.nan), st["vol_pct_3y"].get(d, np.nan))
                           for d in days}, dtype=float)
    m_prod = m_prod_at.shift(1, freq="D")
    p_ret = MUL.apply_multiplier(core_ret, m_prod, funding)["ret"]

    # U = E60(红旗读 ① 自己的 200 日线)
    m_u_at = e60_exposure(r60.reindex(days), stable30.reindex(days, method="ffill"), red_own.reindex(days))
    m_u = m_u_at.shift(1, freq="D")
    u_ret = MUL.apply_multiplier(core_ret, m_u, funding, lo=0.0, hi=1.0)["ret"]

    # 只报不判的对照 U_state200:同一套 E60,红旗改读 state 的 dist_200(上一版的读法 —— 读法对照,不是候选)
    dist200_ff = dist_200.reindex(days, method="ffill")
    red_state = (dist200_ff < 0) & dist200_ff.notna()
    m_u_state_at = e60_exposure(r60.reindex(days), stable30.reindex(days, method="ffill"), red_state)
    m_u_state = m_u_state_at.shift(1, freq="D")
    u_state_ret = MUL.apply_multiplier(core_ret, m_u_state, funding, lo=0.0, hi=1.0)["ret"]

    # 对照(只报不判)
    # q_slow:ⓠ 的 q(mark_date ≤ d 的最近一条)+ majors 200 日线闸门(m = max(q, 1) 当 majors 在线上)
    from src.data.style.header import _read_all
    q_rows = asyncio.run(_read_all("beta_core_nav_q", {"select": "mark_date,q_override", "inception_id": "eq.c2_q_v1",
                                                       "void_reason": "is.null", "order": "mark_date.asc"}))
    q_marks = pd.Series({pd.Timestamp(r["mark_date"]): float(r["q_override"]) for r in q_rows
                         if r.get("q_override") is not None}, dtype=float).sort_index()
    q_seg = core_ret[core_ret.index >= q_marks.index.min()]
    _, m_slow = MUL.q_exposures(q_marks, gate_up, q_seg.index)
    q_ret = MUL.apply_multiplier(q_seg, m_slow, funding, lo=MUL.Q_LO, hi=MUL.Q_HI)["ret"]

    # R6:三态敞口(生产 `r6_exposure`),−0.3 空头照生产;作用在同一条 ① 的净值上
    e_r6 = r6_exposure(nav)
    fund_daily = funding.reindex(days).astype(float).fillna(MUL.FUNDING_FALLBACK_ANN) / 365.0
    r6_ret, r6_pos, _ = r6_returns(nav, e_r6, fund_daily)
    r6_ret = pd.Series(r6_ret, index=days)

    # D1 清单(S-928:周日周线结构坏 且 稳定币 30 日 ≤ 0 ⇒ 下周起现金;结构修好且(稳定币 > 0 或 主动买盘 ≥ 0.5)才回)
    stable_d = {pd.Timestamp(d).date(): (np.nan if pd.isna(v) else float(v)) for d, v in stable30.items()}
    taker_d = {pd.Timestamp(d).date(): (np.nan if pd.isna(v) else float(v)) for d, v in taker.items()}
    weekly = chk_weekly(nav, stable_d, taker_d)
    d1_pos = chk_position(days, weekly)
    d1_ret = MUL.apply_multiplier(core_ret, d1_pos, funding, lo=0.0, hi=1.0)["ret"]

    # ── 成绩单(同一张)──
    rep = CR.report({"P": p_ret, "U": u_ret, "HOLD": hold}, base="P", hold="HOLD")
    gate = CR.gate(rep, "U")
    rep_ctrl = CR.report({"P": p_ret, "U": u_ret, "HOLD": hold, "R6": r6_ret, "D1": d1_ret,
                          "U_state200": u_state_ret}, base="P", hold="HOLD")
    rep_q = CR.report({"P": p_ret.loc[q_seg.index], "U": u_ret.loc[q_seg.index], "HOLD": hold.loc[q_seg.index],
                        "q_slow": q_ret}, base="P", hold="HOLD")

    # 事件段里的敞口路径
    m_eff = {"P": m_prod.reindex(days), "U": m_u.reindex(days), "U_state200": m_u_state.reindex(days)}
    seg_path = []
    for seg in rep["segments"]:
        a, b = pd.Timestamp(seg["from"]), pd.Timestamp(seg["to"])
        row = {"from": seg["from"], "to": seg["to"]}
        for k, m in m_eff.items():
            seg_m = m[(m.index > a) & (m.index <= b)].dropna()
            row[k] = {"start_exposure": (float(seg_m.iloc[0]) if len(seg_m) else None),
                      "mean_exposure": (float(seg_m.mean()) if len(seg_m) else None),
                      "min": (float(seg_m.min()) if len(seg_m) else None), "max": (float(seg_m.max()) if len(seg_m) else None)}
        seg_path.append(row)

    # 诊断:两条 60 日读法、两套 200 日读法、缺失覆盖
    own_ma200_min1 = nav.rolling(200, min_periods=1).mean()      # 诊断用:min_periods=1 与 200 的旗差几天
    red_own_min1 = (nav < own_ma200_min1) & own_ma200_min1.notna()
    state_avail = dist200_ff.notna()
    diag = {
        "days_total": int(len(days)),
        "stable30_missing_days": int(stable30.reindex(days, method="ffill").isna().sum()),
        "funding_missing_days": int(funding.reindex(days, method="ffill").isna().sum()),
        "r60_missing_days": int(r60.isna().sum()),
        "own_ma200_warmup_days_no_flag": int(own_ma200.isna().sum()),
        "state_dist200_missing_days": int((~state_avail).sum()),
        "red_flag_days_own200ma": int(red_own.sum()),
        "red_flag_days_state_dist200": int(red_state.sum()),
        "state_red_vs_own200ma_disagree_days": int((red_own != red_state)[state_avail].sum()),
        "own200ma_min1_vs_min200_flag_disagree_days": int((red_own_min1 != red_own).sum()),
        "mom60_state_vs_own_r60_sign_disagree_days": int((np.sign(mom60_state.reindex(days, method="ffill"))
                                                            != np.sign(r60))[mom60_state.reindex(days, method="ffill").notna() & r60.notna()].sum()),
        "u_exposure_counts": {str(k): int(v) for k, v in m_u_at.value_counts().items()},
        "u_state200_exposure_counts": {str(k): int(v) for k, v in m_u_state_at.value_counts().items()},
        "p_exposure_counts": {str(k): int(v) for k, v in m_prod_at.value_counts().items()},
        "r6_days_short": int((r6_pos < 0).sum()),
        "d1_days_in_cash": int((d1_pos == 0).sum()),
        "q_marks_from": q_marks.index.min().date().isoformat() if len(q_marks) else None,
    }

    results = {
        "card": "T-462", "ledger": "S-956 / S-958", "as_of": "2026-12-02", "unreviewed": True,
        "house_rules": {k: (v if not isinstance(v, dict) else {kk: list(vv) if isinstance(vv, tuple) else vv
                                                             for kk, vv in v.items()}) for k, v in HOUSE_RULES.items()},
        "data": {"cache_dir": CACHE,
                 "queries": {k: {"table": t, "params": p} for k, (t, p) in QUERIES.items()},
                 "extra_reads": {"majors_gate": "src.data.signals.multiplier._majors_gate()(style_index_pit_daily:eq.majors/eq.cap)",
                                 "q": {"table": "beta_core_nav_q", "params": {"select": "mark_date,q_override",
                                      "inception_id": "eq.c2_q_v1", "void_reason": "is.null", "order": "mark_date.asc"}}},
                 "rows": {"core_u_replay": len(core_rows), "state": len(state_rows), "q": len(q_rows)}},
        "arms": {"P": "生产 mult_v1 规则(multiplier())作用在 ①(cap_a1_u)上,敞口 0.7–1.3,d 收盘定 d+1 生效",
                 "U": "E60:敞口 ∈ {0, 0.5, 1}(① 的 60 日收益 < 0 且 稳定币 30 日 ≤ 0 ⇒ 0;否则 1;"
                      "① 在**自己的 200 日净值均线**下 × 0.5)",
                 "HOLD": "持有 ①(core_u_replay)",
                 "q_slow": "ⓠ 的 q + majors 200 日线慢闸(只报不判)",
                 "R6": "生产三态敞口 r6_exposure(−0.3 空头;只报不判)—— 本脚本把它作用在 ① 的净值上;"
                        "**生产那条作用在 BTC 上**(老读法),两者不是同一条序列",
                 "D1": "S-928 D1 清单 chk_weekly + chk_position(只报不判)",
                 "U_state200": "上一版的 E60 读法:红旗读 state 的 dist_200(只报不判 —— 读法对照,不是候选)"},
        "red_flag_reading": "U 的红旗读 ① 自己的 200 日净值均线(nav.rolling(200, min_periods=200).mean()),d 收盘定、d+1 生效;"
                             "窗未满 200 天 ⇒ 读不到 ⇒ 不当成红旗(同生产 multiplier()「读不到状态 ⇒ 不当成信号」);"
                             "state 的 dist_200 只出现在只报不判的对照臂 U_state200",
        "report_main": rep, "gate_U": gate, "report_controls": rep_ctrl, "report_q_slow": rep_q,
        "exposure_path": seg_path, "diagnostics": diag,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1, default=str)

    # ── 打印(只汇总)──
    print("window", rep["window"], "| cycle_from", rep["cycle_from"])
    for scope, r in (("全窗口", rep["whole"]), ("当下周期", rep["cycle"])):
        print(f"[{scope}]")
        for k, v in r.items():
            print(f"  {k:8s} days={v['days']:4d} total={v['total']:+.3f} ln={v['ln']:+.3f} "
                  f"ln_vs_P={v['ln_vs_base']:+.3f} ln_vs_HOLD={v['ln_vs_hold']:+.3f} maxDD={v['max_dd']:+.3f} "
                  f"uw={v['underwater']['days']}d censored={v['underwater']['censored_from']}")
    print("[门 gate(rep,'U')]", gate)
    print("[对照 只报不判] 全窗口 ln_vs_P / ln_vs_HOLD / maxDD:")
    for k in ("R6", "D1", "U_state200"):
        v = rep_ctrl["whole"][k]
        print(f"  {k:6s} ln={v['ln']:+.3f} ln_vs_P={v['ln_vs_base']:+.3f} ln_vs_HOLD={v['ln_vs_hold']:+.3f} maxDD={v['max_dd']:+.3f}")
    v = rep_q["whole"].get("q_slow")
    if v:
        print(f"  q_slow(窗口 {rep_q['window']}) ln={v['ln']:+.3f} ln_vs_P={v['ln_vs_base']:+.3f} ln_vs_HOLD={v['ln_vs_hold']:+.3f} maxDD={v['max_dd']:+.3f}")
    print("[诊断]", json.dumps(diag, ensure_ascii=False))
    print("[敞口路径]")
    for row in seg_path:
        print(f"  {row['from']} → {row['to']}: U 起={row['U']['start_exposure']} 均={row['U']['mean_exposure']:.3f} | "
              f"P 起={row['P']['start_exposure']} 均={row['P']['mean_exposure']:.3f} | "
              f"U_state200 起={row['U_state200']['start_exposure']} 均={row['U_state200']['mean_exposure']:.3f}")
    print("wrote", OUT_JSON)


if __name__ == "__main__":
    main()
