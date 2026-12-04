"""组合层(SPINE 第 7b 段,docs/PORTFOLIO_LAYER_DESIGN.md)—— 灵活组合 T25 的真钱目标表。

## Jazz 10-29 拍板(docs/DECISIONS.md)

- T25 真钱**起始 600 USDC**;权重同纸面 `flex_x1v:T25`(加密 X1V 30 / 股票 30 / 黄金 20 / 现金 20,
  `forward_books.FLEX_X1V_ARMS` 是唯一出处,这里不抄数字)。
- 黄金腿 = **XAUT**;股票腿 = SPYX(xStocks,Solana;T-210,方向采用);现金 = USDC 底仓 + USDY 收益腿。
- **R-v2 风险预算 ≤ 总资本 30%**:落成「R-v2 的名义合计 ≤ 账户净值 × 30%」,**单票风险不变**(账户净值 × 0.5%)。
  另一种读法(R-v2 只按 30% 的钱算净值)实测不可行:2024-06 起 433 张信号票,止损中位 17.7%(2.5 × ATR14),
  按 $189 算单票风险 $0.95 ⇒ 只有 4.4% 的票够得上 HL 最小名义额 $10;按账户净值算 99.5% 都够。
- 再平衡:21 个交易日,或任一腿偏离目标 > 5 个百分点,先到为准。

## 这张表是什么

`portfolio_targets_daily`:每天一份目标(每条腿的权重、美元额度、用什么、在哪、现在能不能执行、为什么)。
**写一次不改**(前向记录的纪律)。执行器今天读的是同一个函数算出的数(`plan_fields`,随 /internal/executor/plan 下发):
- X1V 的记账净值上限 = 加密腿的美元额度(30% × 600 = $180)—— 不加这一条,X1V 开仓时会把整个账户的 USDC 买成 BTC / ETH;
- R-v2 的名义合计上限 = 账户净值 × 40%(11-05 夜起;此前 30%)。上限只在建仓那一刻判(T-251),持仓中可以漂过。

## 还没建的腿

股票 / 黄金 / USDY 要第二个执行器(链上钱包,P3 / P4)。在那之前这几条腿的额度**以 USDC 留在 HL 账户**,
表里 `executable = false` 并写明原因 —— 真钱那条线与纸面 T25 的差距就是实施缺口,照实显示,不挪用。

## 再平衡

额度在开账日按 600 定;再平衡日按真钱快照(`live_account_daily`,P1)重定。偏离带要每条腿的实际权重,
只有一条腿(加密)真在场之前,偏离带只看加密腿。

判活:`select d, sleeve, target_usd, executable from portfolio_targets_daily order by d desc, sleeve limit 6`。
"""
from __future__ import annotations

import datetime as dt
import os
from typing import Any, Optional

BOOK = "t25_live"
T25_ARM = "T25"
T25_CAPITAL_USD = 600.0            # Jazz 10-29
OPEN_DATE = "2026-10-30"           # 第一份目标(拍板之后的第一个 UTC 日)
#: 11-12(S-829 / S-831;Jazz 把这个决定交给 Seth):40% → 80%。之前的 40% 是在带幽灵仓的研究引擎上定的(T-251:「40% 从未咬合」是 bug 的产物,
#: S-828);修后两台独立引擎都显示 40% 是咬合的。10-29 起 30%,11-05 起 40%。账户的加密总敞口上限(CRYPTO_GROSS_CAP_FRAC = 0.9)不动,主机照守。
RV2_GROSS_CAP_DEFAULT = 0.80
RV2_GROSS_CAP_MAX = 0.80           # 环境变量 R_V2_GROSS_CAP_FRAC 可以往下调;超过这个数拒绝出计划


def rv2_gross_cap_frac(env: dict | None = None) -> float:
    """R-v2 名义合计上限(占账户净值)。环境变量 R_V2_GROSS_CAP_FRAC 覆盖默认 0.80;不在 (0, 0.80] ⇒ 抛错(不悄悄夹到边界 ——
    写错了的数应该让计划出不来,而不是按另一个数下单)。"""
    import os
    raw = (env if env is not None else os.environ).get("R_V2_GROSS_CAP_FRAC", "").strip()
    if not raw:
        return RV2_GROSS_CAP_DEFAULT
    v = float(raw)
    if not 0 < v <= RV2_GROSS_CAP_MAX:
        raise ValueError(f"R_V2_GROSS_CAP_FRAC = {raw} 不在 (0, {RV2_GROSS_CAP_MAX:g}] —— 拒绝出计划")
    return v


