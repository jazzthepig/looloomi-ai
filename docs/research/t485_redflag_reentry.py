"""T-485 —— 深跌之后,「200 日线下不开新多」这道红旗挡掉的是风险,还是第一段回升?(只读检验)

问题 0(写在最前,不改):
  0a 落在 ③ 敞口层与 ⓪ 的交界 —— 本卡只回答「现行这道门在这种状态下的账户口径代价」,不产生新信号、不进名册。
  0b 读的是反射(价格相对均线),不是因 —— 所以它最多是 pod 的执行细节,不是来源。
  0c 不挑规则机器:被检验的是一条**已经裁定**的规则(12-01 红旗线);对照臂只有一条(50 日均线)、事先写死、不扫参数。

口径(写死,跑之前定的):
  段 = 收盘相对 200 日均线 ≤ −30% 的第一天开一段;此前 180 天内没有开过段(写死,不调)。
  五条回场规则:(a) 站回 200 日线(现行红旗)/ (b) D1 清单回到持有(生产 weekly_structure + 稳定币 30 日转正)/
  (c) 站上 50 日均线(唯一一条 ≤ 60 天的对照臂)/ (d) 吸筹清单 ≥ 5/8(生产 dossier_context.checklists)/
  (e) 开段日起一直持有。
  账户 = 开段日起在现金;某规则触发后按当日收盘进场、持有 1 单位;之后不再动。
  零信号对照 = 同一段内「最低收盘日之后」随机进场日 500 次(apparatus.random_dates_like → null_distribution → percentile_of)。

只读:不写任何表、不改 src/、不改任何规则;读库只经仓库的 `_read_all`(SUPABASE_URL / SUPABASE_KEY 环境变量)。
"""
from __future__ import annotations

import asyncio
import bisect
import json
import math
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.data.evaluation.apparatus import (  # noqa: E402
    long_return, null_distribution, percentile_of, random_dates_like,
)
from src.data.evaluation.house_rules import luw_le, underwater  # noqa: E402
from src.data.execution import dossier_context  # noqa: E402

# ── HOUSE_RULES(研究前三问 + 用了哪些规则、改了哪一条)────────────────────────────────────────
HOUSE_RULES = {
    "layer": "③ 敞口层与 ⓪ 的交界 —— 只算「现行这道门在深跌状态下的账户口径代价」;不开新仓、不做空、"
             "不改任何生产表、不改 src/、不新增 pod;结论交 Jazz",
    "ruler": "逐段 × 五条规则:进场日 / 进场价 / 错过的第一段 / 进场后最大回撤 / 开段日起 180 与 365 天账户收益 / "
             "回本天数(house_rules.underwater 的水下天数);外加同段随机进场日 500 次的分位(apparatus)",
    "uses": ["CYCLE"],
    "rulings": {
        "① 只做多现货": "碰到但不改:五条规则全是多头进场路径(测试的是「什么时候可以重新进场」),本卡不开新仓、不做空",
        "条件 = 盯不是单": "碰到但不改:D1 清单与吸筹清单在生产里是「开始盯」;本卡把它们当回场条件来量代价,"
                           "只是回放,不是下单,⓪ 仍是动手的那一层",
        "空单是票、要 ⓪ 签名": "没碰:这本账没有空头腿",
        "不提前止盈": "没碰:账本没有出场 / 止盈规则(进场后一直持有到数据末)",
        "200 日线是红旗线": "碰到但不改:被检验的 (a) 就是现行红旗(只挡、不开新多);50 日均线只作对照臂、不当机会线",
    },
    "varies": {
        "200 日均线的口径": "S-485:生产 dist_200 算在①面板 NAV 上,本卡算在标的自己的收盘上(卡上原文「线约 70,400」);"
                            "生产口径(200 日窗口、≥ 180 点)与「最近 200 个观测」两种都算,差多少在报告里报",
        "稳定币条件": "S-485:卡上写「D1 清单回到持有 = 周线结构修好 且 稳定币 30 日转正」;稳定币数据从 2019-01-01 起,"
                      "没有数据的段单列「只有结构」,不拿别的段的条件顶替",
        "吸筹清单": "S-485:用生产 dossier_context.checklists 的吸筹八条原定义(没有调过),逐项 yes / no / unreadable;"
                    "unreadable 不当 no",
    },
    "lookbacks": {
        "ma_200_red_flag": (200, "veto"),
        "ma_50_control": (50, "enter"),
        "weekly_sma_10w": (70, "veto"),
        "stable_supply_30d": (30, "veto"),
    },
}

# ── 口径常量(写死) ──────────────────────────────────────────────────────────────────────────
SEG_DIST = -0.30            # 收盘相对 200 日均线 ≤ −30% ⇒ 开一段
SEG_COOLDOWN_D = 180        # 此前 180 天内没有开过段
MA200_D, MA50_D = 200, 50
H180, H365 = 180, 365
N_NULL = 500                # 随机进场日 500 次
SEED = 485
ACC_YES = 5                 # 吸筹清单 ≥ 5 / 8
LOOKBACK_D = 110            # dossier_context.LOOKBACK_D:build() 读 110 天窗口

OUT_DIR = Path("/Volumes/CometCloudAI/cometcloud-local/research/t485")
CACHE_DIR = OUT_DIR / "cache"
RESULTS_REPO = ROOT / "docs" / "research" / "T-485_redflag_reentry_results.json"
REPORT_REPO = ROOT / "docs" / "research" / "T-485_redflag_reentry.md"

MACRO_NEEDED = ("btc_mvrv", "btc_hash_30d", "ust_2y", "hy_oas",
                "btc_etf_net_flow_usd", "btc_coinbase_premium")
STATE_NEEDED = ("stable_supply_30d", "funding_7d_ann_binance")

RULES = ("a_200d", "b_d1", "c_50d", "d_accum", "e_hold")
RULE_LABEL = {
    "a_200d": "(a) 站回 200 日线(现行红旗)",
    "b_d1": "(b) D1 清单回到持有(周线结构 [+ 稳定币 30 日转正])",
    "c_50d": "(c) 站上 50 日均线(对照臂)",
    "d_accum": "(d) 吸筹清单 ≥ 5/8",
    "e_hold": "(e) 开段日起一直持有",
}

