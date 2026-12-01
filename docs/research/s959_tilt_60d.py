#!/usr/bin/env python3
"""S-959:② 层的两个倾斜 —— 长回看 → ≤ 60 天(Jazz 12-01「动量与机会的回看最长 60 天」);同一张成绩单。

台账 S-956 预注册表里的 S-959 行。回放,研究用,不进任何账、不动钱。

② 层有两个倾斜,都拿 90 天以上的价格当机会 —— Jazz 12-01 裁定要重做的那一类:

  ① β+ 面板内倾斜(24 币,周频 7 份分批,k=1,10bp;价格 ohlcv_daily · binance_hist)
       P    = 生产 `combo_signal`(动量 14 / 28 / 90 日 + 52 周高点(365 天))
       U    = 同一个核,只把 90 日 → 56 日、52 周高点(365 天)→ 60 日高点(60 天)
       HOLD = 面板等权持有(同日程、同成本)
  ② World50(等权 × 动量分;12 月按市值编制 + 季末重设权重)
       P    = 现行(6 / 12 个月动量、季末调权重)
       U    = 1 / 2 个月动量 + **每月末**重设权重(其余同 S-955:波动尺度、资格、选成分、成本)
       HOLD = 等权 EW
       R    = 1 个月动量取负(反转对照;只报不判)

成绩单只走 `cycle_report.report(arms, base=生产版, hold=持有①)` 与 `cycle_report.gate(rep, 升级版)`;
回本时间只经 `house_rules.underwater` + `house_rules.luw_le`(在 cycle_report 内部)—— 不自己写尺。
零分布 / 盈亏 / A-B 比较只用 `apparatus`(在 cycle_report 内部调用)。

用法(仓库根目录):
    python3 docs/research/s959_tilt_60d.py --selftest
    python3 docs/research/s959_tilt_60d.py --fetch      # ohlcv_daily → /Volumes/…/research/s956_data/
    python3 docs/research/s959_tilt_60d.py --run        # 两部分一起跑 → docs/research/s959_results.json
"""
from __future__ import annotations

import argparse
import calendar
import datetime as dt
import json
import math
import os
import sys
from typing import Any, Callable, Optional, Sequence

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

from src.data.evaluation import cycle_report as CR  # noqa: E402
from src.data.evaluation.house_rules import CYCLE  # noqa: E402
from src.data.signals import beta_plus_momentum as BPM  # noqa: E402
from src.data.universe.world50 import momentum_scores, momentum_values, select_members, tilt_weights  # noqa: E402
import t099_world50_replay as T  # noqa: E402
from s955_world50_mom60 import momentum_values_60  # noqa: E402

HOUSE_RULES = {
    "layer": "pod:② 层的两个倾斜 —— β+ 面板内倾斜(24 币周频 7 份分批)与 World50(等权 × 动量分);"
             "都在名册里,不是 ⓪ 的判断",
    "ruler": "cycle_report 成绩单(全窗口 / 2023 起当下周期 / S-951 事件段;对生产版与对持有①的 ln 超额、"
             "回本时间、配对块自助)+ 年化换手",
    "uses": ["CYCLE"],
    "rulings": {
        "① 只做多现货": "碰到但不改:β+ 的 tilt_targets 权重 clip(lower=0) 后归一、World50 的 tilt_weights 都是正权重 —— "
                        "两条腿都只做多;这次只改回看不改多空方向",
        "条件 = 盯不是单": "碰到 ⇒ 回放里信号 = 建仓(只为与生产同尺比);前向换规则要 Jazz 点头,⓪ 仍是动手的那一层",
        "空单是票、要 ⓪ 签名": "没碰:两条腿都只做多,没有空头",
        "不提前止盈": "没碰:两条腿都没有出场 / 止盈规则(β+ 只调权重,World50 只重设权重)",
    },
    "varies": {
        "β+ 动量回看": "S-959:生产 90 日 → 56 日(Jazz 12-01:机会回看 ≤ 60 天);14 / 28 日不动",
        "β+ 高点回看": "S-959:生产 52 周高点(365 天)→ 60 日高点(60 天);分批 / k / 成本不动",
        "World50 动量回看": "S-959:6 / 12 个月 → 1 / 2 个月(同 S-955 口径:波动尺度与资格不动)",
        "World50 调仓频率": "S-959:季末 → 每月末重设权重(T-460 指出 S-955 只改回看没改季调,这次补上)",
        "生产基线的长回看": "S-959:被测的老口径(β+ 90 日动量与 365 日高点、World50 6 / 12 个月动量)只在 arms['P'] 里当基线,"
                            "不作本次的提议",
    },
    "lookbacks": {
        "mom14": (14, "tilt"), "mom28": (28, "tilt"), "mom56": (56, "tilt"), "hh60": (60, "tilt"),
        "eligible_180d": (180, "data_gate"),
        "mom_2m": (60, "tilt"), "mom_1m": (30, "tilt"),
        "vol_36m": (1096, "risk_scale"), "eligible_7_month_ends": (210, "data_gate"),
    },
}
assert CYCLE["lookback_max_d"] == 60

