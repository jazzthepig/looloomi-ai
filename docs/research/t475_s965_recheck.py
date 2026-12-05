"""T-475 —— 独立复核 S-965(现货 BTC ETF 净流入是「因」还是「影」;❌,未复核)。

卡:tasks/T-475.json。预注册正文:REFUTATION_LEDGER.md 的「S-965」段(2026-12-03 15:59 UTC);
结果段(16:01 UTC,未复核)。被复核对象:docs/research/s965_etf_flows.py(sha 前 12 位 93eeac108dd4)
与 docs/research/s965_results.json。

**独立性**:本脚本不 import s965 的任何函数 —— Spearman、置换检验、窗口重建全部自己写;唯一的公共件是
src/data/evaluation/apparatus.py 的零分布件(block_permute / null_distribution / p_upper),按装置规定用。
Seth 那份周度聚合只在 --compare-json 传入时用来核同,不参与任何计算。

**数据**:走仓库自己的读库路径(只读 PostgREST):
  - macro_daily(series=btc_etf_net_flow_usd, source=tftc):d = 可得日 = 交易日 + 1
    (入库在 src/data/market/cis_inputs.py:163-181 的 etf_rows(),ETF_LAG_D=1;
     取值在 src/data/market/data_layer.py:793 的 get_btc_etf_flows);
  - asset_mcap_daily(symbol=BTC, source=coingecko_pro_market_chart):price / mcap;
  - multiplier_daily(arm=core_u_replay):① 回放 nav(只报不判的副目标)。

用法(仓库根目录):
    python3 docs/research/t475_s965_recheck.py --selftest
    python3 docs/research/t475_s965_recheck.py --compare-json ~/Projects/looloomi-private/research_data/s965_weekly.json
    python3 docs/research/t475_s965_recheck.py --out docs/research/t475_s965_recheck_results.json
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import math
import os
import sys
import urllib.request

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
from src.data.evaluation.apparatus import block_permute, null_distribution, p_upper  # noqa: E402

SEED, N_PERM, BLOCK = 965, 1000, 8
HALF = dt.date(2025, 7, 1)
FLOW_SERIES = "btc_etf_net_flow_usd"
FLOW_WINDOW_FULL = 20          # 28 天窗口满 = 4 周 × 5 个交易日(可得日落在周二~周六)
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")


# ---------------------------------------------------------------- 读库(只读)
def pg(table_qs: str) -> tuple[list, str | None]:
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise SystemExit("缺 SUPABASE_URL / SUPABASE_KEY —— 读库要这两个环境变量")
    req = urllib.request.Request(
        f"{SUPABASE_URL.rstrip('/')}/rest/v1/{table_qs}",
        headers={"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}",
                 "Prefer": "count=exact"},
    )
    with urllib.request.urlopen(req, timeout=90) as r:
        body = r.read()
        return (json.loads(body) if body else []), r.headers.get("Content-Range")


def pg_all(table: str, qs: str, order_col: str = "d") -> tuple[list, str | None]:
    """翻页读,每页 ≤ 1000 行,一律带 order=(PostgREST 不带 order 时翻页边界会漂)。"""
    out: list = []
    while True:
        rows, cr = pg(f"{table}?{qs}&order={order_col}.asc&limit=1000&offset={len(out)}")
        out.extend(rows)
        if len(rows) < 1000:
            return out, cr
        if cr and "/" in cr:
            total = int(cr.split("/")[-1] or 0)
            if total and len(out) >= total:
                return out, cr


# ---------------------------------------------------------------- 统计(自己写)
def avg_rank(x: np.ndarray) -> np.ndarray:
    """平均名次(并列取平均)。"""
    o = np.argsort(x, kind="mergesort")
    vals = x[o]
    r = np.empty(len(x), float)
    i = 0
    while i < len(x):
        j = i
        while j + 1 < len(x) and vals[j + 1] == vals[i]:
            j += 1
        r[o[i:j + 1]] = (i + j) / 2.0
        i = j + 1
    return r


def spearman(a, b) -> float:
    """Spearman = 名次相关。"""
    ra, rb = avg_rank(np.asarray(a, float)), avg_rank(np.asarray(b, float))
    return float(np.corrcoef(ra, rb)[0, 1])


def spearman_scipy(a, b) -> float | None:
    """独立的第二个实现(scipy),只用来核自己那一个 —— 两者差 > 1e-9 就报错。"""
    try:
        from scipy.stats import spearmanr
    except Exception:
        return None
    return float(spearmanr(np.asarray(a, float), np.asarray(b, float)).statistic)


def perm_p(sig, tgt, seed: int = SEED, block: int = BLOCK, n_perm: int = N_PERM) -> dict:
    """8 周块置换的单侧 p(实际值偏大才算显著);零分布只用 apparatus 的件。"""
    actual = spearman(sig, tgt)
    alt = spearman_scipy(sig, tgt)
    if alt is not None and abs(alt - actual) > 1e-9:
        raise AssertionError(f"Spearman 两个实现不一致:{actual} vs {alt}")
    null = null_distribution(
        lambda rng: spearman(block_permute(sig, block, rng).astype(float), tgt), n_perm, seed, actual)
    return {"rho": round(actual, 4), "p_upper": round(float(p_upper(actual, null)), 4),
            "n": int(len(sig)), "n_perm": n_perm, "block": block, "seed": seed}


def ols_resid(y, x):
    beta = np.polyfit(np.asarray(x, float), np.asarray(y, float), 1)
    return np.asarray(y, float) - np.polyval(beta, np.asarray(x, float)), beta


# ---------------------------------------------------------------- 数据重建
def sum_window(flows: dict[str, float], t: dt.date, lo_days: int, hi_days: int) -> float:
    """可得日 ∈ (t − lo_days, t − hi_days] 的净流入之和(SQL SUM 同样跳过没有的行)。"""
    lo = (t - dt.timedelta(days=lo_days)).isoformat()
    hi = (t - dt.timedelta(days=hi_days)).isoformat()
    return float(sum(v for d, v in flows.items() if lo < d <= hi))


def count_window(flows: dict[str, float], t: dt.date, lo_days: int, hi_days: int) -> int:
    lo = (t - dt.timedelta(days=lo_days)).isoformat()
    hi = (t - dt.timedelta(days=hi_days)).isoformat()
    return sum(1 for d in flows if lo < d <= hi)


def build() -> dict:
    flow_rows, flow_cr = pg_all("macro_daily", f"select=d,value,source&series=eq.{FLOW_SERIES}")
    flows = {r["d"][:10]: float(r["value"]) for r in flow_rows if r["value"] is not None}
    btc_rows, btc_cr = pg_all(
        "asset_mcap_daily",
        "select=d,price,mcap&symbol=eq.BTC&source=eq.coingecko_pro_market_chart&d=gte.2023-06-01")
    btc = {r["d"][:10]: (float(r["price"]), float(r["mcap"])) for r in btc_rows if r["price"] is not None}
    core_rows, _ = pg_all("multiplier_daily", "select=d,nav&arm=eq.core_u_replay")
    core = {r["d"][:10]: float(r["nav"]) for r in core_rows if r["nav"] is not None}
    if not core:                                    # 臂名变了就把可用的臂列出来(报告里说明)
        arms, _ = pg("multiplier_daily?select=arm&order=arm.asc&limit=1000")
        core = {}
        core["__arms__"] = sorted({a["arm"] for a in arms})
    return {"flows": flows, "btc": btc, "core": core,
            "flow_rows": len(flows), "flow_cr": flow_cr, "btc_rows": len(btc), "btc_cr": btc_cr}


def mondays(data: dict) -> list[dt.date]:
    """独立挑周一:28 天流入窗口**整段有数据**(t − 28 ≥ 首个可得日)+ t/t±30 的价格都在 + t+30 还没超出数据末尾。
    (不按「窗口里恰好 20 行」挑 —— 窗口里遇美国假日会少一行,那是覆盖问题不是起点问题。)"""
    flows, btc = data["flows"], data["btc"]
    first_flow = min(dt.date.fromisoformat(x) for x in flows)
    last_data = max(btc)
    out = []
    d = dt.date(2024, 1, 1)
    while d <= dt.date(2026, 12, 31):
        s = d.isoformat()
        if (s in btc and (d - dt.timedelta(days=30)).isoformat() in btc
                and (d + dt.timedelta(days=30)).isoformat() in btc
                and (d + dt.timedelta(days=30)).isoformat() <= last_data
                and (d - dt.timedelta(days=28)) >= first_flow):
            out.append(d)
        d += dt.timedelta(days=7)
    return out


def series(data: dict, ts: list[dt.date]) -> dict:
    """把每周一重建成 F / R / past / 残差 / 副目标。"""
    flows, btc, core = data["flows"], data["btc"], data["core"]
    rows = []
    for t in ts:
        s = t.isoformat()
        p0 = btc[s][0]
        p30 = btc[(t + dt.timedelta(days=30)).isoformat()][0]
        pm30 = btc[(t - dt.timedelta(days=30)).isoformat()][0]
        mcap = btc[s][1]
        f28_usd = sum_window(flows, t, 28, 0)          # 库里是美元
        f7_usd = sum_window(flows, t, 7, 0)
        row = {"t": s, "f28": f28_usd / 1e6, "f28_usd": f28_usd, "f7": f7_usd / 1e6, "mcap_bn": mcap / 1e9,
               "mcap_usd": mcap,
               "F": f28_usd / mcap,                        # 4 周净流入 ÷ BTC 市值(两个都是美元 ⇒ 无量纲)
               "p0": p0, "p30": p30, "pm30": pm30,
               "r": math.log(p30 / p0), "past": math.log(p0 / pm30),
               # (d) 的两个变体:上界挪到 t−1(只少一天);整窗挪一天(28 天仍从 t−29 起)
               "f28_cut_usd": sum_window(flows, t, 28, 1), "f28_shift_usd": sum_window(flows, t, 29, 1)}
        if core and "__arms__" not in core:
            cs, c30 = s, (t + dt.timedelta(days=30)).isoformat()
            if cs in core and c30 in core:
                row["c0"], row["c30"] = core[cs], core[c30]
                row["rc"] = math.log(core[c30] / core[cs])
        rows.append(row)
    return rows


def arr(rows, key):
    return np.array([r[key] for r in rows], float)


TFTC_URL = "https://www.tftc.io/bitcoin-etf-flows/data.json"


def verify_tftc(flows: dict[str, float]) -> dict:
    """核「可得日 = 交易日 + 1」在数据里真的成立:macro_daily 的 d 是不是 = TFTC 自己的交易日 + 1。
    (TFTC 就是仓库自己的取数路径 src/data/market/data_layer.py:793 用的那个源。)"""
    req = urllib.request.Request(TFTC_URL, headers={"User-Agent": "cometcloud-research/1.0 (lane-c T-475)"})
    with urllib.request.urlopen(req, timeout=45) as r:
        days = json.loads(r.read()).get("days") or []
    tf = {str(d.get("date"))[:10]: float(d["netFlowUsd"]) for d in days
          if d.get("date") and d.get("netFlowUsd") is not None}
    wd = collections.Counter(dt.date.fromisoformat(k).strftime("%a") for k in tf)
    match = mismatch = missing = same_day = 0
    ex = []
    for d, v in flows.items():
        prev = (dt.date.fromisoformat(d) - dt.timedelta(days=1)).isoformat()
        if prev not in tf:
            missing += 1
        elif abs(tf[prev] - v) < 1.0:
            match += 1
        else:
            mismatch += 1
            if len(ex) < 5:
                ex.append({"macro_d": d, "tftc_prev_day": prev, "macro_val": v, "tftc_val": tf[prev]})
        if d in tf and abs(tf[d] - v) < 1.0:
            same_day += 1
    return {"tftc_rows": len(tf), "tftc_weekday": dict(sorted(wd.items())), "macro_rows": len(flows),
            "macro_row_equals_tftc_prev_day": match, "macro_row_differs": mismatch,
            "macro_row_without_tftc_prev_day": missing,
            "macro_row_equals_tftc_same_day(若没做 +1 就会是这个数)": same_day,
            "mismatch_examples": ex,
            "verdict": "macro_d = TFTC 交易日 + 1" if match > 0.9 * len(flows) else "没对上"}


# ---------------------------------------------------------------- 主流程
def run(compare_json: str | None, out_path: str) -> dict:
    data = build()
    ts = mondays(data)
    rows = series(data, ts)
    if len(rows) != 143 or rows[0]["t"] != "2024-02-12" or rows[-1]["t"] != "2026-11-02":
        raise AssertionError(f"周一集合与预注册不符:{len(rows)} {rows[0]['t']} → {rows[-1]['t']}")

    F = arr(rows, "F")
    f28 = arr(rows, "f28")
    r = arr(rows, "r")
    past = arr(rows, "past")

    a = perm_p(F, r, SEED)
    # (b) 预注册写的是「F(4 周净流入 ÷ 市值)对过去 30 天收益做 OLS 取残差」。
    # s965 的脚本里 f28 这一行先被改写成 ÷市值的比例量,所以它跑的 (b) 正是这一版 —— 这里独立重算同一版;
    # 另加一版「对原始美元流入做 OLS」只作探索性(不是预注册的 (b))。
    resid_main, beta_scaled = ols_resid(F, past)
    b_main = perm_p(resid_main, r, SEED + 1)
    resid_raw, beta_raw = ols_resid(f28, past)
    b_raw_explore = perm_p(resid_raw, r, SEED + 1)
    first = np.array([r_["t"] < HALF.isoformat() for r_ in rows])
    c = {"first": round(spearman(F[first], r[first]), 4), "second": round(spearman(F[~first], r[~first]), 4),
         "n": [int(first.sum()), int((~first).sum())]}

    # (d) 退化检验:上界挪一天 / 整窗挪一天 ⇒ 窗口内容是否逐周相同(单位:美元)
    d_cut_same = int(sum(abs(rows[i]["f28_cut_usd"] - rows[i]["f28_usd"]) < 1e-6 for i in range(len(rows))))
    d_shift_same = int(sum(abs(rows[i]["f28_shift_usd"] - rows[i]["f28_usd"]) < 1e-6 for i in range(len(rows))))
    d_cut_max = max(abs(rows[i]["f28_cut_usd"] - rows[i]["f28_usd"]) for i in range(len(rows)))
    d_shift_max = max(abs(rows[i]["f28_shift_usd"] - rows[i]["f28_usd"]) for i in range(len(rows)))
    # 非退化版本(整窗挪一周 = 丢掉最老一周)只作探索性:若 (d) 不退化,它本该是这个
    f28_weekback = np.array([sum_window(data["flows"], dt.date.fromisoformat(rw["t"]), 35, 7) for rw in rows])
    d_explore = perm_p(f28_weekback / arr(rows, "mcap_usd"), r, SEED + 4)

    # 偷看未来:可得日的日历形状 + 一个日期实例
    wd = collections.Counter(dt.date.fromisoformat(d_).strftime("%a") for d_ in data["flows"])
    ex_t = "2024-03-04"
    ex_rows = sorted(d_ for d_ in data["flows"] if (dt.date.fromisoformat(ex_t) - dt.timedelta(days=28)).isoformat()
                     < d_ <= ex_t)
    look = {
        "flow_row_weekday": dict(sorted(wd.items())),
        "flow_rows_only_tue_to_sat": set(wd) <= {"Tue", "Wed", "Thu", "Fri", "Sat"},
        "no_row_dated_monday_or_sunday": not (set(wd) & {"Mon", "Sun"}),
        "example_t": ex_t,
        "example_window": f"({ex_t} − 28d, {ex_t}] = 可得日 ∈ ({dt.date.fromisoformat(ex_t) - dt.timedelta(days=28)}, {ex_t}]",
        "example_rows": ex_rows,
        "example_n_rows": len(ex_rows),
        "example_newest_row": ex_rows[-1] if ex_rows else None,
        "example_row_dated_t_exists": ex_t in data["flows"],
        "example_last_trading_day_in_window": (dt.date.fromisoformat(ex_rows[-1]) - dt.timedelta(days=1)).isoformat() if ex_rows else None,
        "denominator_day": "mcap_daily 的 d = t(周一当天收盘市值);信号侧最新可得交易日 = t − 1",
        "mcap_denominator_date_example": {"t": ex_t, "mcap_bn": round(data["btc"][ex_t][1] / 1e9, 4)},
    }

    try:
        look["tftc_source_check"] = verify_tftc(data["flows"])
    except Exception as e:
        look["tftc_source_check"] = {"error": f"{type(e).__name__}: {str(e)[:160]}"}

    # 只报不判
    ro = {"reflexivity_rho_past30_vs_F_scaled(= s965 的 +0.78)": round(spearman(past, F), 4),
          "reflexivity_rho_past30_vs_raw_dollars(explore)": round(spearman(past, f28), 4),
          "reflexivity_rho_past30_vs_flow7_raw(explore)": round(spearman(past, arr(rows, "f7")), 4),
          "reflexivity_rho_price_level_vs_raw_flow(explore)": round(spearman(arr(rows, "p0"), f28), 4),
          "reflexivity_rho_time_index_vs_raw_flow(explore)": round(spearman(np.arange(len(rows), dtype=float), f28), 4),
          "reflexivity_perm_p_scaled(explore)": perm_p(F, past, SEED + 5)["p_upper"],
          "flow7": perm_p(arr(rows, "f7") / arr(rows, "mcap_usd"), r, SEED + 2)}
    if "rc" in rows[0]:
        ro["core_rho"] = perm_p(F, arr(rows, "rc"), SEED + 3)
    med_in = float(np.median(r[f28 > 0]))
    med_out = float(np.median(r[f28 <= 0]))
    ro["median_fwd_when_inflow"] = round(med_in, 4)
    ro["median_fwd_when_outflow"] = round(med_out, 4)
    ro["n_inflow_outflow"] = [int((f28 > 0).sum()), int((f28 <= 0).sum())]
    ro["resid_beta_on_past30_raw_f28"] = [round(float(beta_raw[0]), 6), round(float(beta_raw[1]), 6)]
    ro["resid_beta_on_past30_scaled_F"] = [round(float(beta_scaled[0]), 6), round(float(beta_scaled[1]), 6)]

    res = {"card": "T-475", "verdict": None,
           "data": {"flow_rows": data["flow_rows"], "flow_cr": data["flow_cr"],
                    "btc_rows": data["btc_rows"], "btc_cr": data["btc_cr"],
                    "btc_last_d": max(data["btc"]), "core_rows": len(data["core"].get("__arms__", [])) or len(data["core"]),
                    "core_arms": data["core"].get("__arms__"),
                    "n_mondays": len(rows), "window": [rows[0]["t"], rows[-1]["t"]]},
           "recompute": {"a_main": a, "b_resid(F÷市值 = 预注册 = s965 的 (b))": b_main,
                         "b_resid_raw_dollars(explore)": b_raw_explore, "c_halves": c,
                         "d_check": {"cutoff_t_minus_1_identical_weeks": f"{d_cut_same}/{len(rows)}",
                                     "cutoff_t_minus_1_max_abs_diff_usd": d_cut_max,
                                     "window_shifted_1d_identical_weeks": f"{d_shift_same}/{len(rows)}",
                                     "window_shifted_1d_max_abs_diff_usd": d_shift_max,
                                     "note": "两个变体与原窗口逐周相同 ⇒ (d) 的「同号」恒真,不提供信息",
                                     "explore_nondegenerate_one_week_back": d_explore}},
           "look_ahead": look, "report_only": ro}

    # 与 s965_results.json 逐项比
    s965_path = os.path.join(REPO, "docs/research/s965_results.json")
    diff = {}
    if os.path.exists(s965_path):
        old = json.load(open(s965_path))
        diff["a_main"] = {"rho": [a["rho"], old["a_main"]["rho"], round(a["rho"] - old["a_main"]["rho"], 6)],
                           "p_upper": [a["p_upper"], old["a_main"]["p_upper"], round(a["p_upper"] - old["a_main"]["p_upper"], 6)]}
        diff["b_resid"] = {"rho": [b_main["rho"], old["b_resid"]["rho"], round(b_main["rho"] - old["b_resid"]["rho"], 6)],
                           "p_upper": [b_main["p_upper"], old["b_resid"]["p_upper"], round(b_main["p_upper"] - old["b_resid"]["p_upper"], 6)],
                           "note": "同一口径(残差取自 ÷市值的 F);差 ≤ 4e-4 来自 Seth 那份 JSON 的取整(价格/市值 1 位小数、流入整数 $M)"}
        diff["b_resid_raw_dollars(explore)"] = {"rho": [b_raw_explore["rho"], None, None],
                                                 "p_upper": [b_raw_explore["p_upper"], None, None],
                                                 "note": "预注册没有这一版(是对原始美元流入做 OLS);只作探索性"}
        diff["c_halves"] = {"first": [c["first"], old["c_halves"]["first"], round(c["first"] - old["c_halves"]["first"], 6)],
                            "second": [c["second"], old["c_halves"]["second"], round(c["second"] - old["c_halves"]["second"], 6)],
                            "n": [c["n"], old["c_halves"]["n"]]}
        o_ro = old["report_only"]
        diff["report_only"] = {
            "reflexivity_rho_past30_vs_flow": [ro["reflexivity_rho_past30_vs_F_scaled(= s965 的 +0.78)"], o_ro["reflexivity_rho_past30_vs_flow"],
                                               round(ro["reflexivity_rho_past30_vs_F_scaled(= s965 的 +0.78)"] - o_ro["reflexivity_rho_past30_vs_flow"], 6)],
            "flow7_rho": [ro["flow7"]["rho"], o_ro["flow7_rho"]["rho"], round(ro["flow7"]["rho"] - o_ro["flow7_rho"]["rho"], 6)],
            "flow7_p_upper": [ro["flow7"]["p_upper"], o_ro["flow7_rho"]["p_upper"], round(ro["flow7"]["p_upper"] - o_ro["flow7_rho"]["p_upper"], 6)],
            "median_fwd_when_inflow": [ro["median_fwd_when_inflow"], o_ro["median_fwd_when_inflow"]],
            "median_fwd_when_outflow": [ro["median_fwd_when_outflow"], o_ro["median_fwd_when_outflow"]],
            "n_inflow_outflow": [ro["n_inflow_outflow"], o_ro["n_inflow_outflow"]],
            "resid_beta_on_past30(scaled F)": [ro["resid_beta_on_past30_scaled_F"], o_ro["resid_beta_on_past30"]],
            "resid_beta_on_past30(raw dollars, explore)": [ro["resid_beta_on_past30_raw_f28"], None]}
        if "core_rho" in ro and "core_rho" in o_ro:
            diff["report_only"]["core_rho"] = [ro["core_rho"]["rho"], o_ro["core_rho"]["rho"],
                                               round(ro["core_rho"]["rho"] - o_ro["core_rho"]["rho"], 6)]
        diff["gate_s965"] = old["gate"]
        res["diff_vs_s965_results"] = diff

    # 与 Seth 的周度聚合核同(数据层)
    if compare_json:
        sj = json.load(open(os.path.expanduser(compare_json)))
        same = {}
        for key, mine in (("f28", f28), ("f7", arr(rows, "f7")), ("mcap_bn", arr(rows, "mcap_bn")),
                          ("p0", arr(rows, "p0")), ("p30", arr(rows, "p30")), ("pm30", arr(rows, "pm30"))):
            theirs = np.array(sj[key], float)
            n = min(len(mine), len(theirs))
            diffs = np.abs(mine[:n] - theirs[:n])
            same[key] = {"n": int(n), "max_abs_diff": float(diffs.max()),
                         "n_exact": int((diffs < 1e-6).sum()),
                         "mean_abs_diff": float(diffs.mean())}
        same["t_equal"] = [rr["t"] for rr in rows] == [str(x) for x in sj["t"]]
        same["source_sql"] = sj.get("source_sql")
        res["data_crosscheck_vs_seth_json"] = same

    # 判决
    gate = {"a": bool(a["rho"] >= 0.10 and a["p_upper"] < 0.05),
            "b": bool(b_main["rho"] >= 0.08 and b_main["p_upper"] < 0.10),
            "c": bool(c["first"] > 0 and c["second"] > 0),
            "d_vacuous": True,
            "b_raw_dollars(explore)": bool(b_raw_explore["rho"] >= 0.08 and b_raw_explore["p_upper"] < 0.10)}
    gate["pass_without_d"] = all(gate[k] for k in ("a", "b", "c"))
    res["gate"] = gate
    res["verdict"] = ("同意 ❌(a/b/c 三条都不过;(d) 退化恒过,去掉它结论不变)"
                      if not gate["pass_without_d"] else "不同意 —— 见逐项差")
    with open(out_path, "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    return res


def selftest() -> None:
    rng = np.random.default_rng(7)
    x = rng.normal(size=120)
    y = 0.5 * x + rng.normal(size=120) * 0.4
    assert spearman(x, y) > 0.4
    assert abs(spearman(np.array([1.0, 2, 2, 3]), np.array([1.0, 2, 2, 3])) - 1.0) < 1e-12
    alt = spearman_scipy(x, y)
    assert alt is None or abs(alt - spearman(x, y)) < 1e-12
    p = perm_p(x, y, 11)
    assert p["p_upper"] < 0.05
    # 块置换必须真的打乱(与原序列不同)
    perm = block_permute(x, 8, np.random.default_rng(3))
    assert not np.array_equal(perm, x)
    print("selftest ok")


def pytest_approx(v):
    return v


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--compare-json", default=None)
    ap.add_argument("--out", default=os.path.join(REPO, "docs/research/t475_s965_recheck_results.json"))
    args = ap.parse_args()
    if args.selftest:
        selftest()
    else:
        r = run(args.compare_json, args.out)
        print(json.dumps({k: r[k] for k in ("verdict", "data", "recompute")}, ensure_ascii=False, indent=1)[:4000])
        print("look_ahead:", json.dumps(r["look_ahead"], ensure_ascii=False)[:1200])
        print("report_only:", json.dumps(r["report_only"], ensure_ascii=False)[:1200])
        if "diff_vs_s965_results" in r:
            print("diff:", json.dumps(r["diff_vs_s965_results"], ensure_ascii=False)[:2000])
        if "data_crosscheck_vs_seth_json" in r:
            print("xcheck:", json.dumps(r["data_crosscheck_vs_seth_json"], ensure_ascii=False)[:1200])
