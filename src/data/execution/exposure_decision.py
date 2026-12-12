"""③ 每天一个带概率的决定(Jazz 11-03「先 2 再 3」)—— 规则给敞口,基率给情景,台账给分数。

## 为什么

FoF 的 LP 买的不是 α,是「什么时候减」。我们的 ③ 现在只有一条趋势规则(X1V),它给出 0 / 1,不解释、不打分。
这里不改规则(规则 = 零假设,冻结;改只经预注册),加三样东西:
1. **把今天的决定写成一行**:规则的敞口、输入(趋势 / 宏观状态 / 资金费 / OI / 广度 / 强平地图冲击 / 近 7 天事件)、
   一段合规的人话;
2. **给决定配情景概率** —— 不是模型猜,是**基率**:历史上「同一个趋势符号 × 同一个宏观状态」的日子,之后 30 天 BTC
   落在 < −10% / ±10% / > +10% 的频率(同桶 n < 60 ⇒ 退回无条件频率并标明);
3. **三条情景当天写进 `scenario_ledger`**(作者 seth:exposure,`close:BTC`,结算日 d+30),到期按 Brier 结算。
   **90 天后看:它的 Brier 比无条件基率好不好 —— 不好就是装饰,摘掉。**(S-709)

**分歧标记**:规则满仓而基率 P(< −10%) ≥ 40%,或规则空仓而 P(> +10%) ≥ 40% ⇒ `flag = 规则与基率分歧` —— 这是偏离框架
(overlays)的候选输入,**不自动动钱**,Jazz 看。

表 `exposure_decision_daily`(d 主键):每天 UTC 收盘齐了之后一行;发一条到 feed 群(同一个 chat)。
判活:`select d, rule_exposure, probs, flag from exposure_decision_daily order by d desc limit 3`。
"""
from __future__ import annotations

import datetime as dt
import html
import os
from typing import Any, Optional

TABLE = "exposure_decision_daily"
WRITES_TABLES = (TABLE,)
WRITES_COLUMNS = {"exposure_decision_daily": ("d", "sleeve", "rule_exposure", "mult_arm", "mult_m", "inputs", "bucket", "probs",
                                              "n_bucket", "flag", "rationale", "scenario_ids", "posted_at", "code_ref")}
CODE_REF = "exposure_decision v1.4 (12-07: 第 5 步开后报风险台的敞口,X1V 记在 inputs.x1v_exposure;11-13 背景栏照旧)"
AUTHOR = "seth:exposure"
SLEEVE = "crypto_core"
HORIZON_D = 30
BAND = 0.10
MIN_BUCKET_N = 60
DISAGREE_P = 0.40
REGIMES = ("RISK_ON", "RISK_OFF", "NEUTRAL", "EASING", "TIGHTENING", "STAGFLATION")
FEATURES = ("mom_200", "dist_200", "funding_7d_ann", "oi_chg_30d", "breadth_above_ma50") + tuple(f"regime_share_30d:{r}" for r in REGIMES)
MULT_ARM = "mult_v2_c1"
HIST_KEY = "exposure:base_rates"
VEC_KEY = "exposure:state_vectors"
AUTHOR_KNN = "seth:exposure-knn"
KNN_K = 150                 # 最相似的 150 个历史交易日(`market_state_vectors` 24 维 z 分数,按时点)
KNN_EXCLUDE_DAYS = 31       # 最近 31 天不算近邻(它们的 30 日结果还没出来)


def _f(x: Any) -> Optional[float]:
    try:
        v = None if x is None else float(x)
    except (TypeError, ValueError):
        return None
    return v if v is None or v == v else None


def bucket_of(state: dict) -> str:
    """纯函数。趋势符号 × 30 日里占比最高的宏观状态 → 'up|TIGHTENING' 这类桶名;缺 mom_200 ⇒ 'unknown'。"""
    m = _f(state.get("mom_200"))
    if m is None:
        return "unknown"
    shares = {r: _f(state.get(f"regime_share_30d:{r}")) or 0.0 for r in REGIMES}
    reg = max(shares.items(), key=lambda kv: kv[1])[0] if any(shares.values()) else "NEUTRAL"
    return f"{'up' if m >= 0 else 'down'}|{reg}"


