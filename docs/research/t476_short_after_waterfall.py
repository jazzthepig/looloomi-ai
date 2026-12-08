#!/usr/bin/env python3
"""T-476「瀑布之后做空,期望是正的吗?」—— 检验 / 挖掘(Seth 2026-12-06 派活)。

2026-12-08 按 §Seth-1206b ①–④ 与 §Seth-1207a ④ 的裁定改口径(改在**看数之前**,不算改预注册)。

只读:Supabase publishable key(ohlcv_daily / funding_history / state_daily),不写库、不改生产。
规则的数字部分全部 import 自 `src/data/evaluation/house_rules.py`(T-370 v1 的唯一实现);
零分布 / 分位用 `src/data/evaluation/apparatus.py` —— 本脚本不另写一份。

用法:
    python3 docs/research/t476_short_after_waterfall.py --probe     # 只看数据形状
    python3 docs/research/t476_short_after_waterfall.py             # 全量,写 JSON + 报告
"""
from __future__ import annotations

import argparse
import bisect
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
    null_distribution,
    percentile_of,
    random_dates_like,
)
from src.data.evaluation.house_rules import T370, funding_7d, t370_trigger  # noqa: E402

SYMS = ("BTC", "ETH")
FROM = "2017-08-01"
PANEL_FROM = "2019-01-01"
N_NULL = 500
SEED = 47620261206
DROP7 = -0.20           # 条件样本:进场前 7 日累计跌幅 ≥ 20%
PANEL_MAX_AGE_D = 3     # 面板状态「3 天内最新」读(RULEBOOK 状态行 / regime_call.panel_asof)

LOOKBACK = T370["lookback"]
STOP_ABOVE = T370["stop_above"]
STOP_CAP = T370["stop_cap"]
HORIZON_D = T370["horizon_d"]

VARIANT_LABEL = {
    "main": "主检验:`house_rules.t370_trigger` 原样调用(状态读 `state_daily` 面板,3 天内最新)",
    "close_low": "对照:派活口径(收盘破此前 20 根日线的**收盘**低),状态与资金费条件同主检验",
    "ma200_self": "敏感性:主检验的触发,但 `t` 换成自算 MA200 距离(面板读数不作数)",
}

# §Seth-1208l ③:三个变体里都有一行叫「全部组」—— 表格与判语里必须带口径,否则同名不同义
VARIANT_SHORT = {
    "main": "全部组(主检验口径)",
    "close_low": "全部组(派活口径:收盘破 20 日**收盘**低)",
    "ma200_self": "全部组(敏感性口径:自算 MA200)",
}
VARIANT_CALIB = {
    "main": "主检验口径(`house_rules.t370_trigger` 原样调用)",
    "close_low": "派活口径(收盘破此前 20 根**收盘**低)",
    "ma200_self": "敏感性口径(自算 MA200 距离代替面板 `dist_200`)",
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

    # 面板状态:dist_200 + stable_supply_30d(entity=panel)。缺行/空值 = 缺数(不退回自算)
    srows, stotal = fetch_all(
        url, key, "state_daily",
        {"entity": "eq.panel", "feature": "in.(dist_200,stable_supply_30d)", "d": f"gte.{PANEL_FROM}"},
        "d.asc,feature.asc",
    )
    panel: dict[str, dict] = {}
    for r in srows:
        d = str(r.get("d"))[:10]
        v = r.get("value")
        if v is None:
            continue
        try:
            panel.setdefault(d, {})[str(r.get("feature"))] = float(v)
        except (TypeError, ValueError):
            continue
    out["panel"] = panel
    out["state_rows"] = len(srows)
    out["state_total"] = stotal
    return out


# ── 面板状态读(与 src/data/execution/regime_call.py 的 panel_asof 同一读法)──────
def panel_read(panel: dict, day: str) -> dict:
    """面板「3 天内最新」:day 当天或之前 3 天内最近一个**非空**读数,两个键各自取。
    (同 regime_call.py:295 panel_asof;RULEBOOK 状态行)"""
    d0 = date.fromisoformat(day)
    out: dict[str, float] = {}
    for k in ("dist_200", "stable_supply_30d"):
        for i in range(PANEL_MAX_AGE_D + 1):
            v = (panel.get((d0 - timedelta(days=i)).isoformat()) or {}).get(k)
            if v is not None:
                out[k] = v
                break
    return out


# ── 规则(数字全部来自 house_rules)─────────────────────────────────────────────
def ma200_dist(closes: list[float], i: int) -> float | None:
    """dist_200 = 收盘 / 近 200 日均价 − 1(窗口内 ≥ 180 个点)。

    **自算口径,与 `state_daily` 面板的 dist_200 不是同一口径**;只作敏感性
    (§Seth-1206b ①:主检验读面板,面板缺行就是缺数,不许退回自算)。"""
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
        "d200_self": [ma200_dist(closes, i) for i in range(n)],
        "f7": [funding_7d(funding_rows, b["d"]) for b in bars],
        "last_d": dates[-1] if dates else None,
    }


def simulate(arr: dict, sig_i: int, stop: float) -> dict | None:
    """进场 = 信号日次日开盘;`stop` 由调用方给(主检验 = `t370_trigger` 的返回值)。

    开盘 ≥ stop ⇒「开盘即失效、未成交」单列计数、不进 R(§Seth-1206b ②)。
    中途 high ≥ stop ⇒ 被打掉,R = −1(预注册口径);跳空越过的那几张单列计数。
    否则到期(信号日 + 28 天)收盘出场。不止盈、不移保本。

    **未到期票(§Seth-1208c ①)**:到期日那根日线不在数据里(信号日 + 28 天 > 最后一根日线)
    且还没被打掉 ⇒ 记 `open`:**单列计数,`r = None`,不进 R / 胜率 / 分母**。
    没到期的票不许当已结算 —— 已被打掉的照旧算 −1(那笔已经平了,到期与否无关)。"""
    bars, dates = arr["bars"], arr["dates"]
    i = sig_i + 1
    if i >= len(bars):
        return None
    entry = bars[i]["open"]
    if entry >= stop:
        return {"void": True, "entry": entry, "stop": stop}
    risk = stop - entry
    end_d = dates[sig_i] + timedelta(days=HORIZON_D)
    last = i
    for j in range(i, len(bars)):
        if dates[j] > end_d:
            break
        last = j
        if bars[j]["high"] >= stop:
            gap = bool(j > i and bars[j]["open"] >= stop)
            return {"void": False, "open": False, "entry": entry, "stop": stop, "exit": stop,
                    "r": -1.0, "exit_d": bars[j]["d"], "stopped": True,
                    "days_to_stop": (dates[j] - dates[i]).days, "gap": gap}
    if dates[-1] < end_d:
        # 到期日那根日线不在数据里 ⇒ 票还没到期(§Seth-1208c ①)
        px = bars[last]["close"]
        return {"void": False, "open": True, "entry": entry, "stop": stop, "exit": None,
                "r": None, "exit_d": None, "stopped": False, "days_to_stop": None, "gap": False,
                "last_seen_d": bars[last]["d"], "last_px": px,
                "float_r": (entry - px) / risk}
    exit_px = bars[last]["close"]
    return {"void": False, "open": False, "entry": entry, "stop": stop, "exit": exit_px,
            "r": (entry - exit_px) / risk, "exit_d": bars[last]["d"], "stopped": False,
            "days_to_stop": None, "gap": False, "gap_exit": dates[last] != end_d,
            "last_seen_d": bars[last]["d"], "last_px": exit_px}


def make_tickets(arr: dict, variant: str, panel: dict) -> list[dict]:
    """按 variant 的触发扫出空票。

    main / ma200_self = `house_rules.t370_trigger` 原样调用(t, l, f7 由调用方喂);
    close_low = 派活口径:收盘 < 此前 20 根日线的**收盘**低,状态与资金费条件同 main。"""
    out: list[dict] = []
    bars = arr["bars"]
    for i, b in enumerate(bars):
        if i < LOOKBACK:
            continue
        st = panel_read(panel, b["d"])
        t = st.get("dist_200")
        l = st.get("stable_supply_30d")
        f7 = arr["f7"][i]
        if variant == "ma200_self":
            t = arr["d200_self"][i]
        if t is None or l is None or f7 is None:
            continue
        if variant in ("main", "ma200_self"):
            hit = t370_trigger(bars, b["d"], t, l, f7)
            if not hit:
                continue
            lo20, stop = hit["lo20"], hit["stop"]
        else:
            lo20 = arr["lo20c"][i]
            if lo20 is None or not (b["close"] < lo20):
                continue
            if not (t < 0 and l < 0 and f7 > 0):
                continue
            stop = min(lo20 * STOP_ABOVE, b["close"] * STOP_CAP)
        out.append({"i": i, "d": b["d"], "close": b["close"], "lo20": lo20, "stop": stop,
                    "t": t, "l": l, "f7": f7})
    return out


