"""③ 的默认形态(Jazz 11-30):**没有 ⓪ 的主观选择之前持有**,X1V 退为纸面上的机械对照;
防守只在 Jazz 签 ⓪ 之后,系统交付的盯盘清单 = S-928 的 D1(S-949 审过:回本时间、收益、乘浪都赢 X1V,只输回撤深度)。

Jazz 原话(11-30):「在我没有主观选择前,按照 cis select,现在 x1v 不满足的话,我们就回去做」「好的」(换成「清单 + 你签」)。
**这里只记纸面前向,不动钱**:真钱 T25 的加密腿现在仍由 X1V 决定在不在场(`portfolio_targets`),切换要 Jazz 单独签。

**配比 = 生产 RB_T25 的 RBv2**(波动倒数、与 T25 同事前风险、BOUNDS;`flex_alloc.rb_weights`,同 `forward_books` 的 RB_T25 臂)。
12-01 改(第一行写出来之前):原来写的是固定 T25 —— 把系统的配比拿掉了;Jazz 12-01「按照我们的系统和矢量配比不可能这么差」:
同一条加密腿,2025-01 → 2026-11 固定 T25 比 RBv2 差约 11 个点(台账「2025 – 26 诊断更正」)。

book = `cis_default`,臂(都从 START 收盘起,只追加、写过不改):
- **RB_CORE**:加密腿 = 持有 ①(`multiplier_daily.core_u_replay`)—— 基准(§5b:多头 sleeve 先对持有 ①)。
- **RB_CORE_CHK**:加密腿 = 持有 ①,按 D1 清单在场 / 现金 —— 「照清单做」的基率;**每日简报的盯盘清单读这一臂**(`CHECKLIST_ARM`)。
- **RB_CIS** / **RB_CIS_CHK**:加密腿 = CIS select(`cis_tilt_daily.cis_a1_u_replay`)/ 再按 D1 清单(S-950:回放里 CIS 不是 beta+,留着并排记)。
- **RB_CIS_Z0**:加密腿 = CIS select,按 Jazz 的 ⓪(`regime_calls`:off / flat ⇒ 现金,on 或没有判断 ⇒ 持有)。
  D1(`s928_bear_playbook.weekly_states` 的 D1 原样,用在各条腿自己的净值上):周日收盘周线结构坏(< 10 周均线 且 < 4 周前)
  **且** 稳定币 30 日供应 ≤ 0 ⇒ 下周一起防守;结构修好且(稳定币转正 或 主动买盘 ≥ 0.5)才回。读数 = `state_daily`(entity panel),7 天内最新。
  每个周日一行 `forward_book_holdings`(key = crypto_leg,weight = 0 / 1,note = 当周读数)。

**⓪ 进名册(12-04,S-968)**:同一轮另写 book `zero`(`ZERO_BOOK`)的两条**只有加密腿**的臂 —— 不混 RB 配比,与 ① 直接可比:
- **ZERO_CHK**:① × D1 清单在场 / 现金(`chk_position`,进出 10bp)—— 系统的 ⓪;
- **ZERO_JAZZ**:① × Jazz 的 ⓪(`call_position`:off / flat ⇒ 现金,其余持有)。
都从 START 收盘起 = 1。名册 `zero_chk` / `zero_jazz`(pod 角色 zero:永不从 ① 拨钱,动手是 Jazz 的签)。

**第 5 步纸面孪生(12-06)**:臂 `RB_DESK` = 同一个 RB 账户,加密腿 = 中心风险台纸面 NAV(只用已冻结的行,晚两天)——
「真钱跟风险台」签字之前,它与 RB_CORE / RB_CORE_CHK / 真钱系统子账并排前向。

判活:`select arm, min(d), max(d), count(*) from forward_book_nav where book in ('cis_default', 'zero') group by arm`;
③ 每小时循环 `_multiplier_loop` 的 detail 里 `tom_trader.cis_default`。台账:「③ 默认改为 CIS select」「2025 – 26 诊断更正」。
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Optional

WRITES_TABLES = ("forward_book_nav", "forward_book_holdings")
BOOK = "cis_default"
START = "2026-11-30"
CIS_ARM = "cis_a1_u_replay"
ARM_HOLD, ARM_CHK, ARM_Z0 = "RB_CIS", "RB_CIS_CHK", "RB_CIS_Z0"
#: 基准(RULEBOOK「多头 sleeve 先报对持有 ①」):加密腿 = 持有 ①(`multiplier_daily.core_u_replay`,cap_a1_u)。
ARM_CORE, ARM_CORE_CHK, CORE_ARM = "RB_CORE", "RB_CORE_CHK", "core_u_replay"
#: 每日简报读的盯盘清单 = 持有 ① 那条腿上的 D1(S-950:默认的证据指向持有 ①)。
CHECKLIST_ARM = ARM_CORE_CHK
#: Jazz 的 ⓪(`regime_calls`)作用到加密腿的纸面口径:off / flat ⇒ 现金;on 或没有生效的判断 ⇒ 持有 CIS select。
Z0_OUT_STATES = ("off", "flat", "short")
#: 12-06 第 5 步的纸面孪生(「真钱跟风险台」签字之前的前向对照):同一个 RB 账户,加密腿 = 中心风险台的纸面 NAV
#: (`allocation_nav_daily`:① × 敞口 + 现金袖,含 Jazz 的 ⓪)。风险台 d ≤ 今天 − 2 才冻结 ⇒ 只用已冻结的日子(晚两天,不改写)。
ARM_DESK = "RB_DESK"
RULE_DESK = ("cis_default_desk_v1:同 RB_CORE,加密腿 = 中心风险台纸面 NAV(allocation_nav_daily:① × 敞口 + 现金袖,⓪ flat / short ⇒ 0;"
             "12-08 起 l3-v5:没有生效的 Jazz 判断时清单防守 ⇒ 0);"
             "只用 d ≤ cutoff − 1 的已冻结行;第 5 步「真钱跟风险台」的纸面孪生")
#: S-968:⓪ 的两条加密腿(名册 zero_chk / zero_jazz 读这里)
ZERO_BOOK, ARM_ZERO_CHK, ARM_ZERO_JAZZ = "zero", "ZERO_CHK", "ZERO_JAZZ"
RULE_ZERO_CHK = ("zero_chk_v1:只有加密腿 = 持有 ①(multiplier_daily.core_u_replay),按 S-928 D1 清单在场 / 现金,进出 10bp;"
                 "自 START 收盘 = 1;系统的 ⓪(动手要 Jazz 签,这里只记账)")
RULE_ZERO_JAZZ = ("zero_jazz_v1:只有加密腿 = 持有 ①,按 Jazz 的 ⓪(regime_calls,governing_call 同一规则):管 d−1 的判断 off / flat ⇒ 现金,"
                  "其余(含没有判断)持有;进出 10bp;自 START 收盘 = 1")
SWITCH = 0.001
HIST_FROM = "2023-01-01"
RULE_HOLD = ("cis_default_v2:Jazz 11-30「没有主观选择前按 CIS select」;配比 = 生产 RB_T25 的 RBv2(rb_weights,BASE_T25 / BOUNDS,"
             "现金收益 0),加密腿 = cis_tilt_daily.cis_a1_u_replay;核 flex_alloc.dynamic_mix_nav,21 个共同日调仓,20bp;自 START 收盘")
RULE_CHK = ("cis_default_chk_v2:同 RB_CIS,加密腿按 S-928 D1 清单(周日:周线结构坏 且 稳定币 30 日 ≤ 0 ⇒ 下周一起现金;"
            "结构修好且(稳定币 > 0 或 主动买盘 ≥ 0.5)才回),进出 10bp;⓪ 的替身,与 Jazz 的判断并排记分")
RULE_CORE = ("cis_default_core_v2:基准 —— 同 RB_CIS,加密腿 = 持有 ①(multiplier_daily.core_u_replay);"
             "CIS select 要跑赢它才算 beta+(§5b)")
RULE_CORE_CHK = ("cis_default_core_chk_v2:同 RB_CORE,加密腿按 S-928 D1 清单在场 / 现金(用在 ① 的净值上),进出 10bp;"
                 "每日简报的盯盘清单读这一臂")
RULE_Z0 = ("cis_default_z0_v2:同 RB_CIS,加密腿按 Jazz 的 ⓪(regime_calls,governing_call 同一规则):"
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


def rb_nav(crypto: "Any", equity: "Any", gold: "Any", start: "Any", reb: int, cost: float) -> "Any":
    """配比 = 生产 RB_T25(`flex_alloc.rb_weights`,BASE_T25 / BOUNDS);核 = 生产 `dynamic_mix_nav`。"""
    from src.data.universe import flex_alloc as fa
    nav, _ = fa.dynamic_mix_nav({"crypto": crypto, "equity": equity, "gold": gold},
                                lambda h, d: fa.rb_weights(h, dict(fa.BASE_T25)), reb=reb, cost=cost, start=start)
    return nav


def leg_nav(close: "Any", pos: "Any") -> "Any":
    r = close.pct_change().fillna(0.0)
    p = pos.reindex(close.index).fillna(1.0)
    nav = (1 + p * r - p.diff().abs().fillna(0.0) * SWITCH).cumprod()
    return nav / nav.iloc[0]


def from_start(nav: "Any", start: "Any") -> "Any":
    """纯函数。整段算出的腿 → 只留 START 及以后、START = 1(位置用整段历史定,收益从 START 收盘起算)。"""
    seg = nav[nav.index >= start]
    return seg / float(seg.iloc[0]) if len(seg) else seg


# ── 读库 / 写入 ────────────────────────────────────────────────────────────

async def run_cis_default(cutoff: str) -> dict[str, Any]:
    import pandas as pd
    from src.api.store import supabase_upsert_table
    from src.data.universe import forward_books as fb
    from src.data.universe import project_x as px
    if cutoff <= START:
        return {"ok": True, "waiting": f"从 {START} 收盘起"}
    have = await fb._get_all(f"forward_book_nav?select=arm,d,nav&book=eq.{BOOK}&order=d")
    last: dict = {}
    for r in have:
        last[r["arm"]] = max(last.get(r["arm"], ""), r["d"])
    last_nav = {r["arm"]: float(r["nav"]) for r in have if r.get("nav") is not None and r["d"] == last.get(r["arm"])}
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
    wk_core: dict = {}
    if core.empty or core.index[-1] < pd.Timestamp(START):
        notes.append(f"{ARM_CORE} / {ARM_CORE_CHK}: ①({CORE_ARM})还没有 {START} 之后的行,这一轮不写")
    else:
        wk_core = chk_weekly(core, stable, taker)
        core_chk = leg_nav(core, chk_position(core.index, wk_core))
        legs += [(ARM_CORE, core, RULE_CORE), (ARM_CORE_CHK, core_chk, RULE_CORE_CHK)]
    desk_rows = await fb._get_all(f"allocation_nav_daily?select=d,nav&d=gte.{START}&order=d")
    desk = pd.Series({pd.Timestamp(r["d"]): float(r["nav"]) for r in desk_rows if r.get("nav")}, dtype=float)
    desk = desk[desk.index <= ts - pd.Timedelta(days=1)]                  # 风险台 d ≤ 今天 − 2 才冻结
    if len(desk) >= 2:
        legs.append((ARM_DESK, desk, RULE_DESK))
    else:
        notes.append(f"{ARM_DESK}: 风险台纸面 NAV 在 {START} 之后不足两天(已冻结的),这一轮不写")
    zero_legs = []                                     # S-968:⓪ 的两条加密腿(不混配比,与 ① 直接可比)
    if wk_core:
        zero_legs.append((ARM_ZERO_CHK, from_start(core_chk, pd.Timestamp(START)), RULE_ZERO_CHK))
    try:
        calls = await _calls()
        legs.append((ARM_Z0, leg_nav(cis, call_position(cis.index, calls)), RULE_Z0))
        if wk_core:
            zero_legs.append((ARM_ZERO_JAZZ, from_start(leg_nav(core, call_position(core.index, calls)), pd.Timestamp(START)),
                              RULE_ZERO_JAZZ))
    except Exception as e:  # noqa: BLE001 —— 读不到 Jazz 的判断 ⇒ 这一臂这一轮不写(不把「读不到」记成「持有」)
        notes.append(f"{ARM_Z0} / {ARM_ZERO_JAZZ}: regime_calls 读不到({type(e).__name__}),这一轮不写")
    if tf["equity"].empty or tf["gold"].empty:
        notes.append("股 / 金腿还没有前向数据")
    else:
        for arm, leg, rule in legs:
            nav = rb_nav(leg, tf["equity"], tf["gold"], pd.Timestamp(START), fb.FLEX_REB_DAYS, fb.COST_CRYPTO)
            rows += px.append_rows(BOOK, arm, nav, last.get(arm), START, rule, cutoff, stored_last=last_nav.get(arm))
    if zero_legs:
        zhave = await fb._get_all(f"forward_book_nav?select=arm,d,nav&book=eq.{ZERO_BOOK}&order=d")
        zlast: dict = {}
        for r in zhave:
            zlast[r["arm"]] = max(zlast.get(r["arm"], ""), r["d"])
        zlast_nav = {r["arm"]: float(r["nav"]) for r in zhave if r.get("nav") is not None and r["d"] == zlast.get(r["arm"])}
        for arm, nav, rule in zero_legs:
            rows += px.append_rows(ZERO_BOOK, arm, nav, zlast.get(arm), START, rule, cutoff, stored_last=zlast_nav.get(arm))
    holds = [{"book": BOOK, "arm": arm, "as_of": d.date().isoformat(), "key": "crypto_leg",
              "weight": 0.0 if v["defend"] else 1.0,
              "note": f"周线结构坏={v['flag']};稳定币30日={v['stable']};主动买盘30日={v['taker']}", "rule": rule}
             for arm, w_, rule in ((ARM_CHK, wk, RULE_CHK), (ARM_CORE_CHK, wk_core, RULE_CORE_CHK))
             for d, v in w_.items() if v.get("ready") and d >= pd.Timestamp(START) - pd.Timedelta(days=7)]
    for t, rr, oc in (("forward_book_nav", rows, "book,arm,d"), ("forward_book_holdings", holds, "book,arm,as_of,key")):
        if rr:
            w = await supabase_upsert_table(t, rr, on_conflict=oc)
            if not w.ok:
                return {"ok": False, "why": f"写 {t} 失败:{(w.why or '')[:160]}"}
    ready = [(d, v) for d, v in (wk_core or wk).items() if v.get("ready")]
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
