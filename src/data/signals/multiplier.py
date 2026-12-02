"""③ 推力 —— ① 的持仓 × 状态决定的 0.7 / 1.0 / 1.3 倍敞口(T-063,S-505)。

## 为什么有这本账

Jazz 10-07 定调:执行只读一张表 —— ① 的推力 + ② 的倾斜。② 有账在跑,③ 一本都没有;按回报层级它排在 ④ 之前。
同日裁决「不等 30 / 60 / 90 天前向」:今天就按时点回放 2023 起的历史,前向账本同时开始。

## 预注册(2026-10-08 收盘前定下;零个拟合参数;改任何一项 = 新起点,旧记录留档)

    状态    state_daily 的面板特征,用 d−1 收盘的值决定 d 的敞口(state_daily 本身按时点计算):
            dist_200(面板距 200 日线)、vol_pct_3y(30 日波动在过去 3 年中的分位,本身滚动)
    规则    上行 = dist_200 > 0;平静 = vol_pct_3y ≤ 0.5
            m = 1.3 上行且平静;0.7 下行且不平静;其余 1.0                     ← 切点是常数,不来自任何样本
    敞口    这本账的设置:0.7–1.3 倍,不做空、不到 0 —— **是 Jazz 10-07 设的起点,不是 ③ 的定义**(Jazz 11-30「不要成为教条」;S-820)
    底仓    ① = core_cap 的 cap_a1 规则(24 名、市值加权、单币 ≤ 40%、周一再平衡、10 bps)
    现金腿  m < 1 的部分按现金等价物年化 4%(10-05 裁决:类国债、高流动、无极端对手盘)
    杠杆    m > 1 的部分付资金费:面板 funding_7d_ann(缺值的日子按 10% 年化);① 自己仍是现货
    成本    敞口变化 |Δm| × 10 bps
    对照    ① 本身;随机择时 = 把 m 序列按 20 天一块随机重排(保留 m 的分布与大致换手),1,000 次,
            报实测「③ − ①」的总收益差在随机分布里的分位
    窗口    回放 2023-01-02 起;2023–2024 = 样本内语境(规则没有拟合,但它是在看过这段之后写的),
            2025-01-01 → 起点前一天 = 留出段;起点起 = 前向
    起点    2026-10-08 收盘(第一天前向收益 = 10-09)

## T-087 / S-556:① 不设单币上限后,③ 在新底仓上的臂(2026-10-12 起)

    底仓    cap_a1_u(同 24 名、市值加权、周一再平衡、10 bps,但 cap=1.0 = 不压任何币)
    规则    与 v1 完全一致(同状态、同切点、同成本)—— 只换底仓,不留新参数
    起点    2026-10-12 收盘(第一天前向收益 = 10-13;NAV 在起点 = 1)
    写什么  `multiplier_daily (d, arm)`:`mult_v2` = 前向(只从 10-12 起)·
            `mult_v2_replay` = 回放全程(底仓 cap_a1_u)· `core_u_replay` = 同期 ① 不设上限的回放。
            旧臂 v1 / v1_replay / core_replay 一行不改照旧写。

## 已知偏差

① 的 24 名是今天的名单回填到 2023(幸存者)。它对 ① 与 ③ 同时成立;③ 相对 ① 的超额(择时价值)受影响小,但不是零。

## 写什么

`multiplier_daily (d, arm)`:`mult_v1` = 前向(只从起点起,NAV 在起点 = 1)· `mult_v1_replay` = 回放全程 ·
`core_replay` = 同期 ① 的回放。 T-087 起再加 `mult_v2` / `mult_v2_replay` / `core_u_replay`。
评估(三个窗口的总收益 / 回撤 / Sharpe / 随机分位)写进每轮的 loop_attempt.detail。

## 判活判据(规则 5b ②)

    select max(d) from multiplier_daily where arm = 'mult_v1_replay';   -- UTC 08:00 后应 = 昨天
    select max(d) from multiplier_daily where arm = 'mult_v2_replay';   -- 同上(新底仓)
    select max(d) from multiplier_daily where arm = 'tom_pd13_replay';  -- 同上(S-596 Tom 仓位管理;前向臂 tom_pd13 10-16 起)
    select max(d) from multiplier_daily where arm = 'mult_v2_c1_replay';  -- 同上(③ 0–1 并行臂;前向 mult_v2_c1 / tom_pd10 10-24 起)
"""
from __future__ import annotations

import asyncio
import math
from datetime import datetime, timezone
from typing import Any, Mapping, Optional

import numpy as np
import pandas as pd

from src.data.signals.core_cap import (COST_BPS, MCAP_MAX_AGE_DAYS, MIN_MCAP_COVERAGE, MIN_QUOTED_WEIGHT,
                                       PRICE_SOURCE, capped_weights, panel_universe)