def outcome_bin(ret: float) -> str:
    return "down" if ret < -BAND else ("up" if ret > BAND else "flat")


def forward_returns(closes: dict[str, float], horizon: int = HORIZON_D) -> dict[str, float]:
    """纯函数。{d: close} → {d: close(d+h)/close(d) − 1},按日历日找 d+h(没有那天就不算)。"""
    out = {}
    for d, c in closes.items():
        try:
            d2 = (dt.date.fromisoformat(d) + dt.timedelta(days=horizon)).isoformat()
        except ValueError:
            continue
        c2 = closes.get(d2)
        if c and c2:
            out[d] = c2 / c - 1.0
    return out


SHRINK_K = 5.0            # 伪「独立段」数:同桶样本是 30 日重叠窗口,n=70 天 ≈ 2 段独立观察,不能当 70 个样本用


def base_rates(buckets: dict[str, str], fwd: dict[str, float], today_bucket: str) -> tuple[dict[str, float], int, str]:
    """纯函数。buckets = {d: 桶名}。→ (概率 {down, flat, up}, 同桶样本天数, 用的桶)。
    同桶频率按有效样本 n/30 向无条件频率收缩(k = SHRINK_K);同桶天数 < MIN_BUCKET_N ⇒ 直接无条件('all')。
    实测 11-03:历史 2,833 天里 2,404 天宏观状态是 RISK_ON;down|TIGHTENING 只有 70 天 ≈ 2 段,原始频率 P(跌) = 0 —— 不收缩就是在装。"""
    counts = {"down": 0, "flat": 0, "up": 0}
    allc = {"down": 0, "flat": 0, "up": 0}
    for d, r in fwd.items():
        b = outcome_bin(r)
        allc[b] += 1
        if buckets.get(d) == today_bucket:
            counts[b] += 1
    n = sum(counts.values())
    tot_all = sum(allc.values()) or 1
    p_all = {k: v / tot_all for k, v in allc.items()}
    if n < MIN_BUCKET_N:
        return {k: round(v, 3) for k, v in p_all.items()}, tot_all, "all"
    n_eff = n / HORIZON_D
    p_b = {k: v / n for k, v in counts.items()}
    probs = {k: (n_eff * p_b[k] + SHRINK_K * p_all[k]) / (n_eff + SHRINK_K) for k in counts}
    tot = sum(probs.values()) or 1
    return {k: round(v / tot, 3) for k, v in probs.items()}, n, today_bucket


def knn_rates(vectors: dict[str, list[float]], fwd: dict[str, float], today_vec: list[float], k: int = KNN_K) -> tuple[dict[str, float], int, int]:
    """纯函数。近邻基率(S-709 第二臂「AI 情景分析」的最朴素形态):与今天状态向量欧氏距离最近的 k 个历史日,
    它们之后 30 日 BTC 三档频率,按**独立段数**(相邻近邻日期相差 ≥ 30 天才算新段)向无条件频率收缩。
    → (概率, 近邻数, 段数)。向量维度不一致或样本不够 ⇒ 无条件。"""
    allc = {"down": 0, "flat": 0, "up": 0}
    for r in fwd.values():
        allc[outcome_bin(r)] += 1
    tot_all = sum(allc.values()) or 1
    p_all = {kk: v / tot_all for kk, v in allc.items()}
    dim = len(today_vec)
    cand = []
    for d, v in vectors.items():
        if d not in fwd or len(v) != dim:
            continue
        try:
            dist = sum((float(a) - float(b)) ** 2 for a, b in zip(v, today_vec)) ** 0.5
        except (TypeError, ValueError):
            continue
        cand.append((dist, d))
    if len(cand) < k:
        return {kk: round(v, 3) for kk, v in p_all.items()}, 0, 0
    near = sorted(cand)[:k]
    counts = {"down": 0, "flat": 0, "up": 0}
    for _, d in near:
        counts[outcome_bin(fwd[d])] += 1
    dates = sorted(dt.date.fromisoformat(d) for _, d in near)
    segs, last = 0, None
    for d in dates:
        if last is None or (d - last).days >= HORIZON_D:
            segs += 1
        last = d
    p_k = {kk: v / k for kk, v in counts.items()}
    probs = {kk: (segs * p_k[kk] + SHRINK_K * p_all[kk]) / (segs + SHRINK_K) for kk in counts}
    tot = sum(probs.values()) or 1
    return {kk: round(v / tot, 3) for kk, v in probs.items()}, k, segs


