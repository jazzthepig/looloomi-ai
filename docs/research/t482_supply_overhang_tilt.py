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
      没有回测挑规则机器(力度固定为「高压顶名减配」,不网格、不搜参)。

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

  ## 预注册补记(2026-12-09 跑之前,看过数据、**未看过任何收益结果**)

  * 判据窗口 = **主窗口 2026-07-15 → 2026-11-07**(与 Seth 描述性读数同窗);
    全段 2026-07-15 → 2026-12-08 另报,**不参与判定**。
  * 底与倾斜的时点口径(照生产 ① 的读法):再平衡日 d 的权重用 **d−1 的宇宙**(市值口径 d−1),
    倾斜信号用 **d−1 的快照**(cause_snapshots_daily 的 snapshot_date ≤ d−1 的最新一条)。
    高压顶名单在 138 天里一次没变(690 = 5×138),所以 lag-1 与同日**逐位相同**。
  * 力度:卡上写「高压顶名权重减半」;但本账的倾斜与随机本底必须走**同一把尺**
    (`cis_tilt.tilted_weights`,K=0.5),而该尺把信号先过 `cis_z`(面板内截面 z)。
    二元信号(高压顶=0、其余=1)下,高压顶名的相对乘数 = exp(K·Δz) = exp(−0.5×2.4497) = **0.294**,
    不是 0.5 —— 这不是参数选择,是尺子的形状。实测乘数写进报告;另给「字面减半」一档敏感性。
  * ④ 的代理(卡片原文用 `coin_supply_daily`):该表只有 2026-11-06 → 2026-12-08,
    30 日增速最多 3 个信号日 ⇒ **按卡不可执行**。替代口径 = `asset_mcap_daily` 的
    隐含流通量(mcap ÷ price,同一行同日)30 日增速(只用当日及以前)⇒ 报告里 ④ 标「代理口径」,
    并单列「卡片原文口径 = 不可评(数据不足)」。
  * ④ 的代理阈值(卡上未指定,跑之前定死):30 日流通量增速的**面板内 75 分位**以上算「压顶」。

  ## 预注册补记 2(2026-12-09 第二轮,写在混淆检验腿**跑之前**;已看过 ①②③④ 的结果)

  ④ 的代理腿出了 pct = 1.00(200 次抽样),与主腿 0.87 反向。这个反差必须先排除一个
  **数据层混淆**再写进报告,否则就是把「反转因子」当成「供给信息」交出去:

    H-artifact:`asset_mcap_daily.mcap` 若不是**当天按当天流通量重算**的(滞后/结转),
              则 隐含供给(mcap ÷ 同日价) ≈ const ÷ price ⇒ 「流通量 30 日增速」≡「过去 30 日跌幅」,
              ④ 那条腿测的就是反转,不是供给。

  三条检验腿(同一把尺:同底、同力度、同调仓日程、同成本、同 200 次随机本底;判据同 ③,
  **但全部是探索性、不参与主判语**):
    A `resid`    隐含供给 30 日增速对**过去 30 日收益**做截面回归后的残差,取残差截面 75 分位以上。
                 ⇒ 若 A 仍高分位,供给信息不只是「过去跌得多」的影子。
    B `reversal` 过去 30 日收益截面**最低** 25% 的名字被标记低配(H-artifact 的直接替代品)。
                 ⇒ 若 B 的分位 ≈ ④ 的分位,④ 的高分位是反转因子穿了供给的外衣。
    C `jump`     过去 30 天内隐含流通量**单日正跳变 > 20%** 的名字(真解锁事件)。
                 ⇒ 最贴近「供给压顶」的可用代理;若 C 站不住而 ④ 站得住,说明 ④ 测的是漂移不是事件。

  数据层诊断(同轮输出,不参与判定):corr(隐含供给 1 日变化, 1 日收益)、
  |1 日变化| < 1% 的 symbol-day 占比、逐日截面 corr(供给 30 日增速, 过去 30 日收益)。

  **前向预期(写在这之前)**:情景文件 T-482-6(APT 2027-01-15 收盘 vs 2026-12-08 收盘)与
  T-482-7(2027-01-15 时 APT 的隐含流通量相对 2026-12-08 是否增长)——
  若 ④ 真是供给压顶,则「供给还在增加」且「价格继续弱」应当同时成立;
  若 ④ 是反转,则被标记的名字应先反弹。

## 口径来源(不自己另写一份)

  底 / 倾斜 / 随机本底   `src/data/signals/cis_tilt.py`(:random_tilt_null, :tilted_weights, :cis_z, :is_rebalance_day)
  底仓权重              `src/data/signals/core_cap.py`(:capped_weights —— 与 ① 同一函数、α=1、cap=1.0)
  分位 / 零分布         `src/data/evaluation/apparatus.py`(:null_distribution, :percentile_of)
  仓位记账              `src/data/accounting/nav_kernel.py`(:run_nav,10bps 成本)

## 只读

  不写任何生产表、不改 src/。读库只经 anon(SUPABASE_URL / SUPABASE_KEY 环境变量)。
