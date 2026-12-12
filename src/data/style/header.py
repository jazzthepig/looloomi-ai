"""T-039 风格表头 —— 风格指数的计算与落库。

两个维度(v3,Jazz 09-30「公链和分类不冲突」):层级(大币 / 头部公链 / 二线公链与 L2 / 应用币,每币一个)
与板块(AI / meme / DeFi / 基础设施与代币化,每币零到多个)。见 `taxonomy.py`。

三张表(`scripts/supabase_t039_style_header.sql`):
- `style_membership`   每个币属于哪些 CoinGecko 分类、基础风格是什么(按抓取日留历史)
- `asset_mcap_daily`   每个币每天的价格与市值(CoinGecko market_chart,日线)
- `style_index_daily`  每个风格每天的收益与累计水平,市值加权(不设上限,就是市场本来的样子)与等权两版

**时间戳语义(S-436 的教训,写在最前面):** CoinGecko market_chart 的日线点在 00:00 UTC 取样,
那一刻的价格就是**前一天的收盘**。所以 `d = 点的日期 − 1 天`;不在 00:00 的点(最后一个「现在」)丢弃。

**已知偏差,如实标注:** 成分来自**今天**各分类的市值前列,再往回取历史 —— 那些已经死掉的币不在里面,
所以回填出来的历史指数偏乐观(幸存者偏差,S-111 量过约 25pp/年)。每行 `basis` 字段写明这一点;
从今天起的前向部分成分按当天市值,没有这个偏差。
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping, Optional

import numpy as np
import pandas as pd

from src.data.style.taxonomy import (DIMENSION, EXTRA_MEMBERS, MIN_MEMBERS, MIN_MEMBERS_DEFAULT,
                                     STYLES, all_category_ids, classify, members_by_index,
                                     resolve_tiers)

HISTORY_START = "2020-01-01"
#: d-1 市值低于这个的币当天不进指数:小到几百万美元的币价格常有错点,等权时会把整个风格带飞
#: (v1 首轮出现过单日 +116,682% 的等权「收益」)。
MIN_MCAP_USD = 20e6
#: 单币单日收益超出这个范围按坏点处理(当天丢掉这个币,行里记 n_dropped),不参与平均。
MAX_DAILY_RET, MIN_DAILY_RET = 5.0, -0.95
#: 过去 30 天日收益标准差低于这个的币当天不进指数:RWA 分类里混着代币化国债(THBILL、FIGR_HELOC 等),
#: 价格钉在 1 附近,它们不是「代币化基础设施」的风险暴露,而是现金。
MIN_VOL_30D = 0.005
MEMBERS_PER_CATEGORY = 40
MEMBERSHIP_REFRESH_DAYS = 7
BASIS_BACKFILL = "current_constituents_backfilled"
SOURCE = "coingecko_pro_market_chart"
CODE_REF = "t039-v5"
WEIGHTINGS = ("cap", "equal")


# ── 纯函数 ──────────────────────────────────────────────────────────────────

from src.data.market.bar_semantics import covered_day, is_day_boundary  # noqa: E402

def parse_market_chart(prices: list, market_caps: list, volumes: Optional[list] = None) -> list[dict]:
    """market_chart → [{d, price, mcap, volume}]。只保留 00:00 UTC 的点,d = 点的日期 − 1。
    volume = 那一刻的 24 小时全市场成交额(美元)= d 当天的成交 —— T-079 起落库(此前被丢掉,CIS 的 M / S 要用)。"""
    caps = {int(t): v for t, v in (market_caps or []) if t is not None}
    vols = {int(t): v for t, v in (volumes or []) if t is not None}
    out = []
    for t, p in prices or []:
        t = int(t)
        if not is_day_boundary(t) or p is None:
            continue
        d = covered_day("coingecko_market_chart", t)          # 语义一处定义(T-049)
        m = caps.get(t)
        row = {"d": d.isoformat(), "price": float(p), "mcap": float(m) if m else None}
        if volumes is not None:                               # 只有调用方给了成交额才带这个键(cg_coin_mcap_daily 没有这一列)
            v = vols.get(t)
            row["volume"] = float(v) if v else None
        out.append(row)
    return out


def mcap_weights(mcap: pd.Series) -> pd.Series:
    """市值权重,**不设上限**。

    指数度量的是「这个风格在市场里本来的样子」。40% 是我们**交易策略**的单一标的上限(v0.2 L3,Jazz 09-29),
    不是指数的规则 —— v1–v3 把它加在指数上,v3 更因两个成员满足不了上限而把「大币」算成了 BTC/ETH 各半(S-448、S-449)。
    一个币在某个板块里占大头(DOGE 之于 meme)就是事实;要看广度,看等权版。
    """
    return mcap / mcap.sum()


def compute_style_index(price: pd.DataFrame, mcap: pd.DataFrame,
                        tier_base: Mapping[str, str],
                        sectors: Optional[Mapping[str, frozenset]] = None, *,
                        start: str, end: str,
                        prev_level: Optional[Mapping[tuple[str, str], float]] = None,
                        basis: str = BASIS_BACKFILL) -> list[dict]:
    """逐日的风格指数行。PIT:成员与权重都用 d-1 的市值;收益 = d 相对 d-1 的收盘。

    `price` / `mcap`:行 = 日期(Timestamp),列 = 币。缺值是 NaN,**不前推**。
    成员不足 MIN_MEMBERS 的那一天不出行(拿不到 ≠ 收益为 0)。
    两个维度:层级指数每币一个;板块指数每币可以进多个(NEAR 既在公链里也在 AI 里)。
    """
    sectors = sectors or {}
    price = price.sort_index()
    mcap = mcap.reindex(price.index).sort_index()
    rets = price / price.shift(1) - 1
    # 日期不连续时(缺一整天),跨越缺口的「日收益」不是日收益 —— 丢掉
    gap = price.index.to_series().diff() != pd.Timedelta(days=1)
    rets[gap.values] = np.nan
    vol30 = rets.rolling(30, min_periods=20).std().shift(1)      # 只用 d 之前的,PIT
    level = dict(prev_level or {})
    rows: list[dict] = []
    days = price.index[(price.index >= pd.Timestamp(start)) & (price.index <= pd.Timestamp(end))]
    for d in days:
        i = price.index.get_loc(d)
        if i == 0:
            continue
        m_prev = mcap.iloc[i - 1].dropna()
        m_prev = m_prev[m_prev >= MIN_MCAP_USD]
        v = vol30.loc[d]
        m_prev = m_prev[[not (pd.notna(v.get(s)) and v.get(s) < MIN_VOL_30D) for s in m_prev.index]]
        idx_members = members_by_index(tier_base, sectors, m_prev.to_dict())
        r_d = rets.loc[d]
        for style in STYLES:
            cand = [s for s in idx_members.get(style, []) if pd.notna(r_d.get(s))]
            bad = [s for s in cand if not (MIN_DAILY_RET <= float(r_d[s]) <= MAX_DAILY_RET)]
            members = [s for s in cand if s not in bad]
            if len(members) < MIN_MEMBERS.get(style, MIN_MEMBERS_DEFAULT):
                continue
            r = r_d[members].astype(float)
            for wname in WEIGHTINGS:
                w = (mcap_weights(m_prev[members].astype(float)) if wname == "cap"
                     else pd.Series(1.0 / len(members), index=members))
                ret = float((w * r).sum())
                key = (style, wname)
                level[key] = level.get(key, 1.0) * (1 + ret)
                top = w.idxmax()
                rows.append({"d": d.date().isoformat(), "style": style, "dimension": DIMENSION[style],
                             "weighting": wname,
                             "ret": ret, "level": level[key], "n_members": len(members),
                             "n_dropped": len(bad), "top_member": top, "top_weight": float(w[top]),
                             "members": sorted(members), "basis": basis, "code_ref": CODE_REF})
    return rows


# ── I/O ─────────────────────────────────────────────────────────────────────

def stable_order(params: dict) -> dict:
    """纯函数。分页读必须有确定的顺序 —— 没给 order 时按 select 里的列全部升序排(S-532)。

    10-09 → 10-11 CIS 重建四次全量,算出的行数 37,206 / 65,763 / 61,042 / 51,536 —— 输入一样。
    原因:limit/offset 分页**没有 ORDER BY**,Postgres 不保证两页之间的顺序一致(并发的顺序扫描会从表中间
    开始,`synchronize_seqscans`),于是有的行读了两遍、有的一遍没读到 —— 静默的,每次不一样。
    select 是 `*` 或含函数 / 嵌入 / 别名时无法推断,原样返回(这类读都是单日的小查询)。"""
    sel = str(params.get("select") or "*")
    cols = [c.strip() for c in sel.split(",") if c.strip()]
    if not cols or any(c == "*" or any(ch in c for ch in "():!*") for c in cols):
        return params
    have = str(params.get("order") or "")
    used = {o.split(".")[0].strip() for o in have.split(",") if o.strip()}
    # 给了 order 但不唯一(如只按 d)时,同一个 d 的行之间仍然没有顺序 —— 用其余选中的列补齐作并列裁决
    extra = [f"{c}.asc" for c in cols if c not in used]
    if not extra:
        return params
    return {**params, "order": ",".join(([have] if have else []) + extra)}


#: 每页想要的行数。服务端的「Max rows」是硬上限(Jazz 11-14 在 Supabase 把它从 1,000 调到 10,000,T-379 / S-860):
#: OFFSET 翻页读 N 行,要走过的行数是 N² / (2 × 每页行数) 量级 —— `ohlcv_daily` 两种读法 70 万次调用、6.7 万秒就贵在这里。
PAGE_ASK = 10000
#: 探不到服务端上限时的每页行数 = 改之前的行为
PAGE_FLOOR = 1000
PAGE_PROBE_TABLE, PAGE_PROBE_RETRY_S = "ohlcv_daily", 600.0
_PAGE: dict[str, Any] = {"cap": None, "tried_at": 0.0}


# ── 按键翻页(T-379 下半张)────────────────────────────────────────────────
#: 键规格:表 → ((键列, 必须被钉死的过滤列), ...)。
#:
#: **键列必须在过滤后的行集里唯一** —— 键不唯一,按键翻页会漏行(同一键的两行,一页只带走一行)。
#: 「钉死的过滤列」是那把锁:`ohlcv_daily` 的唯一约束是 `UNIQUE (symbol, trade_date, source)`
#: (scripts/data_landing_migration.sql:102),所以 source 不钉死时 (symbol, trade_date) **不**唯一。
#:
#: **不在册的表一律留在 OFFSET 版** —— 宁可慢,不可少。
#: 键的唯一性两条路都核过:DDL 的唯一约束 + 对线上库逐行实测(不重复元组计数)。
KEYSET_SPECS: dict[str, tuple[tuple[tuple[str, ...], frozenset[str]], ...]] = {
    "ohlcv_daily": ((("trade_date", "symbol"), frozenset({"source"})),),
    "state_daily": ((("d", "entity", "feature"), frozenset()),),
    "asset_mcap_daily": ((("d", "symbol"), frozenset({"source"})),),
    # 12-12:库里最大的一块时间(自 09-24 起 456,250 次、平均 706 ms、合计 89 小时 = 全库 41%)是 CIS 重建整读这张视图的
    # OFFSET 深页。底表 funding_daily 的主键是 (symbol, d) ⇒ 键唯一,可以按键续读。
    "v_funding_daily": ((("symbol", "d"), frozenset()),),
}
#: 续读谓词最多嵌套几列。1/2/3 列的形状都在线上验过(PostgREST 接受 + 与 OFFSET 读逐行相同);
#: 4 列以上没验过 ⇒ 不上。
KEYSET_MAX_COLS = 3
#: 续读谓词里允许出现的字符。列值带这些字符就得引号转义,没验过 ⇒ 当作不安全,退回 OFFSET 版。
_KEYSET_SAFE = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-.:+")


def _order_columns(order: str) -> list[tuple[str, str]]:
    """'d.asc,symbol.asc' → [('d','asc'), ('symbol','asc')]"""
    out: list[tuple[str, str]] = []
    for piece in str(order or "").split(","):
        piece = piece.strip()
        if not piece:
            continue
        if "." in piece:
            col, direction = piece.rsplit(".", 1)
            out.append((col.strip(), direction.strip().lower()))
        else:
            out.append((piece, "asc"))
    return out


def _pinned_columns(params: Mapping[str, Any]) -> set[str]:
    """被等值过滤钉死的列(`source=eq.binance_hist` 这种)—— 钉死 = 该列在这批行里只有一个值。"""
    out = set()
    for key, value in params.items():
        if key in ("select", "order", "limit", "offset", "or"):
            continue
        if isinstance(value, str) and value.startswith("eq."):
            out.add(key)
    return out


def keyset_plan(table: str, params: Mapping[str, Any]) -> list[tuple[str, str]] | None:
    """这一读能不能上按键翻页?能 ⇒ 返回续读要用的(列, 方向)前缀,不能 ⇒ None(留在 OFFSET 版)。

    **判的是生效排序键的前缀,不是调用点字面写的那几列** —— `stable_order` 会把 select 里其余列
    补进 order,判唯一性要按补齐之后的键判。

    三条「不上」的硬条件:① 表不在册;② 排序键不唯一;③ **调用点自己已经带 `or=` 过滤** ——
    续读谓词也要用 `or=`,两个 `or=` 只能留一个,写了会覆盖调用点的过滤条件 ⇒ 宁可慢,不可少行。
    """
    specs = KEYSET_SPECS.get(table)
    if not specs:
        return None
    if "or" in params:                                    # 调用点已有 or= 过滤 ⇒ 不许上按键翻页
        return None
    columns = _order_columns(params.get("order") or "")
    if not columns:
        return None
    pinned = _pinned_columns(params)
    select = str(params.get("select") or "*")
    selected = None if select.strip() == "*" else {
        c.strip() for c in select.split(",") if c.strip()}
    for key, need in specs:
        if not need <= pinned:
            continue
        for m in range(len(key), min(len(columns), KEYSET_MAX_COLS) + 1):
            prefix = columns[:m]
            names = {c for c, _ in prefix}
            if not set(key) <= names:
                continue
            if selected is not None and not names <= selected:
                continue                       # 值读不到就没法续读
            return prefix
    return None


def _keyset_value(value: Any) -> str | None:
    """列值 → 谓词里的字面量。不安全(带保留字符)⇒ None ⇒ 退回 OFFSET 版。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return repr(value)
    text = str(value)
    if not text or any(ch not in _KEYSET_SAFE for ch in text):
        return None
    return text


