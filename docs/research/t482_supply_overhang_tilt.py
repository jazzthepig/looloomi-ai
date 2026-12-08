#!/usr/bin/env python3
"""T-482(lane-a):② 的一个「因」—— 未来供给压顶(forward_supply_risk ≥ 0.5)的名字低配,
在等权面板之上有没有「挑的能力」。按时点 / 随机倾斜本底 / 按 regime 分开。

## 这本账落在哪一层(DESIGN_KERNEL 问题 0)

  0a. 层 = ②(在 ① 的持仓面板内做倾斜),不是 ③(敞口)、不是 ④(纯 alpha)。
      ① 的底 = 当日 CIS 加密宇宙等权(满仓、多头、现货),倾斜只改权重,不加不减仓、不做空。
  0b. 读的是「因」:forward_supply_risk 是未来的解锁供给日程(供给侧的事实),
      不是价格/均线/评分的反射。但 ④ 的代理(流通量 30 日增速)是**已经发生的供给**,
      与「未来解锁」不是一回事 —— 报告里必须写明它只是代理。
  0c. 不是传统资管的老路:没有资产类别分桶、没有风险平价、没有门控加杠杆、
      没有回测挑规则机器(力度固定为「高压顶名权重减半」,不网格、不搜参)。

## 预注册(写死在跑之前;改动任何一项 = 新起点)

  判据(卡上的原文,不可事后改):
      随机倾斜本底分位 ≥ 0.95 且剔除任一单名后仍 ≥ 0.90 ⇒ 「有挑的信息」;否则「没有」。
  ① 描述层:高压顶(forward_supply_risk ≥ 0.5)名字的 30 天收益,对**同日**等权面板的超额;
      同时给命中率、按名字聚类后的有效样本量(每名一个均值)、以及逐个剔除 5 个高压顶名的稳健性。
  ② 倾斜账本:底 = 当日 CIS 加密宇宙等权;倾斜 = 高压顶名权重减半、其余等比放大;
      周调仓(每周一 UTC 收盘)、成本 10bp;报全段与 2026-07-15 → 2026-11-07 的总收益、对底超额、最大回撤。
  ③ 随机倾斜本底:用生产的 `src/data/signals/cis_tilt.py::random_tilt_null`
      (S-975 同一把尺:同底、同力度、同调仓日程与成本,只把当天的信号在币之间打乱),≥ 200 次抽样。
  ④ 更长的按时点代理:`coin_supply_daily` 的流通量 30 日增速(只用当日及以前)当「供给压顶」代理,
      2023 起同一套倾斜与本底,判据同 ③。
  ⑤ 按 `regime_daily` 当日标签分开报 ②③ 的超额(判据用全体)。
  ⑥ 前向预期 3–5 条写在跑之前:`docs/research/scenarios/lane-a-T-482.json`。

## 口径来源(不自己另写一份)

  底 / 倾斜 / 随机本底   `src/data/signals/cis_tilt.py`(:random_tilt_null, :tilted_weights, :capped_weights 同函数)
  分位                  `src/data/evaluation/apparatus.py`(:percentile_of 等)
  仓位记账              `src/data/accounting/nav_kernel.py`(:run_nav,10bps 成本)

## 只读

  不写任何生产表、不改 src/。读库只经 anon(SUPABASE_URL / SUPABASE_KEY 环境变量)。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

# ── 现行规则(RULEBOOK「研究前三问」+ 周期口径)────────────────────────────────────────────────────
HOUSE_RULES = {
    "layer": "② —— 在 ① 的持仓面板(当日 CIS 加密宇宙等权)内做倾斜;满仓多头现货,不改敞口、不做空",
    "ruler": "① 对底的超额 + S-975 随机倾斜本底分位(≥0.95 且剔除任一单名后仍 ≥0.90 ⇒ 有挑的信息)",
    "uses": ["EXPOSURE", "CYCLE"],
    "rulings": {
        "① 只做多现货": "碰到但不改:底与倾斜都是现货多头,权重恒为正;没有空头腿、没有杠杆",
        "条件 = 盯不是单": "碰到 ⇒ 本账只是检验「这个因值不值得倾斜」,不是下单指令;"
                          "进不进、什么时候动是 ⓪ 与 Jazz 的事",
        "空单是票、要 ⓪ 签名": "没碰:高压顶名是减配(降到一半),不是做空;敞口层没动",
        "不提前止盈": "没碰:本账没有出场/止盈规则,只调权重",
    },
    "varies": {
        "随机倾斜本底的底与力度": "S-975 —— 同一个底、同一把力度(高压顶名 ×0.5)、同一个周一节奏、"
                                   "同一个 10bps 成本,只把当天的信号在币之间打乱",
        "回看窗口": "S-956 —— 申报每个回看窗口的作用;30 日供给增速只作「描述/代理」,不当进场依据",
        "回本时间": "S-949/S-950 —— 本账用「对底的超额」与回撤作尺,不另写回本时间",
    },
    "lookbacks": {
        "fwd30": (30, "describe"),
        "supply30": (30, "describe"),
        "mcap_prev1": (1, "tilt"),
    },
}

TABLES = [
    "cause_snapshots_daily",
    "cis_standard_outcomes",
    "regime_daily",
    "coin_supply_daily",
    "asset_mcap_daily",
    "ohlcv_daily_canonical",
]


def _env() -> tuple[str, str]:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    if not url or not key:
        print("缺 SUPABASE_URL / SUPABASE_KEY —— 退出", file=sys.stderr)
        sys.exit(2)
    return url.rstrip("/"), key


def _rest_get(url: str, key: str, path: str, params: dict | None = None,
              extra_headers: dict | None = None) -> tuple[list[dict], dict]:
    """GET /rest/v1/<path>,返回 (行, 响应头)。只读。"""
    q = urllib.parse.urlencode(params or {}, safe="(),.*:")
    full = f"{url}/rest/v1/{path}" + (f"?{q}" if q else "")
    req = urllib.request.Request(full, method="GET")
    req.add_header("apikey", key)
    req.add_header("Authorization", f"Bearer {key}")
    for k, v in (extra_headers or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=120) as r:
        body = r.read().decode("utf-8")
        hdrs = {k.lower(): v for k, v in r.headers.items()}
    rows = json.loads(body) if body else []
    return (rows if isinstance(rows, list) else []), hdrs


def fetch_all(url: str, key: str, table: str, params: dict | None = None,
              page: int = 1000, order: str = "id.asc") -> list[dict]:
    """分页读全表。**每页 ≤ 1000 行**,带 order=(主键),页与页之间不漂。"""
    out: list[dict] = []
    lo = 0
    while True:
        p = dict(params or {})
        p["order"] = order
        p["limit"] = str(page)
        rows, _ = _rest_get(url, key, table, p, {"Range": f"{lo}-{lo + page - 1}",
                                                 "Range-Unit": "items"})
        if not rows:
            break
        out.extend(rows)
        lo += len(rows)
        if len(rows) < page:
            break
    return out


def count_exact(url: str, key: str, table: str, params: dict | None = None) -> int | None:
    """精确行数(Prefer: count=exact,只取 1 行)。"""
    p = dict(params or {})
    p["limit"] = "1"
    _, hdrs = _rest_get(url, key, table, p, {"Prefer": "count=exact"})
    cr = hdrs.get("content-range", "")
    if "/" in cr:
        tail = cr.split("/")[-1].strip()
        return int(tail) if tail.isdigit() else None
    return None


def cmd_probe() -> None:
    """探针:覆盖率 / 日期范围 / 每天的宇宙大小。"""
    url, key = _env()
    print(f"url_host={urllib.parse.urlparse(url).netloc} key_len={len(key)}")

    def q(label, table, params=None, order="id.asc"):
        n = count_exact(url, key, table, params)
        rows, _ = _rest_get(url, key, table, dict(params or {}, limit="1", order=order))
        print(f"{label}: n={n} sample={json.dumps(rows[0], ensure_ascii=False, default=str)[:220] if rows else None}")
        return n

    q("cause_snapshots_daily 全部", "cause_snapshots_daily")
    q("  fsr>=0.5", "cause_snapshots_daily", {"forward_supply_risk": "gte.0.5"})
    q("  fsr>=0.5 且 snapshot_date>=2026-07-15", "cause_snapshots_daily",
      {"forward_supply_risk": "gte.0.5", "snapshot_date": "gte.2026-07-15"})
    rows, _ = _rest_get(url, key, "cause_snapshots_daily",
                        {"forward_supply_risk": "gte.0.5", "select": "symbol,snapshot_date,forward_supply_risk",
                         "order": "snapshot_date.asc,symbol.asc", "limit": "1000"})
    syms = sorted({r["symbol"] for r in rows})
    print(f"  高压顶名字({len(syms)}): {syms}")
    dates = sorted({r["snapshot_date"] for r in rows})
    print(f"  高压顶出现的 snapshot_date 数={len(dates)} 首={dates[0] if dates else None} 末={dates[-1] if dates else None}")

    q("cis_standard_outcomes 全部", "cis_standard_outcomes", None, "d.asc,symbol.asc")
    q("  grp=crypto", "cis_standard_outcomes", {"grp": "eq.crypto"}, "d.asc,symbol.asc")
    rows, _ = _rest_get(url, key, "cis_standard_outcomes",
                        {"select": "symbol,d,asset_class,grp,provenance", "order": "d.asc", "limit": "3"})
    print("  最早3行:", json.dumps(rows, ensure_ascii=False))
    for day in ("2023-06-01", "2024-06-03", "2025-06-02", "2026-08-03"):
        n = count_exact(url, key, "cis_standard_outcomes", {"d": f"eq.{day}", "grp": "eq.crypto"})
        n2 = count_exact(url, key, "cis_standard_outcomes", {"d": f"eq.{day}"})
        print(f"  {day}: crypto={n} all={n2}")

    q("regime_daily 全部", "regime_daily", None, "d.asc")
    rows, _ = _rest_get(url, key, "regime_daily", {"select": "d,regime_db", "order": "d.desc", "limit": "3"})
    print("  最近3行:", json.dumps(rows, ensure_ascii=False))

    q("coin_supply_daily 全部", "coin_supply_daily", None, "d.asc,coin_id.asc")
    for day in ("2023-06-01", "2024-06-03", "2026-08-03", "2026-12-07"):
        n = count_exact(url, key, "coin_supply_daily", {"d": f"eq.{day}"})
        print(f"  {day}: n={n}")

    q("asset_mcap_daily 全部", "asset_mcap_daily", None, "d.asc,symbol.asc")
    for day in ("2023-06-01", "2026-08-03"):
        n = count_exact(url, key, "asset_mcap_daily", {"d": f"eq.{day}"})
        print(f"  {day}: n={n}")

    q("ohlcv_daily_canonical 全部", "ohlcv_daily_canonical", None, "trade_date.asc,symbol.asc")
    for day in ("2023-06-01", "2026-08-03"):
        n = count_exact(url, key, "ohlcv_daily_canonical", {"trade_date": f"eq.{day}"})
        print(f"  {day}: n={n}")
    rows, _ = _rest_get(url, key, "ohlcv_daily_canonical",
                        {"select": "symbol,asset_class,source", "asset_class": "eq.Crypto", "limit": "5"})
    print("  crypto 样本:", json.dumps(rows, ensure_ascii=False))


def cmd_probe2() -> None:
    """探针 2:日期边界 / 重复 / 宇宙口径。"""
    url, key = _env()

    def one(table, params, order="id.asc"):
        rows, _ = _rest_get(url, key, table, dict(params, limit="1", order=order))
        return rows[0] if rows else None

    def allrows(table, params, order=None, cap=1000):
        p = dict(params, limit=str(cap))
        if order:
            p["order"] = order
        rows, _ = _rest_get(url, key, table, p)
        return rows

    # Q1 cis_standard_outcomes 的日期边界
    print("Q1 outcomes 最早日:", one("cis_standard_outcomes", {"grp": "eq.crypto", "select": "d,symbol"},
                                    "d.asc,symbol.asc"))
    print("Q1 outcomes 最新日:", one("cis_standard_outcomes", {"grp": "eq.crypto", "select": "d,symbol"},
                                    "d.desc,symbol.asc"))
    for day in ("2026-11-05", "2026-11-06", "2026-11-08", "2026-11-09"):
        print(f"   {day}: crypto n={count_exact(url, key, 'cis_standard_outcomes', {'d': f'eq.{day}', 'grp': 'eq.crypto'})}")

    # Q2 coin_supply_daily 边界
    print("Q2 supply 最早:", one("coin_supply_daily", {"select": "d,coin_id,circulating_supply"}, "d.asc,coin_id.asc"))
    print("Q2 supply 最新:", one("coin_supply_daily", {"select": "d,coin_id,circulating_supply"}, "d.desc,coin_id.asc"))
    print("Q2 supply distinct coin_id (2026-12-07) =",
          len({r["coin_id"] for r in allrows("coin_supply_daily", {"select": "coin_id", "d": "eq.2026-12-07"},
                                             order="coin_id.asc")}))
    print("Q2 supply 2026-12-07 行数:", count_exact(url, key, "coin_supply_daily", {"d": "eq.2026-12-07"}))

    # Q3 asset_mcap_daily 重复 / 来源
    print("Q3 mcap 2026-08-03 行数:", count_exact(url, key, "asset_mcap_daily", {"d": "eq.2026-08-03"}))
    print("Q3 mcap 2026-08-03 distinct symbol:",
          len({r["symbol"] for r in allrows("asset_mcap_daily", {"d": "eq.2026-08-03", "select": "symbol,source"},
                                            order="symbol.asc")}))
    print("Q3 mcap BTC 2026-08-03:", allrows("asset_mcap_daily",
                                          {"d": "eq.2026-08-03", "symbol": "eq.BTC", "select": "symbol,coin_id,price,mcap,source"}))

    # Q4 ohlcv canonical 去重
    print("Q4 ohlcv BTC 2026-08-03:", allrows("ohlcv_daily_canonical",
                                          {"trade_date": "eq.2026-08-03", "symbol": "eq.BTC", "select": "symbol,close,source,asset_class"}))
    print("Q4 ohlcv crypto distinct symbol 2026-08-03:",
          len({r["symbol"] for r in allrows("ohlcv_daily_canonical",
                                            {"trade_date": "eq.2026-08-03", "asset_class": "eq.Crypto", "select": "symbol"})}))
    print("Q4 ohlcv APT 2026-08-03:", allrows("ohlcv_daily_canonical",
                                          {"trade_date": "eq.2026-08-03", "symbol": "eq.APT", "select": "symbol,close,source"}))

    # Q5 宇宙口径:等权 a_ret 是否等于 panel_fwd_30d
    for day in ("2026-08-03", "2026-09-01"):
        rows = allrows("cis_standard_outcomes", {"d": f"eq.{day}", "grp": "eq.crypto",
                                                "select": "symbol,a_ret,panel_fwd_30d,alpha,b_ret,asset_class"})
        vals = [r["a_ret"] for r in rows if r["a_ret"] is not None]
        pv = {r["panel_fwd_30d"] for r in rows}
        print(f"Q5 {day}: n={len(rows)} 等权 a_ret={sum(vals)/len(vals):.6f} panel_fwd_30d={pv}")

    # Q6 高压顶 5 名在 outcomes 里的覆盖
    for sym in ("APT", "HYPE", "ONDO", "OP", "SUI"):
        n = count_exact(url, key, "cis_standard_outcomes", {"symbol": f"eq.{sym}", "grp": "eq.crypto"})
        print(f"Q6 {sym}: outcomes crypto 行数={n}")


def cmd_probe3() -> None:
    """探针 3:情景文件能用的机读变量(state_daily / macro_daily / ohlcv_daily)。"""
    url, key = _env()

    def try_table(t, params=None, order=None):
        p = dict(params or {}, limit="20")
        if order:
            p["order"] = order
        try:
            rows, _ = _rest_get(url, key, t, p)
            return rows
        except urllib.error.HTTPError as e:
            print(f"  {t}: HTTP {e.code}")
            return None

    print("state_daily 样本:", json.dumps(try_table("state_daily", {"entity": "eq.panel"}, "d.desc"), ensure_ascii=False)[:1500])
    print("macro_daily 样本:", json.dumps(try_table("macro_daily", {}, "d.desc"), ensure_ascii=False)[:800])
    rows = try_table("state_daily", {"select": "feature", "entity": "eq.panel", "limit": "200"})
    if rows:
        print("panel features:", sorted({r["feature"] for r in rows})[:60])
    rows = try_table("macro_daily", {"select": "series", "limit": "200"})
    if rows:
        print("macro series:", sorted({r["series"] for r in rows})[:60])
    print("ohlcv_daily APT:", json.dumps(try_table("ohlcv_daily", {"symbol": "eq.APT", "source": "eq.binance_hist"}, "d.desc"), ensure_ascii=False)[:400])


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "--probe"
    if cmd == "--probe":
        cmd_probe()
    elif cmd == "--probe2":
        cmd_probe2()
    elif cmd == "--probe3":
        cmd_probe3()
    elif cmd == "--selftest":
        cmd_selftest()
    elif cmd == "--run":
        cmd_run()
    elif cmd == "--merge":
        cmd_merge()
    else:
        print(f"未知参数 {cmd}", file=sys.stderr)
        sys.exit(2)
