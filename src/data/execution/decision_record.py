"""每天一张交易决策记录(整体交易升级第 1 步;Jazz 12-03「好的,非常好,直接开始吧」)。

设计内核:钱由一个组合决定 —— ⓪ 周期判断 → 状态(相似态概率)→ pod(假设 · 预算 · 止损)→ 中心风险台 → 真钱 + 逐层归因。
这张记录把每一层当天说了什么、钱实际在哪里、为什么,写成一天一份:

- `d` = 数据日(收盘,= 状态向量日);记录管的是 d + 1 那天的计划(⓪ 判断、真钱目标都按 d + 1 读)。
- `decision_day`(一天一行):⓪ 案卷(读因:流动性 / 拥挤 / 风格 / 跨资产 / 盯盘清单 / 红旗)、Jazz 生效的 ⓪ 判断、
  状态概率(`state_prob_daily`,S-962;**校准未过 ⇒ 只作描述**)、真钱今天的目标(`portfolio_targets_daily`)与单票数。
- 第 3 步(12-03「继续」,S-963):每本书带 pod 规格(`accounting/pods.py`:角色 —— 来源 / 执行细节 / 对照、读的是因还是
  反射、假设、止损与复查线及其依据、尺)和当天检查(回撤、水下、到不到线、退场条件);风险台 l3-v4(S-964)用同一组函数
  按它回收资本(stopped ⇒ 0、review ⇒ 减半)—— **这里只记录,配置由风险台写****。
- `decision_pods_daily`(一天 × 名册里每本 paper 书 / 每条真钱腿一行):层、名册状态、周期口径、风险台权重与理由、状态概率、
  真钱权重与「是谁定的」、预算 / 回撤止损(第 3 步填)、一句人话。

**只记录,不下单、不改任何规则。** 真钱今天仍由规则定(X1V、RBv2、R-v2)—— 记录把这一点逐行写明,第 5 步切换要 Jazz 签。
一天只写一次(前向锁:写过的日子不改);输入读不到的那一格写明读不到,不填 0。
判活:`select d, computed_at from decision_day order by d desc limit 3` —— 最新 d = 最新状态向量日;`loop_attempt` 里 `_decision_record_loop`。
"""
from __future__ import annotations

import datetime as dt
import json
from typing import Any, Optional

DAY_TABLE = "decision_day"
POD_TABLE = "decision_pods_daily"
WRITES_TABLES = (DAY_TABLE, POD_TABLE)
WRITES_COLUMNS = {
    "decision_day": ("d", "case_file", "zero_call", "state", "real_money", "notes", "code_ref", "computed_at"),
    "decision_pods_daily": ("d", "pod", "kind", "layer", "status", "cycle", "desk_weight", "desk_reason", "state", "real_weight",
                "rule", "budget", "max_dd_stop", "why", "code_ref", "computed_at",
                "role", "ruler", "stop_state", "pod_dd", "pod_uw_days", "review_days", "pod_spec"),
}
CODE_REF = "decision_record v2 (第 3 步 pod 规格 · S-963)"
LOOP_NAME = "_decision_record_loop"
#: 名册书 / 真钱腿 → state_prob 的标的
BOOK_STATE = {"core_cap": "crypto_core", "multiplier_c1": "multiplier_c1", "tom_overlay_10": "tom_overlay_10", "cis_tilt": "cis_tilt"}
#: 真钱腿 → (state_prob 标的, 是谁定的)。文字对着 RULEBOOK / SPINE 7b 写,改规则时这里跟着改。
REAL_SLEEVES = {
    "crypto_x1v": ("crypto_core", "X1V 规则(东京执行器);RULEBOOK ③:X1V 11-13 起已退为纸面对照,③ 默认 = CIS select,真钱切换待 Jazz 签(S-949)"),
    "equity": ("global_equities", "RBv2 配比;Jazz 11-23 起暂停机械再平衡、持有不动(S-905,到 12-31)"),
    "gold": ("gold", "RBv2 配比;Jazz 11-23 起暂停机械再平衡、持有不动(S-905,到 12-31)"),
    "cash": (None, "RBv2 配比的余额"),
    "rv2": (None, "R-v2 单票规则(名义 ≤ 净值 80%,S-831)"),
}
#: 进记录的 pod = 名册里 status = paper 的书;其余(退为记录 / 冻结 / 休眠)只在 notes 里列一行
POD_STATUS = ("paper",)
#: 状态概率当天还没写出来时等到 d + 1 的这个钟点(UTC);过了就照写、在 notes 里写明读不到(一天只写一次,不能为等它丢一天)
WAIT_STATE_UNTIL_H = 12
_CALL_KEYS = ("id", "at", "state", "conviction", "battlefield", "close_coins", "note", "effective_d", "expires_at", "source", "why")