def resume_predicate(prefix: list[tuple[str, str]], last_row: Mapping[str, Any]) -> str | None:
    """从上一页最后一行接着读的谓词。

    单列:`(a.gt.V)`;两列:`(a.gt.V,and(a.eq.V,b.gt.W))`;三列:`(a.gt.V,and(a.eq.V,or(b.gt.W,and(b.eq.W,c.gt.X))))`
    —— asc 用 gt、desc 用 lt(方向跟排序一致),这三种形状都在线上验过:服务端接受,且与 OFFSET 读
    **逐行同序同内容**。
    """
    parts: list[tuple[str, str, str]] = []
    for col, direction in prefix:
        raw = last_row.get(col)
        value = _keyset_value(raw)
        if value is None:
            return None
        parts.append((col, "gt" if direction == "asc" else "lt", value))
    if len(parts) == 1:
        col, op, value = parts[0]
        return f"({col}.{op}.{value})"
    if len(parts) == 2:
        (c1, o1, v1), (c2, o2, v2) = parts
        return f"({c1}.{o1}.{v1},and({c1}.eq.{v1},{c2}.{o2}.{v2}))"
    (c1, o1, v1), (c2, o2, v2), (c3, o3, v3) = parts
    return (f"({c1}.{o1}.{v1},and({c1}.eq.{v1},or({c2}.{o2}.{v2},"
            f"and({c2}.eq.{v2},{c3}.{o3}.{v3}))))")


