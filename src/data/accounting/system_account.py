"""系统子账(Jazz 12-04:主账户里他在主动交易 —— 「留在主账户,系统按固定额度下单」;12-03 入的 $1,567「是主动交易的本金」)。

## 为什么

主账户是 HL 统一账户:系统的腿(SPYX / XAUT0 现货、X1V 现货、R-v2 永续)和 Jazz 的手动单(12-01 起,IONQ、MiniMax 超短)
共用同一笔 USDC。心跳看不到他的仓位(不在默认永续 dex 上),但 USDC 跟着他的盈亏走 ⇒ `live_account_daily` 的净值从 12-01 起
是「系统 + 手动」的混合(12-03 那天 +202%),而 `portfolio_targets.resolve_capital` 与主机的 R-v2 净值都按账户总额下单。

## 怎么记(写死)

- 分账日 `SPLIT_FROM` = 2026-12-01(心跳里 USDC 11-30 20:00 → 12-01 02:00 UTC 恒定 211.25,03:00 起开始无持仓地跳 = 手动交易开始)。
- **系统现金** = `BASE_CASH`(11-30 收盘那一刻的 USDC)+ 分账日之后系统自己的成交(`execution_intents` ⋈ `execution_outcomes`,
  只认系统的 live 袖子 `SYSTEM_SLEEVES`):现货买 −(名义 + 费)、卖 +(名义 − 费);永续按「买 = 付出名义」记现金、持仓按收盘盯市
  (等价于实现 + 浮动盈亏;资金费未计,写在 rule 里)+ 记给系统的出入金(今天没有;Jazz 说哪笔是系统的才记)。
- **系统代币** = 当天真钱快照(`live_account_daily.spot_usd`)里属于系统的现货代币(`SYSTEM_TOKENS`)的美元值;
  别的现货代币(手动买的)不计入,写进 note。
- 系统净值 = 现金 + 代币 + 永续盯市;`nav` 从分账前一天真钱的 nav 接着乘(业绩记录不断);手动部分 = 账户净值 − 系统净值(只记录)。
- 读不到当天的真钱快照 ⇒ 那天不写(读不到 ≠ 0);写过的日子不改(前向记录)。

## 搬进子账户之后(Jazz 12-04「我现在已经开了 sub account 了(to-infininity),可以把实盘策略在那里跑了」)

真钱快照那天的心跳是子账户(`live_account_daily.subaccount = true`)⇒ **整个子账户就是系统**:净值 = 子账户净值,
现金 / 代币 / 永续浮动直接取快照,手动部分不再在这里(主账户 = Jazz 自己的,配 `HL_SPEC_ADDRESS` 后记在 spec_account)。
- 换账户那天:转进子账户的系统资产是**搬家**,不算出入金;但**现金多转 / 少转的那一截是系统资本的加减**
  (12-04 实测:转了 USDC 351,系统现金是 211.25 ⇒ +139.75 记作系统资本;代币 SPYX / XAUT0 数量一个不差)。
  出入金 = (子账户净值 − 代币) − (前一天系统现金 + 永续盯市);收益偏离超过 5% ⇒ note 写「代币少转 / 多转了,核一下」。
- 子账户是标准模式(`default`,不是统一账户)时,永续账户里的钱不在现货 USDC 里 —— `live_account` 已把永续账户净值算进净值。
- 之后:子账户的出入金(快照的 `flows_usd`)就是系统资本的变化,`flows_usd` 列记下来,resolve_capital 据此判断要不要再平衡。

判活:`select d, equity_usd, nav, manual_equity_usd, note from system_account_daily order by d desc limit 3`。
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Optional

TABLE = "system_account_daily"
WRITES_TABLES = (TABLE,)
WRITES_COLUMNS = {"system_account_daily": ("d", "cash_usd", "tokens_usd", "perp_mark_usd", "equity_usd", "nav", "ret",
                                           "account_equity_usd", "manual_equity_usd", "n_fills", "note", "rule", "written_at",
                                           "flows_usd", "source")}
#: 换账户那天系统收益偏离超过这个数 ⇒ 转进来的与系统子账对不上,写进 note
SWITCH_TOL = 0.05
SPLIT_FROM = "2026-12-01"
BASE_D = "2026-11-30"
BASE_CASH = 211.25195972
#: 11-30 的真钱快照净值(USDC 211.25 + SPYX + XAUT0)= 系统子账的起点;子账读不到时 resolve_capital 用它
BASE_EQUITY = 459.7852
SYSTEM_TOKENS = ("SPYX", "XAUT0", "UBTC", "UETH", "BTC", "ETH")
SYSTEM_SLEEVES = {"t25_legs_live": "spot", "x1v_spot": "spot", "r_v2_live": "perp"}
#: 记给系统的出入金(d → 美元;正 = 入)。Jazz 12-04:12-03 的 $1,567 是手动交易的本金,不记在这里。
SYSTEM_FLOWS: dict[str, float] = {}
RULE = ("system_account_v1:现金 = 11-30 的 USDC 211.25 + 分账后系统袖子的成交;代币 = 快照里系统的现货代币;永续盯收盘、资金费未计;"
        "手动 = 账户 − 系统(Jazz 12-04)")


def cash_after(fills: list[dict], base_cash: float = BASE_CASH) -> tuple[float, dict[str, float], int]:
    """纯函数。系统成交(已按时间截到当天)→ (现金, 永续净持仓 {币: 数量}, 成交笔数)。
    fill = {sleeve, symbol, side, notional, qty, fee};不认的袖子不计。"""
    cash, pos, n = float(base_cash), {}, 0
    for f in fills:
        kind = SYSTEM_SLEEVES.get(str(f.get("sleeve")))
        if kind is None:
            continue
        notional, fee = float(f.get("notional") or 0.0), float(f.get("fee") or 0.0)
        buy = str(f.get("side")).lower() in ("buy", "b", "long")
        cash += (-notional if buy else notional) - fee
        if kind == "perp":
            qty = float(f.get("qty") or 0.0)
            pos[f["symbol"]] = pos.get(f["symbol"], 0.0) + (qty if buy else -qty)
        n += 1
    return cash, {k: v for k, v in pos.items() if abs(v) > 1e-12}, n


def day_row(d: str, live: dict, cash: float, perp_pos: dict[str, float], closes: dict[str, float],
            prev: Optional[dict], n_fills: int, flows: float = 0.0) -> Optional[dict]:
    """纯函数。当天的真钱快照行 + 系统现金 / 永续 → 系统子账一行;快照读不到 ⇒ None。"""
    if not live or live.get("equity_usd") is None:
        return None
    spot = live.get("spot_usd") or {}
    tokens = {k: float(v) for k, v in spot.items() if k in SYSTEM_TOKENS and v is not None}
    other = sorted(k for k in spot if k not in SYSTEM_TOKENS)
    notes = [f"不计入系统的现货代币:{', '.join(other)}"] if other else []
    mark, unpriced = 0.0, []
    for coin, q in perp_pos.items():
        px = closes.get(coin)
        if px is None:
            unpriced.append(coin)
        else:
            mark += q * px
    if unpriced:
        notes.append(f"系统永续读不到收盘:{', '.join(unpriced)} —— 这一天不写")
        return None
    equity = cash + sum(tokens.values()) + mark
    nav = ret = None
    if prev and prev.get("nav") is not None and prev.get("equity_usd"):
        ret = (equity - flows) / float(prev["equity_usd"]) - 1
        nav = float(prev["nav"]) * (1 + ret)
    acct = float(live["equity_usd"])
    return {"d": d, "cash_usd": round(cash, 4), "tokens_usd": {k: round(v, 4) for k, v in tokens.items()},
            "perp_mark_usd": round(mark, 4), "equity_usd": round(equity, 4),
            "nav": None if nav is None else round(nav, 8), "ret": None if ret is None else round(ret, 8),
            "account_equity_usd": round(acct, 4), "manual_equity_usd": round(acct - equity, 4), "n_fills": n_fills,
            "note": "; ".join(notes) or None, "rule": RULE}


def sub_row(d: str, live: dict, prev: Optional[dict], first_day: bool) -> Optional[dict]:
    """纯函数(搬进子账户之后):整个子账户就是系统。first_day = 换账户那天(转入算系统搬家,不算出入金)。"""
    if not live or live.get("equity_usd") is None:
        return None
    equity = float(live["equity_usd"])
    flows = 0.0 if first_day else float(live.get("flows_usd") or 0.0)
    notes = []
    tokens_now = sum(float(v) for v in (live.get("spot_usd") or {}).values() if v is not None)
    if first_day and prev and prev.get("cash_usd") is not None:
        # 12-04 实测:Jazz 转进子账户的 USDC($351)多于系统现金($211.25),代币一个不差 ⇒ 现金那一截的差是新加的系统资本,
        # 不是收益。搬家那天没有系统成交,所以「子账户里代币以外的钱 − 系统原来的现金」就是这笔出入金(负 = 少转了)。
        flows = (equity - tokens_now) - (float(prev["cash_usd"]) + float(prev.get("perp_mark_usd") or 0.0))
        if abs(flows) >= 1.0:
            notes.append(f"搬家时转进来的现金比系统现金{'多' if flows > 0 else '少'} {abs(flows):.2f} ⇒ 记作系统资本{'加' if flows > 0 else '减'}")
    if live.get("flows_usd") is None and not first_day:
        notes.append("子账户出入金读不到 —— 收益不算")
    nav = ret = None
    if prev and prev.get("nav") is not None and prev.get("equity_usd") and (first_day or live.get("flows_usd") is not None):
        ret = (equity - flows) / float(prev["equity_usd"]) - 1
        nav = float(prev["nav"]) * (1 + ret)
        if first_day and abs(ret) > SWITCH_TOL:
            notes.append(f"换账户那天收益 {ret:+.1%}:转进子账户的代币与系统子账对不上(少转或多转了代币),核一下")
    if first_day:
        notes.append("这天起系统在子账户里跑:整个子账户 = 系统;转进来的系统资产是搬家,不算出入金")
    return {"d": d, "cash_usd": round(equity - tokens_now, 4), "tokens_usd": live.get("spot_usd") or {},
            "perp_mark_usd": 0.0, "equity_usd": round(equity, 4),
            "nav": None if nav is None else round(nav, 8), "ret": None if ret is None else round(ret, 8),
            "account_equity_usd": round(equity, 4), "manual_equity_usd": None, "n_fills": 0,
            "note": "; ".join(notes) or None, "rule": RULE, "flows_usd": round(flows, 4), "source": "subaccount"}


async def run_once(now: Optional[dt.datetime] = None) -> dict[str, Any]:
    from src.api.store import supabase_upsert_table
    from src.data.style.header import _read_all
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    lives = await _read_all("live_account_daily", {"select": "d,equity_usd,usdc,spot_usd,perp_upnl,flows_usd,nav,subaccount",
                                                   "d": f"gte.{BASE_D}", "order": "d.asc"})
    done = {str(r["d"])[:10]: r for r in await _read_all(TABLE, {"select": "d,equity_usd,nav,cash_usd,perp_mark_usd", "order": "d.asc"})}
    base = next((r for r in lives if str(r["d"])[:10] == BASE_D), None)
    if base is None:
        return {"ok": False, "why": f"真钱快照 {BASE_D} 读不到 —— 系统子账没有起点"}
    intents = await _read_all("execution_intents", {"select": "intent_id,ts_decision,symbol,side,sleeve",
                                                    "ts_decision": f"gte.{SPLIT_FROM}T00:00:00Z",
                                                    "sleeve": f"in.({','.join(SYSTEM_SLEEVES)})", "order": "ts_decision.asc"})
    outs = {}
    if intents:
        ids = ",".join(i["intent_id"] for i in intents)
        outs = {o["intent_id"]: o for o in await _read_all("execution_outcomes", {
            "select": "intent_id,status,filled_notional_usd,avg_fill_price,fee_usd,ts_resolved", "intent_id": f"in.({ids})"})}
    fills = []
    for i in intents:
        o = outs.get(i["intent_id"]) or {}
        if o.get("status") not in ("filled", "partial") or not o.get("filled_notional_usd"):
            continue
        px = float(o.get("avg_fill_price") or 0.0)
        fills.append({"ts": str(o.get("ts_resolved") or i["ts_decision"]), "sleeve": i["sleeve"], "symbol": i["symbol"],
                      "side": i["side"], "notional": float(o["filled_notional_usd"]), "fee": float(o.get("fee_usd") or 0.0),
                      "qty": (float(o["filled_notional_usd"]) / px) if px else 0.0})
    prev = {"d": BASE_D, "equity_usd": float(base["equity_usd"]), "nav": base.get("nav")}
    rows, flows_cum = [], 0.0
    for lv in lives:
        d = str(lv["d"])[:10]
        if d < SPLIT_FROM:
            continue
        if d in done:
            prev = {**done[d], "d": d}
            continue
        if lv.get("subaccount"):
            was_sub = any(x.get("subaccount") for x in lives if str(x["d"])[:10] < d)
            row = sub_row(d, lv, prev, first_day=not was_sub)
            if row is None:
                break
            rows.append({**row, "written_at": now.isoformat()})
            prev = row
            continue
        end = (dt.date.fromisoformat(d) + dt.timedelta(days=1)).isoformat()
        flows = float(SYSTEM_FLOWS.get(d, 0.0))
        flows_cum += flows
        cash, pos, n = cash_after([f for f in fills if f["ts"] < end])
        closes = {}
        if pos:
            bars = await _read_all("ohlcv_daily", {"select": "symbol,close", "source": "eq.binance_hist", "trade_date": f"eq.{d}",
                                                   "symbol": f"in.({','.join(pos)})"})
            closes = {b["symbol"]: float(b["close"]) for b in bars if b.get("close")}
        row = day_row(d, lv, cash + flows_cum, pos, closes, prev, n, flows)
        if row is None:
            break                                              # 读不到 ⇒ 这天和之后都等下一轮(nav 不能跳过一天接着乘)
        rows.append({**row, "written_at": now.isoformat(), "flows_usd": round(flows, 4), "source": "main_split"})
        prev = row
    if rows:
        cols = WRITES_COLUMNS[TABLE]
        rows = [{c: r.get(c) for c in cols} for r in rows]                # 一批里键必须一致(PGRST102)
        w = await supabase_upsert_table(TABLE, rows, on_conflict="d")
        if not w.ok:
            return {"ok": False, "why": f"写 {TABLE} 失败:{(w.why or '')[:200]}"}
    last = prev
    return {"ok": True, "written": len(rows), "last_d": last.get("d"), "equity_usd": last.get("equity_usd"),
            "manual_equity_usd": rows[-1]["manual_equity_usd"] if rows else None, "n_system_fills": len(fills)}


async def latest_equity(before_d: str) -> Optional[dict]:
    """resolve_capital 用:d 之前最近一行系统子账,带最近两行里的系统出入金(读不到 ⇒ None,调用方决定怎么办)。"""
    from src.data.style.header import _read_all
    rows = await _read_all(TABLE, {"select": "d,equity_usd,flows_usd", "d": f"lt.{before_d}", "order": "d.desc", "limit": "2"})
    if not rows:
        return None
    return {**rows[0], "recent_flows": [(str(r["d"])[:10], float(r.get("flows_usd") or 0.0)) for r in rows]}


async def system_rows(start: Optional[str] = None, cols: tuple[str, ...] = ("d", "nav")) -> list[dict]:
    """系统业绩的唯一读法(12-05:公开的真钱线、周信、决策记录、投机仓对照都从这里取):分账日之前 = 真钱快照
    (`live_account_daily`),之后 = 系统子账(nav 接着乘,不含 Jazz 的手动交易与他的本金)。`cols` 两张表都要有。"""
    from src.data.style.header import _read_all
    q = {"select": ",".join(cols), "order": "d.asc"} | ({"d": f"gte.{start}"} if start else {})
    live = [r for r in await _read_all("live_account_daily", q) if str(r["d"])[:10] <= BASE_D]
    sys_rows = await _read_all(TABLE, {**q, "d": f"gte.{max(start or SPLIT_FROM, SPLIT_FROM)}"})
    return [{**{c: r.get(c) for c in cols}, "d": str(r["d"])[:10]} for r in live + sys_rows]


async def system_nav_rows(start: Optional[str] = None) -> list[dict]:
    """`system_rows` 只取 nav;nav 为空的那天不给。"""
    return [{"d": r["d"], "nav": float(r["nav"])} for r in await system_rows(start) if r.get("nav") is not None]