# ── 纯函数 ──────────────────────────────────────────────────────────────────

def desk_reasons(why_lines: list[str]) -> tuple[dict[str, str], list[str]]:
    """allocation_daily 那一天的 why 列表 → ({book: 理由}, 其余行)。行首是「book: 权重 —— 理由」或「① book: …」。"""
    out: dict[str, str] = {}
    rest: list[str] = []
    for line in why_lines or []:
        s = str(line)
        head, sep, tail = s.partition(":")
        head = head.replace("①", "").strip()
        if sep and head and " " not in head:
            out[head] = tail.split("——", 1)[1].strip() if "——" in tail else tail.strip()
        else:
            rest.append(s)
    return out, rest


def state_view(rows: list[dict], target: Optional[str]) -> Optional[dict]:
    """state_prob_daily 的行 → 这个标的 20 / 60 天的摘要;没有 ⇒ None。"""
    if not target:
        return None
    out: dict[str, Any] = {}
    for r in rows:
        if r.get("target") == target and r.get("n"):
            out[str(r["h"])] = {k: r.get(k) for k in ("p_pos", "p_unc", "mean", "p10", "p90", "segs", "ex_mean", "ex_p_pos")
                                if r.get(k) is not None}
    if not out:
        return None
    out["calibration"] = next((r.get("calibration") for r in rows if r.get("target") == target), None)
    return out


def _pct(x: Optional[float]) -> str:
    return "—" if x is None else f"{x * 100:.0f}%"


def state_sentence(sv: Optional[dict]) -> str:
    if not sv or "20" not in sv:
        return "状态:读不到相似态。"
    s = sv["20"]
    ex = f",跑赢 ① 的概率 {_pct(s.get('ex_p_pos'))}" if s.get("ex_p_pos") is not None else ""
    tag = "校准已过" if sv.get("calibration") == "passed" else "校准未过,只作描述"
    return f"状态(相似历史之后 20 天):上涨概率 {_pct(s.get('p_pos'))}(无条件 {_pct(s.get('p_unc'))}){ex};{tag}。"


def pod_sentence(chk: Optional[dict], spec: Optional[dict]) -> str:
    if not spec:
        return "pod 规格:没有登记(accounting/pods.PODS)。"
    if spec.get("role") in ("core", "control"):
        return ""
    if spec.get("role") == "zero":
        if not chk or chk.get("stop_state") == "unreadable":
            return "⓪ 的尺:今天读不到(⓪ 腿或 ① 少于 2 个共同日)。"
        cut = chk["dd_cut"] * 100
        return (f"⓪ 的尺(自 {chk['since']},{chk['days']} 天):对 ① 超额 {chk['excess'] * 100:+.1f}%;最大回撤 {chk['max_dd'] * 100:.1f}% "
                f"对 ① {chk['core_max_dd'] * 100:.1f}%(" + (f"浅 {cut:.1f} 个点" if cut > 0.05 else
                                                           (f"深 {-cut:.1f} 个点" if cut < -0.05 else "相同"))
                + f");水下 {chk['uw_days']} 天对 ① {chk['core_uw_days']} 天。")
    stop = spec.get("stop_excess_dd")
    ex = "超额" if spec.get("ruler") == "excess" else "自身"
    head = f"止损 = {ex}回撤 {stop * 100:.1f}%" if stop is not None else "没有止损"
    if not chk or chk.get("stop_state") == "unreadable":
        return f"{head};今天读不到前向超额曲线。"
    tag = {"ok": "在范围内", "review": "到复查线", "stopped": "触发止损"}.get(chk.get("stop_state"), chk.get("stop_state"))
    return (f"{head};前向{ex}回撤 {chk['dd'] * 100:.1f}%、水下 {chk['uw_days']} 天 —— {tag}"
            + (f"({chk['why']})" if chk.get("stop_state") != "ok" else "") + "。")