async def page_cap() -> int:
    """服务端每次实际最多给多少行。每个进程探一次:对一张远多于 PAGE_ASK 行的表要 PAGE_ASK 行,数回来几行。
    探不到(没配库 / 读失败 / 回来不足 1,000 行)⇒ 按 1,000,10 分钟后再探。**不能假设**:代码要 10,000 而服务端只给 1,000 时,
    「不足一页就算读完」会在第一页就停 —— 静默截断;`_read_all` 里另有一道核对防这个。"""
    import os
    import time
    if _PAGE["cap"]:
        return int(_PAGE["cap"])
    if not os.getenv("SUPABASE_URL") or time.time() - float(_PAGE["tried_at"]) < PAGE_PROBE_RETRY_S:
        return PAGE_FLOOR
    _PAGE["tried_at"] = time.time()
    try:
        from src.data.vector.market_state_writer import _sb_get
        rd = await _sb_get(PAGE_PROBE_TABLE, {"select": "id", "order": "id.asc", "limit": str(PAGE_ASK)})
        n = len(rd.rows or []) if rd.ok else 0
    except Exception:                                                     # noqa: BLE001 —— 探不到就按旧行为
        n = 0
    if n >= PAGE_FLOOR:
        _PAGE["cap"] = min(n, PAGE_ASK)
        return int(_PAGE["cap"])
    return PAGE_FLOOR


