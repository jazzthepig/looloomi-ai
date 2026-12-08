"""今天(前端升级 P0,Jazz 12-07「加速」):一页说清今天 —— ⓪ 读数、风险台给加密腿的敞口与它由谁定、真钱四条腿、归因桥。

对外(`GET /api/v1/today`,页面 /today 与 agent 共用)。三条纪律:
1. **只从结构化字段拼,不搬内部的理由句。** decision_day / allocation_daily 里的中文 why 写着人名、实验编号、执行器的位置;
   这里只读状态码与数字(allocation_daily 核心行的 evidence.desk、decision_day 的 case_file / zero_call / real_money),
   句子由本模块按状态码生成,中英各一份。
2. **金额不出门。** 真钱腿只给占净值的比例(system_account_daily 的 tokens_usd / cash_usd ÷ equity_usd);美元数在这里
   用完即弃,响应里没有任何 *_usd 字段(tests/test_today_view.py 守)。
3. **读不到就说读不到。** 每一段各自降级,缺的写进 `missing`,不填 0、不编句子。

归因桥用 decision_record.benchmark_block 已算好的五个水平(等权基准 / ① / 可执行核心 / 真钱 / 风险台纸面),
这里只做减法,步子首尾相接:基准 → ①(加权方式)→ 可执行核心(流动性)→ 真钱(账户里其余的一切:四条腿的配比、
趋势与风险台规则、单票、执行成本)。风险台对 ① 单列,它不在这条链上。
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Mapping, Optional

#: 真钱的四条腿:键 = decision_day.real_money.targets 的键;代币按腿归类(system_account.SYSTEM_TOKENS 的分法)
LEGS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("crypto", "crypto_x1v", ("UBTC", "UETH", "BTC", "ETH")),
    ("equities", "equity", ("SPYX",)),
    ("gold", "gold", ("XAUT0",)),
    ("cash", "cash", ()),
)
LEG_LABEL = {
    "crypto": ("BTC / ETH spot", "比特币 / 以太坊现货"),
    "equities": ("Tokenised US equities", "代币化美股"),
    "gold": ("Tokenised gold", "代币化黄金"),
    "cash": ("Stablecoin cash", "稳定币现金"),
}
#: ⓪ 判断的状态 → 对外说法(描述我们自己的账户,不是对读者的建议)
ZERO_STATE = {
    "on": ("in the market", "在场"),
    "off": ("no new risk", "不加新风险"),
    "flat": ("out of the market", "空仓"),
    "short": ("out of the market, with a bearish stance", "空仓(偏空)"),
}
#: 谁定的 —— 内部 zero_source 是人名或实现细节,对外只给角色
SET_BY = {"jazz": "manager_call", "checklist": "system_checklist", "system_default": "none"}
CASH_SLEEVE = {
    "lend": ("which is placed in stablecoin lending", "放在稳定币借贷"),
    "carry": ("which runs the funding-rate carry book", "放在资金费套息"),
    None: ("which is held as plain cash", "作不计息现金"),
}
#: 水平:(长名 en, 长名 zh, 短名 en, 短名 zh) —— 短名给图的轴,长名给图下的说明
BRIDGE_LEVELS = {
    "benchmark": ("Equal-weight panel (24 names)", "等权面板(24 名)", "Benchmark", "基准"),
    "core": ("Core ① (24 names, market-cap weighted)", "核心 ①(24 名,市值加权)", "Core ①", "核心 ①"),
    "executable": ("Executable core (BTC + ETH)", "可执行核心(BTC + ETH)", "BTC + ETH", "BTC + ETH"),
    "real": ("Live account (system sub-ledger, all legs)", "真钱账户(系统子账,全部腿)", "Live account", "真钱"),
    "desk": ("Risk desk (paper)", "风险台(纸面)", "Desk (paper)", "风险台"),
}
BRIDGE_STEPS = (
    ("weighting", "benchmark", "core", ("Market-cap weighting vs equal weight", "市值加权对等权", "Weighting", "加权方式")),
    ("liquidity", "core", "executable", ("Holding only what the account can trade (BTC + ETH)", "只持有账户能交易的(BTC + ETH)",
                                         "Liquidity", "流动性")),
    ("account", "executable", "real",
     ("Everything else the live account does: the four-leg mix, the trend and desk rules, tickets, execution costs",
      "真钱账户其余的一切:四条腿的配比、趋势与风险台规则、单票、执行成本", "Account", "账户其余")),
)
HOW_TO_READ = {
    "d": "Data day (the UTC daily close the decision is computed on). plan_for = the day the decision governs.",
    "zero": "Layer-zero readings the cycle judgment is made on, descriptive and point-in-time. governing = the call in force: "
            "a signed manager call, or the system checklist when no call is in force. Unreadable dimensions are listed in "
            "missing, never shown as zero.",
    "desk": "The risk desk's crypto exposure for plan_for (0 = the crypto leg sits in the cash sleeve, 1 = fully held), "
            "which input set it (set_by), and where idle cash goes. real_money_follows_desk = the live account's crypto leg "
            "takes this exposure.",
    "legs": "The live account's four legs as shares of its net value: target (the rule's weight for the leg) and actual (the "
            "latest daily mark). Weights only - dollar amounts are not published. status: follows_desk | trend_rule | "
            "held_not_rebalanced | rebalanced_to_target | residual.",
    "bridge": "Period total returns of five levels over the same window, and the steps between them in percentage points: "
              "benchmark -> core (weighting) -> executable core (liquidity) -> live account (everything else the account does). "
              "The steps add up to live minus benchmark. desk_vs_core is the risk desk's paper record against the core; it is "
              "not on the chain. Differences of period returns, not annualised. Windows that would start before the live "
              "record opened (2026-11-30) are left out and listed in dropped_before_record: the account's first month was a "
              "trial run and is not part of the record.",
}
HOW_TO_READ["pods"] = ("Every paper book on the roster, as the risk desk sees it on d: its layer, role (core / source = reads a "
                       "cause / execution = how the core is held / control / zero = a cycle call), the ruler it is judged by "
                       "(excess over the core, its own return, or for layer zero the drawdown it cuts), the cap it may take "
                       "(budget), the weight the desk gave it (desk_weight), and its stop: drawdown so far (dd), the stop line "
                       "(max_dd_stop), days under water, forward days of record. stop_state: ok | near | breached | n/a. "
                       "No book takes weight until its forward evidence clears the desk's bar.")
HOW_TO_READ["time_machine"] = ("?d=YYYY-MM-DD returns the record as it was written for that day; past days are frozen and are "
                               "not recomputed. history gives the first and latest day on record.")
COMPLIANCE = ("Describes what CometCloud's own account did and why; positioning language only; "
              "not investment advice and not a forecast.")

#: 真钱记录的起点 = 系统子账的基准日(12-07 Jazz:「不算数。之前那个是试错盘」—— 10-30 → 11-30 是试错盘,
#: 不画、不进任何窗口)。与 other_lines.SYSTEM_RECORD_START、decision_record.REAL_START、system_account.BASE_D 同一天。
RECORD_START = "2026-11-30"
HOW_TO_READ["account_curve"] = (
    "The live record: the system's own sub-ledger in the live account, indexed to 1 on 2026-11-30 (its base), with its "
    "drawdown from the running peak and days under water. The owner's separate trades and their capital are excluded. The "
    "account's first month (2026-10-30 to 2026-11-30) was a trial run and is not part of the record. If any day moves by "
    "more than 50% the curve is withheld - that is a flow, not a return.")
#: 真钱曲线里单日 |收益| 超过这个 ⇒ 疑似出入金没扣全,整条不画(与 decision_record.SUSPECT_DAY_RET 同一口径)
SUSPECT_DAY_RET = 0.5


def curve_section(rows: Optional[list[Mapping[str, Any]]], upto: Optional[str] = None) -> Optional[dict]:
    """真钱系统子账的 NAV → 从 RECORD_START(基准日 = 1)起的指数 + 从高点的回撤 + 水下天数。
    RECORD_START 之前的点(试错盘)一律不取。疑似出入金的一天(单日 > 50%)⇒ None(不画错的曲线)。"""
    pts = [(str(r.get("d"))[:10], _f(r.get("nav"))) for r in rows or []]
    pts = sorted((d, v) for d, v in pts
                 if v is not None and v > 0 and d >= RECORD_START and (upto is None or d <= upto))
    if len(pts) < 2 or pts[0][0] != RECORD_START:
        return None
    for (_, a), (_, b) in zip(pts, pts[1:]):
        if abs(b / a - 1.0) > SUSPECT_DAY_RET:
            return None
    base, peak, uw, worst, out = pts[0][1], 0.0, 0, 0.0, []
    for d, v in pts:
        idx = v / base
        peak = max(peak, idx)
        dd = idx / peak - 1.0
        uw = uw + 1 if dd < 0 else 0
        worst = min(worst, dd)
        out.append({"d": d, "index": round(idx, 5), "dd": round(dd, 5)})
    return {"from": pts[0][0], "to": pts[-1][0], "points": out, "total": round(out[-1]["index"] - 1.0, 5),
            "max_dd": round(worst, 5), "dd_now": out[-1]["dd"], "uw_days": uw}


#: pod 的对外键 —— 内部 id 里带人名的两本换掉(名字用 combine.PUBLIC)
POD_KEY = {"zero_jazz": "zero_manager", "hl_jev": "hl_discretionary"}
LAYER_ORDER = ("⓪", "①", "①+③", "②", "③", "ⓠ", "④", "组合层", "单票")
ROLE_ORDER = ("zero", "core", "source", "execution", "control")


def pods_section(rows: Optional[list[Mapping[str, Any]]]) -> Optional[list[dict]]:
    """decision_pods_daily(kind = book)→ 对外的 pod 表。只出状态码与数字;why / desk_reason / rule / pod_spec 的文字一律不出。"""
    if not rows:
        return None
    from src.data.accounting.combine import PUBLIC
    out = []
    for r in rows:
        if r.get("kind") not in (None, "book") or not r.get("pod"):
            continue
        pid = str(r["pod"])
        name = (PUBLIC.get(pid) or (None,))[0]
        if not name:                                             # 没有对外名字的书不出门(名册里的新书要先起名)
            continue
        ev = ((r.get("pod_spec") or {}).get("evidence") or {})
        out.append({"key": POD_KEY.get(pid, pid), "name": name, "layer": r.get("layer"), "role": r.get("role"),
                    "ruler": r.get("ruler"), "budget": _r(r.get("budget")), "desk_weight": _r(r.get("desk_weight")),
                    "stop_state": r.get("stop_state"), "dd": _r(r.get("pod_dd")), "max_dd_stop": _r(r.get("max_dd_stop")),
                    "uw_days": r.get("pod_uw_days"), "review_days": r.get("review_days"),
                    "forward_days": ev.get("n_days"), "status": r.get("status")})
    lo = {k: i for i, k in enumerate(LAYER_ORDER)}
    ro = {k: i for i, k in enumerate(ROLE_ORDER)}
    out.sort(key=lambda x: (lo.get(x["layer"], 99), ro.get(x["role"], 99), x["name"]))
    return out


def _f(x: Any) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


def _r(x: Any, n: int = 4) -> Optional[float]:
    v = _f(x)
    return None if v is None else round(v, n)


def _day(s: Any) -> Optional[str]:
    return str(s)[:10] if s else None


def parse_checklist(chk: Optional[Mapping[str, Any]]) -> Optional[dict]:
    """case_file.checklist → 结构化。readings 是一串「周线结构坏=True;稳定币30日=-0.02;主动买盘30日=0.49」。"""
    if not chk or not chk.get("state"):
        return None
    txt = str(chk.get("readings") or "")
    m_s = re.search(r"周线结构坏\s*=\s*(True|False)", txt)
    m_c = re.search(r"稳定币30日\s*=\s*(-?[\d.eE-]+)", txt)
    m_t = re.search(r"主动买盘30日\s*=\s*(-?[\d.eE-]+)", txt)
    return {"state": chk.get("state"), "since": _day(chk.get("since")), "as_of": _day(chk.get("as_of")),
            "weekly_structure_broken": (m_s.group(1) == "True") if m_s else None,
            "stablecoin_supply_30d": _r(m_c.group(1)) if m_c else None,
            "taker_buy_share_30d": _r(m_t.group(1)) if m_t else None}


def zero_section(case: Mapping[str, Any], call: Optional[Mapping[str, Any]], desk_ev: Mapping[str, Any]) -> dict:
    """⓪:在生效的判断 + 案卷读数。人名、自由文本备注一律不出。"""
    src = SET_BY.get(str(desk_ev.get("zero_source") or ""), "none")
    state = desk_ev.get("zero") or "on"
    governing: dict[str, Any] = {"state": state, "set_by": src}
    if src == "manager_call" and call:
        governing |= {"effective": _day(call.get("effective_d") or call.get("at")), "expires": _day(call.get("expires_at")),
                      "scope": [str(c) for c in (call.get("battlefield") or [])][:8]}
    nar = case.get("narrative") or {}
    lev = case.get("leverage") or {}
    xa = case.get("cross_asset") or {}
    sty = case.get("crypto_style") or {}
    return {
        "governing": governing,
        "checklist": parse_checklist(case.get("checklist")),
        "narrative": {"state": nar.get("state"), "surging": [str(t) for t in (nar.get("surging") or [])],
                      "headlines": nar.get("total_headlines"), "d": _day(nar.get("d"))} if nar else None,
        "leverage": {"state": lev.get("state"), "funding_7d_ann": _r(lev.get("funding_7d_ann")),
                     "oi_change_30d": _r(lev.get("oi_chg_30d")), "d": _day(lev.get("d"))} if lev else None,
        "red_flags": [{"flag": f.get("flag"), "dist_200d": _r(f.get("dist_200"))} for f in (case.get("red_flags") or [])
                      if f.get("flag")],
        "cross_asset": {"leader": xa.get("leader"), "ret_91d": {k: _r(v) for k, v in (xa.get("ret_91d") or {}).items()},
                        "d": _day(xa.get("d"))} if xa else None,
        "crypto_style": {"state": sty.get("state"), "majors_91d": _r(sty.get("majors_91d")), "alts_91d": _r(sty.get("alts_91d")),
                         "d": _day(sty.get("d"))} if sty else None,
        "movement": _movement(case.get("movement")),
        "missing": [str(m) for m in (case.get("missing") or [])],
    }


def _movement(mv: Any) -> Optional[dict]:
    """S-974 的场移动:状态、5 天速度分位(全 / 因 / 反射)、动得最多的三维。读不到 ⇒ None(页面写「今天读不到」)。"""
    if not isinstance(mv, Mapping) or not mv.get("state"):
        return None
    pct = mv.get("pct") or {}
    return {"state": mv.get("state"), "d": _day(mv.get("d")), "pct_5d": _r(pct.get("5d")),
            "cause_pct_5d": _r((mv.get("cause") or {}).get("pct_5d")),
            "reflection_pct_5d": _r((mv.get("reflection") or {}).get("pct_5d")),
            "movers": [{"en": m.get("en"), "zh": m.get("zh"), "z": _r(m.get("z")), "kind": m.get("kind")}
                       for m in (mv.get("movers") or [])[:3] if isinstance(m, Mapping)]}


def desk_reason(e: Optional[float], gov: Mapping[str, Any], chk: Optional[Mapping[str, Any]], red_flag: bool,
                sleeve: Optional[str]) -> dict[str, str]:
    """风险台这句话:由状态码生成,中英各一。不出现交易指令式的词。"""
    if e is None:
        return {"en": "The risk desk's exposure could not be read for this day.", "zh": "这一天读不到风险台的敞口。"}
    pe = f"{e:.0%}"
    s_en, s_zh = CASH_SLEEVE.get(sleeve, CASH_SLEEVE[None])
    st = str(gov.get("state") or "on")
    st_en, st_zh = ZERO_STATE.get(st, (st, st))
    if st in ("flat", "short") and gov.get("set_by") == "manager_call":
        win_en = f" (in force {gov.get('effective')} to {gov.get('expires')})" if gov.get("expires") else ""
        win_zh = f"({gov.get('effective')} 起,{gov.get('expires')} 到期)" if gov.get("expires") else ""
        return {"en": f"Crypto exposure {pe}. The manager's layer-zero call{win_en} is {st_en}. The crypto leg waits in "
                      f"the cash sleeve, {s_en}.",
                "zh": f"加密敞口 {pe}。管理人的 ⓪ 判断是「{st_zh}」{win_zh};加密腿留在现金袖,{s_zh}。"}
    if st in ("flat", "short"):
        since = f" since {chk.get('since')}" if chk and chk.get("since") else ""
        since_zh = f"自 {chk.get('since')} 起" if chk and chk.get("since") else ""
        return {"en": f"Crypto exposure {pe}. No manager call is in force, so the system checklist is the default: the weekly "
                      f"structure is broken and stablecoin supply shrank over 30 days{since}. The crypto leg waits in the "
                      f"cash sleeve, {s_en}.",
                "zh": f"加密敞口 {pe}。没有生效的管理人判断,⓪ 默认 = 系统清单:周线结构坏、稳定币 30 日供应收缩{since_zh}。"
                      f"加密腿留在现金袖,{s_zh}。"}
    if st == "off" or red_flag:
        why_en = "the manager's layer-zero call is no new risk" if st == "off" else \
            "red flag: the crypto core is below its 200-day average"
        why_zh = "管理人的 ⓪ 判断是「不加新风险」" if st == "off" else "红旗:加密核心在 200 日线下"
        return {"en": f"Crypto exposure {pe}. {why_en[0].upper() + why_en[1:]}: no new long exposure is added; this flag on "
                      f"its own does not lower the exposure already held.",
                "zh": f"加密敞口 {pe}。{why_zh}:不加新的多头敞口;这面旗本身不降低已有敞口。"}
    return {"en": f"Crypto exposure {pe}: the default is to hold the core.", "zh": f"加密敞口 {pe}:默认持有核心。"}


def legs_section(targets: Mapping[str, Any], acct: Optional[Mapping[str, Any]], e: Optional[float],
                 follows_desk: bool) -> tuple[list[dict], list[dict], Optional[str]]:
    """真钱四条腿:目标与实际都是占净值的比例。返回 (legs, other, account_d) —— other = 不属于四条腿的代币 / 永续盯市。"""
    eq = _f((acct or {}).get("equity_usd"))
    tokens = {str(k): _f(v) or 0.0 for k, v in ((acct or {}).get("tokens_usd") or {}).items()}
    known = {t for _, _, ts in LEGS for t in ts}
    out = []
    for leg, key, toks in LEGS:
        t = targets.get(key) or {}
        tw = _f(t.get("target_w"))
        if eq and eq > 0:
            usd = (_f((acct or {}).get("cash_usd")) or 0.0) if leg == "cash" else sum(tokens.get(k, 0.0) for k in toks)
            actual = round(usd / eq, 4)
        else:
            actual = None
        if leg == "crypto":
            status = "follows_desk" if follows_desk else "trend_rule"
        elif leg == "cash":
            status = "residual"
        else:
            status = "rebalanced_to_target" if t.get("executable") else "held_not_rebalanced"
        row = {"leg": leg, "label": LEG_LABEL[leg][0], "label_zh": LEG_LABEL[leg][1], "target": _r(tw), "actual": actual,
               "status": status}
        if leg == "crypto" and follows_desk and tw is not None and e is not None:
            row["in_market_target"] = round(tw * e, 4)
        out.append(row)
    other = []
    if eq and eq > 0:
        for k, v in sorted(tokens.items()):
            if k not in known and v:
                other.append({"what": k, "actual": round(v / eq, 4)})
        pm = _f((acct or {}).get("perp_mark_usd"))
        if pm:
            other.append({"what": "perpetual tickets (mark)", "actual": round(pm / eq, 4)})
    return out, other, _day((acct or {}).get("d"))


def bridge_section(bench: Optional[Mapping[str, Any]]) -> Optional[dict]:
    """decision_record.benchmark_block 的五个水平 → 首尾相接的三步 + 风险台单列。"""
    if not bench or not bench.get("windows"):
        return None
    wins = {}
    for name, w in (bench.get("windows") or {}).items():
        tot = w.get("total") or {}
        lv = {"benchmark": _f(tot.get("benchmark")), "core": _f(tot.get("core")), "executable": _f(tot.get("exec")),
              "real": _f(tot.get("real")), "desk": _f(tot.get("desk"))}
        steps = []
        for key, a, b, (en, zh, s_en, s_zh) in BRIDGE_STEPS:
            v = (lv[b] - lv[a]) if lv[a] is not None and lv[b] is not None else None
            steps.append({"step": key, "from": a, "to": b, "value": _r(v, 5), "label": en, "label_zh": zh,
                          "short": s_en, "short_zh": s_zh})
        dvc = (lv["desk"] - lv["core"]) if lv["desk"] is not None and lv["core"] is not None else None
        wins[name] = {"from": _day(w.get("from")), "to": _day(bench.get("d")),
                      "levels": {k: _r(v, 5) for k, v in lv.items()}, "steps": steps, "desk_vs_core": _r(dvc, 5)}
    # 起点在真钱记录开账(RECORD_START)之前的窗口不出 —— 它的真钱一层含试错盘(12-07 Jazz:不算数)
    dropped = sorted(k for k, v in wins.items() if v["from"] and v["from"] < RECORD_START)
    for k in dropped:
        wins.pop(k)
    if not wins:
        return None
    return {"windows": wins, "dropped_before_record": dropped, "record_start": RECORD_START,
            "level_labels": {k: {"en": v[0], "zh": v[1], "short": v[2], "short_zh": v[3]} for k, v in BRIDGE_LEVELS.items()},
            "order": [k for k in ("since_real_start", "30d", "1d") if k in wins]}


def build(day: Optional[Mapping[str, Any]], core_alloc: Optional[Mapping[str, Any]], nav_row: Optional[Mapping[str, Any]],
          acct: Optional[Mapping[str, Any]], follows_desk: bool, pods: Optional[list[Mapping[str, Any]]] = None,
          history: Optional[Mapping[str, Any]] = None, nav_rows: Optional[list[Mapping[str, Any]]] = None) -> dict[str, Any]:
    """纯函数。各段独立降级;缺的列进 missing。"""
    missing: list[str] = []
    d = _day((day or {}).get("d")) or _day((core_alloc or {}).get("d"))
    case = (day or {}).get("case_file") or {}
    call = (day or {}).get("zero_call") or None
    desk_ev = ((core_alloc or {}).get("evidence") or {}).get("desk") or {}
    if not day:
        missing.append("decision_record")
    if not core_alloc:
        missing.append("risk_desk")
    zero = zero_section(case, call, desk_ev) if (case or desk_ev) else None
    if zero is None:
        missing.append("layer_zero")
    e = _f((nav_row or {}).get("exposure"))
    if e is None:
        e = _f((core_alloc or {}).get("exposure"))
    sleeve = ((desk_ev.get("cash") or {}).get("sleeve")) or (nav_row or {}).get("cash_sleeve")
    gov = (zero or {}).get("governing") or {}
    desk = {"crypto_exposure": _r(e), "set_by": gov.get("set_by", "none"), "zero_state": gov.get("state"),
            "red_flag": bool(desk_ev.get("red_flag")), "cash_sleeve": sleeve, "real_money_follows_desk": follows_desk,
            "d": _day((nav_row or {}).get("d")) or _day((core_alloc or {}).get("d")),
            "reason": desk_reason(e, gov, (zero or {}).get("checklist"), bool(desk_ev.get("red_flag")), sleeve)}
    targets = ((day or {}).get("real_money") or {}).get("targets") or {}
    legs, other, acct_d = legs_section(targets, acct, e, follows_desk)
    if not acct:
        missing.append("account_marks")
    if not targets:
        missing.append("leg_targets")
    rv2 = targets.get("rv2") or {}
    bridge = bridge_section(((day or {}).get("real_money") or {}).get("benchmark"))
    if bridge is None:
        missing.append("bridge")
    pod_rows = pods_section(pods)
    if pod_rows is None:
        missing.append("pods")
    curve = curve_section(nav_rows, d)
    if curve is None:
        missing.append("account_curve")
    plan_for = (dt.date.fromisoformat(d) + dt.timedelta(days=1)).isoformat() if d else None
    hist = {"first": _day((history or {}).get("first")), "latest": _day((history or {}).get("latest"))}
    return {
        "status": "ok" if d else "unavailable",
        "d": d, "plan_for": plan_for,
        "is_latest": bool(d and hist["latest"] and d == hist["latest"]),
        "history": hist,
        "as_of": {"decision": d, "desk": desk["d"], "account": acct_d, "computed_at": (day or {}).get("computed_at")},
        "zero": zero, "desk": desk,
        "legs": legs, "legs_other": other,
        "tickets": {"gross_cap": _r(rv2.get("target_w"))} if rv2 else None,
        "pods": pod_rows,
        "account_curve": curve,
        "bridge": bridge,
        "missing": missing,
        "how_to_read": HOW_TO_READ, "compliance": COMPLIANCE,
    }


D_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


async def load(d: Optional[str] = None) -> dict[str, Any]:
    """读五张表(各自失败各自降级),交给 build。d = None ⇒ 最新一天;给了 d ⇒ 那一天写下的记录(时光机:过去的天已冻结,
    不重算)。账户盯市取 ≤ d 的最近一行。决策记录 d 那天没有 ⇒ status = unavailable,不拿别的天顶替。"""
    if d is not None and not D_RE.fullmatch(d):
        raise ValueError("d must be YYYY-MM-DD")
    from src.data.allocation.allocator import CORE
    from src.data.execution import desk_follow
    from src.data.style.header import _read_all

    async def rows(table: str, q: dict) -> Optional[list[dict]]:
        try:
            return await _read_all(table, q)
        except Exception:                                        # noqa: BLE001 —— 读不到 = 这一段降级,不是整页 500
            return None

    async def one(table: str, q: dict) -> Optional[dict]:
        r = await rows(table, q)
        return r[0] if r else None

    at = (lambda col="d": {col: f"eq.{d}"}) if d else (lambda col="d": {})
    latest = {"order": "d.desc", "limit": "1"}
    first_row = await one("decision_day", {"select": "d", "order": "d.asc", "limit": "1"})
    latest_row = await one("decision_day", {"select": "d", **latest})
    day = await one("decision_day", {"select": "d,case_file,zero_call,real_money,computed_at", **latest, **at()})
    dd = (day or {}).get("d") or d
    core = await one("allocation_daily", {"select": "d,weight,exposure,evidence", "book": f"eq.{CORE}", **latest,
                                          **({"d": f"eq.{dd}"} if dd else {})})
    nav = await one("allocation_nav_daily", {"select": "d,exposure,cash_sleeve", **latest, **({"d": f"eq.{dd}"} if dd else {})})
    acct = await one("system_account_daily", {"select": "d,cash_usd,tokens_usd,perp_mark_usd,equity_usd", **latest,
                                              **({"d": f"lte.{dd}"} if dd else {})})
    pods = await rows("decision_pods_daily", {"select": "pod,kind,layer,role,ruler,budget,desk_weight,stop_state,pod_dd,"
                                                        "max_dd_stop,pod_uw_days,review_days,status,pod_spec",
                                              "kind": "eq.book", "d": f"eq.{dd}", "order": "pod.asc"}) if dd else None
    hist = {"first": (first_row or {}).get("d"), "latest": (latest_row or {}).get("d")}
    if d and not day:
        return {"status": "unavailable", "d": d, "history": {k: _day(v) for k, v in hist.items()},
                "missing": ["decision_record"], "how_to_read": HOW_TO_READ, "compliance": COMPLIANCE}
    try:
        from src.data.accounting.system_account import system_nav_rows
        navs = await system_nav_rows(RECORD_START)
    except Exception:                                            # noqa: BLE001 —— 曲线读不到只少这一段
        navs = None
    return build(day, core, nav, acct, desk_follow.enabled(), pods, hist, navs)