"""
from __future__ import annotations

import bisect
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.data.accounting.nav_kernel import run_nav  # noqa: E402
from src.data.evaluation.apparatus import null_distribution, percentile_of  # noqa: E402
from src.data.signals.cis_tilt import (  # noqa: E402
    cis_z, is_rebalance_day, random_tilt_null, tilted_weights,
)
from src.data.signals.core_cap import (  # noqa: E402
    COST_BPS, MIN_QUOTED_WEIGHT, capped_weights,
)
try:
    from src.data.signals.track_record import canonical_regime  # noqa: E402
except Exception:            # pragma: no cover —— 归一化是读侧的事:拿不到就退回原始标签,
    canonical_regime = None  #             不在这里另写第二套实现(仓库已有三个,再写就是第四个)

# ── HOUSE_RULES(研究前三问 + 用了哪些规则、改了哪一条)────────────────────────────────────────────
#   CI 口径见 docs/RULEBOOK.md「研究前三问」;`uses` 只能填 house_rules.RULE_SETS 里的名字。
HOUSE_RULES = {
    "layer": "② —— 在 ① 的持仓面板(当日 CIS 加密宇宙等权)之内调权重;不加仓、不减仓、不做空、"
             "不改任何生产表、不改 src/;名册里不新增 pod,只回答「在底之上有没有挑的能力」",
    "ruler": "对底(同窗等权面板)的总超额 + 随机倾斜本底分位(生产 cis_tilt.random_tilt_null:"
             "同底、同力度、同调仓日程、同成本,只把当天的信号在币之间打乱)—— "
             "判据(卡上写死):主窗口分位 ≥ 0.95 且剔除任一单名后仍 ≥ 0.90",
    "uses": ["CYCLE"],
    "rulings": {
        "① 只做多现货": "碰到但不改:底仓与倾斜都只做多现货、权重非负;本卡不新开仓、不加仓、不做空",
        "条件 = 盯不是单": "碰到但不改:「高压顶 ⇒ 低配」在这本账里是回放中的权重调整(与生产同尺);"
                           "前向要变成规则须 Jazz 点头,⓪ 仍是动手的那一层",
        "空单是票、要 ⓪ 签名": "没碰:这本账没有空头腿",
        "不提前止盈": "没碰:账本没有出场 / 止盈规则(只调权重)",
        "200 日线是红旗线": "没碰:回看窗口全部 ≤ 60 日(30 日供给增速 / 30 日收益 / 7 日可持有门)",
    },
    "varies": {
        "高压顶名的倾斜力度": "S-975:走生产 cis_tilt.tilted_weights(K=0.5)同一把尺,不是字面「权重减半」;"
                              "二元信号下高压顶名的相对乘数 = exp(−0.5×2.4497) = 0.294;"
                              "另给「字面减半」一档敏感性(只报数,不参与判定)",
        "④ 的供给口径": "S-978(卡上原文):卡片原文的 coin_supply_daily 只有 2026-11-06 → 2026-12-08,"
                        "30 日增速最多 3 个信号日 ⇒ 按卡不可评;替代口径 = asset_mcap_daily 的隐含流通量"
                        "(mcap ÷ 同日 price)30 日增速,标「代理口径」并单列不可评的一行",
        "regime 标签归一": "S-979:分组前一律过生产的 canonical_regime_strict(track_record 转发);"
                          "原表同窗并存 TIGHTENING / Tightening 两套拼写,不归一会被当成两个 regime",
    },
    "lookbacks": {
        "supply_growth_30d": (30, "tilt"),
        "trailing_return_30d": (30, "tilt"),
        "supply_event_30d": (30, "tilt"),
        "eligible_7d": (7, "data_gate"),
    },
}

# ── 口径(写死) ───────────────────────────────────────────────────────────────────────────────────
OUT_DIR = Path("/Volumes/CometCloudAI/cometcloud-local/research/t482")
CACHE_DIR = OUT_DIR / "cache"
RESULTS_MAC = OUT_DIR / "results.json"
RESULTS_REPO = Path(__file__).resolve().parent / "T-482_supply_overhang_tilt_results.json"

MAIN = ("2026-07-15", "2026-11-07")      # 判定窗口
FULL = ("2026-07-15", "2026-12-08")      # 全段(另报)
PROXY_FROM = "2023-01-01"                # ④ 代理起点
OUTCOMES_LAST = "2026-11-07"            # cis_standard_outcomes 的最后一天;之后用 cis_official_daily 延展宇宙
N_NULL = 200                             # 卡上「≥ 200 次抽样」
PROXY_LOO_K = 5                           # ④ 代理的单名剔除:按被标记次数取前 K 个名字
SEED = 482
K = 0.5                                  # cis_tilt.K
CAP = 1.0                                # cis_tilt.ARM_CAP_U['cap_a1_u']
PROXY_Q = 0.75                           # ④ 代理:流通量 30 日增速的截面分位阈值
HIGH_CUT = 0.5                           # forward_supply_risk ≥ 0.5 算高压顶
LOO_MIN_PCT = 0.90                       # 剔除任一单名后仍要 ≥ 0.90
MAIN_MIN_PCT = 0.95                      # 主判据
REGIME_SPLIT = "2025-05-03"              # regime_daily 的起点;之前用 cis_rebuild_daily.regime
JUMP_THR = 0.20                          # 隐含流通量单日跳变 > 20% ⇒ 多半是数据源改口径
SRC_ALL = ("binance_hist", "coingecko", "coingecko_pro_ohlc", "hyperliquid")
ELIG_WIN = 7                             # Seth 12-09 ①:到 d 为止连续 7 个日历日都有价才算可持有

TABLES = ["cause_snapshots_daily", "cis_standard_outcomes", "regime_daily",
          "coin_supply_daily", "asset_mcap_daily", "ohlcv_daily_canonical"]


# ── 只读 REST ─────────────────────────────────────────────────────────────────────────────────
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
    with urllib.request.urlopen(req, timeout=180) as r:
        body = r.read().decode("utf-8")
        hdrs = {k.lower(): v for k, v in r.headers.items()}
    rows = json.loads(body) if body else []
    return (rows if isinstance(rows, list) else []), hdrs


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


def fetch_paged(url: str, key: str, table: str, params: dict, order: str,
                page: int = 1000) -> list[dict]:
    """分页读全表。**每页 ≤ 1000 行**,带 order=(主键列),页与页之间不漂。
    用 offset/limit 查询参数(不用 Range 头:Range 与 limit 同时给会 416)。"""
    out: list[dict] = []
    lo = 0
    while True:
        p = dict(params)
        p["order"] = order
        p["limit"] = str(page)
        p["offset"] = str(lo)
        try:
            rows, _ = _rest_get(url, key, table, p)
        except urllib.error.HTTPError as exc:
            if exc.code == 416:      # 越界 ⇒ 读完了
                break
            raise
        if not rows:
            break
        out.extend(rows)
        lo += len(rows)
        if len(rows) < page:
            break
    return out


def cached(name: str, fn):
    """产物落 Mac 数据根(不是 /tmp);已存在就复用。"""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    p = CACHE_DIR / f"{name}.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    data = fn()
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


# ── 数据装配 ───────────────────────────────────────────────────────────────────────────────────
def load_data(url: str, key: str) -> dict:
    cause = cached("cause", lambda: fetch_paged(
        url, key, "cause_snapshots_daily",
        {"select": "symbol,snapshot_date,forward_supply_risk"}, "snapshot_date.asc,symbol.asc"))
    outcomes = cached("outcomes", lambda: fetch_paged(
        url, key, "cis_standard_outcomes",
        {"select": "symbol,d,a_ret,panel_fwd_30d", "grp": "eq.crypto", "d": f"gte.{PROXY_FROM}"},
        "d.asc,symbol.asc"))
    regime = cached("regime", lambda: fetch_paged(
        url, key, "regime_daily", {"select": "d,regime_db"}, "d.asc"))
    official = cached("official_empty", lambda: [])      # 占位(旧口径查不到 crypto 类)
    supply_raw = cached("coin_supply", lambda: fetch_paged(
        url, key, "coin_supply_daily", {"select": "d,coin_id,circulating_supply"}, "d.asc,coin_id.asc"))
    # ② regime 两段:regime_daily 只从 2025-05-03 起 ⇒ 之前用 cis_rebuild_daily.regime
    rebuild = cached("rebuild", lambda: fetch_paged(
        url, key, "cis_rebuild_daily",
        {"select": "d,symbol,regime", "d": f"lt.{REGIME_SPLIT}"}, "d.asc,symbol.asc"))

    uni: dict[str, set[str]] = {}
    for r in outcomes:
        uni.setdefault(r["d"], set()).add(r["symbol"])
    uni_from_outcomes = {d: set(v) for d, v in uni.items()}

    # 官方表(cis_official_daily)只有 2026-10-10 起;11-08 之后的宇宙靠它接上。
    # asset_class 是**资产类别**(L1 / DeFi / RWA / …),不是加密身份 ⇒ 旧写法 eq.Crypto 返回空。
    # 口径:先用 11-07 的加密名单反查它们各自的 asset_class,再用 in.(…) 读 11-07 起的全段。
    anchor = set(uni_from_outcomes.get(OUTCOMES_LAST, []))
    probe = cached("official_probe", lambda: fetch_paged(
        url, key, "cis_official_daily",
        {"select": "d,symbol,asset_class", "d": f"eq.{OUTCOMES_LAST}"}, "d.asc,symbol.asc"))
    crypto_classes = sorted({r.get("asset_class") for r in probe
                              if r.get("symbol") in anchor and r.get("asset_class")})
    official = cached("official_cls", lambda: fetch_paged(
        url, key, "cis_official_daily",
        {"select": "d,symbol,asset_class", "asset_class": "in.(" + ",".join(crypto_classes) + ")",
         "d": f"gte.{OUTCOMES_LAST}"}, "d.asc,symbol.asc")) if crypto_classes else []
    official_by_day: dict[str, set[str]] = {}
    for r in official:
        official_by_day.setdefault(r["d"], set()).add(r["symbol"])
    # 重叠日只做一致性核对(outcomes vs 官方表)
    overlap = {d: (uni_from_outcomes[d], official_by_day[d]) for d in official_by_day
               if d in uni_from_outcomes}
    for d, syms_off in official_by_day.items():
        if d > OUTCOMES_LAST:
            uni.setdefault(d, set()).update(syms_off)

    syms = sorted({s for v in uni.values() for s in v})
    # 价格:每个名字只用**一条**序列(Seth 12-09 ②)
    #   有 binance_hist ⇒ 用 binance_hist(同日戳);没有的(HYPE / SKY)⇒ 只用 asset_mcap_daily.price。
    #   `coingecko` 源晚一天(接缝)⇒ 一律不作价,只在接缝证据里读。
    ohlcv = cached("ohlcv_src", lambda: fetch_paged(
        url, key, "ohlcv_daily_canonical",
        {"select": "trade_date,symbol,close,source", "source": "in.(" + ",".join(SRC_ALL) + ")",
         "symbol": "in.(" + ",".join(syms) + ")",
         "trade_date": f"gte.{PROXY_FROM}"}, "trade_date.asc,symbol.asc,source.asc"))
    mcap = cached("mcap_v2", lambda: fetch_paged(
        url, key, "asset_mcap_daily",
        {"select": "d,symbol,price,mcap", "symbol": "in.(" + ",".join(syms) + ")",
         "d": f"gte.{PROXY_FROM}"}, "symbol.asc,d.asc"))

    df_px = pd.DataFrame([(r["trade_date"], r["symbol"], r.get("source"), r.get("close"))
                          for r in ohlcv], columns=["d", "symbol", "source", "close"])
    if len(df_px):
        df_px["close"] = pd.to_numeric(df_px["close"], errors="coerce")
    frames: dict[str, pd.DataFrame] = {}
    for src in SRC_ALL:
        sub = df_px[df_px["source"] == src] if len(df_px) else df_px
        if len(sub) == 0:
            continue
        p = sub.pivot_table(index="d", columns="symbol", values="close", aggfunc="last")
        p.index = pd.to_datetime(p.index)
        frames[src] = p.sort_index()

    mcap_px = pd.DataFrame([(r["d"], r["symbol"], float(r["price"])) for r in mcap
                            if r.get("price")], columns=["d", "symbol", "price"])
    if len(mcap_px):
        mcap_px = mcap_px.pivot_table(index="d", columns="symbol", values="price", aggfunc="last")
        mcap_px.index = pd.to_datetime(mcap_px.index)
        mcap_px = mcap_px.sort_index()
    else:
        mcap_px = pd.DataFrame()

    # 逐名选**一条**序列(不拼接 —— 拼接会在接缝处造假跳变)
    price_source: dict[str, str] = {}
    ser_map: dict[str, pd.Series] = {}
    cand = sorted(set(df_px["symbol"]) | set(mcap_px.columns)) if len(df_px) or len(mcap_px) else []
    for s in cand:
        if "binance_hist" in frames and s in frames["binance_hist"].columns:
            ser, src = frames["binance_hist"][s], "binance_hist"
        elif s in mcap_px.columns:
            ser, src = mcap_px[s], "asset_mcap_daily.price"
        else:
            continue
        price_source[s] = src
        ser_map[s] = ser
    px = pd.concat(ser_map, axis=1).sort_index() if ser_map else pd.DataFrame()

    supply = pd.DataFrame([(r["d"], r["symbol"], r["mcap"] / r["price"]) for r in mcap
                           if r.get("mcap") and r.get("price")],
                          columns=["d", "symbol", "supply"])
    if len(supply):
        supply = supply.pivot_table(index="d", columns="symbol", values="supply", aggfunc="last")
        supply.index = pd.to_datetime(supply.index)
        supply = supply.sort_index()

    return {
        "cause": cause, "outcomes": outcomes, "regime": regime, "supply_raw": supply_raw,
        "rebuild": rebuild,
        "universe": {d: sorted(v) for d, v in uni.items()},
        "universe_from_outcomes": {d: sorted(v) for d, v in uni_from_outcomes.items()},
        "official_by_day": {d: sorted(v) for d, v in official_by_day.items()},
        "crypto_classes": crypto_classes,
        "overlap_check": {d: {"outcomes": sorted(a), "official": sorted(b),
                              "only_outcomes": sorted(a - b), "only_official": sorted(b - a)}
                          for d, (a, b) in overlap.items()},
        "px": px, "supply": supply,
        "px_by_src": frames, "mcap_px": mcap_px, "price_source": price_source,
        "n_px_rows": len(ohlcv), "n_mcap_rows": len(mcap),
    }


def snapshot_high(cause: list[dict]) -> tuple[dict[str, set[str]], dict[str, set[str]], list[str]]:
    """快照日 → 高压顶名字(fsr ≥ 0.5) / 其余名字(fsr < 0.5)。返回 (high, low, 日期序)。"""
    high: dict[str, set[str]] = {}
    low: dict[str, set[str]] = {}
    for r in cause:
        fsr = r.get("forward_supply_risk")
        d, s = r.get("snapshot_date"), r.get("symbol")
        if d is None or s is None or fsr is None:
            continue
        (high if float(fsr) >= HIGH_CUT else low).setdefault(d, set()).add(s)
    dates = sorted(set(high) | set(low))
    return high, low, dates


def universe_prev(universe: dict[str, list[str]], dates_sorted: list[str], d: str) -> list[str]:
    """d−1 的宇宙(照生产 ①:市值口径 d−1)。"""
    i = bisect.bisect_left(dates_sorted, d) - 1
    if i < 0:
        return []
    return universe.get(dates_sorted[i], [])


def build_eligible(px: pd.DataFrame, win: int = ELIG_WIN) -> tuple[pd.DataFrame, dict]:
    """按时点可持有(Seth 12-09 ①):到 d 为止**连续 win 个日历日都有价**。
    返回 (日期 × 名字 的布尔表, 每个名字的首个可持有日)。"""
    if len(px) == 0:
        return pd.DataFrame(), {}
    cal = pd.date_range(px.index.min(), px.index.max(), freq="D")
    p = px.reindex(cal)
    has = p.notna()
    cnt = has.astype(int)
    for k in range(1, win):
        cnt = cnt.add(has.shift(k, fill_value=False).astype(int), fill_value=0)
    elig = cnt >= win
    first = {}
    for s in elig.columns:
        ok = elig.index[elig[s].to_numpy(dtype=bool)]
        first[s] = str(ok[0].date()) if len(ok) else None
    return elig, first


def build_mcap_prev(px: pd.DataFrame, universe: dict[str, list[str]],
                    dates_sorted: list[str],
                    elig: pd.DataFrame | None = None) -> pd.DataFrame:
    """把「d−1 的宇宙 ∩ 当日可持有」写成 1.0 / NaN 的伪市值表 ——
    capped_weights(α=1, cap=1.0) 读出等权。底仓与倾斜账本用同一份可持有名单。"""
    mc = pd.DataFrame(np.nan, index=px.index, columns=px.columns)
    for d in px.index:
        prev = set(universe_prev(universe, dates_sorted, d.strftime("%Y-%m-%d")))
        if not prev:
            continue
        if elig is not None and len(elig):
            e = set(elig.columns[elig.loc[d].to_numpy(dtype=bool)]) if d in elig.index else set()
        else:
            e = set(px.columns)
        for s in px.columns:
            if s in prev and s in e:
                mc.loc[d, s] = 1.0
    return mc


def seam_evidence(frames: dict, mcap_px: pd.DataFrame, only: set[str] | None = None) -> dict:
    """接缝证据:① 每个源 vs `asset_mcap_daily.price`(同日戳的标尺)的逐日相对差;
    ② 「朴素拼接」(把各源按日期顺序拼起来)的日收益 vs 标尺的日收益 ⇒ 假跳变。"""
    out: dict = {"src_vs_mcap": {}, "naive_splice": {}}
    if len(mcap_px) == 0:
        return out
    for src, f in frames.items():
        for s in f.columns:
            if s not in mcap_px.columns:
                continue
            if only is not None and s not in only:
                continue
            j = pd.concat([f[s].rename("a"), mcap_px[s].rename("b")], axis=1).dropna()
            if len(j) < 5:
                continue
            rel = (j["a"] / j["b"] - 1.0).abs()
            out["src_vs_mcap"][f"{s}|{src}"] = {
                "n": int(len(j)), "max_abs_rel": float(rel.max()),
                "median_abs_rel": float(rel.median()),
                "share_lt_0.1pct": float((rel < 0.001).mean())}
    for s in sorted(mcap_px.columns):
        if s not in mcap_px or len(mcap_px) == 0:
            continue
        if only is not None and s not in only:
            continue
        parts = []
        for src in SRC_ALL:
            if src in frames and s in frames[src].columns:
                parts.append(frames[src][s].dropna())
        if len(parts) < 2:
            continue
        ser = pd.concat(parts).sort_index()
        ser = ser[~ser.index.duplicated(keep="last")]
        canon = mcap_px[s].reindex(ser.index)
        chg, cchg = ser.pct_change(), canon.pct_change()
        rows = []
        for t in ser.index:
            a, b = chg.get(t), cchg.get(t)
            if a is None or b is None or pd.isna(a) or pd.isna(b):
                continue
            rows.append({"d": str(t.date()), "splice_pct": float(a), "canonical_pct": float(b),
                         "gap_pp": float(a - b)})
        rows.sort(key=lambda r: -abs(r["gap_pp"]))
        out["naive_splice"][s] = {"n": len(rows), "worst": rows[:6]}
    return out


def core_orders(px: pd.DataFrame, mc: pd.DataFrame, days: list[pd.Timestamp],
                start: pd.Timestamp) -> dict[pd.Timestamp, dict[str, float]]:
    """与 `cis_tilt.random_tilt_null` 内部完全同构的底仓订单(周一 + 起点日)。"""
    out: dict[pd.Timestamp, dict[str, float]] = {}
    for d in days:
        if not is_rebalance_day(d, start):
            continue
        row = px.loc[d]
        m = mc.loc[d] if d in mc.index else None
        avail = {}
        for s in px.columns:
            if pd.isna(row.get(s)):
                continue
            if m is None or pd.isna(m.get(s)):
                continue
            avail[s] = 1.0
        if avail:
            out[d] = capped_weights(avail, 1.0, cap=CAP)
    return out


def zs_from_signal(core: dict, signal: dict[pd.Timestamp, dict[str, float]]) -> dict:
    zs = {}
    for d, w in core.items():
        sc = dict(signal.get(d) or {})
        zs[d] = cis_z(sc, list(w))
    return zs


def nav_book(px: pd.DataFrame, orders: dict, days: list[pd.Timestamp], label: str = "t482"):
    return run_nav(px, orders, cost_bps=COST_BPS, min_quoted_weight=MIN_QUOTED_WEIGHT,
                   label=label, renormalize_to_quoted=False, days=days)


def total_of(book: list[dict]) -> float:
    return float(book[-1]["nav"] - 1.0) if book else 0.0


def max_dd(book: list[dict]) -> float:
    navs = np.array([b["nav"] for b in book], dtype=float)
    if len(navs) == 0:
        return 0.0
    return float((navs / np.maximum.accumulate(navs) - 1.0).min())


def regime_split(book_rows: list[dict], base_rows: list[dict], reg_of: dict) -> dict:
    """按当日 regime 标签拆超额(各自复利)。"""
    out: dict[str, dict] = {}
    # 键型归一:账本里的 d 是 pandas.Timestamp,regime_map 的键是 DB 的 'YYYY-MM-DD' 字符串
    days = [str(b["d"])[:10] for b in book_rows]
    for reg in sorted({reg_of.get(d) for d in days if reg_of.get(d)}):
        idx = [i for i, d in enumerate(days) if reg_of.get(d) == reg]
        if not idx:
            continue
        b = c = 1.0
        for i in idx:
            b *= (1 + book_rows[i]["ret"])
            c *= (1 + base_rows[i]["ret"])
        out[reg] = {"n_days": len(idx), "book_total": b - 1, "base_total": c - 1,
                    "excess": (b - 1) - (c - 1)}
    return out


def null_draws(core: dict, zs: dict, px: pd.DataFrame, days: list[pd.Timestamp],
               core_total: float, reg_of: dict | None = None, base_rows: list[dict] | None = None,
               n: int = N_NULL, seed: int = SEED) -> tuple[np.ndarray, dict]:
    """随机倾斜本底:同底、同力度(K=0.5)、同调仓日程与成本,只把当天的 z 在币之间打乱。
    零分布用 apparatus.null_distribution;分位用 apparatus.percentile_of。"""
    per_reg: dict[str, list[float]] = {}

    def one(rng) -> float:
        orders = {}
        for d, w in core.items():
            keys = list(zs[d])
            vals = rng.permutation(np.array([zs[d][s] for s in keys], dtype=float))
            orders[d] = tilted_weights(w, dict(zip(keys, vals.tolist())), cap=CAP)
        rows = nav_book(px, orders, days, label="null")
        ex = total_of(rows) - core_total
        if reg_of is not None and base_rows is not None:
            for reg, v in regime_split(rows, base_rows, reg_of).items():
                per_reg.setdefault(reg, []).append(v["excess"])
        return ex

    draws = null_distribution(one, n, seed)
    return draws, {reg: np.array(v) for reg, v in per_reg.items()}


# ── ② regime 两段(2025-05-03 分界) ───────────────────────────────────────────────────────────
def regime_map(data: dict) -> tuple[dict[str, str], dict[str, int], dict]:
    """当日 regime 标签:≥2025-05-03 用 regime_daily.regime_db;之前用 cis_rebuild_daily.regime。
    返回 (d → regime, 来源统计, 细节)。

    S-979:标签一律先过生产的 canonical_regime_strict(track_record.canonical_regime 转发)。
    原表同窗并存两套拼写(TIGHTENING / Tightening、RISK_OFF / Risk-Off、NEUTRAL / Neutral)
    —— 不归一就会被当成不同 regime 分组,而它们其实是同一段行情(S-PINE 的老坑:
    EASING 与 Easing 被当成两个 regime,α 差 4pp;RISK_ON 与 Risk-On 差 12pp 且符号相反)。"""
    m: dict[str, str] = {}
    src: dict[str, int] = {"regime_daily": 0, "cis_rebuild_daily": 0}
    conflicts: dict[str, int] = {}
    noncanon: dict[str, int] = {}
    n_unrecognized = 0

    def _put(d: str, v: str, which: str) -> None:
        nonlocal n_unrecognized
        if canonical_regime is None:    # 拿不到生产的归一化器 ⇒ 退回原始标签(不崩、不另写实现)
            m[d] = v
            src[which] += 1
            return
        c = canonical_regime(v)
        if c is None:                   # 不认识的标签 ⇒ 不编一个新 regime 出来
            n_unrecognized += 1
            return
        if c != v:
            noncanon[v] = noncanon.get(v, 0) + 1
        m[d] = c
        src[which] += 1

    for r in data["regime"]:
        d, v = r.get("d"), r.get("regime_db")
        if d and v:
            _put(d, v, "regime_daily")
    for r in data["rebuild"]:
        d, v = r.get("d"), r.get("regime")
        if not d or not v or d >= REGIME_SPLIT:
            continue
        if d in m:                       # 同日两个来源 ⇒ 记冲突(不覆盖 regime_daily)
            conflicts[d] = conflicts.get(d, 0) + 1
            continue
        _put(d, v, "cis_rebuild_daily")
    days = sorted(m)
    detail = {"split_date": REGIME_SPLIT, "n_days_total": len(days),
              "first": days[0] if days else None, "last": days[-1] if days else None,
              "n_rebuild_days": sum(1 for d in days if d < REGIME_SPLIT),
              "n_regime_db_days": sum(1 for d in days if d >= REGIME_SPLIT),
              "conflicts": len(conflicts),
              "n_noncanonical_labels": sum(noncanon.values()),
              "noncanonical_labels": noncanon,
              "n_unrecognized": n_unrecognized}
    return m, src, detail


# ── ① 描述层 ──────────────────────────────────────────────────────────────────────────────────
def describe_layer(data: dict, high: dict[str, set[str]], low: dict[str, set[str]],
                   window: tuple[str, str]) -> dict:
    out_by = {(r["d"], r["symbol"]): r for r in data["outcomes"]}
    universe = data["universe"]
    days = sorted(d for d in universe if window[0] <= d <= window[1])

    def group(names_by_day: dict[str, set[str]], restrict_universe: bool) -> list[dict]:
        rows = []
        for d in days:
            names = set(names_by_day.get(d, set()))
            if restrict_universe:
                names &= set(universe.get(d, []))
            for s in sorted(names):
                r = out_by.get((d, s))
                if not r or r.get("a_ret") is None or r.get("panel_fwd_30d") is None:
                    continue
                rows.append({"d": d, "symbol": s, "a_ret": float(r["a_ret"]),
                             "panel": float(r["panel_fwd_30d"]),
                             "excess": float(r["a_ret"]) - float(r["panel_fwd_30d"])})
        return rows

    high_rows = group(high, True)
    low_rows = group(low, True)
    per_name: dict[str, list[float]] = {}
    for r in high_rows:
        per_name.setdefault(r["symbol"], []).append(r["excess"])

    def stats(rows: list[dict]) -> dict:
        if not rows:
            return {"n_rows": 0}
        ex = np.array([r["excess"] for r in rows], dtype=float)
        return {"n_rows": len(rows), "mean_excess": float(ex.mean()),
                "median_excess": float(np.median(ex)), "share_underperform": float((ex < 0).mean()),
                "share_outperform": float((ex > 0).mean()),
                "n_days": len({r["d"] for r in rows})}

    per_name_stats = {s: {"n": len(v), "mean_excess": float(np.mean(v)),
                           "median_excess": float(np.median(v)),
                           "share_underperform": float(np.mean(np.array(v) < 0))}
                       for s, v in sorted(per_name.items())}
    loo = {}
    for s in sorted(per_name):
        rest = [r["excess"] for r in high_rows if r["symbol"] != s]
        loo[s] = {"mean_excess_without": float(np.mean(rest)) if rest else None,
                  "n_rows_without": len(rest)}
    name_mean = float(np.mean([v["mean_excess"] for v in per_name_stats.values()])) if per_name_stats else None
    return {
        "window": list(window), "n_days": len(days),
        "high": stats(high_rows), "low": stats(low_rows),
        "high_per_name": per_name_stats,
        "high_effective_n_names": len(per_name_stats),
        "high_name_weighted_mean": name_mean,
        "high_leave_one_out": loo,
        "high_rows_sample": high_rows[:3],
    }


# ── ②③⑤ 账本层 ───────────────────────────────────────────────────────────────────────────────
def book_layer(data: dict, px: pd.DataFrame, mc: pd.DataFrame, high: dict[str, set[str]],
               snap_dates: list[str], window: tuple[str, str], label: str,
               signal_override: dict | None = None, n_null: int = N_NULL, seed: int = SEED,
               do_null: bool = True) -> dict:
    universe = data["universe"]
    uni_dates = sorted(universe)
    reg_of = data.get("regime_map") or {r["d"]: r.get("regime_db") for r in data["regime"]}
    start_ts, end_ts = pd.Timestamp(window[0]), pd.Timestamp(window[1])
    days = [d for d in px.index if start_ts <= d <= end_ts]
    if not days:
        return {"window": list(window), "error": "窗口内没有价格"}
    core = core_orders(px, mc, days, start_ts)
    # 账本断言(Seth 12-09 ①):每个调仓日,账本名数 == 可持有宇宙名数(底仓与倾斜同一份名单)
    elig = data.get("elig")
    high_all = set(data.get("high_names_all") or [])
    ledger = []
    for d in sorted(core):
        prev = set(universe_prev(universe, uni_dates, d.strftime("%Y-%m-%d")))
        if elig is not None and len(elig) and d in elig.index:
            e = set(elig.columns[elig.loc[d].to_numpy(dtype=bool)])
        else:
            e = set(px.columns)
        expect = prev & e
        got = set(core[d])
        ledger.append({"d": d.strftime("%Y-%m-%d"), "n_book": len(got),
                       "n_universe_prev": len(prev), "n_eligible": len(e),
                       "excluded": sorted(prev - expect),
                       "high_missing": sorted(high_all - got),
                       "ok": got == expect})
    bad = [r for r in ledger if not r["ok"]]
    if bad:
        raise AssertionError(f"账本名数与可持有宇宙不符:{bad[:3]}")

    # 信号:再平衡日 d 用 d−1 的快照(生产口径:lag 1)
    signal: dict[pd.Timestamp, dict[str, float]] = {}
    for d in core:
        i = bisect.bisect_left(snap_dates, d.strftime("%Y-%m-%d")) - 1
        hs = set(high.get(snap_dates[i], set())) if i >= 0 else set()
        if signal_override is not None:
            hs = set(signal_override.get(d, set()))
        signal[d] = {s: (0.0 if s in hs else 1.0) for s in core[d]}
    zs = zs_from_signal(core, signal)
    book_orders = {d: tilted_weights(w, zs[d], cap=CAP) for d, w in core.items()}
    base_rows = nav_book(px, core, days, label="base")
    book_rows = nav_book(px, book_orders, days, label="tilt")
    base_total, book_total = total_of(base_rows), total_of(book_rows)
    excess = book_total - base_total

    mult = {}
    for d in sorted(core)[:1]:
        hi = [s for s in core[d] if signal[d][s] == 0.0]
        lo = [s for s in core[d] if signal[d][s] != 0.0]
        if hi and lo:
            mh = min(tilted_weights(core[d], {s: zs[d][s] for s in core[d]}, cap=CAP)[s] / core[d][s]
                     for s in hi)
            ml = max(tilted_weights(core[d], {s: zs[d][s] for s in core[d]}, cap=CAP)[s] / core[d][s]
                     for s in lo)
            mult = {"high_min_ratio": mh, "low_max_ratio": ml, "high_over_low": mh / ml,
                    "n_high": len(hi), "n_low": len(lo)}
    # 字面减半一档敏感性(同一本底,自己写权重;不做分位判定)
    literal_orders = {}
    for d, w in core.items():
        hs = {s for s in w if signal[d][s] == 0.0}
        raw = {s: (v * 0.5 if s in hs else v) for s, v in w.items()}
        tot = sum(raw.values())
        literal_orders[d] = {s: v / tot for s, v in raw.items()}
    literal_rows = nav_book(px, literal_orders, days, label="tilt_literal")

    res = {
        "window": list(window), "n_days": len(days), "n_rebal": len(core),
        "rebal_days": [d.strftime("%Y-%m-%d") for d in sorted(core)],
        "base_total": base_total, "book_total": book_total, "excess": excess,
        "excess_rel": (1 + book_total) / (1 + base_total) - 1 if base_total > -1 else None,
        "base_maxdd": max_dd(base_rows), "book_maxdd": max_dd(book_rows),
        "literal_half_book_total": total_of(literal_rows),
        "literal_half_excess": total_of(literal_rows) - base_total,
        "literal_half_maxdd": max_dd(literal_rows),
        "multiplier": mult,
        "regime_split": regime_split(book_rows, base_rows, reg_of),
        "ledger": ledger, "ledger_ok": not bad,
        "n_book_names_mean": float(np.mean([r["n_book"] for r in ledger])) if ledger else None,
        "regime_source": data.get("regime_src"),
        "regime_detail": data.get("regime_detail"),
        "n_universe_mean": float(np.mean([len(universe.get(d.strftime("%Y-%m-%d"), []))
                                          for d in days])) if universe else None,
    }
    if do_null:
        draws, per_reg = null_draws(core, zs, px, days, base_total, reg_of, base_rows,
                                    n=n_null, seed=seed)
        res["null"] = {
            "n": int(len(draws)), "seed": seed,
            "pct": percentile_of(excess, draws),
            "p05": float(np.percentile(draws, 5)), "p50": float(np.percentile(draws, 50)),
            "p95": float(np.percentile(draws, 95)),
            "mean": float(draws.mean()),
            "production_random_tilt_null": random_tilt_null(
                px, mc, {d: {s: signal[d][s] for s in core[d]} for d in core},
                start=start_ts, end=end_ts, mode="cis", n=n_null, seed=seed),
        }
        rp = res["null"]["production_random_tilt_null"]
        res["null"]["production_pct"] = rp.get("pct_vs_random")
        res["null"]["production_actual_excess"] = rp.get("actual_excess")
        res["null"]["match_excess"] = abs((rp.get("actual_excess") or 0) - excess) < 1e-6
        res["null"]["regime_pct"] = {
            reg: percentile_of(res["regime_split"][reg]["excess"], arr)
            for reg, arr in per_reg.items() if reg in res["regime_split"]}
    return res


# ── ④ 代理 ───────────────────────────────────────────────────────────────────────────────────
def proxy_signal_sets(supply: pd.DataFrame, universe: dict[str, list[str]],
                      days: list[pd.Timestamp], uni_dates: list[str],
                      drop_jumps: bool = False) -> tuple[dict, dict]:
    """d−1 的 30 日流通量增速(隐含供给 mcap÷price)的截面 75 分位以上 = 「压顶」代理。
    drop_jumps=True ⇒ 把「隐含流通量单日跳变 > 20%」的名字-日置空(多半是数据源改口径)。
    返回 (信号集, 跳变统计)。"""
    empty_stats = {"n_bad_symbol_days": 0, "n_symbols": 0, "examples": []}
    if supply is None or len(supply) == 0:
        return {}, empty_stats
    s = supply.copy()
    s.index = pd.to_datetime(s.index)
    daily = s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="D")).ffill()
    if drop_jumps:
        chg = (daily / daily.shift(1) - 1.0)
        bad = chg.abs() > JUMP_THR
        growth_base = (daily / daily.shift(30) - 1.0)
        growth = growth_base.mask(bad)
        n_bad = int(np.nansum(bad.to_numpy(dtype=float)))
        ex = []
        for t in bad.index:
            for sym in bad.columns[bad.loc[t].to_numpy(dtype=bool)]:
                if len(ex) < 8:
                    ex.append({"d": str(t.date()), "symbol": sym,
                               "jump_pct": float(chg.loc[t, sym])})
        bad_stats = {"n_bad_symbol_days": n_bad,
                     "n_symbols": int(bad.any().sum()),
                     "examples": ex}
    else:
        growth = (daily / daily.shift(30) - 1.0)
        bad_stats = empty_stats
    out: dict[pd.Timestamp, set[str]] = {}
    for d in days:
        i = bisect.bisect_left(uni_dates, d.strftime("%Y-%m-%d")) - 1
        if i < 0:
            continue
        prev = set(universe.get(uni_dates[i], []))
        t = d - pd.Timedelta(days=1)
        if t not in growth.index:
            continue
        row = growth.loc[t]
        vals = {sym: float(row[sym]) for sym in prev
                if sym in row.index and pd.notna(row[sym]) and np.isfinite(float(row[sym]))}
        if len(vals) < 4:
            continue
        cut = float(np.percentile(list(vals.values()), PROXY_Q * 100))
        out[d] = {sym for sym, v in vals.items() if v >= cut}
    return out, bad_stats


# ── ④ 的混淆检验腿(探索性;判据同 ③,但不参与主判语)────────────────────────────────────────
def supply_diag(supply: pd.DataFrame, px: pd.DataFrame) -> dict:
    """数据层诊断:隐含流通量(mcap ÷ 同日价)到底是「供给」还是「价格」的影子。

    混淆假说(H-artifact):若 asset_mcap_daily.mcap 是**滞后的**(不是当天按当天流通量重算的),
    则 隐含供给 ≈ const ÷ price ⇒ 「流通量 30 日增速」≡ 「过去 30 日跌幅」;
    于是 ④ 那条腿的胜负其实是**反转因子**穿着供给的外衣,不是供给信息。
    三个量把它量出来:
      · corr(隐含供给 1 日变化, 1 日收益):滞后 mcap ⇒ ≈ −1;新鲜 mcap ⇒ ≈ 0
      · |隐含供给 1 日变化| < 1% 的 symbol-day 占比:新鲜 mcap ⇒ 接近 1(供给平时不动)
      · 逐日截面 corr(隐含供给 30 日增速, 过去 30 日收益):混淆成立的直接证据
    """
    out = {"n_symbols": 0, "n_rows": 0}
    if supply is None or len(supply) == 0:
        return out
    s = supply.copy()
    s.index = pd.to_datetime(s.index)
    daily = s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="D")).ffill()
    chg1 = (daily / daily.shift(1) - 1.0)
    growth30 = (daily / daily.shift(30) - 1.0)
    p = px.copy()
    p.index = pd.to_datetime(p.index)
    ret1 = (p / p.shift(1) - 1.0)
    ret30 = (p / p.shift(30) - 1.0)
    common = [c for c in daily.columns if c in p.columns]
    out["n_symbols"] = len(common)
    rows = []
    per_sym = {}
    for sym in common:
        a = chg1[sym].dropna()
        b = ret1[sym].reindex(a.index).dropna()
        a = a.reindex(b.index)
        if len(a) > 60 and a.std() > 0 and b.std() > 0:
            c = float(np.corrcoef(a.to_numpy(dtype=float), b.to_numpy(dtype=float))[0, 1])
            per_sym[sym] = c
            rows.append((a.to_numpy(dtype=float), b.to_numpy(dtype=float)))
    if rows:
        av = np.concatenate([r[0] for r in rows])
        bv = np.concatenate([r[1] for r in rows])
        out["pooled_corr_supply_chg1_vs_ret1"] = float(np.corrcoef(av, bv)[0, 1])
        out["n_rows"] = int(len(av))
        out["share_stable_abs_chg1_lt_1pct"] = float(np.mean(np.abs(av) < 0.01))
        cs = [c for c in per_sym.values() if np.isfinite(c)]
        out["per_symbol_corr_median"] = float(np.median(cs)) if cs else None
        out["per_symbol_corr_min"] = float(np.min(cs)) if cs else None
        out["per_symbol_corr_max"] = float(np.max(cs)) if cs else None
        out["per_symbol_corr"] = {k: round(v, 4) for k, v in sorted(per_sym.items())}
    # 逐日截面相关:混淆的直接证据(每一天都要成立才算成立)
    xs = []
    for t in growth30.index:
        g = growth30.loc[t]
        r = ret30.loc[t] if t in ret30.index else None
        if r is None:
            continue
        pairs = [(float(g[c]), float(r[c])) for c in common
                 if c in g.index and c in r.index
                 and pd.notna(g[c]) and pd.notna(r[c])
                 and np.isfinite(float(g[c])) and np.isfinite(float(r[c]))]
        if len(pairs) < 4:
            continue
        gg = np.array([p_[0] for p_ in pairs])
        rr = np.array([p_[1] for p_ in pairs])
        if gg.std() > 0 and rr.std() > 0:
            xs.append(float(np.corrcoef(gg, rr)[0, 1]))
    if xs:
        arr = np.array(xs)
        out["xs_corr_n_days"] = int(len(arr))
        out["xs_corr_mean"] = float(arr.mean())
        out["xs_corr_median"] = float(np.median(arr))
        out["xs_corr_share_negative"] = float(np.mean(arr < 0))
    return out


def proxy_confound_sets(supply: pd.DataFrame, px: pd.DataFrame,
                        universe: dict[str, list[str]], days: list[pd.Timestamp],
                        uni_dates: list[str], mode: str) -> tuple[dict, dict]:
    """④ 的三条混淆检验腿(探索性;写死在这轮跑之前,见报告 §8 与情景文件 T-482-6/7)。

    mode='resid'    隐含供给 30 日增速对**过去 30 日收益**做截面回归后的**残差**,取残差截面 75 分位以上。
                    若残差腿仍高分位 ⇒ 供给信息不只是「过去跌得多」的影子。
    mode='reversal' 过去 30 日收益截面**最低** 25% 的名字被标记低配
                    (= 混淆假说的直接替代品:若它的分位 ≈ ④ 的分位,
                      则 ④ 的高分位是反转因子穿了供给的外衣)。
    mode='jump'     过去 30 天内隐含供给**正跳变 > JUMP_THR** 的名字(真解锁事件)
                    = 最贴近「供给压顶」的可用代理(单事件、不是累积漂移)。
    """
    if supply is None or len(supply) == 0:
        return {}, {"n_days": 0, "n_symbols": 0}
    s = supply.copy()
    s.index = pd.to_datetime(s.index)
    daily = s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="D")).ffill()
    growth = (daily / daily.shift(30) - 1.0)
    chg1 = (daily / daily.shift(1) - 1.0)
    p = px.copy()
    p.index = pd.to_datetime(p.index)
    ret30 = (p / p.shift(30) - 1.0)
    out: dict[pd.Timestamp, set[str]] = {}
    for d in days:
        i = bisect.bisect_left(uni_dates, d.strftime("%Y-%m-%d")) - 1
        if i < 0:
            continue
        prev = set(universe.get(uni_dates[i], []))
        t = d - pd.Timedelta(days=1)
        if t not in growth.index:
            continue
        if mode == "jump":
            lo = t - pd.Timedelta(days=29)
            win = chg1.loc[(chg1.index >= lo) & (chg1.index <= t)]
            if len(win) == 0:
                continue
            flagged = set()
            for sym in prev:
                if sym not in win.columns:
                    continue
                v = win[sym].to_numpy(dtype=float)
                if np.nansum(v > JUMP_THR) > 0:
                    flagged.add(sym)
            out[d] = flagged
            continue
        g = growth.loc[t]
        vals_g = {sym: float(g[sym]) for sym in prev
                  if sym in g.index and pd.notna(g[sym]) and np.isfinite(float(g[sym]))}
        if len(vals_g) < 4:
            continue
        r = ret30.loc[t] if t in ret30.index else None
        if r is None:
            continue
        vals_r = {sym: float(r[sym]) for sym in vals_g
                  if sym in r.index and pd.notna(r[sym]) and np.isfinite(float(r[sym]))}
        if len(vals_r) < 4:
            continue
        if mode == "resid":
            syms = sorted(vals_g)
            x = np.array([vals_r[s] for s in syms], dtype=float)
            y = np.array([vals_g[s] for s in syms], dtype=float)
            vx = float(np.var(x))
            b = (float(np.cov(x, y, ddof=0)[0, 1]) / vx) if vx > 0 else 0.0
            a = float(y.mean() - b * x.mean())
            resid = {s: vals_g[s] - (a + b * vals_r[s]) for s in syms}
            cut = float(np.percentile(list(resid.values()), PROXY_Q * 100))
            out[d] = {s for s, v in resid.items() if v >= cut}
        else:  # reversal
            cut = float(np.percentile(list(vals_r.values()), (1.0 - PROXY_Q) * 100))
            out[d] = {s for s, v in vals_r.items() if v <= cut}
    stats = {"n_days": len(out),
             "n_symbols": len({x for v in out.values() for x in v}),
             "mean_flagged": float(np.mean([len(v) for v in out.values()])) if out else None}
    return out, stats


# ── 命令 ─────────────────────────────────────────────────────────────────────────────────────
def cmd_selftest() -> None:
    print("== T-482 selftest ==")
    src = Path(__file__).read_text(encoding="utf-8")
    # 只查 cmd_selftest 之外的正文(本函数自身写着这些字样,自指会误报)
    body = src.split("def cmd_selftest", 1)[0] + src.split("def cmd_run", 1)[1]
    banned = ["supabase_" + "upsert", "requests." + "post",
              "method=" + '"' + "POST" + '"', "'" + "POST" + "'",
              "DELETE " + "FROM", "INSERT " + "INTO"]
    for bad in banned:
        if bad in body:
            hit = [ln.strip() for ln in body.splitlines() if bad in ln][:3]
            raise AssertionError(f"脚本里有写库动作 {bad}: {hit}")
    print("  只读:脚本里没有写库调用 ✓")

    import numpy as np  # noqa: F401
    rng = np.random.default_rng(3)
    syms = ["AAA", "BBB", "CCC", "DDD", "EEE"]
    days = pd.date_range("2026-07-13", "2026-07-26", freq="D")
    px = pd.DataFrame({s: 100 * (1 + 0.01 * i) * (1 + rng.normal(0, 0.01, len(days)))
                       for i, s in enumerate(syms)}, index=days)
    mc = pd.DataFrame(1.0, index=days, columns=syms)
    signal = {d: {s: (0.0 if s == "CCC" else 1.0) for s in syms} for d in days}
    core = core_orders(px, mc, list(days), days[0])
    zs = zs_from_signal(core, signal)
    orders = {d: tilted_weights(w, zs[d], cap=CAP) for d, w in core.items()}
    base_rows = nav_book(px, core, list(days), label="base")
    book_rows = nav_book(px, orders, list(days), label="tilt")
    core_total, book_total = total_of(base_rows), total_of(book_rows)
    prod = random_tilt_null(px, mc, signal, start=days[0], end=days[-1], mode="cis", n=20, seed=7)
    # 生产尺子对 core_total/book_total/actual_excess 都做了 round(...,6) ⇒ 容差取半个末位
    assert abs(prod["core_total"] - round(core_total, 6)) < 1e-9, (prod["core_total"], core_total)
    assert abs(prod["actual_excess"] - round(book_total - core_total, 6)) < 1e-9, "生产尺子与本脚本的账不一致"
    print(f"  生产 random_tilt_null 与本脚本逐位一致 ✓(core={core_total:.6f}, excess={book_total - core_total:.6f})")

    w = capped_weights({s: 1.0 for s in syms}, 1.0, cap=CAP)
    assert abs(sum(w.values()) - 1.0) < 1e-12 and max(abs(v - 0.2) for v in w.values()) < 1e-12, "等权底不对"
    print("  等权底(伪市值 1.0 → capped_weights α=1 cap=1.0)✓")

    draws = null_distribution(lambda r: float(r.random()), 50, seed=1)
    p = percentile_of(0.9, draws)
    assert p is not None and 0.0 <= p <= 1.0
    print(f"  apparatus.null_distribution / percentile_of 可用 ✓(p={p:.3f})")

    url, key = _env()
    rows = fetch_paged(url, key, "cause_snapshots_daily",
                       {"select": "symbol,snapshot_date,forward_supply_risk"},
                       "snapshot_date.asc,symbol.asc")
    n = count_exact(url, key, "cause_snapshots_daily")
    assert len(rows) == n, f"分页读漏行:{len(rows)} vs {n}"
    print(f"  分页读全表核对通过 ✓(cause_snapshots_daily {n} 行)")
    print("== selftest 通过 ==")


def cmd_run() -> None:
    url, key = _env()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    data = load_data(url, key)
    px, mc = data["px"], None
    high, low, snap_dates = snapshot_high(data["cause"])
    universe = data["universe"]
    uni_dates = sorted(universe)
    elig, first_holdable = build_eligible(px)
    data["elig"] = elig
    data["high_names_all"] = sorted({s for v in high.values() for s in v})
    mc = build_mcap_prev(px, universe, uni_dates, elig)
    # ② regime 两段(regime_daily ≥ 2025-05-03 / cis_rebuild_daily.regime 之前)
    rmap, rsrc, rdet = regime_map(data)
    data["regime_map"], data["regime_src"], data["regime_detail"] = rmap, rsrc, rdet

    res: dict = {"meta": {
        "task": "T-482", "lane": "lane-a", "code_ref": "T-482 v1 (lane-a)",
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "main_window": list(MAIN), "full_window": list(FULL),
        "n_null": N_NULL, "seed": SEED, "K": K, "cap": CAP,
        "px_rows": int(px.shape[0]), "px_cols": int(px.shape[1]),
        "px_first": str(px.index.min().date()) if len(px) else None,
        "px_last": str(px.index.max().date()) if len(px) else None,
        "universe_days": len(universe),
        "universe_size_mean": float(np.mean([len(v) for v in universe.values()])),
        "n_cause_rows": len(data["cause"]), "n_outcome_rows": len(data["outcomes"]),
        "snapshot_dates": len(snap_dates),
        "overlap_check": {d: v for d, v in list(data["overlap_check"].items())[:6]},
        "high_names": sorted({s for v in high.values() for s in v}),
        "price_source": data["price_source"],
        "first_holdable_day": first_holdable,
        "eligible_rule": f"到 d 为止连续 {ELIG_WIN} 个日历日都有价(Seth 12-09 ①)",
        "seam": seam_evidence(data["px_by_src"], data["mcap_px"],
                              only=set(data["high_names_all"]) |
                              {s for s, v in data["price_source"].items()
                               if v == "asset_mcap_daily.price"}),
        "official_overlap": data["overlap_check"],
        "crypto_classes": data["crypto_classes"],
        "supply_rows": int(data["n_mcap_rows"]),
        "regime_source": rsrc, "regime_detail": rdet,
        "judgement": {"main_min_pct": MAIN_MIN_PCT, "loo_min_pct": LOO_MIN_PCT,
                      "window": list(MAIN), "rule": "主窗口分位 ≥ 0.95 且剔除任一单名后仍 ≥ 0.90"},
    }}

    res["describe_main"] = describe_layer(data, high, low, MAIN)
    res["describe_full"] = describe_layer(data, high, low, FULL)

    res["tilt_main"] = book_layer(data, px, mc, high, snap_dates, MAIN, "main")
    res["tilt_full"] = book_layer(data, px, mc, high, snap_dates, FULL, "full")

    # 剔除任一高压顶名的稳健性(主窗口)
    loo = {}
    for s in res["meta"]["high_names"]:
        h2 = {d: (v - {s}) for d, v in high.items()}
        loo[s] = book_layer(data, px, mc, h2, snap_dates, MAIN, f"loo_{s}", n_null=N_NULL,
                            seed=SEED + 7)
    res["leave_one_out"] = loo

    # 敏感性(Seth 12-09 ②):剔除 HYPE —— 唯一没有 binance_hist 的高压顶名(接缝风险最大)
    if any("HYPE" in v for v in data["universe"].values()):
        d2 = dict(data)
        d2["universe"] = {d: [s for s in v if s != "HYPE"] for d, v in data["universe"].items()}
        mc2 = build_mcap_prev(px, d2["universe"], uni_dates, elig)
        res["sensitivity_drop_HYPE"] = book_layer(d2, px, mc2, high, snap_dates, MAIN,
                                                  "no_hype", n_null=N_NULL, seed=SEED)
        res["sensitivity_drop_HYPE"]["note"] = "宇宙里整名剔除 HYPE(底仓与倾斜同时少一个名字)"

    # ④ 代理(更长窗口;按卡不可执行的原文口径单列)
    #    口径(Seth 12-08 22:40 ①):隐含流通量(mcap÷close,只用 d−1 及以前)的 30 日增速
    #    = 「已发生的供给,不是未来解锁」;另报一行剔除单日跳变 > 20% 的名字-日。
    proxy_days = [d for d in px.index if pd.Timestamp(PROXY_FROM) <= d <= pd.Timestamp(FULL[1])]
    psets, bad_stats = proxy_signal_sets(data["supply"], universe, proxy_days, uni_dates,
                                         drop_jumps=False)
    psets_clean, bad_stats_clean = proxy_signal_sets(data["supply"], universe, proxy_days,
                                                     uni_dates, drop_jumps=True)
    if psets:
        pstart = min(psets).strftime("%Y-%m-%d")
        res["proxy"] = book_layer(data, px, mc, high, snap_dates, (pstart, FULL[1]), "proxy",
                                  signal_override=psets, n_null=N_NULL, seed=SEED)
        res["proxy"]["signal_rule"] = ("隐含流通量增速(已发生的供给,不是未来解锁):"
                                       f"mcap÷close 的 30 日增速(只用 d−1 及以前),面板内 {PROXY_Q:.0%} 分位以上")
        res["proxy"]["n_flagged_mean"] = float(np.mean([len(v) for v in psets.values()]))
        res["proxy"]["proxy_start"] = pstart
        res["proxy"]["jump_stats"] = bad_stats_clean
    else:
        res["proxy"] = {"error": "代理信号算不出来"}
    if psets_clean:
        cstart = min(psets_clean).strftime("%Y-%m-%d")
        res["proxy_clean"] = book_layer(data, px, mc, high, snap_dates, (cstart, FULL[1]),
                                        "proxy_clean", signal_override=psets_clean,
                                        n_null=N_NULL, seed=SEED)
        res["proxy_clean"]["signal_rule"] = ("隐含流通量增速(已发生的供给,不是未来解锁):"
                                             f"同 ④ 主表,但剔除单日跳变 > {JUMP_THR:.0%} 的名字-日")
        res["proxy_clean"]["n_flagged_mean"] = float(np.mean([len(v) for v in psets_clean.values()]))
        res["proxy_clean"]["proxy_start"] = cstart
        res["proxy_clean"]["jump_stats"] = bad_stats_clean
    else:
        res["proxy_clean"] = {"error": "代理信号算不出来"}

    # ④ 的单名剔除腿(判据同 ③:剔除任一单名后分位仍 ≥ LOO_MIN_PCT)。
    #    代理的标记集是轮动的(每次调仓约 6 个名字),故按「被标记次数」取前 PROXY_LOO_K 个名字,
    #    逐个把它从标记集里剔掉,重跑同一套倾斜与本底,各自重抽同口径的随机本底。
    if psets:
        freq: dict[str, int] = {}
        for _d, _s in psets.items():
            for _x in _s:
                freq[_x] = freq.get(_x, 0) + 1
        ploo: dict[str, dict] = {}
        for x in sorted(freq, key=lambda k: (-freq[k], k))[:PROXY_LOO_K]:
            psets_x = {d: (s - {x}) for d, s in psets.items()}
            v = book_layer(data, px, mc, high, snap_dates, (pstart, FULL[1]),
                           f"proxy_loo_{x}", signal_override=psets_x, n_null=N_NULL, seed=SEED)
            ploo[x] = {"n_flagged_days": freq[x],
                       "n_flagged_mean": float(np.mean([len(s) for s in psets_x.values()])),
                       "excess": v.get("excess"), "book_total": v.get("book_total"),
                       "book_maxdd": v.get("book_maxdd"),
                       "pct": (v.get("null") or {}).get("pct")}
        res["proxy_leave_one_out"] = ploo
        res["proxy_leave_one_out"]["_note"] = (
            f"按被标记次数取前 {PROXY_LOO_K} 个名字(共 {len(freq)} 个名字进过标记集);"
            "剔除指:该名字在所有调仓日的标记集里都不再被标记")

    # ④ 的混淆检验腿(探索性;预注册见脚本头「预注册补记 2」与情景文件 T-482-6/7)。
    #    动机:④ 的代理信号 = 隐含流通量(mcap ÷ 同日价)的 30 日增速。若 asset_mcap_daily.mcap
    #    是滞后的,则这个「供给」量 ≡ 「过去 30 日跌幅」,④ 的高分位就只是反转因子。
    #    三条腿各答一问:resid(扣掉收益成分后还剩不剩)= 供给信息?
    #                   reversal(纯反转替代品)= ④ 是不是反转穿了外衣?
    #                   jump(真解锁事件)= 最贴近「供给压顶」的可用代理能不能站住?
    res["supply_diag"] = supply_diag(data["supply"], px)
    confound = {}
    for mode in ("resid", "reversal", "jump"):
        csets, cstats = proxy_confound_sets(data["supply"], px, universe, proxy_days,
                                            uni_dates, mode)
        if not csets:
            confound[mode] = {"error": "混淆腿算不出来"}
            continue
        cstart = min(csets).strftime("%Y-%m-%d")
        v = book_layer(data, px, mc, high, snap_dates, (cstart, FULL[1]),
                       f"confound_{mode}", signal_override=csets, n_null=N_NULL, seed=SEED)
        v["signal_rule"] = {
            "resid": "隐含流通量 30 日增速对过去 30 日收益截面回归后的残差,残差截面 75 分位以上",
            "reversal": "过去 30 日收益截面最低 25%(混淆假说的直接替代品)",
            "jump": f"过去 30 天内隐含流通量单日正跳变 > {JUMP_THR:.0%}(真解锁事件)",
        }[mode]
        v["n_flagged_mean"] = cstats["mean_flagged"]
        v["proxy_start"] = cstart
        v["exploratory"] = True
        confound[mode] = v
    res["proxy_confound"] = confound

    # 卡片原文的 ④ 口径:coin_supply_daily 的覆盖
    sup = data["supply_raw"]
    sdates = sorted({r["d"] for r in sup}) if sup else []
    res["coin_supply_coverage"] = {"n_rows": len(sup), "n_dates": len(sdates),
                                   "first": sdates[0] if sdates else None,
                                   "last": sdates[-1] if sdates else None,
                                   "note": "30 日增速需要 30 天历史 ⇒ 该口径最多 3 个信号日,按卡不可执行"}

    # 判据(卡上写死;不事后改)
    main_pct = res["tilt_main"].get("null", {}).get("pct")
    loo_pcts = {s: v.get("null", {}).get("pct") for s, v in res.get("leave_one_out", {}).items()}
    loo_ok = all(p is not None and p >= LOO_MIN_PCT for p in loo_pcts.values()) and bool(loo_pcts)
    main_ok = main_pct is not None and main_pct >= MAIN_MIN_PCT
    res["verdict"] = {
        "main_pct": main_pct, "loo_pct": loo_pcts,
        "main_ok": bool(main_ok), "loo_ok": bool(loo_ok),
        "verdict": "有挑的信息" if (main_ok and loo_ok) else "没有",
        "rule": f"主窗口({MAIN[0]}→{MAIN[1]})分位 ≥ {MAIN_MIN_PCT} 且剔除任一单名后仍 ≥ {LOO_MIN_PCT}",
        "drop_hype_pct": res.get("sensitivity_drop_HYPE", {}).get("null", {}).get("pct"),
        "drop_hype_excess": res.get("sensitivity_drop_HYPE", {}).get("excess"),
        # ④ 代理的同一套判据(单列,不改主窗口判语)
        "proxy_pct": res.get("proxy", {}).get("null", {}).get("pct"),
        "proxy_clean_pct": res.get("proxy_clean", {}).get("null", {}).get("pct"),
        "proxy_loo_pct": {s: v.get("pct") for s, v in
                          res.get("proxy_leave_one_out", {}).items() if s != "_note"},
        "proxy_ok": bool(res.get("proxy", {}).get("null", {}).get("pct") is not None
                         and res["proxy"]["null"]["pct"] >= MAIN_MIN_PCT
                         and res.get("proxy_leave_one_out")
                         and all(v.get("pct") is not None and v["pct"] >= LOO_MIN_PCT
                                 for k, v in res["proxy_leave_one_out"].items() if k != "_note")),
        # ④ 的混淆检验腿(探索性;不参与主判语,只回答「④ 的高分位是不是反转因子」)
        "confound_pct": {m: ((res.get("proxy_confound", {}).get(m) or {}).get("null") or {}).get("pct")
                         for m in ("resid", "reversal", "jump")},
        "supply_diag_pooled_corr": (res.get("supply_diag") or {}).get(
            "pooled_corr_supply_chg1_vs_ret1"),
        "supply_diag_xs_corr_mean": (res.get("supply_diag") or {}).get("xs_corr_mean"),
    }
    pc = res.get("proxy", {})
    pcc = res.get("proxy_clean", {})
    res["verdict"]["proxy_main_pct"] = pc.get("null", {}).get("pct")
    res["verdict"]["proxy_clean_pct"] = pcc.get("null", {}).get("pct")

    RESULTS_MAC.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res.get("tilt_main", {}).get("null", {}), ensure_ascii=False)[:600])
    print("产物:", RESULTS_MAC)


def cmd_merge() -> None:
    res = json.loads(RESULTS_MAC.read_text(encoding="utf-8"))
    RESULTS_REPO.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("写入:", RESULTS_REPO)
    tm = res.get("tilt_main", {})
    tf = res.get("tilt_full", {})
    d = res.get("describe_main", {})
    print(json.dumps({
        "describe_high": d.get("high"), "describe_low": d.get("low"),
        "per_name": d.get("high_per_name"),
        "main": {k: tm.get(k) for k in ("base_total", "book_total", "excess", "base_maxdd",
                                        "book_maxdd", "literal_half_excess", "multiplier")},
        "main_null": {k: tm.get("null", {}).get(k) for k in ("pct", "p05", "p50", "p95",
                                                             "production_pct", "match_excess")},
        "full": {k: tf.get(k) for k in ("base_total", "book_total", "excess", "book_maxdd")},
        "full_null": {k: tf.get("null", {}).get(k) for k in ("pct", "production_pct")},
        "loo": {s: {"excess": v.get("excess"), "pct": v.get("null", {}).get("pct")}
                for s, v in res.get("leave_one_out", {}).items()},
        "regime_split": tm.get("regime_split"),
        "proxy_loo": {s: v for s, v in res.get("proxy_leave_one_out", {}).items() if s != "_note"},
        "regime_pct": tm.get("null", {}).get("regime_pct"),
        "proxy": {k: res.get("proxy", {}).get(k) for k in
                  ("base_total", "book_total", "excess", "book_maxdd", "pct", "production_pct",
                   "n_flagged_mean", "proxy_start", "jump_stats")},
        "proxy_clean": {k: res.get("proxy_clean", {}).get(k) for k in
                        ("base_total", "book_total", "excess", "book_maxdd", "pct",
                         "production_pct", "n_flagged_mean", "proxy_start")},
        "proxy_confound": {m: {"excess": (v or {}).get("excess"),
                               "book_total": (v or {}).get("book_total"),
                               "book_maxdd": (v or {}).get("book_maxdd"),
                               "pct": ((v or {}).get("null") or {}).get("pct"),
                               "production_pct": ((v or {}).get("null") or {}).get("production_pct"),
                               "n_flagged_mean": (v or {}).get("n_flagged_mean"),
                               "proxy_start": (v or {}).get("proxy_start")}
                          for m, v in (res.get("proxy_confound") or {}).items()},
        "supply_diag": res.get("supply_diag"),
        "regime_source": res.get("meta", {}).get("regime_source"),
        "regime_detail": res.get("meta", {}).get("regime_detail"),
        "verdict": res.get("verdict"),
        "coin_supply": res.get("coin_supply_coverage"),
        "price_source": res.get("meta", {}).get("price_source"),
        "first_holdable_day": res.get("meta", {}).get("first_holdable_day"),
        "official_overlap": res.get("meta", {}).get("official_overlap"),
        "ledger_main": tm.get("ledger"),
        "seam": res.get("meta", {}).get("seam"),
        "drop_hype": {k: res.get("sensitivity_drop_HYPE", {}).get(k) for k in
                      ("base_total", "book_total", "excess", "book_maxdd")} |
                     {"pct": res.get("sensitivity_drop_HYPE", {}).get("null", {}).get("pct"),
                      "production_pct": res.get("sensitivity_drop_HYPE", {})
                      .get("null", {}).get("production_pct")},
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "--selftest"
    if cmd == "--selftest":
        cmd_selftest()
    elif cmd == "--run":
        cmd_run()
    elif cmd == "--merge":
        cmd_merge()
    elif cmd == "--probe":
        url, key = _env()
        for t in TABLES:
            try:
                n = count_exact(url, key, t)
            except Exception as exc:                      # count=exact 对大表可能 500
                n = f"ERR({type(exc).__name__})"
            print(f"{t}: n={n}")
        for t in ("cis_rebuild_daily", "regime_daily", "cis_official_daily"):
            rows, _ = _rest_get(url, key, t, {"limit": "2"})
            print(f"{t} keys: {sorted(rows[0].keys()) if rows else 'EMPTY'}")
            for r in rows[:2]:
                print("   ", {k: v for k, v in r.items()})
        # rebuild_daily 的 d 范围与「每日是否唯一标签」
        for direction in ("asc", "desc"):
            rows, _ = _rest_get(url, key, "cis_rebuild_daily",
                                 {"select": "d,regime", "order": f"d.{direction}", "limit": "1"})
            print(f"cis_rebuild_daily d {direction}: {rows}")
        try:
            print("cis_rebuild_daily n(d<2025-05-03):",
                  count_exact(url, key, "cis_rebuild_daily", {"d": "lt.2025-05-03"}))
        except Exception as exc:
            print("cis_rebuild_daily count ERR", type(exc).__name__)
    else:
        print(f"未知参数 {cmd}", file=sys.stderr)
        sys.exit(2)