async def _read_all(table: str, params: dict) -> list[dict]:
    """分页读全表。读不到抛异常 —— 读不到 ≠ 0 行(S-180)。没给 order 时补一个确定的顺序(S-532)。
    每页行数 = 探到的服务端上限(`page_cap`)。一页不满、但不少于 1,000 行时多问一行:还有 ⇒ 服务端的上限其实比探到的低
    (有人把 Max rows 调回去了),按这一页的行数接着读;没有 ⇒ 读完。不这样核,上限一变就是静默截断。

    **按键翻页(T-379)**:排序键唯一时(T-379 的 `KEYSET_SPECS`),用上一页最后一行的键接着读,
    不用 OFFSET —— 深页不用再从头走过前 k×每页 行。键不唯一 / 值不适合做谓词 ⇒ 退回 OFFSET 版,
    **行数、内容、顺序都不许变**:两种读法取的是同一批行、同一顺序。"""
    from src.data.vector.market_state_writer import _sb_get
    out: list[dict] = []
    params = stable_order(params)
    page = await page_cap()
    plan = keyset_plan(table, params)
    while True:
        cursor: dict[str, str] = {}
        if plan and out:
            predicate = resume_predicate(plan, out[-1])
            if predicate:
                cursor = {"or": predicate}
        # 没上按键翻页(或中途退回)⇒ OFFSET 版;offset 永远是已读到的行数,两种读法同一顺序 ⇒ 同一含义
        req = {**params, "limit": str(page), **cursor}
        if not cursor:
            req["offset"] = str(len(out))
        else:
            req.pop("offset", None)          # 按键续读不带着旧的 offset 走(会被服务端 AND 住)
        rd = await _sb_get(table, req)
        if not rd.ok:
            raise RuntimeError(f"{table} 读不到(offset={len(out)}):{rd.reason}")
        batch = rd.rows or []
        out.extend(batch)
        if len(batch) == page:
            continue
        if len(batch) < PAGE_FLOOR:
            return out
        probe = {**params, "limit": "1", **cursor}
        if not cursor:
            probe["offset"] = str(len(out))
        else:
            probe.pop("offset", None)
        more = await _sb_get(table, probe)
        if not more.ok:
            raise RuntimeError(f"{table} 读不到(offset={len(out)},核对是否读完):{more.reason}")
        if not more.rows:
            return out
        page = len(batch)                                                 # 服务端实际的上限比以为的低
        _PAGE["cap"] = page