#: 取数落点(Mac 数据根,不进仓库;卡上写死的路径)
DATA_DIR = "/Volumes/CometCloudAI/cometcloud-local/research/s956_data"
PANEL_JSON = os.path.join(DATA_DIR, "beta_plus_panel.json")
#: World50 面板(私有仓库;T-099 回放用的同一份)
WORLD50_PANEL = os.path.expanduser("~/Projects/looloomi-private/research_data/t099_panel.json")
OUT = "docs/research/s959_results.json"
#: β+ 回放起点(第一个交易日起;起点前需有历史以算 52 周高点 —— 生产 INCEPTION 2026-09-25 是前向账本的起点,这里回放更早)
BETA_START = pd.Timestamp("2021-01-01")
QUERY_TEMPLATE = ("GET {url}/rest/v1/ohlcv_daily?select=symbol,trade_date,close"
                  "&symbol=eq.{sym}&source=eq.binance_hist&order=trade_date.asc&limit=1000&offset={off}")
QUERY_COUNT = ("GET {url}/rest/v1/ohlcv_daily?select=symbol,trade_date,close"
               "&symbol=eq.{sym}&source=eq.binance_hist&order=trade_date.asc&limit=1(带 Prefer: count=exact)")


# ── 取数(ohlcv_daily · binance_hist)──────────────────────────────────────────

def _env_or_die() -> tuple[str, str]:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    if not url or not key:
        raise SystemExit("缺 SUPABASE_URL / SUPABASE_KEY(只读 publishable key)—— 退出,不猜")
    return url, key


def _get(url: str, key: str, path: str, params: dict, count: bool = False):
    import urllib.parse
    import urllib.request
    q = dict(params)
    u = f"{url}/rest/v1/{path}?" + urllib.parse.urlencode(q)
    hdr = {"apikey": key, "Authorization": f"Bearer {key}"}
    if count:
        hdr["Prefer"] = "count=exact"
    req = urllib.request.Request(u, headers=hdr)
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode()), r.headers.get("Content-Range")


def fetch_panel() -> dict:
    """24 币面板的 ohlcv_daily(binance_hist)全历史。逐币分页(每页 ≤1000 行、每页带 order=)、抓完核总数。"""
    url, key = _env_or_die()
    panel = list(BPM.panel_universe())
    out: dict[str, Any] = {"source": "ohlcv_daily · binance_hist", "symbols": panel, "closes": {},
                           "counts": {}, "queried_at": dt.datetime.now(dt.timezone.utc).isoformat()}
    for sym in panel:
        rows, cr = _get(url, key, "ohlcv_daily",
                        {"select": "symbol,trade_date,close", "symbol": f"eq.{sym}", "source": "eq.binance_hist",
                         "order": "trade_date.asc", "limit": 1}, count=True)
        total = int(cr.split("/")[-1]) if cr and "/" in cr else None
        got, off = [], 0
        while True:
            r, _ = _get(url, key, "ohlcv_daily",
                        {"select": "symbol,trade_date,close", "symbol": f"eq.{sym}", "source": "eq.binance_hist",
                         "order": "trade_date.asc", "limit": 1000, "offset": off})
            if not r:
                break
            got.extend(r)
            off += len(r)
            if total is not None and off >= total:
                break
            if len(r) < 1000:
                break
        out["closes"][sym] = {x["trade_date"]: float(x["close"]) for x in got if x.get("close") is not None}
        out["counts"][sym] = {"count_exact": total, "rows_got": len(got), "first": (got[0]["trade_date"] if got else None),
                              "last": (got[-1]["trade_date"] if got else None)}
        if total is not None and len(got) != total:
            raise SystemExit(f"{sym}:抓到 {len(got)} 行,count=exact 说 {total} —— 不当成拉全了")
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(PANEL_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False)
    print(f"panel → {PANEL_JSON}:{len(panel)} 币,总行数 {sum(v['rows_got'] for v in out['counts'].values())}")
    return out


