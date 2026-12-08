"""② 的挑选力看板(S-977 → 常设):每个信号来源**扣掉「山寨对 BTC」之后**还剩多少挑的能力,每天一行 × 来源 × 窗口。

## 为什么

S-977 是撞见的:信号流的命中率对 BTC 量,9 月 73%、10 月 30%,跟「山寨整体对 BTC」一起涨落 —— 量到的是山寨 beta,
不是挑。拿同日**等权加密面板**当尺,CIS 综合分 10–11 月已发布段是倒挂的;拆开,基本面 / 韧性是正的,动量 / 情绪 / 独立性倒挂;
五个「因」里只有供给压顶方向对。这些都只是一个 regime 的一个窗 —— 所以不当结论,而是每天量、一直量:哪个来源**现在**在面板之上
还有挑的信息,哪个在倒挂。研究的判语仍由预注册与 lane 的检验给(T-482 / T-483);这里只是一块常亮的表。

## 量法(写死)

- 结果:`cis_standard_outcomes`(S-540 正式序列),provenance = published、bench = BTC(加密)、`PUBLISHED_FROM` 起;
  每个 (名字, d):x = a_ret − panel_fwd_30d(30 天对同日等权面板的超额)。只用已结算的日子(30 天到期)。
- 来源的分(当天的、按时点):CIS 综合分与五个分项(`cis_official_daily`)、positioning_pressure 与
  −forward_supply_risk(`cause_snapshots_daily`,压顶高 = 预期差 ⇒ 取负号让「分高 = 看好」)、conviction 方向、narrative 方向、
  −资金费 7 日均值(S-640 的信号,`v_funding_daily` 经 `cis_tilt.fund_means`:拥挤做多 = 分低;与 ② 的 fund_a1_u 同一个量)、
  60 日动量(`ohlcv_daily_canonical`:d−1 收盘 / d−61 收盘 − 1;β+ 一族的最简参照,不是生产的 combo_signal_60)。
- 每天的差:连续分 ⇒ 按分排序的三分位,顶 − 底的 x 均值(当天至少 `MIN_NAMES` 个名字);方向分 ⇒ 方向 × x 的均值(至少 3 个)。
- 窗口:`recent` = 最近 `RECENT_DAYS` 个已结算日;`all` = 已发布以来。报:均值(百分点)、正的天数占比、本底分位。
- 本底:**固定置换** —— 每次抽样给每个名字一个随机键,当天在场的名字按键重排、把分换给别人;同一次抽样里各天用同一组键,
  分的持续性保留(逐日独立打乱会让本底太窄、分位虚高)。`N_NULL` 次,种子写死。

只描述,不进敞口,不对外。判活:`select source, "window", n_days, spread_mean, null_pct from selection_board_daily
where d = (select max(d) from selection_board_daily) order by 1, 2`(每天应有 2 × 来源数 行)。
"""
from __future__ import annotations

import datetime as dt
import random
from typing import Any, Iterable, Mapping, Optional

TABLE = "selection_board_daily"
WRITES_TABLES = (TABLE,)
WRITES_COLUMNS = {"selection_board_daily": ("d", "source", "window", "kind", "n_days", "n_obs", "spread_mean", "pos_share",
                                            "null_pct", "null_p50", "null_p95", "first_d", "last_d", "code_ref")}
CODE_REF = ("selection_board v1 (S-977: published crypto, 30d excess vs equal-weight panel, tercile top-bottom / signed, "
            "fixed-permutation null 200)")
PUBLISHED_FROM = "2026-10-10"
RECENT_DAYS = 20
MIN_NAMES = 9
N_NULL = 200
SEED = 977

CONTINUOUS = ("cis", "pillar_f", "pillar_m", "pillar_o", "pillar_s", "pillar_a", "positioning", "forward_supply", "funding_crowding",
              "mom_60")
DIRECTIONAL = ("conviction", "narrative")
SOURCES = CONTINUOUS + DIRECTIONAL


