"""第 5 步:真钱的加密腿跟中心风险台,而不是 X1V(12-07 Jazz 签:「清单当默认」⇒ **开**)。

## 为什么先把开关建好

整体交易升级第 5 步(「真钱跟风险台」)一直在等 Jazz 签字;签了之后还要再建、再测、再上线,中间就是好几天。
12-07 Jazz 在「没有生效的 ⓪ 判断时听谁的」三选一里选了「清单当默认」,并同意做完就开 ⇒ **默认开**;
紧急退回 X1V = Railway 设 `REAL_FOLLOWS_DESK=off`(下一轮计划起生效)。前向对照在决策记录的「第 5 步纸面孪生」那一行。

## 开了之后加密腿怎么定(只换「在场多少」,其余不动)

- **敞口 e** = 风险台最新一天(≤ asof)的 ① 份额 × 敞口(`allocation_nav_daily` 的 core_weight × exposure,每天一行),
  再按**今天**的 ⓪ 收紧:生效的 Jazz 判断 flat / short ⇒ 0、off ⇒ 封顶 1;**没有生效的判断且清单(D1)防守 ⇒ 0**
  (l3-v5,与风险台 `allocator.zero_default` 同一条规则,今天就用,不等风险台的下一行)。**真钱只做现货:e 截在 [0, 1]**。
- **BTC / ETH 的分法** = 两者最新市值的比例(= 对外归因链里的「可执行核心」`cap_btceth`,S-967)。
- 目标权重 = e × 市值份额,占加密腿额度(与 X1V 的权重同一个口径、同一条执行路径、同一条灾难止损线)。
- 风险台或市值读不到 ⇒ 这一轮计划 `ok = False`(主机不动,5 分钟后再取)—— 不悄悄退回 X1V,也不猜。

开关关着(`REAL_FOLLOWS_DESK=off`)时 `build_host_plan` 不用这里的目标,X1V 照旧。
"""
from __future__ import annotations

import datetime as dt
import os
from typing import Any, Optional

ENV = "REAL_FOLLOWS_DESK"
SIGNAL_REF = "desk_follow_v1:第 5 步(Jazz 签字后开)· 加密腿 = 风险台 ① 敞口 × BTC / ETH 市值份额"
COINS = ("BTC", "ETH")


def enabled() -> bool:
    """12-07 起默认开(Jazz 签);只有显式 off / 0 / false / no 才关。"""
    return os.environ.get(ENV, "on").strip().lower() not in ("off", "0", "false", "no")


def exposure_today(desk_row: Optional[dict], call_state: Optional[str],
                   checklist: Optional[tuple[str, bool]] = None) -> tuple[Optional[float], str]:
    """纯函数。desk_row = allocation_nav_daily 的一行 {d, weight(= core_weight), exposure};call_state = 今天生效的 Jazz ⓪
    (None = 没有);checklist = 管今天的清单周日行 (as_of, 防守?)(`allocator.checklist_on`)。→ (e ∈ [0, 1], 一句为什么)。"""
    if not desk_row or desk_row.get("exposure") is None or desk_row.get("weight") is None:
        return None, "风险台(allocation_nav_daily)读不到"
    e = float(desk_row["weight"]) * float(desk_row["exposure"])
    why = f"风险台 {str(desk_row.get('d'))[:10]}:① {float(desk_row['weight']):.0%} × 敞口 {float(desk_row['exposure']):.2f}"
    state = call_state or "on"
    if call_state is None and checklist and checklist[1]:
        e, why = 0.0, why + f";没有生效的 Jazz 判断、清单 {checklist[0]} 周日防守 ⇒ 0(⓪ 默认 = 清单)"
    elif state in ("flat", "short"):
        e, why = 0.0, why + f";今天的 ⓪ = {state} ⇒ 0"
    elif state == "off":
        e, why = min(e, 1.0), why + ";今天的 ⓪ = off ⇒ 封顶 1"
    e2 = min(1.0, max(0.0, e))
    if e2 != e:
        why += f";真钱只做现货 ⇒ 截到 {e2:.2f}"
    return e2, why


def desk_targets(e: float, mcaps: dict[str, float]) -> Optional[dict[str, float]]:
    """纯函数。e × BTC / ETH 市值份额;市值缺一个 ⇒ None。"""
    if any(not mcaps.get(c) or mcaps[c] <= 0 for c in COINS):
        return None
    tot = sum(float(mcaps[c]) for c in COINS)
    return {c: round(e * float(mcaps[c]) / tot, 6) for c in COINS}


def apply(core: dict[str, Any], e: Optional[float], why: str, mcaps: dict[str, float]) -> dict[str, Any]:
    """纯函数。X1V 的计划核 → 跟风险台的计划核(止损线、限额、sleeve 都不变;X1V 的目标留作记录)。读不到 ⇒ ok False。"""
    if not core.get("ok"):
        return core
    t = desk_targets(e, mcaps) if e is not None else None
    if t is None:
        return {**core, "ok": False, "why": f"第 5 步开着,但{why if e is None else 'BTC / ETH 市值读不到'} —— 这一轮不出计划,主机不动"}
    return {**core, "targets": t, "x1v_targets": core.get("targets"), "targets_source": "desk", "signal_ref": SIGNAL_REF,
            "desk": {"exposure": e, "why": why, "mcap_share": {c: round(float(mcaps[c]) / sum(float(mcaps[x]) for x in COINS), 4)
                                                            for c in COINS}}}


async def load_inputs(asof: str, today: dt.date) -> tuple[Optional[dict], Optional[str], dict[str, float], Optional[tuple[str, bool]]]:
    from src.data.allocation.allocator import checklist_on
    from src.data.execution.regime_call import governing_call, read_calls
    from src.data.style.header import _read_all
    rows = await _read_all("allocation_nav_daily", {"select": "d,core_weight,exposure", "d": f"lte.{asof}", "order": "d.desc", "limit": "1"})
    rows = [{"d": r["d"], "weight": r.get("core_weight"), "exposure": r.get("exposure")} for r in rows]
    call = governing_call(await read_calls(), today)
    mc = await _read_all("asset_mcap_daily", {"select": "symbol,d,mcap", "symbol": f"in.({','.join(COINS)})",
                                              "d": f"lte.{asof}", "order": "d.desc", "limit": "6"})
    mcaps: dict[str, float] = {}
    for r in mc:
        if r["symbol"] not in mcaps and r.get("mcap"):
            mcaps[r["symbol"]] = float(r["mcap"])
    ck = await _read_all("forward_book_holdings", {"select": "as_of,weight", "book": "eq.cis_default", "arm": "eq.RB_CORE_CHK",
                                                   "key": "eq.crypto_leg", "order": "as_of.asc"})
    checklist = checklist_on([(str(r["as_of"])[:10], float(r["weight"]) == 0.0) for r in ck if r.get("weight") is not None], today)
    return (rows[0] if rows else None), (call or {}).get("state"), mcaps, checklist