async def refresh_membership(today: date) -> dict[str, Any]:
    """按分类抓成员,算基础风格,按抓取日落库。分类 id 先对 CoinGecko 校验。"""
    from src.api.store import supabase_upsert_table
    from src.data.market.data_layer import get_cg_category_ids, get_cg_category_markets
    known = await get_cg_category_ids()
    unknown = [c for c in all_category_ids() if c not in known]
    if unknown:
        raise RuntimeError(f"分类 id 在 CoinGecko 不存在:{unknown} —— 改 taxonomy,不静默跳过")
    cats: dict[str, set] = {}
    coin: dict[str, tuple[str, float]] = {}
    for cid in all_category_ids():
        rows = await get_cg_category_markets(cid, MEMBERS_PER_CATEGORY)
        for r in rows or []:
            sym = str(r.get("symbol") or "").upper()
            mc = float(r.get("market_cap") or 0)
            if not sym:
                continue
            if sym in coin and coin[sym][0] != r["id"] and coin[sym][1] >= mc:
                continue          # 同名币:留市值大的那个
            coin[sym] = (r["id"], mc)
            cats.setdefault(sym, set()).add(cid)
        await asyncio.sleep(0.2)
    rows = [{"symbol": s, "coin_id": coin[s][0], "categories": sorted(cats[s]),
             "base_style": (classify(s, cats[s]) or (None,))[0], "fetched_d": today.isoformat()}
            for s in coin]
    res = await supabase_upsert_table("style_membership", rows, on_conflict="symbol,fetched_d")
    if not res.ok:
        raise RuntimeError(f"style_membership 写入失败:{res.why}")
    return {"n": len(rows), "by_style": pd.Series([r["base_style"] for r in rows]).value_counts(dropna=False).to_dict()}


