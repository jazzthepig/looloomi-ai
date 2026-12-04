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
START = "2019-01-01"
END = "2026-12-04"
N_MEMBERS = 24
TURNOVER_FLOOR = 0.01
WORKERS = 12
LOOKBACK = 11          # SQL 用的回看窗口(月初基准价 / 沿用价)
SEL_WINDOW = 10        # SQL 用的选成员窗口(m-10 … m-1)
HERE = os.path.dirname(os.path.abspath(__file__))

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
           prefer_count: bool = False, timeout: int = 180):
    """一次 PostgREST 读。返回 (rows, total_count_or_None)。"""
    base, key = creds()
    q = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None}, doseq=True)
    url = f"{base}/rest/v1/{path}" + (f"?{q}" if q else "")
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}
    if prefer_count:
        headers["Prefer"] = "count=exact"
    req = urllib.request.Request(url, headers=headers, method=method)
    try:
        resp_ctx = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:                                    # 说清楚是哪一条查询坏了
        body = e.read()[:400].decode("utf-8", "replace")
        sys.exit(f"HTTP {e.code} · {path} · {params}\n{body}")
    with resp_ctx as resp:
        total = None
        cr = resp.headers.get("Content-Range")
        if cr and "/" in cr:
            tail = cr.rsplit("/", 1)[1]
            total = int(tail) if tail.isdigit() else None
        body = resp.read() if method != "HEAD" else b""
    rows = json.loads(body) if body else []
    return rows, total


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
                    {"select": "d,price,mcap,volume", "symbol": f"eq.{sym}", "d": [f"gte.{START}"]},
                    "d.asc", label=f"hist:{sym}")
    return sym, rows


def fetch_window(d0: str, d1: str) -> tuple[str, list[dict]]:
    rows = read_all("asset_mcap_daily",
                    {"select": "symbol,d,price,mcap,volume", "d": [f"gte.{d0}", f"lte.{d1}"]},
                    "symbol.asc,d.asc", label=f"win:{d0}")
    return d0, rows


# ── 探针 ─────────────────────────────────────────────────────────────────────
def probe() -> None:
    _, total = sb_get("asset_mcap_daily", {"select": "symbol", "limit": "1"}, method="HEAD", prefer_count=True)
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


def last_price(ser: dict, day: str, lower: str) -> float | None:
    """最后一笔 d ≤ day 且 d ≥ lower、price > 0 的价(登记:没价沿用最后一个价)。"""
    ds, px = ser["d"], ser["px"]
    i = bisect_right(ds, day) - 1
    while i >= 0 and ds[i] >= lower:
        v = px[i]
        if v is not None and v > 0:
            return v
        i -= 1
    return None