def _num(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def outcomes_by_day(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, float]]:
    """纯函数。cis_standard_outcomes 行 → {d: {名字: a_ret − panel_fwd_30d}}。"""
    out: dict[str, dict[str, float]] = {}
    for r in rows:
        a, p = _num(r.get("a_ret")), _num(r.get("panel_fwd_30d"))
        if a is None or p is None or not r.get("symbol") or not r.get("d"):
            continue
        out.setdefault(str(r["d"])[:10], {})[str(r["symbol"]).upper()] = a - p
    return out


def scores_by_source(official: Iterable[Mapping[str, Any]], cause: Iterable[Mapping[str, Any]],
                     conviction: Iterable[Mapping[str, Any]], narrative: Iterable[Mapping[str, Any]],
                     funding_means: Optional[Mapping[str, Mapping[str, float]]] = None,
                     closes: Optional[Mapping[str, Mapping[str, float]]] = None) -> dict[str, dict[str, dict[str, float]]]:
    """纯函数。四张表(+ 每天的 7 日均资金费 {d: {名字: 均值}})→ {来源: {d: {名字: 分}}}。同一 (名字, 日) 多行 ⇒ 连续分取均值,
    方向取非零的最后一个。"""
    acc: dict[str, dict[str, dict[str, list[float]]]] = {s: {} for s in SOURCES}

    def put(src: str, d: Any, sym: Any, v: Optional[float]) -> None:
        if v is None or not d or not sym:
            return
        acc[src].setdefault(str(d)[:10], {}).setdefault(str(sym).upper(), []).append(v)

    for r in official:
        put("cis", r.get("d"), r.get("symbol"), _num(r.get("cis_score")))
        for k in ("f", "m", "o", "s", "a"):
            put(f"pillar_{k}", r.get("d"), r.get("symbol"), _num(r.get(f"pillar_{k}")))
    for r in cause:
        put("positioning", r.get("snapshot_date"), r.get("symbol"), _num(r.get("positioning_pressure")))
        fsr = _num(r.get("forward_supply_risk"))
        put("forward_supply", r.get("snapshot_date"), r.get("symbol"), None if fsr is None else -fsr)
    for r in conviction:
        d = str(r.get("direction") or "").lower()
        put("conviction", r.get("snapshot_date"), r.get("symbol"), 1.0 if d == "long" else (-1.0 if d == "short" else 0.0))
    for r in narrative:
        s = str(r.get("signal") or "").upper()
        put("narrative", r.get("snapshot_date"), r.get("symbol"), 1.0 if "STRONG" in s else (-1.0 if "FADE" in s else 0.0))
    for d, m in (funding_means or {}).items():
        for sym, v in m.items():
            put("funding_crowding", d, sym, None if _num(v) is None else -float(v))
    days_needed = sorted(set().union(*(acc[src].keys() for src in SOURCES)) | {str(d)[:10] for d in (funding_means or {})})
    for d in days_needed:                                   # 60 日动量:只用 d 之前的收盘
        dd = dt.date.fromisoformat(d)
        a, b = (dd - dt.timedelta(days=1)).isoformat(), (dd - dt.timedelta(days=61)).isoformat()
        for sym, series in (closes or {}).items():
            p1, p0 = series.get(a), series.get(b)
            if p1 and p0 and p0 > 0:
                put("mom_60", d, sym, p1 / p0 - 1.0)
    out: dict[str, dict[str, dict[str, float]]] = {}
    for src, days in acc.items():
        out[src] = {}
        for d, names in days.items():
            if src in DIRECTIONAL:
                out[src][d] = {n: next((v for v in reversed(vs) if v), 0.0) for n, vs in names.items()}
            else:
                out[src][d] = {n: sum(vs) / len(vs) for n, vs in names.items()}
    return out