def book_row(d: str, b: Any, desk_w: float, reason: Optional[str], sv: Optional[dict],
             pod: Optional[dict] = None) -> dict:
    """pod = {"spec": pods.spec_view, "check": pods.check, "evidence": allocator.evidence, "budget": 上限, "sentence": 角色句}。"""
    pod = pod or {}
    spec, chk = pod.get("spec"), pod.get("check") or {}
    desk = f"风险台 {desk_w * 100:.0f}%" + (f":{reason}" if reason else "(当天没有理由行)")
    why = (f"{b.layer} · {b.name} —— {pod.get('sentence') or ''}{desk}。{state_sentence(sv)}"
           f"{pod_sentence(chk, spec)}")
    ev = pod.get("evidence") or {}
    return {"d": d, "pod": b.id, "kind": "book", "layer": b.layer, "status": b.status, "cycle": b.cycle or None,
            "desk_weight": desk_w, "desk_reason": reason, "state": sv, "real_weight": None, "rule": None,
            "budget": pod.get("budget"), "max_dd_stop": (spec or {}).get("stop_excess_dd"), "why": why, "code_ref": CODE_REF,
            "role": (spec or {}).get("role"), "ruler": (spec or {}).get("ruler"), "stop_state": chk.get("stop_state"),
            "pod_dd": chk.get("dd"), "pod_uw_days": chk.get("uw_days"), "review_days": (spec or {}).get("review_uw_days"),
            "pod_spec": ({**spec, "check": chk, "evidence": {k: ev.get(k) for k in ("n_days", "mu", "sigma", "mu_lo_cs", "mu_hi_cs", "mu_post")}}
                         if spec else None)}


def sleeve_row(d: str, t: dict, sv: Optional[dict]) -> dict:
    sleeve = t["sleeve"]
    target, rule = REAL_SLEEVES.get(sleeve, (None, "未登记的规则"))
    from src.data.execution.desk_follow import enabled as _desk_on
    follows = sleeve == "crypto_x1v" and _desk_on()               # 12-07 第 5 步开关(REAL_FOLLOWS_DESK=on = Jazz 签过)
    if follows:
        rule = "中心风险台(第 5 步,Jazz 12-07 签):① 敞口 × BTC / ETH 市值份额;没有生效的 ⓪ 判断时清单当默认;X1V 退为记录"
    w = t.get("target_w")
    wtxt = "读不到" if w is None else (f"名义上限 {w * 100:.0f}%" if t.get("kind") == "gross_cap" else f"目标 {w * 100:.1f}%")
    note = f"当天目标表:{t['why']}。" if t.get("why") else ""
    tail = "加密腿在场多少由风险台定(第 5 步已开)。" if follows else "这还不是风险台的结果(第 5 步切换要 Jazz 签)。"
    why = (f"真钱 · {sleeve} —— {wtxt}。谁定的:{rule}。{note}{tail}" + (state_sentence(sv) if target else ""))
    return {"d": d, "pod": f"real:{sleeve}", "kind": "real_sleeve", "layer": "真钱", "status": "live", "cycle": None,
            "desk_weight": None, "desk_reason": None, "state": sv, "real_weight": w, "rule": rule,
            "budget": None, "max_dd_stop": None, "why": why, "code_ref": CODE_REF,
            "role": None, "ruler": None, "stop_state": None, "pod_dd": None, "pod_uw_days": None, "review_days": None,
            "pod_spec": None}