try:
    RV2_GROSS_CAP_FRAC = rv2_gross_cap_frac()   # 进程启动时读一次;改变量后 Railway 重启即生效
except ValueError as _e:                      # 写错了不让整个服务起不来;出计划的那一步(ticket_plan)会再读一次并拒绝
    print(f"[PORTFOLIO-TARGETS] ⚠️  {_e};计划将被拒绝,目标表按默认 {RV2_GROSS_CAP_DEFAULT:.0%} 记")
    RV2_GROSS_CAP_FRAC = RV2_GROSS_CAP_DEFAULT
REBALANCE_TRADING_DAYS = 21
DRIFT_BAND = 0.05
RULE = ("t25_live_v2:Jazz 10-29 / 11-10(30/30/20 是推荐比例、在带内灵活 —— 每个再平衡日由 RBv2 定权重:加密、股 20–40%,金 10–30%,"
        "S-801;算不出就沿用上一次、再不行用推荐比例);XAUT / SPYX / USDC+USDY;"
        f"R-v2 名义 ≤ 净值 {RV2_GROSS_CAP_FRAC:.0%}、单票风险不变;21 交易日或偏离 > 5pp 再平衡)")

#: Jazz 11-01:账户的加密总敞口(X1V 现货 + R-v2 永续名义)在策略层各 30%、**组合层流动性充裕时可 ×3 到 0.9**。
#: 0.9 是硬顶(主机 `tickets.ticket_actions` 守);「流动性充裕」的判据与不充裕时的上限等预注册,在那之前只守硬顶。
CRYPTO_GROSS_CAP_FRAC = 0.90
#: 10-30 15:44 UTC:Jazz 切 EXECUTOR_T25_MODE=live,两条腿当场成交(SPYX 0.23 @ 762.23、XAUT0 0.03 @ 3907.5,sleeve t25_legs_live)。
LEGS_LIVE = True
LEGS_STAGE = "真跑中(东京执行器,10-30 15:44 UTC 建仓)" if LEGS_LIVE else "执行器已接、空跑中(主机 EXECUTOR_T25_MODE=dry_run)"
#: 记账名(= HL 现货代币名)↔ 组合层的腿
LEG_SYMBOLS = {"gold": "XAUT0", "equity": "SPYX"}

#: 每条腿:用什么、在哪、谁执行、现在能不能执行
SLEEVES: dict[str, dict[str, Any]] = {
    "crypto_x1v": {"instrument": "BTC / ETH 现货(X1V 规则决定在场与否;不在场 = 这 30% 是 USDC)",
                   "venue": "Hyperliquid 现货", "executable": True, "why": "东京执行器在跑(X1V)"},
    "equity": {"instrument": "SPYX(Wrapped SP500 xStock)—— 纸面 T25 用 ACWI,真钱用 SPY 作替身",
               "venue": "Hyperliquid 现货 SPYX/USDC(@703)", "executable": LEGS_LIVE,
               "why": "Jazz 10-30:走 HL 现货,与 X1V 同一个账户 / 执行器(T-214);" + LEGS_STAGE},
    "gold": {"instrument": "XAUT0(Tether Gold,omnichain)", "venue": "Hyperliquid 现货 XAUT0/USDC(@182)",
             "executable": LEGS_LIVE,
             "why": "Jazz 10-30:走 HL 现货,与 X1V 同一个账户 / 执行器(T-214);" + LEGS_STAGE},
    "cash": {"instrument": "USDC 底仓 + USDY 收益腿", "venue": "Hyperliquid(USDC)/ 链上(USDY)",
             "executable": True, "why": "USDC 留在 HL 即现金腿;USDY 收益腿未建(收益记 0,与纸面同)"},
}
WRITES_TABLES = ("portfolio_targets_daily",)
WRITES_COLUMNS = {"portfolio_targets_daily": ("d", "book", "sleeve", "kind", "target_w", "target_usd", "capital_usd",
                                              "instrument", "venue", "executable", "why", "next_rebalance_d", "rule")}