def _member(symbol: str, coin_id: str, categories, fetched_d: str) -> dict:
    c = classify(symbol, categories or [])
    return {"symbol": symbol, "coin_id": coin_id, "fetched_d": fetched_d,
            "tier_base": c[0] if c else None, "sectors": sorted(c[1]) if c else []}


async def latest_membership() -> list[dict]:
    """最近一次抓取的成员。**层级与板块在读取时按当前分类法重算**(改规则不必等 7 天重抓),再并入 EXTRA_MEMBERS。"""
    rows = await _read_all("style_membership", {"select": "symbol,coin_id,categories,fetched_d",
                                                "order": "fetched_d.desc"})
    if not rows:
        return []
    last = rows[0]["fetched_d"]
    out = {r["symbol"]: _member(r["symbol"], r["coin_id"], r.get("categories"), last)
           for r in rows if r["fetched_d"] == last}
    # 10-08(S-512 续):同一个币在 CoinGecko 换了代号(TON → GRAM)后,分类名单里是 GRAM、补充名单里是 TON ——
    # 两个代号、一个 coin_id,指数里 TON 的权重被算了两遍。按 coin_id 去重:分类名单里已有的,补充名单不再加。
    have_ids = {m["coin_id"] for m in out.values()}
    for sym, (cid, cats) in EXTRA_MEMBERS.items():
        if cid not in have_ids:
            out[sym] = _member(sym, cid, cats, last)
    return list(out.values())


def _dims(members: list[dict]) -> tuple[dict[str, str], dict[str, frozenset]]:
    tier = {m["symbol"]: m["tier_base"] for m in members if m.get("tier_base")}
    sec = {m["symbol"]: frozenset(m.get("sectors") or ()) for m in members if m.get("tier_base")}
    return tier, sec


async def backfill_mcap(members: list[dict], today: date) -> dict[str, Any]:
    """每个币补到昨天。已有历史的只取最近 10 天;没有的从 HISTORY_START 取。

    **已经到昨天的不问厂商**(S-979):`d` = 00:00 UTC 那个点的日期 − 1(`parse_market_chart`),所以在 T 日之内
    能写进来的最新一行就是 T−1 —— 库里已经有它,再问一次拿回来的还是同样的 10 天。此前每一轮把每个成员都问一遍,
    而这个函数被两个循环调用(风格表头 ~100 个币、时点宽宇宙 ~160 个币),循环每次重启都再跑一轮:
    分项账上线后的第一个读数里,它是启动后 11 分钟内的第二大户(103 次)。
    """
    from src.api.store import supabase_upsert_table
    from src.data.market.data_layer import get_cg_market_chart_range
    from src.data.vector.market_state_writer import _sb_get
    written, failed, fresh = 0, {}, 0
    closed = today - timedelta(days=1)
    to_ts = int(datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).timestamp())
    for m in members:
        if m.get("tier_base") is None:
            continue
        rd = await _sb_get("asset_mcap_daily", {"select": "d", "symbol": f"eq.{m['symbol']}",
                                                "coin_id": f"eq.{m['coin_id']}",
                                                "order": "d.desc", "limit": "1"})
        if not rd.ok:
            failed[m["symbol"]] = f"读不到已有历史:{rd.reason}"
            continue
        # 10-30(S-700 附记):同一个 symbol 在表里已经属于另一个 coin_id 时**不写**。主键是 (symbol, d, source),
        # 两个币共用一个符号就会互相覆盖 —— OM 的 MANTRA 市值被马赛球迷币每天覆盖最近 10 天,就是这样来的。
        # 符号撞车由人改映射(cg_coin_map manual_verified),不由写入端决定谁赢。
        other = await _sb_get("asset_mcap_daily", {"select": "coin_id", "symbol": f"eq.{m['symbol']}",
                                                   "coin_id": f"neq.{m['coin_id']}", "limit": "1"})
        if not other.ok:
            failed[m["symbol"]] = f"读不到符号归属:{other.reason}"
            continue
        if other.rows:
            failed[m["symbol"]] = (f"符号撞车:表里 {m['symbol']} 已属于 {other.rows[0].get('coin_id')},这里要写 {m['coin_id']} —— 不写,"
                                   f"改 cg_coin_map 或换记账名")
            continue
        last = (rd.rows or [{}])[0].get("d")
        if last and date.fromisoformat(str(last)[:10]) >= closed:
            fresh += 1                                          # 已到最后收盘日 ⇒ 今天不可能有更新的行
            continue
        frm = (date.fromisoformat(last) - timedelta(days=10)) if last else date.fromisoformat(HISTORY_START)
        from_ts = int(datetime.combine(frm, datetime.min.time(), tzinfo=timezone.utc).timestamp())
        raw = await get_cg_market_chart_range(m["coin_id"], from_ts, to_ts, interval="daily")
        if not raw.get("available"):
            failed[m["symbol"]] = str(raw.get("error") or raw.get("reason"))[:120]
            continue
        pts = parse_market_chart(raw.get("prices"), raw.get("market_caps"), raw.get("volumes"))
        rows = [{"symbol": m["symbol"], "coin_id": m["coin_id"], "source": SOURCE, **p} for p in pts]
        for i in range(0, len(rows), 2000):
            res = await supabase_upsert_table("asset_mcap_daily", rows[i:i + 2000],
                                              on_conflict="symbol,d,source")
            if not res.ok:
                failed[m["symbol"]] = f"写入失败:{res.why}"
                break
        else:
            written += len(rows)
        await asyncio.sleep(0.15)
    return {"rows": written, "failed": failed, "fresh": fresh}