TABLE = "multiplier_daily"
WRITES_TABLES = (TABLE,)
ARM, REPLAY_ARM, CORE_ARM = "mult_v1", "mult_v1_replay", "core_replay"
#: T-087:① 切到 cap_a1_u 后,③ 在新底仓上的臂 —— 起点 = core_cap.CORE_SINCE(2026-10-12 收盘)
ARM_U, REPLAY_ARM_U, CORE_ARM_U = "mult_v2", "mult_v2_replay", "core_u_replay"
INCEPTION_U = pd.Timestamp("2026-10-12")
LEVELS = (0.7, 1.0, 1.3)
VOL_CUT = 0.5
CASH_ANN = 0.04
FUNDING_FALLBACK_ANN = 0.10
SWITCH_COST_BPS = 10.0
REPLAY_START = pd.Timestamp("2023-01-02")
HOLDOUT_START = pd.Timestamp("2025-01-01")
INCEPTION = pd.Timestamp("2026-10-08")
N_RANDOM, BLOCK, SEED = 1000, 20, 63
CODE_REF = "T-063 multiplier v1"
CODE_REF_U = "T-087 multiplier v2 (cap_a1_u 底仓)"
#: S-596(Jazz 10-16「赢时扩大、只在盈利上加仓、错时少伤」):Trader Tom 的仓位管理放在 ① cap_a1_u 的 NAV 上 ——
#: 敞口只由 ① 自己的价格决定(55 日新高加、每 +10% 再加、破 20 日低撤加仓;跌破 200 日线且破 20 日低底仓 0.7),范围 0.7–1.3
ARM_TOM, REPLAY_ARM_TOM = "tom_pd13", "tom_pd13_replay"
INCEPTION_TOM = pd.Timestamp("2026-10-16")
CODE_REF_TOM = "S-596 tom_pd13 (cap_a1_u 底仓)"
#: S-631(Jazz 10-20「根据我们的研究重新打分和开跑」):ⓠ 改挂 ① cap_a1_u。信号 = beta_core_nav_q 每天记下的 q_override
#: (c2_q_v1,VDB 相位匹配 + 驻留过滤,规则不改);原来作用在旧 ①(等权 + 波动率目标)上,且那张表的 nav 抄了底仓。
#: q_v2 = d 日有效的 q(mark_date ≤ d 的最近一条;mark 在 d 日 00:05 UTC 打 = d−1 收盘后决定)·
#: q_slow = 同一个 q,但 majors 在 200 日线上方(d−1 收盘)时不许减仓:m = max(q, 1)。敞口 0–1.3,其余与 ③ 同。
ARM_Q, REPLAY_ARM_Q, ARM_QS, REPLAY_ARM_QS = "q_v2", "q_v2_replay", "q_slow", "q_slow_replay"
INCEPTION_Q = pd.Timestamp("2026-10-20")
#: S-961(Jazz 12-02「整体升级」;10-21「策略层 0–1 倍,杠杆只在组合层」):q_v2 的同一个 q 封顶 1.0 —— 与 mult_v2_c1 / tom_pd10
#: 同一种并行(规则一字不改、只把上限 1.3 → 1.0)。前向起点 2026-12-02 收盘(第一行 12-03);回放只作语境。
ARM_QC1, REPLAY_ARM_QC1 = "q_v2_c1", "q_v2_c1_replay"
INCEPTION_QC1 = pd.Timestamp("2026-12-02")
Q_LO, Q_HI = 0.0, 1.3
CODE_REF_Q = "S-631 ⓠ on cap_a1_u (q_v2 / q_slow)"
#: Jazz 10-21「策略层 0–1 倍,杠杆只在组合层」:③ 两条现行臂(mult_v2、tom_pd13)的上限是 1.3,不合这条。
#: 按时钟政策(WEEKLY_REVIEW 10-23 §4:只并行、不替换)各开一条封顶 1.0 的并行臂,规则一字不改、只把上限 1.3 → 1.0:
#:   mult_v2_c1 = min(m, 1)(只剩 0.7 / 1.0);tom_pd10 = tom_gross(① NAV, cap = 1.0)(底仓 1.0 时加仓腿被封顶关掉;
#:   防守腿 0.7 时仍可按盈利加回到 0.8 / 0.9 / 1.0 —— 范围 0.7–1.0)。
#: 旧臂照跑。前向起点 = 2026-10-23 收盘(第一行 10-24)。
ARM_C1, REPLAY_ARM_C1 = "mult_v2_c1", "mult_v2_c1_replay"
ARM_TOM10, REPLAY_ARM_TOM10 = "tom_pd10", "tom_pd10_replay"
INCEPTION_C1 = pd.Timestamp("2026-10-23")
CAP_C1 = 1.0
CODE_REF_C1 = "③ 0–1 并行臂(Jazz 10-21;mult_v2_c1 / tom_pd10,底仓 cap_a1_u)"


def multiplier(dist_200: Optional[float], vol_pct: Optional[float]) -> float:
    """纯函数。读不到状态 ⇒ 1.0(不加不减 —— 不把『不知道』当成信号)。"""
    if dist_200 is None or vol_pct is None or not (math.isfinite(dist_200) and math.isfinite(vol_pct)):
        return 1.0
    up, calm = dist_200 > 0, vol_pct <= VOL_CUT
    if up and calm:
        return LEVELS[2]
    if not up and not calm:
        return LEVELS[0]
    return LEVELS[1]