#: 11-13(S-854,Jazz:「买成了 2 个大资产的持有,这样意义不大」→ 被动腿移出实盘、改纸面):股票腿与黄金腿在**真钱账户**里的目标可以关成 0。
#: 开关在 Railway 环境变量 `T25_PASSIVE_LEGS_LIVE`(只有 Jazz 设):缺省 / 其它值 = 照旧持有;`0` / `off` / `false` / `no` = 目标 0 ——
#: 主机下一轮按「偏离 > 带宽」把这两条腿卖回 USDC(周末不动,见 `exec_host/legs.py`)。纸面的 T25 / RB 臂(`forward_books`)不受影响,继续记前向。
#: 关掉的是这两条腿,不是加密腿:加密腿仍按 RBv2 的权重、由 X1V 决定在不在场。
PASSIVE_LEGS = ("equity", "gold")
PASSIVE_LEGS_ENV = "T25_PASSIVE_LEGS_LIVE"


def passive_legs_live(env: dict | None = None) -> bool:
    """被动腿(股票、黄金)在真钱账户里还持不持有。只认明确的「关」;读不到 / 写错 ⇒ 照旧持有(不因为一个错字就卖出)。"""
    raw = (env if env is not None else os.environ).get(PASSIVE_LEGS_ENV, "").strip().lower()
    return raw not in ("0", "off", "false", "no")


#: 11-23(S-905,Jazz:「这个rule的确不可以太死,现在全市场一起跌,rebalance失效了,我们需要回归到现实」):
#: 被动腿**暂停机械再平衡** —— 窗口内的日子,计划里不给主机下发这两条腿的目标 ⇒ 主机对它们 0 笔订单(不纠偏、
#: 再平衡日也不动、不买不卖)。起因:11-20 机器按「偏离 > 5%」卖了 28.86 美元 SPYX,而那次「偏离」是账户净值被别的仓位
#: 压低造成的;一起跌的时候守比例没有均值回归可吃。**到期自动回到原规则** —— 要延长得再写一次决定(改这里,先记台账)。
#: 环境变量 `T25_PASSIVE_LEGS_REBALANCE`:`on` = 立刻恢复原规则;`hold` = 窗口外也不动;没设 = 按窗口。
#: 明确的动作压过缺省的「不动」:11-13 的开关关了(清仓)、或者有一条生效的偏离(overlay)动这两条腿 ⇒ 照那个动作办。
#: 只管这两条腿:加密腿(X1V)、R-v2、止损线都不碰。目标表照常写(权重作参考),这两行 `executable = false`。
PASSIVE_HOLD = ("2026-11-23", "2026-12-31")
PASSIVE_REBALANCE_ENV = "T25_PASSIVE_LEGS_REBALANCE"
PASSIVE_HOLD_WHY = (f"Jazz 11-23:被动腿暂停机械再平衡,持有不动(S-905;到 {PASSIVE_HOLD[1]} 为止,到期回到原规则;"
                    f"恢复 = 环境变量 {PASSIVE_REBALANCE_ENV}=on)—— 权重仅作参考")


def passive_legs_hold(d: str, env: dict | None = None) -> bool:
    """d 这天(计划日,不是墙上时钟 —— 回放得出同一个答案)机器是否不动被动腿。"""
    e = env if env is not None else os.environ
    if not passive_legs_live(e):                              # 11-13 的开关关了 = Jazz 明确要清掉 ⇒ 不拦
        return False
    raw = str(e.get(PASSIVE_REBALANCE_ENV, "")).strip().lower()
    if raw in ("on", "1", "true", "yes", "rebalance"):
        return False
    if raw == "hold":
        return True
    return PASSIVE_HOLD[0] <= str(d)[:10] <= PASSIVE_HOLD[1]


def t25_weights(override: Optional[dict] = None, passive_live: Optional[bool] = None) -> dict[str, float]:
    """T25 的权重 + 现金 = 1 − 其余。不给 override = 推荐比例(唯一出处 forward_books);给 = 当期 RBv2 权重(键 crypto / equity / gold)。
    `passive_live=False`(或环境变量关了)⇒ 股票腿与黄金腿的目标是 0,那一份回到现金;加密腿的权重不变。"""
    from src.data.universe.forward_books import FLEX_X1V_ARMS
    w, _core = FLEX_X1V_ARMS[T25_ARM]
    if override:
        w = override
    out = {"crypto_x1v": float(w["crypto"]), "equity": float(w["equity"]), "gold": float(w["gold"])}
    if not (passive_legs_live() if passive_live is None else passive_live):
        for k in PASSIVE_LEGS:
            out[k] = 0.0
    out["cash"] = round(1.0 - sum(out.values()), 10)
    return out