async def rebuild_index(members: list[dict], end: date) -> dict[str, Any]:
    """从已存的价格与市值重算风格指数。表空时从头算,否则从最后一行往回 40 天接着算。"""
    from src.api.store import supabase_upsert_table
    tier_base, sectors = _dims(members)
    from src.data.vector.market_state_writer import _sb_get
    rd = await _sb_get("style_index_daily", {"select": "d,code_ref", "order": "d.desc", "limit": "1"})
    if not rd.ok:
        raise RuntimeError(f"style_index_daily 读不到:{rd.reason}")
    top = (rd.rows or [{}])[0]
    # 分类法或算法变了(code_ref 不同)⇒ 从头重算,不接旧水平
    last = top.get("d") if top.get("code_ref") == CODE_REF else None
    start = (date.fromisoformat(last) - timedelta(days=40)) if last else date.fromisoformat(HISTORY_START)
    prev_level: dict[tuple[str, str], float] = {}
    if last:
        prev = await _read_all("style_index_daily", {"select": "style,weighting,level,d",
                                                     "d": f"eq.{(start - timedelta(days=1)).isoformat()}"})
        prev_level = {(r["style"], r["weighting"]): float(r["level"]) for r in prev}
    rows = await _read_all("asset_mcap_daily", {
        "select": "symbol,coin_id,d,price,mcap", "source": f"eq.{SOURCE}",
        "d": f"gte.{(start - timedelta(days=3)).isoformat()}", "order": "d.asc,symbol.asc"})
    if not rows:
        return {"written": 0, "reason": "asset_mcap_daily 在窗口里 0 行 —— 先补市值历史"}
    want = {m["symbol"]: m["coin_id"] for m in members}
    df = pd.DataFrame(rows)
    df = df[df["coin_id"] == df["symbol"].map(want)]     # 同名币换过 id 时,旧 id 的行不参与
    df["d"] = pd.to_datetime(df["d"])
    days = pd.date_range(df["d"].min(), df["d"].max(), freq="D")
    price = df.pivot_table(index="d", columns="symbol", values="price").reindex(days)
    mcap = df.pivot_table(index="d", columns="symbol", values="mcap").reindex(days)
    out = await asyncio.to_thread(compute_style_index, price, mcap, tier_base, sectors,
                                  start=start.isoformat(), end=end.isoformat(), prev_level=prev_level)
    for i in range(0, len(out), 2000):
        res = await supabase_upsert_table("style_index_daily", out[i:i + 2000],
                                          on_conflict="d,style,weighting")
        if not res.ok:
            raise RuntimeError(f"style_index_daily 写入失败:{res.why}")
    return {"written": len(out), "from": start.isoformat(), "to": end.isoformat()}


