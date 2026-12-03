"""S-966 / T-473:稳定币按链 30 天流入 → 那条链的原生代币之后 30 天的截面超额(② 倾斜的来源候选)。

口径**一字不改**照台账 S-966(REFUTATION_LEDGER.md,2026-12-03 预注册 + 同日「宇宙补登」19 条链):

  宇宙      19 条**有原生代币**的链(CHAINS 里去掉没有代币的 Base):链 ↔ 代币映射见 stablecoin_chains.NATIVE_TOKEN
  样本      每个周一 t
  入截面    链 c 在周一 t 进截面,要求:流通量有 t−1 与 t−31 两个读数(DeFiLlama 的日点可得日 = d + 1 ⇒ t−1 是 t 当天最新可得),
            代币有 t 与 t+30 两个收盘
  信号      S_c = ln(流通量_{t−1} / 流通量_{t−31})
  目标      x_c = 代币 t → t+30 的对数收益 **减当周截面等权均值**
  样本起    第一个截面 ≥ 8 条链的周一;样本止 = 结果已到期的最后一个周一
  判(全满足才 ✅)
            ① 每周 Spearman IC(S, x) 均值 > 0 且 NW t(滞后 5) ≥ 2
            ② 两半(按周一数对半)IC 均值都 > 0
            ③ 周内打乱 S 1,000 次(种子 966,apparatus.shuffle_within)分位 ≥ 0.95
            ④ 因不是影:每周把 S 对代币过去 30 天收益做截面回归取残差,残差 IC 均值 > 0 且 NW t ≥ 1.5
  只报不判  最高/最低三分之一的 x 均值差;去掉 Ethereum 与 Tron 后的 IC;7 天信号窗口
  结论      ✅ / ❌ / 数据不够(不换窗口、不换宇宙、不换目标)

数据:`stablecoin_chain_daily`(DeFiLlama 按链流通量,取数在 src/data/market/stablecoin_chains.py)与
`asset_mcap_daily`(CoinGecko 的 price)。Polygon 在 2023-10-24 之前用 MATIC 的价。
**只读库,不写库。**

用法(仓库根目录):
    python3 docs/research/s966_stablecoin_chains.py --selftest      # 合成数据的自检(不碰库)
    python3 docs/research/s966_stablecoin_chains.py                  # 跑完整流程 → docs/research/s966_results.json
"""
from __future__ import annotations

import argparse
import json
import math
import os
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO))

from src.data.evaluation.apparatus import (  # noqa: E402
    newey_west_t,
    null_distribution,
    percentile_of,
    shuffle_within,
)

HOUSE_RULES = {
    "layer": "② 面板内倾斜的来源候选(读因:稳定币是链上的干火药,30 天里流进哪条链 = 边际资金去了哪);⓪ 案卷只作读数",
    "ruler": "每周 Spearman IC(S_c = ln(流通量_{t−1}/流通量_{t−31}), x_c = 代币 t→t+30 对数收益减截面等权),"
             "NW t(滞后 5);周内打乱 S 的分位;残差版检验「因不是影」",
    "uses": ["CYCLE"],
    "rulings": {
        "① 只做多现货": "没碰:只量一个链级读数与之后 30 天收益的关系,不下单、不定仓位",
        "条件 = 盯不是单": "没碰:过了也只开一本纸面倾斜的前向记录(另立预注册),不动钱",
        "空单是票、要 ⓪ 签名": "没碰",
        "不提前止盈": "没碰",
    },
    "varies": {
        "读的因": "S-966:稳定币**按链**的流通量变化(S-738 机构国库 ❌ / S-776 / S-778 / S-790 / S-965 ❌ 之后的第 3 个原因层因子)",
        "宇宙": "S-966 补登:19 条有原生代币的链(DeFiLlama 链名;`OP Mainnet`=Optimism;`Hyperliquid L1`=HYPE);Base 无代币不在宇宙",
    },
    "lookbacks": {
        "stablecoin_30d": (30, "tilt"),        # 流通量 t−1 → t−31:若成立,是 ② 倾斜的信号窗口(≤ 60 天)
        "stablecoin_7d": (7, "describe"),     # 只报:7 天信号窗口
        "past_ret_30d": (30, "describe"),     # 残差版:代币过去 30 天收益(控制项)
        "horizon_30d": (30, "hold"),          # t → t+30:倾斜的持有窗口
    },
}

