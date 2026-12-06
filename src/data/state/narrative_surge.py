"""⓪ 案卷的叙事维(12-06,Seth · 高维线;起因:12-03 / 04 PQC 叙事发酵、BTC 两天 −23%,新闻流抓到了 43 条标题,却没有一层把它变成读数)。

设计内核:「边际资金流、注意力扩散、传播时滞是因;价格、均线、评分是波前过后的反射」。叙事 = 注意力扩散的一种可测形态:
同一个主题的标题在一天里突然变多。**这里只描述,不下结论、不进规则、不动钱** —— 叙事读数有没有领先性要另立预注册去检验
(台账 S-970,历史数据源 GDELT),在那之前它只是 ⓪ 案卷里的一行。

## 口径(写死,不调参)

- 原料:`events` 里 kind = news 的标题(`ops/news_feed` 与 EODHD 的那几路;**2026-11-20 起 CoinGecko 新闻停订**,源从 46 个掉到 7 个
  ⇒ 基线只用 `SOURCE_BREAK` 之后的日子,条数不跨那天比)。同一天同一标题(小写、去标点)只算一次。
- 主题词表 `THEMES`:每个主题标明它读的是**因**还是**反射**(问题 0b)。反射主题(清算、暴跌)照记,但它们是价格的回声。
- 读数(UTC 日 d,已收盘):该主题当天条数 n、占当天全部标题的比例 share、share 对此前 `WINDOW_D` 天(只含 ≥ `SOURCE_BREAK`、
  且有标题的日子)的 z;基线少于 `MIN_BASE_D` 天 ⇒ z 为空(不猜)。**暴增** = z ≥ `Z_SURGE` 且 n ≥ `MIN_N`。
- 一天一组行,写进 `narrative_surge_daily`(只写已收盘的日子;写过的那天再算一样的数 —— 原料是存下来的标题,不看未来)。

判活:`select d, count(*), count(*) filter (where surge) from narrative_surge_daily group by d order by d desc limit 5`。
"""
from __future__ import annotations

import datetime as dt
import math
import re
from typing import Any, Iterable, Optional

TABLE = "narrative_surge_daily"
WRITES_TABLES = (TABLE,)
WRITES_COLUMNS = {"narrative_surge_daily": ("d", "theme", "kind", "n", "total", "share", "z", "baseline_days", "surge", "titles", "code_ref")}
CODE_REF = "narrative_surge v1 (12-06)"
SOURCE_BREAK = "2026-11-21"
WINDOW_D = 21
MIN_BASE_D = 10
Z_SURGE = 3.0
MIN_N = 5
BACKFILL_FROM = SOURCE_BREAK

#: 主题 → (读的是因还是反射, 正则)。词表写死;改词表 = 改口径,先记台账。
THEMES: dict[str, tuple[str, str]] = {
    "quantum": ("cause", r"\bquantum\b|post-quantum|\bpqc\b|q-day"),
    "security_breach": ("cause", r"\bhack(?:ed|s|er|ers)?\b|\bexploit(?:ed|s)?\b|\bdrained\b|\bbreach(?:ed)?\b|\bstolen\b"),
    "regulation": ("cause", r"\blawsuit\b|\bcrackdown\b|\bban(?:s|ned)?\b|\benforcement\b|\bsubpoena\b|\bsues?\b|\bcharges?\b"),
    "stablecoin_depeg": ("cause", r"de-?peg"),
    "insolvency": ("cause", r"\bbankrupt|\binsolven|withdrawals? (?:halt|paus|suspend|freez)|\bcollapse[sd]?\b"),
    "etf_outflow": ("cause", r"\betfs?\b.{0,40}\boutflows?\b|\boutflows?\b.{0,40}\betfs?\b"),
    "macro_hawkish": ("cause", r"rate hike|\bhawkish\b|hike rates|raise rates"),
    "liquidation": ("reflection", r"\bliquidat"),
    "price_crash": ("reflection", r"\bplunge[sd]?\b|\bcrash(?:es|ed)?\b|\bsell-?off\b|\btumble[sd]?\b|\bslump(?:s|ed)?\b"),
}
_RX = {k: re.compile(v, re.I) for k, (_, v) in THEMES.items()}


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", str(t or "").lower()).strip()


def daily_counts(rows: Iterable[dict]) -> dict[str, dict[str, Any]]:
    """纯函数。events 行 [{ts, title}] → {d: {"total": 去重标题数, "n": {主题: 条数}, "titles": {主题: [前 3 条]}}}。"""
    seen: dict[str, set] = {}
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        title = str(r.get("title") or "").strip()
        if not title:
            continue
        d = str(r.get("ts"))[:10]
        key = norm_title(title)
        if key in seen.setdefault(d, set()):
            continue
        seen[d].add(key)
        day = out.setdefault(d, {"total": 0, "n": {k: 0 for k in THEMES}, "titles": {k: [] for k in THEMES}})
        day["total"] += 1
        for k, rx in _RX.items():
            if rx.search(title):
                day["n"][k] += 1
                if len(day["titles"][k]) < 3:
                    day["titles"][k].append(title[:160])
    return out


