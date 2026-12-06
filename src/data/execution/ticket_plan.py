"""R-v2 单票的执行计划(Railway 这一侧)—— 东京主机在 HL 永续上照着做(Jazz 10-21:永续执行、真钱、先空跑)。

## 一个内核

票是谁、什么时候进、什么时候出,全部由前向账本 `r_tickets_paper` 决定(Postgres 函数 `r_tickets_scan`,与回放
同一个;T-156 两个独立实现逐票对上)。这里**不重新判断任何信号**,只把账本翻译成主机能执行的三张单子:

- `enter`:`pending` 且信号日 = asof 的票 —— 回放在 asof + 1 日开盘进场,主机在今天 00:45 UTC 之后尽快进;
- `hold`:`open` 且没有出场标记 —— 主机继续拿着,保证交易所上挂着止损;
- 其余在主机账上的票一律出场:`open` 带 `exit_flag`(收盘破 SMA20 ⇒ 今天开盘出)、`closed`(止损 / 120 根到期 /
  停更)、或已不在账本里。`exit` 列出来只为报告写原因。

## 同时最多 10 张:按纸面账本的先到先得

`r_tickets_nav` 的规则原样搬过来(`taken_ids`):进场日 d 时,已占位 = 已取、进场早于 d、且没在 d 之前出场的票;
同一天按信号日、再按名字。**主机执行的是纸面账本取到的那些票的子集**(不在 HL 上的记「不可执行」,不拿别的票替补)——
这样主机与回放之间只差执行,不差选择。

## 止损按比例给,不按价格给

`stop_frac = 2.5 × ATR14[t] / close[t]`。回放的止损是「进场 − 2.5 × ATR14」;主机按自己的成交价算
`止损 = 成交 × (1 − stop_frac)`。比例与计价单位无关 —— HL 上 1000 倍面值的币(kPEPE)不用换算。

账本还没推进到 asof(`r_tickets_state.last_d < asof`)⇒ `ready = False`,主机只守止损,不开不平。
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Iterable, Optional

RULE_VERSION = "r_v2_k2.5_gate200"
STOP_ATR = 2.5
#: 11-12(S-829 / S-831;Jazz 把这个决定交给 Seth):每票风险 0.5% → 0.75%、名额 14 → 10、名义上限 40% → 80%(三个一起动 —— 上限不动只开每票风险,
#: 逐年看不稳)。依据:修掉幽灵仓的两台独立引擎 × 两份独立票源,12 格逐格差 ≤ 0.6pp;这一格回放年化 +26.4% → +35.6%、最长水下 762 → 750 天、
#: 回撤 −28.0% → −31.4%,去掉最大一张票仍 +22%。**全是回放,生产内核至今 0 张票**;退出条件写在台账 S-831。之前:0.5%(Jazz 10-21,S-638)、14(S-788)。
DEFAULT_RISK_FRAC = 0.0075
DEFAULT_CAP = 10
#: Jazz 11-08「make it work」+ S-788 护栏过(T-310,回放 956 张):名额 10 张时 40% 名义上限一次都没咬合(10 张 ≈ 29%),
#: 名额让位于名义上限 ⇒ 14。回放:总收益 +38% → +64%、最大回撤 −26.6% → −25.7%、Calmar 0.20 → 0.33,名义上限挡掉 114 张;
#: 最差单月 −4.7% → −8.2%(护栏没写这一条,已报 Jazz)。**按进场日取名额**:之前的票按 10 张对账,不回头改历史。
#: 11-12 S-831:S-788 的依据来自带幽灵仓的引擎;修后名额 10 不差于 14(多出来的 4 个名额装的是较差的票)⇒ 11-13 起进场的票回到 10。
CAP_HISTORY = ((dt.date(2026, 11, 13), 10), (dt.date(2026, 11, 9), 14), (dt.date(2000, 1, 1), 10))


def cap_on(d: dt.date) -> int:
    """进场日 d 当时生效的名额(按 CAP_HISTORY;最新的在前)。"""
    for start, c in CAP_HISTORY:
        if d >= start:
            return c
    return CAP_HISTORY[-1][1]
#: Jazz 10-21:策略是 0–1 倍的底层参考,杠杆只在组合 / 选择层选,最多 5 倍。R-v2 这一腿的组合杠杆 L:
#: 每票风险 = 净值 × L × risk_frac,名义合计 ≤ 净值 × L。默认 1(不加);改它是 Jazz 的决定(Railway 环境变量)。
MAX_PORTFOLIO_LEVERAGE = 5.0
TICKET_SLEEVE_FOR_MODE = {"dry_run": "r_v2_host_dry", "live": "r_v2_live"}
#: 12-05 T-370:Jazz 签的空票在主机上的 sleeve(`EXECUTOR_SHORT_MODE`,默认空跑)
SHORT_SLEEVE_FOR_MODE = {"dry_run": "jazz_short_host_dry", "live": "jazz_short_live"}
_CLOSED_LOOKBACK_DAYS = 5          # 最近几天关掉的票都列进 exit(主机可能晚几天才看到)


def _d(x: Any) -> Optional[dt.date]:
    if x is None or x == "":
        return None
    return x if isinstance(x, dt.date) else dt.date.fromisoformat(str(x)[:10])


def taken_ids(rows: Iterable[dict], cap: Any, pending_entry: dt.date) -> set[str]:
    """纯函数。与 `r_tickets_nav` 同一条占位规则:按进场日走,已占位 = 已取 ∧ 进场早于 d ∧ (未出场 ∨ 出场 ≥ d);
    同一天按 (信号日, 名字) 先到先得。`pending` 的票按 `pending_entry`(asof + 1)进场。
    cap = 整数(回放 / 模拟器)或「进场日 → 名额」的函数(真钱计划与对账用 `cap_on`:名额改过,历史按当时的算)。"""
    tk = []
    for r in rows:
        st = r.get("status")
        if st not in ("pending", "open", "closed"):
            continue
        e = pending_entry if st == "pending" else _d(r.get("entry_d"))
        if e is None:
            continue
        tk.append({"id": r["ticket_id"], "symbol": r["symbol"], "signal_d": _d(r.get("signal_d")), "e": e,
                   "x": None if st != "closed" else _d(r.get("exit_d"))})
    taken: dict[str, dict] = {}
    for e in sorted({t["e"] for t in tk}):
        occ = sum(1 for t in taken.values() if t["e"] < e and (t["x"] is None or t["x"] >= e))
        k = 0
        for t in sorted((t for t in tk if t["e"] == e), key=lambda t: (t["signal_d"] or dt.date.min, t["symbol"])):
            if occ + k < (cap(e) if callable(cap) else cap):
                taken[t["id"]] = t
                k += 1
    return set(taken)


def make_ticket_plan(rows: list[dict], last_d: Optional[str], asof: str, closes: dict[tuple[str, str], float],
                     risk_frac: float = DEFAULT_RISK_FRAC, cap: int = DEFAULT_CAP,
                     portfolio_leverage: float = 1.0) -> dict[str, Any]:
    """纯函数。账本行 + 账本推进到哪天 + 信号日收盘价 → 主机计划。"""
    a = _d(asof)
    from src.data.execution.portfolio_targets import CRYPTO_GROSS_CAP_FRAC, RV2_GROSS_CAP_FRAC
    base = {"asof": asof, "last_d": str(last_d)[:10] if last_d else None, "risk_frac": risk_frac, "cap": cap,
            "portfolio_leverage": portfolio_leverage,
            # Jazz 10-29:名义合计 ≤ 账户净值 × 30%(组合层的风险预算);单票风险仍按整个净值算(portfolio_targets 模块头)
            "gross_cap_frac": RV2_GROSS_CAP_FRAC,
            # Jazz 11-01:账户加密总敞口(X1V 现货 + R-v2 名义)≤ 净值 × 0.9(流动性充裕时的组合层上限;不充裕时的上限等预注册)
            "crypto_gross_cap_frac": CRYPTO_GROSS_CAP_FRAC,
            "stop_atr": STOP_ATR, "rule_version": RULE_VERSION, "sleeves": dict(TICKET_SLEEVE_FOR_MODE)}
    if not last_d or _d(last_d) < a:
        return {**base, "ready": False, "why": f"r_tickets_scan 还没推进到 {asof}(last_d = {last_d})",
                "enter": [], "hold": [], "exit": [], "skipped_cap": []}
    taken = taken_ids(rows, cap_on if cap == DEFAULT_CAP else cap, a + dt.timedelta(days=1))
    enter, skipped, hold, exit_ = [], [], [], []
    for r in sorted(rows, key=lambda r: (str(r.get("signal_d")), r.get("symbol"))):
        st, tid = r.get("status"), r.get("ticket_id")
        if st == "pending" and _d(r.get("signal_d")) == a:
            c, atr = closes.get((r["symbol"], asof)), r.get("atr14")
            row = {"ticket_id": tid, "symbol": r["symbol"], "signal_d": asof, "atr14": atr, "ref_close": c,
                   "stop_frac": (STOP_ATR * float(atr) / float(c)) if (atr and c) else None}
            (enter if tid in taken else skipped).append(row)
        elif st == "open" and not r.get("exit_flag"):
            hold.append({"ticket_id": tid, "symbol": r["symbol"], "entry_d": str(r.get("entry_d"))[:10],
                         "paper_entry_px": r.get("entry_px"), "paper_stop_px": r.get("stop_px"),
                         "bars_held": r.get("bars_held"), "taken": tid in taken})
        elif st == "open" and r.get("exit_flag"):
            exit_.append({"ticket_id": tid, "symbol": r["symbol"], "why": "sma20", "at": "today_open"})
        elif st == "closed" and _d(r.get("exit_d")) and _d(r.get("exit_d")) >= a - dt.timedelta(days=_CLOSED_LOOKBACK_DAYS):
            exit_.append({"ticket_id": tid, "symbol": r["symbol"], "why": r.get("exit_reason"),
                          "at": str(r.get("exit_d"))[:10], "paper_exit_px": r.get("exit_px")})
    bad = [e["ticket_id"] for e in enter if not e["stop_frac"] or not (0 < e["stop_frac"] < 0.9)]
    return {**base, "ready": True, "enter": [e for e in enter if e["ticket_id"] not in bad], "hold": hold,
            "exit": exit_, "skipped_cap": skipped, "bad_stop": bad}


#: 主机侧 R-v2 净值的上限(主机环境变量 EXECUTOR_TICKETS_MAX_EQUITY_USD,默认 1000;cycle 回报里写着「上限 1000」)
HOST_TICKETS_EQUITY_CAP = 1000.0


def scale_to_system(plan: dict[str, Any], system_capital: float, host_raw_equity: Optional[float],
                    host_cap: float = HOST_TICKETS_EQUITY_CAP) -> dict[str, Any]:
    """纯函数(Jazz 12-04「留在主账户,系统按固定额度下单」)。主机按「账户总额 ∧ 上限」给 R-v2 定净值,账户里有 Jazz 的手动交易;
    主机不改代码也能守住:把每票风险、名义上限、加密总敞口上限都乘 s = min(1, 系统资本 ÷ 主机净值),等于按系统资本下单。
    主机净值读不到 ⇒ 按上限算(s 最小,偏保守)。只缩不放。"""
    basis = min(float(host_raw_equity), host_cap) if host_raw_equity and host_raw_equity > 0 else host_cap
    s = 1.0 if basis <= 0 else max(0.0, min(1.0, float(system_capital) / basis))
    out = dict(plan)
    for k in ("risk_frac", "gross_cap_frac", "crypto_gross_cap_frac"):
        if out.get(k) is not None:
            out[k] = round(float(out[k]) * s, 6)
    if isinstance(out.get("short"), dict):              # 12-05 T-370:空票的名义占比同样按系统资本缩
        sh = dict(out["short"])
        sh["enter"] = [{**e, "notional_frac": round(float(e["notional_frac"]) * s, 6)} if e.get("notional_frac") is not None
                       else e for e in sh.get("enter") or []]
        sh["max_total_frac"] = round(float(sh.get("max_total_frac") or 0.0) * s, 6)
        out["short"] = sh
    out["system_capital"] = {"system_capital_usd": round(float(system_capital), 2), "host_equity_basis_usd": round(basis, 2),
                             "scale": round(s, 4),
                             "why": "主账户里有 Jazz 的手动交易(12-04):每票风险 / 名义上限 / 加密总敞口上限按系统子账缩放"}
    return out


async def host_raw_ticket_equity() -> Optional[float]:
    """最近一次主机心跳里的 R-v2 账户净值(未封顶)。读不到 ⇒ None。"""
    from src.data.style.header import _read_all
    rows = await _read_all("loop_attempt", {"select": "detail", "loop_name": "eq.executor_host",
                                            "detail->>kind": "eq.heartbeat", "order": "at.desc", "limit": "1"})
    try:
        return float(((rows[0].get("detail") or {}).get("account") or {}).get("ticket_equity"))
    except (IndexError, TypeError, ValueError):
        return None


async def load_ticket_plan(asof: str, risk_frac: Optional[float] = None,
                           now: Optional[dt.datetime] = None) -> dict[str, Any]:
    """读账本(`r_tickets_paper` 全部、`r_tickets_state.last_d`)+ 信号日收盘 → 计划。读不到就抛,不当 0 行。"""
    import os

    from src.data.style.header import _read_all
    rf = risk_frac if risk_frac is not None else float(os.environ.get("R_V2_RISK_FRAC", DEFAULT_RISK_FRAC))
    if not (0 < rf <= 0.02):
        raise ValueError(f"R_V2_RISK_FRAC = {rf} 不在 (0, 2%] —— 拒绝出计划")
    lev = float(os.environ.get("R_V2_PORTFOLIO_LEVERAGE", "1"))
    if not (1.0 <= lev <= MAX_PORTFOLIO_LEVERAGE):
        raise ValueError(f"R_V2_PORTFOLIO_LEVERAGE = {lev} 不在 [1, {MAX_PORTFOLIO_LEVERAGE:g}] —— 拒绝出计划")
    from src.data.execution.portfolio_targets import rv2_gross_cap_frac
    rv2_gross_cap_frac()                          # 11-05:R_V2_GROSS_CAP_FRAC 写错(> 40% 或非数)⇒ 这里抛,计划不出
    rows = await _read_all("r_tickets_paper", {
        "select": "ticket_id,symbol,signal_d,atr14,status,entry_d,entry_px,stop_px,bars_held,exit_flag,exit_d,exit_px,"
                  "exit_reason", "status": "in.(pending,open,closed)", "order": "ticket_id.asc"})
    st = await _read_all("r_tickets_state", {"select": "last_d", "id": "eq.1"})
    last_d = (st[0] or {}).get("last_d") if st else None
    syms = sorted({r["symbol"] for r in rows if r.get("status") == "pending" and str(r.get("signal_d"))[:10] == asof})
    closes: dict[tuple[str, str], float] = {}
    if syms:
        bars = await _read_all("ohlcv_daily", {"select": "symbol,trade_date,close", "source": "eq.binance_hist",
                                               "trade_date": f"eq.{asof}", "symbol": f"in.({','.join(syms)})"})
        closes = {(b["symbol"], str(b["trade_date"])[:10]): float(b["close"]) for b in bars if b.get("close")}
    plan = make_ticket_plan(rows, last_d, asof, closes, rf, DEFAULT_CAP, lev)
    # S-690(Jazz 10-27「直接应用」):开票日 d 收盘的 OI/市值(规模中性)分位 ≥ 2/3 的票不进、不腾位置。
    # 截面是 d+1 00:05 UTC 的 CoinGecko 快照(归档要到 07:30,滞后一天的版本检验不过 —— 台账 S-690 附记一)。
    # 读不到 ⇒ 这一轮不开新票(fail closed),持有与出场照常。规则与停用条件见 signals/oi_leverage 模块头。
    plan["skipped_oi"] = []
    if plan.get("ready") and plan.get("enter"):
        from src.data.signals.oi_leverage import filter_enter, load_filter_inputs
        try:
            snap, audit = await load_filter_inputs(asof)
        except Exception as e:                                   # noqa: BLE001
            plan.update({"skipped_oi": [{**x, "why": "OI 快照读不到 —— 这一轮不开新票"} for x in plan["enter"]],
                         "enter": [], "oi_filter": {"status": "read_error", "why": f"{type(e).__name__}: {str(e)[:200]}"}})
        else:
            kept, skipped, info = filter_enter(plan["enter"], asof, snap, audit,
                                                 now or dt.datetime.now(dt.timezone.utc))
            plan.update({"enter": kept, "skipped_oi": skipped, "oi_filter": info})
    else:
        plan["oi_filter"] = {"status": "nothing_to_enter"}
    # Jazz 11-07(S-751 硬规则):Binance 宣布整币下架的代币 ⇒ 不开新票、已有持仓当天开盘出场。
    # Jazz 11-08:前移到「打标签」—— 此刻挂着 Binance 监控标签的代币同样处理(S-753)。
    # **读不到名单 ⇒ 这一轮不开新票(fail closed)**,持有照常 —— 「读不到」不能当成「名单是空的」。
    from src.data.signals.delisting_watch import apply_to_plan, excluded_with_reasons
    try:
        reasons = await excluded_with_reasons(now)
    except Exception as e:                                       # noqa: BLE001
        plan.update({"skipped_delist": [{**x, "why": "下架 / 监控标签名单读不到 —— 这一轮不开新票"} for x in plan.get("enter") or []],
                     "enter": [], "delist_filter": {"status": "read_error", "why": f"{type(e).__name__}: {str(e)[:200]}"}})
    else:
        plan = apply_to_plan(plan, set(reasons), reasons)
    # Jazz ⓪(regime_call):off / flat 挡新票、flat 平所有、信心档位放大每票风险、战场上的 J 票。
    # **读不到判断 ⇒ 不开不平(fail closed)**:一条「off」被当成「没有判断」,就会在 Jazz 说别进的时候进场。
    from src.data.execution.regime_call import governing_call, overlay, read_calls, read_j_tickets
    try:
        calls, j_rows = await read_calls(), await read_j_tickets()
    except Exception as e:                                       # noqa: BLE001
        return {**plan, "ready": False, "enter": [], "exit": [], "hold": plan.get("hold") or [],
                "why": f"Jazz ⓪(regime_calls / j_tickets)读不到 —— 这一轮不开不平:{type(e).__name__}: {str(e)[:200]}"}
    try:                                          # 12-06:J 票扫描推进到哪天 —— 没到 asof 就不给空票段(读不到同样不给;多头照常)
        jst = await _read_all("j_tickets_state", {"select": "last_d", "id": "eq.1"})
        j_last = (jst[0] or {}).get("last_d") if jst else None
    except Exception:                             # noqa: BLE001
        j_last = None
    plan = overlay(plan, governing_call(calls, asof), j_rows, j_last)
    # Jazz 12-04:系统按固定额度下单(主账户里有他的手动交易,分账日 12-01 起)。系统资本读不到 ⇒ 这一轮不开新票(fail closed),
    # 持有与出场照常。分账日之前账户 = 系统,不缩放。
    from src.data.accounting.system_account import SPLIT_FROM
    if asof < SPLIT_FROM:
        return plan
    try:
        from src.data.execution.portfolio_targets import resolve_capital
        today = (dt.date.fromisoformat(asof) + dt.timedelta(days=1)).isoformat()
        cap_usd, _, _src = await resolve_capital(today)
        plan = scale_to_system(plan, cap_usd, await host_raw_ticket_equity())
        plan["system_capital"]["source"] = _src
    except Exception as e:                                       # noqa: BLE001
        plan = {**plan, "enter": [], "skipped_system_capital": plan.get("enter") or [],
                "short": {**(plan.get("short") or {}), "enter": []},
                "system_capital": {"why": f"系统资本读不到 —— 这一轮不开新票:{type(e).__name__}: {str(e)[:160]}"}}
    return plan