def rule_exposure(plan: dict) -> Optional[float]:
    """X1V 计划 → 加密腿敞口(0..1):目标权重之和。计划没齐 ⇒ None。"""
    if not plan or not plan.get("ok"):
        return None
    return round(float(sum(_f(w) or 0.0 for w in (plan.get("targets") or {}).values())), 4)


def flag_for(exposure: Optional[float], probs: dict[str, float]) -> Optional[str]:
    if exposure is None:
        return "规则没有给出敞口(收盘没齐)"
    if exposure >= 0.5 and probs.get("down", 0) >= DISAGREE_P:
        return f"规则与基率分歧:规则在场({exposure:g}),基率 P(30 日 < −10%) = {probs['down']:.0%}"
    if exposure < 0.5 and probs.get("up", 0) >= DISAGREE_P:
        return f"规则与基率分歧:规则离场({exposure:g}),基率 P(30 日 > +10%) = {probs['up']:.0%}"
    return None


def rationale(d: str, exposure: Optional[float], bucket: str, probs: dict, n: int, used: str, inputs: dict, flag: Optional[str]) -> str:
    """合规的人话:描述规则与历史频率,不建议任何人做任何事。"""
    trend, _, reg = bucket.partition("|")
    exp_txt = "收盘没齐,规则未给出" if exposure is None else f"{exposure:.0%}"
    ev = inputs.get("events_7d") or {}
    g = lambda k: (_f(inputs.get(k)) or 0.0) * 100   # noqa: E731
    rule = inputs.get("rule_name") or "X1V 趋势规则"
    parts = [f"③ 加密腿敞口 {exp_txt}({rule},{d} 收盘)。",
             f"状态:面板 200 日动量 {g('mom_200'):+.1f}%,30 日宏观状态以 {reg} 为主;"
             f"资金费年化 {g('funding_7d_ann'):.1f}%,30 日 OI {g('oi_chg_30d'):+.0f}%,站上 50 日均线的成员 {g('breadth_above_ma50'):.0f}%。"]
    if inputs.get("cycle_phase"):
        parts.append(f"⓪ 周期向量:{'转向相' if inputs['cycle_phase'] == 'turning' else '正常相'}"
                     f"(恶化 {_f(inputs.get('cycle_deterioration')) or 0:+.2f},搬家分位 {(_f(inputs.get('cycle_shift_pct')) or 0):.0%};只记不动钱)。")
    dv, dvp = _f(inputs.get("dvol_btc")), _f(inputs.get("dvol_btc_pct_1y"))
    if dv is not None:
        parts.append(f"隐含波动率 DVOL {dv:.0f}" + (f"(一年分位 {dvp:.0%})" if dvp is not None else "") + "。")
    jz = _f(inputs.get("joint_z"))
    if jz is not None:
        parts.append(f"联合模型 v2(S-741,59 维):今天的读数相对它自己近 90 次的位置 z = {jz:+.2f}"
                     + (f"({inputs['joint_d']})" if inputs.get("joint_d") else "")
                     + "。研究口径过了预注册,实盘口径(每天重训)复核时置换分位与按月 t 未过,独立复算未完成 —— 只作参考,不进规则。")
    sell, buy = _f(inputs.get("liq_sell_5pct")), _f(inputs.get("liq_buy_15pct"))
    if sell is not None or buy is not None:
        parts.append("强平地图(头部账户对永续 ±2% 深度):"
                     + (f"跌 5% 被迫卖出 {sell:.1f} 倍" if sell is not None else "")
                     + (";" if sell is not None and buy is not None else "")
                     + (f"涨 15% 被迫买入 {buy:.1f} 倍" if buy is not None else "") + "。")
    if ev:
        parts.append("近 7 天事件:" + "、".join(f"{k} {v}" for k, v in ev.items()) + "。")
    parts.append(f"历史基率({'同状态' if used != 'all' else '无条件'},n = {n}):之后 30 日 BTC 跌超 10% {probs['down']:.0%} / "
                 f"±10% 内 {probs['flat']:.0%} / 涨超 10% {probs['up']:.0%}。")
    # 12-11(Jazz 定,台账 S-1001 / S-1003 / T-488):近邻基率与融合近邻基率**不再印进贴文**。六年回放里它们在方向上
    # 没有比上面那句历史基率多说任何可测的东西;印出来等于暗示它有。各臂照旧算、照旧进 inputs 与情景台账,到期照旧记分。
    parts.append("这些命题已写进情景台账,到期公开结算;每种基率各记各的分。")
    if flag:
        parts.append("⚑ " + flag + "(规则不变;偏离只经预注册与编号)。")
    return " ".join(parts)


