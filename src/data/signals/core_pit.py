"""S-700:按时点的 ① 回放臂 `cap_pit24` → `core_variants_daily`(逐月前 24 大市值、含死币,2019 起)。

## 为什么

`registry.core_nav` 10-02 之前那一段 = 库函数 `core_alpha_daily`:**今天**的 24 个名字回填到 2015。SOL / AVAX / APT / SUI 在 2019 不存在,
EOS / XEM / BSV / LUNA / FTT 在 2019–2022 真在前 24 里、后来归零或掉出去 —— 一个都不在。幸存者名单的历史收益偏高,状态层与评估层拿它当基准。

## 规则(台账 S-700 + 两条修订;**10-31 起 `registry.core_nav` 的历史段读这条臂(Jazz「换」);不改任何前向账本**)

- 库函数 `core_pit_members` / `core_pit_daily`(migrations/2026-10-30_core_pit.sql):每月第一天按上月最后一个有数的日子的市值取前 24,
  排稳定币 / 包裹凭证 / 代币化债权,选成员那天 volume/mcap ≥ 1%;权重 = 市值加权、单币 ≤ 40%、每日再平衡 —— 与 `core_alpha_daily(alpha=1)` 同一套公式。
- 每 6 小时整条重算,写 `core_variants_daily` 臂 `cap_pit24`;前向行(d ≥ inception = 2026-10-30)由 forward_lock 冻结。**它现在是 ① 10-02 之前的历史锚**(`registry.HISTORY_ARM`)。
- `code_ref = S-700 core_pit v1`。一并写一份描述表(逐年 cap_pit24 vs 幸存者 ① vs BTC)进 loop_attempt detail —— 判读交 Jazz。

## S-967(Jazz 12-04「我们做一个等权指数来做 benchmark 的,实际交易因为有流动性和 infra 限制的问题」)

同一轮再写两条臂(同一张表、同一个 forward_lock,前向起点 2026-12-04):
- `ew_pit24` = **对外基准**:同一份按时点成员(`core_pit_members`),月初等权、月内漂移、每月重选,不扣成本
  (库函数 `core_pit_ew_daily`,migrations/2026-12-04_core_pit_ew.sql)。读法只有一个:`registry.benchmark_nav`。
- `cap_btceth` = **可执行核心**:真钱执行器今天只在 HL 现货交易 BTC / ETH ⇒ 两者按前一日市值加权、每日再平衡、不扣成本。
  可执行名单扩了另起新臂。读法:`registry.exec_core_nav`。
基准 → ①(市值加权)→ 可执行核心 → 风险台 → 真钱,逐层一个差,每天写进决策记录(`decision_record.benchmark_block`)。

## 判活

    select arm, min(d), max(d), count(*) from core_variants_daily where arm in ('cap_pit24', 'ew_pit24', 'cap_btceth') group by 1;
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Optional

import pandas as pd

TABLE = "core_variants_daily"
WRITES_TABLES = (TABLE,)
ARM = "cap_pit24"
N, CAP = 24, 0.40
START = "2019-01-01"
INCEPTION = "2026-10-30"
CODE_REF = "S-700 core_pit v1"
#: S-967:对外基准(等权)与可执行核心(BTC + ETH 市值加权)
BENCH_ARM, EXEC_ARM = "ew_pit24", "cap_btceth"
BENCH_INCEPTION = "2026-12-04"
BENCH_CODE_REF = "S-967 core_pit_ew v1"
EXEC_CODE_REF = "S-967 cap_btceth v1"
EXEC_SYMBOLS = ("BTC", "ETH")


def nav_rows(rets: pd.Series, now_iso: str, arm: str = ARM, inception: str = INCEPTION, code_ref: str = CODE_REF) -> list[dict]:
    """纯函数。日收益 → 臂的行(nav 从 1 复利)。"""
    rets = rets.sort_index().dropna()
    nav = (1 + rets).cumprod()
    return [{"d": d.date().isoformat(), "arm": arm, "ret": round(float(v), 8), "nav": round(float(nav[d]), 8),
             "inception": inception, "code_ref": code_ref, "computed_at": now_iso} for d, v in rets.items()]


def cap_weighted_returns(price: pd.DataFrame, mcap: pd.DataFrame) -> pd.Series:
    """纯函数。按前一日市值加权、每日再平衡的组合日收益(两边都有昨天与今天价格、昨天有市值的币才进当天)。"""
    price, mcap = price.sort_index(), mcap.sort_index()
    r = price / price.shift(1) - 1
    w = mcap.shift(1).where(r.notna())
    w = w.div(w.sum(axis=1), axis=0)
    out = (w * r).sum(axis=1, min_count=1)
    return out[w.notna().any(axis=1)].dropna()


def _ann(x: pd.Series) -> Optional[float]:
    x = x.dropna()
    if len(x) < 30:
        return None
    g = float((1 + x).prod())
    return round(g ** (365.0 / len(x)) - 1, 4) if g > 0 else None


def _mdd(x: pd.Series) -> Optional[float]:
    x = x.dropna()
    if len(x) < 30:
        return None
    nav = (1 + x).cumprod()
    return round(float((nav / nav.cummax() - 1).min()), 4)


def yearly_table(pit: pd.Series, survivor: pd.Series, btc: pd.Series) -> dict[str, dict[str, Any]]:
    """纯函数。逐年:三条线的年化与最大回撤(描述,不判)。"""
    out: dict[str, dict[str, Any]] = {}
    for y in sorted({d.year for d in pit.index}):
        sel = lambda s: s[(s.index.year == y)]  # noqa: E731
        out[str(y)] = {"pit": {"ann": _ann(sel(pit)), "mdd": _mdd(sel(pit)), "days": int(sel(pit).dropna().shape[0])},
                       "survivor": {"ann": _ann(sel(survivor)), "mdd": _mdd(sel(survivor))},
                       "btc": {"ann": _ann(sel(btc)), "mdd": _mdd(sel(btc))}}
    return out


async def run_once() -> dict[str, Any]:
    from src.api.store import supabase_rpc_all
    from src.data.accounting.forward_lock import write_locked
    target = (datetime.now(timezone.utc).date() - pd.Timedelta(days=1)).isoformat()
    rows = await supabase_rpc_all("core_pit_daily", {"p_start": START, "p_end": target, "p_n": N, "p_cap": CAP}, {"order": "d.asc"})
    if not isinstance(rows, list) or not rows:
        return {"ok": False, "refused": True, "written": 0, "reason": "core_pit_daily 读不到或 0 行"}
    pit = pd.Series({pd.Timestamp(r["d"]): float(r["ret"]) for r in rows if r.get("ret") is not None}).sort_index()
    if pit.empty or not math.isfinite(float(pit.iloc[-1])):
        return {"ok": False, "refused": True, "written": 0, "reason": "core_pit_daily 没有有效收益"}
    now = datetime.now(timezone.utc).isoformat()
    out = nav_rows(pit, now)
    w = await write_locked(TABLE, out, key="arm", on_conflict="d,arm")
    if not w["ok"]:
        return {"ok": False, "refused": False, "written": w["written"], "reason": f"写入失败:{w['why']}"}
    # S-967:对外基准(等权)与可执行核心 —— 各自单独 try:写不出不挡 ① 的历史臂,但要在结果里说出来
    extra: dict[str, Any] = {}
    try:
        ew = await supabase_rpc_all("core_pit_ew_daily", {"p_start": START, "p_end": target, "p_n": N}, {"order": "d.asc"})
        ser = pd.Series({pd.Timestamp(r["d"]): float(r["ret"]) for r in ew or [] if r.get("ret") is not None}).sort_index()
        if ser.empty:
            extra[BENCH_ARM] = {"ok": False, "why": "core_pit_ew_daily 读不到或 0 行"}
        else:
            wb = await write_locked(TABLE, nav_rows(ser, now, BENCH_ARM, BENCH_INCEPTION, BENCH_CODE_REF), key="arm", on_conflict="d,arm")
            extra[BENCH_ARM] = {"ok": wb["ok"], "written": wb.get("written"), "why": wb.get("why"), "last": ser.index.max().date().isoformat()}
    except Exception as e:                                               # noqa: BLE001
        extra[BENCH_ARM] = {"ok": False, "why": f"{type(e).__name__}: {str(e)[:160]}"}
    try:
        from src.data.style.header import _read_all as _ra
        px, mc = {}, {}
        for sym in EXEC_SYMBOLS:
            rows_s = await _ra("asset_mcap_daily", {"select": "d,price,mcap", "symbol": f"eq.{sym}", "d": f"gte.{START}", "order": "d.asc"})
            px[sym] = pd.Series({pd.Timestamp(r["d"]): float(r["price"]) for r in rows_s if r.get("price")})
            mc[sym] = pd.Series({pd.Timestamp(r["d"]): float(r["mcap"]) for r in rows_s if r.get("mcap")})
        ser = cap_weighted_returns(pd.DataFrame(px), pd.DataFrame(mc))
        ser = ser[ser.index <= pd.Timestamp(target)]
        we = await write_locked(TABLE, nav_rows(ser, now, EXEC_ARM, BENCH_INCEPTION, EXEC_CODE_REF), key="arm", on_conflict="d,arm")
        extra[EXEC_ARM] = {"ok": we["ok"], "written": we.get("written"), "why": we.get("why"), "last": ser.index.max().date().isoformat()}
    except Exception as e:                                               # noqa: BLE001
        extra[EXEC_ARM] = {"ok": False, "why": f"{type(e).__name__}: {str(e)[:160]}"}
    # 描述表:对幸存者 ①(core_alpha_daily alpha=1)与 BTC
    desc: dict[str, Any] = {}
    try:
        surv_rows = await supabase_rpc_all("core_alpha_daily", {"p_start": START}, {"alpha": "eq.1", "order": "d.asc"})
        surv = pd.Series({pd.Timestamp(r["d"]): float(r["ret"]) for r in surv_rows or [] if r.get("ret") is not None
                          and float(r.get("alpha", -1)) == 1.0}).sort_index()
        from src.data.style.header import _read_all
        b = await _read_all("asset_mcap_daily", {"select": "d,price", "symbol": "eq.BTC", "d": f"gte.{START}", "order": "d.asc"})
        btc = pd.Series({pd.Timestamp(r["d"]): float(r["price"]) for r in b if r.get("price")}).sort_index().pct_change()
        desc = {"yearly": yearly_table(pit, surv, btc), "first_d": pit.index.min().date().isoformat(),
                "n_days": int(len(pit)), "top_symbol_last": rows[-1].get("top_symbol"), "n_last": rows[-1].get("n")}
    except Exception as e:                                               # noqa: BLE001 —— 描述表读不到不影响臂落表
        desc = {"error": f"{type(e).__name__}: {str(e)[:160]}"}
    bad = [k for k, v in extra.items() if not v.get("ok")]
    return {"ok": not bad, "refused": False, "written": w["written"],
            "reason": f"cap_pit24 {pit.index.min().date()} → {target}" + (f";写不出:{', '.join(bad)}" if bad else ""),
            "lock": w["lock"], "desc": desc, "s967": extra}
