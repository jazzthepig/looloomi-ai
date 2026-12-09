"""账本连续性的常设检查 —— 每一本逐日账每天自己看一遍「这一行接得上上一行吗」(S-979)。

## 不变量

    nav_t = nav_{t-1} × (1 + ret_t) × (1 − cost_t)

`cost` 只有 `beta_core_nav` 有(它的 `daily_return` 是扣成本前的,调仓日 nav 多乘一个 `1 − cost`);其余表 cost = 0。
逐日日历的账(加密,一周七天)另加一条:相邻两行差一天。

## 为什么要有

12-09 的一次性清查在五张表里找到 25 处接缝:重放段和前向段各自成链,中间那一步没接上 —— L3 的重放证据因此被高估
(③ 约 +2 个点、组合层约 +5.3 个点)。**每个写入者各自都是对的**,错在两段之间;而此前没有任何东西每天看这一条,
是靠人撞见的。修完之后全部 21 本活账、全部历史上这条不变量成立(唯一的例外是 ① 在 9–10 月的三次隔日记账,
`interval_hours` 里有记录)。这个模块让它**保持**成立:哪天断了,当天的 `loop_attempt` 就是红的,带着断在哪一行。

## 判据在库里,一处

判据是 SQL 函数 `nav_chain_breaks(p_since, p_tol)`(迁移 `2026-12-09_nav_chain_breaks.sql`)—— 循环和人查的是同一个东西:

    select * from nav_chain_breaks();                       -- 最近 7 天
    select * from nav_chain_breaks(date '2025-01-01');      -- 全部历史

这里只做两件事:调用它,把结果整理成回执。**读不到 ≠ 没断**:函数调不通时这一轮记故障,不记通过。

加一本新账:在迁移的 union 里加一行,在 `CHAIN_TABLES` 里加名字(`tests/test_chain_check.py` 校验两边是同一份清单)。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

RPC = "nav_chain_breaks"
#: 每轮往回看几天。断链不会自己消失,7 天足够一个长周末里的人看到它。
LOOKBACK_DAYS = 7
#: 回执里最多带几条(其余只进计数)。
MAX_LISTED = 20
#: 函数里 union 的表 —— 与迁移文件是同一份清单。
CHAIN_TABLES: tuple[str, ...] = (
    "beta_core_nav", "beta_plus_daily", "carry_hl_daily", "cis_tilt_daily", "core_cap_daily", "core_variants_daily",
    "feature_arms_daily", "meta_allocator_daily", "multiplier_daily", "portfolio_layer_daily", "tokenization_tilt_daily",
    "treatment_tilt_daily", "short_paper_money", "allocation_nav_daily", "r_money_daily", "r_money_daily_v4",
    "forward_book_nav", "world50_book_nav", "system_account_daily", "spec_account_daily", "live_account_daily",
)
KINDS = ("chain", "day_gap", "null_ret", "bad_nav")


def summarize(rows: Optional[list], since: str) -> dict[str, Any]:
    """纯函数:函数返回的行 → 回执。

    - `rows` 不是 list ⇒ 没查成 ⇒ `ok=False`(**读不到不是通过**);
    - 0 行 ⇒ `ok=True`;
    - 有行 ⇒ `ok=False`,`why` 说出断在哪几本、最近的一处在哪一行,`breaks` 带前 `MAX_LISTED` 条。
    """
    if not isinstance(rows, list):
        return {"ok": False, "status": "error", "since": since, "n": None,
                "why": f"{RPC} 调不通 —— 这一轮没查成,不是没有断链"}
    bad = [r for r in rows if isinstance(r, dict)]
    if not bad:
        return {"ok": True, "status": "ok", "since": since, "n": 0, "tables": len(CHAIN_TABLES),
                "why": f"{len(CHAIN_TABLES)} 本账自 {since} 起每一行都接得上"}
    by_table: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    for r in bad:
        by_table[str(r.get("tbl"))] = by_table.get(str(r.get("tbl")), 0) + 1
        by_kind[str(r.get("kind"))] = by_kind.get(str(r.get("kind")), 0) + 1
    first = max(bad, key=lambda r: (str(r.get("d")), str(r.get("tbl")), str(r.get("key"))))
    where = f"{first.get('tbl')}[{first.get('key')}] {first.get('d')} {first.get('kind')}"
    if first.get("gap_bp") is not None:
        where += f"(差 {first.get('gap_bp')}bp)"
    listed = sorted(bad, key=lambda r: (str(r.get("d")), str(r.get("tbl")), str(r.get("key"))), reverse=True)[:MAX_LISTED]
    return {"ok": False, "status": "error", "since": since, "n": len(bad), "by_table": by_table, "by_kind": by_kind,
            "breaks": [{k: r.get(k) for k in ("tbl", "key", "d", "kind", "nav", "prev_nav", "ret", "cost", "gap_bp", "prev_d")}
                       for r in listed],
            "why": f"账本断链 {len(bad)} 处,{len(by_table)} 本:{', '.join(sorted(by_table))};最近一处 {where}"}


#: 证据面上「连续性」一段的查起点:所有账本都晚于这一天 ⇒ 等于全部历史。
PUBLIC_SINCE = "2025-01-01"

PUBLIC_RULE = ("nav(t) = nav(t-1) x (1 + return(t)) x (1 - cost(t)) on every row of every record; cost is recorded on the "
               "rebalance days of one record whose stored return is before cost, and is 0 elsewhere. Records kept on a "
               "daily calendar must also have no missing day.")
PUBLIC_VERIFY = ("Each day's forward rows are anchored: GET /api/v1/proof/anchors/{d} returns the payload, its SHA-256 and an "
                 "OpenTimestamps proof. Take two consecutive days' payloads and recompute the rule on any record yourself.")
PUBLIC_NOTE = ("A check that could not run is reported as unavailable, never as zero findings. A multi_day_mark is a row whose "
               "return covers more than one day (the record was marked late; the row says so) - disclosed, not a break.")


def public_integrity(rows: Optional[list], now_iso: str) -> dict[str, Any]:
    """纯函数。库函数对全部历史的结果 → 证据面上的一段(对外:不带台账编号、不下结论句)。

    - 没查成(不是 list)⇒ `status = unavailable`,**不给任何计数** —— 读不到不是 0 处;
    - `chain_breaks` 只数链断 / 字段不成立的行;隔日记账(day_gap)单列成 `multi_day_marks`,带上是哪一行 ——
      那是如实记下的晚到,不是断链,但外人有权看到。
    """
    if not isinstance(rows, list):
        return {"status": "unavailable", "why": "the continuity check could not be read - this is not a pass",
                "rule": PUBLIC_RULE, "how_to_verify": PUBLIC_VERIFY}
    bad = [r for r in rows if isinstance(r, dict)]
    breaks = [r for r in bad if r.get("kind") != "day_gap"]
    marks = [r for r in bad if r.get("kind") == "day_gap"]
    pick = lambda r: {"record": r.get("tbl"), "key": r.get("key") or None, "d": r.get("d"), "prev_d": r.get("prev_d")}  # noqa: E731
    return {"status": "ok", "records": len(CHAIN_TABLES), "checked_from": PUBLIC_SINCE, "checked_at": now_iso,
            "chain_breaks": len(breaks),
            "breaks": [{**pick(r), "kind": r.get("kind"), "gap_bp": r.get("gap_bp")}
                       for r in sorted(breaks, key=lambda r: str(r.get("d")), reverse=True)[:MAX_LISTED]],
            "multi_day_marks": [pick(r) for r in sorted(marks, key=lambda r: str(r.get("d")), reverse=True)[:MAX_LISTED]],
            "rule": PUBLIC_RULE, "how_to_verify": PUBLIC_VERIFY, "note": PUBLIC_NOTE}


async def load_public_integrity() -> dict[str, Any]:
    from src.api.store import supabase_rpc
    rows = await supabase_rpc(RPC, {"p_since": PUBLIC_SINCE})
    return public_integrity(rows, datetime.now(timezone.utc).isoformat(timespec="seconds"))


async def run_once(today: Optional[str] = None) -> dict[str, Any]:
    from src.api.store import supabase_rpc

    d = datetime.fromisoformat(today).date() if today else datetime.now(timezone.utc).date()
    since = (d - timedelta(days=LOOKBACK_DAYS)).isoformat()
    rows = await supabase_rpc(RPC, {"p_since": since})
    return summarize(rows, since)