def scenario_entries(d: str, close: float, probs: dict[str, float], prefix: str = "X") -> list[dict]:
    h = (dt.date.fromisoformat(d) + dt.timedelta(days=HORIZON_D)).isoformat()
    lo, hi = round(close * (1 - BAND), 2), round(close * (1 + BAND), 2)
    base = {"scenario": f"③ 日决定 {d}" + ("(近邻臂)" if prefix != "X" else ""), "variable": "close:BTC", "horizon_d": h}
    return [{**base, "id": f"{prefix}-{d}-down", "statement": f"BTC {h} 收盘 < {lo}(较 {d} 跌超 10%)", "op": "lt", "hi": lo, "prob": probs["down"]},
            {**base, "id": f"{prefix}-{d}-flat", "statement": f"BTC {h} 收盘在 {lo}–{hi}(±10% 内)", "op": "between", "lo": lo, "hi": hi, "prob": probs["flat"]},
            {**base, "id": f"{prefix}-{d}-up", "statement": f"BTC {h} 收盘 > {hi}(较 {d} 涨超 10%)", "op": "gt", "lo": hi, "prob": probs["up"]}]


def post_text(row: dict) -> str:
    txt = html.escape(row["rationale"])
    return (f"<b>③ 每日决定 · {row['d']}</b>\n\n{txt}\n\n"
            "<i>这是对我们自己组合规则与历史频率的描述,不是对任何人的建议。</i>")


async def _history() -> tuple[dict[str, str], dict[str, float]]:
    """历史桶(按 d → 'up|RISK_OFF')与 BTC 收盘(按 d);一天内缓存在 Redis(只存桶名,不存 3 万个特征值)。"""
    from src.api.store import redis_get_key_status, redis_set_key
    from src.data.style.header import _read_all
    cached, _st = await redis_get_key_status(HIST_KEY)
    if cached and cached.get("buckets") and cached.get("closes"):
        return cached["buckets"], cached["closes"]
    rows = await _read_all("state_daily", {"select": "d,feature,value", "entity": "eq.panel",
                                           "feature": f"in.({','.join(FEATURES)})", "order": "d.asc,feature.asc"})
    states: dict[str, dict] = {}
    for r in rows:
        states.setdefault(str(r["d"])[:10], {})[r["feature"]] = _f(r.get("value"))
    buckets = {d: bucket_of(st) for d, st in states.items()}
    px = await _read_all("ohlcv_daily", {"select": "trade_date,close", "symbol": "eq.BTC", "source": "eq.binance_hist",
                                         "order": "trade_date.asc"})
    closes = {str(r["trade_date"])[:10]: float(r["close"]) for r in px if _f(r.get("close"))}
    await redis_set_key(HIST_KEY, {"buckets": buckets, "closes": closes}, ttl=20 * 3600)
    return buckets, closes


#: 旧近邻臂(K / K7,作者 `seth:exposure-knn`)的尺钉在资金费进表之前的样子:第 11、12 位(funding_mean / funding_disp)恒为 0。
#: 12-11 Jazz 定资金费进状态向量(G)。这条臂从 11-07 起的前向记录一直在这把尺上,表多了两维不等于它换了尺;
#: 带资金费的读法在另外两条臂上(`ruler_knn` 的 M / R,它们的记录按 `code_ref` 分段)。
LEGACY_ZERO_IDX = (11, 12)


def legacy_ruler(v: list[float]) -> list[float]:
    """纯函数。把向量摆回旧近邻臂的尺:资金费两位置 0,其余原样。幂等。"""
    return [0.0 if i in LEGACY_ZERO_IDX else x for i, x in enumerate(v)]