def apply_multiplier(core_ret: pd.Series, m_prev: pd.Series, funding_ann: pd.Series,
                     lo: float = LEVELS[0], hi: float = LEVELS[-1]) -> pd.DataFrame:
    """纯函数。m_prev(d) = d−1 收盘定下、作用于 d 的敞口。返回每天的 ret / 成本 / nav。
    `lo` / `hi`:默认 0.7–1.3(10-07 的起点设置,不是 ③ 的定义);ⓠ 的 q 可以到 0(S-631),同一套现金 / 资金费 / 切换成本。"""
    m = m_prev.reindex(core_ret.index).fillna(1.0).clip(lo, hi)
    fund = funding_ann.reindex(core_ret.index).astype(float).fillna(FUNDING_FALLBACK_ANN) / 365.0
    cash = CASH_ANN / 365.0
    gross = m * core_ret + (1 - m).clip(lower=0) * cash - (m - 1).clip(lower=0) * fund
    cost = m.diff().abs().fillna(0.0) * SWITCH_COST_BPS / 1e4
    ret = gross - cost
    return pd.DataFrame({"m": m, "ret": ret, "cost": cost, "nav": (1 + ret).cumprod()})


def _stats(r: pd.Series) -> dict[str, Optional[float]]:
    if len(r) < 2:
        return {"n": len(r), "total": None, "sharpe": None, "maxdd": None}
    nav = (1 + r).cumprod()
    sd = float(r.std())
    return {"n": int(len(r)), "total": round(float(nav.iloc[-1] - 1), 5),
            "sharpe": round(float(r.mean() / sd * math.sqrt(365)), 3) if sd > 0 else None,
            "maxdd": round(float((nav / nav.cummax() - 1).min()), 5)}


def _windows(replay_start: pd.Timestamp, holdout_start: pd.Timestamp, forward_start: pd.Timestamp,
             end: pd.Timestamp) -> dict[str, tuple[pd.Timestamp, pd.Timestamp]]:
    return {"in_sample_2023_2024": (replay_start, holdout_start - pd.Timedelta(days=1)),
            "holdout_2025_to_inception": (holdout_start, forward_start - pd.Timedelta(days=1)),
            "forward": (forward_start + pd.Timedelta(days=1), end)}


def random_timing_pct(core_ret: pd.Series, m_prev: pd.Series, funding_ann: pd.Series,
                      n: int = N_RANDOM, block: int = BLOCK, seed: int = SEED) -> dict[str, Optional[float]]:
    """把 m 序列按 block 天一块随机重排 n 次,重算「③ − ①」总收益差;报实测在其中的分位。"""
    idx = core_ret.index
    m = m_prev.reindex(idx).fillna(1.0).to_numpy()
    if len(m) < 2 * block:
        return {"pct_vs_random": None, "random_p50": None, "random_p95": None}
    r1 = core_ret.to_numpy()
    fund = funding_ann.reindex(idx).astype(float).fillna(FUNDING_FALLBACK_ANN).to_numpy() / 365.0
    cash = CASH_ANN / 365.0

    def excess(mm: np.ndarray) -> float:
        gross = mm * r1 + np.clip(1 - mm, 0, None) * cash - np.clip(mm - 1, 0, None) * fund
        cost = np.abs(np.diff(mm, prepend=mm[0])) * SWITCH_COST_BPS / 1e4
        return float(np.prod(1 + gross - cost) - np.prod(1 + r1))

    actual = excess(m)
    rng = np.random.default_rng(seed)
    blocks = [m[i:i + block] for i in range(0, len(m), block)]
    draws = np.array([excess(np.concatenate([blocks[j] for j in rng.permutation(len(blocks))])) for _ in range(n)])
    return {"excess_total": round(actual, 5), "pct_vs_random": round(float((draws < actual).mean()), 4),
            "random_p50": round(float(np.percentile(draws, 50)), 5),
            "random_p95": round(float(np.percentile(draws, 95)), 5)}


def evaluate(core_ret: pd.Series, m_prev: pd.Series, funding_ann: pd.Series, end: pd.Timestamp) -> dict[str, Any]:
    """三个窗口:样本内语境 / 留出段 / 前向。每个窗口:① 与 ③ 的总收益、Sharpe、回撤,以及随机择时分位。"""
    windows = _windows(REPLAY_START, HOLDOUT_START, INCEPTION, end)
    out: dict[str, Any] = {}
    for name, (lo, hi) in windows.items():
        sel = (core_ret.index >= lo) & (core_ret.index <= hi)
        r1 = core_ret[sel]
        if len(r1) < 2:
            out[name] = {"n": int(len(r1))}
            continue
        book = apply_multiplier(r1, m_prev, funding_ann)
        mm = book["m"]
        out[name] = {"core": _stats(r1), "mult": _stats(book["ret"]),
                     "share_days": {str(lv): round(float((mm == lv).mean()), 3) for lv in LEVELS},
                     **random_timing_pct(r1, m_prev, funding_ann)}
    return out