def day_spread(scores: Mapping[str, float], x: Mapping[str, float], kind: str) -> Optional[float]:
    """纯函数。一天的差:连续分 ⇒ 三分位顶 − 底的 x 均值;方向分 ⇒ 方向 × x 的均值。名字不够 ⇒ None。"""
    if kind == "directional":
        vals = [scores[n] * x[n] for n in scores if n in x and scores[n]]
        return sum(vals) / len(vals) if len(vals) >= 3 else None
    names = sorted((n for n in scores if n in x), key=lambda n: (scores[n], n))
    if len(names) < MIN_NAMES:
        return None
    k = len(names) // 3
    lo, hi = names[:k], names[-k:]
    return sum(x[n] for n in hi) / k - sum(x[n] for n in lo) / k


def _permuted(scores: Mapping[str, float], keys: Mapping[str, float]) -> dict[str, float]:
    """固定置换的一天:在场的名字按随机键重排,第 i 个名字拿到排序后第 i 个名字的分。同一组键用于窗口里的每一天。"""
    present = sorted(scores)
    shuffled = sorted(present, key=lambda n: keys.get(n, 0.0))
    return {a: scores[b] for a, b in zip(present, shuffled)}


def window_stats(days: list[tuple[str, Mapping[str, float], Mapping[str, float]]], kind: str,
                 n_null: int = N_NULL, seed: int = SEED) -> Optional[dict[str, Any]]:
    """纯函数。days = [(d, 当天的分, 当天的 x)]。返回均值 / 正的占比 / 本底分位;一天都算不出 ⇒ None。"""
    obs = [(d, s) for d, sc, x in days if (s := day_spread(sc, x, kind)) is not None]
    if not obs:
        return None
    mean = sum(s for _, s in obs) / len(obs)
    used = {d for d, _ in obs}
    names = sorted({n for d, sc, _ in days if d in used for n in sc})
    rng = random.Random(seed)
    null: list[float] = []
    for _ in range(n_null):
        keys = {n: rng.random() for n in names}
        vals = [s for d, sc, x in days if d in used
                if (s := day_spread(_permuted(sc, keys), x, kind)) is not None]
        if vals:
            null.append(sum(vals) / len(vals))
    null.sort()
    pct = (sum(1 for v in null if v <= mean) / len(null)) if null else None
    q = (lambda p: null[min(len(null) - 1, int(p * len(null)))]) if null else (lambda p: None)
    return {"n_days": len(obs), "n_obs": sum(len([n for n in sc if n in x]) for d, sc, x in days if d in used),
            "spread_mean": round(mean * 100, 4), "pos_share": round(sum(1 for _, s in obs if s > 0) / len(obs), 4),
            "null_pct": None if pct is None else round(pct, 4),
            "null_p50": None if not null else round(q(0.5) * 100, 4), "null_p95": None if not null else round(q(0.95) * 100, 4),
            "first_d": min(used), "last_d": max(used)}


def board_rows(outcomes: Mapping[str, Mapping[str, float]], scores: Mapping[str, Mapping[str, Mapping[str, float]]],
               today: dt.date, n_null: int = N_NULL) -> list[dict[str, Any]]:
    """纯函数。→ 要写的行(每个来源 × recent / all)。只用已结算的日子(outcomes 里有的)。"""
    rows: list[dict[str, Any]] = []
    resolved = sorted(d for d in outcomes if d >= PUBLISHED_FROM)
    for src in SOURCES:
        kind = "directional" if src in DIRECTIONAL else "continuous"
        per_day = [(d, scores.get(src, {}).get(d, {}), outcomes[d]) for d in resolved if scores.get(src, {}).get(d)]
        for window, days in (("recent", per_day[-RECENT_DAYS:]), ("all", per_day)):
            st = window_stats(days, kind, n_null=n_null)
            if st is None:
                continue
            rows.append({"d": today.isoformat(), "source": src, "window": window, "kind": kind, **st, "code_ref": CODE_REF})
    return rows