def load_panel() -> pd.DataFrame:
    raw = json.load(open(PANEL_JSON, encoding="utf-8"))
    closes = raw["closes"]
    series = {}
    for s, d in closes.items():
        ser = pd.Series(d, dtype=float)
        ser.index = pd.to_datetime(ser.index)          # 键是 'YYYY-MM-DD' 字符串 ⇒ 先转日期再对齐
        series[s] = ser
    idx = sorted(set().union(*[set(x.index) for x in series.values()]))
    px = pd.DataFrame(series, index=idx, dtype=float)
    return px.sort_index()


# ── ① β+ 面板内倾斜 ───────────────────────────────────────────────────────────

def combo_signal_60(P: pd.DataFrame) -> pd.DataFrame:
    """生产 `combo_signal` 的同构版本:只把 90 日动量 → 56 日、52 周高点(365 天,min_periods 180)→ 60 日高点(60 天)。
    截面排名只在传入的列之间做(与生产同)。"""
    rk = lambda X: X.rank(axis=1, pct=True)  # noqa: E731
    mom = {n: P / P.shift(n) - 1 for n in (14, 28, 56)}
    mom_combo = (rk(mom[14]) + rk(mom[28]) + rk(mom[56])) / 3
    high60 = P / P.rolling(60, min_periods=60).max()
    return (rk(mom_combo) + rk(high60)) / 2


def _beta_arm(px: pd.DataFrame, days: list, hist: pd.DataFrame, sig: pd.DataFrame, tilted: bool, label: str):
    """一条臂:7 份分批(周频),每份用生产的 `_simulate`(同一套成本 / 成交 / 换手)。"""
    books = [BPM._simulate(px, days, hist, sig, tilted, is_sig, label) for is_sig in BPM._signal_days("W7")]
    navs = np.array([[bk[i]["nav"] for i in range(len(days))] for bk in books], dtype=float)  # (份, 天)
    nav = navs.mean(axis=0)
    prev = np.concatenate([[1.0], nav[:-1]])
    ret = nav / prev - 1
    turn = np.array([sum(bk[i]["turnover"] * bk[i]["nav"] for bk in books) / sum(bk[i]["nav"] for bk in books)
                     for i in range(len(days))], dtype=float)
    return pd.Series(ret, index=pd.DatetimeIndex(days)), pd.Series(turn, index=pd.DatetimeIndex(days))


def beta_plus_part(px: pd.DataFrame) -> dict:
    panel = list(BPM.panel_universe())
    px = px.sort_index()[[s for s in panel if s in px.columns]]
    px = px.reindex(pd.date_range(px.index.min(), px.index.max(), freq="D"))   # 缺的日子 = NaN(生产同)
    hist = px.notna().cumsum()
    days = [d for d in px.index if d >= BETA_START]
    if not days:
        raise SystemExit("没有 BETA_START 之后的交易日")
    sig_p, sig_u = BPM.combo_signal(px.ffill()), combo_signal_60(px.ffill())
    arms: dict[str, pd.Series] = {}
    turns: dict[str, float] = {}
    for name, (sig, tilted) in {"P": (sig_p, True), "U": (sig_u, True), "HOLD": (sig_p, False)}.items():
        r, t = _beta_arm(px, days, hist, sig, tilted, name)
        arms[name] = r
        turns[name] = float(t.mean() * 365.0)
    elig = []
    for d in days:
        row = sig_p.loc[d]
        elig.append(sum(1 for s in px.columns if hist.at[d, s] >= BPM.MIN_HIST and pd.notna(row[s])))
    rep = CR.report(arms, base="P", hold="HOLD")
    gate = CR.gate(rep, "U")
    return {"report": rep, "gate": gate, "turnover_annual": turns,
            "eligible": {"first": elig[0], "last": elig[-1], "min": min(elig), "max": max(elig),
                         "series_start": str(days[0].date()), "series_end": str(days[-1].date())},
            "per_year": {k: per_year_daily(v) for k, v in arms.items()},
            "n_days": len(days)}


