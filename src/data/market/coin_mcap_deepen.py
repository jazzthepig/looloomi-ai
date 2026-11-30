"""`cg_coin_mcap_daily` 往前补到 CoinGecko 有数据的第一天(Seth 的 ingestion 道;Jazz 11-30「今天可以暴力拉取一些数据」)。

## 为什么

`cg_coin_mcap_daily`(coin_id 键,859 个币)几乎都是浅的:写它的几条路各有自己的起点 —— `cg_channels` 从 2020-01-01、
`perp_mcap_backfill` 从 2022-12-01、别的从 2025 / 2026 —— 于是 80 个币从 2026-09-14 起、42 个从 2025-09-01 起,
只有 22 个到 2019-12-31。两件事因此做不了:
- **⓪ 的 2018**:`state_daily.stable_supply_30d` 读的就是这张表的 tether + usd-coin(全链市值,含 Omni 上的 USDT),
  从 2020-01 才有 ⇒ RULEBOOK 里 ⓪ 的尺「2018 / 2022 / 2025-26 三段崩塌」的第一段一直判不了(S-932 / S-937)。
- **单币研究的 2018 熊市**:山寨的价格 / 市值大多从 2020 甚至更晚才有。

## 规则

- 同表、同源、同解析:`market_chart/range`(daily)→ `parse_market_chart`(00:00 UTC 的点 = 前一天收盘),`source = coingecko_pro_market_chart`,
  主键 (coin_id, d)。**只写每个币现有第一天之前的日子,不碰任何已有行。**
- 接缝核对:取回的序列在「现有第一天」那天的价格,与库里那一行比,相对差 ≤ 2% 才写(同一个 coin_id 理应是同一条序列;
  对不上 = CoinGecko 那边换了口径或 id 指向变了,不写,记原因)。那一天没有点(CoinGecko 缺)⇒ 记「接缝核不了」,同样不写。
- 走闸门(`data_layer.get_cg_market_chart_range`,`cache=False`:进程内缓存不淘汰,几百个多年序列会把容器内存吃满)。
- 每币一次请求,间隔 `PACE_S`;每轮最多 `TIME_BUDGET_S`;做过的币按版本记在 loop_attempt(detail.done),重启接着做;
  闸门拒绝(熔断 / 预算)⇒ 这一轮停,不记成做过。

## 判活

    select count(*), min(d) from cg_coin_mcap_daily where d < '2019-12-31';
    select coin_id, min(d) from cg_coin_mcap_daily where coin_id in ('tether', 'usd-coin', 'bitcoin') group by 1;
    select detail->'remaining', detail->'already_done' from loop_attempt where loop_name = '_coin_mcap_deepen_loop' order by at desc limit 1;
"""
from __future__ import annotations

import asyncio
import time
from datetime import date, datetime, timezone
from typing import Any, Optional

TABLE = "cg_coin_mcap_daily"
WRITES_TABLES = (TABLE,)
LOOP_NAME = "_coin_mcap_deepen_loop"
SOURCE = "coingecko_pro_market_chart"          # = cg_channels.SOURCE / perp_mcap_backfill.SOURCE
VERSION = 1
START = "2013-04-28"                           # CoinGecko 最早的日线
PACE_S = 0.6
TIME_BUDGET_S = 12 * 60
CHECKPOINT_EVERY = 25
SEAM_MAX_GAP = 0.02
#: 先做这几个:⓪ 的稳定币一维与 ① 的两头(其余按第一天从早到晚)
FIRST = ("tether", "usd-coin", "bitcoin", "ethereum")


def _ts(d: str) -> int:
    return int(datetime.combine(date.fromisoformat(d), datetime.min.time(), tzinfo=timezone.utc).timestamp())


def plan(first_days: list[dict], done: dict[str, str], start: str = START) -> list[tuple[str, str]]:
    """纯函数:(coin_id, 现有第一天) 的待办,`FIRST` 在前、其余按第一天升序;做过的(非 error)与已经到 START 的不再做。"""
    todo = []
    for r in first_days or []:
        cid, fd = r.get("coin_id"), str(r.get("first_d") or "")[:10]
        if not cid or not fd or fd <= start:
            continue
        if done.get(cid) not in (None, "error"):
            continue
        todo.append((cid, fd))
    rank = {c: i for i, c in enumerate(FIRST)}
    return sorted(todo, key=lambda x: (rank.get(x[0], len(FIRST)), x[1], x[0]))


def seam_check(pts: list[dict], first_d: str, existing_price: Optional[float]) -> tuple[bool, str]:
    """纯函数:取回序列在现有第一天的价格对库里那一行。"""
    p = next((x.get("price") for x in pts if x.get("d") == first_d), None)
    if p is None or existing_price is None or existing_price <= 0:
        return False, f"接缝核不了:{first_d} 取回 {p},库里 {existing_price}"
    gap = abs(float(p) / float(existing_price) - 1.0)
    if gap > SEAM_MAX_GAP:
        return False, f"接缝对不上:{first_d} 取回 {p:g} 对库里 {existing_price:g}(差 {gap:.3%})"
    return True, f"接缝差 {gap:.3%}"


def older_rows(coin_id: str, pts: list[dict], first_d: str, start: str = START) -> list[dict]:
    """纯函数:只留现有第一天之前、START 及以后的点;表没有成交额列,不带 volume。"""
    return [{"coin_id": coin_id, "source": SOURCE, "d": p["d"], "price": p["price"], "mcap": p.get("mcap")}
            for p in pts if start <= p["d"] < first_d]


