"""③ 的默认形态(Jazz 11-30):**没有 ⓪ 的主观选择之前,按 CIS select 持有**;X1V 退为纸面上的机械对照;
防守只在 Jazz 签 ⓪ 之后,系统交付的盯盘清单 = S-928 的 D1(S-949 审过:回本时间、收益、乘浪都赢 X1V,只输回撤深度)。

Jazz 原话(11-30):「在我没有主观选择前,按照 cis select,现在 x1v 不满足的话,我们就回去做」「好的」(换成「清单 + 你签」)。
**这里只记纸面前向,不动钱**:真钱 T25 的加密腿现在仍由 X1V 决定在不在场(`portfolio_targets`),切换要 Jazz 单独签。

book = `cis_default`,两条臂(都从 START 收盘起,只追加、写过不改):
- **T25_CIS**:多资产固定 T25(加密 30 / ACWI 30 / XAUUSD 20 / 现金 20),加密腿 = CIS select(`cis_tilt_daily` 的 `cis_a1_u_replay`:
  ① 权重 × exp(0.5·z_CIS),单币 ≤ 40%)—— 没有 ⓪ 时的默认。
- **T25_CIS_CHK**:同上,加密腿按 D1 清单在场 / 现金 —— 「照清单做」的基率,与 Jazz 实际的 ⓪ 判断并排记分。
- **T25_CORE**(基准,12-01 补):同上,加密腿 = 持有 ① —— CIS select 要跑赢它才算 beta+(回放 2023 → 2026-11 它没有:2.51 对 2.65)。
- **T25_CIS_Z0**:同上,加密腿按 Jazz 的 ⓪(`regime_calls`,他对加密的情绪 / 状态判断):off / flat ⇒ 现金,on 或没有判断 ⇒ 持有
  (Jazz 11-30 问「crypto 的情绪判断不是 regime_call 的话是什么」—— 就是它;此前它只管票,这一臂把它接到加密腿上,纸面记分)。
  D1(`s928_bear_playbook.weekly_states` 的 D1 原样,对象换成 CIS 腿的净值):周日收盘周线结构坏(< 10 周均线 且 < 4 周前)
  **且** 稳定币 30 日供应 ≤ 0 ⇒ 下周一起防守;结构修好且(稳定币转正 或 主动买盘 ≥ 0.5)才回。读数 = `state_daily`(entity panel),7 天内最新。
  每个周日一行 `forward_book_holdings`(key = crypto_leg,weight = 0 / 1,note = 当周读数)—— 这就是给 Jazz 的盯盘清单。

判活:`select arm, min(d), max(d), count(*) from forward_book_nav where book = 'cis_default' group by arm`;
③ 每小时循环 `_multiplier_loop` 的 detail 里 `tom_trader.cis_default`。台账:「③ 默认改为 CIS select」。
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Optional

WRITES_TABLES = ("forward_book_nav", "forward_book_holdings")
BOOK = "cis_default"
START = "2026-11-30"
CIS_ARM = "cis_a1_u_replay"
ARM_HOLD, ARM_CHK, ARM_Z0 = "T25_CIS", "T25_CIS_CHK", "T25_CIS_Z0"
#: 基准(RULEBOOK「多头 sleeve 先报对持有 ①」;12-01 补):加密腿 = 持有 ①(`multiplier_daily.core_u_replay`,cap_a1_u)。
ARM_CORE, CORE_ARM = "T25_CORE", "core_u_replay"
#: Jazz 的 ⓪(`regime_calls`)作用到加密腿的纸面口径:off / flat ⇒ 现金;on 或没有生效的判断 ⇒ 持有 CIS select。
Z0_OUT_STATES = ("off", "flat")
SWITCH = 0.001
HIST_FROM = "2023-01-01"
RULE_HOLD = ("cis_default_v1:Jazz 11-30「没有主观选择前按 CIS select」;固定 T25(加密 30 / ACWI 30 / XAUUSD 20 / 现金 20),"
             "加密腿 = cis_tilt_daily.cis_a1_u_replay;核 flex_alloc.dynamic_mix_nav,21 个共同日调仓,20bp;自 START 收盘")
RULE_CHK = ("cis_default_chk_v1:同 T25_CIS,加密腿按 S-928 D1 清单(周日:周线结构坏 且 稳定币 30 日 ≤ 0 ⇒ 下周一起现金;"
            "结构修好且(稳定币 > 0 或 主动买盘 ≥ 0.5)才回),进出 10bp;⓪ 的替身,与 Jazz 的判断并排记分")
RULE_CORE = ("cis_default_core_v1:基准 —— 同 T25_CIS,加密腿 = 持有 ①(multiplier_daily.core_u_replay);"
             "CIS select 要跑赢它才算 beta+(§5b)")
RULE_Z0 = ("cis_default_z0_v1:同 T25_CIS,加密腿按 Jazz 的 ⓪(regime_calls,governing_call 同一规则):"
           "管 d 的判断是 off / flat ⇒ d+1 起现金,on 或没有生效的判断 ⇒ 持有;进出 10bp —— Jazz 的情绪判断作用到加密腿的记分")


# ── 纯函数 ──────────────────────────────────────────────────────────────────

def _asof(s: dict, d: dt.date, max_age: int = 7) -> Optional[float]:
    for k in range(max_age + 1):
        v = s.get(d - dt.timedelta(days=k))
        if v is not None:
            return v
    return None


def chk_weekly(close: "Any", stable: dict, taker: dict) -> dict:
    """S-928 D1,逐字同式:{周日: {defend, ready, flag, stable, taker}}。close = 日历日净值(pd.Series,DatetimeIndex)。"""
    import numpy as np
    suns = [d for d in close.index if d.weekday() == 6]
    wk = [float(close.loc[d]) for d in suns]
    out, defend = {}, False
    for j, s in enumerate(suns):
        if j < 9:
            out[s] = {"defend": False, "ready": False}
            continue
        flag = wk[j] < float(np.mean(wk[j - 9:j + 1])) and wk[j] < wk[j - 4]
        st, tk = _asof(stable, s.date()), _asof(taker, s.date())
        drain = st is not None and st <= 0
        leave = (not flag) and ((st is not None and st > 0) or (tk is not None and tk >= 0.5))
        defend = (defend and not leave) or ((not defend) and flag and drain)
        out[s] = {"defend": bool(defend), "ready": True, "flag": bool(flag), "stable": st, "taker": tk}
    return out


def chk_position(index: "Any", weekly: dict) -> "Any":
    """第 t 天的在场 = t 之前最近一个周日(不含 t)的判定:防守 ⇒ 0,否则 1。"""
    import pandas as pd
    cur, out = False, []
    for d in index:
        out.append(0.0 if cur else 1.0)
        if d in weekly:
            cur = weekly[d]["defend"]
    return pd.Series(out, index=index)


def call_position(index: "Any", calls: list[dict]) -> "Any":
    """第 t 天的在场 = 管 t−1 那天的 Jazz 判断(`regime_call.governing_call`):off / flat ⇒ 0,其余(含没有判断)⇒ 1。"""
    import pandas as pd
    from src.data.execution.regime_call import governing_call
    out = []
    for d in index:
        c = governing_call(calls, (d - pd.Timedelta(days=1)).date())
        out.append(0.0 if (c and c.get("state") in Z0_OUT_STATES) else 1.0)
    return pd.Series(out, index=index)


async def _calls() -> list[dict]:
    from src.data.execution.regime_call import read_calls
    return await read_calls()


def leg_nav(close: "Any", pos: "Any") -> "Any":
    r = close.pct_change().fillna(0.0)
    p = pos.reindex(close.index).fillna(1.0)
    nav = (1 + p * r - p.diff().abs().fillna(0.0) * SWITCH).cumprod()
    return nav / nav.iloc[0]


# ── 读库 / 写入 ────────────────────────────────────────────────────────────

async def run_cis_default(cutoff: str) -> dict[str, Any]:
    import pandas as pd
    from src.api.store import supabase_upsert_table
    from src.data.universe import forward_books as fb
    from src.data.universe import project_x as px
    if cutoff <= START:
        return {"ok": True, "waiting": f"从 {START} 收盘起"}
    have = await fb._get_all(f"forward_book_nav?select=arm,d&book=eq.{BOOK}&order=d")
    last: dict = {}
    for r in have:
        last[r["arm"]] = max(last.get(r["arm"], ""), r["d"])
    ts = pd.Timestamp(cutoff)
    cis_rows = await fb._get_all(f"cis_tilt_daily?select=d,nav&arm=eq.{CIS_ARM}&d=gte.{HIST_FROM}&order=d")
    cis = pd.Series({pd.Timestamp(r["d"]): float(r["nav"]) for r in cis_rows if r.get("nav")}, dtype=float)
    cis = cis[cis.index <= ts]
    if cis.empty or cis.index[-1] < pd.Timestamp(START):
        return {"ok": True, "waiting": f"CIS 腿({CIS_ARM})还没有 {START} 之后的行"}
    feats = await fb._get_all("state_daily?select=d,feature,value&entity=eq.panel"
                              f"&feature=in.(stable_supply_30d,taker_buy_share_30d)&d=gte.{HIST_FROM}&order=d")
    stable = {dt.date.fromisoformat(r["d"]): float(r["value"]) for r in feats if r["feature"] == "stable_supply_30d" and r.get("value") is not None}
    taker = {dt.date.fromisoformat(r["d"]): float(r["value"]) for r in feats if r["feature"] == "taker_buy_share_30d" and r.get("value") is not None}
    wk = chk_weekly(cis, stable, taker)
    chk = leg_nav(cis, chk_position(cis.index, wk))
    tf = await fb._flex_tradfi_legs(cutoff)
    notes, rows = [], []
    legs = [(ARM_HOLD, cis, RULE_HOLD), (ARM_CHK, chk, RULE_CHK)]
    core_rows = await fb._get_all(f"multiplier_daily?select=d,nav&arm=eq.{CORE_ARM}&d=gte.{HIST_FROM}&order=d")
    core = pd.Series({pd.Timestamp(r["d"]): float(r["nav"]) for r in core_rows if r.get("nav")}, dtype=float)
    core = core[core.index <= ts]
    if core.empty or core.index[-1] < pd.Timestamp(START):
        notes.append(f"{ARM_CORE}: ①({CORE_ARM})还没有 {START} 之后的行,这一轮不写")
    else:
        legs.append((ARM_CORE, core, RULE_CORE))
    try:
        legs.append((ARM_Z0, leg_nav(cis, call_position(cis.index, await _calls())), RULE_Z0))
    except Exception as e:  # noqa: BLE001 —— 读不到 Jazz 的判断 ⇒ 这一臂这一轮不写(不把「读不到」记成「持有」)
        notes.append(f"{ARM_Z0}: regime_calls 读不到({type(e).__name__}),这一轮不写")
    if tf["equity"].empty or tf["gold"].empty:
        notes.append("股 / 金腿还没有前向数据")
    else:
        for arm, leg, rule in legs:
            nav = px.flex_nav(leg, tf["equity"], tf["gold"], pd.Timestamp(START), fb.FLEX_REB_DAYS, fb.COST_CRYPTO)
            rows += px.append_rows(BOOK, arm, nav, last.get(arm), START, rule, cutoff)
    holds = [{"book": BOOK, "arm": ARM_CHK, "as_of": d.date().isoformat(), "key": "crypto_leg",
              "weight": 0.0 if v["defend"] else 1.0,
              "note": f"周线结构坏={v['flag']};稳定币30日={v['stable']};主动买盘30日={v['taker']}", "rule": RULE_CHK}
             for d, v in wk.items() if v.get("ready") and d >= pd.Timestamp(START) - pd.Timedelta(days=7)]
    for t, rr, oc in (("forward_book_nav", rows, "book,arm,d"), ("forward_book_holdings", holds, "book,arm,as_of,key")):
        if rr:
            w = await supabase_upsert_table(t, rr, on_conflict=oc)
            if not w.ok:
                return {"ok": False, "why": f"写 {t} 失败:{(w.why or '')[:160]}"}
    ready = [(d, v) for d, v in wk.items() if v.get("ready")]
    today = ready[-1] if ready else None
    since = None
    if today and today[1]["defend"]:
        for d, v in reversed(ready):
            if not v["defend"]:
                break
            since = d.date().isoformat()
    out = {"ok": True, "nav_written": len(rows), "checklist": None if not today else
           {"as_of": today[0].date().isoformat(), "state": "防守" if today[1]["defend"] else "持有", "since": since}}
    if notes:
        out["notes"] = notes
    return out