def assemble(d: str, case: dict, call: dict, state_rows: list[dict], alloc: Optional[dict], books: list[Any],
             targets: list[dict], tickets: dict, pods: Optional[dict] = None) -> tuple[dict, list[dict]]:
    """纯函数:一天的输入 → (decision_day 行, decision_pods_daily 行)。pods = {book: pod 视图}(`pod_views`)。"""
    pods = pods or {}
    weights = {alloc["book"]: float(alloc.get("weight") or 0)} if alloc else {}
    reasons, desk_rest = desk_reasons((alloc or {}).get("why") or [])
    rows = [book_row(d, b, weights.get(b.id, 0.0), reasons.get(b.id), state_view(state_rows, BOOK_STATE.get(b.id)), pods.get(b.id))
            for b in books if b.status in POD_STATUS]
    real = {}
    for t in targets:
        if not t.get("sleeve"):
            continue
        real[t["sleeve"]] = {k: t.get(k) for k in ("target_w", "kind", "instrument", "executable", "why")}
        rows.append(sleeve_row(d, t, state_view(state_rows, REAL_SLEEVES.get(t["sleeve"], (None, ""))[0])))
    state = {t: state_view(state_rows, t) for t in ("crypto_core", "majors", "alts", "global_equities", "gold")}
    notes = []
    off = [f"{b.id}({b.status})" for b in books if b.status not in POD_STATUS]
    if off:
        notes.append("名册里不进配置的书:" + "、".join(off))
    notes += [f"风险台:{x}" for x in desk_rest]
    if not alloc:
        notes.append("风险台读不到(allocation_daily 当天及之前没有行)")
    if not targets:
        notes.append("真钱目标读不到(portfolio_targets_daily 当天没有行)")
    if not state_rows:
        notes.append("状态概率读不到(state_prob_daily 当天没有行)")
    if case.get("missing"):
        notes.append(f"⓪ 案卷读不到的维度:{', '.join(case['missing'])}")
    if not pods:
        notes.append("pod 检查读不到(账本 NAV 没读到;止损 / 复查这一天没有算)")
    hit = [f"{r['pod']}({r['stop_state']})" for r in rows if r.get("stop_state") in ("stopped", "review")]
    if hit:
        notes.append("pod 到线:" + "、".join(hit) + " —— 风险台(l3-v4)按同一组函数回收资本:stopped ⇒ 0、review ⇒ 减半")
    day = {"d": d, "case_file": case, "zero_call": {k: call.get(k) for k in _CALL_KEYS if k in call}, "state": state,
           "real_money": {"targets": real, "tickets": tickets}, "notes": notes, "code_ref": CODE_REF}
    return day, rows


#: S-967:基准 → ① → 风险台 → 可执行核心 → 真钱。真钱的第一天(开账)= 归因窗口的起点
BENCH_LAYERS = (("benchmark", "等权基准(24 名,按时点)"), ("core", "① 市值加权"), ("desk", "风险台(纸面)"),
                ("exec", "可执行核心(BTC + ETH)"), ("real", "真钱(12-01 起只算系统子账)"))
#: 真钱记录的起点 = 系统子账的基准日(12-07 Jazz:「不算数。之前那个是试错盘」—— 10-30 → 11-30 是试错盘,
#: 不进归因桥的「真钱开账以来」窗口)。过去写下的 decision_day 冻结不改;从下一份记录起按新起点算。
REAL_START = "2026-11-30"
SUSPECT_DAY_RET = 0.5


def _level_on(s: Any, day: str) -> Optional[float]:
    import pandas as pd
    if s is None or not len(s):
        return None
    x = s[s.index <= pd.Timestamp(day)].dropna()
    if not len(x) or (pd.Timestamp(day) - x.index[-1]).days > 3:
        return None
    return float(x.iloc[-1])