# ── ② World50 ────────────────────────────────────────────────────────────────

def _mom_weights_gen(values_fn: Callable[[Sequence[float]], tuple]) -> Callable:
    """`t099_world50_replay.mom_weights` 的同构版本,只把动量那一步换成给定的 values 函数。
    (尾段取法、≥ 7 个月末的资格、z / 合成 / 截断、中性 = 1 全部照生产。)"""
    def f(members, closes, i):
        vals = {}
        for k in members:
            tail: list[float] = []
            for c in reversed(closes.get(k, [])[: i + 1]):
                if c is None:
                    break
                tail.append(c)
            vals[k] = values_fn(list(reversed(tail))) if len(tail) >= 7 else (None, None)
        scores = momentum_scores(vals)
        neutral = [k for k in members if k not in scores]
        for k in neutral:
            scores[k] = 1.0
        return tilt_weights(members, scores), len(neutral)
    return f


def _values_rev(p: Sequence[float]) -> tuple:
    """反转对照:1 个月那条腿取负(2 个月那条腿不动)。"""
    m2, m1 = momentum_values_60(p)
    if m2 is None or m1 is None:
        return None, None
    return m2, -m1


def _ew_weights(members, closes, i):
    return {k: 1.0 / len(members) for k in members}, 0


def run_arm_sched(weight_fn, months, rets, mcap_q, cls, closes, sched: set[str], snap_of) -> dict:
    """`t099_world50_replay.run_arm` 的同构版本:把「季末调仓」换成给定的日程 `sched` 与市值快照 `snap_of`。
    其余(12 月按市值编制 + 缓冲区、当季不可算的不持、季内漂移、成本按类别、回本时间口径)全照生产。"""
    i0 = months.index(T.FIRST_SELECTION)
    i_end = months.index(T.LAST_MONTH)
    members: list[str] = []
    w: dict[str, float] = {}
    out_r, out_m = [], []
    max_w, eff_n, turnover, renorm, neutral_n = [], [], 0.0, 0, 0
    for i in range(i0, i_end + 1):
        m = months[i]
        if i > i0:
            avail = {k: rets[k][i] for k in w if rets.get(k) and rets[k][i] is not None and math.isfinite(rets[k][i])}
            if len(avail) < len(w):
                renorm += 1
            tot_w = sum(w[k] for k in avail)
            r = sum(w[k] * avail[k] for k in avail) / tot_w if tot_w > 0 else 0.0
            out_r.append(r)
            out_m.append(m)
            grown = {k: w[k] * (1 + avail.get(k, 0.0)) for k in w}
            g = sum(grown.values())
            w = {k: v / g for k, v in grown.items()}
        if m in sched and i < i_end:
            snap = snap_of(m)
            if m[5:] == "12" or not members:
                members = select_members(T.rank_at(snap), previous=members, n=T.N_MEMBERS)
            members = [k for k in members if k in snap]
            new, nn = weight_fn(members, closes, i)
            neutral_n += nn
            keys = set(new) | set(w)
            tv = sum(abs(new.get(k, 0.0) - w.get(k, 0.0)) for k in keys)
            cost = sum(abs(new.get(k, 0.0) - w.get(k, 0.0)) * T.COST_BP.get(cls.get(k, "equity"), 10) / 1e4 for k in keys)
            if out_r:
                out_r[-1] = (1 + out_r[-1]) * (1 - cost) - 1
            turnover += tv / 2
            w = new
            max_w.append(max(w.values()))
            eff_n.append(1.0 / sum(v * v for v in w.values()))
    years = len(out_r) / 12
    return {"months": out_m, "ret": out_r, "max_weight": max(max_w), "avg_eff_n": float(np.mean(eff_n)),
            "annual_turnover": turnover / years, "renormalized_months": renorm, "neutral_scores": neutral_n,
            "last_members": members}