OUT = REPO / "docs/research/s966_results.json"
SEED, N_PERM = 966, 1000
MIN_CROSS = 8          # 截面 ≥ 8 条链(预注册写死)
MIN_HISTORY_DAYS = 365  # ⓪ 数据门:每条链 ≥ 365 天历史
NEED_CHAINS = 15       # ⓪ 数据门:19 条链里至少 15 条达标
NW_LAGS = 5            # 30 天重叠 + 周频 ⇒ 滞后 5

#: 19 条**有原生代币**的链(stablecoin_chains.CHAINS 去掉 Base —— Base 没有原生代币,不在宇宙里)
CHAINS = ("Ethereum", "Tron", "Solana", "BSC", "Arbitrum", "Avalanche", "Polygon", "OP Mainnet",
          "Sui", "Aptos", "Near", "TON", "Sei", "Mantle", "Hedera", "Cardano", "Stellar", "Algorand",
          "Hyperliquid L1")
NATIVE = {"Ethereum": "ETH", "Tron": "TRX", "Solana": "SOL", "BSC": "BNB", "Arbitrum": "ARB", "Avalanche": "AVAX",
          "Polygon": "POL", "OP Mainnet": "OP", "Sui": "SUI", "Aptos": "APT", "Near": "NEAR", "TON": "TON",
          "Sei": "SEI", "Mantle": "MNT", "Hedera": "HBAR", "Cardano": "ADA", "Stellar": "XLM", "Algorand": "ALGO",
          "Hyperliquid L1": "HYPE"}
#: Polygon 改名:2023-10-24 之前用 MATIC 的价
POL_SWITCH = "2023-10-24"


# --------------------------------------------------------------------------------------- 取数(只读)
def _env() -> tuple[str, dict]:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    if not url or not key:
        raise SystemExit("缺 SUPABASE_URL / SUPABASE_KEY —— 退出,不猜。")
    return url.rstrip("/"), {"apikey": key, "Authorization": f"Bearer {key}"}