def evaluate_u(core_ret: pd.Series, m_prev: pd.Series, funding_ann: pd.Series, end: pd.Timestamp) -> dict[str, Any]:
    """T-087:在新底仓 cap_a1_u 上重做三个窗口的评估。 前向起点用 INCEPTION_U(2026-10-12)。"""
    windows = _windows(REPLAY_START, HOLDOUT_START, INCEPTION_U, end)
    out: dict[str, Any] = {"底仓": "core_cap.cap_a1_u (不设单币上限,S-556)"}
    for name, (lo, hi) in windows.items():
        sel = (core_ret.index >= lo) & (core_ret.index <= hi)
        r1 = core_ret[sel]
        if len(r1) < 2:
            out[name] = {"n": int(len(r1))}
            continue
        book = apply_multiplier(r1, m_prev, funding_ann)
        mm = book["m"]
        out[name] = {"core": _stats(r1), "mult": _stats(book["ret"]),
                     "share_days": {str(lv): round(float((mm == lv).mean()), 3) for lv in LEVELS},
                     **random_timing_pct(r1, m_prev, funding_ann)}
    return out


def core_returns(px: pd.DataFrame, mcap_prev: pd.DataFrame, start: pd.Timestamp,
                 end: pd.Timestamp) -> pd.Series:
    """① 的日收益(含成本),从 start 起按 core_cap 的同一规则回放。纯函数。"""
    from src.data.accounting.nav_kernel import run_nav

    days = [d for d in px.sort_index().index if start <= d <= end]
    orders: dict[pd.Timestamp, dict[str, float]] = {}
    for d in days:
        if not (d == days[0] or d.weekday() == 0):
            continue
        row_px = px.loc[d]
        mc = mcap_prev.loc[d] if d in mcap_prev.index else pd.Series(dtype=float)
        quoted = [s for s in px.columns if pd.notna(row_px.get(s))]
        avail = {s: mc.get(s) for s in quoted if pd.notna(mc.get(s))}
        if not quoted or len(avail) < MIN_MCAP_COVERAGE * len(quoted):
            raise ValueError(f"{d.date()} 有收盘的 {len(quoted)} 个币里只有 {len(avail)} 个有 ≤{MCAP_MAX_AGE_DAYS} 天的市值")
        orders[d] = capped_weights(avail, 1.0)
    book = run_nav(px, orders, cost_bps=COST_BPS, min_quoted_weight=MIN_QUOTED_WEIGHT, label="core_replay",
                   renormalize_to_quoted=False, days=days)
    return pd.Series([b["ret"] for b in book], index=pd.DatetimeIndex(days))


def core_u_returns(px: pd.DataFrame, mcap_prev: pd.DataFrame, start: pd.Timestamp,
                   end: pd.Timestamp) -> pd.Series:
    """T-087:① 的回放,但不设单币上限(cap=1.0)—— 对应 core_cap.cap_a1_u。

    同一节奏(周一再平衡)、同一成本、同一覆盖率门槛。 名字一致:数据落在
    multiplier_daily.arm = 'core_u_replay'; portfolio_layer.pl_v3_replay 从这里读底仓。"""
    from src.data.accounting.nav_kernel import run_nav

    days = [d for d in px.sort_index().index if start <= d <= end]
    orders: dict[pd.Timestamp, dict[str, float]] = {}
    for d in days:
        if not (d == days[0] or d.weekday() == 0):
            continue
        row_px = px.loc[d]
        mc = mcap_prev.loc[d] if d in mcap_prev.index else pd.Series(dtype=float)
        quoted = [s for s in px.columns if pd.notna(row_px.get(s))]
        avail = {s: mc.get(s) for s in quoted if pd.notna(mc.get(s))}
        if not quoted or len(avail) < MIN_MCAP_COVERAGE * len(quoted):
            raise ValueError(f"{d.date()} 有收盘的 {len(quoted)} 个币里只有 {len(avail)} 个有 ≤{MCAP_MAX_AGE_DAYS} 天的市值")
        orders[d] = capped_weights(avail, 1.0, cap=1.0)        # T-087:cap=1.0 ⇒ 不再压任何币
    book = run_nav(px, orders, cost_bps=COST_BPS, min_quoted_weight=MIN_QUOTED_WEIGHT, label="core_u_replay",
                   renormalize_to_quoted=False, days=days)
    return pd.Series([b["ret"] for b in book], index=pd.DatetimeIndex(days))


