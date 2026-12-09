"""v0.2 L3 配置层(纸面)—— 默认持有 ①,其余账本按前向证据连续加权,⓪ 人工通道带期限。

规则来自 `docs/ALLOCATION_ARCHITECTURE_v0.2.md` §3 L3 与 Jazz 09-29 的决定:
1. **① 是默认。** 其他账本的权重从 ① 里拨出;没有证据就是 0,① 就是 100%。
2. **其他账本的权重 = 0.25 × μ_post / σ²**(σ = 相对 ① 的日超额波动,年化;μ_post = 超额均值向 0 收缩后的值)。
   **l3-v2(S-485 / T-050)** 改了三处,因为 l3-v1 每天重算「均值 − 2 标准误 > 0」是反复看的 p 值:
   零超额账本一年内 17% 会在某个运气好的日子被放进去,而越过门槛那一刻 Kelly 就顶到上限。
   - **门槛 = 任意时刻有效的置信序列**(正态混合边界,`CS_ALPHA`、`CS_RHO_DAYS`):天天看也不膨胀;
   - **Kelly 之前先收缩:** 先验 超额 ~ N(0, `PRIOR_EXCESS_SD_ANN`²),权重随证据平滑爬升,不再一步顶格;
   - ~~任何非 ① 账本前向不足 60 天一律 0~~ **l3-v3(T-064 / S-514,Jazz 10-07「不等 30/60/90 天」、10-08「不按日期计划走」):**
     60 天是日期门,不是证据门 —— 同一个零超额、天天重看的模拟里,60 天地板把一年内误放率从 1.2% 压到 1.07%,
     几乎全部的保护来自任意时刻有效的置信序列。现在只留 `MIN_DAYS = 20`:插入式方差估计需要的最少点数。
   - **两条准入路(T-064):** B 路 = 前向置信序列(上面这套);A 路 = **模拟证据** —— 按时点回放的封存留出段
     (规则从没在这段上调过)里,择时 / 倾斜的超额高于随机对照 p95,且留出段超额的任意时刻下界 > 0。
     A 路进来的账本权重按留出段证据算(同样先收缩再 ¼ Kelly),标 `evidence_path = simulated`;
     前向攒够 `MIN_DAYS` 天、且前向超额的任意时刻**上界** < 0 ⇒ 降回 0(前向证据转负可以否决模拟)。
     留出段看过数据才定规则的账本(如组合层 v2,S-511)不走 A 路。
   代价写在台账 S-488:超额夏普 1 的账本一年内被放进去的概率约 12%。证据越弱权重越小 —— 连续,不是开关。
3. **上限:** 单个账本 ≤ 80%;单一标的净持仓 ≤ 40%。v0 还没有标的层持仓(L4 未建),
   所以**任何非 ① 账本都按「可能全仓一个币」处理,单本上限取 40%**;① 是 24 名等权,不受此限。
4. **① 是 `core_cap`(市值加权、单币 ≤ 40%,S-473;l3-v0 时是等权的 `beta_core`)。其余账本的证据 = 相对 ① 的超额**
   —— 从 ① 里拨出一份权重给它,挣到的就是它减 ① 的差;不是相对它自己挑的基准。
5. **证据只算前向:** 每本账的证据从 `INCEPTION` 起算。账本表里更早的行有些是历史回放
   (β+ / 代币化倾斜整条重算),回放给先验、前向定结论(v0.2 §5);先验接入等评估层
   (`rr_matrix_daily`)建好再说。所以头几周 ① = 100% 是**预期结果**,不是故障。
6. **总敞口 e ∈ [−0.3, 1.3]**,默认 1.0。v0 里只有人工通道能改它;状态驱动的择时等 L1 有经检验的信号再接
   (M-196 判了 FAIL,解读层权重 0)。
7. **人工通道(⓪):** 每条偏置选期限 —— 7 天 / 14 天 / 1 个月 / 全委托。前三档到期自动失效;
   「全委托」= 不设偏置,敞口交给 L3。
8. **每天一份「为什么」**,写在 ① 那一行。

9. **l3-v4(12-03,整体交易升级第 4 步,台账 S-964):风险台读 pod 规格与 ⓪**(`accounting/pods.py`,S-963):
   - **谁能从 ① 拿钱**由规格定,不再靠 caveat 文字:对照臂不配;按「自身尺」记的书(资金费套息、单票钱曲线)不从 ① 拨
     —— 它们对 ① 的「超额」主要是 ① 自己的涨跌,拿它当证据等于在跌市里自动择时;套息改由下面的现金袖用。
   - **止损回收资本**:pod 当天 `stopped`(回撤过了同规则回放 / 模拟里最深的那一次)⇒ 0;`review`(到复查线或前向上界 < 0)⇒ 减半。
   - **⓪ 压过一切**:生效的 Jazz 判断 `flat` ⇒ 敞口 0;`off` ⇒ 不加新多头(敞口封顶 1.0,人工加仓偏置不生效);
     **大盘红旗**(① 面板跌破 200 日线,`state_daily` 的 dist_200,与 ⓪ 案卷同一读数)同样只挡、不减仓
     —— 200 日线只许挡,不许触发(12-01 周期口径);减仓是 ⓪ 的判断,不是红旗的。② 倾斜与 ③ 叠加不算「新多头」
     (前者换成分、后者只减),红旗不挡它们的准入。
   - **现金袖**(Jazz 12-03「套息……如果在 bear market 我认为是可以的」):1 − 敞口 那一份不再是零收益,
     而是资金费套息(`carry_hl` 的 carry_b)—— 只要它没触发止损、且前向对稳定币借贷的任意时刻上界不 < 0(S-749:套息真正的对手是借贷);
     否则放稳定币借贷(`stable_lend`);两条都读不到才是零收益现金。按状态概率分预算不做:S-962 校准没过。
   - 杠杆仍只来自人工通道(≤ 1.3);真钱不跟这里(第 5 步要 Jazz 签)。

10. **l3-v5(12-07,Jazz「清单当默认」,DECISIONS 11-30/12-07)**:没有生效的 Jazz ⓪ 判断时,⓪ 的默认 = 系统盯盘清单(S-928 D1,
   `cis_default` 的 RB_CORE_CHK 周日行):清单防守 ⇒ 当天按 `flat` 处理(敞口 0);Jazz 签了的判断永远优先。只从
   `CHECKLIST_DEFAULT_FROM` 起生效(之前的日子按当时的规则 —— 规则只向前改,不改写历史)。清单行超过 14 天没更新 ⇒ 不当默认(读不到不是防守)。
   - **⓪ 进名册(12-04,S-968)**:`zero_chk`(系统清单)/ `zero_jazz`(Jazz 的判断)= ① × 在场 / 现金,pod 角色 zero ——
     `pod_gate` 永不从 ① 拨钱(动手是 Jazz 的签),`pod_state` 给 ⓪ 的尺(`pods.zero_view`)。

纸面 NAV:当天收益 = 敞口 × Σ(前一天定的权重 × 账本当天收益)+ max(0, 1 − 敞口) × 现金袖当天收益(l3-v4 起;之前零收益);
敞口为负 = 整本组合反向。各账本自身已扣成本;**配置层再平衡成本 v0 不计**。
账本缺某天的 NAV:当天按 0 计并计数,下一个有数的日子把缺口期间的变动一次补上(收益不丢)。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Mapping, Optional

import pandas as pd

INCEPTION = "2026-10-02"
CORE = "core_cap"
KELLY = 0.25
SINGLE_BOOK_CAP = 0.80
SINGLE_ASSET_CAP = 0.40
MIN_DAYS = 20
#: A 路:模拟证据的随机对照分位门槛
SIM_PCT = 0.95
#: 置信序列:双侧水平(单侧越界概率约一半)与边界最紧的时点(天)。S-488 的模拟:零超额账本一年内被放进去约 1%。
CS_ALPHA = 0.10
CS_RHO_DAYS = 60
#: 超额(相对 ①)的先验标准差,年化。真实账本的长期超额很少超过这个量级。
PRIOR_EXCESS_SD_ANN = 0.10
EXPOSURE_RANGE = (-0.3, 1.3)
HORIZONS = {"7d": 7, "14d": 14, "1m": 30, "delegate": 0}
#: l3-v4:pod 到复查线时的权重系数;现金袖的两条候选(carry_hl_daily 的臂)
REVIEW_FACTOR = 0.5
CASH_TABLE, CASH_CARRY_ARM, CASH_LEND_ARM = "carry_hl_daily", "carry_b", "stable_lend"
CODE_REF = "l3-v5"
#: l3-v5:没有生效的 Jazz ⓪ 时,清单(D1)当默认 —— 只从这天起(Jazz 12-07)
CHECKLIST_DEFAULT_FROM = "2026-12-08"
CHECKLIST_MAX_AGE_D = 14
#: schema_manifest 从这里读表名(写入经 forward_lock.write_locked,调用点的表名是参数,AST 看不见)。
WRITES_TABLES = ("allocation_daily", "allocation_nav_daily")


@dataclass(frozen=True)
class Override:
    start: date
    delta: float
    horizon: str
    reason: str

    def active_on(self, d: date) -> bool:
        days = HORIZONS[self.horizon]
        return days > 0 and self.start <= d < self.start + timedelta(days=days)


def cs_halfwidth(n: int, s: float, alpha: float = CS_ALPHA, rho_days: float = CS_RHO_DAYS) -> float:
    """日均值的任意时刻有效半宽(正态混合边界,Robbins 1970 / Howard et al. 2021):
    以内禀时间 V = n·s²、ρ = rho_days·s²,对所有 n 同时有 |Σx − nμ| ≤ √((V+ρ)·ln((V+ρ)/(ρ·α²)))(概率 ≥ 1−α)。
    s 用样本估计(插入式);厚尾下由 S-488 的 t3 模拟兜底。"""
    if n < 1 or not s > 0:
        return float("inf")
    v, rho = n * s * s, rho_days * s * s
    return math.sqrt((v + rho) * math.log((v + rho) / (rho * alpha * alpha))) / n


def shrink(m: float, s: float, n: int, prior_sd_ann: float = PRIOR_EXCESS_SD_ANN) -> float:
    """日均值向 0 收缩(正态先验 N(0, τ²),τ 为日化先验标准差):后验均值 = m · nτ² / (nτ² + s²)。"""
    tau = prior_sd_ann / 365
    return m * (n * tau * tau) / (n * tau * tau + s * s) if s > 0 else 0.0


def evidence(nav: Optional[pd.Series], bench: Optional[pd.Series]) -> dict[str, Any]:
    """相对基准的日超额:天数、年化均值与波动、固定 2 标准误下界(只作显示)、
    任意时刻有效下界 `mu_lo_cs`(门槛用)、收缩后的均值 `mu_post`(权重用)。基准缺失 ⇒ 无证据。"""
    if nav is None or bench is None:
        return {"n_days": 0}
    a = nav.dropna().sort_index().pct_change()
    b = bench.dropna().sort_index().pct_change()
    ex = (a - b).dropna()
    n = len(ex)
    if n < 2:
        return {"n_days": n}
    m, s = float(ex.mean()), float(ex.std())
    # S-489:超额波动为 0(① 对它自己)时半宽是 inf ⇒ 下界 −inf;json 写成 -Infinity,PostgREST 整批拒收。
    # 不可估的量写 None(「没有」),不写无穷。
    return {k: (v if not isinstance(v, float) or math.isfinite(v) else None) for k, v in {
        "n_days": n, "mu": m * 365, "sigma": s * math.sqrt(365),
        "mu_lo95": (m - 2 * s / math.sqrt(n)) * 365,
        "mu_lo_cs": (m - cs_halfwidth(n, s)) * 365,
        "mu_hi_cs": (m + cs_halfwidth(n, s)) * 365,
        "mu_post": shrink(m, s, n) * 365}.items()}


#: A 路的模拟证据来源:账本 → 回放臂、① 回放臂、留出段起点、评估所在的循环与键、留出段是否封存(规则没在它上面调过)。
SIM_SOURCES: dict[str, dict[str, Any]] = {
    "multiplier": {"table": "multiplier_daily", "arm": "mult_v1_replay", "core_arm": "core_replay",
                   "holdout": ("2025-01-01", "2026-10-07"), "loop": "_multiplier_loop",
                   "eval_key": "holdout_2025_to_inception", "sealed": True},
    "portfolio_layer": {"table": "portfolio_layer_daily", "arm": "pl_v2_replay", "core_arm": None,
                        "holdout": ("2025-01-01", "2026-10-08"), "loop": "_portfolio_layer_loop",
                        "eval_key": "holdout_2025_to_inception", "sealed": False},   # S-511:变量看过留出段
}


def sim_admits(sim: Mapping[str, Any]) -> bool:
    """纯函数。A 路:留出段封存、随机分位 ≥ SIM_PCT、留出段超额任意时刻下界 > 0、证据齐。"""
    ev = sim.get("replay_evidence") or {}
    return bool(sim.get("sealed")) and (sim.get("pct_vs_random") or 0) >= SIM_PCT and \
        ev.get("mu_lo_cs") is not None and ev["mu_lo_cs"] > 0 and ev.get("mu_post") is not None and bool(ev.get("sigma"))


def book_cap(bid: str) -> float:
    return SINGLE_BOOK_CAP if bid == CORE else min(SINGLE_BOOK_CAP, SINGLE_ASSET_CAP)


def pod_gate(bid: str, pod: Optional[Mapping[str, Any]]) -> Optional[str]:
    """l3-v4:按 pod 规格不能从 ① 拿钱的理由;能拿 ⇒ None。没有规格(旧调用)⇒ None(走原来的 caveat 规则)。"""
    if not pod:
        return None
    if pod.get("role") in ("core", "control"):
        return "对照臂,不配资"
    if pod.get("role") == "zero":
        return "⓪ 的记录,不从 ① 拨钱 —— 动手是 Jazz 的签(11-30「清单 + 你签」);Jazz 的 ⓪ 经 regime_calls 管敞口"
    if pod.get("ruler") == "own":
        return "按自身尺记的书(套息 / 单票)不从 ① 拨钱 —— 它对 ① 的超额主要是 ① 自己的涨跌;套息走现金袖"
    if pod.get("stop_state") == "stopped":
        return f"止损触发,回收资本({pod.get('why') or '回撤过线'})"
    return None


def decide(d: date, books: Mapping[str, Mapping[str, Any]], overrides: list[Override],
           zero: Optional[Mapping[str, Any]] = None, prev: Optional[Mapping[str, float]] = None,
           red_flag: bool = False, cash: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    """一天的配置。`books`:{id: {layer, status, caveat, evidence, sim, pod}}。纯函数。
    l3-v4 的输入(都可省,省了就是 l3-v3 的行为):zero = 生效的 ⓪ 判断视图(`regime_call.call_view`);prev = 前一天的权重(留作记录);
    red_flag = 大盘红旗当天亮着;cash = 现金袖的选择(`cash_choice`)。"""
    why: list[str] = []
    raw: dict[str, float] = {}
    for bid, b in books.items():
        if bid == CORE:
            continue
        gate = pod_gate(bid, b.get("pod"))
        if gate:
            why.append(f"{bid}: 0 —— {gate}")
            continue
        ev = b.get("evidence") or {}
        n = ev.get("n_days", 0)
        sim = b.get("sim") or {}
        if b.get("status") == "paper" and not b.get("caveat") and sim_admits(sim):
            if n >= MIN_DAYS and ev.get("mu_hi_cs") is not None and ev["mu_hi_cs"] < 0:
                why.append(f"{bid}: 0 —— 模拟证据过了,但前向 {n} 天超额任意时刻上界 {ev['mu_hi_cs']:+.1%} < 0,前向否决")
                continue
            sev = sim["replay_evidence"]
            cap = book_cap(bid)
            w = min(cap, max(0.0, KELLY * sev["mu_post"] / max(sev["sigma"] ** 2, 1e-9)))
            raw[bid] = w
            why.append(f"{bid}: {w:.1%} —— 模拟证据(A 路):封存留出段超额 {sev['mu']:+.1%}/年,随机分位 "
                       f"{sim['pct_vs_random']:.2f},下界 {sev['mu_lo_cs']:+.1%};前向 {n} 天")
            continue
        if b.get("status") != "paper" or b.get("caveat"):
            why.append(f"{bid}: 0 —— 状态 {b.get('status')}" + (f";{b['caveat']}" if b.get("caveat") else ""))
        elif n < MIN_DAYS:
            why.append(f"{bid}: 0 —— 前向 {n} 天,方差还估不出来(< {MIN_DAYS});模拟证据" +
                       (f"随机分位 {sim['pct_vs_random']:.2f} 未过 {SIM_PCT}" if sim.get("pct_vs_random") is not None
                        else "没有") + ("" if sim.get("sealed", True) else "(留出段看过数据,不算)"))
        elif ev.get("mu_lo_cs") is None or ev.get("mu_post") is None or not ev.get("sigma"):
            why.append(f"{bid}: 0 —— 证据缺任意时刻下界或收缩均值、或超额波动为 0,不可估({n} 天)")
        elif not ev["mu_lo_cs"] > 0:
            why.append(f"{bid}: 0 —— 超额 {ev['mu']:+.1%}/年,任意时刻下界 {ev['mu_lo_cs']:+.1%} 不 > 0({n} 天)")
        else:
            cap = book_cap(bid)
            w = min(cap, max(0.0, KELLY * ev["mu_post"] / max(ev["sigma"] ** 2, 1e-9)))
            raw[bid] = w
            why.append(f"{bid}: {w:.1%} —— 超额 {ev['mu']:+.1%}/年(收缩后 {ev['mu_post']:+.1%}),σ {ev['sigma']:.1%},"
                       f"任意时刻下界 {ev['mu_lo_cs']:+.1%},{n} 天" + (f";触上限 {cap:.0%}" if w >= cap else ""))
    for bid in list(raw):
        pod = books[bid].get("pod") or {}
        if pod.get("stop_state") == "review" and raw[bid] > 0:
            raw[bid] *= REVIEW_FACTOR
            why.append(f"{bid}: 到复查线 ⇒ 权重减半到 {raw[bid]:.1%}({pod.get('why') or ''})")
    zstate = (zero or {}).get("state") or "on"
    tot = sum(raw.values())
    if tot > 1.0:
        raw = {k: v / tot for k, v in raw.items()}
        why.append(f"其他账本合计 {tot:.1%} > 100%,按比例压到 100%")
    weights = {CORE: max(0.0, 1.0 - sum(raw.values())), **raw}
    why.insert(0, f"① {CORE}: {weights[CORE]:.1%} —— 默认持有,其余权重从这里拨出")

    exp = 1.0
    act = [o for o in overrides if o.active_on(d)]
    for o in act:
        exp += o.delta
        why.append(f"⓪ 人工偏置 {o.delta:+.2f}({o.horizon},{o.start} 起):{o.reason}")
    lo, hi = EXPOSURE_RANGE
    if not lo <= exp <= hi:
        why.append(f"敞口 {exp:.2f} 超出 [{lo}, {hi}],截到边界")
        exp = min(hi, max(lo, exp))
    if zstate in ("flat", "short"):
        exp = 0.0
        if (zero or {}).get("source") == "checklist":
            why.append(f"{zero.get('why')}:全部进现金袖")
        else:
            why.append(f"⓪ {zstate}(Jazz 判断 {(zero or {}).get('id')})⇒ 敞口 0:全部进现金袖"
                       + ("(空单在 J 票 / 主机的空票那一本,不在这里)" if zstate == "short" else ""))
    elif zstate == "off" or red_flag:
        tag = f"⓪ off(Jazz 判断 {(zero or {}).get('id')})" if zstate == "off" else "大盘红旗(① 面板跌破 200 日线)"
        if exp > 1.0:
            why.append(f"{tag} ⇒ 不加新多头:敞口 {exp:.2f} 封顶到 1.00(加仓偏置不生效)")
            exp = 1.0
        else:
            why.append(f"{tag} ⇒ 不加新多头(敞口封顶 1.00);不减仓 —— 减仓是 ⓪ 的判断,不是红旗的")
    if not act and zstate == "on":
        why.append("敞口 1.00 —— 默认;无人工偏置;状态驱动的择时未接入(M-196 FAIL;S-962 状态概率校准没过)")
    out = {"d": d.isoformat(), "weights": weights, "exposure": exp, "why": why}
    if cash is not None:
        out["cash"] = dict(cash)
        if exp < 1.0:
            why.append(f"现金袖 {1 - exp:.0%} → {cash.get('sleeve') or '零收益现金'}:{cash.get('why')}")
    return out


def cash_choice(carry_ev: Optional[Mapping[str, Any]], carry_stop: Optional[str], has_carry: bool,
                has_lend: bool) -> dict[str, Any]:
    """纯函数。现金袖今天放哪:套息(没止损、对借贷的前向任意时刻上界不 < 0)> 稳定币借贷 > 零收益现金。
    carry_ev = 套息减借贷的日收益证据(`evidence(carry, lend)`);carry_stop = 套息 pod 当天的 stop_state。"""
    if has_carry and carry_stop != "stopped":
        hi = (carry_ev or {}).get("mu_hi_cs")
        if hi is None or hi >= 0 or not has_lend:
            return {"sleeve": "carry", "why": "资金费套息:没触发止损,前向没被证明输给借贷"
                    + ("" if hi is None else f"(对借贷上界 {hi:+.1%}/年)")}
        return {"sleeve": "lend", "why": f"套息前向对借贷的任意时刻上界 {hi:+.1%}/年 < 0 ⇒ 改放稳定币借贷"}
    if has_lend:
        return {"sleeve": "lend", "why": "套息止损触发或读不到 ⇒ 稳定币借贷" if has_carry else "套息读不到 ⇒ 稳定币借贷"}
    return {"sleeve": None, "why": "套息与借贷都读不到 ⇒ 零收益现金"}


def nav_path(days: list[date], decisions: Mapping[date, dict],
             book_returns: Mapping[str, pd.Series]) -> list[dict]:
    nav, rows, prev = 1.0, [], None
    for d in days:
        ret, missing = 0.0, []
        if prev is not None:
            dec = decisions[prev]
            for bid, w in dec["weights"].items():
                r = book_returns.get(bid)
                v = r.get(pd.Timestamp(d)) if r is not None else None
                if v is None or pd.isna(v):
                    if w > 0:
                        missing.append(bid)
                    continue
                ret += w * float(v)
            ret *= dec["exposure"]
            sleeve = (dec.get("cash") or {}).get("sleeve")
            if sleeve and dec["exposure"] < 1.0:
                rc = book_returns.get(f"cash:{sleeve}")
                vc = rc.get(pd.Timestamp(d)) if rc is not None else None
                if vc is None or pd.isna(vc):
                    missing.append(f"cash:{sleeve}")
                else:
                    ret += (1.0 - max(0.0, dec["exposure"])) * float(vc)
            nav *= 1 + ret
        rows.append({"d": d.isoformat(), "nav": nav, "ret": ret, "exposure": decisions[d]["exposure"],
                     "core_weight": decisions[d]["weights"].get(CORE, 0.0),
                     "n_books": sum(1 for w in decisions[d]["weights"].values() if w > 0),
                     "cash_sleeve": (decisions[d].get("cash") or {}).get("sleeve") if decisions[d]["exposure"] < 1.0 else None,
                     "missing_returns": missing, "code_ref": CODE_REF})
        prev = d
    return rows


def forward_window(s: Optional[pd.Series], d: pd.Timestamp) -> Optional[pd.Series]:
    """证据窗口:INCEPTION 前一天(作为第一天收益的起点)到 d,含两端。"""
    if s is None:
        return None
    a = pd.Timestamp(INCEPTION) - pd.Timedelta(days=1)
    return s[(s.index >= a) & (s.index <= d)]


# ── I/O ─────────────────────────────────────────────────────────────────────

async def load_overrides() -> list[Override]:
    from src.data.style.header import _read_all
    rows = await _read_all("allocation_override", {"select": "start_d,delta,horizon,reason",
                                                   "order": "start_d.asc"})
    return [Override(date.fromisoformat(r["start_d"]), float(r["delta"]), r["horizon"], r.get("reason") or "")
            for r in rows]


async def load_sim_evidence(core_nav: pd.Series) -> dict[str, dict[str, Any]]:
    """A 路的输入:每个 SIM_SOURCES 账本的留出段回放证据 + 最近一轮评估的随机分位。读不到 ⇒ 不给(不当成过)。"""
    from src.data.style.header import _read_all
    out: dict[str, dict[str, Any]] = {}
    for bid, src in SIM_SOURCES.items():
        try:
            lo, hi = src["holdout"]
            rows = await _read_all(src["table"], {"select": "d,nav", "arm": f"eq.{src['arm']}",
                                                  "d": f"gte.{(pd.Timestamp(lo) - pd.Timedelta(days=1)).date()}",
                                                  "order": "d.asc"})
            nav = pd.Series({pd.Timestamp(r["d"]): float(r["nav"]) for r in rows}).sort_index()
            nav = nav[nav.index <= pd.Timestamp(hi)]
            if src["core_arm"]:
                crow = await _read_all(src["table"], {"select": "d,nav", "arm": f"eq.{src['core_arm']}",
                                                      "d": f"gte.{(pd.Timestamp(lo) - pd.Timedelta(days=1)).date()}",
                                                      "order": "d.asc"})
                bench = pd.Series({pd.Timestamp(r["d"]): float(r["nav"]) for r in crow}).sort_index()
            else:
                bench = await _core_replay_nav(lo)
            bench = bench[bench.index <= pd.Timestamp(hi)]
            la = await _read_all("loop_attempt", {"select": "detail", "loop_name": f"eq.{src['loop']}",
                                                  "outcome": "eq.ok", "order": "at.desc", "limit": "1"})
            ev_detail = ((la[0].get("detail") or {}).get("eval") or {}).get(src["eval_key"]) or {} if la else {}
            out[bid] = {"sealed": src["sealed"], "pct_vs_random": ev_detail.get("pct_vs_random"),
                        "replay_evidence": evidence(nav, bench)}
        except Exception as e:                              # noqa: BLE001 — 读不到 ⇒ 不走 A 路,不是过了
            out[bid] = {"sealed": src["sealed"], "pct_vs_random": None, "error": f"{type(e).__name__}: {str(e)[:80]}"}
    return out


async def _core_replay_nav(lo: str) -> pd.Series:
    from src.data.style.header import _read_all
    rows = await _read_all("multiplier_daily", {"select": "d,nav", "arm": "eq.core_replay",
                                                "d": f"gte.{(pd.Timestamp(lo) - pd.Timedelta(days=1)).date()}",
                                                "order": "d.asc"})
    return pd.Series({pd.Timestamp(r["d"]): float(r["nav"]) for r in rows}).sort_index()


def pod_state(bid: str, navs: Mapping[str, Any], ts: pd.Timestamp, core_w: Optional[pd.Series]) -> Optional[dict]:
    """l3-v4:这本书当天的 pod 检查(与决策记录同一组函数:`accounting/pods`)。没有规格 ⇒ None。"""
    from src.data.accounting import pods as P
    spec = P.PODS.get(bid)
    if spec is None:
        return None
    out = {"role": spec.role, "ruler": spec.ruler}
    if spec.role in ("core", "control"):
        return {**out, "stop_state": "n/a"}
    if spec.role == "zero":                            # S-968:⓪ 的尺(对 ①);不进配置,只记
        return {**out, **P.zero_view(forward_window(navs.get(bid), ts), core_w)}
    nav = forward_window(navs.get(bid), ts)
    if nav is None or not len(nav.dropna()):
        return {**out, "stop_state": "unreadable"}
    if spec.ruler == "own":
        curve, ev_kill = P.own_curve(nav), evidence(nav, pd.Series(1.0, index=nav.index))
    else:
        if core_w is None:
            return {**out, "stop_state": "unreadable"}
        curve, ev_kill = P.excess_curve(nav, core_w), evidence(nav, core_w)
    return {**out, **P.check(spec, curve, ev_kill)}


def red_flag_on(series: Optional[pd.Series], d: date) -> bool:
    """纯函数。① 面板 dist_200 在 d 当天(或之前 3 天内最近一个读数)< 0 ⇒ 红旗亮。读不到 ⇒ 不亮(不当成信号)。"""
    if series is None or series.empty:
        return False
    s = series[(series.index <= pd.Timestamp(d)) & (series.index >= pd.Timestamp(d) - pd.Timedelta(days=3))]
    return bool(len(s)) and float(s.iloc[-1]) < 0


def checklist_on(rows: list[tuple[str, bool]], d: date) -> Optional[tuple[str, bool]]:
    """纯函数。清单周日行 [(as_of, defend)] → 管 d 的那一行(d 之前最近的周日,不含 d;与 `cis_default.chk_position` 同一规则)。
    超过 `CHECKLIST_MAX_AGE_D` 天没有新行 ⇒ None(读不到不是防守)。"""
    ds = d.isoformat()
    prior = [r for r in rows if r[0] < ds]
    if not prior:
        return None
    as_of, defend = max(prior, key=lambda r: r[0])
    if (d - date.fromisoformat(as_of)).days > CHECKLIST_MAX_AGE_D:
        return None
    return as_of, defend


def zero_default(zero: dict, checklist: Optional[tuple[str, bool]], d: date) -> dict:
    """纯函数(l3-v5)。没有生效的 Jazz ⓪(source = system_default)且 d ≥ 生效日 且清单防守 ⇒ 当天的 ⓪ = flat,来源 = 清单。
    Jazz 签了的判断原样返回。"""
    if zero.get("source") != "system_default" or d.isoformat() < CHECKLIST_DEFAULT_FROM or not checklist or not checklist[1]:
        return zero
    return {"state": "flat", "conviction": 1, "battlefield": [], "source": "checklist", "as_of": checklist[0],
            "why": f"没有生效的 Jazz 判断 ⇒ ⓪ 默认 = 系统清单(D1):{checklist[0]} 周日防守 ⇒ 敞口 0(Jazz 12-07「清单当默认」)"}


def desk_day(d: date, desk_in: Mapping[str, Any], carry_pod: Optional[Mapping[str, Any]]) -> tuple[dict, bool, dict]:
    """一天的风险台输入:生效的 ⓪(管 d 的那条;没有 ⇒ l3-v5 清单默认)、红旗、现金袖选择。"""
    from src.data.execution.regime_call import call_view, governing_call
    zero = call_view(governing_call(desk_in.get("calls") or [], d))
    zero = zero_default(zero, checklist_on(desk_in.get("checklist") or [], d), d)
    red = red_flag_on(desk_in.get("dist_200"), d)
    carry, lend = (desk_in.get("cash") or {}).get("carry"), (desk_in.get("cash") or {}).get("lend")
    ts = pd.Timestamp(d)
    c = carry[carry.index <= ts] if carry is not None else None
    l = lend[lend.index <= ts] if lend is not None else None
    ev = evidence(c, l) if c is not None and l is not None and len(c) > 1 and len(l) > 1 else None
    cash = cash_choice(ev, (carry_pod or {}).get("stop_state"), c is not None and len(c) > 1, l is not None and len(l) > 1)
    return zero, red, cash


async def load_desk_inputs() -> dict[str, Any]:
    """l3-v4 风险台的外部输入:⓪ 判断全表、① 面板 dist_200(state_daily)、现金袖两条 NAV。读不到的项为空,不当成信号。"""
    from src.data.style.header import _read_all
    out: dict[str, Any] = {"calls": [], "dist_200": None, "cash": {}}
    try:
        from src.data.execution.regime_call import read_calls
        out["calls"] = await read_calls()
    except Exception as e:                                   # noqa: BLE001 — 读不到 ⓪ ⇒ 系统默认,写进 why
        out["calls_error"] = f"{type(e).__name__}: {str(e)[:80]}"
    out["checklist"] = []
    try:                                                     # l3-v5:清单周日行(读不到 ⇒ 空 ⇒ 不当默认)
        ck = await _read_all("forward_book_holdings", {"select": "as_of,weight", "book": "eq.cis_default", "arm": "eq.RB_CORE_CHK",
                                                       "key": "eq.crypto_leg", "order": "as_of.asc"})
        out["checklist"] = [(str(r["as_of"])[:10], float(r["weight"]) == 0.0) for r in ck if r.get("weight") is not None]
    except Exception as e:                                   # noqa: BLE001
        out["checklist_error"] = f"{type(e).__name__}: {str(e)[:80]}"
    lo = (pd.Timestamp(INCEPTION) - pd.Timedelta(days=10)).date().isoformat()
    try:
        rows = await _read_all("state_daily", {"select": "d,value", "entity": "eq.panel", "feature": "eq.dist_200",
                                               "d": f"gte.{lo}", "order": "d.asc"})
        out["dist_200"] = pd.Series({pd.Timestamp(r["d"]): float(r["value"]) for r in rows if r.get("value") is not None}).sort_index()
    except Exception:                                        # noqa: BLE001
        pass
    for key, arm in (("carry", CASH_CARRY_ARM), ("lend", CASH_LEND_ARM)):
        try:
            rows = await _read_all(CASH_TABLE, {"select": "d,nav", "arm": f"eq.{arm}", "order": "d.asc"})
            out["cash"][key] = pd.Series({pd.Timestamp(r["d"]): float(r["nav"]) for r in rows if r.get("nav") is not None}).sort_index()
        except Exception:                                    # noqa: BLE001
            out["cash"][key] = None
    return out


async def run_once() -> dict[str, Any]:
    """从 INCEPTION 起逐日整条重算(无状态、幂等),写 allocation_daily 与 allocation_nav_daily。"""
    from datetime import datetime, timezone
    from src.data.accounting.registry import BOOKS, load_navs

    navs, _bench = await load_navs()
    core = navs.get(CORE)
    if core is None or core.dropna().empty:
        return {"ok": False, "reason": f"① {CORE} 读不到 NAV —— 不出配置(读不到 ≠ ① 为 0)"}
    today = datetime.now(timezone.utc).date()
    last = min(today - timedelta(days=1), core.dropna().index.max().date())
    days = [x.date() for x in pd.date_range(INCEPTION, last, freq="D")]
    if not days:
        return {"ok": True, "refused": True, "reason": f"① 最新 {last},起点 {INCEPTION} 还没到"}
    ovs = await load_overrides()
    sims = await load_sim_evidence(core)
    returns = {k: v.dropna().sort_index().pct_change() for k, v in navs.items() if v is not None}
    desk_in = await load_desk_inputs()
    returns.update({f"cash:{k}": v.pct_change() for k, v in desk_in["cash"].items() if v is not None and len(v)})
    # 12-09:下面这段是纯 CPU(每天 × 每本账的证据窗口与 pod 状态,pandas),留在事件循环上 ⇒ 每次启动整个进程停 7–10 秒
    # (`_loop_stall_loop` 12-08 14:24 与 12-09 07:52 两次点到 allocator.py forward_window ← _allocation_loop)。
    # 同一段代码、同样的入参,放进线程;结果不变。
    def _decide_all() -> tuple[dict, list]:
        decisions, alloc_rows = {}, []
        prev_w: Optional[dict] = None
        for d in days:
            ts = pd.Timestamp(d)
            core_w = forward_window(core, ts)
            books = {b.id: {"layer": b.layer, "status": b.status, "caveat": b.caveat,
                            "evidence": evidence(forward_window(navs.get(b.id), ts), core_w),
                            "sim": sims.get(b.id), "pod": pod_state(b.id, navs, ts, core_w)}
                     for b in BOOKS}
            zero, red, cash = desk_day(d, desk_in, books.get("carry_hl", {}).get("pod"))
            dec = decide(d, books, ovs, zero=zero, prev=prev_w, red_flag=red, cash=cash)
            decisions[d] = dec
            prev_w = dec["weights"]
            for bid, w in dec["weights"].items():
                _sim = books.get(bid, {}).get("sim") or {}
                _ev = dict(books.get(bid, {}).get("evidence") or {})
                _pod = books.get(bid, {}).get("pod")
                if _pod:
                    _ev["pod"] = {k: _pod.get(k) for k in ("role", "ruler", "stop_state", "dd", "uw_days")}
                if bid == CORE:
                    _ev["desk"] = {"zero": zero.get("state"), "zero_source": zero.get("source"), "red_flag": red, "cash": cash}
                if _sim:
                    _ev["sim"] = {k: _sim.get(k) for k in ("sealed", "pct_vs_random")}
                    _ev["evidence_path"] = "simulated" if (w > 0 and sim_admits(_sim)) else "forward"
                alloc_rows.append({"d": d.isoformat(), "book": bid, "weight": w, "exposure": dec["exposure"],
                                   "evidence": _ev,
                                   "why": dec["why"] if bid == CORE else None, "code_ref": CODE_REF})
        return decisions, alloc_rows

    import asyncio
    decisions, alloc_rows = await asyncio.to_thread(_decide_all)
    nav_rows = await asyncio.to_thread(nav_path, days, decisions, returns)
    # S-489:写之前按严格 JSON 检查一遍 —— 无穷 / NaN 会让 PostgREST 以「Empty or invalid json」拒收整批,
    # 原因被埋在 400 里;在这里拦下来,报出是哪一种。
    import json
    try:
        json.dumps(alloc_rows, allow_nan=False)
        json.dumps(nav_rows, allow_nan=False)
    except ValueError as e:
        return {"ok": False, "reason": f"写入前检查:行里有非有限数({e})—— 不写"}
    # S-560:整条重算照旧(决定按时点、无状态),但 d ≤ 今天 − 2 的天已冻结 —— 不再改写当天的决定与 why
    # (10-07 → 10-12 的 core_cap 行 why 每天被重写,锚对不上);NAV 从最后一行已存的接着乘。表名见 WRITES_TABLES。
    from src.data.accounting.forward_lock import write_locked
    w = await write_locked("allocation_daily", alloc_rows, key="book", on_conflict="d,book", nav=None, ret=None,
                           day_level=True, has_inception=False, chunk=1000)
    if not w["ok"]:
        return {"ok": False, "reason": f"allocation_daily 写入失败:{w['why']}"}
    w2 = await write_locked("allocation_nav_daily", nav_rows, key=None, on_conflict="d", has_inception=False)
    if not w2["ok"]:
        return {"ok": False, "reason": f"allocation_nav_daily 写入失败:{w2['why']}"}
    ld = decisions[days[-1]]
    return {"ok": True, "days": len(days), "last": days[-1].isoformat(), "nav": nav_rows[-1]["nav"],
            "weights": ld["weights"], "exposure": ld["exposure"], "why": ld["why"], "cash": ld.get("cash"),
            "reason": (f"配置 {len(days)} 天至 {days[-1]};① {ld['weights'][CORE]:.0%};"
                       f"敞口 {ld['exposure']:.2f};NAV {nav_rows[-1]['nav']:.4f}")}
