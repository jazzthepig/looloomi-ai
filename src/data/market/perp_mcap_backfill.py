"""面板外 Binance 永续名字的市值 / 价格历史 —— 分开、慢慢补(S-689,Jazz 10-26)。

## 为什么

S-688 的诊断「OI / 市值越高,30 天超额越差」是在官方 24 个名字上、看完全样本才看到的,而且它和「市值小」
高度相关(lane-a 复核:截面 ρ ≈ −0.81)。要它算数,得在**没看过的名字**上、控制规模后再出现一次(S-689)。
`deriv_metrics_daily`(Binance Vision 归档)有 259 个名字的 OI;CoinGecko 价格 / 市值已在 `asset_mcap_daily`
的有 216 个;**缺的 43 个大多是已经下架的** —— 不补,检验就只剩「活下来的」,幸存者偏差正好偏向我们想看到的方向。

## Jazz 10-26:「可以补,但不可以暴力向 Binance 的 API 发起请求,分开来」

- **这一步对 Binance 零请求。** OI 已经在库里(Vision 的静态归档,早就落库);补的是 CoinGecko 的价格 / 市值。
- **CoinGecko 也分开打:** 每轮最多 `MAX_CALLS_PER_RUN` 次请求,轮与轮之间隔 `INTERVAL_S`。
  43 个名字、每个 1–3 个候选,大约半天补完;补完之后每轮只读一次本库的待办表,零外部请求。

## 怎么认对币(撞名是这里唯一会毁数据的错,见 cg_universe 的文档)

同一个 ticker 在 CoinGecko 上常有好几个币。**不猜,用价格对:** Binance 当天的隐含价
= `oi_value_close / oi_close`(当日 USD 持仓 ÷ 张数,本库就有);候选币的 CG 日收盘 × 倍数(`1000` 前缀 = 1000)
与它逐日比,重叠 ≥ `MIN_OVERLAP` 天、median 相对误差 ≤ `MAX_ERR` 才算这个币,只写这个币的行。
先验抽查:已在 `asset_mcap_daily` 的 216 个里,AI / REI / COMBO / 1000X / TON / CHESS 按 symbol 对上的是别的币 ——
同一把尺子会在 S-689 里把它们剔掉。

## 表

- `perp_cg_map`:每个待补的 Binance symbol 一行 —— 候选、试过哪些、选中哪个、误差、写了几行、结论
  (`pending` / `resolved` / `unresolved` / `too_many`)。种子由 Seth 写入(这 43 个);之后可以再加。
- `cg_coin_mcap_daily`(已有表,coin_id 键):选中币的日线价格与市值,source = coingecko_pro_market_chart,
  日期语义与风格表头相同(00:00 UTC 的点 = 前一天收盘)。不写 `asset_mcap_daily` —— 那张表有好几个
  按「全部 symbol」读的消费者(核心宇宙、容量、战场简报),塞进已下架的币会改它们的历史。

## 判活

    select verdict, count(*) from perp_cg_map group by 1;                       -- pending 递减到 0
    select count(distinct coin_id) from cg_coin_mcap_daily where coin_id in (select coin_id from perp_cg_map);
"""
from __future__ import annotations

import asyncio
import re
import statistics
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

MAP_TABLE = "perp_cg_map"
TABLE = "cg_coin_mcap_daily"
WRITES_TABLES = ("perp_cg_map", "cg_coin_mcap_daily")
SOURCE = "coingecko_pro_market_chart"

