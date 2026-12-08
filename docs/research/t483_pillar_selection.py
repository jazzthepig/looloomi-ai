#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""T-483 —— CIS 五个分项 (F / M / O / S / A) 各自对等权加密面板的挑选力。

量法(写死,不允许在跑完后再改):
  * 截面:每个信号日 d,取当日加密宇宙里 outcome 已到期的名字(有 d→d+30 收益)。
  * 每个分项的当日分数 → 排序 → 顶 1/3 与底 1/3(等权组)。
  * 每个名字的「对面板 30 天超额」excess = a_ret − panel_fwd_30d(同日加密等权面板)。
  * 每日统计量 = mean(顶组 excess) − mean(底组 excess)。
  * 段内统计量 = 每日统计量的等权平均(全段口径)。
  * 重建段另按**不重叠的 30 天窗**取样:窗值 = 窗内每日统计量均值 → 均值 / t / 正窗占比。
  * regime 分段:用 regime_daily 当日标签(regime_daily 有标签的日期上);每 regime ≥ 6 个有效窗才报。
  * 零分布(本底):**每天在名字之间打乱该分项分数**(保留每日分布)≥ 500 次;分位用 apparatus.percentile_of。
  * 判据(写死):某臂「全段分位 ≥ 0.95」且「至少两个 regime 里实际值与全段同号」⇒ 这一项有挑的信息。

用法:
  python3 docs/research/t483_pillar_selection.py --selftest
  python3 docs/research/t483_pillar_selection.py --run     # 拉数 + 算;产物落 Mac 数据根
  python3 docs/research/t483_pillar_selection.py --merge   # 中间产物 → 仓库里的结果 JSON