def next_rebalance(open_d: str, d: str, every: int = REBALANCE_TRADING_DAYS) -> str:
    """开账日起每 `every` 个工作日一次;返回 ≥ d 的下一个再平衡日(开账日当天就是第 0 次)。"""
    from src.data.universe.world50_book import weekdays
    if d <= open_d:
        return open_d
    horizon = (dt.date.fromisoformat(d) + dt.timedelta(days=every * 2 + 7)).isoformat()
    days = weekdays(open_d, horizon)                     # 开账日之后的工作日
    return next(x for x in days[every - 1::every] if x >= d)


#: 11-01(Jazz「再平衡资本 = 真钱快照」+「下周加钱」):资本 = 最近一次真钱快照的净值,不再固定 600;
#: 前一天有外部出入金 ⇒ 当天就是再平衡日(新钱不躺在 USDC 里等 11-30)。还没有快照 ⇒ 用起始 600,写明。
CAPITAL_FALLBACK_USD = T25_CAPITAL_USD


def t25_rows(d: str, capital: float = T25_CAPITAL_USD, flow_event: bool = False,
             weights: Optional[dict] = None, hold: Optional[bool] = None) -> list[dict[str, Any]]:
    """纯函数。一天的目标表行:四条 T25 腿(权重)+ R-v2(名义上限)。`flow_event` = 前一天有出入金 ⇒ 当天再平衡。
    weights = 当期权重(`flex_weights` 给;None = 推荐比例)。hold = 被动腿这天不动(None = `passive_legs_hold(d)`)。"""
    nxt = d if flow_event else next_rebalance(OPEN_DATE, d)
    hold = passive_legs_hold(d) if hold is None else hold
    rows = []
    for sleeve, w in t25_weights(weights).items():
        s = SLEEVES[sleeve]
        why, executable = s["why"], s["executable"]
        if sleeve in PASSIVE_LEGS and w == 0.0 and not passive_legs_live():
            why = "Jazz 11-13:被动腿移出实盘、只留纸面(S-854;环境变量 T25_PASSIVE_LEGS_LIVE 关)—— 目标 0"
        elif sleeve in PASSIVE_LEGS and hold:
            why, executable = PASSIVE_HOLD_WHY, False
        rows.append({"d": d, "book": BOOK, "sleeve": sleeve, "kind": "weight", "target_w": w,
                     "target_usd": round(w * capital, 2), "capital_usd": capital, "instrument": s["instrument"],
                     "venue": s["venue"], "executable": executable, "why": why,
                     "next_rebalance_d": nxt, "rule": RULE})
    rows.append({"d": d, "book": BOOK, "sleeve": "rv2", "kind": "gross_cap", "target_w": RV2_GROSS_CAP_FRAC,
                 "target_usd": None, "capital_usd": capital,
                 "instrument": "HL 永续单票(R-v2,双向;不在 T25 的 100% 里)", "venue": "Hyperliquid 永续",
                 "executable": True,
                 "why": f"名义合计 ≤ 账户净值 × {RV2_GROSS_CAP_FRAC:.0%}(11-12 S-831;11-05 起是 40%);单票风险见 ticket_plan.DEFAULT_RISK_FRAC",
                 "next_rebalance_d": None, "rule": RULE})
    return rows