def benchmark_block(levels: dict, d: str, since: str = REAL_START) -> dict[str, Any]:
    """纯函数。各层的水平序列(pd.Series)→ 三个窗口(真钱开账以来 / 30 天 / 1 天)的总收益与逐层的差。
    真钱窗口里有一天 |日收益| > 50% ⇒ 那个窗口的真钱不比(疑似出入金没扣全),写明原因。读不到的层写 None。"""
    import datetime as _dt

    import pandas as pd
    day = _dt.date.fromisoformat(d)
    wins = {"since_real_start": since, "30d": (day - _dt.timedelta(days=30)).isoformat(),
            "1d": (day - _dt.timedelta(days=1)).isoformat()}
    out: dict[str, Any] = {"d": d, "layers": dict(BENCH_LAYERS), "windows": {}, "notes": []}
    for name, start in wins.items():
        tot: dict[str, Optional[float]] = {}
        for key, _ in BENCH_LAYERS:
            s = levels.get(key)
            a, b = _level_on(s, start), _level_on(s, d)
            tot[key] = None if a is None or b is None or a == 0 else round(b / a - 1, 5)
            if key == "real" and s is not None and tot[key] is not None:
                seg = s[(s.index > pd.Timestamp(start)) & (s.index <= pd.Timestamp(d))].pct_change().dropna()
                if len(seg) and float(seg.abs().max()) > SUSPECT_DAY_RET:
                    tot[key] = None
                    msg = f"真钱:{seg.abs().idxmax().date()} 日收益 {float(seg.loc[seg.abs().idxmax()]):+.0%} —— 疑似出入金没扣全,含这天的窗口不比"
                    if msg not in out["notes"]:
                        out["notes"].append(msg)

        def diff(x: str, y: str) -> Optional[float]:
            return None if tot.get(x) is None or tot.get(y) is None else round(tot[x] - tot[y], 5)
        out["windows"][name] = {"from": start, "total": tot,
                                "attribution": {"加权方式(① − 基准)": diff("core", "benchmark"),
                                                "风险台(风险台 − ①)": diff("desk", "core"),
                                                "流动性 / infra(可执行 − ①)": diff("exec", "core"),
                                                "执行与规则(真钱 − 可执行)": diff("real", "exec")}}
    out["notes"].append("真钱是整个多资产账户(加密腿 + 股票 / 黄金腿 + 现金 + 单票),不是只有加密 —— 对等权基准的差里包含配比")
    return out


def pod_views(navs: dict, books: list[Any], d: str) -> dict[str, dict]:
    """名册 NAV(`registry.load_navs`)→ 每本 paper 书的 pod 视图:规格、前向超额检查、配置层同口径的证据、预算。
    前向窗口与配置层同一个(`allocator.forward_window`,INCEPTION 起);基准 = ①(`allocator.CORE`)。"""
    import pandas as pd
    from src.data.accounting import pods as P
    from src.data.allocation import allocator as A
    ts = pd.Timestamp(d)
    core = A.forward_window(navs.get(A.CORE), ts)
    out: dict[str, dict] = {}
    for b in books:
        if b.status not in POD_STATUS:
            continue
        spec = P.PODS.get(b.id)
        if spec is None:
            out[b.id] = {}
            continue
        nav = A.forward_window(navs.get(b.id), ts)
        ev = A.evidence(nav, core) if nav is not None and core is not None else {"n_days": 0}
        if spec.role == "zero":                        # S-968:⓪ 的尺(对 ①),不配资
            out[b.id] = {"spec": P.spec_view(spec), "check": P.zero_view(nav, core), "evidence": ev, "budget": 0.0,
                         "sentence": P.role_sentence(spec)}
            continue
        curve = None
        if nav is not None and spec.role not in ("core", "control"):
            curve = P.own_curve(nav) if spec.ruler == "own" else (P.excess_curve(nav, core) if core is not None else None)
        budget = 0.0 if spec.role == "control" else (1.0 if spec.role == "core" else A.book_cap(b.id))
        # 退场条件用同一把尺:excess ⇒ 对 ① 的超额;own ⇒ 自己的收益对 0(套息 / 单票对 ① 的「超额」主要是 ① 的涨跌)
        ev_kill = ev if spec.ruler == "excess" else (
            A.evidence(nav, pd.Series(1.0, index=nav.index)) if nav is not None and len(nav.dropna()) else {"n_days": 0})
        out[b.id] = {"spec": P.spec_view(spec), "check": P.check(spec, curve, ev_kill), "evidence": ev, "budget": budget,
                     "sentence": P.role_sentence(spec)}
    return out


