"""状态跳档(台账 S-974;12-07,Seth · 高维线;Jazz「回到高维,继续往前做,超级长任务加快」)—— 高维场移动得多快、哪几维在动。

## 为什么

12-03 → 05 三天 −28%,四个天气标签输出常数(TIGHTENING 185 天里 163 天);`cycle_vector` 的 shift(离过去 90 → 30 天质心多远)
只从 0.655 分位走到 0.729,恶化分差 0.014 没过 −0.5。那一层是为 ⓪ 的**周期拐点**设计的:九个分量都是 30 天量,结构上慢 —— 对的。
缺的是**快的那一层**:场在剧烈移动的那一刻,系统里没有一个量会说出来。这里就是那一层。**地震仪,不是天气预报**:只说「场在动、
哪几维在动、动的是因还是反射」,不判方向、不进规则、不动钱、不进风险台。

## 定义(S-974 写死;换任何一样 = 新登记)

- 场 = 融合特征表 `feature_matrix_daily` 的 53 个键(`fused_knn.KEYS` 去掉 3 个 `cycle:*` 派生键),按下面的表分成**因子空间**(29)与**反射子空间**(24)。
- 键 k、跨度 h ∈ {1, 5, 20} 天:Δ = x_t − x_{t−h}(两天都有值);z = Δ / sd(k, h),sd 用**严格更早**的同跨度变化(Welford,≥ 365 个),截 ±8。
- 速度 v_h = √(均值 z²);某子空间 ≥ 70% 的键有 z 才算。分位 p_h = v_h 在自己**严格更早**历史里的分位(≥ 365 个)。
- 状态:p5 ≥ 0.95 = `jolt`(剧烈)· ≥ 0.80 = `moving`(在动)· 其余 = `calm`(平静)。另记 5 天跨度 |z| 最大的 5 个键。
- 事件:三个子空间的状态换档;四条读数的过线(资金费正负、稳定币 30 日流入流出、主动买盘过半、面板 200 日线 —— 最后一条只是红旗,不是机会)。

## 写入 `state_shift_daily`

首轮把历史整段算出来,记 `basis = replay`(事后算的,不是当时的读数);之后每天只写最新一天、写一次(`forward`,不回头改)。
最新一天的键覆盖 < 90% 时等到 d + 1 12:00 UTC 再写(别的源晚到);过了点有多少写多少。判活:
`select d, state, p5, pc5, pr5, basis from state_shift_daily order by d desc limit 3`。
"""
from __future__ import annotations

import bisect
import datetime as dt
import math
from typing import Any, Iterable, Mapping, Optional

TABLE = "state_shift_daily"
WRITES_TABLES = (TABLE,)
WRITES_COLUMNS = {"state_shift_daily": ("d", "state", "cause_state", "reflect_state", "v5", "p5", "pc5", "pr5", "n_keys", "speeds", "movers",
                          "events", "basis", "code_ref", "computed_at")}
LOOP_NAME = "_state_shift_loop"
CODE_REF = "state_shift v1 (S-974: 53 keys, h 1/5/20, PIT Welford on h-day changes, z cap 8, share 0.7, jolt 0.95 / moving 0.80)"

#: 场的键:融合表的 56 个冻结键去掉 3 个 cycle:* 派生键(它们是别的键算出来的,留着会重复计数)
from src.data.state.fused_knn import KEYS as _FUSED  # noqa: E402  —— 一处冻结,两处读

KEYS: tuple[str, ...] = tuple(k for k in _FUSED if not k.startswith("cycle:"))
CAUSE: frozenset[str] = frozenset({
    "chain:dex_to_total_vol", "channel:rwa_30d", "channel:tokenized_30d", "funding_7d_ann_binance", "macro:epu", "macro:gpr",
    "macro:gpr_act", "macro:gpr_threat", "pol:conflict", "pol:sanctions", "pol:trade_war", "pos:alt_crowd_median_ln",
    "pos:alt_smart_minus_crowd_median", "pos:alt_taker_median_ln", "pos:btc_crowd_ln", "pos:btc_smart_minus_crowd",
    "pos:btc_top_pos_ln", "stable_supply_30d", "stable:DAI_30d", "stable:USDC_30d", "stable:USDT_30d", "stablechain:arbitrum_30d",
    "stablechain:bsc_30d", "stablechain:ethereum_30d", "stablechain:solana_30d", "stablechain:tron_30d", "taker_buy_share_30d",
    "venue:coinbase_share_spot30", "venue:korea_share_spot30"})