def plan_fields(d: Optional[str] = None, capital: float = T25_CAPITAL_USD, flow_event: bool = False,
                capital_source: str = "起始资本 600(还没有真钱快照)", weights: Optional[dict] = None,
                weights_source: str = "推荐比例", hold: Optional[bool] = None) -> dict[str, Any]:
    """纯函数。随执行器计划下发的那几个数(与表同一个函数)。资本与出入金事件由 `resolve_capital` 给,权重由 `flex_weights` 给。
    hold(S-905)= 被动腿这天不动:`t25.legs` 给空(主机 `leg_orders` 没有腿可算 ⇒ 0 笔订单),参考目标放在 `t25.legs_hold` 里。"""
    d = d or dt.datetime.now(dt.timezone.utc).date().isoformat()
    hold = passive_legs_hold(d) if hold is None else hold
    rows = {r["sleeve"]: r for r in t25_rows(d, capital, flow_event, weights, hold)}
    nxt = rows["crypto_x1v"]["next_rebalance_d"]
    leg_targets = {LEG_SYMBOLS[k]: {"target_usd": rows[k]["target_usd"], "sleeve": k} for k in LEG_SYMBOLS}
    held_note = ({"legs_hold": {"until": PASSIVE_HOLD[1], "why": PASSIVE_HOLD_WHY,
                                "reference_targets": {k: v["target_usd"] for k, v in leg_targets.items()}}} if hold else {})
    return {"book": BOOK, "d": d, "t25_capital_usd": capital, "capital_source": capital_source,
            "x1v_nav_budget_usd": rows["crypto_x1v"]["target_usd"],
            "rv2_gross_cap_frac": RV2_GROSS_CAP_FRAC, "next_rebalance_d": nxt,
            # 黄金 / 股票腿(主机 `exec_host/legs.py`):再平衡日回到目标,其余日子只纠偏离 > 带宽 × 资本的腿
            "t25": {"capital_usd": capital, "band": DRIFT_BAND, "rebalance_today": nxt == d, "flow_event": flow_event,
                    "legs": {} if hold else leg_targets, **held_note},
            "weights": {k: rows[k]["target_w"] for k in ("crypto_x1v", "equity", "gold", "cash")}, "weights_source": weights_source,
            "rule": RULE}


def capital_from_snapshots(rows: list[dict], d: str) -> tuple[float, bool, str]:
    """纯函数。`rows` = live_account_daily 按 d 降序(最多两行,d < 今天)。
    返回 (资本, 前一天有出入金, 来源说明)。没有快照 ⇒ 起始 600。"""
    rows = [r for r in rows if str(r.get("d")) < d and r.get("equity_usd") is not None]
    if not rows:
        return CAPITAL_FALLBACK_USD, False, "起始资本 600(还没有真钱快照)"
    last = rows[0]
    eq = float(last["equity_usd"])
    # 11-02 修:原来只看最近一份 —— 加钱当天 D 的快照 D+1 00:11 才落,D+1 00:05 的计划看不到它;到 D+2,最近一份已是 D+1
    # (flows = 0),D 那笔出入金**永远不触发**。现在最近两份里任一份带出入金(3 天内)⇒ 再平衡;可能连着触发两天,
    # 第二次各腿已在目标附近、差额不到最小名义额,等于不动。
    cutoff = (dt.date.fromisoformat(d) - dt.timedelta(days=3)).isoformat()
    flowed = [r for r in rows[:2] if str(r.get("d")) >= cutoff and abs(float(r.get("flows_usd") or 0.0)) >= 1.0]
    flow_event = bool(flowed)
    flows = float(flowed[0].get("flows_usd") or 0.0) if flowed else 0.0
    src = f"真钱快照 {last.get('d')} 净值 {eq:.2f}" + (f";{flowed[0].get('d')} 出入金 {flows:+.2f} ⇒ 今天再平衡" if flow_event else "")
    return round(eq, 2), flow_event, src


def system_capital(row: Optional[dict], d: str) -> tuple[float, bool, str]:
    """纯函数(Jazz 12-04「留在主账户,系统按固定额度下单」)。分账日之后系统只按自己的子账下单:
    系统子账最近一行的净值;读不到 ⇒ 分账起点(11-30 的 459.79),不退回账户总额。记给系统的出入金(3 天内)⇒ 今天再平衡。"""
    from src.data.accounting import system_account as SA
    cutoff = (dt.date.fromisoformat(d) - dt.timedelta(days=3)).isoformat()
    recent = list(SA.SYSTEM_FLOWS.items()) + list((row or {}).get("recent_flows") or [])
    flowed = sorted({k for k, v in recent if cutoff <= k < d and abs(v) >= 1.0})
    if not row or row.get("equity_usd") is None:
        return round(SA.BASE_EQUITY, 2), bool(flowed), f"系统子账读不到 ⇒ 用分账起点 {SA.BASE_D} 的 {SA.BASE_EQUITY:.2f}"
    return (round(float(row["equity_usd"]), 2), bool(flowed),
            f"系统子账 {row.get('d')} 净值 {float(row['equity_usd']):.2f}(主账户里的手动交易与它的本金不计,Jazz 12-04)"
            + (f";{flowed[0]} 记给系统的出入金 ⇒ 今天再平衡" if flowed else ""))


