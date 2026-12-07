"""证据面的「其他产品线」(T-112):World50、山寨龙头腿、灵活组合三本前向账本,外加真钱账户(10-29,P1)。

它们**不在登记表 BOOKS 里** —— 登记表的每一本都是配置层(L3)的候选,超额一律对 ①;
这三本是另一条产品线,各有各的基准(World50 的 EW×Mom 对 EW,龙头腿的挑法对门内等权),
放进 L3 会让 World50 和加密账本在同一个凯利里抢权重,那不是 Jazz 定的结构(灵活组合 35 / 50 / 15 是恒定配比)。

口径与 `proof.proof_rows` 一致:前向窗口从开账日起(开账日是第一天收益的起点)、超额 = 日收益之差、
任意时刻有效下界用配置层同一个 `evidence`。开账之前每一行写 `not_started` 与开账日,不写空。
**不下结论句**(S-491)。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional

import pandas as pd

from src.data.allocation.allocator import MIN_DAYS, evidence
from src.data.universe.world50_book import OPEN_DATE as WORLD50_OPEN   # 10-29:World50 不等 12-31,10-28 收盘开账

FORWARD_START = "2026-12-31"
#: 12-07 Jazz:「不算数。之前那个是试错盘」—— 10-30 → 11-30 的真钱是试错盘,真钱的前向记录从系统子账的基准日起
#: (`system_account.BASE_D`;第一天收益 = 12-01)。字面量而不是 import:system_account 在这里只在函数里懒加载(避免循环)。
SYSTEM_RECORD_START = "2026-11-30"


@dataclass(frozen=True)
class Line:
    id: str
    line: str
    name: str
    thesis: str
    series: str                 # navs 里的键
    benchmark: Optional[str]    # navs 里的键;None = 只报自身
    also: tuple[str, ...] = ()  # 另报的同窗口对照(只给收益,不算下界)
    start: str = FORWARD_START  # 开账日(交易层 S-600 早于 12-31)


LINES: tuple[Line, ...] = (
    # S-961(Jazz 12-02「整体升级」):World50 的默认 = 等权。动量倾斜在 4 周到 12 个月的每一种回看上都没有比等权好
    # (S-584 / S-955 / S-959),留作记录;前向账本两臂照记,规则不改。
    Line("world50_ew", "world50", "World50 equal weight (default)",
         "The 50 largest listed assets (companies, gold, crypto) held equally; the World50 default.", "world50:EW", None, (),
         WORLD50_OPEN),
    Line("world50_ewxmom", "world50", "World50 equal weight, momentum-tilted (quarterly 6 + 12 month) - kept as a record",
         "The same 50 assets tilted toward the stronger half; no look-back from four weeks to twelve months has beaten "
         "equal weight, so the tilt is recorded, not offered.",
         "world50:EWxMom", "world50:EW", (), WORLD50_OPEN),
    Line("alt_top6", "alt_leaders", "Alt leaders, six by fundamentals + flows + size - volatility",
         "Inside the leader gate (top 15 non-BTC, calm, not diluting), pick six by the pre-registered score.",
         "alt_leaders:TOP6", "alt_leaders:GATE_EW", ("alt_leaders:ETH", "core")),
    Line("alt_fo6", "alt_leaders", "Alt leaders, six by fundamentals + flows",
         "Same gate; pick six by fundamentals and flows only.",
         "alt_leaders:FO6", "alt_leaders:GATE_EW", ("alt_leaders:ETH", "core")),
    Line("alt_gate_ew", "alt_leaders", "Alt leader gate, equal weight",
         "Every name that passes the leader gate, held equally; the reference for both pickers.",
         "alt_leaders:GATE_EW", "core", ("alt_leaders:ETH",)),
    Line("flex_35_50_15", "flex", "Flexible mix at its constant weights: 35% core crypto / 50% World50 / 15% cash",
         "A constant mix of the two forward books; the allocation engine did not separate from it.",
         "flex:CONST_35_50_15", None, ("core", "world50:EWxMom")),
    Line("flex_x1v_t25", "flex", "Flexible mix at the -25% drawdown tier: 30% crypto (core, trend rules) / 30% global equities / 20% gold / 20% cash",
         "The mix the simulations put at a worst-5% drawdown of about -25% with the crypto leg on the trend rules; the tier used until execution is live.",
         "flex_x1v:T25", "flex_x1v:H_T25", ("flex_x1v:T35",), "2026-10-16"),
    Line("t25_live", "flex", "Real money: the live account at the -25% tier",
         "The system's own sub-ledger in the live account, marked once a day from the host's own readings and anchored. The "
         "record opens on 2026-11-30, the sub-ledger's base; the account's first month (2026-10-30 to 2026-11-30) was a trial "
         "run and is not part of it. Four legs: crypto on the risk desk's exposure, global equities and gold as tokenised spot, "
         "cash held as a stablecoin (its yield part is not built yet); the R-v2 ticket sleeve trades inside the same account; "
         "the owner's separate trades and their capital are excluded. The gap to the paper tier is the implementation "
         "shortfall, shown as it is.",
         "live:T25", "flex_x1v:T25", ("flex_x1v:H_T25",), SYSTEM_RECORD_START),
    Line("tom_core_x1v", "tom_trader", "Trend trader on the crypto core: add on profit, out on a 20-day low, smaller when volatility runs hot",
         "Long and adding only while the core is making money; out entirely on a 20-day low; exposure scaled down when volatility is "
         "above its own two-year norm; small bear-rally positions that are closed at +15%.",
         "tom_trader:CORE_X1V", "tom_trader:CORE_H", ("tom_trader:CORE_FB", "tom_trader:CORE_F"), "2026-10-16"),
    Line("tom_btc_x1v", "tom_trader", "Trend trader on BTC (same rules)", "The same rules on BTC alone; flat, rally and short variants recorded beside it.",
         "tom_trader:BTC_X1V", "tom_trader:BTC_H", ("tom_trader:BTC_FB", "tom_trader:BTC_F", "tom_trader:BTC_S50"), "2026-10-16"),
    Line("tom_eth_x1v", "tom_trader", "Trend trader on ETH (same rules)", "The same rules on ETH alone; flat, rally and short variants recorded beside it.",
         "tom_trader:ETH_X1V", "tom_trader:ETH_H", ("tom_trader:ETH_FB", "tom_trader:ETH_F", "tom_trader:ETH_S50"), "2026-10-16"),
)


def _window(s: Optional[pd.Series], asof: pd.Timestamp, start: str = FORWARD_START) -> Optional[pd.Series]:
    if s is None:
        return None
    s = s.dropna().sort_index()
    return s[(s.index >= pd.Timestamp(start)) & (s.index <= asof)]


def _ret(s: Optional[pd.Series]) -> Optional[float]:
    if s is None or len(s) < 2:
        return None
    return float(s.iloc[-1] / s.iloc[0] - 1)


def _same_window(ref: Optional[pd.Series], w: pd.Series) -> Optional[pd.Series]:
    if ref is None or len(w) < 2:
        return None
    r = ref.dropna().sort_index()
    seg = r[(r.index >= w.index[0]) & (r.index <= w.index[-1])]
    if len(seg) < 2 or (seg.index[0] - w.index[0]).days > 3 or (w.index[-1] - seg.index[-1]).days > 3:
        return None
    return seg


def other_line_rows(navs: Mapping[str, Optional[pd.Series]], asof: pd.Timestamp,
                    lines: tuple[Line, ...] = LINES, start: str = FORWARD_START) -> list[dict[str, Any]]:
    """纯函数。`navs`:{'world50:EW': Series, 'alt_leaders:TOP6': Series, ..., 'core': Series}。"""
    out = []
    for ln in lines:
        st = ln.start if ln.start != FORWARD_START else start
        row: dict[str, Any] = {"id": ln.id, "line": ln.line, "name": ln.name, "thesis": ln.thesis,
                               "opens": st, "benchmark": ln.benchmark, "live": ln.series.startswith("live:")}
        if asof < pd.Timestamp(st):
            row.update({"evidence_class": "not_started", "note": f"Forward record opens on {st}; nothing is recorded before it."})
            out.append(row)
            continue
        w = _window(navs.get(ln.series), asof, st)
        if w is None or w.empty:
            row.update({"evidence_class": "no_record", "note": "NAV could not be read - this is not a zero"})
            out.append(row)
            continue
        n = max(0, len(w) - 1)
        young = n < MIN_DAYS                                     # 12-07:与 proof_rows 同一条 —— 不满 MIN_DAYS 不给年化值
        row.update({"evidence_class": "forward" if n >= MIN_DAYS else "forward_young", "forward_days": n,
                    "window": [w.index[1].date().isoformat(), w.index[-1].date().isoformat()] if len(w) >= 2 else None,
                    "total_return": _ret(w)})
        if ln.benchmark:
            b = _same_window(navs.get(ln.benchmark), w)
            br = _ret(b)
            ev = evidence(w, b) if b is not None else {"n_days": 0}
            row.update({"benchmark_return_same_window": br,
                        "excess_vs_benchmark": (row["total_return"] - br) if row["total_return"] is not None and br is not None else None,
                        "excess_ann": None if young else ev.get("mu"), "excess_vol_ann": None if young else ev.get("sigma"),
                        "anytime_lower_bound_ann": None if young else ev.get("mu_lo_cs")})
        row["also_same_window"] = {k: _ret(_same_window(navs.get(k), w)) for k in ln.also}
        out.append(row)
    return out


HOW_TO_READ_OTHER = {
    "line": "Product lines kept apart from the crypto allocation layer: each has its own benchmark and none competes for "
            "the core's weight.",
    "opens": "The forward record starts on this date. Earlier numbers anywhere else are replay, not evidence.",
    "excess_vs_benchmark": "Total return minus the named benchmark's over the same window (world50: momentum tilt vs equal "
                           "weight; alt leaders: each picker vs every name in the gate; the gate vs the crypto core).",
    "also_same_window": "Other references over the same window, returns only (ETH, the crypto core, the World50 book).",
    "live": "true = a real account marked from its own readings (returns only; dollar amounts are not published). "
            "Everything else on this surface is a paper record.",
}


async def load_other_navs() -> dict[str, pd.Series]:
    """world50_book_nav 与 forward_book_nav → {'world50:EW': ..., 'alt_leaders:TOP6': ..., 'flex:CONST_35_50_15': ...}。"""
    from src.data.style.header import _read_all
    out: dict[str, pd.Series] = {}
    for table, book_col in (("world50_book_nav", None), ("forward_book_nav", "book")):
        sel = "d,arm,nav" + (",book" if book_col else "")
        rows = await _read_all(table, {"select": sel, "order": "d.asc"})
        groups: dict[str, list] = {}
        for r in rows or []:
            if r.get("nav") is None:
                continue
            key = f"{r['book'] if book_col else 'world50'}:{r['arm']}"
            groups.setdefault(key, []).append((r["d"], float(r["nav"])))
        for k, pts in groups.items():
            s = pd.Series([v for _, v in pts], index=pd.to_datetime([d for d, _ in pts]))
            out[k] = s[~s.index.duplicated(keep="last")].sort_index()
    # 真钱账户(只出收益,不出美元额):nav 为空的那天不画(链断 / 出入金认不出,note 里写着)。
    # 12-05:读系统业绩(`system_account.system_nav_rows`)—— 12-01 起账户里有 Jazz 的手动交易与他的本金,
    # 账户整体的 nav(12-03 +202%)不是系统的业绩,不能挂在公开的真钱线上。
    from src.data.accounting.system_account import system_nav_rows
    pts = [(r["d"], r["nav"]) for r in await system_nav_rows()]
    if pts:
        out["live:T25"] = pd.Series([v for _, v in pts], index=pd.to_datetime([d for d, _ in pts])).sort_index()
    return out