REFLECT: frozenset[str] = frozenset(KEYS) - CAUSE
SPACES: tuple[tuple[str, tuple[str, ...]], ...] = (("all", KEYS), ("cause", tuple(k for k in KEYS if k in CAUSE)),
                                                    ("reflect", tuple(k for k in KEYS if k in REFLECT)))
H = (1, 5, 20)
MIN_HIST = 365
ZCAP = 8.0
MIN_SHARE = 0.7
JOLT, MOVING = 0.95, 0.80
TOP_N = 5
#: 12-08(S-974 补注):12-07 的「因子维剧烈」有 58% 的速度平方来自一维(一个坏的 GDELT 值,+8.0z)。
#: 速度的平方里最大一维的占比 ≥ 这个数 ⇒ 读数与提醒都写明「是一个维度推出来的」—— 只描述,不改档。
TOP1_WARN = 1 / 3
#: 最新一天的键覆盖低于这个比例 ⇒ 等到 d + 1 12:00 UTC 再写
COVER_OK = 0.9
WAIT_UNTIL_H = 12
#: 写得晚于收盘后 36 小时的那一天记 replay(不是当时的读数)
FORWARD_WITHIN_H = 36

LABEL: dict[str, tuple[str, str]] = {
    "chain:dex_to_total_vol": ("DEX share of trading volume", "DEX 成交占比"),
    "channel:rwa_30d": ("Tokenised real-world assets, 30-day change", "RWA 渠道 30 日变化"),
    "channel:tokenized_30d": ("Tokenised-asset channel, 30-day change", "代币化渠道 30 日变化"),
    "funding_7d_ann_binance": ("Perp funding, 7-day annualised", "永续资金费 7 日年化"),
    "macro:epu": ("Economic policy uncertainty", "经济政策不确定性"),
    "macro:gpr": ("Geopolitical risk", "地缘风险"),
    "macro:gpr_act": ("Geopolitical risk, acts", "地缘风险(行动)"),
    "macro:gpr_threat": ("Geopolitical risk, threats", "地缘风险(威胁)"),
    "pol:conflict": ("Conflict intensity", "冲突强度"),
    "pol:sanctions": ("Sanctions intensity", "制裁强度"),
    "pol:trade_war": ("Trade-war intensity", "贸易战强度"),
    "pos:alt_crowd_median_ln": ("Alt crowd positioning", "山寨散户持仓倾向"),
    "pos:alt_smart_minus_crowd_median": ("Alt large traders minus crowd", "山寨大户减散户"),
    "pos:alt_taker_median_ln": ("Alt taker flow", "山寨主动成交流向"),
    "pos:btc_crowd_ln": ("BTC crowd positioning", "BTC 散户持仓倾向"),
    "pos:btc_smart_minus_crowd": ("BTC large traders minus crowd", "BTC 大户减散户"),
    "pos:btc_top_pos_ln": ("BTC top-trader positioning", "BTC 大户持仓倾向"),
    "stable_supply_30d": ("Stablecoin supply, 30 days", "稳定币供应 30 日"),
    "stable:DAI_30d": ("DAI supply, 30 days", "DAI 供应 30 日"),
    "stable:USDC_30d": ("USDC supply, 30 days", "USDC 供应 30 日"),
    "stable:USDT_30d": ("USDT supply, 30 days", "USDT 供应 30 日"),
    "stablechain:arbitrum_30d": ("Stablecoins on Arbitrum, 30 days", "Arbitrum 上的稳定币 30 日"),
    "stablechain:bsc_30d": ("Stablecoins on BSC, 30 days", "BSC 上的稳定币 30 日"),
    "stablechain:ethereum_30d": ("Stablecoins on Ethereum, 30 days", "以太坊上的稳定币 30 日"),
    "stablechain:solana_30d": ("Stablecoins on Solana, 30 days", "Solana 上的稳定币 30 日"),
    "stablechain:tron_30d": ("Stablecoins on Tron, 30 days", "Tron 上的稳定币 30 日"),
    "taker_buy_share_30d": ("Taker demand share, 30 days", "主动买盘占比 30 日"),
    "venue:coinbase_share_spot30": ("Coinbase share of spot volume", "Coinbase 现货成交占比"),
    "venue:korea_share_spot30": ("Korean venues' share of spot volume", "韩国交易所现货成交占比"),
    "breadth_above_ma50": ("Share of names above their 50-day average", "50 日线上方的币占比"),
    "chain:dex_30v30": ("DEX volume, 30 days on prior 30", "DEX 成交 30 日对前 30 日"),
    "chain:fees_30v30": ("On-chain fees, 30 days on prior 30", "链上手续费 30 日对前 30 日"),
    "chain:tvl_30d": ("DeFi value locked, 30 days", "DeFi 锁仓 30 日"),
    "dist_200": ("Distance from the 200-day average", "离 200 日线"),
    "dvol:btc_pct_1y": ("BTC implied volatility, 1-year percentile", "BTC 隐含波动 1 年分位"),
    "macro:fng": ("Fear and greed index", "恐惧贪婪指数"),
    "mom_20": ("Momentum, 20 days", "20 日动量"),
    "mom_60": ("Momentum, 60 days", "60 日动量"),
    "mom_200": ("Momentum, 200 days", "200 日动量"),
    "spy_ret_21": ("S&P 500, 21 days", "标普 500 21 日"),
    "style_rel_majors_30d": ("Alts against majors, 30 days", "山寨对大币 30 日"),
    "style:ai_rel30": ("AI tokens against the market, 30 days", "AI 板块相对 30 日"),
    "style:app_eq_minus_cap_30": ("Apps, equal- minus cap-weighted, 30 days", "应用层等权减市值加权 30 日"),
    "style:app_rel30": ("Application tokens against the market, 30 days", "应用层相对 30 日"),
    "style:defi_rel30": ("DeFi against the market, 30 days", "DeFi 相对 30 日"),
    "style:infra_tokenization_rel30": ("Tokenisation infrastructure against the market, 30 days", "代币化基础设施相对 30 日"),
    "style:meme_rel30": ("Memes against the market, 30 days", "Meme 相对 30 日"),
    "style:second_l1_l2_rel30": ("Second-tier L1/L2 against the market, 30 days", "二线 L1 / L2 相对 30 日"),
    "style:top_l1_rel30": ("Top L1s against the market, 30 days", "头部 L1 相对 30 日"),
    "vol_30": ("Realised volatility, 30 days", "30 日实现波动"),
    "vol_pct_3y": ("Volatility, 3-year percentile", "波动 3 年分位"),
    "vratio_30_180": ("Volatility ratio, 30 on 180 days", "波动比 30 / 180 日"),
    "xasset:btc_qqq_corr60": ("BTC and Nasdaq correlation, 60 days", "BTC 与纳指 60 日相关"),
}