def parse_vec(v) -> list[float]:
    """纯函数。pgvector 经 PostgREST 回来是字符串 "[0.1,0.2,…]",不是列表。
    11-03 → 11-05 近邻臂每天都在这里抛 ValueError(逐字符 float('[')),knn_n = 0,情景台账里的「近邻臂」三天都退回了无条件频率。"""
    if isinstance(v, str):
        import json
        try:
            v = json.loads(v)
        except ValueError:
            return []
    try:
        return [round(float(x), 4) for x in (v or [])]
    except (TypeError, ValueError):
        return []


async def _vectors() -> dict[str, list[float]]:
    """`market_state_vectors` 的 24 维 z 分数(按 d);一天内缓存在 Redis(2,500 × 24 个数)。"""
    from src.api.store import redis_get_key_status, redis_set_key
    from src.data.style.header import _read_all
    cached, _st = await redis_get_key_status(VEC_KEY)
    if cached and cached.get("vectors"):
        return {k: legacy_ruler(v) for k, v in cached["vectors"].items()}
    rows = await _read_all("market_state_vectors", {"select": "d,vec", "order": "d.asc"})
    vectors = {str(r["d"])[:10]: parse_vec(r.get("vec")) for r in rows if r.get("vec")}
    vectors = {k: legacy_ruler(v) for k, v in vectors.items() if v}
    await redis_set_key(VEC_KEY, {"vectors": vectors}, ttl=20 * 3600)
    return vectors


async def _today_state(d: str) -> dict:
    from src.data.style.header import _read_all
    rows = await _read_all("state_daily", {"select": "feature,value", "entity": "eq.panel", "d": f"eq.{d}",
                                           "feature": f"in.({','.join(FEATURES)})"})
    return {r["feature"]: _f(r.get("value")) for r in rows}


async def _liq_shock() -> dict[str, Optional[float]]:
    """强平地图:跌 5% 时被迫卖出 / 涨 15% 时被迫买入,各对永续 ±2% 深度的最大倍数(BTC / ETH 里取大)。
    11-03 第一张图:头部账户的多头没有强平价(低杠杆),空头的强平价在上方 10–20% —— 风险在挤空那一侧,只报下跌那半边会漏掉它。"""
    try:
        from src.data.market.liq_map import latest_view
        v = await latest_view()
        sh = v.get("shocks") or []
        sell = [s["sell_vs_bid_depth"] for s in sh if s.get("shock") == 0.05 and s.get("sell_vs_bid_depth") is not None]
        buy = [s["buy_vs_ask_depth"] for s in sh if s.get("shock") == 0.15 and s.get("buy_vs_ask_depth") is not None]
        return {"sell_5pct": round(max(sell), 2) if sell else None, "buy_15pct": round(max(buy), 2) if buy else None}
    except Exception:                                                     # noqa: BLE001
        return {"sell_5pct": None, "buy_15pct": None}


async def _events_7d(d: str) -> dict[str, int]:
    from src.data.style.header import _read_all
    since = (dt.date.fromisoformat(d) - dt.timedelta(days=7)).isoformat()
    try:
        rows = await _read_all("events", {"select": "kind", "ts": f"gte.{since}", "kind": "in.(listing,delisting,perp_delisting)"})
    except Exception:                                                     # noqa: BLE001
        return {}
    out: dict[str, int] = {}
    for r in rows:
        out[r["kind"]] = out.get(r["kind"], 0) + 1
    return out