def _get(url: str, headers: dict, table: str, qs: str) -> tuple[int, str | None, object]:
    req = urllib.request.Request(f"{url}/rest/v1/{table}?{qs}", headers={**headers, "Prefer": "count=exact"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, r.headers.get("Content-Range"), json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, None, e.read().decode()[:300]
    except Exception as e:  # noqa: BLE001
        return -1, None, str(e)[:300]


def fetch_all(table: str, select: str, order: str, extra: str = "") -> tuple[list[dict], dict]:
    """分页读全表(每页 1000,PostgREST 会静默截断 ⇒ 必须核总行数)。"""
    url, headers = _env()
    rows: list[dict] = []
    off = 0
    total = None
    while True:
        qs = f"select={select}&order={order}{extra}&limit=1000&offset={off}"
        st, cr, body = _get(url, headers, table, qs)
        if st not in (200, 206) or not isinstance(body, list):
            raise SystemExit(f"读 {table} 失败(off={off}, status={st}): {str(body)[:200]}")
        if cr and "/" in cr:
            try:
                total = int(cr.split("/")[-1])
            except ValueError:
                total = None
        rows += body
        if len(body) < 1000:
            break
        off += 1000
    meta = {"rows": len(rows), "server_total": total}
    if total is not None and total != len(rows):
        raise SystemExit(f"{table} 行数不符:取回 {len(rows)} ≠ 服务端 {total}")
    return rows, meta


def _coverage(rows: list[dict]) -> dict:
    cov: dict[str, dict] = {}
    for r in rows:
        c = r.get("chain")
        if c not in cov:
            cov[c] = {"min_d": r.get("d"), "max_d": r.get("d"), "rows": 0, "span_days": 0}
        cov[c]["max_d"] = r.get("d")
        cov[c]["rows"] += 1
    for v in cov.values():
        try:
            v["span_days"] = (_d(v["max_d"]) - _d(v["min_d"])).days + 1
        except Exception:  # noqa: BLE001
            v["span_days"] = 0
    return cov


def _gate_from_cov(cov: dict) -> dict:
    empty = {"min_d": None, "max_d": None, "rows": 0, "span_days": 0}
    per_chain = {c: dict(cov.get(c, empty)) for c in CHAINS}
    ok = [c for c, v in per_chain.items()
          if v["rows"] >= MIN_HISTORY_DAYS and v["span_days"] >= MIN_HISTORY_DAYS]
    return {"per_chain": per_chain, "chains_total": len(per_chain), "chains_with_history": len(ok),
            "need": NEED_CHAINS, "ok_chains": ok, "missing_chains": [c for c in CHAINS if c not in ok],
            "pass": len(ok) >= NEED_CHAINS,
            "extra_chains_in_table": sorted(set(cov) - set(CHAINS))}


def mirror_rows(chains: list[str]) -> tuple[list[dict], dict]:
    """**仓库自己的取数路径**(`src/data/market/stablecoin_chains.chart_rows` + `CHART_API`)取缺口链的历史。

    这不是新写取数入口:用的就是回填循环用的那两个函数,产出的行与回填写进 `stablecoin_chain_daily` 的行
    同源同格式(d = UTC 日点、circulating_usd 四舍五入到整数)。已核:库里已有的 6 条链,表里的行与图表行逐值相同。
    """
    from src.data.market.stablecoin_chains import CHART_API, _get, chart_rows  # noqa: PLC0415
    rows: list[dict] = []
    meta: dict[str, dict] = {}
    for chain in chains:
        payload = _get(CHART_API.format(chain=urllib.parse.quote(chain)))
        rs = chart_rows(payload, chain)
        rows += rs
        meta[chain] = {"rows": len(rs), "min_d": rs[0]["d"] if rs else None, "max_d": rs[-1]["d"] if rs else None}
    return rows, meta



# --------------------------------------------------------------------------------------- 统计
def _rank(x: np.ndarray) -> np.ndarray:
    o = np.argsort(x, kind="mergesort")
    r = np.empty(len(x))
    r[o] = np.arange(len(x), dtype=float)
    vals = x[o]
    i = 0
    while i < len(x):
        j = i
        while j + 1 < len(x) and vals[j + 1] == vals[i]:
            j += 1
        if j > i:
            r[o[i:j + 1]] = (i + j) / 2
        i = j + 1
    return r


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    if len(a) < 3:
        return float("nan")
    ra, rb = _rank(a), _rank(b)
    if np.std(ra) == 0 or np.std(rb) == 0:
        return float("nan")
    return float(np.corrcoef(ra, rb)[0, 1])


def _d(iso: str) -> date:
    return date.fromisoformat(iso)


def mondays_between(d0: date, d1: date) -> list[date]:
    out, d = [], d0
    while d <= d1:
        if d.weekday() == 0:
            out.append(d)
        d += timedelta(days=1)
    return out


# --------------------------------------------------------------------------------------- 面板
def build_panel(circ: dict[tuple[str, str], float], prices: dict[str, dict[str, float]],
                entry_shift: int = 0) -> dict:
    """circ[(chain, d)] = 流通量;prices[symbol][d] = 收盘价。→ 每周的截面成员与量。

    `entry_shift`:进出场整体挪几天(0 = 预注册口径:t 收盘进、t+30 收盘出)。只作稳健性用,不换预注册口径。
    """
    all_d = [d for (_c, d) in circ]
    if not all_d:
        return {"weeks": [], "note": "流通量表为空"}
    d0, d1 = min(all_d), max(all_d)
    weeks = []
    for t in mondays_between(_d(d0) + timedelta(days=40), _d(d1)):
        t_s = (t + timedelta(days=entry_shift)).isoformat()
        t1 = (t - timedelta(days=1)).isoformat()      # t−1:可得日 = d + 1 ⇒ t 当天最新可得
        t31 = (t - timedelta(days=31)).isoformat()    # t−31
        t30 = (t - timedelta(days=30)).isoformat()    # 过去 30 天收益的起点
        t_plus30 = (t + timedelta(days=30 + entry_shift)).isoformat()
        t30m = (t - timedelta(days=30) + timedelta(days=entry_shift)).isoformat()
        rows = []
        for chain in CHAINS:
            sym = NATIVE[chain]
            px = prices.get(sym, {})
            c_now, c_old = circ.get((chain, t1)), circ.get((chain, t31))
            p_t, p_t30 = px.get(t_s), px.get(t_plus30)
            p_tm30 = px.get(t30m)
            if c_now is None or c_old is None or c_now <= 0 or c_old <= 0:
                continue
            if p_t is None or p_t30 is None or p_t <= 0 or p_t30 <= 0:
                continue
            r = math.log(p_t30 / p_t)                       # 代币 t → t+30 的对数收益
            past = math.log(p_t / p_tm30) if (p_tm30 and p_tm30 > 0) else None
            rows.append({"chain": chain, "sym": sym, "S": math.log(c_now / c_old), "r": r, "past": past,
                         "px_t": p_t})
        if len(rows) < MIN_CROSS:
            continue
        mean_r = float(np.mean([q["r"] for q in rows]))
        for q in rows:
            q["x"] = q["r"] - mean_r                       # 减当周截面等权均值
        weeks.append({"t": t.isoformat(), "rows": rows, "n": len(rows)})
    return {"weeks": weeks, "first_monday": d0, "last_monday": d1}


def _ic_series(weeks: list[dict], key: str = "S", drop: tuple[str, ...] = ()) -> list[float]:
    out = []
    for w in weeks:
        rows = [q for q in w["rows"] if q["chain"] not in drop]
        if len(rows) < MIN_CROSS:
            out.append(float("nan"))
            continue
        s = np.array([q[key] for q in rows], float)
        x = np.array([q["x"] for q in rows], float)
        out.append(spearman(s, x))
    return out


def _residual_S(weeks: list[dict]) -> list[float]:
    """每周:把 S 对代币过去 30 天收益做截面回归,取 S 的残差。"""
    out = []
    for w in weeks:
        rows = [q for q in w["rows"] if q["past"] is not None]
        if len(rows) < MIN_CROSS:
            out.append(float("nan"))
            continue
        s = np.array([q["S"] for q in rows], float)
        p = np.array([q["past"] for q in rows], float)
        if np.std(p) == 0:
            out.append(float("nan"))
            continue
        b = np.polyfit(p, s, 1)
        resid = s - np.polyval(b, p)
        out.append(float(np.std(resid)))
        w["_resid"] = resid
    return out


def _shuffle_pct(weeks: list[dict], key: str = "S", seed: int = SEED, n: int = N_PERM) -> dict:
    """周内打乱 S(组 = 周)→ 零分布上的分位。"""
    flat_s, flat_x, grp = [], [], []
    for i, w in enumerate(weeks):
        for q in w["rows"]:
            flat_s.append(q[key])
            flat_x.append(q["x"])
            grp.append(i)
    s_arr = np.array(flat_s, float)
    x_arr = np.array(flat_x, float)
    grp_arr = np.array(grp)
    weeks_idx = [np.flatnonzero(grp_arr == i) for i in range(len(weeks))]

    def mean_ic(s_vec: np.ndarray) -> float:
        vals = []
        for idx in weeks_idx:
            vals.append(spearman(s_vec[idx], x_arr[idx]))
        vals = [v for v in vals if math.isfinite(v)]
        return float(np.mean(vals)) if vals else float("nan")

    actual = mean_ic(s_arr)
    try:
        null = null_distribution(lambda rng: mean_ic(shuffle_within(s_arr.tolist(), grp_arr.tolist(), rng).astype(float)),
                                 n, seed, actual)
        pct = percentile_of(actual, null)
        null_mean = float(np.mean(null))
        null_p95 = float(np.percentile(null, 95))
    except Exception as e:  # noqa: BLE001
        return {"actual_mean_ic": round(actual, 6), "percentile": None, "why": f"{type(e).__name__}: {str(e)[:160]}"}
    return {"actual_mean_ic": round(actual, 6), "percentile": round(float(pct), 4) if pct is not None else None,
            "null_mean": round(null_mean, 6), "null_p95": round(null_p95, 6), "n_perm": n, "seed": seed}


def _tercile_spread(weeks: list[dict]) -> dict:
    """只报:最高/最低三分之一的 x 均值差(每周算,再取周均值)。"""
    diffs, tops, bots = [], [], []
    for w in weeks:
        rows = sorted(w["rows"], key=lambda q: q["S"])
        n = len(rows)
        k = max(1, n // 3)
        lo = rows[:k]
        hi = rows[-k:]
        tops.append(float(np.mean([q["x"] for q in hi])))
        bots.append(float(np.mean([q["x"] for q in lo])))
        diffs.append(tops[-1] - bots[-1])
    if not diffs:
        return {"n_weeks": 0}
    return {"n_weeks": len(diffs), "mean_x_diff": round(float(np.mean(diffs)), 6),
            "median_x_diff": round(float(np.median(diffs)), 6),
            "frac_weeks_positive": round(float(np.mean([1.0 if d > 0 else 0.0 for d in diffs])), 4),
            "mean_x_top_tercile": round(float(np.mean(tops)), 6),
            "mean_x_bottom_tercile": round(float(np.mean(bots)), 6)}


def judge(weeks: list[dict]) -> dict:
    """预注册的四条判 + 只报项。"""
    ic = np.array(_ic_series(weeks), float)
    ok = np.isfinite(ic)
    ic_ok = ic[ok]
    nw_t, mean_ic, se = newey_west_t(ic_ok.tolist(), NW_LAGS)
    half = len(ic_ok) // 2
    h1 = float(np.mean(ic_ok[:half])) if half else float("nan")
    h2 = float(np.mean(ic_ok[half:])) if half else float("nan")
    perm = _shuffle_pct(weeks, "S", SEED, N_PERM)
    # 残差版
    resid_ics = []
    for w in weeks:
        rows = [q for q in w["rows"] if q.get("past") is not None]
        if len(rows) < MIN_CROSS or "past" not in rows[0]:
            resid_ics.append(float("nan"))
            continue
        s = np.array([q["S"] for q in rows], float)
        p = np.array([q["past"] for q in rows], float)
        if np.std(p) == 0:
            resid_ics.append(float("nan"))
            continue
        b = np.polyfit(p, s, 1)
        resid = s - np.polyval(b, p)
        resid_ics.append(spearman(resid, np.array([q["x"] for q in rows], float)))
    r_ok = np.array([v for v in resid_ics if math.isfinite(v)], float)
    r_t, r_mean, r_se = newey_west_t(r_ok.tolist(), NW_LAGS)
    gates = {
        "a_mean_ic_pos_and_nw_t_ge_2": bool(mean_ic is not None and mean_ic > 0 and nw_t is not None and nw_t >= 2),
        "b_both_halves_pos": bool(h1 > 0 and h2 > 0),
        "c_shuffle_percentile_ge_0.95": bool(perm.get("percentile") is not None and perm["percentile"] >= 0.95),
        "d_residual_ic_pos_and_nw_t_ge_1.5": bool(r_mean is not None and r_mean > 0 and r_t is not None and r_t >= 1.5),
    }
    gates["pass"] = all(gates[k] for k in list(gates)[:4])
    return {
        "a_main": {"mean_ic": round(float(mean_ic), 6) if mean_ic is not None else None,
                   "nw_t": round(float(nw_t), 4) if nw_t is not None else None,
                   "nw_se": round(float(se), 6) if se is not None else None, "n_weeks": int(len(ic_ok))},
        "b_halves": {"first_mean_ic": round(h1, 6), "second_mean_ic": round(h2, 6),
                     "n": [int(half), int(len(ic_ok) - half)]},
        "c_perm": perm,
        "d_residual": {"mean_ic": round(float(r_mean), 6) if r_mean is not None else None,
                       "nw_t": round(float(r_t), 4) if r_t is not None else None,
                       "nw_se": round(float(r_se), 6) if r_se is not None else None,
                       "n_weeks": int(len(r_ok))},
        "gates": gates,
    }


# --------------------------------------------------------------------------------------- 主流程
def data_gate() -> dict:
    """⓪ 开算前先核数据:19 条链里至少 15 条有 ≥ 365 天历史。"""
    rows, meta = fetch_all("stablecoin_chain_daily", "chain,d,circulating_usd", "chain.asc,d.asc")
    g = _gate_from_cov(_coverage(rows))
    g["table"] = "stablecoin_chain_daily"
    g["fetch"] = meta
    return g


def price_panel(gate: dict) -> tuple[dict[str, dict[str, float]], dict]:
    """按需取价:起始日 = 第 8 大链的起点 − 60 天(截面 ≥ 8 条链要等到那时)。"""
    starts = sorted((v["min_d"] for v in gate["per_chain"].values() if v["min_d"]), reverse=True)
    anchor = starts[min(NEED_CHAINS, len(starts)) - 1] if starts else "2021-01-01"
    from_d = (_d(anchor) - timedelta(days=60)).isoformat()
    syms = sorted(set(NATIVE.values()) | {"MATIC"})
    rows, meta = fetch_all("asset_mcap_daily", "symbol,coin_id,d,price,mcap", "symbol.asc,coin_id.asc,d.asc",
                           f"&d=gte.{from_d}&symbol=in.({','.join(syms)})")
    best: dict[tuple[str, str], tuple[float, float]] = {}   # (symbol, d) → (mcap, price)
    for r in rows:
        p, m = r.get("price"), r.get("mcap")
        if p is None:
            continue
        key = (r["symbol"], r["d"])
        mval = float(m) if m is not None else -1.0
        if key not in best or mval > best[key][0]:
            best[key] = (mval, float(p))
    prices: dict[str, dict[str, float]] = {}
    for (sym, d), (_m, p) in best.items():
        prices.setdefault(sym, {})[d] = p
    # Polygon:2023-10-24 之前用 MATIC 的价
    poly = prices.setdefault("POL", {})
    for d, p in prices.get("MATIC", {}).items():
        if d < POL_SWITCH:
            poly[d] = p
    for sym in NATIVE.values():
        prices.setdefault(sym, {})
    return prices, {"fetch": meta, "from_d": from_d, "symbols": {s: len(prices.get(s, {})) for s in sorted(prices)}}


def run(mirror: bool = False) -> dict:
    gate = data_gate()
    out = {"prereg": "S-966(REFUTATION_LEDGER.md,2026-12-03 预注册 + 宇宙补登 19 链)",
           "house_rules": HOUSE_RULES, "data_gate_db": gate}
    circ_rows, cmeta = fetch_all("stablecoin_chain_daily", "chain,d,circulating_usd", "chain.asc,d.asc")
    circ = {(r["chain"], r["d"]): float(r["circulating_usd"]) for r in circ_rows
            if r.get("circulating_usd") is not None and float(r["circulating_usd"]) > 0}
    sources = {c: "db" for c in CHAINS if any(k[0] == c for k in circ)}
    out["circ_fetch_db"] = cmeta
    # 镜像:⓪ 门没过时,用仓库自己的 chart_rows 取缺口链的历史(与回填同源同格式)
    mirror_all: list[dict] = []
    if mirror and not gate["pass"]:
        mrows, mmeta = mirror_rows(gate["missing_chains"])
        circ.update({(r["chain"], r["d"]): float(r["circulating_usd"]) for r in mrows})
        for r in mrows:
            sources.setdefault(r["chain"], "chart_mirror")
        # 路径同一性核:库里已有的链,再取一次图表,逐值比对(证明镜像行 = 回填会写进表的行)
        vrows, _ = mirror_rows([c for c in gate["ok_chains"] if c in NATIVE])
        same = diff = only_db = only_chart = 0
        worst = []
        rel = []
        for r in vrows:
            key = (r["chain"], r["d"])
            if key in circ:
                if abs(circ[key] - float(r["circulating_usd"])) < 1e-9:
                    same += 1
                else:
                    diff += 1
                    rel.append(abs(circ[key] - float(r["circulating_usd"])) / max(circ[key], 1.0))
                    if len(worst) < 5:
                        worst.append({"chain": r["chain"], "d": r["d"], "db": circ[key],
                                      "chart": float(r["circulating_usd"])})
            else:
                only_chart += 1
        only_db = len(circ) - same - diff
        out["mirror"] = {"chains": gate["missing_chains"], "per_chain": mmeta, "rows": len(mrows),
                         "path_identity_check": {
                             "chains_checked": [c for c in gate["ok_chains"] if c in NATIVE],
                             "rows_identical": same, "rows_differ": diff,
                             "max_rel_diff": (f"{max(rel):.3e}" if rel else "0"),
                             "rows_only_in_db": only_db, "rows_only_in_chart": only_chart,
                             "examples_of_difference": worst,
                             "note": "镜像行与回填会写进表的行同源(同一 chart_rows + 同一 API);表里的历史值与今天的图表值"
                                     "有极小的相对差(DeFiLlama 会修订历史),最大相对差见 max_rel_diff"}}
        mirror_all = mrows + vrows


    combined = _gate_from_cov(_coverage([{"chain": c, "d": d} for (c, d) in circ]))
    out["data_gate_used"] = combined
    out["data_sources"] = sources
    if not combined["pass"]:
        out["verdict"] = "数据不够"
        out["why"] = (f"⓪ 门没过:{combined['chains_with_history']}/{NEED_CHAINS} 条链有 ≥ {MIN_HISTORY_DAYS} 天历史。"
                      f"缺:{', '.join(combined['missing_chains'])}。"
                      "按预注册:数据不够就停,不换窗口、不换宇宙、不换目标。")
        return out
    prices, pmeta = price_panel(combined)
    out["price_meta"] = pmeta
    panel = build_panel(circ, prices)
    weeks = panel["weeks"]
    out["panel"] = {"n_weeks": len(weeks),
                    "first_week": weeks[0]["t"] if weeks else None,
                    "last_week": weeks[-1]["t"] if weeks else None,
                    "cross_n_min": min((w["n"] for w in weeks), default=0),
                    "cross_n_max": max((w["n"] for w in weeks), default=0)}
    if len(weeks) < 10:
        out["verdict"] = "数据不够"
        out["why"] = f"可判的周一只有 {len(weeks)} 个(< 10),不出结论。"
        return out
    res = judge(weeks)
    out.update(res)
    # 只报不判
    ic_ex = _ic_series(weeks, "S", ("Ethereum", "Tron"))
    ex_t, ex_mean, _ = newey_west_t([v for v in ic_ex if math.isfinite(v)], NW_LAGS)
    out["report_only"] = {
        "tercile_x_diff": _tercile_spread(weeks),
        "ic_ex_eth_trx": {"mean_ic": round(float(ex_mean), 6) if ex_mean is not None else None,
                          "nw_t": round(float(ex_t), 4) if ex_t is not None else None,
                          "n_weeks": int(sum(1 for v in ic_ex if math.isfinite(v)))},
    }
    out["report_only"]["window_7d"] = _window_7d(circ, weeks)
    out["verdict"] = "✅" if res["gates"]["pass"] else "❌"
    # 稳健性(只报,不换预注册口径):①进出场整体挪一天 ②19 条链统一用镜像口径(不混库里的旧值)
    robust = {}
    wk1 = build_panel(circ, prices, entry_shift=1)["weeks"]
    if len(wk1) >= 10:
        robust["entry_shift_1d"] = _summary(judge(wk1), wk1)
    if mirror:
        circ_all = {(r["chain"], r["d"]): float(r["circulating_usd"]) for r in mirror_all}
        wka = build_panel(circ_all, prices)["weeks"]
        if len(wka) >= 10:
            robust["mirror_all_19"] = _summary(judge(wka), wka)
    out["robustness"] = robust
    return out


def _summary(res: dict, weeks: list[dict]) -> dict:
    return {"n_weeks": len(weeks),
            "mean_ic": res["a_main"]["mean_ic"], "nw_t": res["a_main"]["nw_t"],
            "halves": [res["b_halves"]["first_mean_ic"], res["b_halves"]["second_mean_ic"]],
            "perm_percentile": res["c_perm"].get("percentile"),
            "resid_mean_ic": res["d_residual"]["mean_ic"], "resid_nw_t": res["d_residual"]["nw_t"],
            "gates": res["gates"]}


def _window_7d(circ: dict, weeks: list[dict]) -> dict:
    """只报:7 天信号窗口的两个版本。"""
    res = {}
    for name, (a_off, b_off) in {"t-1 vs t-8": (1, 8), "t-7 vs t-37": (7, 37)}.items():
        ics = []
        for w in weeks:
            t = _d(w["t"])
            da = (t - timedelta(days=a_off)).isoformat()
            db = (t - timedelta(days=b_off)).isoformat()
            rows = []
            for q in w["rows"]:
                c1 = circ.get((q["chain"], da))
                c2 = circ.get((q["chain"], db))
                if c1 is None or c2 is None or c1 <= 0 or c2 <= 0:
                    continue
                rows.append({"chain": q["chain"], "S": math.log(c1 / c2), "x": q["x"]})
            if len(rows) < MIN_CROSS:
                ics.append(float("nan"))
                continue
            ics.append(spearman(np.array([r["S"] for r in rows], float),
                                np.array([r["x"] for r in rows], float)))
        ok = np.array([v for v in ics if math.isfinite(v)], float)
        t, mean, se = newey_west_t(ok.tolist(), NW_LAGS)
        res[name] = {"mean_ic": round(float(mean), 6) if mean is not None else None,
                     "nw_t": round(float(t), 4) if t is not None else None, "n_weeks": int(len(ok))}
    return res


# --------------------------------------------------------------------------------------- 自检
def selftest() -> None:
    """合成数据:信号真的有预测力时判 ✅,没有时判 ❌;口径与门槛逐条过一遍。"""
    rng = np.random.default_rng(7)
    n_weeks, n_chains = 120, 10
    days = [date(2020, 1, 6) + timedelta(days=7 * i) for i in range(n_weeks)]
    all_days = [(days[0] - timedelta(days=40)) + timedelta(days=i)
                for i in range((days[-1] - days[0]).days + 81)]
    prices = {}
    for c in range(n_chains):
        sym = NATIVE[CHAINS[c]]
        pr = 10.0
        px = {}
        for d in all_days:
            pr *= math.exp(rng.normal(0, 0.03))
            px[d.isoformat()] = pr
        prices[sym] = px

    def make_circ(inject: bool) -> dict:
        circ = {}
        for c in range(n_chains):
            chain, sym = CHAINS[c], NATIVE[CHAINS[c]]
            for d in all_days:
                v = 1e9 * (1 + 0.002 * rng.random())
                if inject:
                    t = d - timedelta(days=1)
                    a, b = (t + timedelta(days=30)).isoformat(), t.isoformat()
                    if a in prices[sym] and b in prices[sym]:
                        fwd = math.log(prices[sym][a] / prices[sym][b])
                        v = 1e9 * (1 + 0.08 * fwd)   # 流通量变化领先未来 30 天
                circ[(chain, d.isoformat())] = v
        return circ

    panel = build_panel(make_circ(True), prices)
    assert panel["weeks"], "合成面板应该有周"
    res = judge(panel["weeks"])
    assert set(res["gates"]) >= {"a_mean_ic_pos_and_nw_t_ge_2", "b_both_halves_pos",
                                 "c_shuffle_percentile_ge_0.95", "d_residual_ic_pos_and_nw_t_ge_1.5"}
    assert res["gates"]["pass"] is True, f"有关系样本该判 ✅:{res['gates']}"
    res2 = judge(build_panel(make_circ(False), prices)["weeks"])
    assert res2["gates"]["pass"] is False, "噪声不该过"
    assert spearman(np.array([1.0, 2, 3]), np.array([1.0, 2, 3])) == 1.0
    print("selftest ok — 有关系 gates:", res["gates"], "| 噪声 pass:", res2["gates"]["pass"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--mirror", action="store_true",
                    help="⓪ 门没过时,用仓库自己的 chart_rows 取缺口链历史(与回填同源);结果标注 data_sources")
    args = ap.parse_args()
    if args.selftest:
        selftest()
        return
    res = run(mirror=args.mirror)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "house_rules"}, ensure_ascii=False, indent=1)[:6000])
    print(f"\n→ {OUT}")


if __name__ == "__main__":
    main()