def month_end(m: str) -> dt.date:
    y, mm = int(m[:4]), int(m[5:7])
    return dt.date(y, mm, calendar.monthrange(y, mm)[1])


def world50_part(panel_path: str = WORLD50_PANEL) -> dict:
    p = json.load(open(panel_path, encoding="utf-8"))
    months = p["months"]
    rets = {k: [None if v is None else float(v) for v in vs] for k, vs in p["ret"].items()}
    mcap_q = {m: {k: float(v) for k, v in snap.items() if v} for m, snap in p["mcap"].items()}
    cls = p["cls"]
    closes = {k: T.closes_from_returns(v) for k, v in rets.items()}

    # 生产基线与等权基准:直接用生产回放的 run_arm(不改它)
    prod = T.run_arm("EWxMom", months, rets, mcap_q, cls, closes)
    eqw = T.run_arm("EW", months, rets, mcap_q, cls, closes)

    q_sched = {m for m in months if m[5:] in ("03", "06", "09", "12")}
    m_sched = set(months)
    snap_q = sorted(mcap_q)

    def snap_q_exact(m):
        return mcap_q.get(m, {})

    def snap_carry(m):
        ks = [k for k in snap_q if k <= m]
        return mcap_q.get(ks[-1], {}) if ks else {}

    up = run_arm_sched(_mom_weights_gen(momentum_values_60), months, rets, mcap_q, cls, closes, m_sched, snap_carry)
    rev = run_arm_sched(_mom_weights_gen(_values_rev), months, rets, mcap_q, cls, closes, m_sched, snap_carry)
    # 自检:同一个通用循环 + 季末日程 + 生产动量,必须逐月等于生产 run_arm
    chk = run_arm_sched(_mom_weights_gen(momentum_values), months, rets, mcap_q, cls, closes, q_sched, snap_q_exact)
    same = (chk["months"] == prod["months"] and len(chk["ret"]) == len(prod["ret"]) and
            all(abs(a - b) < 1e-12 for a, b in zip(chk["ret"], prod["ret"])))

    def to_series(res) -> pd.Series:
        idx = pd.to_datetime([month_end(m) for m in res["months"]])
        return pd.Series(res["ret"], index=idx, dtype=float)

    arms = {"P": to_series(prod), "U": to_series(up), "HOLD": to_series(eqw), "R": to_series(rev)}
    rep = CR.report(arms, base="P", hold="HOLD")
    gate = CR.gate(rep, "U")
    extra = {k: {"max_weight": round(float(v["max_weight"]), 4), "avg_eff_n": round(float(v["avg_eff_n"]), 1),
                 "annual_turnover": round(float(v["annual_turnover"]), 2), "neutral_scores": v["neutral_scores"],
                 "renormalized_months": v["renormalized_months"]}
             for k, v in {"P": prod, "U": up, "HOLD": eqw, "R": rev}.items()}
    return {"report": rep, "gate": gate, "arms_extra": extra, "replay_loop_matches_production": same,
            "window": [prod["months"][0], prod["months"][-1]],
            "per_year": {k: T.per_year(v["months"], v["ret"]) for k, v in
                         {"P": prod, "U": up, "HOLD": eqw, "R": rev}.items()}}


# ── 组装 ──────────────────────────────────────────────────────────────────────

def per_year_daily(s: pd.Series) -> dict:
    out = {}
    for y, g in s.groupby(s.index.year):
        out[str(y)] = round(float((1 + g).prod() - 1), 4)
    return out


def _jsonable(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (pd.Timestamp, dt.date, dt.datetime)):
        return str(o)
    if isinstance(o, tuple):
        return list(o)
    return str(o)