async def run_once(now: Optional[dt.datetime] = None) -> dict[str, Any]:
    from src.api.notify import notify_telegram, telegram_configured
    from src.api.store import supabase_upsert_table
    from src.data.evaluation.scenario_ledger import submit
    from src.data.execution.host_plan import plan_core
    from src.data.ops.news_feed import resolve_feed_chat
    from src.data.style.header import _read_all
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    d = (now.date() - dt.timedelta(days=1)).isoformat()
    have = await _read_all(TABLE, {"select": "d,posted_at", "d": f"eq.{d}", "limit": "1"})
    if have:
        if have[0].get("posted_at") or not telegram_configured():
            return {"ok": True, "status": "already_done", "why": f"{d} 已有决定"}
        return await _post_late(d, now)                                   # S-1004:写了没发出去的那一条,每小时再试
    buckets, closes = await _history()
    today = await _today_state(d)
    if d not in closes:
        closes = dict(closes)
        px = await _read_all("ohlcv_daily", {"select": "close", "symbol": "eq.BTC", "source": "eq.binance_hist", "trade_date": f"eq.{d}", "limit": "1"})
        if px and _f(px[0].get("close")):
            closes[d] = float(px[0]["close"])
    if not today or d not in closes:
        return {"ok": True, "status": "skipped", "why": f"{d} 的状态 / 收盘还没齐(state {bool(today)}, close {d in closes})"}
    plan = await plan_core(d)
    exposure = rule_exposure(plan)
    rule_name, rule_why, x1v_exposure = "X1V 趋势规则", None, None
    from src.data.execution import desk_follow as _df
    if _df.enabled():                     # 12-07 第 5 步开:真钱加密腿跟风险台,这里报的也是它(X1V 的数留在 x1v_exposure)
        try:
            desk_row, call_state, _mc, ck = await _df.load_inputs(d, now.date())
            e, rule_why = _df.exposure_today(desk_row, call_state, ck)
            if e is not None:
                x1v_exposure, exposure, rule_name = exposure, e, "中心风险台(第 5 步;没有生效判断时清单当默认)"
        except Exception:                                                     # noqa: BLE001 —— 读不到 ⇒ 照旧报 X1V,写明
            rule_why = "风险台读不到 —— 这一行报的是 X1V"
    bucket = bucket_of(today)
    fwd = forward_returns({k: v for k, v in closes.items() if k < d})
    probs, n, used = base_rates(buckets, fwd, bucket)
    p_unc, n_unc, _ = base_rates({}, fwd, "__none__")          # 无条件频率存下来:S-709 的对照组不用事后重算
    mult = await _read_all("multiplier_daily", {"select": "m", "arm": f"eq.{MULT_ARM}", "d": f"eq.{d}", "limit": "1"})
    inputs = {k: today.get(k) for k in ("mom_200", "dist_200", "funding_7d_ann", "oi_chg_30d", "breadth_above_ma50")}
    inputs.update({f"liq_{k}": v for k, v in (await _liq_shock()).items()})
    try:
        from src.data.state.cycle_vector import latest as _cycle
        cy = await _cycle()
        inputs["cycle_phase"], inputs["cycle_deterioration"], inputs["cycle_shift_pct"] = cy.get("phase"), cy.get("deterioration"), cy.get("shift_pct")
        inputs["cycle_d"] = str(cy.get("d") or "")[:10] or None
    except Exception:                                                     # noqa: BLE001
        inputs["cycle_phase"] = None
    try:
        from src.data.market.deribit_vol import latest as _dvol
        dv = await _dvol("BTC")
        inputs["dvol_btc"], inputs["dvol_btc_pct_1y"] = dv.get("dvol"), dv.get("pct_1y")
    except Exception:                                                     # noqa: BLE001 —— 波动率读不到不挡决定
        inputs["dvol_btc"], inputs["dvol_btc_pct_1y"] = None, None
    try:
        from src.data.state.joint_forecast import latest as _joint
        jz = await _joint()                                               # S-741 ✅ · Jazz 11-06「yes」:只作描述,不进规则、不动钱
        inputs["joint_z"], inputs["joint_d"] = jz.get("z"), (str(jz.get("d") or "")[:10] or None)
    except Exception:                                                     # noqa: BLE001
        inputs["joint_z"], inputs["joint_d"] = None, None
    inputs["events_7d"] = await _events_7d(d)
    inputs["rule_name"], inputs["rule_why"] = rule_name, rule_why
    if rule_name != "X1V 趋势规则":
        inputs["x1v_exposure"] = x1v_exposure
    inputs["btc_close"] = closes[d]
    inputs["probs_uncond"], inputs["n_uncond"], inputs["bucket_today"] = p_unc, n_unc, bucket
    try:
        vectors = await _vectors()
        cutoff = (dt.date.fromisoformat(d) - dt.timedelta(days=KNN_EXCLUDE_DAYS)).isoformat()
        # 11-04:d 的状态向量在 d+1 08:00 UTC 才算出来,而决定在 02:00 发 ⇒ 用 ≤ d 最近 3 天内的那条(多半是 d−1),写明用了哪天
        vd = max((k2 for k2 in vectors if k2 <= d and (dt.date.fromisoformat(d) - dt.date.fromisoformat(k2)).days <= 3), default=None)
        inputs["knn_vector_d"] = vd
        pk, kn, segs = knn_rates({k2: v for k2, v in vectors.items() if k2 <= cutoff}, fwd, vectors[vd]) if vd else ({}, 0, 0)
    except Exception as e:                                                # noqa: BLE001 —— 近邻臂读不到不挡主臂
        pk, kn, segs = {}, 0, 0
        inputs["knn_error"] = f"{type(e).__name__}: {str(e)[:120]}"
    inputs["probs_knn"], inputs["knn_n"], inputs["knn_segments"] = (pk or None), kn, segs
    try:                                                                  # 11-05:第三条描述臂 —— 最近 60 天的路径像历史哪段(window_vectors);只报不动钱
        from src.data.state.window_vectors import load_vectors as _wv, window_rates as _wr
        wv = await _wv()
        wd = max((k2 for k2 in wv if k2 <= d and (dt.date.fromisoformat(d) - dt.date.fromisoformat(k2)).days <= 3), default=None)
        wr = _wr(wv, fwd, wv[wd], d) if wd else {"probs": None, "n": 0, "segments": 0, "matches": []}
        inputs["window_vector_d"], inputs["probs_window"], inputs["window_n"], inputs["window_segments"], inputs["window_matches"] = \
            wd, (wr["probs"] if wr["n"] else None), wr["n"], wr["segments"], wr["matches"]
    except Exception as e:                                                # noqa: BLE001
        inputs["probs_window"], inputs["window_error"] = None, f"{type(e).__name__}: {str(e)[:120]}"
    try:                                                                  # 11-06:第四条描述臂 —— 融合特征表(56 维、按时点 z)上的近邻;只报不动钱(S-745)
        from src.data.state.fused_knn import load_vectors as _fv, rates as _fr
        fr = _fr(await _fv(), fwd, d)
        inputs["probs_knn_fused"], inputs["knn_fused_n"], inputs["knn_fused_segments"], inputs["knn_fused_d"] = \
            fr["probs"], fr["n"], fr["segments"], fr["vector_d"]
        if fr.get("why"):
            inputs["knn_fused_error"] = fr["why"]
    except Exception as e:                                                # noqa: BLE001
        inputs["probs_knn_fused"], inputs["knn_fused_error"] = None, f"{type(e).__name__}: {str(e)[:120]}"
    rk_subs: list = []
    try:                                                                  # 12-10(S-1001):三把尺 × 两种期限的前向对照 —— 只记不动;旧近邻臂的 30 天命题原样,贴文一个字不加
        from src.data.state import ruler_knn as _rk
        rk = await _rk.daily(d, closes, await _vectors(), k=KNN_K, shrink_k=SHRINK_K, exclude_days=KNN_EXCLUDE_DAYS)
        inputs["rulers"] = rk
        rk_subs = _rk.submissions(d, closes[d], rk["arms"])
    except Exception as e:                                                # noqa: BLE001 —— 对照臂读不到不挡决定
        inputs["rulers"] = {"error": f"{type(e).__name__}: {str(e)[:120]}"}
    try:                                                                  # 11-13(S-844 / S-848):背景栏 —— 边际流动性 · 减半相位与估值 · 信用;只描述,规则与概率都不读它
        from src.data.execution.dossier_context import context as _ctx
        inputs["context"] = await _ctx(d)
    except Exception as e:                                                # noqa: BLE001 —— 背景读不到不挡决定
        inputs["context"] = {"error": f"{type(e).__name__}: {str(e)[:120]}"}
    flag = flag_for(exposure, probs)
    text = rationale(d, exposure, bucket, probs, n, used, inputs, flag)
    sub = await submit(scenario_entries(d, closes[d], probs), AUTHOR, now)
    ids = list(sub.get("ids") or [])
    if pk and kn:
        sub2 = await submit(scenario_entries(d, closes[d], pk, prefix="K"), AUTHOR_KNN, now)
        ids += list(sub2.get("ids") or [])
    pf = inputs.get("probs_knn_fused")
    if pf:
        from src.data.state.fused_knn import AUTHOR as AUTHOR_KNN_FUSED
        sub3 = await submit(scenario_entries(d, closes[d], pf, prefix="F"), AUTHOR_KNN_FUSED, now)
        ids += list(sub3.get("ids") or [])
    rk_ids: list[str] = []
    for _author, _entries in rk_subs:                                     # S-1001:对照臂的命题 —— 写不进去不挡决定;id 记在 inputs 里,不进 scenario_ids
        try:
            _s = await submit(_entries, _author, now)
            rk_ids += list(_s.get("ids") or []) if _s.get("ok") else []
            if not _s.get("ok"):
                inputs["rulers"].setdefault("submit_problems", {})[_author] = str(_s.get("why"))[:160]
        except Exception as e:                                            # noqa: BLE001
            inputs["rulers"].setdefault("submit_problems", {})[_author] = f"{type(e).__name__}: {str(e)[:120]}"
    if rk_subs:
        inputs["rulers"]["ids"] = rk_ids
    row = {"d": d, "sleeve": SLEEVE, "rule_exposure": exposure, "mult_arm": MULT_ARM, "mult_m": _f(mult[0].get("m")) if mult else None,
           "inputs": inputs, "bucket": used, "probs": probs, "n_bucket": n, "flag": flag, "rationale": text, "scenario_ids": ids,
           "posted_at": None, "code_ref": CODE_REF}
    chat, _why = await resolve_feed_chat()
    if chat and telegram_configured() and await notify_telegram(post_text(row), chat_id=chat, parse_mode="HTML"):
        row["posted_at"] = now.isoformat()
    w = await supabase_upsert_table(TABLE, [row], on_conflict="d")
    if not w:
        return {"ok": False, "why": f"写 {TABLE} 失败:{(getattr(w, 'why', '') or '')[:200]}"}
    return with_post_status(
        {"ok": True, "d": d, "exposure": exposure, "bucket": used, "probs": probs, "n": n, "flag": flag,
         "scenarios": len(ids), "scenario_why": None if sub.get("ok") else sub.get("why"), "posted": bool(row["posted_at"]),
         "why": f"{d} 敞口 {exposure} · {used} n={n} · {probs}" + (f" · ⚑ {flag}" if flag else "")},
        configured=telegram_configured(), posted=bool(row["posted_at"]), chat=chat, why=_why)