async def run_once(now: Optional[dt.datetime] = None) -> dict[str, Any]:
    import asyncio

    from src.api.store import supabase_upsert_table
    from src.data.style.header import _read_all
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone.utc)
    lo = PUBLISHED_FROM
    outc = await _read_all("cis_standard_outcomes", {"select": "symbol,d,a_ret,panel_fwd_30d", "bench": "eq.BTC",
                                                     "provenance": "eq.published", "d": f"gte.{lo}", "order": "d.asc,symbol.asc"})
    official = await _read_all("cis_official_daily", {"select": "symbol,d,cis_score,pillar_f,pillar_m,pillar_o,pillar_s,pillar_a",
                                                      "d": f"gte.{lo}", "order": "d.asc,symbol.asc"})
    cause = await _read_all("cause_snapshots_daily", {"select": "symbol,snapshot_date,positioning_pressure,forward_supply_risk",
                                                      "snapshot_date": f"gte.{lo}", "order": "snapshot_date.asc,symbol.asc"})
    conv = await _read_all("conviction_verdicts_daily", {"select": "symbol,snapshot_date,direction",
                                                          "snapshot_date": f"gte.{lo}", "order": "snapshot_date.asc,symbol.asc"})
    narr = await _read_all("narrative_snapshots", {"select": "symbol,snapshot_date,signal",
                                                    "snapshot_date": f"gte.{lo}", "order": "snapshot_date.asc,symbol.asc"})
    ob = outcomes_by_day(outc)
    if not ob:
        return {"ok": False, "refused": True, "why": f"cis_standard_outcomes 里 {lo} 起没有已结算的已发布行"}
    import pandas as pd

    from src.data.signals.cis_tilt import FUND_LOOKBACK_DAYS, FUND_VIEW, fund_means
    flo = (dt.date.fromisoformat(min(ob)) - dt.timedelta(days=FUND_LOOKBACK_DAYS + 1)).isoformat()
    fund = await _read_all(FUND_VIEW, {"select": "symbol,d,funding_rate,n", "d": f"gte.{flo}", "order": "d.asc,symbol.asc"})
    fm = await asyncio.to_thread(fund_means, fund, [pd.Timestamp(d) for d in sorted(ob)])
    plo = (dt.date.fromisoformat(min(ob)) - dt.timedelta(days=62)).isoformat()
    syms = sorted({n for d in ob for n in ob[d]})
    px = await _read_all("ohlcv_daily_canonical", {"select": "symbol,trade_date,close", "symbol": "in.(" + ",".join(syms) + ")",
                                                   "trade_date": f"gte.{plo}", "order": "trade_date.asc,symbol.asc"})
    closes: dict[str, dict[str, float]] = {}
    for r in px:
        c = _num(r.get("close"))
        if c:
            closes.setdefault(str(r["symbol"]).upper(), {})[str(r["trade_date"])[:10]] = c
    sc = scores_by_source(official, cause, conv, narr, {k.date().isoformat(): v for k, v in fm.items()}, closes)
    # 本底 200 次 × 十个来源 × 两个窗口是纯 CPU —— 放线程里,不卡 API 的事件循环(state_map 的教训,12-06)
    rows = await asyncio.to_thread(board_rows, ob, sc, now.date())
    if not rows:
        return {"ok": False, "refused": True, "why": "已结算的日子里没有一个来源凑得出一天的差"}
    w = await supabase_upsert_table(TABLE, rows, on_conflict="d,source,window")
    if not w:
        return {"ok": False, "why": f"写 {TABLE} 失败"}
    worst = min(rows, key=lambda r: r["spread_mean"])
    return {"ok": True, "written": len(rows), "resolved_days": len(ob),
            "why": f"{len(rows)} 行;最倒挂:{worst['source']}/{worst['window']} {worst['spread_mean']:+.2f} 点(本底分位 {worst['null_pct']})"}