async def run_once() -> dict[str, Any]:
    """一轮:成员(每 7 天)→ 市值历史补到昨天 → 风格指数重算。"""
    today = datetime.now(timezone.utc).date()
    members = await latest_membership()
    refreshed = None
    if not members or (today - date.fromisoformat(members[0]["fetched_d"])).days >= MEMBERSHIP_REFRESH_DAYS:
        refreshed = await refresh_membership(today)
        members = await latest_membership()
    mc = await backfill_mcap(members, today)
    idx = await rebuild_index(members, today - timedelta(days=1))
    expo = await book_exposures(members, today - timedelta(days=45))
    n_styled = sum(1 for m in members if m.get("tier_base"))
    ok = idx.get("written", 0) > 0 and len(mc["failed"]) <= max(3, n_styled // 10)
    return {"ok": ok, "refused": False, "membership": refreshed, "n_styled": n_styled,
            "mcap_rows": mc["rows"], "mcap_failed": list(mc["failed"])[:10], "index": idx,
            "exposure": expo,
            "reason": (f"{n_styled} 个币有风格;市值写 {mc['rows']} 行(已到昨天的 {mc.get('fresh', 0)} 个没问),失败 {len(mc['failed'])} 个;"
                       f"指数写 {idx.get('written', 0)} 行;账本风格暴露写 {expo.get('written', 0)} 行")}


# ── 账本的风格暴露(持仓法)───────────────────────────────────────────────────
#
# 有逐日权重的账本,暴露就是「持仓按风格加总」—— 精确,不需要回归。
# 没有逐日权重的(多空账本只存前三大持仓)先不算,不用回归去猜。

EXPOSURE_BOOKS: tuple[tuple[str, str, str], ...] = (
    # (表, 权重列, 标签)
    ("beta_plus_daily", "weights", "beta_plus"),
    ("tokenization_tilt_daily", "weights", "tokenization_tilt"),
)


def exposure_shares(weights: Mapping[str, float], tiers: Mapping[str, str],
                    sectors: Mapping[str, frozenset]) -> list[tuple[str, str, float]]:
    """持仓 → [(维度, 名字, 占总多头的比例)]。

    层级:各层加起来 = 1(未归类的单列 'unclassified',不丢)。
    板块:每个板块各自是「持仓里带这个标签的币占多少」—— 可以重叠,加起来不必等于 1。
    """
    tot = sum(max(0.0, float(w)) for w in weights.values())
    if tot <= 0:
        return []
    tier_sh: dict[str, float] = {}
    sec_sh: dict[str, float] = {}
    for s, w in weights.items():
        w = max(0.0, float(w)) / tot
        if w == 0:
            continue
        s = s.upper()
        k = tiers.get(s, "unclassified")
        tier_sh[k] = tier_sh.get(k, 0.0) + w
        for sec in sectors.get(s, ()):
            sec_sh[sec] = sec_sh.get(sec, 0.0) + w
    return ([("tier", k, v) for k, v in tier_sh.items()]
            + [("sector", k, v) for k, v in sec_sh.items()])


async def book_exposures(members: list[dict], since: date) -> dict[str, Any]:
    """逐日、逐账本、逐臂的风格暴露,落 `book_style_exposure_daily`。公链档位按 d-1 市值(PIT)。"""
    from src.api.store import supabase_upsert_table
    tier_base, sectors = _dims(members)
    want = {m["symbol"]: m["coin_id"] for m in members}
    mc = await _read_all("asset_mcap_daily", {"select": "symbol,coin_id,d,mcap", "source": f"eq.{SOURCE}",
                                              "d": f"gte.{(since - timedelta(days=2)).isoformat()}"})
    mcap_by_d: dict[str, dict[str, float]] = {}
    for r in mc:
        if want.get(r["symbol"]) == r["coin_id"] and r.get("mcap"):
            mcap_by_d.setdefault(r["d"], {})[r["symbol"]] = float(r["mcap"])
    out: list[dict] = []
    for table, col, label in EXPOSURE_BOOKS:
        rows = await _read_all(table, {"select": f"d,arm,{col}", "d": f"gte.{since.isoformat()}",
                                       "order": "d.asc"})
        for r in rows:
            prev = (date.fromisoformat(r["d"]) - timedelta(days=1)).isoformat()
            tiers = resolve_tiers(tier_base, mcap_by_d.get(prev, {}))
            w = r.get(col) or {}
            for dim, st, share in exposure_shares(w, tiers, sectors):
                out.append({"d": r["d"], "book": label, "arm": r["arm"], "dimension": dim, "style": st,
                            "weight": share, "n_holdings": sum(1 for v in w.values() if float(v) > 0),
                            "code_ref": CODE_REF})
    for i in range(0, len(out), 2000):
        res = await supabase_upsert_table("book_style_exposure_daily", out[i:i + 2000],
                                          on_conflict="d,book,arm,style")
        if not res.ok:
            raise RuntimeError(f"book_style_exposure_daily 写入失败:{res.why}")
    return {"written": len(out)}