#: 过线事件:键 → (线, 跌破那一侧的话, 站上那一侧的话)。200 日线那条只是红旗(DESIGN_KERNEL 第 5 条)。
CROSSINGS: dict[str, tuple[float, tuple[str, str], tuple[str, str]]] = {
    "funding_7d_ann_binance": (0.0, ("Perp funding turned negative", "永续资金费转负"),
                               ("Perp funding turned positive", "永续资金费转正")),
    "stable_supply_30d": (0.0, ("Stablecoin supply turned to a 30-day outflow", "稳定币 30 日供应转为流出"),
                          ("Stablecoin supply turned to a 30-day inflow", "稳定币 30 日供应转为流入")),
    "taker_buy_share_30d": (0.5, ("Taker demand share fell below half", "主动买盘占比跌破一半"),
                            ("Taker demand share rose above half", "主动买盘占比回到一半以上")),
    "dist_200": (0.0, ("The crypto panel fell below its 200-day average (red flag on; a warning, not a signal)",
                       "加密面板跌破 200 日线(红旗亮;只是风险提示)"),
                 ("The crypto panel moved back above its 200-day average (red flag off)", "加密面板站回 200 日线(红旗灭)")),
}
STATE_WORDS = {"calm": ("calm", "平静"), "moving": ("moving", "在动"), "jolt": ("jolting", "剧烈")}
SPACE_WORDS = {"all": ("The whole field", "整个场"), "cause": ("The cause dimensions", "因子维"),
               "reflect": ("The reflection dimensions", "反射维")}