#: 每轮最多几次 CoinGecko 请求;轮间隔。Jazz 10-26「分开来」。
MAX_CALLS_PER_RUN = 3
INTERVAL_S = 600
#: 续补时,断更超过这么多天(或 45 天内一行都没有)的币:厂商多半已经不给了 —— 每 `DARK_PERIOD_SLOTS` 轮问一次,不占日常名额。
DARK_AFTER_D = 14
DARK_PERIOD_SLOTS = 36          # × INTERVAL_S = 6 小时
#: 价格校验:重叠天数下限、median 相对误差上限。
MIN_OVERLAP = 30
MAX_ERR = 0.05
#: 一个 symbol 最多试几个候选;更多 ⇒ too_many(不硬试)。
MAX_CANDIDATES = 6
HISTORY_FROM = date(2022, 12, 1)
#: 名字里带的东西与 CoinGecko symbol 不同的几个(Binance 的叫法)。
SPECIAL_QUERY = {"LUNA2": "LUNA", "NEIROETH": "NEIRO"}
#: 跨链包装 / 桥接版:价格与原币一样(价格校验会放它过),但市值只是桥上那一小截 —— 写进来就把市值写错。一律不试。
#: 10-26 第一轮:FXS 的候选里只剩 frax-share-wormhole / linea-bridged-fxs-linea 之类(原币改名 FRAX 了)。
WRAPPER_RE = re.compile(r"wormhole|bridged|binance-peg|wrapped|layerzero|-peg-")
#: CoinGecko 上 symbol 已经改掉、或 /coins/list 里按 symbol 找不到的(10-26 第一轮:IP / STPT 零候选,FXS 原币改名 FRAX)。
#: 只是**多给一个候选**,照样过价格校验。
EXTRA_IDS = {"FXS": ["frax-share"], "IP": ["story-2"], "STPT": ["stp-network"]}


def query_symbol(binance_symbol: str) -> tuple[str, int]:
    """纯函数。Binance 合约的 base → (CoinGecko 上要找的 symbol, 价格倍数)。"""
    s = (binance_symbol or "").upper()
    if s in SPECIAL_QUERY:
        return SPECIAL_QUERY[s], 1
    m = re.fullmatch(r"(1000000|1000)([A-Z][A-Z0-9]*)", s)
    if m:
        return m.group(2), int(m.group(1))
    return s, 1


def order_candidates(query: str, ids: list[str], mcap: Optional[dict] = None) -> list[str]:
    """纯函数。候选的试法:去掉包装 / 桥接版;**按现在的市值从大到小**(同 ticker 的杂币几乎都比真币小),
    市值查不到的(多半已经不活跃)排在后面,再按「id 与 symbol 同名 / 同前缀 / 短」—— 只决定**先后**,对不对由价格说了算。"""
    q, mcap = query.lower(), mcap or {}
    keep = [i for i in dict.fromkeys(ids) if not WRAPPER_RE.search(i)]
    return sorted(keep, key=lambda i: (-(mcap.get(i) or 0.0), i.lower() != q, not i.lower().startswith(q), len(i), i))


def implied_prices(rows: list[dict]) -> dict[str, float]:
    """纯函数。deriv_metrics_daily 的行 → {d: 隐含价 = oi_value_close / oi_close}。"""
    out = {}
    for r in rows or []:
        v, n = r.get("oi_value_close"), r.get("oi_close")
        if v and n and float(n) > 0 and float(v) > 0:
            out[str(r["d"])[:10]] = float(v) / float(n)
    return out


def price_check(points: list[dict], implied: dict[str, float], mult: int) -> tuple[Optional[float], int]:
    """纯函数。CG 日线点([{d, price, ...}])对隐含价 → (median 相对误差, 重叠天数)。"""
    errs = [abs(float(p["price"]) * mult / implied[p["d"]] - 1.0)
            for p in points or [] if p.get("price") and p["d"] in implied and implied[p["d"]] > 0]
    return (statistics.median(errs) if errs else None), len(errs)


def accept(err: Optional[float], n: int) -> bool:
    return err is not None and n >= MIN_OVERLAP and err <= MAX_ERR


async def _coins_list(client, include_inactive: bool) -> dict[str, list[str]]:
    from src.data.market.cg_universe import index_listing
    from src.data.market.data_layer import CG_PRO_BASE, _cg_headers
    idx: dict[str, list[str]] = {}
    for status in (("active", "inactive") if include_inactive else ("active",)):
        r = await client.get(f"{CG_PRO_BASE}/coins/list", headers=_cg_headers(), params={"status": status}, timeout=40)
        r.raise_for_status()
        for k, v in index_listing(r.json() or []).items():
            idx.setdefault(k, []).extend(v)
    return idx