PRE_REGISTERED = """\
## 判据(算之前写下的 —— 写于 2026-12-09,跑之前;数字出来后不改)

- **J1(对照臂胜)**:(c) 的「开段日起 365 天账户收益」中位数 > (a) 的中位数,**且** (c) 的「进场后最大回撤」中位数
  不比 (a) 差 10 个百分点以上(即中位回撤 (c) ≥ 中位回撤 (a) − 10pp)。
- **J2(红旗比随机更差)**:(a) 相对「同段随机进场日」的分位中位 < 0.5 —— 深跌之后站回 200 日线进场,
  比在同一段里随便挑一天进场还差(分位越低越差)。分位用「开段日起 365 天账户收益」;
  数据不足 365 天的段改用 180 天口径并单列标注。
- **J3(假突破成本)**:(c) 进场之后又创段内新低(收盘跌破该段最低收盘)的段数 ÷ 总段数。

段数预计 5–8 ⇒ 中位只是摘要,**逐段列表是主产物**;本卡不改任何规则、不外推成新信号,结论交 Jazz。
"""


# ── 小工具 ──────────────────────────────────────────────────────────────────────────────────
def _d(s: str) -> date:
    return date.fromisoformat(str(s)[:10])


def _pct(x, digits: int = 1) -> str:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "—"
    return f"{x * 100:.{digits}f}%"


def _num(x, digits: int = 2) -> str:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "—"
    return f"{x:,.{digits}f}"


def _series(rows, dkey: str, vkey: str) -> dict:
    out: dict[str, float] = {}
    for r in rows:
        d = str(r.get(dkey) or "")[:10]
        v = r.get(vkey)
        if not d or v is None:
            continue
        try:
            out[d] = float(v)
        except (TypeError, ValueError):
            continue
    return out


class Rows:
    """按日排序的行集合,用来切 110 天窗口(bisect,不做全表扫描)。"""

    def __init__(self, rows, dkey: str = "d"):
        self.rows = sorted(rows, key=lambda r: str(r.get(dkey) or "")[:10])
        self.dates = [str(r.get(dkey) or "")[:10] for r in self.rows]

    def window(self, d: str, days: int = LOOKBACK_D) -> list:
        lo = (_d(d) - timedelta(days=days)).isoformat()
        i = bisect.bisect_left(self.dates, lo)
        j = bisect.bisect_right(self.dates, str(d)[:10])
        return self.rows[i:j]


# ── 取数(只读,经仓库的 _read_all) ─────────────────────────────────────────────────────────
async def _fetch() -> dict:
    from src.data.style.header import _read_all
    out: dict = {}
    out["btc_macro"] = await _read_all("macro_daily", {"select": "d,value", "series": "eq.btc_price_usd",
                                                        "order": "d.asc"})
    out["macro"] = await _read_all("macro_daily", {"select": "d,series,value",
                                                    "series": f"in.({','.join(MACRO_NEEDED)})",
                                                    "order": "d.asc,series.asc"})
    out["state"] = await _read_all("state_daily", {"select": "d,feature,value", "entity": "eq.panel",
                                                   "feature": f"in.({','.join(STATE_NEEDED)})",
                                                   "order": "d.asc,feature.asc"})
    for sym in ("BTC", "ETH"):
        out[f"ohlcv_{sym}"] = await _read_all("ohlcv_daily", {"select": "trade_date,close", "symbol": f"eq.{sym}",
                                                             "source": "eq.binance_hist", "order": "trade_date.asc"})
    return out


def load_data() -> dict:
    """缓存优先:Mac 数据根 research/t485/cache/ 下有原始行就直接用,否则去库里读一次并落盘。"""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    raw: dict = {}
    for key in ("btc_macro", "macro", "state", "ohlcv_BTC", "ohlcv_ETH"):
        p = CACHE_DIR / f"{key}.json"
        if p.exists():
            raw[key] = json.loads(p.read_text(encoding="utf-8"))
        else:
            raw[key] = None
    if any(v is None for v in raw.values()):
        got = asyncio.run(_fetch())
        for k, v in got.items():
            raw[k] = v
            (CACHE_DIR / f"{k}.json").write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
    return raw


# ── 均线 / 段 ────────────────────────────────────────────────────────────────────────────
def ma_obs(closes: dict, dates: list, n: int) -> dict:
    """最近 n 个观测的均值(200 日均线 = 最近 200 根日线)。不足 n 根 ⇒ 没有值。"""
    out: dict[str, float] = {}
    vals = [closes[d] for d in dates]
    run = 0.0
    for i, d in enumerate(dates):
        run += vals[i]
        if i + 1 >= n:
            out[d] = sum(vals[i + 1 - n:i + 1]) / n
    return out


def ma_days(closes: dict, dates: list, n: int, min_pts: int = 180) -> dict:
    """生产口径:窗口 = (d − n 日, d] 内的点,窗口内 ≥ min_pts 个点才有值(生产 dist_200 的做法)。"""
    out: dict[str, float] = {}
    for d in dates:
        lo = (_d(d) - timedelta(days=n)).isoformat()
        pts = [closes[x] for x in dates if lo < x <= d]
        if len(pts) >= min_pts:
            out[d] = sum(pts) / len(pts)
    return out


def find_segments(dates: list, closes: dict, ma: dict, thresh: float = SEG_DIST,
                  cooldown: int = SEG_COOLDOWN_D) -> list:
    """段:连续满足「收盘相对 200 日均线 ≤ −30%」的一段;开段日 = 满足的第一天;
    此前 cooldown 天内开过段 ⇒ 不再开新段(写死)。返回 [{start, last}]。"""
    segs: list = []
    in_run = False
    run_seg = None
    last_start = None
    for d in dates:
        m = ma.get(d)
        dist = (closes[d] / m - 1.0) if m else None
        if dist is not None and dist <= thresh:
            if not in_run:
                in_run = True
                run_seg = None
                if last_start is None or (_d(d) - _d(last_start)).days > cooldown:
                    run_seg = {"start": d, "last": d}
                    segs.append(run_seg)
                    last_start = d
            if run_seg is not None:
                run_seg["last"] = d
        else:
            in_run, run_seg = False, None
    return segs