def step5_twin(fw_rows: list[dict], system_rows: list[dict], start: str) -> dict:
    """纯函数。forward_book_nav(cis_default 的 RB_DESK / RB_CORE / RB_CORE_CHK)+ 真钱系统子账 → 自 start 起各自的收益,
    比在**同一个最后日期**(取几条里最晚的共同日;风险台晚两天)。少于两点 ⇒ 那一条 None。"""
    from src.data.universe.cis_default import ARM_CORE, ARM_CORE_CHK, ARM_DESK
    series: dict[str, dict[str, float]] = {}
    for r in fw_rows:
        series.setdefault(r["arm"], {})[str(r["d"])[:10]] = float(r["nav"])
    series["system"] = {str(r["d"])[:10]: float(r["nav"]) for r in system_rows}
    names = {ARM_DESK: "跟风险台", ARM_CORE: "持有 ①", ARM_CORE_CHK: "① + 清单", "system": "真钱系统"}
    have = [k for k in names if len(series.get(k) or {}) >= 2]
    if not have:
        return {"start": start, "end": None, "ret": {}, "line": None}
    end = min(max(series[k]) for k in have)
    ret: dict[str, Optional[float]] = {}
    for k in names:
        s = {x: v for x, v in (series.get(k) or {}).items() if start <= x <= end}
        ret[k] = (s[max(s)] / s[min(s)] - 1.0) if len(s) >= 2 else None
    parts = [f"{names[k]} {ret[k] * 100:+.1f}%" for k in names if ret[k] is not None]
    return {"start": start, "end": end, "ret": ret,
            "line": f"第 5 步纸面孪生(同一个 RB 账户,自 {start} 到 {end}):" + " · ".join(parts)
                    + "。「跟风险台」= 加密腿换成风险台纸面 NAV;真钱仍由规则定,切换要 Jazz 签"}


# ── 读库 / 写库 ─────────────────────────────────────────────────────────────

async def benchmark_levels(start: str = "2026-09-01") -> dict:
    """S-967 归因链的五条水平序列。读不到的层 = None。"""
    import pandas as pd

    from src.data.accounting.registry import benchmark_nav, core_nav, exec_core_nav
    from src.data.style.header import _read_all
    from src.data.accounting.system_account import system_nav_rows
    desk = await _read_all("allocation_nav_daily", {"select": "d,nav", "d": f"gte.{start}", "order": "d.asc"})
    # 12-04:主账户里有 Jazz 的手动交易 ⇒ 真钱这一层 = 系统业绩(分账前账户 nav + 之后系统子账,不含手动)
    live = await system_nav_rows(start)

    def ser(rows: list) -> Optional[pd.Series]:
        x = pd.Series({pd.Timestamp(r["d"]): float(r["nav"]) for r in rows or [] if r.get("nav") is not None}).sort_index()
        return x if len(x) else None
    return {"benchmark": await benchmark_nav(start), "core": await core_nav(start), "exec": await exec_core_nav(start),
            "desk": ser(desk), "real": ser(live)}



