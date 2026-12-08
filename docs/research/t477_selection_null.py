#!/usr/bin/env python3
"""T-477 —— ② 会不会「挑」:名册里另外三本 ② 书的随机倾斜本底(S-975 的扩展)。

Seth 12-08 派活。S-975 台账只覆盖 `cis_a1_u` 与 `fund_a1_u` 两本;本脚本照同一个思路,
给名册里另外三本 ② 书各写一个随机本底:

    ① tokenization_tilt(75% 面板等权 + 25% 7 币篮子等权,每月 1 日再平衡)
       随机 = 每个再平衡日从同一个可持有集合(面板 ∪ 篮子,当天有真实收盘的币)随机抽 7 个当篮子
    ② treatment_tilt(分利者 1.5× / 留利者 0.5× / 无协议收入 1.0×)
       随机 = 同一批币之间随机重排类别标签(各类个数不变)
    ③ beta_plus_60w / beta_plus_60m(14/28/56 日动量 + 60 日高点,周频 7 份 / 月频)
       随机 = 当天的动量分在当天的合格币之间打乱,其余不动

口径全部照 S-975:同一个力度、同一个底、同一个节奏与成本;只把当天的信号在币之间打乱。
读数 = 实测(账本 − ①)总收益差在随机分布里的分位 `pct_vs_random`,另报随机 p05/p50/p95。
判据:回放 `pct_vs_random ≥ 0.95` ⇒ 过了随机本底;前向只描述(样本太小,判不了)。

零分布 / 分位只用 `src/data/evaluation/apparatus.py`;每本账的权重与记账都用生产代码
(`src/data/signals/*` + `src/data/accounting/nav_kernel.run_nav`),不另写一遍。

用法:
    python3 docs/research/t477_selection_null.py --probe        # 只探数据可得性
    python3 docs/research/t477_selection_null.py --selftest     # 合成数据:真信号 ≥ 0.95、噪声不会
    python3 docs/research/t477_selection_null.py --run          # 全量:回放 200 + 前向 500
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

HOUSE_RULES = {
    "layer": "pod:名册里三本 ② 账(代币化倾斜 / 小股东待遇倾斜 / β+ 60 日倾斜)的随机倾斜本底 —— "
             "都在名册里,不是 ⓪ 的判断;本脚本只加一把尺,不建新仓",
    "ruler": "cycle_report 成绩单(对 ① 的 ln 超额、回本时间)—— 判据沿用 S-975:回放 pct_vs_random ≥ 0.95",
    "uses": ["CYCLE"],
    "rulings": {
        "① 只做多现货": "碰到但不改:三本账的权重都是正权重(等权 / 乘数 / clip(lower=0) 后归一),"
                        "本底只把当天的信号在币之间打乱,不改多空方向",
        "条件 = 盯不是单": "碰到 ⇒ 回放里信号 = 建仓(只为与生产同尺比);前向换规则要 Jazz 点头,⓪ 仍是动手的那一层",
        "空单是票、要 ⓪ 签名": "没碰:三本账都只做多,没有空头",
        "不提前止盈": "没碰:三本账都没有出场 / 止盈规则(只调权重)",
    },
    "varies": {
        "tokenization 篮子的随机本底": "S-975:同一个力度、同一个底、同一个节奏与成本,只把当天的信号在币之间打乱;"
                                       "篮子换成同集合随机抽的 7 个",
        "treatment 类别标签的随机本底": "S-975:同上;1.5× / 0.5× / 1.0× 标签在同一批币之间随机重排,各类个数不变",
        "β+ 动量分的随机本底": "S-975:同上;当天的动量分在当天的合格币之间打乱,回看 / 分批 / k / 成本不动",
    },
    "lookbacks": {
        "mom14": (14, "tilt"), "mom28": (28, "tilt"), "mom56": (56, "tilt"), "hh60": (60, "tilt"),
        "eligible_180d": (180, "data_gate"), "treat_d_minus_1": (1, "tilt"),
    },
}

# ── 常量 ────────────────────────────────────────────────────────────────────
SRC_CG = "coingecko_pro_ohlc"
SRC_BIN = "binance_hist"
OUT_JSON = HERE / "T-477_selection_null_results.json"
MAC_CACHE = Path("/Volumes/CometCloudAI/cometcloud-local/research/t477_data")

#: 回放 / 前向的抽样次数与种子(S-975 的规矩:次数写死、种子写死)
N_REPLAY, N_FORWARD = 200, 500
SEED_TOKENIZATION, SEED_TREATMENT, SEED_BETA = 4771, 4772, 4773
SEED_TOKENIZATION_FWD, SEED_TREATMENT_FWD, SEED_BETA_FWD = 4781, 4782, 4783


def _env_present() -> dict[str, bool]:
    return {k: bool(os.environ.get(k)) for k in ("SUPABASE_URL", "SUPABASE_KEY")}


def _die_if_no_env() -> None:
    p = _env_present()
    if not all(p.values()):
        raise SystemExit(f"凭证不在进程环境里(只有存在性:{p})—— 读不到 ≠ 读到空,退出。")


async def _read_all(table: str, params: dict) -> list[dict]:
    from src.data.style.header import _read_all
    return await _read_all(table, params)


# ── 探针 ────────────────────────────────────────────────────────────────────
async def _symbol_range(symbol: str, source: str) -> dict:
    rows = await _read_all("ohlcv_daily", {
        "select": "symbol,trade_date,close", "symbol": f"eq.{symbol}", "source": f"eq.{source}",
        "order": "trade_date.asc"})
    close = [r for r in rows if r.get("close") is not None]
    return {"rows": len(rows), "with_close": len(close),
            "first": (rows[0]["trade_date"] if rows else None),
            "last": (rows[-1]["trade_date"] if rows else None)}


async def _arm_range(table: str) -> dict:
    rows = await _read_all(table, {"select": "d,arm", "order": "d.asc"})
    out: dict[str, list[str]] = {}
    for r in rows:
        out.setdefault(r["arm"], []).append(str(r["d"])[:10])
    return {a: {"n": len(v), "first": v[0], "last": v[-1]} for a, v in sorted(out.items())}


async def probe() -> dict:
    _die_if_no_env()
    from src.data.signals import beta_plus_momentum as BPM
    from src.data.signals import tokenization_tilt as TT
    from src.data.signals import treatment_tilt as TRT

    tok_panel = list(TT.panel_universe())
    tok_syms = sorted(set(tok_panel) | set(TT.BASKET))
    trt_panel = list(TRT.panel_universe())
    bp_panel = list(BPM.panel_universe())

    rep: dict[str, Any] = {"env": _env_present(), "panels": {
        "tokenization_panel": len(tok_panel), "basket": list(TT.BASKET),
        "treatment_panel": len(trt_panel), "beta_panel": len(bp_panel)}}

    rep["tables"] = {}
    for t in ("tokenization_tilt_daily", "treatment_tilt_daily", "beta_plus_daily", "core_cap_daily"):
        try:
            rep["tables"][t] = await _arm_range(t)
        except Exception as e:                                     # noqa: BLE001
            rep["tables"][t] = {"error": f"{type(e).__name__}: {str(e)[:120]}"}

    rep["treatment_daily"] = {}
    try:
        rows = await _read_all("treatment_daily", {
            "select": "symbol,d,revenue_30d,holders_share", "order": "d.asc,symbol.asc"})
        by_d: dict[str, list] = {}
        for r in rows:
            by_d.setdefault(str(r["d"])[:10], []).append(r)
        ds = sorted(by_d)
        def _cnt(d: str) -> dict:
            c = {"pays": 0, "keeps": 0, "none": 0}
            for r in by_d.get(d, []):
                c[TRT.classify(r)] += 1
            return c
        rep["treatment_daily"] = {"rows": len(rows), "n_days": len(ds), "first": ds[0] if ds else None,
                                  "last": ds[-1] if ds else None,
                                  "counts_first": _cnt(ds[0]) if ds else None,
                                  "counts_last": _cnt(ds[-1]) if ds else None}
    except Exception as e:                                         # noqa: BLE001
        rep["treatment_daily"] = {"error": f"{type(e).__name__}: {str(e)[:160]}"}

    rep["prices"] = {}
    for sym in tok_syms:
        try:
            rep["prices"][f"cg::{sym}"] = await _symbol_range(sym, SRC_CG)
        except Exception as e:                                     # noqa: BLE001
            rep["prices"][f"cg::{sym}"] = {"error": f"{type(e).__name__}: {str(e)[:100]}"}
    for sym in sorted(set(trt_panel) - set(tok_syms)):
        try:
            rep["prices"][f"cg::{sym}"] = await _symbol_range(sym, SRC_CG)
        except Exception as e:                                     # noqa: BLE001
            rep["prices"][f"cg::{sym}"] = {"error": f"{type(e).__name__}: {str(e)[:100]}"}
    for sym in bp_panel:
        try:
            rep["prices"][f"bin::{sym}"] = await _symbol_range(sym, SRC_BIN)
        except Exception as e:                                     # noqa: BLE001
            rep["prices"][f"bin::{sym}"] = {"error": f"{type(e).__name__}: {str(e)[:100]}"}

    print(json.dumps(rep, ensure_ascii=False, indent=1))
    return rep


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--out", default=str(OUT_JSON))
    args = ap.parse_args()
    if args.probe:
        asyncio.run(probe())
        return
    if args.selftest:
        from t477_selection_null import selftest  # type: ignore  # pragma: no cover
        selftest()
        return
    if args.run:
        from t477_selection_null import run  # type: ignore  # pragma: no cover
        asyncio.run(run(args.out))
        return
    ap.print_help()


if __name__ == "__main__":
    main()