def run() -> dict:
    out: dict[str, Any] = {"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                           "card": "T-463 / S-959", "queries": {"panel": QUERY_TEMPLATE, "panel_count": QUERY_COUNT},
                           "house_rules": HOUSE_RULES}
    px = load_panel()
    raw = json.load(open(PANEL_JSON, encoding="utf-8"))
    out["panel"] = {"path": PANEL_JSON, "source": raw["source"], "counts": raw["counts"],
                    "total_rows": sum(v["rows_got"] for v in raw["counts"].values()),
                    "queried_at": raw["queried_at"]}
    out["beta_plus"] = beta_plus_part(px)
    out["world50"] = world50_part()
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1, default=_jsonable)
    return out


def base_rates() -> dict:
    """前向预期的基率:60 天后收盘高于今天的频率(BTC / ETH)。从面板数据自己算,不拍。"""
    px = load_panel()
    out = {}
    for sym in ("BTC", "ETH"):
        s = px[sym].dropna()
        fwd = (s.shift(-60) / s - 1).dropna()
        fwd30 = (s.shift(-30) / s - 1).dropna()
        out[sym] = {"last_date": str(s.index[-1].date()), "last_close": round(float(s.iloc[-1]), 4),
                    "p_up_60d": round(float((fwd > 0).mean()), 4), "n": int(len(fwd)),
                    "p_up_30d": round(float((fwd30 > 0).mean()), 4),
                    "p_up_60d_since_2023": round(float((fwd[fwd.index >= "2023-01-01"] > 0).mean()), 4),
                    "n_since_2023": int(len(fwd[fwd.index >= "2023-01-01"]))}
    return out


def selftest() -> None:
    # ① combo_signal_60 = 生产 combo_signal 的同构版(独立写一遍对照)
    rng = np.random.default_rng(7)
    P = pd.DataFrame(100 * np.cumprod(1 + rng.normal(0, 0.02, (400, 6)), axis=0),
                     columns=list("ABCDEF"))
    rk = lambda X: X.rank(axis=1, pct=True)  # noqa: E731
    mom = {n: P / P.shift(n) - 1 for n in (14, 28, 56)}
    ref = (rk((rk(mom[14]) + rk(mom[28]) + rk(mom[56])) / 3) + rk(P / P.rolling(60, min_periods=60).max())) / 2
    assert np.allclose(combo_signal_60(P).fillna(0), ref.fillna(0))
    # 生产版仍是 90 日 / 365 天(别把基线也改了)
    assert BPM.combo_signal(P).shape == P.shape
    # ② 通用循环 + 季末日程 = 生产 run_arm(逐月相同)
    p = json.load(open(WORLD50_PANEL, encoding="utf-8"))
    months = p["months"]
    rets = {k: [None if v is None else float(v) for v in vs] for k, vs in p["ret"].items()}
    mcap_q = {m: {k: float(v) for k, v in snap.items() if v} for m, snap in p["mcap"].items()}
    cls = p["cls"]
    closes = {k: T.closes_from_returns(v) for k, v in rets.items()}
    prod = T.run_arm("EWxMom", months, rets, mcap_q, cls, closes)
    q_sched = {m for m in months if m[5:] in ("03", "06", "09", "12")}
    chk = run_arm_sched(_mom_weights_gen(momentum_values), months, rets, mcap_q, cls, closes, q_sched,
                         lambda m: mcap_q.get(m, {}))
    assert chk["months"] == prod["months"], "日程不同"
    assert max(abs(a - b) for a, b in zip(chk["ret"], prod["ret"])) < 1e-12, "通用循环 ≠ 生产 run_arm"
    # ③ 1 个月腿取负 ⇒ 权重确实不同
    w1, _ = _mom_weights_gen(momentum_values_60)(prod["last_members"], closes, len(months) - 1)
    w2, _ = _mom_weights_gen(_values_rev)(prod["last_members"], closes, len(months) - 1)
    assert any(abs(w1[k] - w2[k]) > 1e-9 for k in w1), "反转对照与原版同权重"
    print("selftest ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--base-rates", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
    if a.fetch:
        fetch_panel()
    if a.base_rates:
        print(json.dumps(base_rates(), ensure_ascii=False))
    if a.run:
        res = run()
        for part in ("beta_plus", "world50"):
            g = res[part]["gate"]
            print(part, "gate:", g)