async def run_once(d: Optional[str] = None) -> dict[str, Any]:
    from src.api.store import supabase_upsert_table
    from src.data.accounting.registry import BOOKS
    from src.data.execution.regime_call import call_view, governing_call, read_calls
    from src.data.state import layer0_case
    from src.data.style.header import _read_all
    if d is None:
        last = await _read_all("feature_matrix_daily", {"select": "d", "order": "d.desc", "limit": "1"})
        if not last:
            return {"ok": False, "why": "feature_matrix_daily 读不到"}
        d = str(last[0]["d"])[:10]
    done = await _read_all(DAY_TABLE, {"select": "d", "d": f"eq.{d}", "limit": "1"})
    if done:
        return {"ok": True, "status": "already_done", "why": f"{d} 已写过", "d": d}
    state_rows = await _read_all("state_prob_daily", {"select": "*", "d": f"eq.{d}"})
    give_up = dt.datetime.combine(dt.date.fromisoformat(d) + dt.timedelta(days=1), dt.time(WAIT_STATE_UNTIL_H), tzinfo=dt.timezone.utc)
    if not state_rows and dt.datetime.now(dt.timezone.utc) < give_up:
        return {"ok": True, "status": "skipped", "why": f"等 {d} 的状态概率(到 {give_up:%m-%d %H:%M} UTC 还没有就照写、写明读不到)", "d": d}
    case = await layer0_case.run(dt.date.fromisoformat(d) + dt.timedelta(days=1))
    calls = await read_calls()
    call = call_view(governing_call(calls, dt.date.fromisoformat(d) + dt.timedelta(days=1)))
    alloc_rows = await _read_all("allocation_daily", {"select": "d,book,weight,why", "d": f"lte.{d}", "book": "eq.core_cap",
                                                      "order": "d.desc", "limit": "1"})
    tgt_day = await _read_all("portfolio_targets_daily", {"select": "d", "d": f"lte.{(dt.date.fromisoformat(d) + dt.timedelta(days=1)).isoformat()}",
                                                          "book": "eq.t25_live", "order": "d.desc", "limit": "1"})
    targets = []
    if tgt_day:
        targets = await _read_all("portfolio_targets_daily", {"select": "d,sleeve,kind,target_w,instrument,executable,why",
                                                              "book": "eq.t25_live", "d": f"eq.{tgt_day[0]['d']}"})
    tickets = {}
    for name, table in (("r_v2_paper", "r_tickets_paper"), ("r_v4_paper", "r_tickets_paper_v4")):
        try:
            rows = await _read_all(table, {"select": "status", "status": "in.(pending,open)"})
            tickets[name] = {"open_or_pending": len(rows)}
        except Exception as e:                                   # noqa: BLE001 — 读不到就写读不到
            tickets[name] = {"why": f"{type(e).__name__}"}
    pviews: dict = {}
    try:
        from src.data.accounting.registry import load_navs
        navs, _ = await load_navs()
        pviews = pod_views(navs, list(BOOKS), d)
    except Exception as e:                                       # noqa: BLE001 — 读不到就写读不到,记录照写
        print(f"[DECISION] pod views unreadable: {type(e).__name__}: {str(e)[:160]}")
    day, pods = assemble(d, case, call, state_rows, alloc_rows[0] if alloc_rows else None, list(BOOKS), targets, tickets, pviews)
    try:
        day["real_money"]["benchmark"] = benchmark_block(await benchmark_levels(), d)
    except Exception as e:                                       # noqa: BLE001 — 读不到就写读不到
        day["notes"].append(f"基准归因读不到:{type(e).__name__}: {str(e)[:120]}")
    try:                                                         # 12-06:第 5 步的纸面孪生 —— 同一个 RB 账户换不同的加密腿
        from src.data.accounting.system_account import system_nav_rows
        from src.data.universe.cis_default import ARM_CORE, ARM_CORE_CHK, ARM_DESK, BOOK, START
        fw = await _read_all("forward_book_nav", {"select": "arm,d,nav", "book": f"eq.{BOOK}",
                                                  "arm": f"in.({ARM_DESK},{ARM_CORE},{ARM_CORE_CHK})", "d": f"lte.{d}", "order": "d.asc"})
        sysn = await system_nav_rows(START)
        twin = step5_twin(fw, [r for r in sysn if r["d"] <= d], START)
        day["real_money"]["step5_twin"] = twin
        if twin.get("line"):
            day["notes"].append(twin["line"])
    except Exception as e:                                       # noqa: BLE001
        day["notes"].append(f"第 5 步纸面孪生读不到:{type(e).__name__}: {str(e)[:120]}")
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    pod_cols = WRITES_COLUMNS[POD_TABLE]
    w1 = await supabase_upsert_table(POD_TABLE, [{c: (now if c == "computed_at" else p.get(c)) for c in pod_cols} for p in pods],
                                     on_conflict="d,pod")
    if not w1.ok:
        return {"ok": False, "why": f"写 {POD_TABLE} 失败:{(w1.why or '')[:200]}", "d": d}
    day = json.loads(json.dumps(day, default=str, allow_nan=False))      # 案卷里万一有日期 / numpy 数 ⇒ 写成字符串,不让一天的记录丢掉
    w2 = await supabase_upsert_table(DAY_TABLE, [{**day, "computed_at": now}], on_conflict="d")
    if not w2.ok:
        return {"ok": False, "why": f"写 {DAY_TABLE} 失败:{(w2.why or '')[:200]}", "d": d}
    return {"ok": True, "d": d, "pods": len(pods), "zero_call": call.get("state"), "notes": day["notes"]}