async def resolve_capital(d: str) -> tuple[float, bool, str]:
    """读最近两份真钱快照(d 之前)。读不到抛 —— 读不到 ≠ 没有钱。
    12-04 起(分账日之后):按系统子账(`accounting/system_account`),不按账户总额 —— 主账户里有 Jazz 的手动交易。"""
    from src.data.accounting import system_account as SA
    from src.data.style.header import _read_all
    if d > SA.SPLIT_FROM:
        return system_capital(await SA.latest_equity(d), d)
    rows = await _read_all("live_account_daily", {"select": "d,equity_usd,flows_usd", "d": f"lt.{d}", "order": "d.desc", "limit": "2"})
    return capital_from_snapshots(rows, d)


_FLEX_LEGS = {"crypto_x1v": "crypto", "equity": "equity", "gold": "gold"}


def weights_from_rows(rows: list[dict]) -> Optional[dict[str, float]]:
    """纯函数。目标表某一天的行 → {crypto, equity, gold};三条腿缺一条 ⇒ None。"""
    by = {r.get("sleeve"): r.get("target_w") for r in rows or []}
    if any(by.get(k) is None for k in _FLEX_LEGS):
        return None
    return {_FLEX_LEGS[k]: float(by[k]) for k in _FLEX_LEGS}


async def flex_weights(d: str, rebalance_today: bool, read=None, leg_returns=None) -> tuple[Optional[dict], str]:
    """Jazz 11-10:T25 在带内灵活。今天的目标表已写 ⇒ 用表(一个出处);再平衡日 ⇒ RBv2 用截至今天的腿重算;
    其余日子 ⇒ 沿用最近一次写进表的权重。算不出 / 读不到 ⇒ 沿用上一次,再没有 ⇒ None(= 推荐比例),原因写明。"""
    from src.data.universe import flex_alloc as fa
    if read is None:
        from src.data.style.header import _read_all as read
    if leg_returns is None:
        from src.data.universe.forward_books import rb_leg_returns as leg_returns
    sel = {"select": "d,sleeve,target_w", "book": f"eq.{BOOK}", "sleeve": "in.(crypto_x1v,equity,gold)"}
    today = weights_from_rows(await read("portfolio_targets_daily", {**sel, "d": f"eq.{d}"}))
    if today:
        return today, "今天的目标表"
    prev_rows = await read("portfolio_targets_daily", {**sel, "d": f"lt.{d}", "order": "d.desc", "limit": "3"})
    last_d = prev_rows[0]["d"] if prev_rows else None
    prev = weights_from_rows([r for r in prev_rows if r.get("d") == last_d]) if last_d else None
    if not rebalance_today:
        return (prev, f"沿用 {last_d} 的权重") if prev else (None, "推荐比例(表里还没有权重)")
    try:
        rets = await leg_returns(d)
        n = len(rets)
        w = fa.rb_weights(rets)
        return w, f"RBv2(截至 {d},{n} 个共同日)" + ("" if n >= fa.MIN_OBS else " —— 历史不足,等于推荐比例")
    except Exception as e:                                   # noqa: BLE001
        why = f"RBv2 算不出({type(e).__name__}: {str(e)[:80]})"
        return (prev, why + f",沿用 {last_d}") if prev else (None, why + ",用推荐比例")