def readings(counts: dict[str, dict[str, Any]], d: str) -> list[dict]:
    """纯函数。d 那一天每个主题一行:n、share、z(对此前 WINDOW_D 天、≥ SOURCE_BREAK、有标题的日子)、是否暴增。d 没有标题 ⇒ []。"""
    day = counts.get(d)
    if not day or not day["total"]:
        return []
    lo = max(SOURCE_BREAK, (dt.date.fromisoformat(d) - dt.timedelta(days=WINDOW_D)).isoformat())
    base_days = sorted(x for x in counts if lo <= x < d and counts[x]["total"])
    out = []
    for k, (kind, _) in THEMES.items():
        n, total = day["n"][k], day["total"]
        share = n / total
        z = None
        if len(base_days) >= MIN_BASE_D:
            xs = [counts[x]["n"][k] / counts[x]["total"] for x in base_days]
            mu = sum(xs) / len(xs)
            sd = math.sqrt(sum((x - mu) ** 2 for x in xs) / (len(xs) - 1)) if len(xs) > 1 else 0.0
            # 基线一直是 0(从没出现过的主题)⇒ 用一条标题的份额当最小波动,不除以 0;出现就是「新叙事」,z 会很大
            floor = 1.0 / max(1.0, sum(counts[x]["total"] for x in base_days) / len(base_days))
            z = (share - mu) / max(sd, floor)
        out.append({"d": d, "theme": k, "kind": kind, "n": n, "total": total, "share": round(share, 6),
                    "z": None if z is None else round(z, 3), "baseline_days": len(base_days),
                    "surge": bool(z is not None and z >= Z_SURGE and n >= MIN_N),
                    "titles": day["titles"][k], "code_ref": CODE_REF})
    return out


def case_block(rows: list[dict]) -> dict[str, Any]:
    """纯函数。narrative_surge_daily 最近一天的行 → ⓪ 案卷的 `narrative` 段。没有 ⇒ state None(读不到,不是 0)。"""
    if not rows:
        return {"state": None, "note": "叙事读数还没有(narrative_surge_daily 空)"}
    d = max(r["d"] for r in rows)
    day = [r for r in rows if r["d"] == d]
    surging = sorted((r for r in day if r.get("surge")), key=lambda r: -(r.get("z") or 0))
    cause = [r for r in surging if r["kind"] == "cause"]
    return {"state": "cause_surge" if cause else ("reflection_surge" if surging else "quiet"), "d": str(d)[:10],
            "total_headlines": day[0].get("total") if day else None,
            # 标题原文不出门(合规:公开读数里不转述第三方措辞,只给主题与计数;原文在内部表 titles 列)
            "surging": [{"theme": r["theme"], "kind": r["kind"], "n": r["n"], "z": r["z"]} for r in surging],
            "themes": {r["theme"]: {"kind": r["kind"], "n": r["n"], "share": r["share"], "z": r["z"]} for r in day},
            "note": "标题按主题计数、对此前 21 天的份额 z;暴增 = z ≥ 3 且 ≥ 5 条。cause = 读因的主题,reflection = 价格的回声。"
                    "只描述,领先性未检验(台账 S-970)"}


async def run_once(now: Optional[dt.datetime] = None) -> dict[str, Any]:
    """把已收盘、还没写的日子补齐(首轮从 BACKFILL_FROM 起)。原料一次读够 WINDOW_D 天基线。"""
    from src.api.store import supabase_upsert_table
    from src.data.style.header import _read_all
    now = now or dt.datetime.now(dt.timezone.utc)
    last_closed = (now.astimezone(dt.timezone.utc).date() - dt.timedelta(days=1)).isoformat()
    have = await _read_all(TABLE, {"select": "d", "order": "d.desc", "limit": "1"})
    start = (dt.date.fromisoformat(str(have[0]["d"])[:10]) + dt.timedelta(days=1)).isoformat() if have else BACKFILL_FROM
    if start > last_closed:
        return {"ok": True, "why": f"已写到 {last_closed}", "written": 0}
    lo = max(SOURCE_BREAK, (dt.date.fromisoformat(start) - dt.timedelta(days=WINDOW_D)).isoformat())
    hi = (dt.date.fromisoformat(last_closed) + dt.timedelta(days=1)).isoformat()
    ev = await _read_all("events", {"select": "ts,title", "kind": "eq.news", "ts": f"gte.{lo}", "order": "ts.asc"})
    counts = daily_counts(r for r in ev if str(r.get("ts"))[:10] < hi)
    rows: list[dict] = []
    day = dt.date.fromisoformat(start)
    while day.isoformat() <= last_closed:
        rows += readings(counts, day.isoformat())
        day += dt.timedelta(days=1)
    if rows:
        cols = WRITES_COLUMNS[TABLE]
        w = await supabase_upsert_table(TABLE, [{c: r.get(c) for c in cols} for r in rows], on_conflict="d,theme")
        if not w.ok:
            return {"ok": False, "why": f"写 {TABLE} 失败:{(w.why or '')[:200]}"}
    surges = [f"{r['d']} {r['theme']}(z {r['z']}, n {r['n']})" for r in rows if r["surge"]]
    return {"ok": True, "from": start, "to": last_closed, "written": len(rows), "surges": surges[-10:]}