def with_post_status(res: dict, *, configured: bool, posted: bool, chat: str, why: str) -> dict:
    """纯函数(S-1004)。token 配了而这条决定没发出去 ⇒ 结果不是 ok(决定本身已经写了)。没配 token = 干跑,照旧 ok。"""
    if not configured or posted:
        return res
    reason = "决定已写,没发出去 —— " + (f"群找不到:{why}" if not chat else "发送失败")
    return {**res, "ok": False, "status": "unposted", "why": reason}


async def _post_late(d: str, now: dt.datetime) -> dict[str, Any]:
    """S-1004:d 那一行写了、`posted_at` 是空的、token 又配着 ⇒ 再找一次群,找到就把同一段文字补发并记下时间。
    只补**当天这一条**(`run_once` 只看昨天那一行);更早没发的不在这里补。"""
    from src.api.notify import notify_telegram
    from src.api.store import supabase_upsert_table
    from src.data.ops.news_feed import resolve_feed_chat
    from src.data.style.header import _read_all
    chat, why = await resolve_feed_chat()
    if not chat:
        return {"ok": False, "status": "unposted", "d": d, "posted": False, "why": f"{d} 的决定写了,没发出去 —— 群找不到:{why}"}
    rows = await _read_all(TABLE, {"select": "*", "d": f"eq.{d}", "limit": "1"})
    if not rows:
        return {"ok": False, "status": "unposted", "d": d, "posted": False, "why": f"{d} 那一行读不回来"}
    row = dict(rows[0])
    if not await notify_telegram(post_text(row), chat_id=chat, parse_mode="HTML"):
        return {"ok": False, "status": "unposted", "d": d, "posted": False, "why": f"{d} 的决定写了,发送失败"}
    row["posted_at"] = now.isoformat()
    if not await supabase_upsert_table(TABLE, [row], on_conflict="d"):
        return {"ok": False, "status": "unposted", "d": d, "posted": True, "why": f"{d} 发出去了,但 posted_at 没写回 —— 下一轮会重发一次"}
    return {"ok": True, "status": "posted_late", "d": d, "posted": True, "why": f"{d} 的决定补发了(→ {why})"}
