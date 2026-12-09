"""Project X(Jazz 11-30):放开波动的那一套 —— 生产规则一条不动,这里是并行的另一本前向账(book = `project_x`)。

Jazz 原话:「本来那些不要变。我们开发的系统和策略,还有规则不因为我们现在小而改变。但我们可以把我们放开波动的 version 称作 project x」;
11-30「按顺序两个都加了」。只记分、不动钱;真钱要 Jazz 签。

趋势臂(PX_CORE_X1)在 `forward_books._trend_book`(与 tom_trader 同一个写法)。本模块写另外两类臂:

1. **组合臂 PX_T25_X1**:多资产按**固定配比** T25(加密 30 / 股票 ACWI 30 / 黄金 XAUUSD 20,余 20% 现金收益 0),**不按波动倒数配**;
   加密腿 = Project X 的 PX_CORE_X1 净值(不是生产的 CORE_X1V)。核 = 生产 `flex_alloc.dynamic_mix_nav`,
   与生产 flex_x1v 同腿(`forward_books._flex_tradfi_legs`)、同成本、同调仓周期。放开的两条:组合层不按波动配、加密腿不按波动缩。
2. **⓪ 票臂 PX_Z0**:Jazz 的 ⓪ 波段判断一张一行(`Z0_TICKETS`,写死、写过不改);**仓位按认错线放大**:
   名义 = min(风险预算 ÷ |认错线|, `Z0_NOTIONAL_CAP`) × 进场前的账户净值;篮子收盘碰到认错线 / 目标 / 期限就在那天收盘平;进出各 10bp。
   账户净值从 PX_START 起 1.0,没有票的日子现金收益 0。另记每张票「是否碰到目标」—— 那是 Jazz 这次判断本身的记分。

判活:`select arm, min(d), max(d), count(*) from forward_book_nav where book = 'project_x' group by arm`(max = 最近一个有数的日子);
③ 每小时循环 `_multiplier_loop` 的 detail 里 `tom_trader.project_x.extra`。台账:「Project X 加两条臂」。
"""
from __future__ import annotations

import math
from typing import Any, Optional

WRITES_TABLES = ("forward_book_nav", "forward_book_holdings")
FLEX_ARM = "PX_T25_X1"
Z0_ARM = "PX_Z0"
RULE_PX_FLEX = ("project_x_flex_v1:Jazz 11-30;固定配比 T25(加密 30 / ACWI 30 / XAUUSD 20,现金 20 收益 0),不按波动倒数配;"
                "加密腿 = PX_CORE_X1;核 flex_alloc.dynamic_mix_nav,21 个共同日调仓,20bp;自 PX_START")
RULE_PX_Z0 = ("project_x_z0_v1:Jazz 的 ⓪ 波段票;名义 = min(风险 ÷ |认错线|, 2) × 进场前净值;"
              "篮子收盘碰认错线 / 目标 / 期限即平,进出各 10bp;没有票的日子现金收益 0")
Z0_NOTIONAL_CAP = 2.0
Z0_COST = 0.001
SEMI13 = ("NVDA", "AVGO", "TSM", "AMD", "ASML", "MU", "AMAT", "LRCX", "KLAC", "MRVL", "QCOM", "TXN", "INTC")
#: Jazz 的 ⓪ 票,一张一行,写死、写过不改(改参数只能在第一行写出来之前;台账「Project X 加两条臂」)。
#: `signed` = 参数由谁定:Jazz 签过才算他的票(台账「Project X ⓪ 票的参数由 Jazz 确认」)。
Z0_TICKETS: tuple[dict, ...] = (
    {"id": "PX-Z0-20261130-SEMI", "said": "2026-11-30", "signed": "Jazz 2026-11-30「我说可以」",
     "quote": "我判断未来几天都是 ai-半导体行业的反弹,有 20% 指数上升的机会",
     "basket": SEMI13, "entry": "2026-11-30", "stop": -0.08, "target": 0.20, "horizon": 10, "risk": 0.05},
)


