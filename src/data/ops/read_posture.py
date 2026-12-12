"""读权限姿态的常设检查 —— 库里「匿名实际读得到什么」每天对一次名单(S-983)。

## 为什么

`weekly_letters` 的建表迁移(11-03)漏了 RLS;11-13 定「研究数据的可读清单」时把它从清单里拿掉了,而库里匿名一直读得到 ——
五个星期,直到 12-09 翻 Supabase 的安全顾问才看见(当时 0 行;写进周信之后就是另一回事)。
**清单是写下来的决定,库是实际的门;没有任何东西每天把两者对一次。**

## 查三件事(库函数 `read_posture()`,一次调用)

1. 公开 schema 里**没有**不开 RLS 的表(新表漏写 RLS 的那一类,当天就红);
2. 匿名实际读得到的对象 ⊆ `lane_read_allowlist.json` ∪ `DB_ONLY`(库比清单多开了什么);
3. `DB_ONLY` 里登记的例外仍然成立(登记了就要真用着,不留空名额)。

清单里有、库里匿名读不到的对象**不算问题**(只列出来):那些只经 `/lane` 入口由服务端代读,正是 11-13 那条路的终点 ——
三步切换做完之后,匿名应当什么都读不到。回执里另带一条 `named_reads_7d`:具名入口最近 7 天有没有人用过。

**2026-12-12(UTC)第三步做完了**(Jazz「好的 关掉」,台账 S-1008,迁移 `2026-12-12_close_anon_read`):125 条匿名读策略删掉,
表 / 视图 / 物化视图 / 函数对 anon、authenticated 的权限全部收回。从此 `ANON_CLOSED = True`:清单只管 `/lane` 入口由服务端代读什么,
**不再给匿名开门** —— 第 2 条变成「匿名读得到的 ⊆ DB_ONLY」,而 DB_ONLY 是空的。

读不到 ⇒ 这一轮记故障,不记通过。只读,不改任何权限。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

RPC = "read_posture"
#: 库里匿名可读、而 `/lane` 清单不列的对象 —— 每一个都要有理由。
DB_ONLY: dict[str, str] = {}
#: 12-12 关掉匿名读之后为真:清单不再意味着匿名读得到(见模块说明)。
ANON_CLOSED = True
MAX_LISTED = 30


def allowlist() -> frozenset:
    p = Path(__file__).resolve().parents[2] / "api" / "lane_read_allowlist.json"
    return frozenset(json.loads(p.read_text(encoding="utf-8"))["objects"])


def judge(rows: Optional[list], allow: frozenset, db_only: Optional[dict] = None,
          closed: Optional[bool] = None) -> dict[str, Any]:
    """纯函数。`read_posture()` 的行 + 清单 → 回执。`closed`(默认 `ANON_CLOSED`):匿名读已关 ⇒ 清单不算放行。"""
    db_only = DB_ONLY if db_only is None else db_only
    closed = ANON_CLOSED if closed is None else closed
    if not isinstance(rows, list) or not rows:
        return {"ok": False, "status": "error", "why": f"{RPC} 调不通或返回空 —— 这一轮没查成,不是没有问题"}
    rel = [r for r in rows if isinstance(r, dict) and r.get("name")]
    no_rls = sorted(r["name"] for r in rel if r.get("kind") in ("r", "p") and not r.get("rls"))
    readable = {r["name"] for r in rel if r.get("anon_readable")}
    extra = sorted(readable - set(db_only) - (frozenset() if closed else allow))
    stale = sorted(set(db_only) - readable)
    problems = []
    if no_rls:
        problems.append(f"{len(no_rls)} 张表没开 RLS:{', '.join(no_rls[:8])}")
    if extra:
        problems.append(f"{len(extra)} 个对象匿名读得到" + ("(匿名读 12-12 已关)" if closed else "而不在清单里")
                        + f":{', '.join(extra[:8])}")
    if stale:
        problems.append(f"{len(stale)} 个登记的例外已不成立(从 DB_ONLY 里撤掉):{', '.join(stale[:8])}")
    out = {"ok": not problems, "status": "ok" if not problems else "error", "n_relations": len(rel),
           "n_anon_readable": len(readable), "n_allowlist": len(allow), "no_rls": no_rls[:MAX_LISTED],
           "readable_not_in_allowlist": extra[:MAX_LISTED], "stale_exceptions": stale,
           "allowlist_only": sorted(allow - readable)[:MAX_LISTED]}
    out["why"] = (";".join(problems) if problems else
                  (f"{len(rel)} 个关系都开了 RLS;匿名什么都读不到(12-12 已关;清单 {len(allow)} 个只经 /lane 由服务端代读)"
                   if closed else
                   f"{len(rel)} 个关系都开了 RLS;匿名读得到的 {len(readable)} 个都在清单({len(allow)})或登记的例外({len(db_only)})里"))
    return out


async def run_once() -> dict[str, Any]:
    from src.api.store import supabase_rpc
    from src.data.vector.market_state_writer import _sb_get
    out = judge(await supabase_rpc(RPC, {}), allowlist())
    try:                                                # 具名入口有没有人在用(只描述;11-13 的三步切换做到哪了)
        since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        rd = await _sb_get("data_access_log", {"select": "reader", "at": f"gte.{since}", "limit": "1"})
        out["named_reads_7d"] = bool(rd.rows) if rd.ok else None
    except Exception:                                   # noqa: BLE001
        out["named_reads_7d"] = None
    return out