def build_rows(core_ret: pd.Series, state: pd.DataFrame, end: pd.Timestamp) -> tuple[list[dict], dict[str, Any]]:
    """纯函数。state:行 = d,列 = dist_200 / vol_pct_3y / funding_7d_ann(d 收盘可知的值)。"""
    m_at = pd.Series({d: multiplier(_f(row.get("dist_200")), _f(row.get("vol_pct_3y")))
                      for d, row in state.iterrows()}, dtype=float)
    m_prev = m_at.shift(1, freq="D")                       # d−1 收盘定的敞口作用于 d
    funding = state.get("funding_7d_ann", pd.Series(dtype=float)).astype(float)
    core_ret = core_ret[core_ret.index <= end]
    replay = apply_multiplier(core_ret, m_prev, funding)
    core_nav = (1 + core_ret).cumprod()
    now = datetime.now(timezone.utc).isoformat()
    rows: list[dict] = []
    for d, b in replay.iterrows():
        st = state.loc[d] if d in state.index else pd.Series(dtype=float)
        common = {"d": d.date().isoformat(), "inception": INCEPTION.date().isoformat(), "code_ref": CODE_REF,
                  "computed_at": now, "dist_200": _r(st.get("dist_200")), "vol_pct_3y": _r(st.get("vol_pct_3y"))}
        rows.append({**common, "arm": REPLAY_ARM, "m": float(b["m"]), "ret": round(float(b["ret"]), 8),
                     "nav": round(float(b["nav"]), 8), "cost": round(float(b["cost"]), 8)})
        rows.append({**common, "arm": CORE_ARM, "m": 1.0, "ret": round(float(core_ret[d]), 8),
                     "nav": round(float(core_nav[d]), 8), "cost": 0.0})
    fwd = core_ret[core_ret.index > INCEPTION]
    if len(fwd):
        book = apply_multiplier(fwd, m_prev, funding)
        for d, b in book.iterrows():
            rows.append({"d": d.date().isoformat(), "arm": ARM, "m": float(b["m"]), "ret": round(float(b["ret"]), 8),
                         "nav": round(float(b["nav"]), 8), "cost": round(float(b["cost"]), 8),
                         "inception": INCEPTION.date().isoformat(), "code_ref": CODE_REF, "computed_at": now,
                         "dist_200": None, "vol_pct_3y": None})
    return rows, evaluate(core_ret, m_prev, funding, end)


def build_rows_u(core_ret: pd.Series, state: pd.DataFrame, end: pd.Timestamp) -> tuple[list[dict], dict[str, Any]]:
    """T-087:把 ③ 在新 ① (cap_a1_u) 上的回放 + 前向臂写出来。

    同一状态规则、同一切点、同一成本 —— 只换底仓。 mult_v2_replay 用 core_ret(cap_a1_u) 整段回放;
    mult_v2 是 2026-10-12 起的纯前向(NAV 在起点 = 1)。 core_u_replay 与 v2 共用同一段 core_ret,
    只是状态列填回去。"""
    m_at = pd.Series({d: multiplier(_f(row.get("dist_200")), _f(row.get("vol_pct_3y")))
                      for d, row in state.iterrows()}, dtype=float)
    m_prev = m_at.shift(1, freq="D")
    funding = state.get("funding_7d_ann", pd.Series(dtype=float)).astype(float)
    core_ret = core_ret[core_ret.index <= end]
    replay = apply_multiplier(core_ret, m_prev, funding)
    core_nav = (1 + core_ret).cumprod()
    now = datetime.now(timezone.utc).isoformat()
    rows: list[dict] = []
    for d, b in replay.iterrows():
        st = state.loc[d] if d in state.index else pd.Series(dtype=float)
        common = {"d": d.date().isoformat(), "inception": INCEPTION_U.date().isoformat(), "code_ref": CODE_REF_U,
                  "computed_at": now, "dist_200": _r(st.get("dist_200")), "vol_pct_3y": _r(st.get("vol_pct_3y"))}
        rows.append({**common, "arm": REPLAY_ARM_U, "m": float(b["m"]), "ret": round(float(b["ret"]), 8),
                     "nav": round(float(b["nav"]), 8), "cost": round(float(b["cost"]), 8)})
        rows.append({**common, "arm": CORE_ARM_U, "m": 1.0, "ret": round(float(core_ret[d]), 8),
                     "nav": round(float(core_nav[d]), 8), "cost": 0.0})
    fwd = core_ret[core_ret.index > INCEPTION_U]
    if len(fwd):
        book = apply_multiplier(fwd, m_prev, funding)
        for d, b in book.iterrows():
            rows.append({"d": d.date().isoformat(), "arm": ARM_U, "m": float(b["m"]), "ret": round(float(b["ret"]), 8),
                         "nav": round(float(b["nav"]), 8), "cost": round(float(b["cost"]), 8),
                         "inception": INCEPTION_U.date().isoformat(), "code_ref": CODE_REF_U, "computed_at": now,
                         "dist_200": None, "vol_pct_3y": None})
    return rows, evaluate_u(core_ret, m_prev, funding, end)


def build_rows_tom(core_ret: pd.Series, state: pd.DataFrame, end: pd.Timestamp) -> tuple[list[dict], dict[str, Any]]:
    """S-596:Tom 仓位管理在 ① cap_a1_u 上 —— 回放全程 + 2026-10-16 起的纯前向。敞口只看 ① 自己的 NAV,与状态层无关;
    资金费与现金收益、切换成本与 v1 / v2 同一个 apply_multiplier。"""
    from src.data.signals.tom import tom_gross
    core_ret = core_ret[core_ret.index <= end]
    core_nav = (1 + core_ret).cumprod()
    m_prev = tom_gross(core_nav).shift(1, freq="D")
    funding = state.get("funding_7d_ann", pd.Series(dtype=float)).astype(float)
    replay = apply_multiplier(core_ret, m_prev, funding)
    now = datetime.now(timezone.utc).isoformat()
    common = {"inception": INCEPTION_TOM.date().isoformat(), "code_ref": CODE_REF_TOM, "computed_at": now,
              "dist_200": None, "vol_pct_3y": None}
    rows: list[dict] = [{**common, "d": d.date().isoformat(), "arm": REPLAY_ARM_TOM, "m": float(b["m"]),
                         "ret": round(float(b["ret"]), 8), "nav": round(float(b["nav"]), 8), "cost": round(float(b["cost"]), 8)}
                        for d, b in replay.iterrows()]
    fwd = core_ret[core_ret.index > INCEPTION_TOM]
    if len(fwd):
        book = apply_multiplier(fwd, m_prev, funding)
        rows += [{**common, "d": d.date().isoformat(), "arm": ARM_TOM, "m": float(b["m"]), "ret": round(float(b["ret"]), 8),
                  "nav": round(float(b["nav"]), 8), "cost": round(float(b["cost"]), 8)} for d, b in book.iterrows()]
    return rows, evaluate_u(core_ret, m_prev, funding, end)


