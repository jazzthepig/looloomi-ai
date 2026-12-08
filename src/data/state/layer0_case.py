"""⓪ 案卷(Jazz 12-01「我们聊天的思维路径直接按照 mcp 来运行」):⓪ 周期判断之前,系统交给人与 agent 的同一份读数。
思维路径的第 2 步(`docs/DESIGN_KERNEL.md`),由 `GET /api/v1/layer0` 与 MCP `cometcloud_get_layer0` 提供。

**只描述,不下结论、不进规则、不动钱。** 每个维度写明读数、它是哪一天的、读不到就说读不到(不是 0)。
维度(读因,不读均线;按时点):
- 流动性:稳定币 30 日供应变化(> 0 流入)· 主动买盘 30 日占比 · 美元净流动性(美联储资产 − TGA − 逆回购)近 91 天变化
- 杠杆与拥挤:永续资金费 7 日年化 · 未平仓 30 日变化
**200 日线只进 `red_flags`,不做状态**(Jazz 12-01:「200 日线是一个 red flag 线而不是机会线」;动量与机会回看 ≤ 60 天)。
- 加密内部风格:大币(PIT 风格指数 majors,市值加权)对山寨(top_l1、second_l1_l2 平均)近 91 天收益差
- 跨资产领先:① / 全球股票 / 黄金 近 91 天收益最高者
- 盯盘清单(S-928 D1,纸面 book `cis_default` 的最新周日行)
- 叙事(12-06):风险主题的标题按日计数、对此前 21 天的份额 z,暴增 = z ≥ 3 且 ≥ 5 条;每个主题标明读因还是读反射
  (`state/narrative_surge`;领先性未检验,S-970)
- 场的移动(12-07,S-974):53 个读数的 5 天变化对各自历史合成的速度分位、因子维 / 反射维分开、动得最多的五维、近 7 天的换档与过线
  (`state/state_shift`;地震仪,不是预报)
Jazz 自己的 ⓪ 判断不在这份公开读数里(内部接口另给)。
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Optional

LOOK_D = 91
MAX_AGE_D = 10


def ret_over(rows: list[tuple[str, float]], asof: str, look: int = LOOK_D) -> Optional[float]:
    """纯函数。rows = [(d, level)] 升序;asof 当天(或之前最近)对 look 天前(或之前最近)的收益;两头缺一头 ⇒ None。"""
    a = dt.date.fromisoformat(asof)
    past = (a - dt.timedelta(days=look)).isoformat()
    now_v = next((v for d, v in reversed(rows) if d <= asof), None)
    then_v = next((v for d, v in reversed(rows) if d <= past), None)
    if now_v is None or then_v is None or then_v == 0:
        return None
    return float(now_v) / float(then_v) - 1.0


def latest(rows: list[dict], key: str = "value") -> tuple[Optional[float], Optional[str]]:
    if not rows:
        return None, None
    r = max(rows, key=lambda x: x["d"])
    v = r.get(key)
    return (None if v is None else float(v)), r["d"]


def stale(d: Optional[str], today: dt.date) -> bool:
    return d is None or (today - dt.date.fromisoformat(d)).days > MAX_AGE_D


def case_file(state: dict[str, list[dict]], styles: dict[str, list[tuple[str, float]]],
              legs: dict[str, list[tuple[str, float]]], checklist: list[dict], today: dt.date,
              macro: Optional[dict[str, list[tuple[str, float]]]] = None) -> dict[str, Any]:
    """纯函数:把读到的行拼成案卷。"""
    out: dict[str, Any] = {"as_of": today.isoformat(), "missing": []}
    flags = []
    dist, d0 = latest(state.get("dist_200", []))
    if dist is not None and not stale(d0, today) and dist < 0:
        flags.append({"flag": "core_below_200d", "dist_200": dist, "d": d0, "note": "红旗:加密核心在 200 日线下 —— 风险提示,不是机会信号"})
    out["red_flags"] = flags
    st, d3 = latest(state.get("stable_supply_30d", []))
    tk, d4 = latest(state.get("taker_buy_share_30d", []))
    nl = macro.get("fed_net_liquidity", []) if macro else []
    nl_chg = ret_over(nl, nl[-1][0]) if nl else None
    out["liquidity"] = {"state": None if st is None or stale(d3, today) else ("inflow" if st > 0 else "outflow"),
                        "stable_supply_30d": st, "taker_buy_share_30d": tk, "usd_net_liquidity_91d": nl_chg,
                        "d": d3, "usd_net_liquidity_d": nl[-1][0] if nl else None}
    fu, d5 = latest(state.get("funding_7d_ann", []))
    oi, d6 = latest(state.get("oi_chg_30d", []))
    out["leverage"] = {"state": None if fu is None or stale(d5, today) else ("crowded_long" if fu > 0.15 else ("short_bias" if fu < 0 else "neutral")),
                       "funding_7d_ann": fu, "oi_chg_30d": oi, "d": d5,
                       "note": "crowded_long = 资金费年化 > 15%(多头在付高价维持杠杆);short_bias = 资金费为负"}
    asof = max((r[0] for rows in styles.values() for r in rows), default=None)
    if asof:
        maj = ret_over(styles.get("majors", []), asof)
        alts = [x for x in (ret_over(styles.get(k, []), asof) for k in ("top_l1", "second_l1_l2")) if x is not None]
        alt = sum(alts) / len(alts) if alts else None
        out["crypto_style"] = {"state": None if maj is None or alt is None else ("majors_lead" if maj > alt else "alts_lead"),
                               "majors_91d": maj, "alts_91d": alt, "d": asof}
    else:
        out["crypto_style"] = {"state": None}
    asof2 = min((rows[-1][0] for rows in legs.values() if rows), default=None)
    if asof2:
        rr = {k: ret_over(v, asof2) for k, v in legs.items()}
        ok = {k: v for k, v in rr.items() if v is not None}
        out["cross_asset"] = {"leader": max(ok, key=ok.get) if len(ok) == len(legs) else None, "ret_91d": rr, "d": asof2}
    else:
        out["cross_asset"] = {"leader": None}
    if checklist:
        cur = checklist[0]
        defend = float(cur.get("weight") or 0) == 0.0
        since = cur["as_of"]
        for r in checklist[1:]:
            if (float(r.get("weight") or 0) == 0.0) != defend:
                break
            since = r["as_of"]
        out["checklist"] = {"state": "defend" if defend else "hold", "since": since, "as_of": cur["as_of"], "readings": cur.get("note")}
    else:
        out["checklist"] = {"state": None, "note": "纸面 book cis_default 还没有首行(自 2026-11-30 收盘起记)"}
    for k in ("liquidity", "leverage", "crypto_style", "cross_asset", "checklist"):
        st_ = out[k].get("state", out[k].get("leader"))
        if st_ is None:
            out["missing"].append(k)
    return out


async def run(today: Optional[dt.date] = None) -> dict[str, Any]:
    from src.data.style.header import _read_all
    today = today or dt.datetime.now(dt.timezone.utc).date()
    since = (today - dt.timedelta(days=LOOK_D + 15)).isoformat()
    srows = await _read_all("state_daily", {"select": "d,feature,value", "entity": "eq.panel",
                                            "feature": "in.(stable_supply_30d,taker_buy_share_30d,funding_7d_ann,oi_chg_30d,dist_200)",
                                            "d": f"gte.{(today - dt.timedelta(days=20)).isoformat()}", "order": "d.asc"})
    state: dict[str, list[dict]] = {}
    for r in srows:
        state.setdefault(r["feature"], []).append(r)
    sty = await _read_all("style_index_pit_daily", {"select": "d,style,level", "weighting": "eq.cap", "dimension": "eq.tier",
                                                     "style": "in.(majors,top_l1,second_l1_l2)", "d": f"gte.{since}", "order": "d.asc"})
    styles: dict[str, list[tuple[str, float]]] = {}
    for r in sty:
        if r.get("level") is not None:
            styles.setdefault(r["style"], []).append((r["d"], float(r["level"])))
    core = await _read_all("multiplier_daily", {"select": "d,nav", "arm": "eq.core_u_replay", "d": f"gte.{since}", "order": "d.asc"})
    legs = {"crypto_core": [(r["d"], float(r["nav"])) for r in core if r.get("nav")]}
    for sym, k in (("ACWI", "global_equities"), ("XAUUSD", "gold")):
        rows = await _read_all("ohlcv_daily", {"select": "trade_date,close", "source": "eq.eodhd", "symbol": f"eq.{sym}",
                                               "trade_date": f"gte.{since}", "order": "trade_date.asc"})
        legs[k] = [(r["trade_date"], float(r["close"])) for r in rows if r.get("close")]
    ck = await _read_all("forward_book_holdings", {"select": "as_of,weight,note", "book": "eq.cis_default",
                                                   "arm": "eq.RB_CORE_CHK", "key": "eq.crypto_leg", "order": "as_of.desc", "limit": "12"})
    mrows = await _read_all("macro_daily", {"select": "d,value", "series": "eq.fed_net_liquidity", "d": f"gte.{since}", "order": "d.asc"})
    macro = {"fed_net_liquidity": [(r["d"], float(r["value"])) for r in mrows if r.get("value") is not None]}
    out = case_file(state, styles, legs, ck, today, macro)
    try:                                           # 叙事维:读不到只影响这一段,写进 missing
        from src.data.state.narrative_surge import TABLE as _NT, case_block
        nrows = await _read_all(_NT, {"select": "d,theme,kind,n,total,share,z,surge", "d": f"gte.{(today - dt.timedelta(days=3)).isoformat()}",
                                      "order": "d.desc"})
        out["narrative"] = case_block([{**r, "d": str(r["d"])[:10]} for r in nrows])
    except Exception as e:                         # noqa: BLE001
        out["narrative"] = {"state": None, "note": f"读不到:{type(e).__name__}"}
    if out["narrative"].get("state") is None:
        out["missing"].append("narrative")
    try:                                           # 状态跳档(S-974):场移动得多快、哪几维在动;读不到只影响这一段
        from src.data.state.state_shift import TABLE as _ST, case_block as _shift_block
        srows_ = await _read_all(_ST, {"select": "d,state,cause_state,reflect_state,p5,pc5,pr5,speeds,movers,events,basis",
                                       "d": f"gte.{(today - dt.timedelta(days=9)).isoformat()}", "order": "d.asc"})
        out["movement"] = _shift_block(srows_, today)
    except Exception as e:                         # noqa: BLE001
        out["movement"] = {"state": None, "note": f"读不到:{type(e).__name__}"}
    if out["movement"].get("state") is None:
        out["missing"].append("movement")
    out["how_to_read"] = ("⓪ 的案卷:系统交付读数,判断是人的;读因不读均线。liquidity = 稳定币 30 日供应流入 / 流出、主动买盘、美元净流动性近 91 天;"
                          "leverage = 资金费与未平仓(拥挤);red_flags = 只做风险提示的红旗(如加密核心跌破 200 日线),不是机会;"
                          "crypto_style = 大币 vs 山寨近 91 天;cross_asset = 加密核心 / 全球股票 / 黄金近 91 天谁领先;"
                          "checklist = 周线结构 × 稳定币的盯盘清单(条件成立 = 开始盯,不是下单);"
                          "narrative = 风险主题的标题暴增(cause = 读因,reflection = 价格的回声;只描述,领先性未检验);"
                          "movement = 高维场移动得多快(53 个读数的 5 天变化对各自历史合成的速度分位,0.95 以上 = 剧烈、0.80 以上 = 在动)、"
                          "动得最多的维度、近 7 天的换档与过线;因子维与反射维分开(地震仪,不是预报;S-974)。读不到的维度列在 missing,不是 0。")
    out["compliance"] = "Positioning language only; descriptive readings, not investment advice."
    return out