def denied(why: str) -> bool:
    """这一轮该停、不算这个币做过:闸门自己的拒绝(熔断 / 预算 —— 闸门回的是 503,`raise_for_status` 之后只剩状态码)、
    上游限流或暂时故障(429 / 5xx)、授权被拒(401 / 403,闸门会开长闸)。"""
    w = (why or "").lower()
    return any(k in w for k in ("coingecko_guard", "breaker_open", "budget_exhausted", "429", "too many requests",
                                "500", "502", "503", "504", "401", "403", "timeout", "timed out"))


def gone(why: str) -> bool:
    """CoinGecko 没有这个 id(404)⇒ 记成做过,不再每轮重打。"""
    return "404" in (why or "")


def done_from(rows: list[dict], version: int = VERSION) -> dict[str, str]:
    done: dict[str, str] = {}
    for r in rows or []:
        det = r.get("detail") or {}
        if det.get("v") != version:
            continue
        for s, v in (det.get("done") or {}).items():
            done.setdefault(s, v)
    return done


async def _first_price(coin_id: str, first_d: str) -> Optional[float]:
    from urllib.parse import quote
    from src.data.signals.hl_book_daily import _supabase_get
    rows = await _supabase_get(f"{TABLE}?select=price&coin_id=eq.{quote(coin_id, safe='')}&d=eq.{first_d}&limit=1")
    return float(rows[0]["price"]) if rows and rows[0].get("price") is not None else None


async def deepen_one(coin_id: str, first_d: str) -> dict[str, Any]:
    from src.api.store import supabase_upsert_table
    from src.data.market.data_layer import get_cg_market_chart_range
    from src.data.style.header import parse_market_chart
    raw = await get_cg_market_chart_range(coin_id, _ts(START), _ts(first_d) + 86_400 * 2, interval="daily", cache=False)
    if not raw.get("available"):
        why = str(raw.get("error") or raw.get("reason"))[:200]
        return {"verdict": "gone" if gone(why) else "denied" if denied(why) else "error", "why": why}
    pts = parse_market_chart(raw.get("prices"), raw.get("market_caps"))
    rows = older_rows(coin_id, pts, first_d)
    if not rows:
        return {"verdict": "empty", "why": f"{first_d} 之前 CoinGecko 没有日线"}
    ok, why = seam_check(pts, first_d, await _first_price(coin_id, first_d))
    if not ok:
        return {"verdict": "seam", "why": why}
    for i in range(0, len(rows), 2000):
        w = await supabase_upsert_table(TABLE, rows[i:i + 2000], on_conflict="coin_id,d")
        if not w:
            return {"verdict": "error", "why": f"写入失败:{(getattr(w, 'why', '') or '')[:160]}"}
    return {"verdict": "ok", "why": why, "n_written": len(rows), "from": rows[0]["d"], "to": rows[-1]["d"]}


async def _checkpoint(done: dict[str, str]) -> None:
    try:
        from src.api.rpc_diagnostics import _record_loop_attempt
        await _record_loop_attempt(LOOP_NAME, "ok", reason="checkpoint", detail={"v": VERSION, "done": dict(done), "checkpoint": True},
                                   writer="src.data.market.coin_mcap_deepen._checkpoint")
    except Exception:                                                    # noqa: BLE001
        pass


async def run_once(time_budget: float = TIME_BUDGET_S) -> dict[str, Any]:
    from src.api.store import supabase_rpc_all
    from src.data.signals.hl_book_daily import _supabase_get
    t0 = time.monotonic()
    prev = await _supabase_get(f"loop_attempt?select=at,detail&loop_name=eq.{LOOP_NAME}&order=at.desc&limit=500")
    done = done_from(prev or [])
    first_days = await supabase_rpc_all("coin_mcap_first_days", {}, {})
    if first_days is None:
        return {"ok": False, "v": VERSION, "reason": "coin_mcap_first_days 读不到(RPC 不在或分页失败)—— 不猜待办", "remaining": None}
    todo = plan(first_days, done)
    this: dict[str, str] = {}
    notes: dict[str, Any] = {}
    since: dict[str, str] = {}
    stopped = None
    written = 0
    for cid, fd in todo:
        if time.monotonic() - t0 > time_budget:
            break
        if len(since) >= CHECKPOINT_EVERY:
            await _checkpoint(since)
            since = {}
        try:
            r = await deepen_one(cid, fd)
        except Exception as e:                                           # noqa: BLE001 — 一个币炸了,下一个照做
            r = {"verdict": "error", "why": f"{type(e).__name__}: {str(e)[:160]}"}
        if r["verdict"] == "denied":
            stopped = r["why"]
            break
        this[cid] = r["verdict"]
        since[cid] = r["verdict"]
        written += int(r.get("n_written") or 0)
        if r["verdict"] != "ok" or cid in FIRST:
            notes[cid] = r
        await asyncio.sleep(PACE_S)
    left = [c for c, _ in todo if c not in this]
    return {"ok": stopped is None and not any(v == "error" for v in this.values()), "v": VERSION, "done": this,
            "written": written, "notes": dict(list(notes.items())[:40]), "remaining": len(left),
            "already_done": len(done), "n_coins": len(first_days), "stopped": stopped,
            "elapsed_s": round(time.monotonic() - t0, 1)}