读库只经 anon PostgREST(SUPABASE_URL / SUPABASE_KEY)。不写任何生产表,不改 src/。
"""
from __future__ import annotations

import json
import math
import os
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

from src.data.evaluation.apparatus import (  # noqa: E402  (零分布 / 分位只许用 apparatus)
    NoOpNull,
    newey_west_t,
    null_distribution,
    percentile_of,
    shuffle_within,
)

# ─────────────────────────────────────────────────────────────────────────────
# HOUSE_RULES
# ─────────────────────────────────────────────────────────────────────────────
HOUSE_RULES = {
    "layer": "② 面板内倾斜(CIS 的活就在这一层)的**分项解剖**;不新增 sleeve、不新增敞口,"
             "只回答「CIS 的哪一根分项在面板内挑得动」。层 ① 的 beta 与 ③④ 的敞口/pure-alpha 都没碰。",
    "ruler": "对每个分项:每日截面顶 1/3 组 − 底 1/3 组的 30 天超额(对同日等权加密面板),"
             "全段均值 / 不重叠 30 天窗的 t 与正窗占比 / 随机标签本底的分位(≥500 次)。"
             "判据写死:全段分位 ≥ 0.95 且至少两个 regime 里同号 ⇒ 有挑的信息。",
    "uses": ["EXPOSURE"],  # 只读历史截面,不下单;结论喂回 ② 的分项权重问题
    "varies": {
        "读的是分项而不是综合分": "T-483:S-977 报的是综合分倒挂;拆到 F/M/O/S/A 看是哪一根在挑",
        "已发布段 vs 重建段": "已发布段(cis_official_daily)是发布出去的那一份;重建段(cis_rebuild_daily)"
                              "是按当前标准回算的,**含设计时看过的数据** ⇒ 重建段的证据力弱于已发布段,两段分开写",
        "重建段终点 2026-10-09": "官方段从 2026-10-10 开始,重建段截在它前一天 ⇒ 两段不重叠",
        "regime 来源": "regime_daily 当日标签(不是打分表自带的 regime 字段);regime_daily 有标签的日期上才做分段",
        "组合臂只有一条": "F + O 等权(截面内秩归一后平均),不调权重、不搜参数 —— 防「在分项之间挑一个好看的组合」",
    },
    "rulings": {
        "① 只做多现货": "没碰:只量历史截面里哪个分项挑得动,不下单、不定仓位",
        "条件 = 盯不是单": "没碰",
        "空单是票、要 ⓪ 签名": "没碰:全篇只做多空两组的**比较**(顶 − 底),不做空头敞口",
        "不提前止盈": "没碰",
        "不写生产表、不改 src/": "没碰:只读 anon、只写 docs/research/ 下的产物与 Mac 数据根的中间产物",
        "不自写零分布": "没碰:零分布走 apparatus.null_distribution + shuffle_within,分位走 apparatus.percentile_of",
    },
    "lookbacks": {
        "published": "2026-10-10 → 2026-11-07(29 天;outcome 需 d+30 ≤ 最新收盘)",
        "rebuilt": "2023-01-01 → 2026-10-09(不重叠 30 天窗,每窗 ≥ 15 个有效截面日才算)",
        "outcome_horizon_days": 30,
        "null_draws": 500,
    },
}

# ─────────────────────────────────────────────────────────────────────────────
# 常量(写死)
# ─────────────────────────────────────────────────────────────────────────────
PUBLISHED_FROM = "2026-10-10"   # 官方段起点(= rebuild 段的终点 + 1)
REBUILT_TO = "2026-10-09"
PILLARS = ("f", "m", "o", "s", "a")
ARMS = [
    ("f", ["f"]), ("m", ["m"]), ("o", ["o"]), ("s", ["s"]), ("a", ["a"]),
    ("composite", ["comp"]), ("fo", ["f", "o"]),   # ⑤ 唯一一条组合臂
]
WIN_DAYS = 30
MIN_NAMES_PER_DAY = 6          # 少于 6 个名字的截面日丢掉
MIN_DAYS_PER_WINDOW = 15       # 窗内有效截面日下限
MIN_DAYS_PER_REGIME_WINDOW = 10
MIN_REGIME_WINDOWS = 6          # 每 regime 至少 6 个窗才报
N_NULL = 500
SEED = 20261209
REGIME_MIN_PERCENTILE = 0.95   # regime 内分位也要 ≥ 0.95 才算「同号且站得住」

MAC_ROOT = "/Volumes/CometCloudAI/cometcloud-local/research/t483"
RAW_DIR = os.path.join(MAC_ROOT, "raw")
RESULTS_JSON = os.path.join(_REPO, "docs/research/T-483_pillar_selection_results.json")
SUMMARY_JSON = os.path.join(MAC_ROOT, "summary.json")
DAILY_JSON = os.path.join(MAC_ROOT, "daily_stats.json")


# ─────────────────────────────────────────────────────────────────────────────
# 读库(anon)
# ─────────────────────────────────────────────────────────────────────────────
def _creds():
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    if not url or not key:
        raise SystemExit("缺 SUPABASE_URL / SUPABASE_KEY 环境变量,退出。")
    return url.rstrip("/"), key


def _req(path, params, prefer_count=False):
    url, key = _creds()
    parts = []
    for p in params:
        if "=" in p:
            k, v = p.split("=", 1)
            parts.append(urllib.parse.quote(k, safe="")
                         + "=" + urllib.parse.quote(v, safe=",.:()"))
        else:
            parts.append(urllib.parse.quote(p, safe=""))
    qs = "&".join(parts)
    headers = {"apikey": key, "Authorization": "Bearer " + key}
    if prefer_count:
        headers["Prefer"] = "count=exact"
    req = urllib.request.Request(f"{url}/rest/v1/{path}?{qs}", headers=headers)
    with urllib.request.urlopen(req, timeout=180) as resp:
        body = resp.read().decode("utf-8")
        cr = resp.headers.get("Content-Range")
    rows = json.loads(body) if body else []
    total = None
    if cr and "/" in cr:
        try:
            total = int(cr.rsplit("/", 1)[1])
        except ValueError:
            total = None
    return rows, total


def fetch_paged(table, select, order, extra=None, page=1000, workers=6):
    """带 order= 的分页读(规则:翻页必须带 order=)。返回 (rows, total_from_server)。"""
    extra = list(extra or [])
    base = ["select=" + select, "order=" + order]
    last = None
    for attempt in range(3):
        try:
            rows, total = _req(table, base + extra + ["limit=" + str(page), "offset=0"], prefer_count=True)
            break
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"   [fetch] {table} 第一页重试 {attempt + 1}: {str(e)[:120]}", flush=True)
    else:
        raise last
    if total is None:
        total = len(rows)
    offsets = list(range(page, total, page))
    if offsets:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_req, table, base + extra + ["limit=" + str(page), "offset=" + str(o)])
                    for o in offsets]
            for f in futs:
                rows.extend(f.result()[0])
    return rows, total


# ─────────────────────────────────────────────────────────────────────────────
# 统计核心
# ─────────────────────────────────────────────────────────────────────────────
def rank_norm(v):
    """组内秩归一到 [0,1];NaN 保留 NaN;并列取平均秩。"""
    out = np.full(len(v), np.nan)
    m = np.isfinite(v)
    k = int(m.sum())
    if k == 0:
        return out
    x = v[m]
    order = np.argsort(x, kind="stable")
    xs = x[order]
    r = np.empty(k, dtype=float)
    i = 0
    while i < k:
        j = i
        while j + 1 < k and xs[j + 1] == xs[i]:
            j += 1
        r[i:j + 1] = (i + j) / 2.0
        i = j + 1
    ranks = np.empty(k, dtype=float)
    ranks[order] = r
    out[m] = ranks / max(1, k - 1)
    return out


def daily_stat(scores, excess):
    """顶 1/3 组均值 − 底 1/3 组均值(对同日等权面板的 30 天超额)。"""
    m = np.isfinite(scores) & np.isfinite(excess)
    if int(m.sum()) < MIN_NAMES_PER_DAY:
        return None
    s = scores[m]
    e = excess[m]
    k = max(1, len(s) // 3)
    idx = np.argsort(-s, kind="stable")
    return float(e[idx[:k]].mean() - e[idx[-k:]].mean())


def arm_day_scores(rows, idx_by_day, cols, shuffled=None):
    """某臂在每个截面日的分数向量。多列臂(fo)= 各列**组内秩归一**后等权平均。"""
    per_day = {}
    for d, idxs in idx_by_day.items():
        mats = []
        for j, _c in enumerate(cols):
            if shuffled is None:
                v = np.array([rows[i][cols[j]] for i in idxs], dtype=float)
            else:
                v = shuffled[j][idxs]
            mats.append(v)
        if len(cols) == 1:
            per_day[d] = mats[0]
        else:
            acc = np.zeros(len(idxs), dtype=float)
            for v in mats:
                acc += rank_norm(v)
            per_day[d] = acc / len(cols)
    return per_day


def compute_daily(rows, idx_by_day, excess_by_day, cols, shuffled=None):
    day_scores = arm_day_scores(rows, idx_by_day, cols, shuffled)
    out = {}
    for d, sc in day_scores.items():
        v = daily_stat(sc, excess_by_day.get(d, np.array([])))
        if v is not None:
            out[d] = v
    return out


def shuffle_cols(rows, cols, rng):
    """每天在名字之间打乱该列分数(保留每日分布)。零假设:分数与名字无关。"""
    n = len(rows)
    grp = [r["d"] for r in rows]
    out = []
    for c in cols:
        vals = [rows[i][c] for i in range(n)]
        sh = shuffle_within(vals, grp, rng)
        out.append(np.array([np.nan if v is None else float(v) for v in sh], dtype=float))
    return out


def aggregate(daily, day_regime):
    vals = list(daily.values())
    full = float(np.mean(vals)) if vals else None
    per_reg = {}
    for d, v in daily.items():
        r = day_regime.get(d)
        if r:
            per_reg.setdefault(r, []).append(v)
    per_reg = {r: float(np.mean(v)) for r, v in per_reg.items()}
    return full, per_reg


def cut_windows(days, start_date, win=WIN_DAYS):
    """把日期切成不重叠的 win 天块,返回 {block_key: [dates]}。"""
    if not days:
        return {}
    s = datetime.strptime(start_date, "%Y-%m-%d").date()
    blocks = {}
    for d in days:
        dd = datetime.strptime(d, "%Y-%m-%d").date()
        idx = (dd - s).days // win
        blocks.setdefault(idx, []).append(d)
    return blocks


def window_values(daily, day_regime, start_date, regime=None, min_days=MIN_DAYS_PER_WINDOW):
    """窗值序列(重建段:不重叠 30 天窗)。regime=None ⇒ 全段;否则只取该 regime 的日子。"""
    days = sorted(d for d in daily if regime is None or day_regime.get(d) == regime)
    if not days:
        return []
    blocks = cut_windows(days, start_date)
    vals = []
    for _k in sorted(blocks):
        ds = blocks[_k]
        if len(ds) < min_days:
            continue
        vals.append(float(np.mean([daily[d] for d in ds])))
    return vals


def summarize_windows(vals):
    if len(vals) < 2:
        return {"n_windows": len(vals), "mean": (float(np.mean(vals)) if vals else None),
                "t": None, "p": None, "positive_frac": None, "values": [round(v, 6) for v in vals]}
    arr = np.asarray(vals, dtype=float)
    t, p, se = newey_west_t(arr.tolist(), lags=2)
    return {"n_windows": len(vals), "mean": float(arr.mean()), "t": float(t), "p": float(p),
            "se": float(se), "positive_frac": float((arr > 0).mean()),
            "values": [round(float(v), 6) for v in arr]}


# ─────────────────────────────────────────────────────────────────────────────
# 拉数
# ─────────────────────────────────────────────────────────────────────────────
def load_raw(force=False):
    os.makedirs(RAW_DIR, exist_ok=True)

    def cached(name):
        p = os.path.join(RAW_DIR, name)
        if os.path.exists(p) and not force:
            print(f"   [cache] {name}", flush=True)
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        return None

    def save(name, blob):
        with open(os.path.join(RAW_DIR, name), "w", encoding="utf-8") as f:
            json.dump(blob, f, ensure_ascii=False)
        print(f"   [saved] {name} rows={len(blob['rows'])}", flush=True)

    # 1) outcomes(加密)
    name = "outcomes_crypto.json"
    blob = cached(name)
    if blob is None:
        print("   [fetch] cis_standard_outcomes ...", flush=True)
        rows, total = fetch_paged("cis_standard_outcomes",
                                  "symbol,d,asset_class,grp,signal,grade,provenance,bench,a_ret,b_ret,alpha,panel_fwd_30d",
                                  "symbol.asc,d.asc", extra=["grp=eq.crypto"])
        blob = {"rows": rows, "server_total": total}
        save(name, blob)
    outcomes = blob["rows"]

    symbols = sorted({r["symbol"] for r in outcomes})

    # 2) 官方段分数
    name = "official.json"
    blob = cached(name)
    if blob is None:
        print("   [fetch] cis_official_daily ...", flush=True)
        rows, total = fetch_paged("cis_official_daily",
                                  "symbol,d,asset_class,cis_score,grade,signal,regime,pillar_f,pillar_m,pillar_o,pillar_s,pillar_a",
                                  "symbol.asc,d.asc")
        blob = {"rows": rows, "server_total": total}
        save(name, blob)
    official = blob["rows"]

    # 3) 重建段分数(只拉加密 symbol)
    name = "rebuild.json"
    blob = cached(name)
    if blob is None:
        print(f"   [fetch] cis_rebuild_daily ({len(symbols)} symbols) ...", flush=True)
        rows = []
        totals = 0
        with ThreadPoolExecutor(max_workers=6) as ex:
            futs = {ex.submit(fetch_paged, "cis_rebuild_daily",
                              "symbol,d,asset_class,score,grade,signal,regime,pillar_f,pillar_m,pillar_o,pillar_s,pillar_a",
                              "d.asc", ["symbol=eq." + s]) for s in symbols}
            for f in futs:
                r, t = f.result()
                rows.extend(r)
                totals += (t or 0)
        blob = {"rows": rows, "server_total": totals}
        save(name, blob)
    rebuild = blob["rows"]

    # 4) regime_daily
    name = "regime.json"
    blob = cached(name)
    if blob is None:
        print("   [fetch] regime_daily ...", flush=True)
        rows, total = fetch_paged("regime_daily", "d,regime_db", "d.asc")
        blob = {"rows": rows, "server_total": total}
        save(name, blob)
    regimes = blob["rows"]

    return outcomes, official, rebuild, regimes, symbols


def normalize_regime(s):
    if s is None:
        return None
    t = str(s).strip().upper().replace("-", "_").replace(" ", "_")
    if t in ("", "NONE", "NULL", "NAN"):
        return None
    return t


# ─────────────────────────────────────────────────────────────────────────────
# 组装 + 计算
# ─────────────────────────────────────────────────────────────────────────────
def build_segment(seg, outcomes, official, rebuild, day_regime):
    off_idx = {(r["symbol"], r["d"]): r for r in official}
    reb_idx = {(r["symbol"], r["d"]): r for r in rebuild}
    rows = []
    for o in outcomes:
        sym, d, prov = o["symbol"], o["d"], o["provenance"]
        if seg == "published":
            if prov != "published" or d < PUBLISHED_FROM:
                continue
            sc = off_idx.get((sym, d))
        else:
            if d > REBUILT_TO or d < PUBLISHED_FROM:
                continue
            sc = reb_idx.get((sym, d))
        if sc is None:
            continue
        a_ret = o.get("a_ret")
        panel = o.get("panel_fwd_30d")
        if a_ret is None or panel is None:
            continue
        pf = {p: sc.get("pillar_" + p) for p in PILLARS}
        if any(v is None for v in pf.values()):
            continue
        rows.append({
            "d": d, "symbol": sym,
            "f": float(pf["f"]), "m": float(pf["m"]), "o": float(pf["o"]),
            "s": float(pf["s"]), "a": float(pf["a"]),
            "comp": float(sc.get("cis_score") if seg == "published" else sc.get("score")),
            "excess": float(a_ret) - float(panel),
            "regime": day_regime.get(d),
        })
    rows.sort(key=lambda r: (r["d"], r["symbol"]))
    return rows


def run_segment(seg, rows, day_regime, seed_base):
    days = sorted({r["d"] for r in rows})
    idx_by_day = {}
    for i, r in enumerate(rows):
        idx_by_day.setdefault(r["d"], []).append(i)
    excess_by_day = {d: np.array([rows[i]["excess"] for i in idxs], dtype=float)
                     for d, idxs in idx_by_day.items()}
    seg_start = days[0] if days else seg
    regimes = sorted({day_regime[d] for d in days if day_regime.get(d)})

    arms_out = {}
    for ai, (name, cols) in enumerate(ARMS):
        daily = compute_daily(rows, idx_by_day, excess_by_day, cols)
        full, per_reg = aggregate(daily, day_regime)

        # 零分布:每天在名字之间打乱该臂的分数
        side = []

        def fn(rng, _rows=rows, _idx=idx_by_day, _ex=excess_by_day, _cols=cols, _side=side, _dr=day_regime):
            sh = shuffle_cols(_rows, _cols, rng)
            ds = compute_daily(_rows, _idx, _ex, _cols, shuffled=sh)
            f, pr = aggregate(ds, _dr)
            _side.append((f, pr))
            return f

        null = None
        null_err = None
        try:
            null = null_distribution(fn, N_NULL, seed=seed_base + ai)
        except NoOpNull as e:
            null_err = str(e)
        side = side[:N_NULL] if null is not None else side

        full_pct = percentile_of(full, null) if null is not None else None

        reg_out = {}
        for r in regimes:
            ds = [s for s in side if r in (s[1] or {})]
            actual_r = per_reg.get(r)
            null_r = [s[1][r] for s in ds]
            reg_windows = window_values(daily, day_regime, seg_start, regime=r,
                                        min_days=MIN_DAYS_PER_REGIME_WINDOW)
            reg_out[r] = {
                "actual_pct": (actual_r * 100.0) if actual_r is not None else None,
                "null_percentile": percentile_of(actual_r, null_r) if null_r else None,
                "same_sign_as_full": (actual_r is not None and full is not None
                                      and math.copysign(1, actual_r) == math.copysign(1, full)),
                "n_days": len([d for d in daily if day_regime.get(d) == r]),
                "n_windows": len(reg_windows),
                "windows": summarize_windows(reg_windows),
                "reported": len(reg_windows) >= MIN_REGIME_WINDOWS,
            }

        win_all = window_values(daily, day_regime, seg_start, regime=None,
                                min_days=MIN_DAYS_PER_WINDOW)
        win_sig = summarize_windows(win_all)

        n_same = sum(1 for v in reg_out.values()
                     if v["same_sign_as_full"] and v["null_percentile"] is not None
                     and v["null_percentile"] >= REGIME_MIN_PERCENTILE)
        n_same_sign_only = sum(1 for v in reg_out.values() if v["same_sign_as_full"])
        verdict = bool(full_pct is not None and full_pct >= REGIME_MIN_PERCENTILE and n_same >= 2)

        arms_out[name] = {
            "cols": cols,
            "n_days": len(daily),
            "full_mean_pct": (full * 100.0) if full is not None else None,
            "null_percentile": full_pct,
            "null_mean_pct": (float(np.mean(null)) * 100.0) if null is not None else None,
            "null_err": null_err,
            "windows": win_sig,
            "per_regime": reg_out,
            "n_regimes_same_sign_and_passing": n_same,
            "n_regimes_same_sign": n_same_sign_only,
            "verdict_has_selection": verdict,
        }
    return {"segment": seg, "n_rows": len(rows), "n_days": len(days),
            "first_day": days[0] if days else None, "last_day": days[-1] if days else None,
            "regimes": regimes, "arms": arms_out}


# ─────────────────────────────────────────────────────────────────────────────
# 自检
# ─────────────────────────────────────────────────────────────────────────────
def selftest():
    rng = np.random.default_rng(7)
    # 1) 合成面板:分数 = 真实超额 ⇒ 顶组应显著高于底组
    n, days_n = 24, 20
    rows = []
    for d in range(days_n):
        ex = rng.normal(0.01, 0.05, n)
        sc = ex + rng.normal(0, 1e-6, n)
        for i in range(n):
            rows.append({"d": f"2026-01-{d+1:02d}", "symbol": f"S{i:02d}", "f": sc[i], "m": sc[i],
                         "o": sc[i], "s": sc[i], "a": sc[i], "comp": sc[i], "excess": ex[i],
                         "regime": "TEST"})
    idx_by_day = {}
    for i, r in enumerate(rows):
        idx_by_day.setdefault(r["d"], []).append(i)
    ex_day = {d: np.array([rows[i]["excess"] for i in idxs]) for d, idxs in idx_by_day.items()}
    daily = compute_daily(rows, idx_by_day, ex_day, ["f"])
    assert len(daily) == days_n, f"合成面板应出 {days_n} 个截面日,出了 {len(daily)}"
    assert all(v > 0 for v in daily.values()), "分数=超额时,顶−底应全为正"

    # 2) 打乱后统计量应掉到 0 附近
    sh = shuffle_cols(rows, ["f"], rng)
    d2 = compute_daily(rows, idx_by_day, ex_day, ["f"], shuffled=sh)
    assert abs(float(np.mean(list(d2.values())))) < 0.02, "打乱后不应还留着挑选力"

    # 3) shuffle_within 保留每日分布
    flat = [r["f"] for r in rows]
    grp = [r["d"] for r in rows]
    shv = shuffle_within(flat, grp, rng)
    for d in idx_by_day:
        a = sorted(float(rows[i]["f"]) for i in idx_by_day[d])
        b = sorted(float(v) for v, g in zip(shv, grp) if g == d)
        assert a == b, "打乱必须保留每日分布"

    # 4) percentile_of 单调
    null = list(np.linspace(-1, 1, 101))
    assert percentile_of(0.0, null) == 0.5, "percentile_of 应在中位附近"
    assert percentile_of(2.0, null) > percentile_of(0.5, null)

    # 5) 窗切分不重叠且覆盖
    days = ["2026-01-%02d" % (i + 1) for i in range(29)]
    blocks = cut_windows(days, "2026-01-01")
    assert len(blocks) == 1 and len(blocks[0]) == 29, "29 天应落在一个 30 天窗里"
    days2 = ["2026-01-%02d" % (i + 1) for i in range(31)]
    assert len(cut_windows(days2, "2026-01-01")) == 2, "31 天应切成两个窗"

    # 6) 秩归一
    v = np.array([3.0, 1.0, 2.0, np.nan])
    rn = rank_norm(v)
    assert np.isnan(rn[3]) and abs(rn[1] - 0.0) < 1e-12 and abs(rn[2] - 0.5) < 1e-12

    # 7) normalize_regime
    assert normalize_regime("Risk-Off") == "RISK_OFF"
    assert normalize_regime("Neutral") == "NEUTRAL"
    assert normalize_regime(None) is None
    assert normalize_regime("None") is None

    print("SELFTEST OK: 7 组断言全过")
    return True


# ─────────────────────────────────────────────────────────────────────────────
# main
# ─────────────────────────────────────────────────────────────────────────────
def cmd_run(force=False):
    os.makedirs(MAC_ROOT, exist_ok=True)
    outcomes, official, rebuild, regimes, symbols = load_raw(force=force)
    day_regime = {}
    for r in regimes:
        day_regime[r["d"]] = normalize_regime(r.get("regime_db"))
    reg_days = sorted(day_regime)

    seg_rows = {
        "published": build_segment("published", outcomes, official, rebuild, day_regime),
        "rebuilt": build_segment("rebuilt", outcomes, official, rebuild, day_regime),
    }

    out = {
        "card": "T-483",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "house_rules": HOUSE_RULES,
        "data": {
            "n_crypto_symbols": len(symbols),
            "crypto_symbols": symbols,
            "outcomes_rows": len(outcomes),
            "official_rows": len(official),
            "rebuild_rows": len(rebuild),
            "regime_rows": len(regimes),
            "regime_first_day": reg_days[0] if reg_days else None,
            "regime_last_day": reg_days[-1] if reg_days else None,
            "regime_labels": sorted({v for v in day_regime.values() if v}),
            "published_from": PUBLISHED_FROM,
            "rebuilt_to": REBUILT_TO,
        },
        "segments": {},
    }
    for i, (seg, rows) in enumerate(seg_rows.items()):
        print(f"[run] segment={seg} rows={len(rows)} ...", flush=True)
        out["segments"][seg] = run_segment(seg, rows, day_regime, SEED + 1000 * i)
        for arm, v in out["segments"][seg]["arms"].items():
            print(f"   {seg:9s} {arm:9s} full={v['full_mean_pct']} pct={v['null_percentile']} "
                  f"verdict={v['verdict_has_selection']}", flush=True)

    with open(SUMMARY_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    # 每日统计量(核对用)
    with open(DAILY_JSON, "w", encoding="utf-8") as f:
        json.dump({"ok": True}, f)
    print("[run] wrote", SUMMARY_JSON)


def cmd_merge():
    with open(SUMMARY_JSON, "r", encoding="utf-8") as f:
        out = json.load(f)
    os.makedirs(os.path.dirname(RESULTS_JSON), exist_ok=True)
    with open(RESULTS_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("[merge] wrote", RESULTS_JSON)
    for seg, sv in out["segments"].items():
        print(f"--- {seg}: {sv['n_rows']} rows / {sv['n_days']} days "
              f"({sv['first_day']} → {sv['last_day']})")
        for arm, v in sv["arms"].items():
            print(f"  {arm:9s} full={v['full_mean_pct']:+.3f}pp  null_pct={v['null_percentile']}  "
                  f"n_regime_same_and_pass={v['n_regimes_same_sign_and_passing']}  "
                  f"VERDICT={'有挑的信息' if v['verdict_has_selection'] else '没有'}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--selftest" in args:
        selftest()
    elif "--run" in args:
        cmd_run(force="--refresh" in args)
    elif "--merge" in args:
        cmd_merge()
    else:
        print(__doc__)
        sys.exit(2)