def stale_coins(resolved: list[dict], last_cg: dict[str, str], last_oi: dict[str, str], today: date) -> list[dict]:
    """纯函数。补完之后的日常续补:还在交易(OI 近 7 天有数)、CG 日线落后到昨天之前的币,最旧的排前面。
    S-690 前向标签每天要这些名字的市值 —— 不续补,它们会从截面里慢慢掉出去。"""
    y = (today - timedelta(days=1)).isoformat()
    week = (today - timedelta(days=7)).isoformat()
    out = [m for m in resolved
           if last_oi.get(m["symbol"], "") >= week and last_cg.get(m["coin_id"], "") < y]
    return sorted(out, key=lambda m: (last_cg.get(m["coin_id"], ""), m["symbol"]))


def plan(stale: list[dict], last_cg: dict[str, str], today: date, slot: int, n: int = MAX_CALLS_PER_RUN) -> list[dict]:
    """纯函数。这一轮问哪几个(≤ n)。`stale` = `stale_coins` 的结果(最旧在前),`slot` = 第几个 `INTERVAL_S`(墙上时钟 ÷ 间隔)。

    S-979 之前是 `stale[:n]` —— **最旧的三个问不出东西,下一轮最旧的还是它们三个**。实测 12-09:43 个认出的名字里 41 个
    停在 11-06 前后(厂商订阅 11 月下旬停过),12-01 恢复后循环每 10 分钟问 KEY / LOOM / MILK(45 天内一行都没有),
    每轮「续补 0 个(3 次请求)」,排在后面的 38 个一次都没轮到 —— S-690 的前向截面缺了它们一个月。
    与 S-976(预测结算被不可结的行占满名额)是同一个形状:**按「最旧」排队 + 队首永远办不成 = 后面的全部饿死。**

    现在分两队,各自轮转:
    - **近的**(落后 ≤ `DARK_AFTER_D` 天):每轮 n 个,按轮次往后转 ⇒ 每个都轮得到;
    - **久的**(落后更久,或 45 天内没有行):每个周期(`DARK_PERIOD_SLOTS` 轮)开头的几轮轮流问,每个币一个周期恰好一次
      ⇒ 能补的那一轮就补上(取数从「最后一行 − 10 天」起,补的是整段),补不出的不再占日常名额。
    """
    if not stale or n <= 0:
        return []
    recent, dark = [], []
    for m in stale:
        last = str(last_cg.get(m["coin_id"]) or "")[:10]
        (recent if last and (today - date.fromisoformat(last)).days <= DARK_AFTER_D else dark).append(m)
    dark_slots = -(-len(dark) // n)
    period = max(DARK_PERIOD_SLOTS, dark_slots + (1 if recent else 0))
    k = slot % period
    if k < dark_slots:
        return dark[k * n:(k + 1) * n]
    if not recent:
        return []
    turn = (slot // period) * (period - dark_slots) + (k - dark_slots)
    start = (turn * n) % len(recent)
    return (recent[start:] + recent[:start])[:n]


async def top_up(today: date, slot: Optional[int] = None) -> dict[str, Any]:
    """待补清单清空后:每轮最多 MAX_CALLS_PER_RUN 个还在交易的币,补最近 10 天。对 Binance 零请求。问谁由 `plan` 定。"""
    from src.api.store import supabase_upsert_table
    from src.data.market.data_layer import get_cg_market_chart_range
    from src.data.style.header import _read_all, parse_market_chart
    resolved = await _read_all(MAP_TABLE, {"select": "symbol,coin_id", "verdict": "eq.resolved", "order": "symbol.asc"})
    if not resolved:
        return {"ok": True, "refused": True, "calls": 0, "reason": "没有待补、也没有已认出的名字"}
    last_cg: dict[str, str] = {}
    last_oi: dict[str, str] = {}
    lo = (today - timedelta(days=45)).isoformat()             # 两次批量读,不逐币读(每 10 分钟一轮)
    for r in await _read_all(TABLE, {"select": "coin_id,d", "coin_id": f"in.({','.join(sorted({m['coin_id'] for m in resolved}))})",
                                     "d": f"gte.{lo}", "order": "coin_id.asc,d.asc"}):
        last_cg[r["coin_id"]] = max(last_cg.get(r["coin_id"], ""), str(r["d"])[:10])
    for r in await _read_all("deriv_metrics_daily", {"select": "symbol,d", "symbol": f"in.({','.join(m['symbol'] for m in resolved)})",
                                                     "d": f"gte.{(today - timedelta(days=10)).isoformat()}", "order": "symbol.asc,d.asc"}):
        last_oi[r["symbol"]] = max(last_oi.get(r["symbol"], ""), str(r["d"])[:10])
    stale = stale_coins(resolved, last_cg, last_oi, today)
    if not stale:
        return {"ok": True, "refused": True, "calls": 0, "reason": "没有待补;已认出的币都是最新的(或已下架)"}
    if slot is None:
        slot = int(datetime.now(timezone.utc).timestamp() // INTERVAL_S)
    todo = plan(stale, last_cg, today, slot)
    if not todo:
        return {"ok": True, "refused": True, "calls": 0, "stale": len(stale),
                "reason": f"这一轮没有轮到的币:待续补 {len(stale)} 个都是久未更新的,每 {DARK_PERIOD_SLOTS * INTERVAL_S // 3600} 小时各问一次"}
    calls, done = 0, []
    to = int(datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc).timestamp())
    for m in todo:
        frm_d = (date.fromisoformat(last_cg[m["coin_id"]]) - timedelta(days=10)) if last_cg.get(m["coin_id"]) else today - timedelta(days=45)
        frm = int(datetime.combine(frm_d, datetime.min.time(), tzinfo=timezone.utc).timestamp())
        raw = await get_cg_market_chart_range(m["coin_id"], frm, to, interval="daily")
        calls += 1
        if not raw.get("available"):
            continue
        pts = [{"coin_id": m["coin_id"], "source": SOURCE, **p} for p in parse_market_chart(raw.get("prices"), raw.get("market_caps"))]
        if pts:
            w = await supabase_upsert_table(TABLE, pts, on_conflict="coin_id,d")
            if not w.ok:
                return {"ok": False, "refused": False, "calls": calls, "reason": f"{TABLE} 写入失败:{w.why}"}
            done.append(f"{m['symbol']}→{pts[-1]['d']}")
        await asyncio.sleep(1.0)
    return {"ok": True, "refused": False, "calls": calls, "resolved_now": [], "pending": 0, "topped_up": done, "stale": len(stale),
            "reason": f"续补 {len(done)} / 问了 {len(todo)} 个还在交易的币({', '.join(m['symbol'] for m in todo)};"
                      f"{calls} 次 CoinGecko 请求;待续补共 {len(stale)} 个)"}


async def run_once(today: Optional[date] = None) -> dict[str, Any]:
    """一轮:读待办 → 必要时给没有候选的行补候选(1–2 次请求)→ 用剩下的额度按候选取日线、校验、写。"""
    from src.api.store import supabase_upsert_table
    from src.data.market.data_layer import _get_cg_client, get_cg_market_chart_range
    from src.data.style.header import _read_all, parse_market_chart
    today = today or datetime.now(timezone.utc).date()
    todo = await _read_all(MAP_TABLE, {"select": "*", "verdict": "eq.pending", "order": "symbol.asc"})
    if not todo:
        return await top_up(today)
    calls, done, notes = 0, [], []

    need_cands = [r for r in todo if r.get("candidates") is None]
    if need_cands:
        from src.data.market.data_layer import get_cg_markets
        client = _get_cg_client()
        idx = await _coins_list(client, include_inactive=True)
        calls += 2
        raw_ids = {r["symbol"]: [i for i in EXTRA_IDS.get(r["symbol"], []) + idx.get(query_symbol(r["symbol"])[0], [])
                                 if not WRAPPER_RE.search(i)]
                   for r in need_cands}
        allc = sorted({i for v in raw_ids.values() for i in v})
        mcap: dict = {}
        for i in range(0, len(allc), 250):                   # 一次 /coins/markets 最多 250 个 id
            for m in await get_cg_markets(allc[i:i + 250]) or []:
                if isinstance(m, dict) and m.get("id"):
                    mcap[m["id"]] = m.get("market_cap")
            calls += 1
        for r in need_cands:
            q, mult = query_symbol(r["symbol"])
            ranked = order_candidates(q, raw_ids[r["symbol"]], mcap)
            ids = ranked[:MAX_CANDIDATES]
            upd = {"symbol": r["symbol"], "query_symbol": q, "mult": mult, "candidates": ids,
                   "checked_at": datetime.now(timezone.utc).isoformat(),
                   "note": (f"{len(ranked)} candidates after dropping wrappers; trying the {len(ids)} largest by "
                            f"current market cap" if len(ranked) > len(ids) else None)}
            if not ids:
                upd.update(verdict="unresolved", note="no CoinGecko coin with this symbol (active or inactive), wrappers excluded")
            r.update(upd)
            w = await supabase_upsert_table(MAP_TABLE, [upd], on_conflict="symbol")
            if not w.ok:
                return {"ok": False, "refused": False, "calls": calls, "reason": f"{MAP_TABLE} 写入失败:{w.why}"}

    for r in todo:
        if calls >= MAX_CALLS_PER_RUN:
            break
        if r.get("verdict") != "pending":
            continue
        tried = list(r.get("tried") or [])
        left = [c for c in (r.get("candidates") or []) if c not in tried]
        if not left:
            continue
        rows = await _read_all("deriv_metrics_daily", {"select": "d,oi_value_close,oi_close", "symbol": f"eq.{r['symbol']}",
                                                       "d": f"gte.{HISTORY_FROM.isoformat()}", "order": "d.asc"})
        implied = implied_prices(rows)
        if not implied:
            await supabase_upsert_table(MAP_TABLE, [{"symbol": r["symbol"], "verdict": "unresolved",
                                                     "note": "no Binance OI rows to check prices against",
                                                     "checked_at": datetime.now(timezone.utc).isoformat()}], on_conflict="symbol")
            continue
        last_oi = date.fromisoformat(max(implied))
        to_d = min(today, last_oi + timedelta(days=40))          # 下架之后再多取 40 天:30 天结果要用到
        frm = int(datetime.combine(HISTORY_FROM, datetime.min.time(), tzinfo=timezone.utc).timestamp())
        to = int(datetime.combine(to_d, datetime.min.time(), tzinfo=timezone.utc).timestamp())
        best = (r.get("med_err"), r.get("n_overlap"))
        while left and calls < MAX_CALLS_PER_RUN:
            cid = left.pop(0)
            raw = await get_cg_market_chart_range(cid, frm, to, interval="daily")
            calls += 1
            tried.append(cid)
            if not raw.get("available"):
                notes.append(f"{r['symbol']}:{cid} {str(raw.get('error') or raw.get('reason'))[:60]}")
                continue
            pts = parse_market_chart(raw.get("prices"), raw.get("market_caps"))
            err, n = price_check(pts, implied, int(r.get("mult") or 1))
            if accept(err, n):
                rows_out = [{"coin_id": cid, "source": SOURCE, **p} for p in pts]
                for i in range(0, len(rows_out), 2000):
                    w = await supabase_upsert_table(TABLE, rows_out[i:i + 2000], on_conflict="coin_id,d")
                    if not w.ok:
                        return {"ok": False, "refused": False, "calls": calls, "reason": f"{TABLE} 写入失败:{w.why}"}
                await supabase_upsert_table(MAP_TABLE, [{
                    "symbol": r["symbol"], "coin_id": cid, "verdict": "resolved", "med_err": round(err, 5), "n_overlap": n,
                    "rows_written": len(rows_out), "tried": tried, "checked_at": datetime.now(timezone.utc).isoformat()}],
                    on_conflict="symbol")
                done.append(f"{r['symbol']}→{cid} ({err:.3f}, {n}d)")
                left = []
                break
            if err is not None and (best[0] is None or err < best[0]):
                best = (round(err, 5), n)
            await asyncio.sleep(1.0)
        else:
            upd = {"symbol": r["symbol"], "tried": tried, "med_err": best[0], "n_overlap": best[1],
                   "checked_at": datetime.now(timezone.utc).isoformat()}
            if not left:
                upd.update(verdict="unresolved", note=f"no candidate within {MAX_ERR:.0%} over ≥ {MIN_OVERLAP} days")
            await supabase_upsert_table(MAP_TABLE, [upd], on_conflict="symbol")
    pending = await _read_all(MAP_TABLE, {"select": "symbol", "verdict": "eq.pending"})
    return {"ok": True, "refused": False, "calls": calls, "resolved_now": done, "pending": len(pending),
            "notes": notes[:5], "reason": f"{calls} 次 CoinGecko 请求;本轮认出 {len(done)} 个;还剩 {len(pending)} 个待补"}