def build_rows_c1(core_ret: pd.Series, state: pd.DataFrame, end: pd.Timestamp) -> tuple[list[dict], dict[str, Any]]:
    """③ 的 0–1 并行臂:mult_v2 与 tom_pd13 的同一规则,上限 1.0。回放全程 + 2026-10-23 收盘起的纯前向。
    资金费 / 现金 / 切换成本与其余臂同一个 apply_multiplier(上限 1.0 ⇒ 永远不付资金费)。"""
    from src.data.signals.tom import tom_gross
    core_ret = core_ret[core_ret.index <= end]
    funding = state.get("funding_7d_ann", pd.Series(dtype=float)).astype(float)
    m_at = pd.Series({d: min(CAP_C1, multiplier(_f(row.get("dist_200")), _f(row.get("vol_pct_3y"))))
                      for d, row in state.iterrows()}, dtype=float)
    core_nav = (1 + core_ret).cumprod()
    exposures = {ARM_C1: (REPLAY_ARM_C1, m_at.shift(1, freq="D")),
                 ARM_TOM10: (REPLAY_ARM_TOM10, tom_gross(core_nav, cap=CAP_C1).shift(1, freq="D"))}
    now = datetime.now(timezone.utc).isoformat()
    common = {"inception": INCEPTION_C1.date().isoformat(), "code_ref": CODE_REF_C1, "computed_at": now,
              "dist_200": None, "vol_pct_3y": None}
    rows: list[dict] = []
    ev: dict[str, Any] = {}
    fwd = core_ret[core_ret.index > INCEPTION_C1]
    for arm, (replay_arm, m_prev) in exposures.items():
        replay = apply_multiplier(core_ret, m_prev, funding, hi=CAP_C1)
        rows += [{**common, "d": d.date().isoformat(), "arm": replay_arm, "m": float(b["m"]),
                  "ret": round(float(b["ret"]), 8), "nav": round(float(b["nav"]), 8), "cost": round(float(b["cost"]), 8)}
                 for d, b in replay.iterrows()]
        if len(fwd):
            book = apply_multiplier(fwd, m_prev, funding, hi=CAP_C1)
            rows += [{**common, "d": d.date().isoformat(), "arm": arm, "m": float(b["m"]),
                      "ret": round(float(b["ret"]), 8), "nav": round(float(b["nav"]), 8), "cost": round(float(b["cost"]), 8)}
                     for d, b in book.iterrows()]
        ev[arm] = {"replay": _stats(replay["ret"]), "core": _stats(core_ret)}
    return rows, ev


def q_exposures(q_marks: pd.Series, gate_up: pd.Series, days: pd.DatetimeIndex) -> tuple[pd.Series, pd.Series]:
    """纯函数。q_marks:mark_date → q_override;gate_up:d → majors 收盘在 200 日线上方(bool)。
    返回 (q_v2 的 m, q_slow 的 m),都已对齐到「作用于 d」:q 取 mark_date ≤ d 的最近一条;闸门取 d−1 收盘的状态。
    q 还没有任何一条的日子 ⇒ 1.0(不把「没有信号」当成信号)。"""
    q = q_marks.sort_index().astype(float)
    q_d = q.reindex(q.index.union(days)).ffill().reindex(days).fillna(1.0).clip(Q_LO, Q_HI)
    up_prev = gate_up.sort_index().astype(float).shift(1, freq="D").reindex(
        gate_up.index.union(days)).ffill().reindex(days)
    slow = q_d.where(~(up_prev == 1.0), q_d.clip(lower=1.0))
    return q_d, slow