def attach(arr: dict, tickets: list[dict]) -> list[dict]:
    """给每张票补上:进场日 / 认错线 / 28 天结果 / 进场前 7 日累计跌幅 / 生产的 8% 帽口径。"""
    out = []
    for tk in tickets:
        i = tk["i"]
        rec = dict(tk)
        sim = simulate(arr, i, tk["stop"])
        rec["sim"] = sim
        rec["void"] = bool(sim and sim.get("void"))
        rec["open"] = bool(sim and sim.get("open"))
        rec["drop7"] = (arr["closes"][i] / arr["closes"][i - 7] - 1.0) if i >= 7 else None
        if i + 1 < len(arr["bars"]):
            rec["entry_d"] = arr["bars"][i + 1]["d"]
            rec["entry_px"] = arr["bars"][i + 1]["open"]
        else:
            rec["entry_d"] = None
            rec["entry_px"] = None
        # 敏感性:8% 帽锚在**进场开盘**(生产 regime_call 入场时重算,regime_call.py:342)
        alt = None
        if rec["entry_px"] is not None:
            stop2 = min(tk["lo20"] * STOP_ABOVE, rec["entry_px"] * STOP_CAP)
            alt = simulate(arr, i, stop2)
        rec["sim_prod"] = alt
        out.append(rec)
    return out


def stats(tickets: list[dict], key: str = "sim") -> dict:
    """一组票的读数:票数 / 开盘即失效 / 未到期 / R 中位与均值 / 胜率 / 28 天内被打掉 / 进场 3 天内被打掉。

    §Seth-1208c ①:**没到期的票不进 R / 胜率 / 任何分母** —— 那笔还没平,`r` 是 None,
    单列 `n_open`;「可结算」= `n_usable`(已平且已到期)。已被认错线打掉的票照旧 R = −1
    —— 那笔已经平了,到期与否无关。"""
    usable = [t for t in tickets
              if t.get(key) and not t[key].get("void") and not t[key].get("open")]
    rs = [t[key]["r"] for t in usable]
    stopped = [t for t in usable if t[key]["stopped"]]
    stopped3 = [t for t in usable if t[key]["stopped"] and (t[key]["days_to_stop"] or 0) <= 3]
    n = len(rs)
    return {
        "n_tickets": len(tickets),
        "n_usable": n,
        "n_void": sum(1 for t in tickets if t.get(key) and t[key].get("void")),
        "n_open": sum(1 for t in tickets if t.get(key) and t[key].get("open")),
        "n_nofuture": sum(1 for t in tickets if not t.get(key)),
        "r_mean": (sum(rs) / n) if n else None,
        "r_median": median(rs) if n else None,
        "win_rate": (sum(1 for r in rs if r > 0) / n) if n else None,
        "stopped_28d_rate": (len(stopped) / n) if n else None,
        "stopped_3d_rate": (len(stopped3) / n) if n else None,
        "n_stopped_28d": len(stopped),
        "n_stopped_3d": len(stopped3),
        "n_gap_stop": sum(1 for t in usable if t[key].get("gap")),
        "rs": rs,
    }


def by_year(tickets: list[dict], key: str = "sim") -> dict:
    out: dict = {}
    for t in tickets:
        out.setdefault(t["d"][:4], []).append(t)
    res = {}
    for y, ts in sorted(out.items()):
        s = stats(ts, key)
        res[y] = {**{k: v for k, v in s.items() if k != "rs"},
                  "n_drop": sum(1 for x in ts if (x.get("drop7") or 0) <= DROP7)}
    return res


def fwd_returns(arrs: dict, tickets: list[dict], horizons=(7, 14, 28)) -> dict:
    """条件样本上「不做空」的结果:进场(次日开盘)之后 h 个日历日的收益分布。"""
    bys: dict[str, dict] = {}
    for s in SYMS:
        bs = arrs[s]["bars"]
        idx = arrs[s]["idx"]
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


def independent_segments(dates: list[str]) -> int:
    """28 天窗不重叠的独立段数(贪心:一段起于最早未被覆盖的信号日,覆盖其后 28 天)。"""
    ds = sorted(date.fromisoformat(d) for d in dates)
    segs = 0
    last_end = None
    for d in ds:
        if last_end is None or d > last_end:
            segs += 1
            last_end = d + timedelta(days=HORIZON_D)
    return segs


# ── 零信号对照(apparatus)──────────────────────────────────────────────────────
def clusters_of(tickets: list[dict]) -> dict[str, list[str]]:
    """把票按信号日成簇(同日 BTC+ETH 一簇)—— §Seth-1206b ③:抽一个日期两币都进。"""
    out: dict[str, list[str]] = {}
    for t in tickets:
        out.setdefault(t["d"], []).append(t["sym"])
    return {d: sorted(set(v)) for d, v in sorted(out.items())}


def pool_of(clusters: dict, per_sym: dict) -> dict[str, list[str]]:
    """每个簇的可抽日期 = 该簇所有币的合格日期的交集(交集为空 ⇒ 该簇不可抽)。"""
    out: dict[str, list[str]] = {}
    for d, syms in clusters.items():
        sets = [set(per_sym.get(s) or []) for s in syms]
        inter = set.intersection(*sets) if sets else set()
        out[d] = sorted(inter)
    return out


def null_run(clusters: dict, pool: dict, trade_fn, n_draws: int = N_NULL, seed: int = SEED,
             keep_fn=None) -> dict:
    """零分布:把锚(条件组的票,按日期成簇)的信号日换成**同年份**随机日期,同一套机械做空,
    取该组的 R 均值。抽日期用 `apparatus.random_dates_like`,收零分布用 `apparatus.null_distribution`。"""
    ev = [(cid, cid) for cid in clusters]

    def one(rng):
        picked = random_dates_like(ev, pool, rng, stratum=lambda x: x[:4])
        rs = []
        for (cid, _), (_, nd) in zip(ev, picked):
            if nd is None:
                continue
            if keep_fn is not None and not keep_fn(cid, nd):
                continue
            for sym in clusters[cid]:
                r = trade_fn(sym, nd)
                if r is None:
                    continue
                rs.append(r)
        if not rs:
            return float("nan")
        return sum(rs) / len(rs)

    try:
        arr = null_distribution(one, n_draws, seed)
    except Exception as e:  # NoOpNull 等:零分布没有方差 ⇒ 如实记下来
        return {"values": [], "n_draws": n_draws, "n_finite": 0, "error": repr(e)}
    vals = [float(x) for x in arr if x is not None and math.isfinite(float(x))]
    return {"values": vals, "n_draws": int(len(arr)), "n_finite": len(vals), "error": None}


def trade_fired(fired: dict, sym: str, d: str) -> float | None:
    """读法 B:在**触发过的**日期上做同一规格空票(认错线 = t370_trigger 的返回值)。

    §Seth-1208c ①:那张票**还没到期** ⇒ 没有可结算的 R ⇒ 跳过(与条件组口径一致:
    没到期的票不进 R / 胜率 / 分母)。"""
    t = (fired.get(sym) or {}).get(d)
    if not t or not t.get("sim") or t["sim"].get("void") or t["sim"].get("open"):
        return None
    return t["sim"]["r"]


def trade_state_gate(arrs: dict, sym: str, d: str) -> float | None:
    """读法 D:在**状态门内**的随机日期做空 —— 随机日期没有「被破的那一档」,
    认错线 = 进场开盘 × 8% 帽(预注册里的同一锚点)。"""
    arr = arrs[sym]
    i = arr["idx"].get(d)
    if i is None or i + 1 >= len(arr["bars"]):
        return None
    entry = arr["bars"][i + 1]["open"]
    sim = simulate(arr, i, entry * STOP_CAP)
    if sim is None or sim.get("void"):
        return None
    return sim["r"]


def state_gate_dates(arr: dict, panel: dict) -> list[str]:
    """过状态门(面板线下 · 稳定币抽 · f7>0)且可进场、还有 28 天未来的日期。"""
    out = []
    bars, dates = arr["bars"], arr["dates"]
    last = arr["last_d"]
    for i, b in enumerate(bars):
        if i < LOOKBACK or i + 1 >= len(bars):
            continue
        if arr["f7"][i] is None or not (arr["f7"][i] > 0):
            continue
        st = panel_read(panel, b["d"])
        t, l = st.get("dist_200"), st.get("stable_supply_30d")
        if t is None or l is None or not (t < 0 and l < 0):
            continue
        if dates[i] + timedelta(days=HORIZON_D) > last:
            continue
        out.append(b["d"])
    return out