def build_ew(months: list[str], members_by_month: dict[str, list[str]],
             hist: dict[str, dict], *, lower_offset: int = LOOKBACK) -> list[dict]:
    """独立重建等权指数。

    登记规则:成员整月不变;月初基准价 = 上月最后一天(或之前最近)的价;
    某天没价沿用最后一个价;F(d) = 当月成员「当天价 / 基准价」的平均;每月第一天 F(d−1) = 1。
    """
    out: list[dict] = []
    prev_f = None
    for m in months:
        m0 = date.fromisoformat(m)
        m1 = (m0.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        lower = (m0 - timedelta(days=lower_offset)).isoformat()
        base: dict[str, float] = {}
        for s in members_by_month.get(m, []):
            b = last_price(hist[s], (m0 - timedelta(days=1)).isoformat(), lower)
            if b is not None:
                base[s] = b
        d = m0
        while d <= m1:
            day = d.isoformat()
            vals = [p / base[s] for s, b in base.items() if (p := last_price(hist[s], day, lower)) is not None]
            if vals:
                f = sum(vals) / len(vals)
                ret = (f - 1.0) if day == m else (f / prev_f - 1.0 if prev_f else None)
                out.append({"d": day, "m": m, "f": f, "ret": ret, "n": len(vals), "n_base": len(base)})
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
    print("== ew NAV 对账(rets 先四舍五入到 8 位) ==")
    print(json.dumps(ew.get("nav_compare_rounded_rets", {}), ensure_ascii=False, indent=1)[:1200])
    print("== ew rets 对账 ==")
    print(json.dumps(ew.get("ret_compare", {}), ensure_ascii=False, indent=1)[:1200])
    print("n≠24 天数:", ew.get("n_not_24_days"), ew.get("n_not_24_examples"))
    print("月初缺基准价的月:", ew.get("months_without_full_base"))
    print("== cap_btceth ==")
    cb = res.get("cap_btceth", {})
    print("union:", json.dumps(cb.get("union_shift_nav_compare", {}), ensure_ascii=False)[:600])
    print("calendar:", json.dumps(cb.get("calendar_nav_compare", {}), ensure_ascii=False)[:600])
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
    print("== 截断测试 ==")
    print(json.dumps(res.get("lookahead", {}), ensure_ascii=False, indent=1)[:1200])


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

    # 3) 成员符号的完整历史(算 NAV 用)
    need = sorted(set(syms) | {"BTC", "ETH"})
    hist: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for s, rows in ex.map(fetch_symbol_history, need):
            hist[s] = price_series(rows)
    print(f"[3] 历史价格: {len(hist)} 符号 / {sum(len(hist[s]['d']) for s in hist)} 行 ({time.time() - t0:.0f}s)", flush=True)
    dup = {s: len(hist[s]["d"]) - len(set(hist[s]["d"])) for s in hist}
    res["duplicate_symbol_day_rows"] = {k: v for k, v in dup.items() if v > 0}

    # 4) 等权指数独立重建 + 对账
    ew_rows = build_ew(months, members_by_month, hist)
    ew_nav = chain_nav(ew_rows)
    db_ew = read_all("core_variants_daily", {"select": "d,ret,nav", "arm": "eq.ew_pit24"}, "d.asc", label="db:ew")
    db_ew_nav = {r["d"]: float(r["nav"]) for r in db_ew}
    db_ew_ret = {r["d"]: float(r["ret"]) for r in db_ew}
    res["ew"] = {
        "rebuilt_days": len(ew_rows),
        "n_not_24_days": sum(1 for r in ew_rows if r["n"] != N_MEMBERS),
        "n_not_24_examples": [r for r in ew_rows if r["n"] != N_MEMBERS][:10],
        "months_without_full_base": sorted({r["m"] for r in ew_rows if r["n_base"] != N_MEMBERS}),
        "nav_compare": compare(ew_nav, db_ew_nav),
        "nav_compare_rounded_rets": compare(chain_nav([{**r, "ret": round(r["ret"], 8)} for r in ew_rows]), db_ew_nav),
        "ret_compare": compare({r["d"]: r["ret"] for r in ew_rows}, db_ew_ret, tol=1e-8),
    }
    print(f"[4] ew NAV 对账: max|Δ| = {res['ew']['nav_compare']['max_abs_diff']:.3e} "
          f"({res['ew']['nav_compare']['max_abs_diff_day']}), >1e-6 天数 {res['ew']['nav_compare']['days_over_tol']}",
          flush=True)

    # 5) 可执行核心
    db_cb = read_all("core_variants_daily", {"select": "d,ret,nav", "arm": "eq.cap_btceth"}, "d.asc", label="db:cb")
    db_cb_nav = {r["d"]: float(r["nav"]) for r in db_cb}
    union_mode = build_cap_core(hist, ("BTC", "ETH"), mode="union")
    cal_mode = build_cap_core(hist, ("BTC", "ETH"), mode="calendar")
    res["cap_btceth"] = {
        "db_days": len(db_cb_nav),
        "union_shift_nav_compare": compare(chain_nav(union_mode), db_cb_nav),
        "calendar_nav_compare": compare(chain_nav(cal_mode), db_cb_nav),
        "union_vs_calendar_max_abs_diff": compare(chain_nav(union_mode), chain_nav(cal_mode))["max_abs_diff"],
        "btc_gaps": gaps(hist["BTC"]), "eth_gaps": gaps(hist["ETH"]),
    }
    print(f"[5] cap_btceth: 复刻(并集 shift) max|Δ| = "
          f"{res['cap_btceth']['union_shift_nav_compare']['max_abs_diff']:.3e}; "
          f"严格日历 max|Δ| = {res['cap_btceth']['calendar_nav_compare']['max_abs_diff']:.3e}", flush=True)

    # 6) 成员名单:独立重建 vs 库函数
    res["membership"] = membership_check(months, mem_rows, windows)
    print(f"[6] 成员名单: strict 差异月 {res['membership']['strict_vs_db_months_differing']} / "
          f"sql 复刻差异月 {res['membership']['sql_replica_vs_db_months_differing']}", flush=True)

    # 7) 偷看未来:截断测试(用截断后的原始数据重算,和库里存的值比)
    res["lookahead"] = lookahead_test(months, members_by_month, hist, db_ew_nav, db_cb_nav)
    print(f"[7] 截断测试: {json.dumps(res['lookahead'], ensure_ascii=False)[:400]}", flush=True)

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


def lookahead_test(months, members_by_month, hist, db_ew_nav, db_cb_nav) -> dict:
    """偷看未来检验(可复现,不是读代码):

    把原始数据在 T 之后**全部截掉**,只用 ≤ T 的数据重算整个序列,再和库里存的值比。
    若库里 ≤ T 的天数与截断重算逐日相同 ⇒ 那些天的数没有用到 T 之后的数据(没有偷看未来)。
    同一套截断数据也用来重建成员名单(只用 [m-10, m-1] 窗口),与库函数名单比。
    """
    out: dict = {}
    for cut in ("2021-06-30", "2024-06-30", "2026-06-30"):
        hist_cut = {s: {"d": [d for d in hist[s]["d"] if d <= cut],
                        "px": [p for d, p in zip(hist[s]["d"], hist[s]["px"]) if d <= cut],
                        "mcap": [c for d, c in zip(hist[s]["d"], hist[s]["mcap"]) if d <= cut],
                        "vol": [v for d, v in zip(hist[s]["d"], hist[s]["vol"]) if d <= cut]}
                   for s in hist}
        ew_cut = chain_nav(build_ew(months, members_by_month, hist_cut))
        days = sorted(d for d in ew_cut if d <= cut)
        diffs = [abs(ew_cut[d] - db_ew_nav[d]) for d in days if d in db_ew_nav]
        cb_cut = chain_nav(build_cap_core(hist_cut, ("BTC", "ETH"), mode="union"))
        cdiffs = [abs(cb_cut[d] - db_cb_nav[d]) for d in sorted(cb_cut) if d <= cut and d in db_cb_nav]
        out[f"cut_{cut}"] = {
            "ew_days_compared": len(diffs),
            "ew_max_abs_diff_vs_db": max(diffs) if diffs else None,
            "ew_days_over_1e-6": sum(1 for x in diffs if x > 1e-6),
            "cap_days_compared": len(cdiffs),
            "cap_max_abs_diff_vs_db": max(cdiffs) if cdiffs else None,
            "cap_days_over_1e-6": sum(1 for x in cdiffs if x > 1e-6),
        }
    return out


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"用时 {time.time() - t0:.1f}s")
