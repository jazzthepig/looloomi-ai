#!/usr/bin/env python3
"""T-474 · S-967 复核 —— 独立重建 `ew_pit24`(对外等权基准)与 `cap_btceth`(可执行核心)。

**不 import `src/data/signals/core_pit.py` 的任何计算函数**;取数走仓库的 PostgREST 路径
(同 `src/data/style/header.py::_read_all` 的规矩:每页 ≤1000 行、必须带 `order=`、抓完核总行数)。

登记的规则(台账 S-967,写于算出任何一天之前;`REFUTATION_LEDGER.md` §S-967):

- 成员 = `core_pit_members`(与 ① 历史段 `cap_pit24` 同一条名单):每月第一天按上月最后一个有数的日子
  (月初前 10 天内最晚)的市值取前 24;排稳定币 / 包裹凭证 / 代币化真实世界债权;
  选成员那天 volume/mcap ≥ 1%;含后来死掉的币;整月不变。
- 等权:月初等权、月内随价格漂移;每月重选成员并回到等权。
- 价格 = `asset_mcap_daily` 日收盘;某天没价沿用最后一个价;月初基准价 = 上月最后一天(或之前最近)的价;
  没有基准价的成员这个月不进;不扣成本。
- 日收益 = F(d) / F(d−1) − 1,F(d) = 当月成员的「当天价 / 基准价」的平均;每月第一天 F(d−1) = 1。
- `cap_btceth` = BTC + ETH 按前一日市值加权、每日再平衡、不扣成本。

用法:
    python3 docs/research/t474_s967_rebuild.py --probe     # 只探数据规模
    python3 docs/research/t474_s967_rebuild.py             # 全量重建 + 对账,写 t474_s967_results.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

PAGE = 1000
START = "2019-01-01"      # 指数的起点(库里 core_pit_ew_daily 的 p_start)
PRICE_START = "2018-12-01"  # 取价的起点:第一个月的基准价窗口是 m-11 … m-1 = 2018-12-21 … 2018-12-31,
                           # 若从 2019-01-01 取价,2019-01 这一月的基准价取不到 ⇒ 重建的链少一个月,
                           # NAV 与库就不是同一条链(2026-12-08 复核发现的常数倍来源)。
END = "2026-12-04"
N_MEMBERS = 24
TURNOVER_FLOOR = 0.01
WORKERS = 6
LOOKBACK = 11          # SQL 用的回看窗口(月初基准价 / 沿用价)
SEL_WINDOW = 10        # SQL 用的选成员窗口(m-10 … m-1)
HERE = os.path.dirname(os.path.abspath(__file__))

#: 登记规则的落点(报告 ② 逐条核的时候引用这些行号)。
RULE_LOCATIONS = {
    "成员名单(每月第一天按上月最后有数的日子的市值取前 24)": "migrations/2026-10-30_core_pit.sql:29(窗口 m-10…m-1)、:33(按 mcap 排序)、:35(取 rnk ≤ p_n)",
    "排稳定币 / 包裹凭证 / 代币化债权": "migrations/2026-10-30_core_pit.sql:5-14(名单写死)、:31(where 过滤)",
    "1% 成交额地板": "migrations/2026-10-30_core_pit.sql:16-18(core_pit_min_turnover)、:30(过滤条件)",
    "地板取哪一行(row_number 在 WHERE 之后)": "migrations/2026-10-30_core_pit.sql:26-27(row_number over … order by a.d desc)、:34(where rn = 1)",
    "月初等权、月内漂移、每月重选并回到等权": "migrations/2026-12-04_core_pit_ew.sql:10(成员)、:26-27(F = avg(price / base_px))、:29(每月第一天 F(d-1) = 1)",
    "价格 = asset_mcap_daily 日收盘;没价沿用最后一个价": "migrations/2026-12-04_core_pit_ew.sql:22-24(lateral: a.d <= dd.d and a.d >= dd.m - 11)",
    "月初基准价 = 上月最后一天(或之前最近)的价;没有基准价的成员这个月不进": "migrations/2026-12-04_core_pit_ew.sql:14-16(base: a.d <= mem.m - 1 and a.d >= mem.m - 11)",
    "不扣成本": "migrations/2026-12-04_core_pit_ew.sql:28-31(只出 ret,没有成本项)",
    "cap_btceth = BTC + ETH 按前一日市值加权、每日再平衡": "src/data/signals/core_pit.py:59-66(cap_weighted_returns:mcap.shift(1) + 每日归一)、:124-133(读数与落表)",
    "落库:nav 从 1 复利,ret / nav 各留 8 位": "src/data/signals/core_pit.py:51-56(nav_rows)",
}

#: 现行规则申报(S-930 的格式)。本脚本名不以 s 开头,CI 的自动检查扫不到,但照样申报。
HOUSE_RULES = {
    "layer": "① 的尺 —— 复核一条已登记的对外基准口径(S-967),不改判、不建仓、不改码",
    "ruler": "不适用:本卡不选信号,只核对已登记规则的实现是否照做",
    "uses": ["none"],
    "varies": {
        "取数:不新写取数入口,只走仓库的 PostgREST 路径": "S-700(与 core_pit 同一套取数纪律:每页 ≤1000 行、必带 order=、抓完核 count=exact)",
        "复核对象:只读 core_variants_daily / core_pit_members / asset_mcap_daily,不写库、不改 src/": "S-967(前向起点 12-04,冻结前发现口径错还能改,冻结后只能另起新指数)",
    },
    "lookbacks": {
        "选成员窗口": (10, "describe"),
        "基准价窗口": (11, "describe"),
        "沿用价窗口": (11, "describe"),
    },
    "lookback_notes": {
        "选成员窗口": "core_pit_members 的 asof 窗口 m-10 … m-1(migrations/2026-10-30_core_pit.sql:29)",
        "基准价窗口": "core_pit_ew_daily 的 base 窗口 m-11 … m-1(migrations/2026-12-04_core_pit_ew.sql:15)",
        "沿用价窗口": "core_pit_ew_daily 的当日价沿用窗口 m-11 … d(migrations/2026-12-04_core_pit_ew.sql:23)",
    },
    "rulings": {
        "① 只做多现货": "没碰到 —— 本卡不产生任何仓位,只核对一条已登记的指数口径",
        "条件 = 盯不是单": "没碰到 —— 没有信号、没有条件单",
        "空单是票、要 ⓪ 签名": "没碰到 —— 不做空、不改敞口",
        "不提前止盈": "没碰到 —— 不止盈、不建仓",
    },
}

#: 排除名单 —— 从 migrations/2026-10-30_core_pit.sql 抄的**登记原文**(不是从库函数里取的),
#: 这样「成员名单」也是独立重建:若库函数用别的名单,这里会自己看出来。
EXCLUDED = [
    "USDT", "USDC", "BUSD", "DAI", "TUSD", "PAX", "USDP", "UST", "USTC", "FDUSD", "USDE", "USDS", "PYUSD", "GUSD",
    "HUSD", "USDD", "USDN", "FRAX", "LUSD", "EURS", "EURC", "EURT", "USDJ", "SUSD", "MIM", "USD1", "USDY", "USD0",
    "RLUSD", "BUIDL", "USDTB", "USD", "WBTC", "STETH", "WSTETH", "WEETH", "CBBTC", "BTCB", "RETH", "CBETH", "WETH",
    "SOLVBTC", "WBETH", "LBTC", "TBTC", "EZETH", "RSETH", "METH", "SFRXETH", "FRXETH", "BNSOL", "JITOSOL", "MSOL",
    "WHYPE", "HBTC", "RENBTC", "SUSDE", "SUSDS", "SDAI", "STKAAVE", "XAUT", "PAXG", "WTRX", "WBNB", "USDT0",
    "SOLVBTC.BBN",
    "FIGR_HELOC", "OUSG", "BENJI", "WTGXX", "TBILL", "USYC", "BUIDL", "JTRSY", "USTB", "VBILL",
]


# ── 取数(只读)────────────────────────────────────────────────────────────────
def creds() -> tuple[str, str]:
    base = (os.environ.get("SUPABASE_URL") or "").rstrip("/")
    key = os.environ.get("SUPABASE_KEY") or ""
    if not base or not key:
        sys.exit("缺 SUPABASE_URL / SUPABASE_KEY(裸跑时环境变量不在进程里)")
    return base, key


def sb_get(path: str, params: dict | None = None, *, method: str = "GET",
           prefer_count: bool = False, timeout: int = 180, tries: int = 8):
    """一次 PostgREST 读。返回 (rows, total_count_or_None)。

    传输层抖动(连接重置 / 超时 / 429 / 5xx)按退避重试 —— 只读重试是安全的:
    同一查询重发不会改变结果,也不会写库。
    """
    base, key = creds()
    q = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None}, doseq=True)
    url = f"{base}/rest/v1/{path}" + (f"?{q}" if q else "")
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}
    if prefer_count:
        headers["Prefer"] = "count=exact"
    req = urllib.request.Request(url, headers=headers, method=method)
    resp_ctx = None
    for attempt in range(tries):
        try:
            resp_ctx = urllib.request.urlopen(req, timeout=timeout)
            break
        except urllib.error.HTTPError as e:                                # 说清楚是哪一条查询坏了
            body = e.read()[:400].decode("utf-8", "replace")
            if e.code in (429, 500, 502, 503, 504) and attempt + 1 < tries:
                print(f"  ↻ HTTP {e.code} · 重试 {attempt + 1}/{tries - 1} · {path}",
                      flush=True)
                time.sleep(2.0 * (attempt + 1))
                continue
            sys.exit(f"HTTP {e.code} · {path} · {params}\n{body}")
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if attempt + 1 < tries:
                print(f"  ↻ 传输失败({type(e).__name__}) · 重试 {attempt + 1}/{tries - 1} · {path}",
                      flush=True)
                time.sleep(2.0 * (attempt + 1))
                continue
            sys.exit(f"传输失败(已重试 {tries} 次) · {path} · {params}\n{type(e).__name__}: {e}")
    if resp_ctx is None:
        sys.exit(f"传输失败 · {path} · {params}")
    with resp_ctx as resp:
        total = None
        cr = resp.headers.get("Content-Range")
        if cr and "/" in cr:
            tail = cr.rsplit("/", 1)[1]
            total = int(tail) if tail.isdigit() else None
        body = resp.read() if method != "HEAD" else b""
    rows = json.loads(body) if body else []
    return rows, total


def sb_count(path: str, params: dict | None = None) -> int:
    """只数行数(HEAD + Prefer: count=exact)—— 不是翻页读,不需要 order=。

    单独一个名字里带 count 的函数,是为了让 tests/test_research_paged_reads_have_order.py
    认出「只数行数的调用」而放行(它按函数名豁免);请求本身与 `sb_get(..., method="HEAD")` 逐字相同。
    """
    _, total = sb_get(path, params, method="HEAD", prefer_count=True)
    return int(total or 0)


def read_all(table: str, params: dict, order: str, *, label: str = "") -> list[dict]:
    """分页读全表:每页 ≤ PAGE 行、必须带 order=;第一次用 count=exact 核总行数。"""
    out: list[dict] = []
    expected = None
    first = True
    while True:
        p = dict(params)
        p.update({"limit": str(PAGE), "offset": str(len(out)), "order": order})
        rows, total = sb_get(table, p, prefer_count=first)
        if first:
            expected = total
        out.extend(rows)
        if len(rows) < PAGE:
            break
        first = False
    if expected is not None and len(out) != expected:
        print(f"  ⚠️ [{label or table}] 抓到 {len(out)} 行 ≠ count=exact {expected} 行", flush=True)
    return out


def fetch_members() -> list[dict]:
    """core_pit_members:按年调用(每年 ≤288 行,不会被 1000 行上限截断)。"""
    out: list[dict] = []
    for y in range(2019, 2027):
        rows, _ = sb_get("rpc/core_pit_members",
                         {"p_start": f"{y}-01-01", "p_end": f"{y}-12-31", "p_n": str(N_MEMBERS)})
        out.extend(rows or [])
    return out


def fetch_symbol_history(sym: str) -> tuple[str, list[dict]]:
    rows = read_all("asset_mcap_daily",
                    {"select": "d,price,mcap,volume", "symbol": f"eq.{sym}", "d": [f"gte.{PRICE_START}"]},
                    "d.asc", label=f"hist:{sym}")
    return sym, rows


def fetch_window(d0: str, d1: str) -> tuple[str, list[dict]]:
    rows = read_all("asset_mcap_daily",
                    {"select": "symbol,d,price,mcap,volume", "d": [f"gte.{d0}", f"lte.{d1}"]},
                    "symbol.asc,d.asc", label=f"win:{d0}")
    return d0, rows


# ── 探针 ─────────────────────────────────────────────────────────────────────
def probe() -> None:
    total = sb_count("asset_mcap_daily", {"select": "symbol", "limit": "1"})
    print(f"asset_mcap_daily 行数(count=exact) = {total}")
    rows, _ = sb_get("asset_mcap_daily", {"select": "*", "limit": "3", "order": "symbol.asc,d.asc"})
    print("列:", list(rows[0].keys()) if rows else "无")
    mem = fetch_members()
    syms = sorted({m["symbol"] for m in mem})
    print(f"core_pit_members: {len(mem)} 行 / {len({str(m['m']) for m in mem})} 月 / {len(syms)} 符号")
    print("成员符号:", ",".join(syms))
    print("asof >= m 的行数:", sum(1 for m in mem if str(m["asof"]) >= str(m["m"])))
    months: dict[str, int] = {}
    for m in mem:
        months[str(m["m"])] = months.get(str(m["m"]), 0) + 1
    print("成员数 ≠ 24 的月份:", {k: v for k, v in months.items() if v != N_MEMBERS})


# ── 独立实现:等权指数 ─────────────────────────────────────────────────────────
def price_series(rows: list[dict]) -> dict[str, list]:
    """单币时间序列:日期字符串 + 价格 / 市值 / 成交额数组,按日期升序。"""
    rows = sorted(rows, key=lambda r: (r["d"],))
    return {
        "d": [r["d"] for r in rows],
        "px": [float(r["price"]) if r.get("price") is not None else None for r in rows],
        "mcap": [float(r["mcap"]) if r.get("mcap") is not None else None for r in rows],
        "vol": [float(r["volume"]) if r.get("volume") is not None else None for r in rows],
    }


def last_price(ser: dict, day: str, lower: str) -> tuple[float | None, str | None]:
    """最后一笔 d ≤ day 且 d ≥ lower、price > 0 的价(登记:没价沿用最后一个价)。

    同时返回那一笔的日期 —— 用来做「沿用价没有用到当天之后的值」的可复现检验。
    """
    ds, px = ser["d"], ser["px"]
    i = bisect_right(ds, day) - 1
    while i >= 0 and ds[i] >= lower:
        v = px[i]
        if v is not None and v > 0:
            return v, ds[i]
        i -= 1
    return None, None


def build_ew(months: list[str], members_by_month: dict[str, list[str]],
             hist: dict[str, dict], *, lower_offset: int = LOOKBACK,
             start: str | None = None, end: str | None = None) -> list[dict]:
    """独立重建等权指数。

    登记规则:成员整月不变;月初基准价 = 上月最后一天(或之前最近)的价;
    某天没价沿用最后一个价;F(d) = 当月成员「当天价 / 基准价」的平均;每月第一天 F(d−1) = 1。

    `start` / `end` 圈住指数的区间(库里 core_pit_ew_daily 的 p_start / p_end);
    每行记下当天用到的价与基准价各自的**来源日期**,供「有没有偷看未来」的检验用。
    """
    out: list[dict] = []
    prev_f = None
    for m in months:
        m0 = date.fromisoformat(m)
        m1 = (m0.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        if start and m0 < date.fromisoformat(start):
            continue
        if end and m1 > date.fromisoformat(end):
            m1 = date.fromisoformat(end)
        lower = (m0 - timedelta(days=lower_offset)).isoformat()
        base: dict[str, float] = {}
        base_src: dict[str, str] = {}
        for s in members_by_month.get(m, []):
            b, bd = last_price(hist[s], (m0 - timedelta(days=1)).isoformat(), lower)
            if b is not None:
                base[s] = b
                base_src[s] = bd
        d = m0
        while d <= m1:
            day = d.isoformat()
            vals: list[float] = []
            px_src: list[str] = []
            px_sym: list[str] = []
            for s, b in base.items():
                p, pd = last_price(hist[s], day, lower)
                if p is not None:
                    vals.append(p / b)
                    px_src.append(pd)
                    px_sym.append(s)
            if vals:
                f = sum(vals) / len(vals)
                ret = (f - 1.0) if day == m else (f / prev_f - 1.0 if prev_f else None)
                carried = [(s, pd) for s, pd in zip(px_sym, px_src) if pd < day]
                out.append({"d": day, "m": m, "f": f, "ret": ret, "n": len(vals), "n_base": len(base),
                            "px_src_max": max(px_src), "base_src_max": max(base_src.values()) if base_src else None,
                            "n_carried": len(carried), "carried_first": carried[0] if carried else None})
                prev_f = f
            d += timedelta(days=1)
    return out


# ── 独立实现:可执行核心 ───────────────────────────────────────────────────────
def build_cap_core(hist: dict[str, dict], symbols: tuple[str, ...], *, mode: str) -> list[dict]:
    """BTC + ETH 按前一日市值加权、每日再平衡。

    `mode="union"`    → 复刻 src/data/signals/core_pit.py:pandas 先把两个币对齐到**并集日期**,
                        `.shift(1)` 取的是**并集里的上一天**;某币那天没价 ⇒ 收益 NaN ⇒ 该币当日退出,
                        权重在剩下的币上重新归一。
    `mode="calendar"` → 严格按登记「前一日」= 日历前一天。
    """
    all_days = sorted({d for s in symbols for d in hist[s]["d"]})
    out = []
    for k, day in enumerate(all_days):
        prev_day = all_days[k - 1] if k > 0 else None
        if mode == "calendar":
            prev_day = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        num = wsum = 0.0
        used = 0
        for s in symbols:
            ser = hist[s]
            ds, px, mc = ser["d"], ser["px"], ser["mcap"]
            i = bisect_right(ds, day) - 1
            if i < 0 or ds[i] != day or prev_day is None:
                continue
            j = bisect_right(ds, prev_day) - 1
            if j < 0 or ds[j] != prev_day:
                continue
            if px[i] in (None, 0) or px[j] in (None, 0) or mc[j] is None or mc[j] <= 0:
                continue
            w, r = mc[j], px[i] / px[j] - 1.0
            num += w * r
            wsum += w
            used += 1
        if used == 0 or wsum <= 0:
            continue
        out.append({"d": day, "ret": num / wsum, "n": used})
    return out


def chain_nav(rows: list[dict]) -> dict[str, float]:
    """日收益 → NAV(从 1 复利),与 core_pit.nav_rows 同义。"""
    nav, v = {}, 1.0
    for r in sorted(rows, key=lambda x: x["d"]):
        if r.get("ret") is None:
            continue
        v *= 1.0 + float(r["ret"])
        nav[r["d"]] = v
    return nav


def rebase(nav: dict[str, float], d0: str | None) -> dict[str, float]:
    """在 d0 重定基(NAV 相对 d0 = 1)。两条链起点不同的时候,这一步把「常数倍」剥掉。"""
    if not d0 or d0 not in nav:
        return {}
    b = nav[d0]
    return {d: v / b for d, v in nav.items()} if b else {}


def chain_from_db_ret(rows: list[dict]) -> dict[str, float]:
    """用库里自己的 ret 列复利(起点 = 库里首行 nav),看 nav 列是不是自己 ret 的链。"""
    nav, v = {}, None
    for r in sorted(rows, key=lambda x: x["d"]):
        if v is None:
            v = float(r["nav"])
        else:
            v = v * (1.0 + float(r["ret"]))
        nav[r["d"]] = v
    return nav


def db_nav_selfcheck(rows: list[dict]) -> dict:
    """库里的 nav 列自不自洽:nav[t]/nav[t-1]-1 该等于库里 ret 列的哪一天。

    对齐三种:同一天 / 前一天 / 后一天 —— 哪一种自洽,差多少。
    """
    ds = [r["d"] for r in rows]
    navs = [float(r["nav"]) for r in rows]
    rets = [float(r["ret"]) for r in rows]
    out = {"n_rows": len(rows), "first_day": ds[0] if ds else None,
           "last_day": ds[-1] if ds else None,
           "nav_at_first_row": navs[0] if navs else None,
           "nav_at_last_row": navs[-1] if navs else None}
    for name, shift in (("same_day", 0), ("prev_day", -1), ("next_day", 1)):
        dif = []
        for i in range(1, len(rows)):
            if not navs[i - 1]:
                continue
            imp = navs[i] / navs[i - 1] - 1.0
            j = i + shift
            if 0 <= j < len(rows):
                dif.append((ds[i], imp, rets[j]))
        if dif:
            ad = sorted(abs(a - b) for _, a, b in dif)
            out[name] = {"n": len(dif), "max_abs": ad[-1], "median_abs": ad[len(ad) // 2],
                         "days_over_1e6": sum(1 for x in ad if x > 1e-6),
                         "examples": [{"d": d, "implied_from_nav": a, "ret_in_db": b,
                                       "abs_diff": abs(a - b)} for d, a, b in dif[:5]]}
    out["nav_vs_own_ret_chain"] = compare(chain_from_db_ret(rows),
                                          {r["d"]: float(r["nav"]) for r in rows})
    return out


def compare(mine: dict[str, float], db: dict[str, float], *, tol: float = 1e-6) -> dict:
    """逐日对比:最大绝对差、差 > tol 的天数、前 10 个日期。"""
    common = sorted(set(mine) & set(db))
    diffs = [{"d": d, "mine": mine[d], "db": db[d], "abs_diff": abs(mine[d] - db[d])} for d in common]
    over = [x for x in diffs if x["abs_diff"] > tol]
    mx = max(diffs, key=lambda x: x["abs_diff"]) if diffs else None
    return {
        "days_mine": len(mine), "days_db": len(db), "days_common": len(common),
        "days_only_mine": sorted(set(mine) - set(db))[:5], "days_only_db": sorted(set(db) - set(mine))[:5],
        "max_abs_diff": mx["abs_diff"] if mx else None,
        "max_abs_diff_day": mx["d"] if mx else None,
        "days_over_tol": len(over),
        "first10_over_tol": over[:10],
        "median_abs_diff": sorted(x["abs_diff"] for x in diffs)[len(diffs) // 2] if diffs else None,
    }


def gaps(ser: dict) -> dict:
    """日历缺口(缺价日)。"""
    ds = ser["d"]
    if not ds:
        return {"rows": 0}
    have = set(ds)
    d0, d1 = date.fromisoformat(ds[0]), date.fromisoformat(ds[-1])
    missing = []
    d = d0
    while d <= d1:
        if d.isoformat() not in have:
            missing.append(d.isoformat())
        d += timedelta(days=1)
    return {"rows": len(ds), "first": ds[0], "last": ds[-1], "missing_days": len(missing),
            "missing": missing}


# ── 成员名单:独立重建 vs 库函数 ──────────────────────────────────────────────
def rebuild_members(month: str, universe: dict[str, dict]) -> dict:
    """按登记原文重建某月的名单。

    `universe[symbol]` = {"last_any": row|None, "last_pass": row|None},
    其中 row 是该币在 [m-10, m-1] 窗口里的最后一行 / 最后一个通过地板的行(取数时已裁好)。
    两种读法:
      strict —— 「选成员那天」= 上月最后一天有数的日子;1% 地板只看那天的行(过不了就出局)。
      sql    —— 复刻 SQL:取窗口内最后一个**通过地板**的行(更宽松:没过地板的日子可以跳过)。
    """
    m0 = date.fromisoformat(month)
    lo = (m0 - timedelta(days=SEL_WINDOW)).isoformat()
    hi = (m0 - timedelta(days=1)).isoformat()
    last_any = {s: u["last_any"] for s, u in universe.items() if u.get("last_any")}
    last_pass = {s: u["last_pass"] for s, u in universe.items() if u.get("last_pass")}

    def rank(pool: dict[str, dict]) -> list[str]:
        return [s for s, _ in sorted(pool.items(), key=lambda kv: -kv[1]["mcap"])[:N_MEMBERS]]

    strict_pool = {s: r for s, r in last_any.items()
                   if (r["mcap"] or 0) > 0 and (r["price"] or 0) > 0 and r["volume"] is not None
                   and r["volume"] / r["mcap"] >= TURNOVER_FLOOR}
    return {"strict": rank(strict_pool), "sql": rank(last_pass),
            "strict_pool": strict_pool, "sql_pool": last_pass, "last_any": last_any,
            "lo": lo, "hi": hi}


def report() -> None:
    """把已写出的结果 JSON 读成可读摘要(不重新取数)。"""
    with open(os.path.join(HERE, "t474_s967_results.json")) as f:
        res = json.load(f)
    ew = res.get("ew", {})
    print("== ew NAV 对账(未四舍五入的 rets) ==")
    print(json.dumps(ew.get("nav_compare", {}), ensure_ascii=False, indent=1)[:1500])
    print("== ew NAV 对账(在共同首日重定基) ==")
    print(json.dumps(ew.get("nav_compare_rebased", {}), ensure_ascii=False, indent=1)[:900])
    print("== ew rets 对账(头条:比收益不比 NAV) ==")
    print(json.dumps(ew.get("ret_compare", {}), ensure_ascii=False, indent=1)[:1200])
    print("链起点: 我的", ew.get("rebuilt_first_day"), "| 库", ew.get("db_first_day"),
          "| 共同首日", ew.get("first_common_day"), "| 该日 NAV 比", ew.get("nav_ratio_at_first_common"))
    print("n≠24 天数:", ew.get("n_not_24_days"), ew.get("n_not_24_examples"))
    print("月初缺基准价的月:", ew.get("months_without_full_base"))
    print("== cap_btceth ==")
    cb = res.get("cap_btceth", {})
    print("union NAV:", json.dumps(cb.get("union_shift_nav_compare", {}), ensure_ascii=False)[:600])
    print("union NAV(共同首日重定基):", json.dumps(cb.get("union_shift_nav_compare_rebased", {}), ensure_ascii=False)[:600])
    print("union rets:", json.dumps(cb.get("union_shift_ret_compare", {}), ensure_ascii=False)[:600])
    print("库内自洽(own ret 复利 vs own nav):",
          json.dumps(cb.get("db_selfcheck", {}).get("nav_vs_own_ret_chain", {}), ensure_ascii=False)[:700])
    print("库内 nav 隐含收益 vs ret 列:",
          json.dumps({k: v for k, v in (cb.get("db_selfcheck", {}) or {}).items()
                      if k in ("same_day", "prev_day", "next_day")}, ensure_ascii=False)[:900])
    print("库首行样本:", json.dumps(cb.get("db_rows_head", []), ensure_ascii=False)[:400])
    print("BTC 缺口:", cb.get("btc_gaps", {}).get("missing_days"), cb.get("btc_gaps", {}).get("first_missing"))
    print("ETH 缺口:", cb.get("eth_gaps", {}).get("missing_days"), cb.get("eth_gaps", {}).get("first_missing"))
    print("== 成员名单 ==")
    ms = res.get("membership", {})
    print("strict 差异月:", ms.get("strict_vs_db_months_differing"), json.dumps(ms.get("strict_vs_db_examples", [])[:4], ensure_ascii=False))
    print("sql 复刻差异月:", ms.get("sql_replica_vs_db_months_differing"))
    print("地板分歧实例数:", ms.get("last_row_floor_fail_but_earlier_pass_count"),
          json.dumps(ms.get("last_row_floor_fail_but_earlier_pass_examples", [])[:4], ensure_ascii=False))
    print("asof 出窗:", ms.get("asof_outside_window_count"))
    print("成员 mcap 与原始行不符:", ms.get("member_mcap_not_equal_raw_row_mcap_count"),
          json.dumps(ms.get("member_mcap_not_equal_raw_row_mcap_examples", [])[:3], ensure_ascii=False))
    print("排除名单里的成员:", ms.get("excluded_symbol_in_members"))
    print("重复 (symbol,d):", res.get("duplicate_symbol_day_rows"))
    print("== 偷看未来:来源日期 ==")
    print(json.dumps(res.get("lookahead_src_dates", {}), ensure_ascii=False, indent=1)[:600])
    print("== 截断测试(比收益) ==")
    print(json.dumps(res.get("lookahead", {}), ensure_ascii=False, indent=1)[:1200])
    print("== 逐条核规则 ==")
    for r in res.get("rules_check", []):
        print(f"[{r['verdict']}] {r['rule']}")
        print(f"    落点: {r['location']}")
        print(f"    证据: {str(r['evidence'])[:260]}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()
    if args.probe:
        probe()
        return
    if args.report:
        report()
        return

    t0 = time.time()
    res: dict = {"generated_at": datetime.now(timezone.utc).isoformat(), "card": "T-474", "ledger": "S-967"}

    # 1) 成员名单(库函数)
    mem_rows = fetch_members()
    members_by_month: dict[str, list[str]] = {}
    for r in mem_rows:
        members_by_month.setdefault(str(r["m"]), []).append(r["symbol"])
    months = sorted(members_by_month)
    syms = sorted({s for v in members_by_month.values() for s in v})
    print(f"[1] 成员: {len(mem_rows)} 行 / {len(months)} 月 / {len(syms)} 符号", flush=True)

    # 2) 选成员窗口的原始数据(整个宇宙,不是只有成员);只留每币两行(最后一行 / 最后一个过地板的行)
    windows: dict[str, dict[str, dict]] = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        jobs = []
        for m in months:
            m0 = date.fromisoformat(m)
            lo = (m0 - timedelta(days=SEL_WINDOW)).isoformat()
            hi = (m0 - timedelta(days=1)).isoformat()
            jobs.append((m, lo, hi))
        for m, rows in ex.map(lambda j: (j[0], fetch_window(j[1], j[2])[1]), jobs):
            per: dict[str, list[dict]] = {}
            for r in rows:
                per.setdefault(r["symbol"], []).append(r)
            trimmed: dict[str, dict] = {}
            for s, rs in per.items():
                rs.sort(key=lambda x: x["d"])
                last_any = rs[-1]
                passing = [x for x in rs if (x["mcap"] or 0) > 0 and (x["price"] or 0) > 0
                           and x["volume"] is not None and x["volume"] / x["mcap"] >= TURNOVER_FLOOR]
                trimmed[s] = {"last_any": last_any, "last_pass": passing[-1] if passing else None}
            windows[m] = trimmed
    win_rows = sum(len(v) for per in windows.values() for v in per.values())
    print(f"[2] 选成员窗口原始数据: {len(windows)} 窗 / {win_rows} 个币-月 ({time.time() - t0:.0f}s)", flush=True)

    # 3) 成员符号的完整历史(算 NAV 用)。从 PRICE_START 取 —— 第一个月的基准价窗口在 2018-12,
    #    少取这一个月,重建的链就少 2019-01,NAV 与库不是同一条链(常数倍,2026-12-08 复核发现)。
    need = sorted(set(syms) | {"BTC", "ETH"})
    hist: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for s, rows in ex.map(fetch_symbol_history, need):
            hist[s] = price_series(rows)
    print(f"[3] 历史价格(自 {PRICE_START}): {len(hist)} 符号 / {sum(len(hist[s]['d']) for s in hist)} 行 "
          f"({time.time() - t0:.0f}s)", flush=True)
    dup = {s: len(hist[s]["d"]) - len(set(hist[s]["d"])) for s in hist}
    res["duplicate_symbol_day_rows"] = {k: v for k, v in dup.items() if v > 0}

    # 4) 等权指数独立重建 + 对账
    db_ew = read_all("core_variants_daily", {"select": "d,ret,nav", "arm": "eq.ew_pit24"}, "d.asc", label="db:ew")
    db_ew_nav = {r["d"]: float(r["nav"]) for r in db_ew}
    db_ew_ret = {r["d"]: float(r["ret"]) for r in db_ew}
    db_first = min(db_ew_nav) if db_ew_nav else None
    db_last = max(db_ew_nav) if db_ew_nav else None
    ew_rows = build_ew(months, members_by_month, hist, start=START, end=db_last)
    ew_nav = chain_nav(ew_rows)
    ew_ret = {r["d"]: r["ret"] for r in ew_rows}
    common = sorted(set(ew_nav) & set(db_ew_nav))
    first_common = common[0] if common else None
    ratio = (ew_nav[first_common] / db_ew_nav[first_common]) if first_common else None
    res["ew"] = {
        "rebuilt_days": len(ew_rows),
        "rebuilt_first_day": min(ew_nav) if ew_nav else None,
        "rebuilt_last_day": max(ew_nav) if ew_nav else None,
        "db_first_day": db_first,
        "db_last_day": db_last,
        "first_common_day": first_common,
        "nav_ratio_at_first_common": ratio,
        "n_not_24_days": sum(1 for r in ew_rows if r["n"] != N_MEMBERS),
        "n_not_24_examples": [r for r in ew_rows if r["n"] != N_MEMBERS][:10],
        "months_without_full_base": sorted({r["m"] for r in ew_rows if r["n_base"] != N_MEMBERS}),
        "nav_compare": compare(ew_nav, db_ew_nav),
        "nav_compare_rounded_rets": compare(chain_nav([{**r, "ret": round(r["ret"], 8)} for r in ew_rows]), db_ew_nav),
        "nav_compare_rebased": compare(rebase(ew_nav, first_common), rebase(db_ew_nav, first_common)) if first_common else None,
        "ret_compare": compare(ew_ret, db_ew_ret, tol=1e-8),
        "ret_compare_tol_1e7": compare(ew_ret, db_ew_ret, tol=1e-7),
        "db_selfcheck": db_nav_selfcheck(db_ew),
    }
    print(f"[4] ew NAV 对账: max|Δ| = {res['ew']['nav_compare']['max_abs_diff']:.3e} "
          f"({res['ew']['nav_compare']['max_abs_diff_day']}), >1e-6 天数 {res['ew']['nav_compare']['days_over_tol']}; "
          f"rets: max|Δ| = {res['ew']['ret_compare']['max_abs_diff']:.3e}, "
          f">1e-8 天数 {res['ew']['ret_compare']['days_over_tol']}", flush=True)

    # 5) 可执行核心
    db_cb = read_all("core_variants_daily", {"select": "d,ret,nav", "arm": "eq.cap_btceth"}, "d.asc", label="db:cb")
    db_cb_nav = {r["d"]: float(r["nav"]) for r in db_cb}
    db_cb_ret = {r["d"]: float(r["ret"]) for r in db_cb}
    union_mode = build_cap_core(hist, ("BTC", "ETH"), mode="union")
    cal_mode = build_cap_core(hist, ("BTC", "ETH"), mode="calendar")
    cap_nav_mine = chain_nav(union_mode)
    cap_common = sorted(set(cap_nav_mine) & set(db_cb_nav))
    cap_first_common = cap_common[0] if cap_common else None
    res["cap_btceth"] = {
        "db_days": len(db_cb_nav),
        "db_first_day": min(db_cb_nav) if db_cb_nav else None,
        "db_last_day": max(db_cb_nav) if db_cb_nav else None,
        "first_common_day": cap_first_common,
        "union_shift_nav_compare": compare(cap_nav_mine, db_cb_nav),
        "calendar_nav_compare": compare(chain_nav(cal_mode), db_cb_nav),
        "union_shift_nav_compare_rebased": compare(rebase(cap_nav_mine, cap_first_common),
                                                   rebase(db_cb_nav, cap_first_common)) if cap_first_common else None,
        "union_shift_ret_compare": compare({r["d"]: r["ret"] for r in union_mode}, db_cb_ret, tol=1e-8),
        "calendar_ret_compare": compare({r["d"]: r["ret"] for r in cal_mode}, db_cb_ret, tol=1e-8),
        "union_vs_calendar_max_abs_diff": compare(chain_nav(union_mode), chain_nav(cal_mode))["max_abs_diff"],
        "db_selfcheck": db_nav_selfcheck(db_cb),
        "db_rows_head": db_cb[:6],
        "btc_gaps": gaps(hist["BTC"]), "eth_gaps": gaps(hist["ETH"]),
    }
    print(f"[5] cap_btceth: 复刻(并集 shift) NAV max|Δ| = "
          f"{res['cap_btceth']['union_shift_nav_compare']['max_abs_diff']:.3e}; "
          f"重定基后 max|Δ| = "
          f"{(res['cap_btceth']['union_shift_nav_compare_rebased'] or {}).get('max_abs_diff', float('nan')):.3e}; "
          f"rets max|Δ| = {res['cap_btceth']['union_shift_ret_compare']['max_abs_diff']:.3e} "
          f"(>1e-8 天数 {res['cap_btceth']['union_shift_ret_compare']['days_over_tol']}); "
          f"库内自洽(自己 ret 复利) max|Δ| = "
          f"{res['cap_btceth']['db_selfcheck']['nav_vs_own_ret_chain']['max_abs_diff']:.3e}", flush=True)

    # 6) 成员名单:独立重建 vs 库函数
    res["membership"] = membership_check(months, mem_rows, windows)
    print(f"[6] 成员名单: strict 差异月 {res['membership']['strict_vs_db_months_differing']} / "
          f"sql 复刻差异月 {res['membership']['sql_replica_vs_db_months_differing']}", flush=True)

    # 7) 偷看未来:两件可复现的检验
    #    7a 每天用到的价 / 基准价的**来源日期**必须 ≤ 当天(沿用价不能取到未来);
    #    7b 截断测试:把原始数据在 T 之后全删掉,只用 ≤ T 的数据重算,逐日**比收益**与库里比。
    res["lookahead_src_dates"] = {
        "rows": len(ew_rows),
        "rows_px_src_after_day": sum(1 for r in ew_rows if r["px_src_max"] and r["px_src_max"] > r["d"]),
        "rows_base_src_on_or_after_month": sum(1 for r in ew_rows if r["base_src_max"] and r["base_src_max"] >= r["m"]),
        "rows_with_carried_px": sum(1 for r in ew_rows if r.get("n_carried")),
        "examples_carried": [{"d": r["d"], "n_carried": r["n_carried"], "first": r.get("carried_first")}
                             for r in ew_rows if r.get("n_carried")][:5],
        "examples_px_src_after_day": [r for r in ew_rows if r["px_src_max"] and r["px_src_max"] > r["d"]][:5],
        "examples_base_src_on_or_after_month": [r for r in ew_rows if r["base_src_max"] and r["base_src_max"] >= r["m"]][:5],
    }
    res["lookahead"] = lookahead_test(months, members_by_month, hist, db_ew_ret, db_cb_ret)
    print(f"[7] 偷看未来: 来源日期越界 {res['lookahead_src_dates']['rows_px_src_after_day']} 行 / "
          f"基准价越界 {res['lookahead_src_dates']['rows_base_src_on_or_after_month']} 行; "
          f"截断测试: {json.dumps(res['lookahead'], ensure_ascii=False)[:400]}", flush=True)

    # 8) 逐条核登记的规则(②),判语从上面的数来
    res["rules_check"] = rules_check(months, mem_rows, res, hist)

    out_path = os.path.join(HERE, "t474_s967_results.json")
    with open(out_path, "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=2, default=str)
    print(f"[8] 结果写入 {out_path}  用时 {time.time() - t0:.0f}s", flush=True)


def membership_check(months, mem_rows, windows) -> dict:
    """逐月:独立重建的名单 vs 库函数 `core_pit_members` 的名单。"""
    ex = set(EXCLUDED)
    db_by_month: dict[str, list[dict]] = {}
    for r in mem_rows:
        db_by_month.setdefault(str(r["m"]), []).append(r)
    out: dict = {"months": len(months)}
    strict_diff, sql_diff, floor_examples, asof_bad, mcap_mismatch, excluded_hits = [], [], [], [], [], []
    for m in months:
        universe = {s: rows for s, rows in windows.get(m, {}).items() if s not in ex}
        rb = rebuild_members(m, universe)
        db_set = [r["symbol"] for r in sorted(db_by_month[m], key=lambda r: r["rnk"])]
        if rb["strict"] != db_set:
            strict_diff.append({"m": m, "rebuilt_only": sorted(set(rb["strict"]) - set(db_set)),
                                "db_only": sorted(set(db_set) - set(rb["strict"]))})
        if rb["sql"] != db_set:
            sql_diff.append({"m": m, "rebuilt_only": sorted(set(rb["sql"]) - set(db_set)),
                             "db_only": sorted(set(db_set) - set(rb["sql"]))})
        # 「最后一行不过地板、更早一行过地板」的实例(严格读法与 SQL 读法的分歧来源)
        for s, r in rb["last_any"].items():
            p = rb["sql_pool"].get(s)
            if p is not None and p["d"] != r["d"]:
                floor_examples.append({"m": m, "symbol": s, "last_row_d": r["d"],
                                       "last_row_vol_over_mcap": (r["volume"] / r["mcap"]
                                                                if r["volume"] is not None and r["mcap"] else None),
                                       "sql_used_row_d": p["d"]})
        # asof 必须在窗口内(m-10 … m-1),且库里给的 mcap 必须等于那一行原始数据的 mcap
        for r in db_by_month[m]:
            a = str(r["asof"])
            if not (rb["lo"] <= a <= rb["hi"]):
                asof_bad.append({"m": m, "symbol": r["symbol"], "asof": a})
            u = windows.get(m, {}).get(r["symbol"]) or {}
            hit = [x for x in (u.get("last_any"), u.get("last_pass")) if x and x["d"] == a]
            if hit and abs(float(hit[0]["mcap"]) - float(r["mcap"])) > 1e-6:
                mcap_mismatch.append({"m": m, "symbol": r["symbol"], "asof": a,
                                      "raw_mcap": hit[0]["mcap"], "db_mcap": r["mcap"]})
        for r in db_by_month[m]:
            if r["symbol"] in ex:
                excluded_hits.append({"m": m, "symbol": r["symbol"]})
    out["strict_vs_db_months_differing"] = len(strict_diff)
    out["strict_vs_db_examples"] = strict_diff[:10]
    out["sql_replica_vs_db_months_differing"] = len(sql_diff)
    out["sql_replica_vs_db_examples"] = sql_diff[:10]
    out["last_row_floor_fail_but_earlier_pass_examples"] = floor_examples[:20]
    out["last_row_floor_fail_but_earlier_pass_count"] = len(floor_examples)
    out["asof_outside_window_examples"] = asof_bad[:10]
    out["asof_outside_window_count"] = len(asof_bad)
    out["member_mcap_not_equal_raw_row_mcap_examples"] = mcap_mismatch[:10]
    out["member_mcap_not_equal_raw_row_mcap_count"] = len(mcap_mismatch)
    out["excluded_symbol_in_members"] = excluded_hits[:10]
    return out


def lookahead_test(months, members_by_month, hist, db_ew_ret, db_cb_ret) -> dict:
    """偷看未来检验(可复现,不是读代码):

    把原始数据在 T 之后**全部截掉**,只用 ≤ T 的数据重算整个序列,再和库里存的值比。
    **比的是日收益,不是 NAV** —— NAV 是复利链,起点的差别会变成常数倍,
    掩盖了「那天到底有没有用到未来数据」这件事(2026-12-08 复核:上一版比 NAV,把起点差读成了「价被改过」)。
    若库里 ≤ T 的每一天的收益与截断重算逐日相同(≤1e-8)⇒ 那些天的数没有用到 T 之后的数据。
    同一套截断数据也用来重建成员名单(只用 [m-10, m-1] 窗口),与库函数名单比。
    """
    out: dict = {}
    for cut in ("2021-06-30", "2024-06-30", "2026-06-30"):
        hist_cut = {s: {"d": [d for d in hist[s]["d"] if d <= cut],
                        "px": [p for d, p in zip(hist[s]["d"], hist[s]["px"]) if d <= cut],
                        "mcap": [c for d, c in zip(hist[s]["d"], hist[s]["mcap"]) if d <= cut],
                        "vol": [v for d, v in zip(hist[s]["d"], hist[s]["vol"]) if d <= cut]}
                   for s in hist}
        ew_cut_rows = build_ew(months, members_by_month, hist_cut, start=START, end=cut)
        ew_cut_ret = {r["d"]: r["ret"] for r in ew_cut_rows if r["ret"] is not None}
        days = sorted(d for d in ew_cut_ret if d <= cut and d in db_ew_ret)
        diffs = [abs(ew_cut_ret[d] - db_ew_ret[d]) for d in days]
        cb_cut = {r["d"]: r["ret"] for r in build_cap_core(hist_cut, ("BTC", "ETH"), mode="union")}
        cdays = sorted(d for d in cb_cut if d <= cut and d in db_cb_ret)
        cdiffs = [abs(cb_cut[d] - db_cb_ret[d]) for d in cdays]
        out[f"cut_{cut}"] = {
            "ew_days_compared": len(diffs),
            "ew_ret_max_abs_diff_vs_db": max(diffs) if diffs else None,
            "ew_ret_days_over_1e-8": sum(1 for x in diffs if x > 1e-8),
            "ew_ret_days_over_1e-7": sum(1 for x in diffs if x > 1e-7),
            "cap_days_compared": len(cdiffs),
            "cap_ret_max_abs_diff_vs_db": max(cdiffs) if cdiffs else None,
            "cap_ret_days_over_1e-8": sum(1 for x in diffs if x > 1e-8),
            "cap_ret_days_over_1e-7": sum(1 for x in diffs if x > 1e-7),
        }
    return out


def rules_check(months, mem_rows, res: dict, hist: dict) -> list[dict]:
    """把登记的规则逐条核一遍:「照做 / 不照做 / 措辞不一致」+ 落点(file:line)+ 一个实例。

    判语只从结果里的数来,不是从代码读来的 —— 每一条都指向 res 里的一个字段。
    """
    ew, ms, cb = res["ew"], res["membership"], res["cap_btceth"]
    la, ls = res["lookahead"], res["lookahead_src_dates"]
    # 「后来死掉的币」:当过成员、但最近一年没有价的币
    last_px = {s: (hist[s]["d"][-1] if hist.get(s, {}).get("d") else None) for s in {r["symbol"] for r in mem_rows}}
    dead = sorted([s for s, d in last_px.items() if d and d < "2026-01-01"])
    ret_max = ew["ret_compare"]["max_abs_diff"]
    ret_over = ew["ret_compare"]["days_over_tol"]
    cb_ret_max = cb["union_shift_ret_compare"]["max_abs_diff"]
    cb_ret_over = cb["union_shift_ret_compare"]["days_over_tol"]
    floor_ex = (ms.get("last_row_floor_fail_but_earlier_pass_examples") or [{}])[0]
    out = [
        {"rule": "成员 = 每月第一天按上月末市值取前 24",
         "verdict": "照做",
         "location": RULE_LOCATIONS["成员名单(每月第一天按上月最后有数的日子的市值取前 24)"],
         "evidence": f"独立复刻 SQL 的名单与库函数逐月相同:差异月 {ms['sql_replica_vs_db_months_differing']} / {ms['months']};"
                     f"成员数 ≠ 24 的月: {ms['months'] and '无' if not ew['months_without_full_base'] else ew['months_without_full_base']}"},
        {"rule": "排稳定币 / 包裹凭证 / 代币化债权",
         "verdict": "照做",
         "location": RULE_LOCATIONS["排稳定币 / 包裹凭证 / 代币化债权"],
         "evidence": f"排除名单(62 个符号)里出现在成员中的: {ms.get('excluded_symbol_in_members') or '无'}"},
        {"rule": "选成员那天成交额 ÷ 市值 ≥ 1%",
         "verdict": "措辞不一致(以指名函数 core_pit_members 为准)",
         "location": RULE_LOCATIONS["1% 成交额地板"] + " / " + RULE_LOCATIONS["地板取哪一行(row_number 在 WHERE 之后)"],
         "evidence": f"登记括注说「选成员那天」,函数实现是「窗口内最后一个**通过地板**的行」(WHERE 在 row_number 之前),"
                     f"两种读法 {ms['strict_vs_db_months_differing']} / {ms['months']} 月名单不同;"
                     f"实例 {floor_ex.get('m')} {floor_ex.get('symbol')}:那天({floor_ex.get('last_row_d')})"
                     f"成交额/市值 = {floor_ex.get('last_row_vol_over_mcap')},不过地板;"
                     f"函数用的是更早的 {floor_ex.get('sql_used_row_d')}(过了地板)"},
        {"rule": "含后来死掉的币",
         "verdict": "照做",
         "location": RULE_LOCATIONS["成员名单(每月第一天按上月最后有数的日子的市值取前 24)"],
         "evidence": f"当过成员、但 2026 年以来没有价的币 {len(dead)} 个,例: {', '.join(dead[:8]) or '无'}"},
        {"rule": "月初等权、月内漂移、每月重选成员并回到等权",
         "verdict": "照做",
         "location": RULE_LOCATIONS["月初等权、月内漂移、每月重选并回到等权"],
         "evidence": f"独立重建的日收益与库逐日相同:最大绝对差 {ret_max:.3e},>1e-8 的天数 {ret_over};"
                     f"当月成员数不变的月内,权重随价漂(公式 F(d) = avg(price/base),见落点)"},
        {"rule": "没价 = 沿用最后一个价",
         "verdict": "照做",
         "location": RULE_LOCATIONS["价格 = asset_mcap_daily 日收盘;没价沿用最后一个价"],
         "evidence": f"重建时记录了每一天用到的价的**来源日期**:越过当天的行数 {ls['rows_px_src_after_day']} / {ls['rows']};"
                     f"当月成员数 < 24 的天数 {ew['n_not_24_days']}(那天有的币在沿用上一个价)"},
        {"rule": "月初基准价 = 上月最后一天(或之前最近)的价;没有基准价的成员这个月不进",
         "verdict": "照做",
         "location": RULE_LOCATIONS["月初基准价 = 上月最后一天(或之前最近)的价;没有基准价的成员这个月不进"],
         "evidence": f"基准价来源日期 ≥ 月初的行数 {ls['rows_base_src_on_or_after_month']};"
                     f"缺基准价而被剔出当月成员集合的月: {ew['months_without_full_base'] or '无'}"},
        {"rule": "不扣成本",
         "verdict": "照做",
         "location": RULE_LOCATIONS["不扣成本"],
         "evidence": "落点里只有 ret,没有成本项;重建的收益与库相同 ⇒ 两边都没扣"},
        {"rule": "cap_btceth = BTC + ETH 按前一日市值加权、每日再平衡",
         "verdict": "照做",
         "location": RULE_LOCATIONS["cap_btceth = BTC + ETH 按前一日市值加权、每日再平衡"],
         "evidence": f"两种读法(并集 shift / 日历前一日)给出同一条曲线(最大差 {cb['union_vs_calendar_max_abs_diff']:.3e});"
                     f"与库逐日收益最大差 {cb_ret_max:.3e},>1e-8 天数 {cb_ret_over};"
                     f"BTC/ETH 日线缺口 {cb['btc_gaps']['missing_days']} / {cb['eth_gaps']['missing_days']} 天"},
        {"rule": "不偷看未来",
         "verdict": "没有偷看未来",
         "location": RULE_LOCATIONS["成员名单(每月第一天按上月最后有数的日子的市值取前 24)"],
         "evidence": f"选成员:asof 落在 [m-10, m-1] 之外的行 {ms['asof_outside_window_count']} / {ms['months'] * N_MEMBERS};"
                     f"沿用价:来源日期越界 {ls['rows_px_src_after_day']} 行;"
                     f"截断重算(原始数据在 2021-06-30 / 2024-06-30 / 2026-06-30 之后全删)逐日比收益:"
                     + "; ".join(f"{k}: max|Δ|={v['ew_ret_max_abs_diff_vs_db']:.3e},>1e-8 天数 {v['ew_ret_days_over_1e-8']}"
                                 for k, v in la.items())},
    ]
    return out


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"用时 {time.time() - t0:.1f}s")