def now_tickets(arrs: dict, panel: dict, day: str) -> dict:
    """「当下这一单」:某一天按生产读法(T-370 v1 触发 + 面板 3 天内最新)判一次。"""
    out: dict = {}
    for s in SYMS:
        arr = arrs[s]
        i = arr["idx"].get(day)
        if i is None:
            continue
        st = panel_read(panel, day)
        f7 = arr["f7"][i]
        hit = t370_trigger(arr["bars"], day, st.get("dist_200"), st.get("stable_supply_30d"), f7)
        rec = {
            "close": arr["closes"][i], "lo20_low": arr["lo20l"][i], "lo20_close": arr["lo20c"][i],
            "f7": f7, "f7_ann_pct": (f7 * 3 * 365 * 100) if f7 is not None else None,
            "state": st, "hit": bool(hit),
        }
        if hit:
            entry = arr["bars"][i + 1]["open"] if i + 1 < len(arr["bars"]) else None
            rec.update({"stop": hit["stop"], "entry": entry,
                        "void_at_open": (entry is not None and entry >= hit["stop"])})
        out[s] = rec
    return out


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
    d = res["data"]
    A("# T-476「瀑布之后做空,期望是正的吗?」—— 检验 / 挖掘")
    A("")
    A("> Seth 2026-12-06 派活(只读研究;不改生产、不改规则)。数据:`ohlcv_daily`(source=binance_hist)")
    A("> BTC / ETH 自 2017-08 起的日线 + `funding_history`(venue=binance_perp) + `state_daily`(entity=panel)。")
    A("> 规则的数字部分 import 自 `src/data/evaluation/house_rules.py`(T-370 v1 的唯一实现);")
    A("> 零分布 / 分位用 `src/data/evaluation/apparatus.py`;本脚本不另写一份。")
    A("> **本版口径改在 2026-12-08,看数之前**,按 §Seth-1206b ①–④ 与 §Seth-1207a ④ 的裁定(见 §0.1)。")
    A("> **2026-12-08 第二版(本版)**:按 §Seth-1208c ① 把**没到期的票**剔出 R(单列 `n_open`),"
      "按 §Seth-1208l ①②③ 加 J3 敏感性行 + 三个「全部组」各标口径;**上一版的数作废**。")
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
    A("### 0.1 看数前按裁定改的口径(§Seth-1206b ①–④、§Seth-1207a ④)")
    A("")
    A("1. **状态读面板**(§Seth-1206b ① / §Seth-1207a ④):主检验的 `t` = `state_daily` 面板 `dist_200`(entity=panel)、")
    A("   `l` = 面板 `stable_supply_30d`,按生产读法「3 天内最新」(`regime_call.panel_asof`,RULEBOOK 状态行)读,")
    A("   原样喂 `house_rules.t370_trigger`;**面板缺行 = 缺数**(触发返回 None),不退回自算。")
    A("   自算 MA200 降为敏感性(§1.5)。")
    A("2. **认错线**(§Seth-1206b ②):`stop` = `t370_trigger` 的返回值(帽锚信号日收盘);删掉脚本自写的")
    A("   `min(...)` 与 fallback。进场 = 次日开盘;**开盘 ≥ stop ⇒「开盘即失效、未成交」单列计数、不进 R**。")
    A("   「8% 帽锚在次日开盘」保留为一条敏感性(§1.6),标明锚点。")
    A("3. **零分布**(§Seth-1206b ③):随机日期须过**同一状态门**(面板线下 · 稳定币抽 · f7>0),同年份;")
    A("   真票里同日 BTC+ETH 成对的**按日期整簇抽**(抽一个日期两币都进);报告写有效独立段数(§1.9)。")
    A("   J1 判据不变,75 分位取自这个零分布。")
    A("4. **派活数字更正**(§Seth-1206b ④):BTC 12-02→12-05 收盘 **−26.90%**(58,934.8 → 43,078.7);")
    A("   −27.8% 是从 12-01 收 59,696.3 起算的四天。资金费以 `funding_7d` 现算值为准(§1.8)。")
    A("5. **12-05 生产口径无票**(§Seth-1206b ⑤):属实;「当下这一单」写生产实际开的那张(12-04 票),")
    A("   派活口径那张只作对照。情景文件不回填。")
    A("6. **`ma200_dist` docstring**(§Seth-1207a ④):删掉「与 state_daily 同口径」—— 不是同一口径。")
    A("7. **未到期的票不进 R**(§Seth-1208c ①;**这一条是在看到旧数之后裁定的**,与 ①–④ 不同,故标明):")
    A("   到期日那根日线还不在数据里(signal + 28 天 > 最后一根日线)且还没被打掉 ⇒ 那笔**还没平**,")
    A("   单列 `n_open`,`r = None`,**不进 R / 胜率 / 任何分母**;全部组与条件组同样处理(§Seth-1208l ①)。")
    A("   已被认错线打掉的票照旧 R = −1(那笔已经平了,到期与否无关)。")
    A("   **判据 J1 / J2 / J3 的阈值与方向一个字没动** —— 这一条改的是计数口径,不是判据。")
    A("8. **J3 的敏感性**(§Seth-1208l ②):判据按预注册不改(条件组 vs 全部组),**另报**一行")
    A("   「条件组 vs 非条件组(全部组 − 条件组)」,并写明**条件组 ⊂ 全部组**。")
    A("9. **三个同名「全部组」各标口径**(§Seth-1208l ③):主检验 / 派活口径 / 自算 MA200 敏感性,")
    A("   三行的「全部组」不是同一个东西,§1.10 有对照表。")
    A("")
    A("预注册的其余口径(除上面几条裁定外,不在事后改):")
    A("")
    A("- **进场**:信号日 D 的**次日开盘**。")
    A("- **认错线**:主检验 = `t370_trigger` 的返回值;「开盘即失效」的票不进 R。")
    A("- **到期**:信号日 + 28 天收盘(与 `setup_watch` 的 HORIZON_D 一致);中途 `high ≥ 认错线` 即被打掉。")
    A("- **R** = (进场 − 出场) / (认错线 − 进场);被打掉 ⇒ R = −1(预注册口径)。")
    A("- **条件样本**:进场前 7 日累计跌幅 = close[D] / close[D−7] − 1 ≤ −20%。")
    A("- **两组**:条件组 = 满足上面的空票;全部组 = 所有 v1 空票(同一规格、同一进场/认错/到期机械)。")
    A("- **数据**:`ohlcv_daily`(source=binance_hist)BTC / ETH 自 2017-08-01 起的日线;")
    A("  `funding_history`(venue=binance_perp);`state_daily`(entity=panel,feature=dist_200 / stable_supply_30d)。")
    A("")
    A("---")
    A("")
    A("## 1. 检验")
    A("")
    A("### 1.1 数据")
    A("")
    A(f"- `ohlcv_daily`(binance_hist):抓到 {d['ohlcv_rows']} 行(服务端 count = {d['ohlcv_total']});"
      f"BTC {d['btc_range']}、ETH {d['eth_range']}。")
    A(f"- `funding_history`(binance_perp):抓到 {d['funding_rows']} 行(count = {d['funding_total']})。")
    A(f"- `state_daily`(entity=panel):抓到 {d['state_rows']} 行(count = {d['state_total']}),"
      f"其中面板行 {d['panel_days']} 天(两个 feature 都非空的有 {d['panel_both']} 天)。")
    A(f"- BTC 收盘:12-01 {fmt(d['btc_1201'], 1)} → 12-02 {fmt(d['btc_1202'], 1)} → 12-05 {fmt(d['btc_1205'], 1)};"
      f"12-02→12-05 三天 **{fmt(d['btc_3d_pct'], 2)}%**(§Seth-1206b ④ 的更正口径);"
      f"12-01→12-05 四天 {fmt(d['btc_4d_pct'], 2)}%(派活卡里写的 −27.8% 是这个口径)。")
    A("")
    A("### 1.2 触发口径的三个读法")
    A("")
    for var in ("main", "close_low", "ma200_self"):
        A(f"- **{VARIANT_LABEL[var]}**")
    A("")
    for vi, var in enumerate(("main", "close_low", "ma200_self"), start=3):
        v = res["variants"][var]
        A(f"### 1.{vi} {VARIANT_LABEL[var]}")
        A("")
        A(f"**票数**:全部 v1 空票 {v['all']['n_tickets']} 张(可结算 {v['all']['n_usable']} 张,"
          f"**未到期 {v['all']['n_open']} 张**,开盘即失效 {v['all']['n_void']} 张,"
          f"无次日 {v['all']['n_nofuture']} 张),其中条件组(进场前 7 日跌幅 ≥ 20%){v['cond']['n_tickets']} 张"
          f"(可结算 {v['cond']['n_usable']} 张,**未到期 {v['cond']['n_open']} 张**,"
          f"开盘即失效 {v['cond']['n_void']} 张)。")
        A("")
        A("**没到期的票不进 R / 胜率 / 任何分母**(§Seth-1208c ①)—— 那笔还没平;单列在「未到期」栏。")
        A("")
        A("| 组 | 票数(可结算) | 未到期 | R 中位 | R 均值 | 胜率 | 28 天内被打掉 | 进场 3 天内被打掉 | 跳空打掉 |")
        A("|---|---|---|---|---|---|---|---|---|")
        for gname, g in (("条件组(瀑布后)", v["cond"]), (VARIANT_SHORT[var], v["all"]),
                         ("非条件组(全部组 − 条件组)**仅敏感性**", v["noncond"])):
            A(f"| {gname} | {g['n_usable']} | {g['n_open']} | {fmt(g['r_median'])} | {fmt(g['r_mean'])} | "
              f"{fmt(g['win_rate'])} | {fmt(g['stopped_28d_rate'])} | {fmt(g['stopped_3d_rate'])} | {g['n_gap_stop']} |")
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
        if v["cond_open"]:
            A("**未到期的票(单列,不算 R)** —— 到期日那根日线还不在数据里,那笔还没平:")
            A("")
            A("| 币 | 信号日 | 进场日 | 进场价 | 认错线 | 7 日跌幅 | 到期日 | 最后可见日 | 最后价 | 浮动 R(不入统计) |")
            A("|---|---|---|---|---|---|---|---|---|---|")
            for t in v["cond_open"]:
                s = t["sim"]
                A(f"| {t['sym']} | {t['d']} | {t['entry_d']} | {fmt(t['entry_px'], 2)} | {fmt(s['stop'], 2)} | "
                  f"{fmt((t['drop7'] or 0) * 100, 1)}% | {t['d']} +28 天 | {s.get('last_seen_d')} | "
                  f"{fmt(s.get('last_px'), 2)} | {fmt(s.get('float_r'))} |")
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
        A("**零信号对照**(同年份随机日期 × 500 次,同一套机械;apparatus):")
        A("")
        for name, nl in (("读法 B:触发过的票里换日期(同规格空票)", v["null_b"]),
                         ("读法 D:状态门内的随机日期(认错线 = 进场开盘 × 8%)", v["null_d"]),
                         ("读法 B + 只保留也满足瀑布条件的随机日期(次级对照)", v["null_b_wf"])):
            if not nl["values"]:
                A(f"- {name}:零分布取不到({nl.get('error') or '无有效抽样'})。")
                continue
            act = v["cond"]["r_mean"]
            p = percentile_of(act, nl["values"]) if act is not None else None
            srt = sorted(nl["values"])
            A(f"- {name}:有效抽样 {nl['n_finite']}/{nl['n_draws']},中位 {fmt(median(srt))},"
              f"75 分位 {fmt(srt[int(0.75 * (len(srt) - 1))])},95 分位 {fmt(srt[int(0.95 * (len(srt) - 1))])};"
              f"条件组 R 均值 {fmt(act)} ⇒ 分位 {fmt(p)}。")
        A("")
        A(f"**J1**:条件组 R 均值 {fmt(v['cond']['r_mean'])} "
          f"{'> 0' if (v['cond']['r_mean'] or 0) > 0 else '≤ 0'};"
          f"高于随机 75 分位?{'是' if (v['j1_b_percentile'] is not None and v['j1_b_percentile'] > 0.75) else '否'}"
          f"(读法 B 分位 {fmt(v['j1_b_percentile'])});读法 D 分位 {fmt(v['j1_d_percentile'])}"
          f" ⇒ **{'通过' if v['j1_pass'] else '不通过'}**"
          f"{'(两个读法一致)' if v['j1_agree'] else '(**两个零分布读法判语不一致 ⇒ J1 口径依赖,不能单口径下判语**)'}。")
        ratio = v["j2_ratio"]
        A("")
        A(f"**J2**:条件组 3 天内被打掉 {fmt(v['cond']['stopped_3d_rate'])},全部组 {fmt(v['all']['stopped_3d_rate'])}"
          f" ⇒ 倍数 {fmt(ratio, 2)}(阈值 1.5)⇒ **{'触发建议' if v['j2_pass'] else '不触发建议'}**。")
        A("")
        A(f"**J3**:条件组 R 均值 {fmt(v['cond']['r_mean'])} vs 全部组 {fmt(v['all']['r_mean'])}"
          f" ⇒ **{'条件有加值' if v['j3_pass'] else '条件没有加值'}**。")
        A("")
        A("**按币拆**(合池可能掩盖币种差异;档位 2 = BTC + ETH 合计 20%,均分到各币):")
        A("")
        A("| 组 | 币 | 票数(可结算) | R 均值 | R 中位 | 胜率 | 28 天内被打掉 |")
        A("|---|---|---|---|---|---|---|")
        for gname, gkey in (("条件组(瀑布后)", "by_sym_cond"), (VARIANT_SHORT[var], "by_sym_all")):
            for s in SYMS:
                b = v.get(gkey, {}).get(s, {})
                A(f"| {gname} | {s} | {b.get('n_usable', 0)} | {fmt(b.get('r_mean'))} | "
                  f"{fmt(b.get('r_median'))} | {fmt(b.get('win_rate'))} | "
                  f"{fmt(b.get('stopped_28d_rate'))} |")
        A("")
    pc = res["prod_cap"]
    A("### 1.6 认错线口径的敏感性(8% 帽锚在进场开盘 = 生产入场时重算)")
    A("")
    A("主检验按 §Seth-1206b ② 用 `t370_trigger` 的返回值(帽锚信号日收盘);生产 `regime_call` 在**进场时**")
    A("用 `min(20 日低 × 1.01, 进场开盘 × 1.08)` 重算认错线(regime_call.py:342)。两者在深跳空时不同:")
    A("深跳空 ⇒ 进场远低于被破档 ⇒ 生产的 8% 帽先生效、风险被压到 8%。本段是描述性,不改判据。")
    A("")
    A("| 组 | 票数(可结算) | R 中位 | R 均值 | 胜率 | 28 天内被打掉 |")
    A("|---|---|---|---|---|---|")
    for gname, g in (("条件组(瀑布后)", pc["cond"]),
                     ("全部组(主检验口径 + 8% 帽锚在进场开盘)", pc["all"])):
        A(f"| {gname} | {g['n_usable']} | {fmt(g['r_median'])} | {fmt(g['r_mean'])} | "
          f"{fmt(g['win_rate'])} | {fmt(g['stopped_28d_rate'])} |")
    A("")
    A("### 1.7 不做空:同一条件下的持有收益(描述性)")
    A("")
    A("同一批条件信号日,进场(次日开盘)之后 h 个日历日的收益分布(重叠样本 ⇒ 有效样本数远小于票数)。")
    A("**这一段用全部条件信号日(含未到期的)** —— 描述性读法;每行的 n 是该窗口里还有数据的票数,"
      "未到期且走不满 28 天的自动不出现。")
    A("")
    A("| 币 | 窗口 | n | 中位 | 均值 | 最小 | 最大 | 为正比例 |")
    A("|---|---|---|---|---|---|---|---|")
    for s, per in res["fwd"].items():
        for h, hz in per.items():
            A(f"| {s} | {h} | {hz['n']} | {fmt((hz['median'] or 0) * 100, 1)}% | {fmt((hz['mean'] or 0) * 100, 1)}% | "
              f"{fmt((hz['min'] or 0) * 100, 1)}% | {fmt((hz['max'] or 0) * 100, 1)}% | {fmt(hz['pct_positive'])} |")
    A("")
    A("### 1.8 当下这一单(生产实际开的那张 = 12-04 票)")
    A("")
    A("§Seth-1206b ⑤:生产实际开的那张是 **12-04 票**;派活卡里那张(12-05,−27.8% 口径)在生产口径下**没有票**。")
    A("下表按生产读法(面板 3 天内最新 + `t370_trigger`)逐日判一次:")
    A("")
    A("| 信号日 | 币 | 收盘 | 前 20 根最低价 | 前 20 根收盘低 | 面板 dist_200 | 面板 stable_supply_30d | "
      "7 日资金费(年化) | 触发 | 认错线 | 次日开盘 | 开盘即失效 |")
    A("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for day, per in res["now"].items():
        for s, r in per.items():
            A(f"| {day} | {s} | {fmt(r['close'], 2)} | {fmt(r['lo20_low'], 2)} | {fmt(r['lo20_close'], 2)} | "
              f"{fmt(r['state'].get('dist_200'))} | {fmt(r['state'].get('stable_supply_30d'))} | "
              f"{fmt(r['f7_ann_pct'], 2)}% | {'是' if r['hit'] else '否'} | "
              f"{fmt(r.get('stop'), 2) if r.get('stop') is not None else '—'} | "
              f"{fmt(r.get('entry'), 2) if r.get('entry') is not None else '—'} | "
              f"{('是' if r.get('void_at_open') else '否') if r['hit'] else '—'} |")
    A("")
    A("### 1.9 有效独立段数(28 天窗不重叠)")
    A("")
    seg = res["segments"]
    A("| 组 | 票数(可结算) | 未到期 | 独立段数 | 每段平均票数 |")
    A("|---|---|---|---|---|")
    for name, s in seg.items():
        A(f"| {name} | {s['n']} | {s.get('n_open', 0)} | {s['segments']} | {fmt(s['per_segment'], 2)} |")
    A("")
    A("段数按**可结算**的票算(未到期的票还没走完 28 天窗,不计段)。")
    A("")
    A("### 1.10 判语(总)")
    A("")
    vm = res["variants"]["main"]
    sc, sa, snc = vm["cond"], vm["all"], vm["noncond"]
    n_seg = seg["条件组(瀑布后)"]["segments"]
    p_b, p_d = vm["j1_b_percentile"], vm["j1_d_percentile"]
    A(f"**主检验(生产口径:`house_rules.t370_trigger` 原样调用)**:条件组(瀑布后)可结算 "
      f"**{sc['n_usable']} 张票 / {n_seg} 个不重叠段**(未到期 {sc['n_open']} 张单列、"
      f"开盘即失效 {sc['n_void']} 张),R 均值 {fmt(sc['r_mean'])},"
      f"中位 {fmt(sc['r_median'])},胜率 {fmt(sc['win_rate'] * 100, 1)}%;")
    A(f"{VARIANT_SHORT['main']} {sa['n_usable']} 张可结算(未到期 {sa['n_open']} 张、"
      f"开盘即失效 {sa['n_void']} 张),R 均值 {fmt(sa['r_mean'])},中位 {fmt(sa['r_median'])},"
      f"胜率 {fmt(sa['win_rate'] * 100, 1)}%。")
    A("")
    r_gt0 = (sc["r_mean"] is not None and sc["r_mean"] > 0)
    A(f"- **{'J1 通过' if vm['j1_pass'] else 'J1 不通过'}**:条件组 R 均值 {fmt(sc['r_mean'])}"
      f"(> 0:{'是' if r_gt0 else '否'}),零分布分位 **{fmt(p_b)}**(读法 B)/ **{fmt(p_d)}**(读法 D),"
      f"阈值 75 分位 ⇒ {'过' if vm['j1_pass'] else '没过'}。"
      + ("两个读法判定一致。" if vm["j1_agree"]
         else "**两个读法判定不一致 ⇒ J1 口径依赖,不能单口径下判语。**")
      + ("" if r_gt0 else " 条件组 R 均值本身 ≤ 0 ⇒ 方向上也没有正期望。"))
    ratio = vm["j2_ratio"]
    A(f"- **{'J2 触发建议' if vm['j2_pass'] else 'J2 不触发建议'}**:条件组 3 天内被打掉 "
      f"{fmt(sc['stopped_3d_rate'] * 100, 1)}% vs 全部组 {fmt(sa['stopped_3d_rate'] * 100, 1)}%"
      f" ⇒ 倍数 {fmt(ratio, 2)}(阈值 1.5)"
      + (" ⇒ **建议**(只建议,规则不改)把 v1 在高波动态的认错线换成 ATR 口径。"
         if vm["j2_pass"]
         else " ⇒ **不建议**把 v1 的认错线换成 ATR 口径(规则不动)。"))
    A(f"- **{'J3 通过' if vm['j3_pass'] else 'J3 不通过'}**:条件组 R 均值 {fmt(sc['r_mean'])} vs "
      f"全部组 {fmt(sa['r_mean'])} ⇒ "
      + ("**条件有加值**。" if vm["j3_pass"] else "**瀑布这个条件本身没有加值**。"))
    A("")
    A(f"**J3 的敏感性(标明,不改判据 —— §Seth-1208l ②)**:上面的 J3 按预注册比的是"
      f"「条件组 vs 全部组」,**条件组 ⊂ 全部组**(条件组是全部组的子集,不是并列的两组)。"
      f"换成**非条件组(全部组 − 条件组){snc['n_usable']} 张、R 均值 {fmt(snc['r_mean'])}** 作对照:"
      f"条件组 {sc['n_usable']} 张 / R 均值 {fmt(sc['r_mean'])} vs 非条件组 "
      f"{snc['n_usable']} 张 / R 均值 {fmt(snc['r_mean'])} ⇒ "
      + ("条件组仍然更好。" if (sc["r_mean"] is not None and snc["r_mean"] is not None
                              and sc["r_mean"] > snc["r_mean"])
         else "条件组仍然不更好。")
      + "**这一行只作敏感性读,判据 J3 本身按预注册不改。**")
    A("")
    A("**三个同名「全部组」的口径对照**(§Seth-1208l ③ —— 三行不是同一个东西):")
    A("")
    A("| 口径 | 全部组可结算 | 未到期 | 全部组 R 均值 | 条件组可结算 | 条件组 R 均值 | J1 | J2 | J3 |")
    A("|---|---|---|---|---|---|---|---|---|")
    for var in ("main", "close_low", "ma200_self"):
        vv = res["variants"][var]
        A(f"| {VARIANT_CALIB[var]} | {vv['all']['n_usable']} | {vv['all']['n_open']} | "
          f"{fmt(vv['all']['r_mean'])} | {vv['cond']['n_usable']} | {fmt(vv['cond']['r_mean'])} | "
          f"{'通过' if vv['j1_pass'] else '不通过'} | {'触发' if vv['j2_pass'] else '不触发'} | "
          f"{'通过' if vv['j3_pass'] else '不通过'} |")
    A("")
    A(f"**三条合起来的读法**:这批数据**不支持**「瀑布之后做空有正期望」。两个零分布读法把条件组"
      f"放在分布的 {fmt(p_b)} / {fmt(p_d)} 分位(阈值 75)⇒ 方向上读是「不比同年份随机时点做空好」;"
      f"但条件组只有 {sc['n_usable']} 张票 / {n_seg} 个不重叠段、事件只落在 "
      f"{len(vm['years_cond'])} 个年份 ⇒ **只作方向读,不作幅度读**,"
      "也不足以支持「瀑布之后做空比随便做空更差」这种带比较级的结论。")
    A("")
    A(f"**均值与中位背离,读的时候要当心**:条件组 R 均值 {fmt(sc['r_mean'])} 但中位 "
      f"{fmt(sc['r_median'])},胜率 {fmt(sc['win_rate'] * 100, 1)}% —— "
      "**典型的票是亏的,正均值靠少数几张大赢家撑起来**。瀑布深跳空把 R 的分母"
      "(认错线 − 进场)压小,赢的时候 R 特别大 —— 那是**分母效应**,不是「做空瀑布后有正期望」的证据。"
      f"按中位与胜率读,条件组并不优于全部组(全部组中位 {fmt(sa['r_median'])},"
      f"胜率 {fmt(sa['win_rate'] * 100, 1)}%)。")
    A("")
    A(f"**年份集中度**:条件组只落在 {len(vm['years_cond'])} 个年份"
      f"({'、'.join(sorted(vm['years_cond']))});逐年读数见 §1.3 的分年表 —— "
      "「瀑布之后」不是一年一次的事件,是两年一次的事件,样本是事件驱动的,不是时间驱动的。")
    A("")
    bcs = vm.get("by_sym_cond", {})
    if bcs.get("BTC") and bcs.get("ETH"):
        A(f"**合池口径下,条件组的数是两条腿对冲出来的**:按币拆,BTC {bcs['BTC']['n_usable']} 张 "
          f"R 均值 {fmt(bcs['BTC']['r_mean'])}、胜率 {fmt(bcs['BTC']['win_rate'])};"
          f"ETH {bcs['ETH']['n_usable']} 张 R 均值 {fmt(bcs['ETH']['r_mean'])}、胜率 "
          f"{fmt(bcs['ETH']['win_rate'])} —— 一条腿亏、一条腿赚,合起来才是上面那个 "
          f"{fmt(sc['r_mean'])}。**判语仍以合池口径为准(预注册如此),但「瀑布之后做空」"
          "在这里不是一个方向,是一个币种选择问题。**"
          "【探索性 —— n = "
          f"{bcs['BTC']['n_usable']}/{bcs['ETH']['n_usable']} 张,需另立预注册、在新数据上过零信号对照】")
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
    for line in res["caveats"]:
        A(f"- {line}")
    A("")
    return "\n".join(L) + "\n"


def selftest(data: dict) -> int:
    """自检:口径与数据的不变量。**只读、只断言** —— 不改判据、不改口径、不改数字。

    覆盖 §Seth-1206b ①②③ 与 §Seth-1207a ④ 的可机检部分:
    分页完整(每页 ≤1000 行,静默截断会露在这里)· 认错线 = `t370_trigger` 的返回值 ·
    进场 = 次日开盘 · 开盘即失效不进 R · 被认错线打掉记 R = −1 · 票守恒 ·
    条件组 drop7 定义 · 零分布池 ⊆ (触发过的日期 / 状态门内的日期) · 同年份抽样。
    """
    oks: list[str] = []
    fails: list[str] = []

    def chk(name: str, cond: bool, detail: str = "") -> None:
        (oks if cond else fails).append(name + (f" — {detail}" if detail else ""))

    # ① 分页完整(每页最多 1000 行;limit=10000 会被静默截断)
    chk("ohlcv 分页完整", data["ohlcv_rows"] == data["ohlcv_total"],
        f"rows={data['ohlcv_rows']} total={data['ohlcv_total']}")
    chk("funding 分页完整", data["funding_rows"] == data["funding_total"],
        f"rows={data['funding_rows']} total={data['funding_total']}")
    chk("state 分页完整", data["state_rows"] == data["state_total"],
        f"rows={data['state_rows']} total={data['state_total']}")

    # ② 日线结构:日期严格递增不重复;OHLC 自洽
    for s in SYMS:
        bs = data["bars"][s]
        ds = [b["d"] for b in bs]
        chk(f"{s} 日期严格递增且不重复",
            all(ds[i] < ds[i + 1] for i in range(len(ds) - 1)))
        bad = sum(1 for b in bs if not (b["high"] >= max(b["open"], b["close"])
                                       and b["low"] <= min(b["open"], b["close"])))
        chk(f"{s} OHLC 自洽", bad == 0, f"{bad} 根不自洽")

    panel = data["panel"]
    arrs = {s: build_panel(data["bars"][s], data["funding"][s]) for s in SYMS}

    # ③ 触发链:认错线 = `t370_trigger` 的返回值(脚本不自写、不 fallback)
    n_tk = n_stop_bad = n_formula_bad = n_entry_bad = n_r_bad = n_stuck = 0
    n_open_bad = 0
    for s in SYMS:
        for t in make_tickets(arrs[s], "main", panel):
            n_tk += 1
            i = t["i"]
            st = panel_read(panel, t["d"])
            hit = t370_trigger(arrs[s]["bars"], t["d"], st.get("dist_200"),
                               st.get("stable_supply_30d"), arrs[s]["f7"][i])
            if (hit is None or abs(hit["stop"] - t["stop"]) > 1e-9
                    or abs(hit["lo20"] - t["lo20"]) > 1e-9):
                n_stop_bad += 1
            # T370 的公式:认错线 = min(被破那一档 × 1.01, 信号日收盘 × 1.08)(帽锚信号日收盘)
            if abs(min(t["lo20"] * STOP_ABOVE, t["close"] * STOP_CAP) - t["stop"]) > 1e-9:
                n_formula_bad += 1
            sim = attach(arrs[s], [t])[0].get("sim")
            if sim is None:
                continue
            if sim.get("void"):
                # 开盘即失效:进场开盘 ≥ 认错线,且不进 R
                if sim.get("r") is not None:
                    n_r_bad += 1
                continue
            if sim.get("open"):
                # 未到期(§Seth-1208c ①):没平 ⇒ r 必须是 None、exit_d 必须是 None、浮动 R 必须有限
                if (sim.get("r") is not None or sim.get("exit_d") is not None
                        or not (isinstance(sim.get("float_r"), float)
                                and math.isfinite(sim["float_r"]))):
                    n_open_bad += 1
                continue
            if abs(sim["entry"] - attach(arrs[s], [t])[0]["entry_px"]) > 1e-9:
                n_entry_bad += 1
            if not math.isfinite(sim["r"]):
                n_r_bad += 1
            if sim.get("stopped") and abs(sim["r"] + 1.0) > 1e-9:
                n_stuck += 1
    chk("认错线 = t370_trigger 的返回值", n_stop_bad == 0, f"{n_stop_bad}/{n_tk} 张对不上")
    chk("认错线 = min(被破档×1.01, 信号日收盘×1.08)", n_formula_bad == 0, f"{n_formula_bad}/{n_tk} 张不符")
    chk("进场 = 次日开盘", n_entry_bad == 0, f"{n_entry_bad} 张不符")
    chk("R 有限;被打掉记 −1;开盘即失效不进 R",
        n_r_bad == 0 and n_stuck == 0, f"R 异常 {n_r_bad},被打掉非 −1 {n_stuck}")

    # ④ 票守恒 + 条件组定义
    tk_all: list[dict] = []
    for s in SYMS:
        for t in attach(arrs[s], make_tickets(arrs[s], "main", panel)):
            t["sym"] = s
            tk_all.append(t)
    n_void = sum(1 for t in tk_all if t.get("sim") and t["sim"].get("void"))
    n_nofut = sum(1 for t in tk_all if not t.get("sim"))
    n_open = sum(1 for t in tk_all if t.get("sim") and t["sim"].get("open"))
    n_use = len(tk_all) - n_void - n_nofut - n_open
    chk("票守恒(void + 无未来 + 未到期 + 可结算 == 总票数)",
        n_void + n_nofut + n_open + n_use == len(tk_all),
        f"{n_void}+{n_nofut}+{n_open}+{n_use} vs {len(tk_all)}")

    # ④′ 未到期票(§Seth-1208c ①):没到期的不许进 R;进 R 的未打掉票,出场日 = 信号日 + 28 天
    n_exit_bad = n_open_leak = 0
    for t in tk_all:
        sim = t.get("sim")
        if not sim or sim.get("void"):
            continue
        if sim.get("open"):
            if sim.get("r") is not None:
                n_open_leak += 1
            continue
        if sim.get("stopped"):
            continue
        arr = arrs[t["sym"]]
        end_d = arr["dates"][t["i"]] + timedelta(days=HORIZON_D)
        j = bisect.bisect_right(arr["dates"], end_d) - 1
        exp_exit_d = arr["dates"][j]
        if sim.get("exit_d") is None or date.fromisoformat(sim["exit_d"]) != exp_exit_d:
            n_exit_bad += 1
    chk("进 R 的未打掉票:出场日 = 信号日 + 28 天(或之前最后一根有数据的日线)",
        n_exit_bad == 0, f"{n_exit_bad} 张不符")
    chk("未到期票不进 R(r = None)", n_open_leak == 0, f"{n_open_leak} 张漏进")
    chk("未到期票单列(n_open 与可结算不重叠)",
        all(not (t.get("sim") and t["sim"].get("open") and t["sim"].get("r") is not None)
            for t in tk_all),
        f"n_open={n_open}")
    n_drop_bad = 0
    for t in tk_all:
        i = t["i"]
        exp = (arrs[t["sym"]]["closes"][i] / arrs[t["sym"]]["closes"][i - 7] - 1.0) if i >= 7 else None
        if (t.get("drop7") is None) != (exp is None):
            n_drop_bad += 1
        elif exp is not None and abs(exp - t["drop7"]) > 1e-12:
            n_drop_bad += 1
    chk("条件组 drop7 = close[D]/close[D−7] − 1(D = 信号日)", n_drop_bad == 0, f"{n_drop_bad} 张不符")

    # ⑤ 零分布池:读法 B ⊆ 触发过的日期;读法 D ⊆ 状态门内的日期
    gate_dates = {s: state_gate_dates(arrs[s], panel) for s in SYMS}
    fired = {s: {t["d"] for t in tk_all
                 if t["sym"] == s and t.get("sim") and not t["sim"].get("void")} for s in SYMS}
    cond = [t for t in tk_all if (t.get("drop7") or 0) <= DROP7]
    cl = clusters_of(cond)
    pool_b = pool_of(cl, fired)
    pool_d = pool_of(cl, gate_dates)
    n_b_bad = sum(1 for d, cs in pool_b.items() for c in cs for s in cl[d] if c not in fired[s])
    n_d_bad = sum(1 for d, cs in pool_d.items() for c in cs for s in cl[d] if c not in set(gate_dates[s]))
    chk("零分布读法 B 的池 ⊆ 触发过的日期", n_b_bad == 0, f"{n_b_bad} 个越界")
    chk("零分布读法 D 的池 ⊆ 状态门内的日期", n_d_bad == 0, f"{n_d_bad} 个越界")
    chk("条件组按日期成簇(同日 BTC+ETH 一簇)",
        all(len(set(v)) == len(v) for v in cl.values()) and len(cl) == len({t["d"] for t in cond}),
        f"{len(cl)} 簇 / {len({t['d'] for t in cond})} 个信号日")

    # ⑥ 抽样器:抽一次,检查日期落在池内、且与锚同日层(年份)或该簇池里同层为空时的退化
    import numpy as np  # 只为自检里造一个 rng(apparatus 用同一个 numpy)
    rng = np.random.default_rng(SEED)
    ev = [(cid, cid) for cid in cl]
    picked = random_dates_like(ev, pool_b, rng, stratum=lambda x: x[:4])
    n_out = sum(1 for (cid, _), (_, nd) in zip(ev, picked)
                if nd is not None and nd not in pool_b.get(cid, []))
    n_year = sum(1 for (cid, _), (_, nd) in zip(ev, picked)
                 if nd is not None and nd[:4] != cid[:4]
                 and any(x[:4] == cid[:4] for x in pool_b.get(cid, [])))
    chk("随机日期落在池内", n_out == 0, f"{n_out} 个越界")
    chk("随机日期同年份(同年有候选时)", n_year == 0, f"{n_year} 个跨年")

    for line in oks:
        print(f"SELFTEST OK   {line}")
    for line in fails:
        print(f"SELFTEST FAIL {line}")
    print(f"SELFTEST {'PASS' if not fails else 'FAIL'} — {len(oks)} ok / {len(fails)} fail")
    return 0 if not fails else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out-json", default="docs/research/T-476_short_after_waterfall.json")
    ap.add_argument("--out-md", default="docs/research/T-476_short_after_waterfall.md")
    args = ap.parse_args()

    data = load()
    if args.selftest:
        return selftest(data)
    if args.probe:
        for s in SYMS:
            bs = data["bars"][s]
            print(f"{s}: {len(bs)} bars {bs[0]['d']}→{bs[-1]['d']}  last close {bs[-1]['close']}")
            print(f"   funding rows {len(data['funding'][s])}"
                  + (f"  first {data['funding'][s][0]['funding_time']}" if data["funding"][s] else ""))
        print("ohlcv rows", data["ohlcv_rows"], "count", data["ohlcv_total"])
        print("funding rows", data["funding_rows"], "count", data["funding_total"])
        print("state rows", data["state_rows"], "count", data["state_total"],
              "panel days", len(data["panel"]))
        return 0

    panel = data["panel"]
    arrs = {s: build_panel(data["bars"][s], data["funding"][s]) for s in SYMS}

    def close_on(s: str, day: str):
        i = arrs[s]["idx"].get(day)
        return arrs[s]["closes"][i] if i is not None else None

    res: dict = {
        "data": {
            "ohlcv_rows": data["ohlcv_rows"], "ohlcv_total": data["ohlcv_total"],
            "funding_rows": data["funding_rows"], "funding_total": data["funding_total"],
            "state_rows": data["state_rows"], "state_total": data["state_total"],
            "panel_days": len(panel),
            "panel_both": sum(1 for v in panel.values()
                              if v.get("dist_200") is not None and v.get("stable_supply_30d") is not None),
            "btc_range": f"{data['bars']['BTC'][0]['d']} → {data['bars']['BTC'][-1]['d']}"
                         f"({len(data['bars']['BTC'])} 根)",
            "eth_range": f"{data['bars']['ETH'][0]['d']} → {data['bars']['ETH'][-1]['d']}"
                         f"({len(data['bars']['ETH'])} 根)",
            "btc_1201": close_on("BTC", "2026-12-01"),
            "btc_1202": close_on("BTC", "2026-12-02"),
            "btc_1205": close_on("BTC", "2026-12-05"),
        },
        "variants": {},
    }
    res["data"]["btc_3d_pct"] = ((res["data"]["btc_1205"] / res["data"]["btc_1202"] - 1.0) * 100
                                 if res["data"]["btc_1202"] and res["data"]["btc_1205"] else None)
    res["data"]["btc_4d_pct"] = ((res["data"]["btc_1205"] / res["data"]["btc_1201"] - 1.0) * 100
                                 if res["data"]["btc_1201"] and res["data"]["btc_1205"] else None)

    # 状态门内的日期(零分布读法 D 的池)+ 触发过的票(读法 B 的池)
    gate_dates = {s: state_gate_dates(arrs[s], panel) for s in SYMS}
    fired_dates: dict[str, list[str]] = {s: [] for s in SYMS}

    tickets_cache: dict[str, list[dict]] = {}
    for var in ("main", "close_low", "ma200_self"):
        allt: list[dict] = []
        for s in SYMS:
            tk = attach(arrs[s], make_tickets(arrs[s], var, panel))
            for t in tk:
                t["sym"] = s
            allt += tk
        tickets_cache[var] = allt
        if var == "main":
            for s in SYMS:
                fired_dates[s] = [t["d"] for t in allt
                                  if t["sym"] == s and t.get("sim") and not t["sim"].get("void")]
        cond = [t for t in allt if (t.get("drop7") or 0) <= DROP7]
        # 非条件组 = 全部组 − 条件组(条件组 ⊂ 全部组)⇒ 只作 J3 的标明敏感性,判据本身不改
        noncond = [t for t in allt if not ((t.get("drop7") or 0) <= DROP7)]
        sa, sc, sn = stats(allt), stats(cond), stats(noncond)

        # ── 零分布(两��读法)─────────────────────────────────────────────────
        fired_map = {s: {t["d"]: t for t in allt if t["sym"] == s} for s in SYMS}

        def _by_sym(tk: list[dict]) -> dict:
            """按币拆:档位 2 = BTC + ETH 合计 20%(均分到各币)—— 合池可能掩盖币种差异。"""
            o = {}
            for s in SYMS:
                st = stats([t for t in tk if t.get("sym") == s])
                o[s] = {k: v for k, v in st.items() if k != "rs"}
            return o

        cl = clusters_of(cond)
        pool_b = pool_of(cl, fired_dates)
        pool_d = pool_of(cl, gate_dates)
        null_b = null_run(cl, pool_b, lambda sym, dd: trade_fired(fired_map, sym, dd))
        null_d = null_run(cl, pool_d, lambda sym, dd: trade_state_gate(arrs, sym, dd))

        def _wf(sym: str, dd: str) -> bool:
            a = arrs[sym]
            i = a["idx"].get(dd)
            if i is None or i < 7:
                return False
            return (a["closes"][i] / a["closes"][i - 7] - 1.0) <= DROP7

        null_b_wf = null_run(cl, pool_b, lambda sym, dd: trade_fired(fired_map, sym, dd),
                             seed=SEED + 1, keep_fn=lambda cid, dd: all(_wf(s, dd) for s in cl[cid]))

        p_b = (percentile_of(sc["r_mean"], null_b["values"])
               if (sc["r_mean"] is not None and null_b["values"]) else None)
        p_d = (percentile_of(sc["r_mean"], null_d["values"])
               if (sc["r_mean"] is not None and null_d["values"]) else None)
        j1 = bool(sc["r_mean"] is not None and sc["r_mean"] > 0
                  and p_b is not None and p_b > 0.75)
        ratio = (sc["stopped_3d_rate"] / sa["stopped_3d_rate"]
                 if sc["stopped_3d_rate"] and sa["stopped_3d_rate"] else None)
        j2 = bool(ratio is not None and ratio > 1.5)
        j3 = bool(sc["r_mean"] is not None and sa["r_mean"] is not None and sc["r_mean"] > sa["r_mean"])
        res["variants"][var] = {
            "all": {k: v for k, v in sa.items() if k != "rs"},
            "cond": {k: v for k, v in sc.items() if k != "rs"},
            "noncond": {k: v for k, v in sn.items() if k != "rs"},
            "cond_list": [{**{k: t[k] for k in ("sym", "d", "entry_d", "entry_px", "drop7")},
                           "sim": t["sim"]} for t in cond
                          if t.get("sim") and not t["sim"].get("void") and not t["sim"].get("open")],
            "cond_open": [{**{k: t[k] for k in ("sym", "d", "entry_d", "entry_px", "drop7")},
                           "sim": t["sim"]} for t in cond
                          if t.get("sim") and not t["sim"].get("void") and t["sim"].get("open")],
            "years_all": by_year(allt),
            "years_cond": by_year(cond),
            "null_b": null_b,
            "null_d": null_d,
            "null_b_wf": null_b_wf,
            "pool_b_days": {k: len(v) for k, v in pool_b.items()},
            "pool_d_days": {k: len(v) for k, v in pool_d.items()},
            "j1_b_percentile": p_b,
            "j1_d_percentile": p_d,
            "j1_pass": j1,
            "j1_agree": bool(p_b is not None and p_d is not None
                             and ((p_b > 0.75) == (p_d > 0.75))),
            "j2_ratio": ratio,
            "j2_pass": j2,
            "j3_pass": j3,
            "n_tickets_all": len(allt),
            "by_sym_cond": _by_sym(cond),
            "by_sym_all": _by_sym(allt),
        }

    # 敏感性:8% 帽锚在进场开盘(生产入场时重算)
    main_t = tickets_cache["main"]
    cond_main = [t for t in main_t if (t.get("drop7") or 0) <= DROP7]
    res["prod_cap"] = {
        "all": {k: v for k, v in stats(main_t, "sim_prod").items() if k != "rs"},
        "cond": {k: v for k, v in stats(cond_main, "sim_prod").items() if k != "rs"},
    }

    cond_all = [t for t in main_t if (t.get("drop7") or 0) <= DROP7]
    res["fwd"] = fwd_returns(arrs, cond_all)

    res["now"] = {day: now_tickets(arrs, panel, day)
                  for day in ("2026-12-03", "2026-12-04", "2026-12-05")}

    def seg_of(tickets):
        """独立段数按**可结算**的票算(§Seth-1208c ①:未到期的票不进段数)。"""
        ds = [t["d"] for t in tickets
              if t.get("sim") and not t["sim"].get("void") and not t["sim"].get("open")]
        n = len(ds)
        s = independent_segments(ds)
        return {"n": n, "segments": s, "per_segment": (n / s if s else None),
                "n_open": sum(1 for t in tickets
                              if t.get("sim") and not t["sim"].get("void")
                              and t["sim"].get("open"))}

    res["segments"] = {
        "条件组(瀑布后)": seg_of(cond_main),
        VARIANT_SHORT["main"]: seg_of(main_t),
    }

    mining: list[str] = []
    v = res["variants"]["main"]
    cond_years = v["years_cond"]
    if cond_years:
        mining.append(f"条件组出现在 {len(cond_years)} 个年份({'、'.join(sorted(cond_years))})"
                      " —— 年份集中度本身就是样本量的读数。")
    nv = v["all"]["n_void"]
    if nv:
        mining.append(f"全部组 {v['all']['n_tickets']} 张票里有 {nv} 张在次日开盘时价格已越过认错线"
                      "(「开盘即失效、未成交」)—— 这些票不进 R,是规则本身的一个角。")
    no = v["all"]["n_open"]
    if no:
        mining.append(f"全部组有 {no} 张票**还没到期**(到期日那根日线还不在数据里)—— 上一版把它们"
                      "当已结算(拿最后一根收盘当到期出场),那是错的:那笔还没平。现在单列 `n_open`、"
                      "不进 R / 胜率 / 分母。")
    pcb = res["prod_cap"]
    if v["cond"]["r_mean"] is not None and pcb["cond"]["r_mean"] is not None:
        mining.append(f"8% 帽锚在进场开盘(生产口径)时,条件组 R 均值 "
                      f"{fmt(v['cond']['r_mean'])} → {fmt(pcb['cond']['r_mean'])},"
                      f"全部组 {fmt(v['all']['r_mean'])} → {fmt(pcb['all']['r_mean'])}"
                      " —— 深跳空里风险分母被压到 8%,R 的量级跟着变;判据口径一变结论就变,"
                      "所以 J1 的判语必须带口径。")
    for s in SYMS:
        h28 = res["fwd"].get(s, {}).get("h28")
        if h28 and h28["n"]:
            mining.append(f"同一批条件信号日,{s} 持有 28 天的收益中位 "
                          f"{fmt((h28['median'] or 0) * 100, 1)}%(为正比例 {fmt(h28['pct_positive'])})"
                          " —— 与「做空」的读数放在一起才看得出这个条件是在给「继续跌」还是「反弹」的信息。")
    res["mining"] = mining
    bc = res["variants"]["main"].get("by_sym_cond", {})
    if bc.get("BTC") and bc.get("ETH"):
        mining.append(
            f"条件组按币拆是**方向相反**的:BTC {bc['BTC']['n_usable']} 张 R 均值 "
            f"{fmt(bc['BTC']['r_mean'])}、中位 {fmt(bc['BTC']['r_median'])}、胜率 "
            f"{fmt(bc['BTC']['win_rate'])};ETH {bc['ETH']['n_usable']} 张 R 均值 "
            f"{fmt(bc['ETH']['r_mean'])}、中位 {fmt(bc['ETH']['r_median'])}、胜率 "
            f"{fmt(bc['ETH']['win_rate'])} —— 合池的 R 均值 {fmt(v['cond']['r_mean'])} "
            "是两条腿对冲出来的数,不是「做空瀑布后」这个动作的数。"
            "【探索性 —— 需另立预注册、在新数据上过零信号对照】")
        res["mining"] = mining

    caveats = [
        "样本小:条件组票数见上表;逐张列出就是为了让「n 小」这件事挡在结论前面。",
        "**未到期的票一律单列、不进 R**(§Seth-1208c ①):数据只到最后一根日线,到期的票还没走完"
        "28 天窗 —— 那笔还没平,不能当已结算(上一版就是错在这儿)。",
        "**条件组 ⊂ 全部组**(条件组是全部组的子集):J3 按预注册比的是「条件组 vs 全部组」,"
        "两组的票有重叠;非条件组那一行只作敏感性读(§Seth-1208l ②)。",
        "两个零分布读法(B:触发过的票里换日期;D:状态门内的随机日期,认错线 = 进场开盘 × 8%)"
        "对「同规格空票」有两种读法,判语可能不一致 —— 不一致时 J1 不作单口径结论。",
        "R 的分母是「认错线 − 进场」:瀑布里深跳空 ⇒ 分母小 ⇒ |R| 大;所以 R 的量级本身带着条件的信息。",
        "打掉的票按预注册记 R = −1;生产在跳空越过认错线时按开盘价出场(比 −1 更差),"
        "所以本卡的 R 对做空一侧偏乐观(跳空那几张单列计数)。",
        "到期口径:预注册是「信号日 + 28 天」;生产 `regime_call` 是「进场日 + 28 天」(晚一天)。",
        "零分布对照的是**同年份随机日期 + 同一套机械**;它检验的是「这个时点比随机时点好」,"
        "不是「做空这个方向本身好不好」(后者看 §1.7 的持有收益分布)。",
        "资金费条件用 `house_rules.funding_7d`:先按 UTC 日求均值,再对 [D−6, D] 有数的日子求均值,"
        "**D 当天没有资金费 ⇒ 该日不触发**(唯一实现)。",
        "本卡不碰任何前向账本、不碰生产、不碰规则;结论交 Seth 与 Jazz 决定要不要改认错线口径。",
    ]
    res["caveats"] = caveats

    Path(args.out_json).write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str),
                                    encoding="utf-8")
    Path(args.out_md).write_text(build_report(res), encoding="utf-8")
    print(json.dumps({k: {"cond": res["variants"][k]["cond"], "all": res["variants"][k]["all"],
                          "j1": res["variants"][k]["j1_pass"],
                          "j1_p_b": res["variants"][k]["j1_b_percentile"],
                          "j1_p_d": res["variants"][k]["j1_d_percentile"],
                          "j1_agree": res["variants"][k]["j1_agree"],
                          "j2": res["variants"][k]["j2_pass"],
                          "j2_ratio": res["variants"][k]["j2_ratio"],
                          "j3": res["variants"][k]["j3_pass"]}
                      for k in res["variants"]}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