def build_rows_q(core_ret: pd.Series, state: pd.DataFrame, q_marks: pd.Series, gate_up: pd.Series,
                 end: pd.Timestamp) -> tuple[list[dict], dict[str, Any]]:
    """S-631:ⓠ 在 ① cap_a1_u 上的两条臂 —— 回放(只作语境:q 从 08-15 才有,且那段是对旧 ① 做的决定)+ 10-20 收盘起的前向。"""
    core_ret = core_ret[core_ret.index <= end]
    funding = state.get("funding_7d_ann", pd.Series(dtype=float)).astype(float)
    if q_marks.empty:
        return [], {"note": "beta_core_nav_q 读不到 q —— 不写 ⓠ 行(不按 1.0 顶替)"}
    start = q_marks.index.min()
    seg = core_ret[core_ret.index >= start]
    m_v2, m_slow = q_exposures(q_marks, gate_up, seg.index)
    now = datetime.now(timezone.utc).isoformat()
    common = {"inception": INCEPTION_Q.date().isoformat(), "code_ref": CODE_REF_Q, "computed_at": now,
              "dist_200": None, "vol_pct_3y": None}
    rows: list[dict] = []
    ev: dict[str, Any] = {}
    for arm_rep, arm_fwd, m, hi, inc in ((REPLAY_ARM_Q, ARM_Q, m_v2, Q_HI, INCEPTION_Q),
                                         (REPLAY_ARM_QS, ARM_QS, m_slow, Q_HI, INCEPTION_Q),
                                         (REPLAY_ARM_QC1, ARM_QC1, m_v2.clip(upper=CAP_C1), CAP_C1, INCEPTION_QC1)):
        com = {**common, "inception": inc.date().isoformat()}
        rep = apply_multiplier(seg, m, funding, lo=Q_LO, hi=hi)
        rows += [{**com, "d": d.date().isoformat(), "arm": arm_rep, "m": float(b["m"]),
                  "ret": round(float(b["ret"]), 8), "nav": round(float(b["nav"]), 8), "cost": round(float(b["cost"]), 8)}
                 for d, b in rep.iterrows()]
        fwd = seg[seg.index > inc]
        if len(fwd):
            book = apply_multiplier(fwd, m, funding, lo=Q_LO, hi=hi)
            rows += [{**com, "d": d.date().isoformat(), "arm": arm_fwd, "m": float(b["m"]),
                      "ret": round(float(b["ret"]), 8), "nav": round(float(b["nav"]), 8),
                      "cost": round(float(b["cost"]), 8)} for d, b in book.iterrows()]
        ev[arm_rep] = {"since": start.date().isoformat(), "core": _stats(seg), "book": _stats(rep["ret"]),
                       "avg_m": round(float(rep["m"].mean()), 3)}
    return rows, ev


async def _q_marks() -> pd.Series:
    """ⓠ 的信号:beta_core_nav_q 的 q_override(c2_q_v1,作废行不算)。"""
    from src.data.style.header import _read_all
    rows = await _read_all("beta_core_nav_q", {"select": "mark_date,q_override", "inception_id": "eq.c2_q_v1",
                                               "void_reason": "is.null", "order": "mark_date.asc"})
    return pd.Series({pd.Timestamp(r["mark_date"]): float(r["q_override"]) for r in rows or []
                      if r.get("q_override") is not None}, dtype=float)


async def _majors_gate() -> pd.Series:
    """慢状态:majors 市值指数(按 ret 复原水平)收盘在自己的 200 日均线上方(与 r_tickets_scan 的闸门同一读法)。"""
    from src.data.style.header import _read_all
    rows = await _read_all("style_index_pit_daily", {"select": "d,ret", "style": "eq.majors", "weighting": "eq.cap",
                                                     "order": "d.asc"})
    r = pd.Series({pd.Timestamp(x["d"]): float(x["ret"]) for x in rows or []
                   if x.get("ret") is not None and float(x["ret"]) > -0.95}, dtype=float).sort_index()
    if r.empty:
        return pd.Series(dtype=bool)
    lvl = (1 + r).cumprod()
    sma = lvl.rolling(200, min_periods=1).mean()
    n = lvl.rolling(200, min_periods=1).count()
    return (n < 200) | (lvl > sma)

def _f(v: Any) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _r(v: Any) -> Optional[float]:
    x = _f(v)
    return round(x, 6) if x is not None else None


async def _state(start: str) -> pd.DataFrame:
    from src.data.style.header import _read_all
    rows = await _read_all("state_daily", {"select": "d,feature,value", "entity": "eq.panel",
                                           "feature": "in.(dist_200,vol_pct_3y,funding_7d_ann)",
                                           "d": f"gte.{start}", "order": "d.asc"})
    if not rows:
        raise RuntimeError("state_daily 读不到 —— 不按 1.0 顶替整段")
    df = pd.DataFrame(rows)
    df["d"] = pd.to_datetime(df["d"])
    return df.pivot_table(index="d", columns="feature", values="value")