# ── 纯函数 ──────────────────────────────────────────────────────────────────

def basket_index(closes: dict) -> "Any":
    """{symbol: Series(收盘)} → 等权、每日再平衡的篮子指数(共同交易日;第一天 = 1)。"""
    import pandas as pd
    df = pd.DataFrame(closes).dropna().sort_index()
    if len(df) < 2:
        return pd.Series(dtype=float)
    r = df.pct_change().iloc[1:].mean(axis=1)
    return pd.concat([pd.Series([1.0], index=[df.index[0]]), (1 + r).cumprod()])


def notional_fraction(t: dict) -> float:
    return float(min(t["risk"] / abs(t["stop"]), Z0_NOTIONAL_CAP))


def ticket_path(idx: "Any", t: dict) -> Optional[dict]:
    """一张票在篮子指数上的路径。进场 = `entry` 当天或之后第一个有收盘的日子;没有进场日 ⇒ None(还在等)。
    返回 {entry_d, f, cum: Series(进场后每个收盘的篮子涨跌), exit_d, reason(stop / target / horizon / open), touched_target}。"""
    import pandas as pd
    after = idx[idx.index >= pd.Timestamp(t["entry"])]
    if after.empty:
        return None
    e = after.index[0]
    base = float(after.iloc[0])
    cum = (after.iloc[1:] / base - 1.0)
    exit_d, reason = None, "open"
    for k, (d, c) in enumerate(cum.items(), start=1):
        if c <= t["stop"]:
            exit_d, reason = d, "stop"
        elif c >= t["target"]:
            exit_d, reason = d, "target"
        elif k >= t["horizon"]:
            exit_d, reason = d, "horizon"
        if exit_d is not None:
            break
    held = cum if exit_d is None else cum[cum.index <= exit_d]
    return {"entry_d": e, "f": notional_fraction(t), "cum": held, "exit_d": exit_d, "reason": reason,
            "touched_target": bool(len(held) and held.max() >= t["target"])}


def z0_nav(paths: list[dict], days: list, start: "Any") -> "Any":
    """⓪ 票账户的净值(工作日)。一张票的名义 = f × 进场前的净值;盈亏 = 名义 × 篮子进场后涨跌;平仓后冻结;进出各 10bp × 名义。"""
    import pandas as pd
    nav = pd.Series(1.0, index=[d for d in days if d >= start], dtype=float)
    if nav.empty:
        return nav
    for p in sorted([p for p in paths if p], key=lambda p: p["entry_d"]):
        e = p["entry_d"]
        before = nav[nav.index <= e]
        n0 = float(before.iloc[-1]) if len(before) else 1.0
        notional = p["f"] * n0
        pnl = pd.Series(0.0, index=nav.index)
        pnl[nav.index >= e] = -Z0_COST * notional                                  # 进场那天收盘付进场成本
        last = 0.0
        for d in nav.index[nav.index > e]:
            if d in p["cum"].index:
                last = float(p["cum"].loc[d])
            elif p["exit_d"] is not None and d > p["exit_d"]:
                pass                                                              # 平仓后冻结在最后那个值
            pnl.loc[d] = notional * last - Z0_COST * notional
            if p["exit_d"] is not None and d >= p["exit_d"]:
                pnl.loc[d] -= Z0_COST * notional                                  # 平仓那天起再扣一次出场成本
        nav = nav + pnl
    return nav


def flex_nav(px_crypto: "Any", equity: "Any", gold: "Any", start: "Any", reb: int, cost: float) -> "Any":
    """固定配比 T25、加密腿 = PX_CORE_X1;生产核。"""
    from src.data.universe import flex_alloc as fa
    legs = {"crypto": px_crypto, "equity": equity, "gold": gold}
    nav, _ = fa.dynamic_mix_nav(legs, lambda h, d: dict(fa.BASE_T25), reb=reb, cost=cost, start=start)
    return nav