async def plan_fields_live(d: Optional[str] = None) -> dict[str, Any]:
    """`plan_fields` + 真钱资本 + 当期权重。快照读不到 ⇒ 用起始 600 并在 capital_source 里写明(不假装读到了)。"""
    d = d or dt.datetime.now(dt.timezone.utc).date().isoformat()
    try:
        cap, flow, src = await resolve_capital(d)
    except Exception as e:                                   # noqa: BLE001
        from src.data.accounting import system_account as _SA
        if d > _SA.SPLIT_FROM:                               # 12-04:分账之后读不到 ⇒ 系统子账起点,不用 600(也不用账户总额)
            cap, flow, src = round(_SA.BASE_EQUITY, 2), False, f"系统子账读不到({type(e).__name__}),用分账起点 {_SA.BASE_EQUITY:.2f}"
        else:
            cap, flow, src = CAPITAL_FALLBACK_USD, False, f"真钱快照读不到({type(e).__name__}),用起始 600"
    try:
        wts, wsrc = await flex_weights(d, flow or next_rebalance(OPEN_DATE, d) == d)
    except Exception as e:                                   # noqa: BLE001
        wts, wsrc = None, f"权重读不到({type(e).__name__}),用推荐比例"
    fields = plan_fields(d, cap, flow, src, wts, wsrc)
    # 11-02(Jazz:规则是零假设,打破是实验):生效的偏离在预算内改额度;读不到偏离 ⇒ 按基线,写明(读不到 ≠ 没有偏离)
    from src.data.execution import overlays
    try:
        act, events = await overlays.load(d)
    except Exception as e:                                   # noqa: BLE001
        return {**fields, "overlays": {"ids": [], "why": f"偏离读不到({type(e).__name__})—— 按基线"}}
    if "legs_hold" in fields["t25"] and any(o.get(k) not in (None, "", 0, 0.0) for o in act for k in ("gold_pp", "equity_pp")):
        # S-905:一条生效的、带编号的偏离要动这两条腿 = 明确的动作,压过缺省的「不动」
        fields = plan_fields(d, cap, flow, src, wts, wsrc, hold=False)
    return overlays.apply(fields, act, events)


async def _write_overlay_daily(d: str) -> str:
    """overlay_daily 今天这一行(已写过就不再写)。偏离读不到 ⇒ 不写(不把「读不到」记成「没有偏离」)。"""
    from src.api.store import supabase_upsert_table
    from src.data.execution import overlays
    from src.data.style.header import _read_all
    if await _read_all(overlays.DAILY, {"select": "d", "d": f"eq.{d}", "limit": "1"}):
        return "已写过"
    applied = await plan_fields_live(d)
    if (applied.get("overlays") or {}).get("why"):
        return applied["overlays"]["why"]
    w = await supabase_upsert_table(overlays.DAILY, [overlays.daily_row(d, applied)], on_conflict="d")
    return "写了" if w else f"写失败:{(getattr(w, 'why', '') or '')[:120]}"


async def write_today(now: Optional[dt.datetime] = None) -> dict[str, Any]:
    """今天的目标表:已写过就不再写(写一次不改)。"""
    from src.api.store import supabase_upsert_table
    from src.data.style.header import _read_all
    d = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc).date().isoformat()
    if d < OPEN_DATE:
        return {"ok": True, "waiting": f"目标表 {OPEN_DATE} 起", "preview": plan_fields(OPEN_DATE)}
    have = await _read_all("portfolio_targets_daily", {"select": "sleeve", "d": f"eq.{d}", "book": f"eq.{BOOK}"})
    done = {r.get("sleeve") for r in have or []}
    cap, flow, src = await resolve_capital(d)             # 读不到就抛:目标表宁可晚写,不按猜的资本写
    ov_note = await _write_overlay_daily(d)               # 11-02:基线 vs 偏离后,每天一行(表是基线,偏离另记)
    wts, wsrc = await flex_weights(d, flow or next_rebalance(OPEN_DATE, d) == d)
    rows = [r for r in t25_rows(d, cap, flow, wts) if r["sleeve"] not in done]
    if not rows:
        return {"ok": True, "d": d, "written": 0, "skipped": "今天的目标已写过", "overlay_daily": ov_note}
    w = await supabase_upsert_table("portfolio_targets_daily", rows, on_conflict="d,book,sleeve")
    if not w:
        return {"ok": False, "d": d, "why": f"写 portfolio_targets_daily 失败:{(getattr(w, 'why', '') or '')[:200]}"}
    return {"ok": True, "d": d, "written": len(rows), "capital_usd": cap, "capital_source": src, "weights_source": wsrc,
            "weights": {r["sleeve"]: r["target_w"] for r in rows if r.get("kind") == "weight"},
            "x1v_nav_budget_usd": plan_fields(d, cap, flow, src, wts, wsrc)["x1v_nav_budget_usd"], "overlay_daily": ov_note}