# ── 账户口径 ──────────────────────────────────────────────────────────────────────────────
def close_at_or_before(dates: list, closes: dict, target: str):
    i = bisect.bisect_right(dates, str(target)[:10]) - 1
    if i < 0:
        return None, None
    return dates[i], closes[dates[i]]


def account_return(closes: dict, entry: str | None, target: str, entry_price) -> float | None:
    """开段日起到 target 的账户收益:进场前持现金(收益 0),进场后 = 收盘(target)/进场价 − 1。"""
    if target is None:
        return None
    if entry is None or entry > target:
        return 0.0
    r = long_return(entry_price, closes.get(target))
    return r


def max_dd_after(closes: dict, dates: list, entry: str, entry_price: float) -> float:
    """进场之后的最大回撤(收盘口径):min(收盘/进场价 − 1),进场当日算在内。"""
    i = bisect.bisect_left(dates, entry)
    worst = 0.0
    for d in dates[i:]:
        r = closes[d] / entry_price - 1.0
        if r < worst:
            worst = r
    return worst


def nav_curve(dates: list, closes: dict, seg_start: str, entry: str | None, entry_price) -> list:
    """账户净值曲线:进场前 = 1.0(持现金),进场后 = 收盘/进场价。"""
    pts = []
    for d in dates:
        if d < seg_start:
            continue
        if entry is None or d < entry:
            pts.append((d, 1.0))
        else:
            pts.append((d, closes[d] / entry_price))
    return pts


def first_recover(dates: list, closes: dict, level: float, frm: str) -> int | None:
    """从 frm 的**次日**起,第一次收盘 ≥ level 的天数(0 = 次日即达标);到数据末都没到 ⇒ None。

    (从 frm 当天起算会永远得 0 —— 进场当天收盘就等于进场价,自己打自己。)"""
    i = bisect.bisect_left(dates, frm) + 1
    for k in range(i, len(dates)):
        if closes[dates[k]] >= level:
            return (_d(dates[k]) - _d(frm)).days
    return None