def _num(v: Any) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def state_of(p: Optional[float]) -> Optional[str]:
    if p is None:
        return None
    return "jolt" if p >= JOLT else ("moving" if p >= MOVING else "calm")


def shift_series(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """纯函数。`feature_matrix_daily` 的行(d, f)→ 每天一条读数。只用当天及以前的数据:当天的变化先打分、再进统计;
    速度先算分位、再进历史。缺的键不填 0。"""
    rows = sorted(({"d": str(r["d"])[:10], "f": r.get("f") or {}} for r in rows), key=lambda r: r["d"])
    idx = {r["d"]: i for i, r in enumerate(rows)}
    vals = [{k: _num(r["f"].get(k)) for k in KEYS} for r in rows]
    stats: dict[tuple[str, int], list[float]] = {(k, h): [0, 0.0, 0.0] for k in KEYS for h in H}
    hist: dict[tuple[str, int], list[float]] = {(s, h): [] for s, _ in SPACES for h in H}
    out: list[dict[str, Any]] = []
    for i, r in enumerate(rows):
        d = r["d"]
        day = dt.date.fromisoformat(d)
        z: dict[int, dict[str, float]] = {h: {} for h in H}
        for h in H:
            j = idx.get((day - dt.timedelta(days=h)).isoformat())
            if j is None:
                continue
            for k in KEYS:
                x, x0 = vals[i][k], vals[j][k]
                if x is None or x0 is None:
                    continue
                delta = x - x0
                st = stats[(k, h)]
                n, mu, m2 = st
                if n >= MIN_HIST and n > 1:
                    sd = math.sqrt(m2 / (n - 1))
                    if sd > 0:
                        z[h][k] = max(-ZCAP, min(ZCAP, delta / sd))
                n += 1                                     # 当天的变化在打完当天的分之后才进统计
                d1 = delta - mu
                mu += d1 / n
                m2 += d1 * (delta - mu)
                st[0], st[1], st[2] = n, mu, m2
        rec: dict[str, Any] = {"d": d, "speeds": {}}
        for h in H:
            for space, keys in SPACES:
                zs = [z[h][k] for k in keys if k in z[h]]
                v = math.sqrt(sum(q * q for q in zs) / len(zs)) if zs and len(zs) >= MIN_SHARE * len(keys) else None
                past = hist[(space, h)]
                p = (bisect.bisect_left(past, v) / len(past)) if v is not None and len(past) >= MIN_HIST else None
                if v is not None:
                    bisect.insort(past, v)                 # 当天的速度在算完当天的分位之后才进历史
                rec["speeds"][f"{space}_{h}"] = {"v": None if v is None else round(v, 4),
                                                 "p": None if p is None else round(p, 4)}
                if h == 5 and v is not None:               # 12-08:只描述,不改档 —— 速度的平方里最大的一维占多少
                    ss_ = sum(q * q for q in zs)
                    kk = max((k for k in keys if k in z[h]), key=lambda k: z[h][k] * z[h][k])
                    rec["speeds"][f"{space}_{h}"].update({"top1": round(z[h][kk] ** 2 / ss_, 3) if ss_ > 0 else None,
                                                          "top1_key": kk})
        sp = rec["speeds"]
        rec["v5"], rec["p5"] = sp["all_5"]["v"], sp["all_5"]["p"]
        rec["pc5"], rec["pr5"] = sp["cause_5"]["p"], sp["reflect_5"]["p"]
        rec["state"], rec["cause_state"], rec["reflect_state"] = state_of(rec["p5"]), state_of(rec["pc5"]), state_of(rec["pr5"])
        rec["n_keys"] = len(z[5])
        top = sorted(z[5].items(), key=lambda kv: -abs(kv[1]))[:TOP_N]
        rec["movers"] = [{"key": k, "z": round(q, 2), "kind": "cause" if k in CAUSE else "reflection",
                          "en": LABEL.get(k, (k, k))[0], "zh": LABEL.get(k, (k, k))[1]} for k, q in top]
        out.append(rec)
    _attach_events(out, rows, vals)
    return out


def _attach_events(out: list[dict[str, Any]], rows: list[dict], vals: list[dict[str, Optional[float]]]) -> None:
    """纯函数(就地):每天发生的换档与过线。前一天读不到 ⇒ 不算换档(不把「读不到」当成一次移动)。"""
    for i, rec in enumerate(out):
        ev: list[dict[str, Any]] = []
        if i > 0:
            prev = out[i - 1]
            for space, key in (("all", "state"), ("cause", "cause_state"), ("reflect", "reflect_state")):
                a, b = prev.get(key), rec.get(key)
                if a and b and a != b:
                    who = SPACE_WORDS[space]
                    ev.append({"kind": "state", "space": space, "from": a, "to": b,
                               "en": f"{who[0]} went from {STATE_WORDS[a][0]} to {STATE_WORDS[b][0]}",
                               "zh": f"{who[1]}从「{STATE_WORDS[a][1]}」到「{STATE_WORDS[b][1]}」"})
            for k, (line, below, above) in CROSSINGS.items():
                x0, x1 = vals[i - 1].get(k), vals[i].get(k)
                if x0 is None or x1 is None:
                    continue
                if x0 >= line > x1:
                    ev.append({"kind": "crossing", "key": k, "side": "below", "cause": k in CAUSE, "en": below[0], "zh": below[1]})
                elif x0 < line <= x1:
                    ev.append({"kind": "crossing", "key": k, "side": "above", "cause": k in CAUSE, "en": above[0], "zh": above[1]})
        rec["events"] = ev


def case_block(rows: list[Mapping[str, Any]], today: dt.date, max_age_d: int = 3) -> dict[str, Any]:
    """纯函数。`state_shift_daily` 最近几天的行 → ⓪ 案卷的 `movement` 段。最新一行比 today 早 max_age_d 天以上 ⇒ 读不到。"""
    rows = sorted(rows, key=lambda r: str(r["d"]))
    if not rows:
        return {"state": None, "note": "状态跳档还没有读数(state_shift_daily 空)"}
    last = rows[-1]
    d = str(last["d"])[:10]
    if (today - dt.date.fromisoformat(d)).days > max_age_d:
        return {"state": None, "d": d, "note": f"最新读数停在 {d}"}
    sp = last.get("speeds") or {}
    week = [e | {"d": str(r["d"])[:10]} for r in rows if (dt.date.fromisoformat(d) - dt.date.fromisoformat(str(r["d"])[:10])).days <= 6
            for e in (r.get("events") or [])]
    return {
        "state": last.get("state"), "d": d, "basis": last.get("basis"),
        "pct": {"1d": (sp.get("all_1") or {}).get("p"), "5d": last.get("p5"), "20d": (sp.get("all_20") or {}).get("p")},
        "cause": {"state": last.get("cause_state"), "pct_5d": last.get("pc5")},
        "reflection": {"state": last.get("reflect_state"), "pct_5d": last.get("pr5")},
        "movers": list(last.get("movers") or []),
        "events_7d": week[-12:],
        "note": ("How fast the high-dimensional field is moving: each of 53 readings' 5-day change against its own history, "
                 "combined; pct = where today's speed sits in its own history (0.95+ = jolting, 0.80+ = moving). Cause and "
                 "reflection dimensions are shown apart. A seismograph, not a forecast: it says the field moved and which "
                 "dimensions moved, not which way to lean (ledger S-974)."),
    }


def rows_to_write(series: list[dict[str, Any]], have_last: Optional[str], now: dt.datetime) -> tuple[list[dict], Optional[str]]:
    """纯函数。要写的行与一句「为什么现在不写」。首轮(have_last None)写整段;之后只写 have_last 之后的日子。
    最新一天覆盖不够且没过 d + 1 12:00 UTC ⇒ 先不写它(返回原因)。"""
    todo = [r for r in series if r.get("v5") is not None or r.get("speeds", {}).get("all_1", {}).get("v") is not None]
    if have_last:
        todo = [r for r in todo if r["d"] > have_last]
    if not todo:
        return [], None
    last = todo[-1]
    deadline = dt.datetime.combine(dt.date.fromisoformat(last["d"]) + dt.timedelta(days=1), dt.time(WAIT_UNTIL_H),
                                   tzinfo=dt.timezone.utc)
    why = None
    if last["n_keys"] < COVER_OK * len(KEYS) and now < deadline:
        why = f"{last['d']} 只有 {last['n_keys']}/{len(KEYS)} 个键,等到 {deadline:%m-%d %H:%M} UTC"
        todo = todo[:-1]
    stamp = now.astimezone(dt.timezone.utc).isoformat()
    out = []
    for r in todo:
        closed = dt.datetime.combine(dt.date.fromisoformat(r["d"]) + dt.timedelta(days=1), dt.time(0), tzinfo=dt.timezone.utc)
        basis = "forward" if have_last and (now - closed) <= dt.timedelta(hours=FORWARD_WITHIN_H) else "replay"
        out.append({"d": r["d"], "state": r["state"], "cause_state": r["cause_state"], "reflect_state": r["reflect_state"],
                    "v5": r["v5"], "p5": r["p5"], "pc5": r["pc5"], "pr5": r["pr5"], "n_keys": r["n_keys"],
                    "speeds": r["speeds"], "movers": r["movers"], "events": r["events"], "basis": basis,
                    "code_ref": CODE_REF, "computed_at": stamp})
    return out, why


async def run_once(now: Optional[dt.datetime] = None) -> dict[str, Any]:
    """读整张融合表(2019 起,约 2,900 行),算出整条序列(在线程里,不占事件循环),写还没写过的日子。"""
    import asyncio

    from src.api.store import supabase_upsert_table
    from src.data.style.header import _read_all
    now = now or dt.datetime.now(dt.timezone.utc)
    have = await _read_all(TABLE, {"select": "d", "order": "d.desc", "limit": "1"})
    have_last = str(have[0]["d"])[:10] if have else None
    last = await _read_all("feature_matrix_daily", {"select": "d", "order": "d.desc", "limit": "1"})
    if not last:
        return {"ok": False, "why": "feature_matrix_daily 读不到"}
    if have_last and str(last[0]["d"])[:10] <= have_last:
        return {"ok": True, "status": "already_done", "why": f"已写到 {have_last}", "d": have_last}
    fm = await _read_all("feature_matrix_daily", {"select": "d,f", "d": "gte.2019-01-01", "order": "d.asc"})
    series = await asyncio.to_thread(shift_series, fm)
    rows, wait = rows_to_write(series, have_last, now)
    if not rows:
        return {"ok": True, "status": "waiting" if wait else "nothing_new", "why": wait or "没有新的一天", "d": have_last}
    for i in range(0, len(rows), 500):
        w = await supabase_upsert_table(TABLE, rows[i:i + 500], on_conflict="d")
        if not w.ok:
            return {"ok": False, "why": f"写 {TABLE} 失败:{(w.why or '')[:200]}"}
    top = rows[-1]
    return {"ok": True, "d": top["d"], "written": len(rows), "state": top["state"], "p5": top["p5"], "pc5": top["pc5"],
            "pr5": top["pr5"], "basis": top["basis"], "waiting": wait}