def append_rows(book: str, arm: str, nav: "Any", done_last: Optional[str], as_of: str, rule: str, cutoff: str,
                stored_last: Optional[float] = None) -> list[dict]:
    """只追加 done_last 之后、≤ cutoff 的天;写过的不改。

    `stored_last` = 表里 done_last 那天的 nav。给了 ⇒ 第一条新行的 `ret` 对**表里的上一行**算(12-09):整段每轮重算,
    传统资产的收盘常晚到一天 ⇒ 重算出来的昨天与表里记下的昨天不是同一个数,而新行的 nav 取的是重算的水位 ——
    原来 `ret` 对重算的昨天算,于是表里 nav 的日变化 ≠ ret(实测 1,247 行里 158 行,最大 0.95 个点)。
    nav 不变(读的人都读 nav);变的只是 ret 的含义:= 这条记录相邻两行之间实际走了多少。"""
    rows, prev = [], None
    first = True
    for d, v in nav.items():
        ds = d.date().isoformat()
        if ds <= cutoff and not (done_last and ds <= done_last) and math.isfinite(float(v)):
            base = stored_last if (first and stored_last and stored_last > 0) else prev
            rows.append({"book": book, "arm": arm, "d": ds, "nav": float(v), "ret": (float(v) / base - 1) if base else None,
                         "as_of": as_of, "rule": rule})
            first = False
        prev = float(v)
    return rows


# ── 读库 / 写入 ────────────────────────────────────────────────────────────

async def _basket_closes(symbols: tuple, frm: str, cutoff: str, refresh: bool = True) -> tuple[dict, list[str]]:
    """eodhd 复权收盘;`refresh` 且最后一行落后于 ≤ cutoff 的最后一个工作日 ⇒ 就地整段重取一次
    (既有的 `tradfi_history.refresh_one`,不新增取数入口)。票平仓以后不再触发重取 —— 之后的平账日子等周更整段重取带进来。"""
    import pandas as pd
    from src.data.universe import forward_books as fb
    want = fb.last_weekday(cutoff)

    async def read() -> dict:
        out = {}
        for s in symbols:
            rows = await fb._get_all(f"ohlcv_daily?select=trade_date,close&source=eq.eodhd&symbol=eq.{s}&trade_date=gte.{frm}&order=trade_date")
            out[s] = pd.Series({pd.Timestamp(x["trade_date"]): float(x["close"]) for x in rows if x.get("close")}, dtype=float)
        return out
    closes = await read()
    stale = [s for s in symbols if closes[s].empty or closes[s].index[-1].date().isoformat() < want] if refresh else []
    notes = []
    if stale:
        from src.data.market.tradfi_history import default_todo, refresh_one
        by_key = {c.key: c for c in default_todo()}
        for s in stale:
            if s in by_key:
                await refresh_one(by_key[s], start=frm)
            else:
                notes.append(f"{s}: 不在取数清单里")
        closes = await read()
    return closes, notes