# ── 主流程 ────────────────────────────────────────────────────────────────────────────────
def analyse(asset: str, closes: dict, sunday_closes: list, state: Rows, macro: Rows,
            mvrv: dict, source: str, weekly_from: str | None = None) -> dict:
    dates = sorted(closes)
    ma200 = ma_obs(closes, dates, MA200_D)
    ma200_days = ma_days(closes, dates, MA200_D)
    ma50 = ma_obs(closes, dates, MA50_D)
    data_end = dates[-1]

    segs = find_segments(dates, closes, ma200)
    out_segs = []
    for i, seg in enumerate(segs):
        sd, ld = seg["start"], seg["last"]
        seg_dates = dates[bisect.bisect_left(dates, sd):bisect.bisect_left(dates, ld) + 1]
        trough_d = min(seg_dates, key=lambda x: closes[x])
        trough_px = closes[trough_d]
        start_px = closes[sd]
        m = mvrv.get(sd) if mvrv else None
        if m is None and mvrv:
            m = mvrv[max(k for k in mvrv if k <= sd)] if any(k <= sd for k in mvrv) else None

        # ── 五条规则的进场日 ──
        entry: dict = {}
        entry["e_hold"] = sd
        for k, d in enumerate(dates):
            if d < sd:
                continue
            if d in ma200 and closes[d] >= ma200[d]:
                entry["a_200d"] = d
                break
        for d in dates:
            if d < sd:
                continue
            if d in ma50 and closes[d] >= ma50[d]:
                entry["c_50d"] = d
                break
        # (b) / (d):生产 dossier_context
        b_fire, b_mode, b_detail = None, "none", ""
        d_fire, d_detail = None, ""
        d_maybe, d_unreadable = None, []
        for d in dates:
            if d < sd:
                continue
            ctx = dossier_context.build(d, state.window(d), macro.window(d), sunday_closes)
            wd = ctx.get("weekly_down")
            ss = ctx.get("stable_supply_30d")
            if b_fire is None and wd is False:
                if ss is None:
                    b_fire, b_mode, b_detail = d, "structure_only", "本段无稳定币数据 ⇒ 只用周线结构"
                elif ss > 0:
                    b_fire, b_mode, b_detail = d, "full", f"周线结构修好 + 稳定币 30 日转正({ss:+.4f})"
            acc = (ctx.get("checklists") or {}).get("accumulation") or {}
            yes_n, unread_n = int(acc.get("yes", 0)), int(acc.get("unreadable", 0))
            if d_fire is None and yes_n >= ACC_YES:
                d_fire = d
                items = acc.get("items") or {}
                d_unreadable = sorted(k for k, v in items.items() if v == "unreadable")
                d_detail = (f"吸筹 {yes_n}/8 yes,{unread_n} 项读不到"
                            + (f"({'、'.join(d_unreadable)})" if d_unreadable else ""))
            elif d_fire is None and d_maybe is None and yes_n + unread_n >= ACC_YES:
                # 读不到的项若都算 yes 也够线 ⇒ 「未触发」不可判定(不是真的 no)
                d_maybe = d
            if b_fire is not None and d_fire is not None:
                break
        entry["b_d1"] = b_fire
        entry["d_accum"] = d_fire
        # 覆盖度:(b) 的周线结构要 10 根周日收盘才有 —— 段开在数据起点之前 ⇒ 这段 (b) 不可重建
        b_recon = bool(weekly_from) and sd >= weekly_from
        b_note = ("" if b_recon else
                  f"周线结构数据从 {weekly_from} 起(需 10 根周日收盘)⇒ 本段 (b) **不可重建**,"
                  f"其进场日 = 数据起点、不是信号")

        # ── 每条规则的账户口径 ──
        rows = []
        for r in RULES:
            ed = entry.get(r)
            if ed is None:
                rows.append({"rule": r, "entry_date": None, "entry_price": None, "missed_first": None,
                             "max_dd": None, "ret_180": None, "ret_365": None, "luw": None,
                             "luw_censored": None, "recover_to_start": None, "nav_payback": None,
                             "new_low_after": None})
                continue
            ep = closes[ed]
            j = bisect.bisect_left(dates, ed)
            trough_to_entry = min(closes[x] for x in dates[bisect.bisect_left(dates, sd):j + 1])
            missed = ep / trough_to_entry - 1.0
            dd = max_dd_after(closes, dates, ed, ep)
            t180 = (sd_date := _d(sd) + timedelta(days=H180)).isoformat()
            t365 = (_d(sd) + timedelta(days=H365)).isoformat()
            d180, c180 = close_at_or_before(dates, closes, t180)
            d365, c365 = close_at_or_before(dates, closes, t365)
            r180 = account_return(closes, ed, d180, ep) if d180 else None
            r365 = account_return(closes, ed, d365, ep) if d365 else None
            pts = nav_curve(dates, closes, sd, ed, ep)
            uw = underwater(pts)
            payback = first_recover(dates, closes, ep, ed)       # 进场 → 收盘回到进场价(= 净值回到 1.0)
            payback_start = first_recover(dates, closes, ep, sd)  # 开段日 → 净值回到 1.0(卡上的「回到开段日净值」)
            rec_start = first_recover(dates, closes, start_px, sd)
            after = dates[j:]
            new_low = any(closes[x] < trough_px for x in after)
            rows.append({"rule": r, "entry_date": ed, "entry_price": round(ep, 2),
                         "missed_first": round(missed, 4), "max_dd": round(dd, 4),
                         "ret_180": None if r180 is None else round(r180, 4),
                         "ret_365": None if r365 is None else round(r365, 4),
                         "luw": uw["days"], "luw_censored": uw["censored_from"],
                         "recover_to_start": rec_start, "nav_payback": payback,
                         "payback_from_start": payback_start,
                         "new_low_after": new_low})

        # ── 随机进场日对照 ──
        pool = [x for x in seg_dates if x > trough_d]
        horizon, hlabel = None, None
        for h, tag in ((H365, "365"), (H180, "180")):
            tgt = (_d(sd) + timedelta(days=h)).isoformat()
            if close_at_or_before(dates, closes, tgt)[0] is not None:
                horizon, hlabel = tgt, tag
                break
        ctrl = {"pool_n": len(pool), "horizon": hlabel, "rules": {}}
        if pool and horizon:
            for r in RULES:
                ed = entry.get(r)
                if ed is None:
                    ctrl["rules"][r] = {"pct_ret": None, "pct_dd": None, "null_ret": None, "note": "本规则未触发"}
                    continue
                ep = closes[ed]
                actual_ret = account_return(closes, ed, close_at_or_before(dates, closes, horizon)[0], ep)
                actual_dd = max_dd_after(closes, dates, ed, ep)

                def _fn(rng, _ed=ed, _horizon=horizon, _ep=ep):
                    (_k, rd) = random_dates_like([("seg", sd)], {"seg": pool}, rng)[0]
                    if rd is None:
                        return float("nan")
                    return account_return(closes, rd, close_at_or_before(dates, closes, _horizon)[0], closes[rd])

                def _fn_dd(rng, _ed=ed, _ep=ep):
                    (_k, rd) = random_dates_like([("seg", sd)], {"seg": pool}, rng)[0]
                    if rd is None:
                        return float("nan")
                    return max_dd_after(closes, dates, rd, closes[rd])

                try:
                    null = null_distribution(_fn, N_NULL, SEED + i, actual_ret)
                    pct_r = percentile_of(actual_ret, null)
                except Exception as ex:                                   # noqa: BLE001 —— NoOpNull 等
                    null, pct_r = None, None
                    note = f"零分布不可用:{type(ex).__name__}"
                else:
                    note = ""
                try:
                    null_dd = null_distribution(_fn_dd, N_NULL, SEED + 1000 + i, actual_dd)
                    pct_d = percentile_of(actual_dd, null_dd)
                except Exception as ex:                                   # noqa: BLE001
                    null_dd, pct_d = None, None
                    note = (note + " | " if note else "") + f"回撤零分布不可用:{type(ex).__name__}"
                ctrl["rules"][r] = {"pct_ret": pct_r, "pct_dd": pct_d,
                                    "actual_ret": actual_ret, "actual_dd": actual_dd, "note": note}
        out_segs.append({
            "asset": asset, "source": source, "seg_no": i + 1,
            "start": sd, "end": ld, "start_px": round(start_px, 2),
            "dist_200_at_start": round(start_px / ma200[sd] - 1.0, 4) if sd in ma200 else None,
            "trough_date": trough_d, "trough_px": round(trough_px, 2),
            "trough_from_start": round(trough_px / start_px - 1.0, 4),
            "mvrv_at_start": m, "mvrv_date": (max(k for k in mvrv if k <= sd) if mvrv and any(k <= sd for k in mvrv) else None),
            "b_mode": b_mode, "b_detail": b_detail, "d_detail": d_detail,
            "b_recon": b_recon, "b_note": b_note, "d_maybe": d_maybe, "d_unreadable": d_unreadable,
            "rows": rows, "control": ctrl,
        })
    return {"asset": asset, "source": source, "n_days": len(dates), "first": dates[0], "last": data_end,
            "ma200_at_end": round(ma200[data_end], 2) if data_end in ma200 else None,
            "ma200_days_at_end": round(ma200_days[data_end], 2) if data_end in ma200_days else None,
            "close_at_end": round(closes[data_end], 2), "segments": out_segs}


def _median(xs):
    v = sorted(x for x in xs if x is not None)
    if not v:
        return None
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2.0


