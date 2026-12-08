"""证据面(T-053):把 ① 与每本账的前向证据按证据等级摆到门外 —— 外部 agent 一次调用就能回答
「哪本账有前向证据、相对 ① 怎样、配置层为什么给它这个权重」。

口径与配置层(L3)完全相同:窗口 = `allocator.INCEPTION` 起(或账本自己的首日,取晚者),
超额 = 账本日收益 − ① 日收益,下界 = l3-v2 的任意时刻有效下界(不是固定 2 标准误)。
**这里不下任何结论句** —— 每个数字旁边写清楚它是哪一类证据,读者自己判断(S-491 的教训)。

证据等级:
    forward          前向记录,且已满 MIN_DAYS 天(能进配置层的门槛检查)
    forward_young    前向记录,不满 MIN_DAYS 天(只描述,不评估)
    caveat           账本有已知问题,数字不可信(写明原因)
    retired          按设计退役
    frozen           冻结(S-631):停写新行,记录保留,可恢复
    no_record        读不到 NAV(不是 0)
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

import pandas as pd

from src.data.allocation.allocator import CORE, INCEPTION, MIN_DAYS, evidence, forward_window


def evidence_class(status: str, caveat: str, n_days: int) -> str:
    if status == "retired_by_design":
        return "retired"
    if status == "frozen":
        return "frozen"
    if caveat:
        return "caveat"
    return "forward" if n_days >= MIN_DAYS else "forward_young"


def proof_rows(books: list, navs: Mapping[str, Optional[pd.Series]], core: Optional[pd.Series],
               alloc: Mapping[str, Mapping[str, Any]], asof: pd.Timestamp) -> list[dict]:
    """纯函数。`books`:登记表的 Book;`alloc`:配置层最新一天 {book: {weight, d}}。"""
    core_w = forward_window(core, asof)
    out = []
    for b in books:
        nav = navs.get(b.id) if b.id != CORE else core
        row: dict[str, Any] = {"id": b.id, "layer": b.layer, "name": b.name, "thesis": b.cause}
        if nav is None or nav.dropna().empty:
            row.update({"evidence_class": "no_record", "note": "NAV could not be read - this is not a zero"})
            out.append(row)
            continue
        w = forward_window(nav, asof)
        ev = evidence(w, core_w) if b.id != CORE else {"n_days": max(0, len(w.dropna()) - 1) if w is not None else 0}
        n = int(ev.get("n_days") or 0)
        s = w.dropna() if w is not None else pd.Series(dtype=float)
        total = float(s.iloc[-1] / s.iloc[0] - 1) if len(s) >= 2 else None
        cs = core_w.dropna() if core_w is not None else pd.Series(dtype=float)
        seg = cs[(cs.index >= s.index[0]) & (cs.index <= s.index[-1])] if len(s) >= 2 and len(cs) else cs.iloc[0:0]
        core_ret = float(seg.iloc[-1] / seg.iloc[0] - 1) if len(seg) >= 2 else None
        a = alloc.get(b.id) or {}
        klass = evidence_class(b.status, b.caveat, n)
        # 12-07:不满 MIN_DAYS 天的书不给年化值 —— 页面本来就不年化,但接口和 MCP 给了 agent:4 天的书写着 +558%/年。
        # 年化的是噪声;GIPS 也不许不满一年的收益年化。配置层自己用 evidence(),不读这里。
        # 判据是天数,不是等级:带警示 / 冻结的书一样会把 5 天年化成 +1525%/年(上线当天实测 r_v4)。
        young = n < MIN_DAYS
        row.update({
            "evidence_class": klass,
            "caveat": b.caveat or None,
            "window": [s.index[1].date().isoformat(), s.index[-1].date().isoformat()] if len(s) >= 2 else None,   # 首日是收益的起点,不算一天
            "forward_days": n,
            "total_return": total,
            "core_return_same_window": core_ret,
            "excess_vs_core": (total - core_ret) if total is not None and core_ret is not None else None,
            "excess_ann": None if young else ev.get("mu"), "excess_vol_ann": None if young else ev.get("sigma"),
            "anytime_lower_bound_ann": None if young else ev.get("mu_lo_cs"),
            "l3_weight": a.get("weight", 0.0 if b.id != CORE else None),
            "l3_as_of": a.get("d"),
        })
        if b.layer == "⓪":                                 # S-968:⓪ 的尺 —— 回撤削掉多少、水下多久,对 ① 同一段
            from src.data.accounting.pods import zero_view
            z = zero_view(w, core_w)
            row["zero_ruler"] = None if z.get("stop_state") == "unreadable" else \
                {k: z.get(k) for k in ("max_dd", "core_max_dd", "dd_cut", "uw_days", "core_uw_days")}
        out.append(row)
    return out


HOW_TO_READ = {
    "window": f"The allocation layer's forward window: from {INCEPTION} (or the book's first day, whichever is later). "
              "Earlier history is not shown here - some of it is after-the-fact replay, not evidence.",
    "excess_vs_core": "Book total return minus the core's (24 names, market-cap weighted, spot only; single coin capped at 40% until 2026-10-12, uncapped since) "
                      "over the same window. The benchmark is always holding the core, never zero.",
    "excess_ann": f"Mean daily excess over the core, annualised (excess_vol_ann: its volatility). Null for any book with fewer "
                  f"than {MIN_DAYS} forward days, whatever its evidence class: an annualised figure from a few days is noise (four "
                  f"days can read as several hundred percent a year), so it is withheld rather than shown. Use excess_vs_core, "
                  f"the period figure, instead.",
    "anytime_lower_bound_ann": "Anytime-valid lower bound on the mean daily excess, annualised: re-checking it daily does not "
                               f"inflate it. The allocation layer admits a book on either of two paths: forward - this bound is "
                               f"> 0 with at least {MIN_DAYS} forward days (the minimum to estimate a variance, not a waiting "
                               f"period); or simulated - a point-in-time replay whose sealed holdout (never used to tune the rule) "
                               f"ranks at or above the 95th percentile of 1,000 random timings with a positive anytime lower bound, "
                               f"unless forward evidence then turns significantly negative. Weights are shrunk toward 0 first.",
    "evidence_class": f"forward | forward_young (< {MIN_DAYS} forward days, descriptive only) | caveat (known issue, numbers "
                      "not reliable) | retired | frozen (no new rows since the freeze date; the record is kept) | "
                      "no_record (could not be read - not a zero).",
    "l3_weight": "Weight the allocation layer gave this book on its latest day; the core takes the rest.",
    "zero_ruler": "Layer-zero books only (the core held or moved to cash by a cycle call - the system's checklist, or the "
                  "owner's own call). Their ruler is how much drawdown they cut and how long they stay under water, against "
                  "holding the core over the same days: max_dd vs core_max_dd, dd_cut (positive = shallower), uw_days vs "
                  "core_uw_days. They never take capital from the core automatically; acting on them is a human decision.",
    "vs_random": "Tilt books with a cross-sectional signal only (ledger S-975). Where the book's excess over the core sits among "
                 "random tilts of the same strength on the same base, schedule and cost, with each rebalance day's signal "
                 "shuffled across the names (200 replays from 2023, 500 over the forward window). pct_vs_random 0.95 or more on "
                 "the replay = the signal's cross-section beat random picking in simulation; the forward figure is descriptive "
                 "while there are few rebalances. random_p50 / random_p95 = the random tilts' excess. It separates picking well "
                 "from merely leaning away from the core's largest name.",
}

#: 证据面的账本 id → selection_null_weekly 里的账本(S-975;只有带截面信号的倾斜账本)
VS_RANDOM_BOOK = {"cis_tilt": "cis_a1_u"}


def attach_vs_random(rows: list[dict], sel_rows: list[Mapping]) -> list[dict]:
    """纯函数。每本有本底的账本挂上最近一次的 {replay, forward}(读不到 ⇒ 不挂,不是 0)。其余行原样。"""
    latest: dict[tuple[str, str], Mapping] = {}
    for r in sel_rows or []:
        k = (str(r.get("book")), str(r.get("window")))
        if k not in latest or str(r.get("d")) > str(latest[k].get("d")):
            latest[k] = r
    out = []
    for row in rows:
        book = VS_RANDOM_BOOK.get(row.get("id"))
        got = {w: latest.get((book, w)) for w in ("replay", "forward")} if book else {}
        if got and any(got.values()):
            row = {**row, "vs_random": {w: ({"pct_vs_random": g.get("pct_vs_random"), "random_p50": g.get("random_p50"),
                                             "random_p95": g.get("random_p95"), "actual_excess": g.get("actual_excess"),
                                             "n": g.get("n"), "n_rebal": g.get("n_rebal"),
                                             "window": [str(g.get("window_start"))[:10], str(g.get("window_end"))[:10]],
                                             "as_of": str(g.get("d"))[:10]} if g else None)
                                        for w, g in got.items()}}
        out.append(row)
    return out
