#!/usr/bin/env python3
"""T-476「瀑布之后做空,期望是正的吗?」—— 检验 / 挖掘(Seth 2026-12-06 派活)。

只读:Supabase publishable key(ohlcv_daily / funding_history / state_daily),不写库、不改生产。
规则的数字部分全部 import 自 `src/data/evaluation/house_rules.py`(T-370 v1 的唯一实现),
零分布 / 分位 / 多空盈亏用 `src/data/evaluation/apparatus.py` —— 本脚本不另写一份。

用法:
    python3 docs/research/t476_short_after_waterfall.py --probe     # 只看数据形状
    python3 docs/research/t476_short_after_waterfall.py             # 全量,写 JSON + 报告
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.data.evaluation.apparatus import (  # noqa: E402
    percentile_of,
    random_dates_like,
)
from src.data.evaluation.house_rules import T370, funding_7d  # noqa: E402

SYMS = ("BTC", "ETH")
FROM = "2017-08-01"
PRIMARY = "close"       # 主检验:收盘破此前 20 根日线的**收盘**最低(派活口径)
SECOND = "low"          # 对照:T-370 v1 的唯一实现(收盘破此前 20 根日线的最低)
DROP7 = -0.20           # 条件样本:进场前 7 日累计跌幅 ≥ 20%
N_NULL = 500
SEED = 47620261206

LOOKBACK = T370["lookback"]
STOP_ABOVE = T370["stop_above"]
STOP_CAP = T370["stop_cap"]
HORIZON_D = T370["horizon_d"]

VARIANT_LABEL = {
    "close": "主检验:破 20 日**收盘**低(派活口径)",
    "low": "对照:破 20 日**最低**价(house_rules 的唯一实现)",
    "full": "敏感性:T-370 v1 完整触发(破 20 日收盘低 + 面板抽 stable_supply_30d < 0)",
}


# ── 读库(publishable key;每页 1000,按主键排序,翻页核总行数)────────────────────
def _creds() -> tuple[str, str]:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    if not url or not key:
        raise SystemExit("缺 SUPABASE_URL / SUPABASE_KEY(环境里应该有;不读 .env)")
    return url.rstrip("/"), key


def _qs(params: dict) -> str:
    return "&".join(
        f"{k}={urllib.parse.quote(str(v), safe='(),.*:=<>')}" for k, v in params.items()
    )


def rest_get(url: str, key: str, table: str, params: dict, order: str, limit: int = 1000,
             offset: int = 0, count_exact: bool = False) -> tuple[list[dict], str]:
    q = dict(params)
    q["order"] = order
    q["limit"] = str(limit)
    q["offset"] = str(offset)
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
    }
    if count_exact:
        headers["Prefer"] = "count=exact"
    req = urllib.request.Request(f"{url}/rest/v1/{table}?{_qs(q)}", headers=headers)
    with urllib.request.urlopen(req, timeout=180) as r:
        body = r.read().decode("utf-8")
        cr = r.headers.get("Content-Range", "")
    return json.loads(body or "[]"), cr


def fetch_all(url: str, key: str, table: str, params: dict, order: str) -> tuple[list[dict], int]:
    rows: list[dict] = []
    off = 0
    while True:
        page, _cr = rest_get(url, key, table, params, order, limit=1000, offset=off)
        rows.extend(page)
        if len(page) < 1000:
            break
        off += 1000
        if off > 200_000:
            break
    # 总行数核一遍(Prefer: count=exact)
    _, cr2 = rest_get(url, key, table, params, order, limit=1, offset=0, count_exact=True)
    total = -1
    if "/" in cr2:
        try:
            total = int(cr2.rsplit("/", 1)[1])
        except ValueError:
            total = -1
    return rows, total


# ── 数据装载 ──────────────────────────────────────────────────────────────────
def load() -> dict:
    url, key = _creds()
    out: dict = {}

    rows, total = fetch_all(
        url, key, "ohlcv_daily",
        {"symbol": "in.(BTC,ETH)", "source": "eq.binance_hist", "trade_date": f"gte.{FROM}"},
        "symbol.asc,trade_date.asc",
    )
    bars: dict[str, list[dict]] = {s: [] for s in SYMS}
    for r in rows:
        s = str(r.get("symbol", "")).upper()
        if s not in bars:
            continue
        try:
            bars[s].append({
                "d": str(r["trade_date"])[:10],
                "open": float(r["open"]), "high": float(r["high"]),
                "low": float(r["low"]), "close": float(r["close"]),
            })
        except (KeyError, TypeError, ValueError):
            continue
    for s in bars:
        bars[s].sort(key=lambda b: b["d"])
    out["bars"] = bars
    out["ohlcv_rows"] = len(rows)
    out["ohlcv_total"] = total

    frows, ftotal = fetch_all(
        url, key, "funding_history",
        {"symbol": "in.(BTC,ETH)", "venue": "eq.binance_perp", "funding_time": f"gte.{FROM}"},
        "symbol.asc,funding_time.asc",
    )
    funding: dict[str, list[dict]] = {s: [] for s in SYMS}
    for r in frows:
        s = str(r.get("symbol", "")).upper()
        if s not in funding or r.get("funding_rate") is None:
            continue
        funding[s].append({"funding_time": str(r["funding_time"]),
                           "funding_rate": float(r["funding_rate"])})
    out["funding"] = funding
    out["funding_rows"] = len(frows)
    out["funding_total"] = ftotal

    # state_daily:完整 T-370 触发还要 stable_supply_30d < 0(面板抽)
    srows: list[dict] = []
    try:
        srows, _ = fetch_all(
            url, key, "state_daily",
            {"feature": "eq.stable_supply_30d", "d": f"gte.{FROM}"},
            "d.asc",
        )
    except Exception as e:  # 表/列不在也不该让主检验崩
        out["state_err"] = repr(e)
    stable = {}
    for r in srows:
        v = r.get("value", r.get("v"))
        if v is None:
            continue
        try:
            stable[str(r.get("d"))[:10]] = float(v)
        except (TypeError, ValueError):
            continue
    out["stable_supply_30d"] = stable
    return out


# ── 规则(数字全部来自 house_rules)─────────────────────────────────────────────
def ma200_dist(closes: list[float], i: int) -> float | None:
    """dist_200 = 收盘 / 近 200 日均价 − 1(窗口内 ≥ 180 个点,与 state_daily 同口径)。"""
    if i < 180:
        return None
    w = closes[max(0, i - 200):i]
    if len(w) < 180:
        return None
    return closes[i] / (sum(w) / len(w)) - 1.0


def build_panel(bars: list[dict], funding_rows: list[dict]) -> dict:
    """把一个币的日线预折成数组(零分布抽样要跑 500×N 次,不能每次重算)。"""
    n = len(bars)
    closes = [b["close"] for b in bars]
    dates = [date.fromisoformat(b["d"]) for b in bars]
    lo20c: list[float | None] = [None] * n
    lo20l: list[float | None] = [None] * n
    for i in range(LOOKBACK, n):
        lo20c[i] = min(closes[i - LOOKBACK:i])
        lo20l[i] = min(x["low"] for x in bars[i - LOOKBACK:i])
    return {
        "bars": bars,
        "closes": closes,
        "dates": dates,
        "idx": {b["d"]: k for k, b in enumerate(bars)},
        "lo20c": lo20c,
        "lo20l": lo20l,
        "d200": [ma200_dist(closes, i) for i in range(n)],
        "f7": [funding_7d(funding_rows, b["d"]) for b in bars],
        "last_d": dates[-1] if dates else None,
    }


def lo20_of(panel: dict, i: int, variant: str) -> float | None:
    return panel["lo20c"][i] if variant in ("close", "full") else panel["lo20l"][i]


def simulate(panel: dict, sig_i: int, lo20: float) -> dict | None:
    """进场 = 信号日次日开盘;认错线 = min(lo20 × 1.01, 进场 × 1.08)(若 1.01 那条已在进场下方 ⇒ 退到 8% 帽);
    拿满 28 天(到期 = 信号日 + 28 天收盘);中途 high ≥ 认错线即被打掉。
    R = (进场 − 出场) / (认错线 − 进场);被打掉 ⇒ R = −1。"""
    bars, dates = panel["bars"], panel["dates"]
    i = sig_i + 1
    if i >= len(bars):
        return None
    entry = bars[i]["open"]
    stop = min(lo20 * STOP_ABOVE, entry * STOP_CAP)
    fallback = False
    if stop <= entry:
        stop = entry * STOP_CAP
        fallback = True
    risk = stop - entry
    end_d = dates[sig_i] + timedelta(days=HORIZON_D)
    for j in range(i, len(bars)):
        if dates[j] > end_d:
            break
        if bars[j]["high"] >= stop:
            return {"entry": entry, "stop": stop, "exit": stop, "r": -1.0,
                    "exit_d": bars[j]["d"], "stopped": True,
                    "days_to_stop": (dates[j] - dates[i]).days, "fallback": fallback}
    last = i
    for j in range(i, len(bars)):
        if dates[j] > end_d:
            break
        last = j
    exit_px = bars[last]["close"]
    return {"entry": entry, "stop": stop, "exit": exit_px,
            "r": (entry - exit_px) / risk, "exit_d": bars[last]["d"], "stopped": False,
            "days_to_stop": None, "fallback": fallback}


def make_tickets(panel: dict, variant: str, stable: dict | None = None,
                 need_stable: bool = False) -> list[dict]:
    """按 T-370 v1 的触发扫出空票。variant: 'close' / 'low' / 'full'。

    条件:收盘 < 此前 20 根日线的最低(收)价(不含当天)· dist_200 < 0 · 7 日资金费 > 0
          ·(full 才有)stable_supply_30d < 0。"""
    out: list[dict] = []
    bars = panel["bars"]
    for i, b in enumerate(bars):
        if i < LOOKBACK:
            continue
        lo20 = lo20_of(panel, i, variant)
        d200 = panel["d200"][i]
        f7 = panel["f7"][i]
        if lo20 is None or d200 is None or f7 is None:
            continue
        if not (b["close"] < lo20 and d200 < 0 and f7 > 0):
            continue
        if need_stable:
            st = (stable or {}).get(b["d"])
            if st is None or not (st < 0):
                continue
        out.append({"i": i, "d": b["d"], "close": b["close"], "lo20": lo20,
                    "dist_200": d200, "f7": f7})
    return out


def attach(panel: dict, tickets: list[dict]) -> list[dict]:
    """给每张票补上:进场日 / 认错线 / 28 天结果 / 进场前 7 日累计跌幅。"""
    closes, bars = panel["closes"], panel["bars"]
    out = []
    for t in tickets:
        i = t["i"]
        rec = dict(t)
        sim = simulate(panel, i, t["lo20"])
        rec["sim"] = sim
        rec["complete"] = sim is not None
        rec["drop7"] = (closes[i] / closes[i - 7] - 1.0) if i >= 7 else None
        if i + 1 < len(bars):
            rec["entry_d"] = bars[i + 1]["d"]
            rec["entry_px"] = bars[i + 1]["open"]
        else:
            rec["entry_d"] = None
            rec["entry_px"] = None
        out.append(rec)
    return out


def stats(tickets: list[dict]) -> dict:
    """一组票的读数:票数 / R 中位与均值 / 胜率 / 28 天内被打掉 / 进场 3 天内被打掉。"""
    usable = [t for t in tickets if t.get("complete") and t["sim"] is not None]
    rs = [t["sim"]["r"] for t in usable]
    stopped = [t for t in usable if t["sim"]["stopped"]]
    stopped3 = [t for t in usable if t["sim"]["stopped"] and (t["sim"]["days_to_stop"] or 0) <= 3]
    n = len(usable)
    return {
        "n_tickets": len(tickets),
        "n_usable": n,
        "r_mean": (sum(rs) / n) if n else None,
        "r_median": median(rs) if n else None,
        "win_rate": (sum(1 for r in rs if r > 0) / n) if n else None,
        "stopped_28d_rate": (len(stopped) / n) if n else None,
        "stopped_3d_rate": (len(stopped3) / n) if n else None,
        "n_stopped_28d": len(stopped),
        "n_stopped_3d": len(stopped3),
        "n_fallback": sum(1 for t in usable if t["sim"]["fallback"]),
        "rs": rs,
    }


def by_year(tickets: list[dict]) -> dict:
    out: dict = {}
    for t in tickets:
        out.setdefault(t["d"][:4], []).append(t)
    return {y: {**{k: v for k, v in stats(ts).items() if k != "rs"},
                "n_drop": sum(1 for x in ts if (x.get("drop7") or 0) <= DROP7)}
            for y, ts in sorted(out.items())}


def fwd_returns(panels: dict, tickets: list[dict], horizons=(7, 14, 28)) -> dict:
    """条件样本上「不做空」的结果:进场(次日开盘)之后 h 个日历日的收益分布。"""
    bys: dict[str, dict] = {}
    for s in SYMS:
        bs = panels[s]["bars"]
        idx = panels[s]["idx"]
        per_h: dict[int, list[float]] = {h: [] for h in horizons}
        for t in tickets:
            if t.get("sym") != s:
                continue
            e = t.get("entry_d")
            if e is None:
                continue
            j = idx.get(e)
            if j is None:
                continue
            for h in horizons:
                k = j + h - 1
                if k < len(bs):
                    per_h[h].append(bs[k]["close"] / bs[j]["open"] - 1.0)
        bys[s] = {}
        for h in horizons:
            v = per_h[h]
            bys[s][f"h{h}"] = {
                "n": len(v),
                "mean": (sum(v) / len(v)) if v else None,
                "median": median(v) if v else None,
                "min": min(v) if v else None,
                "max": max(v) if v else None,
                "pct_positive": (sum(1 for x in v if x > 0) / len(v)) if v else None,
                "values": v,
            }
    return bys


# ── 零信号对照:同年份随机日期 + 同一套机械 ───────────────────────────────────
def eligible_dates(panel: dict) -> list[str]:
    """可当随机进场日的日期:有 200 日历史、资金费有值、次日可进场、还有 28 天的未来。"""
    out = []
    bars, dates = panel["bars"], panel["dates"]
    last = panel["last_d"]
    for i, b in enumerate(bars):
        if i < 200 or i + 1 >= len(bars):
            continue
        if panel["f7"][i] is None:
            continue
        if dates[i] + timedelta(days=HORIZON_D) > last:
            continue
        out.append(b["d"])
    return out


def trade_at(panel: dict, d: str, variant: str) -> dict | None:
    """在指定日期按同一套机械做一次空票(不看触发是否成立 —— 这是零信号对照)。"""
    i = panel["idx"].get(d)
    if i is None or i < LOOKBACK:
        return None
    lo20 = lo20_of(panel, i, variant)
    if lo20 is None:
        return None
    return simulate(panel, i, lo20)


def null_random(panels: dict, variant: str, anchor: list[dict], eligible_by: dict,
                n_draws: int = N_NULL, seed: int = SEED, waterfall_only: bool = False) -> list[float]:
    """零分布:每次抽样把每张票换成**同年份**的一个随机日期,用同一套机械做空,取该组的 R 均值。

    waterfall_only=True:只保留随机日期里也满足「进场前 7 日累计跌幅 ≥ 20%」的那些
    (次级对照 —— 检验瀑布这个条件本身是否优于随机瀑布日)。
    """
    import numpy as np
    rng = np.random.default_rng(seed)
    ev = [(t["sym"], t["d"]) for t in anchor]
    vals: list[float] = []
    for _ in range(n_draws):
        picked = random_dates_like(ev, eligible_by, rng, stratum=lambda d: d[:4])
        rs = []
        for (sym, _), (_, nd) in zip(ev, picked):
            if nd is None:
                continue
            p = panels[sym]
            i = p["idx"].get(nd)
            if i is None:
                continue
            if waterfall_only:
                if i < 7 or p["closes"][i] / p["closes"][i - 7] - 1.0 > DROP7:
                    continue
            sim = trade_at(p, nd, variant)
            if sim is None:
                continue
            rs.append(sim["r"])
        if rs:
            vals.append(sum(rs) / len(rs))
    return vals


# ── 报告 ──────────────────────────────────────────────────────────────────────
def fmt(x, nd=3):
    if x is None:
        return "—"
    if isinstance(x, float):
        if math.isnan(x) or math.isinf(x):
            return "—"
        return f"{x:.{nd}f}"
    return str(x)


def build_report(res: dict) -> str:
    L: list[str] = []
    A = L.append
    A("# T-476「瀑布之后做空,期望是正的吗?」—— 检验 / 挖掘")
    A("")
    A("> Seth 2026-12-06 派活(只读研究;不改生产、不改规则)。数据:`ohlcv_daily`(source=binance_hist)")
    A("> BTC / ETH 自 2017-08 起的日线 + `funding_history`(venue=binance_perp)。")
    A("> 规则的数字部分 import 自 `src/data/evaluation/house_rules.py`(T-370 v1 的唯一实现);")
    A("> 零分布 / 分位用 `src/data/evaluation/apparatus.py`;本脚本不另写一份。")
    A("")
    A("---")
    A("")
    A("## 0. 预注册判据(先写下,再算)")
    A("")
    A("**J1(站得住)** 条件组(进场前 7 日累计跌幅 ≥ 20% 的 v1 空票)的 **R 均值 > 0**,且高于")
    A("**同年份随机日期进同规格空票 500 次零分布的 75 分位** ⇒ 判「瀑布之后做空站得住」。")
    A("")
    A("**J2(规则建议)** 条件组**进场 3 天内被认错线打掉**的比例 > 全部组同一比例的 **1.5 倍**")
    A("⇒ **建议**(只建议,规则不改)v1 在高波动态把认错线换成 ATR 口径。")
    A("")
    A("**J3(条件是否有信息)** 条件组 R 均值 ≤ 全部组 R 均值 ⇒ 瀑布这个条件本身没有加值;")
    A("即使 J1 过了,也只说明「做空这个方向」站得住,不说明「瀑布之后做空」站得住。")
    A("")
    A("预注册的其余口径(写在这里,不在事后改):")
    A("")
    A("- **进场**:信号日 D 的**次日开盘**(派活口径)。")
    A("- **认错线**:`min(被破的那一档 × 1.01, 进场 × 1.08)`;若 1.01 那条已在进场下方")
    A("  (次日开盘跳空越过),退到 8% 帽(进场 × 1.08),并单独计数。")
    A("- **到期**:信号日 + 28 天收盘(与 `setup_watch` 的 HORIZON_D 一致);中途 `high ≥ 认错线` 即被打掉。")
    A("- **R** = (进场 − 出场) / (认错线 − 进场);被打掉 ⇒ R = −1。")
    A("- **条件样本**:进场前 7 日累计跌幅 = close[D] / close[D−7] − 1 ≤ −20%。")
    A("- **两组**:条件组 = 满足上面的空票;全部组 = 所有 v1 空票(同一规格、同一进场/认错/到期机械)。")
    A("- **零信号对照**:同年份随机日期(可进场日:有 200 日历史 + 资金费有值 + 次日可进场 + 还有 28 天未来),")
    A("  按同一套机械做空,500 次,取条件组 R 均值在零分布中的分位。")
    A("")
    A("---")
    A("")
    A("## 1. 检验")
    A("")
    A("### 1.1 数据")
    A("")
    d = res["data"]
    A(f"- `ohlcv_daily`(binance_hist):抓到 {d['ohlcv_rows']} 行(服务端 count = {d['ohlcv_total']});"
      f"BTC {d['btc_range']}、ETH {d['eth_range']}。")
    A(f"- `funding_history`(binance_perp):抓到 {d['funding_rows']} 行(count = {d['funding_total']})。")
    A(f"- `state_daily` 的 `stable_supply_30d`:{d['stable_days']} 天(用于「完整 T-370 触发」的敏感性)。")
    A("")
    A("### 1.2 触发口径的三个读法")
    A("")
    A("派活写「收盘破 20 日收盘低点」;RULEBOOK 与 `house_rules.t370_trigger` 写的是「收盘 < 此前 20 根日线的最低价」。")
    A("两个都算,再加一个完整 T-370 v1(含面板抽)的敏感性:")
    A("")
    for var in ("close", "low", "full"):
        A(f"- **{VARIANT_LABEL[var]}**")
    A("")
    for vi, var in enumerate(("close", "low", "full"), start=3):
        v = res["variants"][var]
        A(f"### 1.{vi} {VARIANT_LABEL[var]}")
        A("")
        A(f"**票数**:全部 v1 空票 {v['all']['n_tickets']} 张(可结算 {v['all']['n_usable']} 张),"
          f"其中条件组(进场前 7 日跌幅 ≥ 20%){v['cond']['n_tickets']} 张(可结算 {v['cond']['n_usable']} 张)。")
        A("")
        A("| 组 | 票数(可结算) | R 中位 | R 均值 | 胜率 | 28 天内被打掉 | 进场 3 天内被打掉 | 认错线退到 8% 帽 |")
        A("|---|---|---|---|---|---|---|---|")
        for gname, g in (("条件组(瀑布后)", v["cond"]), ("全部组", v["all"])):
            A(f"| {gname} | {g['n_usable']} | {fmt(g['r_median'])} | {fmt(g['r_mean'])} | "
              f"{fmt(g['win_rate'])} | {fmt(g['stopped_28d_rate'])} | {fmt(g['stopped_3d_rate'])} | {g['n_fallback']} |")
        A("")
        A("**逐张(条件组)** —— 样本小,逐张列:")
        A("")
        if v["cond_list"]:
            A("| 币 | 信号日 | 进场日 | 进场价 | 认错线 | 7 日跌幅 | 出场日 | 出场价 | R | 被打掉 | 进场后天数 |")
            A("|---|---|---|---|---|---|---|---|---|---|---|")
            for t in v["cond_list"]:
                s = t["sim"]
                A(f"| {t['sym']} | {t['d']} | {t['entry_d']} | {fmt(t['entry_px'], 2)} | {fmt(s['stop'], 2)} | "
                  f"{fmt((t['drop7'] or 0) * 100, 1)}% | {s['exit_d']} | {fmt(s['exit'], 2)} | {fmt(s['r'])} | "
                  f"{'是' if s['stopped'] else '否'} | {s['days_to_stop'] if s['days_to_stop'] is not None else '—'} |")
        else:
            A("(条件组没有可结算的票)")
        A("")
        A("**分年**(票数 / R 均值 / 被打掉率):")
        A("")
        A("| 年 | 全部组票数 | 全部组 R 均值 | 全部组被打掉 | 条件组票数 | 条件组 R 均值 | 条件组被打掉 |")
        A("|---|---|---|---|---|---|---|")
        ys = sorted(set(v["years_all"]) | set(v["years_cond"]))
        for y in ys:
            a = v["years_all"].get(y, {})
            c = v["years_cond"].get(y, {})
            A(f"| {y} | {a.get('n_usable', 0)} | {fmt(a.get('r_mean'))} | {fmt(a.get('stopped_28d_rate'))} | "
              f"{c.get('n_usable', 0)} | {fmt(c.get('r_mean'))} | {fmt(c.get('stopped_28d_rate'))} |")
        A("")
        A("**零信号对照**(同年份随机日期 × 500 次,同一套机械):")
        A("")
        for name, nl in (("随机日期(不限瀑布)", v["null_all"]),
                         ("随机日期 + 瀑布条件(次级对照)", v["null_wf"])):
            if not nl:
                A(f"- {name}:零分布取不到(样本为空)。")
                continue
            act = v["cond"]["r_mean"]
            p = percentile_of(act, nl)
            srt = sorted(nl)
            A(f"- {name}:n = {len(nl)},中位 {fmt(median(nl))},75 分位 {fmt(srt[int(0.75 * (len(nl) - 1))])},"
              f"95 分位 {fmt(srt[int(0.95 * (len(nl) - 1))])};"
              f"条件组 R 均值 {fmt(act)} ⇒ 分位 {fmt(p)}。")
        A("")
        A(f"**J1**:条件组 R 均值 {fmt(v['cond']['r_mean'])} "
          f"{'> 0' if (v['cond']['r_mean'] or 0) > 0 else '≤ 0'};"
          f"高于随机 75 分位?{'是' if (v['j1_percentile'] is not None and v['j1_percentile'] > 0.75) else '否'}"
          f"(分位 {fmt(v['j1_percentile'])})⇒ **{'通过' if v['j1_pass'] else '不通过'}**。")
        ratio = v["j2_ratio"]
        A("")
        A(f"**J2**:条件组 3 天内被打掉 {fmt(v['cond']['stopped_3d_rate'])},全部组 {fmt(v['all']['stopped_3d_rate'])}"
          f" ⇒ 倍数 {fmt(ratio, 2)}(阈值 1.5)⇒ **{'触发建议' if v['j2_pass'] else '不触发建议'}**。")
        A("")
        A(f"**J3**:条件组 R 均值 {fmt(v['cond']['r_mean'])} vs 全部组 {fmt(v['all']['r_mean'])}"
          f" ⇒ **{'条件有加值' if v['j3_pass'] else '条件没有加值'}**。")
        A("")
    A("### 1.6 不做空:同一条件下的持有收益(描述性)")
    A("")
    A("同一批条件信号日,进场(次日开盘)之后 h 个日历日的收益分布(重叠样本 ⇒ 有效样本数远小于票数)。")
    A("")
    A("| 币 | 窗口 | n | 中位 | 均值 | 最小 | 最大 | 为正比例 |")
    A("|---|---|---|---|---|---|---|---|")
    for s, per in res["fwd"].items():
        for h, hz in per.items():
            A(f"| {s} | {h} | {hz['n']} | {fmt((hz['median'] or 0) * 100, 1)}% | {fmt((hz['mean'] or 0) * 100, 1)}% | "
              f"{fmt((hz['min'] or 0) * 100, 1)}% | {fmt((hz['max'] or 0) * 100, 1)}% | {fmt(hz['pct_positive'])} |")
    A("")
    A("---")
    A("")
    A("## 2. 挖掘(假设之外看到的;每条都要另立预注册 + 在新数据上过零信号对照)")
    A("")
    for line in res["mining"]:
        A(f"- {line}")
    A("")
    A("---")
    A("")
    A("## 3. 读法与边界")
    A("")
    A("- 样本小:条件组票数见上表;逐张列出就是为了让「n 小」这件事挡在结论前面。")
    A("- 零分布对照的是**同年份随机日期 + 同一套机械**;它检验的是「这个时点比随机时点好」,")
    A("  不是「做空这个方向本身好不好」(后者看 §1.6 的持有收益分布)。")
    A("- 认错线 / 到期 / 不止盈 / 不移保本 全部照 T-370 v1;本卡不改规则,只报数。")
    A("- 资金费条件用 `house_rules.funding_7d`:先按 UTC 日求均值,再对 [D−6, D] 有数的日子求均值,")
    A("  **D 当天没有资金费 ⇒ 该日不触发**(唯一实现)。")
    A("- 本卡不碰任何前向账本、不碰生产、不碰规则;结论交 Seth 与 Jazz 决定要不要改认错线口径。")
    A("")
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--out-json", default="docs/research/T-476_short_after_waterfall.json")
    ap.add_argument("--out-md", default="docs/research/T-476_short_after_waterfall.md")
    args = ap.parse_args()

    data = load()
    if args.probe:
        for s in SYMS:
            bs = data["bars"][s]
            print(f"{s}: {len(bs)} bars {bs[0]['d']}→{bs[-1]['d']}  last close {bs[-1]['close']}")
            print(f"   funding rows {len(data['funding'][s])}"
                  + (f"  first {data['funding'][s][0]['funding_time']}" if data["funding"][s] else ""))
        print("ohlcv rows", data["ohlcv_rows"], "count", data["ohlcv_total"])
        print("funding rows", data["funding_rows"], "count", data["funding_total"])
        print("stable_supply_30d days", len(data.get("stable_supply_30d") or {}),
              "err", data.get("state_err"))
        return 0

    panels = {s: build_panel(data["bars"][s], data["funding"][s]) for s in SYMS}
    stable = data.get("stable_supply_30d") or {}
    eligible = {s: eligible_dates(panels[s]) for s in SYMS}

    res: dict = {
        "data": {
            "ohlcv_rows": data["ohlcv_rows"], "ohlcv_total": data["ohlcv_total"],
            "funding_rows": data["funding_rows"], "funding_total": data["funding_total"],
            "btc_range": f"{data['bars']['BTC'][0]['d']} → {data['bars']['BTC'][-1]['d']}"
                         f"({len(data['bars']['BTC'])} 根)",
            "eth_range": f"{data['bars']['ETH'][0]['d']} → {data['bars']['ETH'][-1]['d']}"
                         f"({len(data['bars']['ETH'])} 根)",
            "stable_days": len(stable),
        },
        "variants": {},
    }

    tickets_cache: dict[str, list[dict]] = {}
    for var in ("close", "low", "full"):
        need_stable = var == "full"
        allt: list[dict] = []
        for s in SYMS:
            tk = make_tickets(panels[s], var, stable, need_stable)
            tk = attach(panels[s], tk)
            for t in tk:
                t["sym"] = s
            allt += tk
        tickets_cache[var] = allt
        cond = [t for t in allt if (t.get("drop7") or 0) <= DROP7]
        sa, sc = stats(allt), stats(cond)
        mech = "close" if var == "full" else var
        null_all = null_random(panels, mech, cond, eligible)
        null_wf = null_random(panels, mech, cond, eligible, seed=SEED + 1, waterfall_only=True)
        p = percentile_of(sc["r_mean"], null_all) if (sc["r_mean"] is not None and null_all) else None
        j1 = bool(sc["r_mean"] is not None and sc["r_mean"] > 0 and p is not None and p > 0.75)
        ratio = (sc["stopped_3d_rate"] / sa["stopped_3d_rate"]
                 if sc["stopped_3d_rate"] and sa["stopped_3d_rate"] else None)
        j2 = bool(ratio is not None and ratio > 1.5)
        j3 = bool(sc["r_mean"] is not None and sa["r_mean"] is not None and sc["r_mean"] > sa["r_mean"])
        res["variants"][var] = {
            "all": {k: v for k, v in sa.items() if k != "rs"},
            "cond": {k: v for k, v in sc.items() if k != "rs"},
            "cond_list": [{**{k: t[k] for k in ("sym", "d", "entry_d", "entry_px", "drop7")},
                           "sim": t["sim"]} for t in cond if t["sim"]],
            "years_all": by_year(allt),
            "years_cond": by_year(cond),
            "null_all": null_all,
            "null_wf": null_wf,
            "j1_percentile": p,
            "j1_pass": j1,
            "j2_ratio": ratio,
            "j2_pass": j2,
            "j3_pass": j3,
            "n_fallback_all": sum(1 for t in allt if t["sim"] and t["sim"]["fallback"]),
        }

    cond_all = [t for t in tickets_cache[PRIMARY] if (t.get("drop7") or 0) <= DROP7]
    res["fwd"] = fwd_returns(panels, cond_all)

    mining: list[str] = []
    v = res["variants"][PRIMARY]
    cond_years = v["years_cond"]
    if cond_years:
        mining.append(f"条件组出现在 {len(cond_years)} 个年份({'、'.join(sorted(cond_years))})"
                      " —— 年份集中度本身就是样本量的读数。")
    fb = v["n_fallback_all"]
    if fb:
        mining.append(f"全部组里有 {fb} 张票在次日开盘时价格已越过 1.01 那条认错线(退到 8% 帽)—— "
                      "这类进场在原规则里根本没有认错线,是规则的一个未定义角落。")
    for s in SYMS:
        h28 = res["fwd"].get(s, {}).get("h28")
        if h28 and h28["n"]:
            mining.append(f"同一批条件信号日,{s} 持有 28 天的收益中位 "
                          f"{fmt((h28['median'] or 0) * 100, 1)}%(为正比例 {fmt(h28['pct_positive'])})"
                          " —— 与「做空」的读数放在一起才看得出这个条件是在给「继续跌」还是「反弹」的信息。")
    res["mining"] = mining

    Path(args.out_json).write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str),
                                    encoding="utf-8")
    Path(args.out_md).write_text(build_report(res), encoding="utf-8")
    print(json.dumps({k: {"cond": res["variants"][k]["cond"], "all": res["variants"][k]["all"],
                          "j1": res["variants"][k]["j1_pass"],
                          "j1_p": res["variants"][k]["j1_percentile"],
                          "j2": res["variants"][k]["j2_pass"],
                          "j2_ratio": res["variants"][k]["j2_ratio"],
                          "j3": res["variants"][k]["j3_pass"],
                          "null_all_p75": (sorted(res["variants"][k]["null_all"])[
                              int(0.75 * (len(res["variants"][k]["null_all"]) - 1))]
                              if res["variants"][k]["null_all"] else None)}
                      for k in res["variants"]}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