def run() -> dict:
    raw = load_data()
    btc_macro = _series(raw["btc_macro"], "d", "value")
    macro_rows = raw["macro"]
    macro_map = {}
    for r in macro_rows:
        macro_map.setdefault(r["series"], {})[str(r["d"])[:10]] = r["value"]
    mvrv = {k: v for k, v in macro_map.get("btc_mvrv", {}).items() if v is not None}
    state = Rows(raw["state"])
    macro = Rows(macro_rows)
    btc_bin = _series(raw["ohlcv_BTC"], "trade_date", "close")
    eth_bin = _series(raw["ohlcv_ETH"], "trade_date", "close")

    # BTC 周日收盘(生产 weekly_structure 的输入)
    sunday = [(d, px) for d, px in sorted(btc_bin.items()) if _d(d).weekday() == 6]
    # 周线结构要 10 根周日收盘才有 ⇒ 第一个可算日(= 第 10 个周日);段开在它之前 ⇒ (b) 不可重建
    weekly_from = sunday[9][0] if len(sunday) >= 10 else None

    # 两源逐日差(BTC:macro_daily vs binance_hist)
    common = sorted(set(btc_macro) & set(btc_bin))
    diffs = [(d, btc_macro[d] / btc_bin[d] - 1.0) for d in common]
    ad = sorted(abs(x) for _, x in diffs)
    overlap = {
        "n_common_days": len(common), "first": common[0] if common else None, "last": common[-1] if common else None,
        "median_diff": round(_median([x for _, x in diffs]), 6) if diffs else None,
        "mean_abs_diff": round(sum(ad) / len(ad), 6) if ad else None,
        "p95_abs_diff": round(ad[int(0.95 * (len(ad) - 1))], 6) if ad else None,
        "max_abs_diff": round(ad[-1], 6) if ad else None,
        "n_gt_1pct": sum(1 for x in ad if x > 0.01), "n_gt_0_5pct": sum(1 for x in ad if x > 0.005),
        "last_macro": btc_macro.get(common[-1]) if common else None,
        "last_binance": btc_bin.get(common[-1]) if common else None,
        "worst_days": sorted(diffs, key=lambda kv: -abs(kv[1]))[:5],
    }

    res = {
        "card": "T-485", "generated_at": date.today().isoformat(),
        "pre_registered": PRE_REGISTERED,
        "segments_def": {"dist": SEG_DIST, "cooldown_d": SEG_COOLDOWN_D, "ma200": MA200_D, "ma50": MA50_D,
                         "h180": H180, "h365": H365, "n_null": N_NULL, "seed": SEED},
        "overlap_btc_two_sources": overlap,
        "assets": [],
    }
    res["assets"].append(analyse("BTC", btc_macro, sunday, state, macro, mvrv, "macro_daily.btc_price_usd", weekly_from))
    res["assets"].append(analyse("BTC", btc_bin, sunday, state, macro, mvrv, "ohlcv_daily binance_hist", weekly_from))
    res["assets"].append(analyse("ETH", eth_bin, sunday, state, macro, {}, "ohlcv_daily binance_hist", weekly_from))
    res["weekly_from"] = weekly_from

    # ── 判据判定 ──
    def all_rows(asset_filter):
        out = []
        for a in res["assets"]:
            if asset_filter and a["asset"] != asset_filter:
                continue
            for s in a["segments"]:
                for r in s["rows"]:
                    out.append((a, s, r))
        return out

    primary = res["assets"][0]["segments"]          # BTC 主源(macro)
    def pick(rule, key):
        return [r[key] for s in primary for r in s["rows"] if r["rule"] == rule]

    j1a = _median(pick("c_50d", "ret_365"))
    j1b = _median(pick("a_200d", "ret_365"))
    j1c = _median(pick("c_50d", "max_dd"))
    j1d = _median(pick("a_200d", "max_dd"))
    j1 = (j1a is not None and j1b is not None and j1c is not None and j1d is not None
          and j1a > j1b and j1c >= j1d - 0.10)
    pcts = [s["control"]["rules"]["a_200d"]["pct_ret"] for s in primary
            if s["control"]["rules"].get("a_200d") and s["control"]["rules"]["a_200d"].get("pct_ret") is not None]
    j2 = (_median(pcts) is not None and _median(pcts) < 0.5) if pcts else None
    newlow = [s for s in primary
              if next((r for r in s["rows"] if r["rule"] == "c_50d"), {}).get("new_low_after")]
    j3 = len(newlow) / len(primary) if primary else None
    res["judgments"] = {
        "J1": {"verdict": bool(j1), "median_ret365_c": j1a, "median_ret365_a": j1b,
               "median_dd_c": j1c, "median_dd_a": j1d, "note": "(c) 365 天中位 > (a) 且 (c) 回撤中位不比 (a) 差 10pp 以上"},
        "J2": {"verdict": j2, "median_pct_a": _median(pcts), "n_segments_with_pct": len(pcts),
               "note": "(a) 相对随机进场日的 365 天账户收益分位中位 < 0.5"},
        "J3": {"verdict": j3, "n_new_low": len(newlow), "n_segments": len(primary),
               "note": "(c) 进场后又创段内新低的段数 ÷ 总段数"},
    }
    return res