async def run_once() -> dict[str, Any]:
    """回放 2023 起到昨天已收盘那根,并写前向行。 幂等,整条 upsert。

    T-087:同时算 cap_a1_u 底仓上的新臂(mult_v2 / mult_v2_replay / core_u_replay)。"""
    from src.data.market.panel_read import read_panel
    from src.data.signals.core_cap import _mcap_prev
    from src.data.signals.tokenization_tilt import closing_bars_final

    target = pd.Timestamp.now(tz="UTC").tz_localize(None).normalize() - pd.Timedelta(days=1)
    panel = list(panel_universe())
    start = (REPLAY_START - pd.Timedelta(days=3)).date().isoformat()
    p = await read_panel(panel, start=start, source=PRICE_SOURCE)
    idx = pd.to_datetime(p.days)
    px = pd.DataFrame(p.close, index=idx, columns=p.symbols, dtype=float)
    px = px.mask(pd.DataFrame(p.filled, index=idx, columns=p.symbols))
    ready, stale, why = await closing_bars_final(p.symbols, target, PRICE_SOURCE)
    if not ready:
        return why
    px.loc[target, [c for c in px.columns if c not in ready]] = float("nan")
    mc = await _mcap_prev(panel, start)
    state = await _state(start)
    core_ret, core_u_ret = await asyncio.to_thread(_both_core_returns, px, mc, REPLAY_START, target)
    rows_old, ev_old = await asyncio.to_thread(build_rows, core_ret, state, target)
    rows_new, ev_new = await asyncio.to_thread(build_rows_u, core_u_ret, state, target)
    rows_tom, ev_tom = await asyncio.to_thread(build_rows_tom, core_u_ret, state, target)
    rows_c1, ev_c1 = await asyncio.to_thread(build_rows_c1, core_u_ret, state, target)
    try:                                   # S-631:ⓠ 读不到不该让 ③ 的回放算失败
        rows_q, ev_q = await asyncio.to_thread(build_rows_q, core_u_ret, state, await _q_marks(),
                                               await _majors_gate(), target)
    except Exception as e:  # noqa: BLE001
        rows_q, ev_q = [], {"error": f"{type(e).__name__}: {str(e)[:160]}"}
    rows = rows_old + rows_new + rows_tom + rows_c1 + rows_q
    # S-560:前向行 d ≤ 今天 − 2 已冻结(锚过就不再改);回放行照写
    from src.data.accounting.forward_lock import write_locked
    w = await write_locked(TABLE, rows, key="arm", on_conflict="d,arm")
    if not w["ok"]:
        return {"ok": False, "refused": False, "written": w["written"], "reason": f"写入失败:{w['why']}"}
    # S-600 / S-601:交易层前向(tom_trader)要每天记,不能等周更循环 —— 搭 ③ 的每小时循环;已写到昨天就只花一次查询
    try:
        from src.data.universe.forward_books import run_flex_x1v, run_tom_trader
        tom = await run_tom_trader(target.date().isoformat())
        tom["flex_x1v"] = await run_flex_x1v(target.date().isoformat())     # S-604:灵活组合按回撤档位(Jazz 10-18)
    except Exception as e:  # noqa: BLE001 —— 交易层写不进去不该让 ③ 的回放算失败
        tom = {"ok": False, "why": f"{type(e).__name__}: {str(e)[:160]}"}
    try:                                   # Project X(Jazz 11-30):放开波动的并行前向账,不动钱;单独 try,失败不影响 ③ 与 tom
        from src.data.universe.forward_books import run_project_x
        tom["project_x"] = await run_project_x(target.date().isoformat())
    except Exception as e:  # noqa: BLE001
        tom["project_x"] = {"ok": False, "why": f"{type(e).__name__}: {str(e)[:160]}"}
    try:                                   # ③ 默认 = CIS select(Jazz 11-30):纸面前向 book cis_default + D1 盯盘清单;单独 try,不动钱
        from src.data.universe.cis_default import run_cis_default
        tom["cis_default"] = await run_cis_default(target.date().isoformat())
    except Exception as e:  # noqa: BLE001
        tom["cis_default"] = {"ok": False, "why": f"{type(e).__name__}: {str(e)[:160]}"}
    try:                                   # T-395 / S-890:「状态取长处 v2」纸面前向账;排在 flex_x1v 之后(股 / 金的收盘那里先补齐)
        from src.data.universe.state_book import run_state_book
        tom["state_strength_v2"] = await run_state_book(target.date().isoformat())
    except Exception as e:  # noqa: BLE001 —— 纸面账写不进去不该让 ③ 与 tom 算失败
        tom["state_strength_v2"] = {"ok": False, "why": f"{type(e).__name__}: {str(e)[:160]}"}
    try:                                   # T-406:状态敞口前向账(R6 三态敞口 + 闸门关时空大盘)—— 单独 try,失败不影响 ③ 与 tom
        from src.data.universe.forward_books import run_state_arms
        state_arms = await run_state_arms(target.date().isoformat())
    except Exception as e:  # noqa: BLE001 —— 这本账写不进去不该让 ③ 的回放算失败
        state_arms = {"ok": False, "why": f"{type(e).__name__}: {str(e)[:160]}"}
    return {"ok": True, "refused": False, "written": w["written"], "reason": f"回放至 {target.date()}",
            "eval": ev_old, "eval_u_cap_a1u": ev_new, "eval_tom_pd13": ev_tom, "eval_c1": ev_c1, "eval_q": ev_q,
            "tom_trader": tom, "state_arms": state_arms,
            "stale_in_source": stale, "lock": w["lock"]}


def _both_core_returns(px: pd.DataFrame, mcap_prev: pd.DataFrame, start: pd.Timestamp,
                       end: pd.Timestamp) -> tuple[pd.Series, pd.Series]:
    """一次性把 ① cap_a1 与 cap_a1_u 两个回放都算好(共用面板/市值,只换 cap)。"""
    return (core_returns(px, mcap_prev, start, end),
            core_u_returns(px, mcap_prev, start, end))