async def run_extra(cutoff: str) -> dict[str, Any]:
    """PX_T25_X1 与 PX_Z0 的前向行;只追加没写过的天。数据没到 ⇒ ok 照旧为真,notes 写明在等什么(不是故障)。"""
    import pandas as pd
    from src.api.store import supabase_upsert_table
    from src.data.universe import forward_books as fb
    if cutoff <= fb.PX_START:
        return {"ok": True, "waiting": f"从 {fb.PX_START} 收盘起"}
    have_rows = await fb._get_all(f"forward_book_nav?select=arm,d,nav&book=eq.{fb.PX_BOOK}&order=d")
    last = {}
    for r in have_rows:
        last[r["arm"]] = max(last.get(r["arm"], ""), r["d"])
    last_nav = {r["arm"]: float(r["nav"]) for r in have_rows if r.get("nav") is not None and r["d"] == last.get(r["arm"])}
    px = {r["d"]: float(r["nav"]) for r in have_rows if r["arm"] == "PX_CORE_X1"}
    rows, holds, notes, out = [], [], [], {}
    # 1) 组合臂
    if not px:
        notes.append(f"{FLEX_ARM}: 加密腿 PX_CORE_X1 还没有前向行")
    else:
        tf = await fb._flex_tradfi_legs(cutoff)
        if tf["equity"].empty or tf["gold"].empty:
            notes.append(f"{FLEX_ARM}: 股 / 金腿还没有前向数据")
        else:
            nav = flex_nav(pd.Series({pd.Timestamp(d): v for d, v in px.items()}), tf["equity"], tf["gold"],
                           pd.Timestamp(fb.PX_START), fb.FLEX_REB_DAYS, fb.COST_CRYPTO)
            rows += append_rows(fb.PX_BOOK, FLEX_ARM, nav, last.get(FLEX_ARM), fb.PX_START, RULE_PX_FLEX, cutoff,
                                stored_last=last_nav.get(FLEX_ARM))
    # 2) ⓪ 票臂
    status = []
    paths = []
    days: set = set()
    ts = pd.Timestamp(cutoff)

    def path_of(closes: dict) -> tuple:
        missing = sorted(s for s, v in closes.items() if v.empty)
        idx = pd.Series(dtype=float) if missing else basket_index({s: v[v.index <= ts] for s, v in closes.items()})
        return idx, missing, (ticket_path(idx, t) if len(idx) else None)
    for t in Z0_TICKETS:
        frm = (pd.Timestamp(t["entry"]) - pd.Timedelta(days=10)).date().isoformat()
        closes, n = await _basket_closes(tuple(t["basket"]), frm, cutoff, refresh=False)
        idx, missing, p = path_of(closes)
        if p is None or p["exit_d"] is None:                                     # 还开着 ⇒ 才值得去补最新收盘
            closes, n = await _basket_closes(tuple(t["basket"]), frm, cutoff, refresh=True)
            idx, missing, p = path_of(closes)
        notes += [f"{t['id']}: {x}" for x in n]
        days |= set(idx.index)
        paths.append(p)
        if p is None:
            status.append({"id": t["id"], "state": "等数据" if missing else "等进场收盘", **({"missing": missing} if missing else {})})
            continue
        st = {"id": t["id"], "entry_d": p["entry_d"].date().isoformat(), "f": round(p["f"], 4), "state": p["reason"],
              "basket_move": round(float(p["cum"].iloc[-1]), 4) if len(p["cum"]) else 0.0, "touched_target": p["touched_target"]}
        if p["exit_d"] is not None:
            st["exit_d"] = p["exit_d"].date().isoformat()
        status.append(st)
        open_days = [p["entry_d"]] + [d for d in p["cum"].index if p["exit_d"] is None or d < p["exit_d"]]
        for d in open_days:
            holds.append({"book": fb.PX_BOOK, "arm": Z0_ARM, "as_of": d.date().isoformat(), "key": t["id"], "weight": p["f"],
                          "note": "名义占进场前净值(收盘定)", "rule": RULE_PX_Z0})
    if any(paths):
        nav = z0_nav(paths, sorted(days), pd.Timestamp(fb.PX_START))
        rows += append_rows(fb.PX_BOOK, Z0_ARM, nav, last.get(Z0_ARM), fb.PX_START, RULE_PX_Z0, cutoff,
                            stored_last=last_nav.get(Z0_ARM))
    for t, rr, oc in (("forward_book_nav", rows, "book,arm,d"), ("forward_book_holdings", holds, "book,arm,as_of,key")):
        if rr:
            w = await supabase_upsert_table(t, rr, on_conflict=oc)
            if not w.ok:
                return {"ok": False, "why": f"写 {t} 失败:{(w.why or '')[:160]}"}
    out.update({"ok": True, "nav_written": len(rows), "tickets": status})
    if notes:
        out["notes"] = notes
    return out