# ── 报告 ──────────────────────────────────────────────────────────────────────────────────
def write_report(res: dict) -> None:
    L: list[str] = []
    L.append("# T-485 · 深跌之后,「200 日线下不开新多」挡掉的是风险,还是第一段回升?")
    L.append("")
    L.append(f"> 只读检验 · 卡 T-485 · 跑于 {res['generated_at']} · 不改任何规则、不写任何表")
    L.append("")
    L.append(PRE_REGISTERED)
    L.append("")
    L.append("## 问题 0(先于任何结论)")
    L.append("")
    L.append("- **0a 落在哪一层**:③ 敞口层与 ⓪ 的交界。这本账只回答「现行这道门在这种状态下的账户口径代价」,"
             "不产生新信号、不进名册、不改任何规则 —— 结论交 Jazz。")
    L.append("- **0b 读因还是读反射**:读的是**反射**(价格相对均线)。均线是波前过后的痕迹,不是因;"
             "所以它最多是 pod 的执行细节,不是来源 —— 本卡的产出只能是「这道门的代价是多少」,不能是「怎么改门」。")
    L.append("- **0c 是不是传统资管的老路**:不是。它不做资产类别分桶、不做风险平价、不做门控加杠杆、"
             "不用回测挑规则机器 —— 被检验的是一条**已经裁定**的规则,对照臂只一条且事先写死。")
    L.append("")
    ov = res["overlap_btc_two_sources"]
    L.append("## ① 数据与口径")
    L.append("")
    L.append(f"- **BTC 两源重叠逐日差**(先报):macro_daily.btc_price_usd vs ohlcv_daily(binance_hist),"
             f"共同 {ov['n_common_days']} 天({ov['first']} → {ov['last']})。"
             f"中位差 {_pct(ov['median_diff'], 3)},平均绝对差 {_pct(ov['mean_abs_diff'], 3)},"
             f"p95 绝对差 {_pct(ov['p95_abs_diff'], 2)},最大绝对差 {_pct(ov['max_abs_diff'], 2)};"
             f"|差| > 0.5% 的天数 {ov['n_gt_0_5pct']},> 1% 的天数 {ov['n_gt_1pct']}。")
    if ov["worst_days"]:
        L.append(f"- 差最大的几天:" + "; ".join(f"{d} {_pct(v, 2)}" for d, v in ov["worst_days"]))
    L.append("- **BTC 主源 = macro_daily.btc_price_usd**(2011-01-01 起,单条连续序列,不做拼接);"
             "binance_hist 作交叉核对(重叠段逐日差 + 各自的段列表)。**ETH 只有 binance_hist**(2017-08-17 起)。")
    L.append("- **200 日均线两种口径都算**:「最近 200 根日线」与生产口径(200 日窗口、≥ 180 点)。"
             "主结果用前者;差异在下面报。")
    L.append("- **段的定义(写死)**:收盘相对 200 日均线 ≤ −30% 的第一天开一段;此前 180 天内没有开过段。")
    L.append("- **账户**:开段日起在现金;规则触发当日按收盘进场、持有 1 单位;之后不动(无出场、无止盈)。")
    L.append("- **回本时间**:用生产 `house_rules.underwater` 的水下天数(账户净值曲线:进场前 1.0,进场后 收盘/进场价)。")
    L.append("- **随机进场日对照**:同一段内「最低收盘日之后」的合格日,`apparatus.random_dates_like` 抽 500 次 → "
             "`null_distribution` → `percentile_of`。")
    L.append(f"- **(b) 的周线结构数据从 {res.get('weekly_from')} 起**(要 10 根周日收盘;周日收盘取自 binance_hist,"
             f"2017-08-17 起)⇒ 段开在这之前的,(b) **不可重建**:它那天的「进场日」= 数据起点、不是信号。")
    L.append("- **(d) 的「未触发」有时不是真的 no**:读不到的项若都算 yes 也够 5/8 ⇒ 标「不可判定」并给最早可能触发日。")
    L.append("")
    L.append("| 资产 | 源 | 天数 | 区间 | 末日收盘 | 末日 200 日均线(最近200根) | 末日 200 日均线(生产口径) |")
    L.append("|---|---|---|---|---|---|---|")
    for a in res["assets"]:
        L.append(f"| {a['asset']} | {a['source']} | {a['n_days']} | {a['first']} → {a['last']} | "
                 f"{_num(a['close_at_end'])} | {_num(a['ma200_at_end'])} | {_num(a['ma200_days_at_end'])} |")
    L.append("")
    L.append("## ② 段列表")
    L.append("")
    for a in res["assets"]:
        L.append(f"### {a['asset']} · {a['source']}")
        L.append("")
        if not a["segments"]:
            L.append("- (无段)")
            L.append("")
            continue
        L.append("| 段 | 开段日 | 段末 | 开段收盘 | 开段相对 200 日线 | 段内最低收盘(日期) | 自开段跌到最低 | MVRV(开段) | 价格回到开段日收盘(天) |")
        L.append("|---|---|---|---|---|---|---|---|---|")
        for s in a["segments"]:
            mv = _num(s["mvrv_at_start"], 3) if s["mvrv_at_start"] is not None else "—(无该序列)"
            rs = next((r["recover_to_start"] for r in s["rows"] if r["recover_to_start"] is not None), None)
            L.append(f"| {s['seg_no']} | {s['start']} | {s['end']} | {_num(s['start_px'])} | "
                     f"{_pct(s['dist_200_at_start'])} | {_num(s['trough_px'])}({s['trough_date']}) | "
                     f"{_pct(s['trough_from_start'])} | {mv} | {rs if rs is not None else '未回到'} |")
        L.append("")
    L.append("## ③ 逐段 × 五条规则")
    L.append("")
    L.append("列:进场日 / 进场价 · 错过的第一段(段内最低收盘 → 进场价)· 进场后最大回撤 · "
             "开段日起 180 与 365 天账户收益 · 回本天数(进场 → 净值回到 1.0 = 收盘回到进场价)/ "
             "回本天数(开段日 → 净值回到 1.0;卡上的「回到开段日净值」)· 最长水下(`house_rules.underwater`;"
             "括号内 = 末段起点,该段到数据末仍在水下)· 随机进场日分位(365 天账户收益 / 进场后回撤)")
    L.append("")
    for a in res["assets"]:
        if not a["segments"]:
            continue
        L.append(f"### {a['asset']} · {a['source']}")
        L.append("")
        L.append("| 段 | 规则 | 进场日 | 进场价 | 错过的第一段 | 进场后最大回撤 | 180 天 | 365 天 | 回本(进场→1.0) | 回本(开段→1.0) | 最长水下 | 随机分位(收益/回撤) |")
        L.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
        for s in a["segments"]:
            for r in s["rows"]:
                ctrl = s["control"]["rules"].get(r["rule"], {})
                pct = (f"{_num(ctrl.get('pct_ret'), 3)} / {_num(ctrl.get('pct_dd'), 3)}"
                       if ctrl.get("pct_ret") is not None or ctrl.get("pct_dd") is not None else "—")
                luw = "—" if r["luw"] is None else f"{r['luw']}" + (f"(末段起 {r['luw_censored']})" if r["luw_censored"] else "")
                pb_e = "—" if r["nav_payback"] is None else str(r["nav_payback"])
                pb_s = "—" if r["payback_from_start"] is None else str(r["payback_from_start"])
                L.append(f"| {s['seg_no']} | {RULE_LABEL[r['rule']]} | {r['entry_date'] or '未触发'} | "
                         f"{_num(r['entry_price'])} | {_pct(r['missed_first'])} | {_pct(r['max_dd'])} | "
                         f"{_pct(r['ret_180'])} | {_pct(r['ret_365'])} | {pb_e} | {pb_s} | {luw} | {pct} |")
        L.append("")
        for s in a["segments"]:
            notes = []
            if s.get("b_note"):
                notes.append(s["b_note"])
            if s["b_mode"] == "structure_only":
                notes.append(f"(b) {s['b_detail']}")
            if s["b_mode"] == "full":
                notes.append(f"(b) {s['b_detail']}")
            if s["d_detail"]:
                notes.append(f"(d) {s['d_detail']}")
            if not s["d_detail"] and s.get("d_maybe"):
                notes.append(f"(d) 未触发,但最早可能触发日 {s['d_maybe']}(读不到的项若都算 yes 也够线)⇒ 「未触发」不可判定")
            if s["control"].get("pool_n") == 0:
                notes.append("随机对照池为空(最低收盘就是段末)⇒ 本段不做分位")
            if notes:
                L.append(f"- 段 {s['seg_no']}:" + "；".join(notes))
        L.append("")
    j = res["judgments"]
    L.append("## ④ 判据判定")
    L.append("")
    L.append(f"- **J1** = {_pct(j['J1']['median_ret365_c'])} (c) vs {_pct(j['J1']['median_ret365_a'])} (a) 365 天中位;"
             f"回撤中位 {_pct(j['J1']['median_dd_c'])} vs {_pct(j['J1']['median_dd_a'])} ⇒ "
             f"**{'成立' if j['J1']['verdict'] else '不成立'}**")
    L.append(f"- **J2** = (a) 的随机分位中位 {_num(j['J2']['median_pct_a'], 3)}(n={j['J2']['n_segments_with_pct']} 段) ⇒ "
             f"**{'成立' if j['J2']['verdict'] else ('不成立' if j['J2']['verdict'] is not None else '不可评')}**")
    L.append(f"- **J3** = {j['J3']['n_new_low']} / {j['J3']['n_segments']} 段 ⇒ "
             f"**{_pct(j['J3']['verdict'])}**")
    L.append("")
    L.append("## ⑤ 限制")
    L.append("")
    L.append("- 段数少 ⇒ 中位只是摘要,逐段列表是主产物;不作统计显著性主张。")
    L.append("- 200 日均线算在标的自己的收盘上;生产的 `dist_200` 算在 ① 面板 NAV 上(口径不同,见 ① 节)。")
    L.append("- (b)/(d) 用生产的 `dossier_context` 时点重建;读不到的项记 unreadable,不当 no;"
             "(d) 的「未触发」若属于「读不到也够线」的情形,已标「不可判定」。")
    L.append("- (b) 的周线结构是 **BTC 级**读数(周日收盘取自 BTC),ETH 的段也用 BTC 的周线结构 —— 与生产 D1 清单同口径。")
    L.append("- 2011 年那段的 200 日均线只有 2011-01-01 起的数据可算 ⇒ 真 MA200 更高 ⇒ 那段的开段日是**上界**(真实可能更早)。")
    L.append("- 收盘价口径,无成交成本、无滑点、无资金费(现货持有);回本天数要**收盘**回到进场价才算数,盘中触达不算。")
    L.append("- 随机对照池只取「段内最低收盘之后、且还在这一段里」的日子:最低收盘落在段末的段没有池子、不做分位。")
    L.append("")
    L.append("## ⑥ 读数(交 Jazz)")
    L.append("")
    prim = res["assets"][0]["segments"]
    L.append(f"主源 BTC(macro_daily)共 {len(prim)} 段。逐规则中位(中位只是摘要,逐段列表才是主产物):")
    L.append("")
    L.append("| 规则 | 中位错过的第一段 | 中位进场后最大回撤 | 中位 365 天账户收益 | 中位回本天数(开段→1.0) | 随机分位中位(收益) |")
    L.append("|---|---|---|---|---|---|")
    for r in RULES:
        rs = [x for s in prim for x in s["rows"] if x["rule"] == r and x["entry_date"]]
        if not rs:
            continue
        pcts = [s["control"]["rules"].get(r, {}).get("pct_ret") for s in prim]
        pcts = [p for p in pcts if p is not None]
        L.append(f"| {RULE_LABEL[r]} | {_pct(_median([x['missed_first'] for x in rs]))} | "
                 f"{_pct(_median([x['max_dd'] for x in rs]))} | {_pct(_median([x['ret_365'] for x in rs]))} | "
                 f"{_median([x['payback_from_start'] for x in rs if x['payback_from_start'] is not None])} | "
                 f"{_num(_median(pcts), 3) if pcts else '—'} |")
    L.append("")
    L.append("- **(a) 这道门挡掉的是风险还是第一段回升**:见 J2 —— (a) 的进场日相对「同段随机进场日」的 365 天收益分位中位"
             f"{_num(j['J2']['median_pct_a'], 3)}(n={j['J2']['n_segments_with_pct']} 段有池子)。分位 < 0.5 ⇒ "
             "深跌之后等红旗撤,比在同一段里随便挑一天进场更差。")
    L.append("- **(c) 对照臂并没有全面更好**:J1 判据(365 天中位更高且回撤中位不比 (a) 差 10pp 以上)"
             f"⇒ **{'成立' if j['J1']['verdict'] else '不成立'}**;J3 假突破成本 = "
             f"{j['J3']['n_new_low']}/{j['J3']['n_segments']} 段 = {_pct(j['J3']['verdict'])}。")
    L.append("- **只读**:不改任何规则、不写任何表、不进名册。结论交 Jazz —— 这是「这道门在这种状态下的账户口径代价」,"
             "不是「怎么改门」。")
    L.append("")
    REPORT_REPO.write_text("\n".join(L) + "\n", encoding="utf-8")
    RESULTS_REPO.write_text(json.dumps(res, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


# ── selftest ─────────────────────────────────────────────────────────────────────────────
def _selftest() -> None:
    print("== T-485 selftest ==")
    ok = True

    # 1) 均线:最近 n 根
    closes = {f"2020-01-{i+1:02d}": 100.0 + i for i in range(10)}
    dates = sorted(closes)
    m = ma_obs(closes, dates, 3)
    assert abs(m["2020-01-03"] - 101.0) < 1e-9, m
    assert "2020-01-02" not in m
    print("  [ok] ma_obs:最近 n 根日线的均值,不足 n 根没有值")

    # 2) 段:开段 / 冷却(真实日历日 —— 冷却判定按日历天算,假日期串无法解析)
    base = date(2015, 1, 1)
    dd = [(base + timedelta(days=i)).isoformat() for i in range(600)]
    ser = {d: 100.0 for d in dd}
    for d in dd[100:150]:
        ser[d] = 60.0
    for d in dd[250:300]:
        ser[d] = 60.0
    ma = {d: 100.0 for d in dd}
    segs = find_segments(dd, ser, ma)
    assert len(segs) == 1, segs
    assert segs[0]["start"] == dd[100] and segs[0]["last"] == dd[149], segs
    print("  [ok] find_segments:开段日 = 首次满足日;180 天冷却期内再触发不开新段")

    # 3) 段:冷却期之后再触发 ⇒ 开新段
    for d in dd[350:400]:
        ser[d] = 60.0
    segs2 = find_segments(dd, ser, ma)
    assert len(segs2) == 2 and segs2[1]["start"] == dd[350], segs2
    print("  [ok] find_segments:冷却期(> 180 天)之外再触发 ⇒ 开新段")

    # 4) 账户口径:进场前持现金 = 0 收益
    c = {"2020-01-01": 100.0, "2020-01-02": 90.0, "2020-01-03": 120.0}
    assert account_return(c, None, "2020-01-03", None) == 0.0
    assert abs(account_return(c, "2020-01-02", "2020-01-03", 90.0) - (120.0 / 90.0 - 1)) < 1e-9
    print("  [ok] account_return:进场前持现金(0),进场后 = 收盘/进场价 − 1")

    # 5) 最大回撤:进场后最低点
    c2 = {"2020-01-01": 100.0, "2020-01-02": 80.0, "2020-01-03": 110.0}
    assert abs(max_dd_after(c2, sorted(c2), "2020-01-01", 100.0) + 0.20) < 1e-9
    print("  [ok] max_dd_after:进场后最大回撤(收盘口径)")

    # 6) 回本:house_rules.underwater / luw_le 都在场
    #    口径(生产实现):水下一段 = 从高点日到第一次回到 ≥ 高点的那天(日历天)
    pts = [("2020-01-01", 1.0), ("2020-01-02", 0.9), ("2020-01-03", 1.1)]
    uw = underwater(pts)
    assert uw["days"] == 2 and uw["censored_from"] is None, uw
    # 末段还在水下 ⇒ censored_from = 该段高点日
    pts2 = pts + [("2020-01-04", 0.8), ("2020-01-05", 0.85)]
    uw2 = underwater(pts2)
    assert uw2["days"] == 2 and uw2["censored_from"] == "2020-01-03", uw2
    print("  [ok] house_rules.underwater:水下天数(高点日→回到高点日)与末段截断标记")

    # 7) HOUSE_RULES:回看窗口申报不得违反周期口径
    from src.data.evaluation.house_rules import lookback_problems
    probs = lookback_problems(HOUSE_RULES["lookbacks"])
    assert not probs, probs
    print("  [ok] HOUSE_RULES.lookbacks:周期口径无冲突")

    # 8) 情景文件:每条 validate() 为空
    sc = ROOT / "docs" / "research" / "scenarios" / "lane-a-T-485.json"
    if sc.exists():
        from src.data.evaluation.scenario_ledger import validate
        d = json.loads(sc.read_text(encoding="utf-8"))
        today = date.today()
        # 入库口径:ingest_repo() 用**文件级 author** 注入每条再 validate(2026-11-12 的坑)
        for e in d.get("entries", []):
            why = validate({**e, "author": d.get("author")}, today)
            assert not why, (e.get("id"), why)
        print(f"  [ok] 情景文件 {sc.name}:{len(d.get('entries', []))} 条 validate() 全空")
    else:
        print("  [--] 情景文件还没写(本轮稍后写)")

    # 9) 合规:脚本与报告里不出现买卖词
    src = Path(__file__).read_text(encoding="utf-8")
    body = src.split("def _selftest", 1)[0] + src.split("def _selftest", 1)[1].split("# ── 报告", 1)[0]
    for w in ("买入", "卖出", "BUY", "SELL", "ACCUMULATE", "AVOID"):
        assert w not in body, f"脚本里出现了买卖词:{w}"
    if REPORT_REPO.exists():
        rep = REPORT_REPO.read_text(encoding="utf-8")
        for w in ("买入", "卖出", "BUY", "SELL", "ACCUMULATE", "AVOID"):
            assert w not in rep, f"报告里出现了买卖词:{w}"
    print("  [ok] 合规:无买卖词")

    # 10) 生产件在场
    for mod in ("src.data.evaluation.apparatus", "src.data.evaluation.house_rules",
                "src.data.execution.dossier_context"):
        __import__(mod)
    assert hasattr(dossier_context, "weekly_structure") and hasattr(dossier_context, "checklists")
    print("  [ok] 生产件:apparatus / house_rules / dossier_context")

    if not ok:
        raise SystemExit(1)
    print("== selftest 通过 ==")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "--selftest"
    if cmd == "--selftest":
        _selftest()
    else:
        res = run()
        write_report(res)
        print("段数(BTC macro / BTC binance / ETH):",
              [len(a["segments"]) for a in res["assets"]])
        print("判据:", json.dumps({k: v.get("verdict") for k, v in res["judgments"].items()}, ensure_ascii=False))
        print("报告:", REPORT_REPO)
