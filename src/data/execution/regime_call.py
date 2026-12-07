"""Jazz ⓪ 开关 —— 人的「何时在场 / 在哪」判断,被记录、被执行、被记分(docs/HIGH_DIM_ONTOLOGY.md §5b-bis;Jazz 10-21)。

## 为什么

S-658 / S-659(10-21):R-v2 的钱在「山寨走趋势的月份拿着走趋势的币」;进场形态与系统自身战绩都分不开好坏月份。
⓪ 层(何时在场 + 在哪)决定输赢,而系统化的 ⓪ 还没建成(T-167 在测)。Jazz 能给出这个判断(HYPE / UNI 第二段)。
**高维选战场,低维集中火力:** 人给判断,执行器按规则执行(止损、上限、杠杆阶梯不变),每一次判断都被记分,
与系统化的 ⓪ 并排 —— 中心风险台据此决定哪一边拿更多资本。

## 一条判断(`regime_calls`,只追加;每条是完整状态,不是增量)

- `state`:**on** = 照常,战场名单上的币各开一张 J 票,信心档位放大每票风险;**off** = 不开任何新票
  (R-v2 与 J 票),在持的照规则走完;**flat** = 不开新票,且所有在持的票下一轮出场。
- `conviction` 1 / 2 / 3 ⇒ 每票风险 × 1 / 1.5 / 2(主机再守 2 倍上限)。只在 on 时生效。
- `battlefield`:HL 永续币名(PEPE 自动认成 kPEPE),最多 5 个;只在 on 时允许。
- `close_coins`:这些币的 J 票下一轮出场(人的提前离场,记分单列)。
- **short**(12-05,T-370 v1,Jazz「好」):这条判断 = 空头;R-v2 与多头 J 票照 flat 处理(不开、在持的下一轮出);
  `battlefield` = 要空的币(v1 只收 BTC / ETH —— S-929 只量过这两个),`conviction` 1 / 2 / 3 ⇒ 空单合计名义
  10 / 20 / 30%(`house_rules.T370["tiers"]`),均分到各币。空票(`JS:` 开头,`side = short`)只在状态对时开:
  D 日收盘 < 此前 20 根日线的最低价(不含 D)、面板线下(`dist_200` < 0)且稳定币抽(`stable_supply_30d` < 0)、
  该币 7 日资金费 > 0 —— `house_rules.t370_trigger`(与形态记分 setup_watch 同一个函数)。D + 1 开盘进;认错线 = 那个 20 日低 × 1.01、且离进场 ≤ 8%;
  一次进满、28 天到期、不提前止盈、不移保本;⓪ 不再是 short(或这个币不在名单里)⇒ 次日开盘平(`call_ended`)。
- `effective_d` = 提交时的 UTC 日期:管 asof ≥ effective_d 的计划(主机 effective_d + 1 日 00:45 后执行)。
  **主机一天只执行一次** —— 下午说 flat,第二天 00:45 才平;要立刻停,用一键停(halt)。
- 默认 14 天到期,最长 60 天。到期 / 没有判断 ⇒ 系统默认(on、1 档、无战场)。

## J 票(`j_tickets`)= 人选战场、系统管票

信号日 D = 判断生效后的那个 asof;进场 = D + 1 日开盘;止损 = 进场 − 2.5 × ATR14[D](HL 日线);
收盘破 SMA20 ⇒ 次日开盘出;120 根到期;10 天没有日线 ⇒ 按最后收盘出。与 R-v2 内核(r_tickets_scan)逐步同序,
R 同口径(含 0.4% 来回成本)。**唯一的不同:** SMA20 离场要等这张票第一次收盘站上 SMA20 之后才生效(`sma_armed`)——
R-v2 只在突破时进场(必在 SMA20 之上),人却可能在回调里进(如 10-20 的 HYPE 收 80.3、SMA20 84.6);
不这样,人在回调里选的票第二天就会被 SMA20 打出去。之前只有 2.5 ATR 止损。日线 = HL `candleSnapshot`(场馆自己的 K 线;只用已收盘的)。
**S-657:** HL 独有币不在 binance_hist 面板里,所以 J 票不能读面板。

判活:`select last_d from j_tickets_state` ≥ 前天;`loop_attempt` 里 `_j_tickets_scan` 每小时一条。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from typing import Any, Iterable, Optional

log = logging.getLogger(__name__)

STATES = ("on", "off", "flat", "short")
#: T-370 v1 空单(S-929 只量过 BTC / ETH;小币空单的规格另议,T-370 卡上 11-13 的几条)
SHORT_COINS = ("BTC", "ETH")
JS_PREFIX = "JS:"
LONG_OUT_STATES = ("flat", "short")         # 这些状态下多头票(R-v2 / J)不开、在持的下一轮出
RISK_MULT = {1: 1.0, 2: 1.5, 3: 2.0}
MAX_RISK_MULT = 2.0
DEFAULT_DAYS, MAX_DAYS = 14, 60
MAX_BATTLEFIELD = 5
STOP_ATR, COST, TIME_BARS, NO_DATA_DAYS = 2.5, 0.004, 120, 10
MIN_BARS = 20
J_PREFIX = "J:"
_CLOSED_LOOKBACK_DAYS = 5
HL_INFO = "https://api.hyperliquid.xyz/info"
WRITES_TABLES = ("regime_calls", "j_tickets", "j_tickets_state")


def _d(x: Any) -> Optional[dt.date]:
    if x is None or x == "":
        return None
    return x if isinstance(x, dt.date) and not isinstance(x, dt.datetime) else dt.date.fromisoformat(str(x)[:10])


def _ts(x: Any) -> dt.datetime:
    v = x if isinstance(x, dt.datetime) else dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    return v if v.tzinfo else v.replace(tzinfo=dt.timezone.utc)


def hl_name(coin: str, names: Iterable[str]) -> Optional[str]:
    """Jazz 写的名字 → HL 永续名(大小写不敏感;PEPE ↔ kPEPE)。"""
    by_upper = {n.upper(): n for n in names}
    c = str(coin or "").strip().upper()
    if c in by_upper:
        return by_upper[c]
    if "K" + c in by_upper:
        return by_upper["K" + c]
    return None


# ── 一条判断 ────────────────────────────────────────────────────────────────────────────────────────────
def validate_call(body: Any, hl_names: Optional[Iterable[str]], now: dt.datetime) -> tuple[Optional[dict], list[str]]:
    """纯函数。POST 的 body → 一行 regime_calls(或拒绝理由)。HL 挂牌读不到 ⇒ 拒绝(不收认不出的币名)。"""
    why: list[str] = []
    if not isinstance(body, dict):
        return None, ["body 必须是 JSON 对象"]
    extra = set(body) - {"state", "conviction", "battlefield", "close", "note", "days", "signed", "sig"}
    if extra:
        why.append(f"未知字段 {sorted(extra)}")
    signed_p, signed_at = _signed_payload(body, now, why)
    state = str(body.get("state") or "").strip().lower()
    if state not in STATES:
        why.append(f"state 必须是 {list(STATES)}")
    try:
        conviction = int(body.get("conviction", 1))
    except (TypeError, ValueError):
        conviction = 0
    if conviction not in RISK_MULT:
        why.append("conviction 必须是 1 / 2 / 3")
    try:
        days = int(body.get("days", DEFAULT_DAYS))
    except (TypeError, ValueError):
        days = 0
    if not (1 <= days <= MAX_DAYS):
        why.append(f"days 必须在 1–{MAX_DAYS}")
    note = str(body.get("note") or "")
    if len(note) > 500:
        why.append("note 最多 500 字")
    raw_bf = body.get("battlefield") or []
    raw_close = body.get("close") or []
    if not isinstance(raw_bf, list) or not isinstance(raw_close, list):
        return None, why + ["battlefield / close 必须是列表"]
    if raw_bf and state not in ("on", "short"):
        why.append("战场名单只在 state = on / short 时有意义")
    if state == "short":
        if not raw_bf:
            why.append("short 要给 battlefield:空哪几个币")
        bad = [c for c in raw_bf if str(c).strip().upper() not in SHORT_COINS]
        if bad:
            why.append(f"空单 v1 只收 {list(SHORT_COINS)}(S-929 只量过这两个),{bad} 不收")
    if len(raw_bf) > MAX_BATTLEFIELD:
        why.append(f"战场最多 {MAX_BATTLEFIELD} 个币")
    names = list(hl_names) if hl_names is not None else None
    if names is None and (raw_bf or raw_close):
        why.append("HL 挂牌读不到 —— 认不出币名,这次不收")
    bf, close = [], []
    for lst, out in ((raw_bf, bf), (raw_close, close)):
        for c in lst:
            n = hl_name(c, names or [])
            if n is None and names is not None:
                why.append(f"{c!r} 不是 HL 上的永续")
            elif n and n not in out:
                out.append(n)
    both = sorted(set(bf) & set(close))
    if both:
        why.append(f"{both} 同时在战场和离场名单里")
    if why:
        return None, why
    # 签了名的判断:时间用签名里的(主机按签名里的时间算有效期,两边必须是同一个时刻)
    now = (signed_at or now).astimezone(dt.timezone.utc)
    return {"at": now.isoformat(), "state": state, "conviction": conviction if state in ("on", "short") else 1,
            "battlefield": bf, "close_coins": close, "note": note, "effective_d": now.date().isoformat(),
            "expires_at": (now + dt.timedelta(days=days)).isoformat(), "source": "jazz",
            "signed": body.get("signed") if signed_p else None, "sig": body.get("sig") if signed_p else None}, []


SIGNED_FIELDS = ("state", "conviction", "battlefield", "close", "days", "note", "signed_at", "nonce")
MAX_SIGN_SKEW_S = 300


def _signed_payload(body: dict, now: dt.datetime, why: list[str]) -> tuple[Optional[dict], Optional[dt.datetime]]:
    """Jazz 在 Mac 上签的判断(scripts/regime_call.py):Railway 没有密钥,验不了签名 —— 只核两件事:
    签名内容与 body 说的是同一条判断、签名时间离现在 ≤ 5 分钟。签名原样存库、原样交给主机,由主机验(src/exec_host/verify.py)。
    没签名的判断照收(记分照记),但主机不会为它开 J 票,也不会放大 R-v2 票的风险。"""
    s, sig = body.get("signed"), body.get("sig")
    if not s and not sig:
        return None, None
    if not (isinstance(s, str) and isinstance(sig, str) and len(sig) == 64):
        why.append("signed / sig 要成对给,sig 是 64 位十六进制")
        return None, None
    try:
        p = json.loads(s)
    except ValueError:
        why.append("signed 不是 JSON")
        return None, None
    if not isinstance(p, dict) or set(p) != set(SIGNED_FIELDS):
        why.append(f"signed 的字段必须正好是 {list(SIGNED_FIELDS)}")
        return None, None
    for k in ("state", "conviction", "battlefield", "close", "days", "note"):
        if p.get(k) != body.get(k):
            why.append(f"signed 里的 {k} 与 body 不一致")
    at = _ts(p.get("signed_at")) if p.get("signed_at") else None
    if at is None or abs((at - now).total_seconds()) > MAX_SIGN_SKEW_S:
        why.append(f"签名时间离现在超过 {MAX_SIGN_SKEW_S} 秒(或缺失)—— 重签一次再发")
        return None, None
    return p, at


def governing_call(calls: Iterable[dict], asof: Any) -> Optional[dict]:
    """纯函数。管 asof 这一天计划的那条判断:effective_d ≤ asof、到期时间晚于 asof + 1 日 00:00 UTC,取最新提交的。"""
    a = _d(asof)
    cutoff = dt.datetime.combine(a + dt.timedelta(days=1), dt.time(0), tzinfo=dt.timezone.utc)
    live = [c for c in calls if _d(c.get("effective_d")) and _d(c["effective_d"]) <= a and _ts(c["expires_at"]) > cutoff]
    return max(live, key=lambda c: _ts(c["at"])) if live else None


def call_view(call: Optional[dict]) -> dict:
    if not call:
        return {"state": "on", "conviction": 1, "battlefield": [], "source": "system_default",
                "why": "没有生效的 Jazz 判断(或已到期)⇒ 系统默认"}
    # signed / sig 原样带给主机:主机只认签名里的内容(src/exec_host/verify.py),不认这里的转述
    return {k: call.get(k) for k in ("id", "at", "state", "conviction", "battlefield", "close_coins", "note",
                                       "effective_d", "expires_at", "signed", "sig")} | {"source": "jazz"}


# ── 计划叠加(Railway 出计划时)───────────────────────────────────────────────────────────────────────────
def overlay(tplan: dict, call: Optional[dict], j_rows: Iterable[dict], j_last_d: Any = "") -> dict:
    """纯函数。R-v2 计划 + 生效的判断 + J 票账本 → 主机计划。主机对不在 hold 里的票一律出场,所以 J 票每天都要列进 hold。
    `j_last_d` = J 票扫描推进到的最后一天:**没推进到 asof ⇒ 不给 `short` 段**(主机一个 asof 只跑一次空票轮;
    段里少了今天的新票,主机就永远错过它 —— 不给段,主机 15 分钟后取到新计划再跑)。默认 "" = 不查(旧调用 / 测试)。"""
    out = dict(tplan)
    out["regime_call"] = call_view(call)
    # 12-07:空票段不等 R-v2 的面板(面板 ~09:45 UTC 才到,R-v2 的计划那之前都不 ready);空票只要 J 扫描推进到 asof
    a0 = _d(tplan.get("asof"))
    if a0 is not None and (j_last_d == "" or (_d(j_last_d) is not None and _d(j_last_d) >= a0)):
        out["short"] = short_section(a0, call, [r for r in j_rows if r.get("side") == "short"])
    elif a0 is not None:
        out["short_waiting"] = f"J 票扫描只推进到 {j_last_d},还没到 {a0} —— 这一轮不给空票段"
    if not tplan.get("ready"):
        return out
    state = (call or {}).get("state") or "on"
    mult = RISK_MULT.get(int((call or {}).get("conviction") or 1), 1.0) if state == "on" else 1.0
    a = _d(tplan["asof"])
    enter = [dict(e) for e in tplan.get("enter") or []]
    hold = [dict(h) for h in tplan.get("hold") or []]
    exit_ = [dict(x) for x in tplan.get("exit") or []]
    blocked: list[dict] = []
    if state in ("off", "flat", "short"):
        blocked = [{**e, "why": f"Jazz ⓪ = {state}"} for e in enter]
        enter = []
    else:
        for e in enter:
            e["risk_mult"] = mult
    if state in LONG_OUT_STATES:
        exit_ += [{"ticket_id": h["ticket_id"], "symbol": h.get("symbol"), "why": f"{state}: Jazz ⓪", "at": "today_open"}
                  for h in hold]
        hold = []
    # 12-05 T-370:空票单独一段(`short`,上面已给)—— 只认得多头的旧主机不读这个键,不会把空票当成多头开
    for r in sorted((r for r in j_rows if r.get("side") != "short"), key=lambda r: r["ticket_id"]):
        st, tid = r.get("status"), r["ticket_id"]
        if st == "pending" and _d(r.get("signal_d")) == a and state == "on":
            sf = STOP_ATR * float(r["atr14"]) / float(r["ref_close"]) if r.get("atr14") and r.get("ref_close") else None
            if sf and 0 < sf < 0.9:
                enter.append({"ticket_id": tid, "symbol": r["coin"], "signal_d": str(r["signal_d"])[:10],
                              "atr14": r["atr14"], "ref_close": r["ref_close"], "stop_frac": sf,
                              "risk_mult": min(float(r.get("risk_mult") or 1.0), MAX_RISK_MULT), "book": "jazz"})
        elif st == "open" and not r.get("exit_flag") and state not in LONG_OUT_STATES:
            hold.append({"ticket_id": tid, "symbol": r["coin"], "entry_d": str(r.get("entry_d"))[:10],
                         "paper_entry_px": r.get("entry_px"), "paper_stop_px": r.get("stop_px"),
                         "bars_held": r.get("bars_held"), "book": "jazz"})
        elif st == "open":
            exit_.append({"ticket_id": tid, "symbol": r["coin"], "at": "today_open", "book": "jazz",
                          "why": f"{state}: Jazz ⓪" if state in LONG_OUT_STATES and not r.get("exit_flag")
                          else r.get("exit_why") or "sma20"})
        elif st == "closed" and _d(r.get("exit_d")) and _d(r["exit_d"]) >= a - dt.timedelta(days=_CLOSED_LOOKBACK_DAYS):
            exit_.append({"ticket_id": tid, "symbol": r["coin"], "why": r.get("exit_reason"), "book": "jazz",
                          "at": str(r.get("exit_d"))[:10], "paper_exit_px": r.get("exit_px")})
    out.update(enter=enter, hold=hold, exit=exit_, blocked_by_call=blocked)
    return out


def short_tier(call: Optional[dict]) -> float:
    """⓪ short 的档位:conviction 1 / 2 / 3 ⇒ 空单合计名义占系统资本 10 / 20 / 30%(T-370 v1)。"""
    from src.data.evaluation.house_rules import T370
    try:
        return float(T370["tiers"][int((call or {}).get("conviction") or 1) - 1])
    except (IndexError, TypeError, ValueError):
        return float(T370["tiers"][0])


def short_section(asof: dt.date, call: Optional[dict], s_rows: Iterable[dict]) -> dict:
    """纯函数。空票账本 → 主机计划的 `short` 段:今天进的(信号日 = asof 的 pending)、在持的、今天要出的。
    主机按 `stop_ref`(被破那一档 × 1.01)与 `stop_cap`(进场 × 1.08)用自己的成交价定认错线。"""
    from src.data.evaluation.house_rules import T370
    state = (call or {}).get("state") or "on"
    enter, hold, exit_ = [], [], []
    for r in sorted(s_rows, key=lambda r: r["ticket_id"]):
        st, tid = r.get("status"), r["ticket_id"]
        if st == "pending" and _d(r.get("signal_d")) == asof and state == "short":
            enter.append({"ticket_id": tid, "symbol": r["coin"], "side": "short", "signal_d": str(r["signal_d"])[:10],
                          "ref_close": r.get("ref_close"), "lo20": r.get("lo20"),
                          "stop_ref": float(r["lo20"]) * T370["stop_above"] if r.get("lo20") else None,
                          "stop_cap": T370["stop_cap"], "notional_frac": r.get("notional_frac"), "book": "jazz_short"})
        elif st == "open" and not r.get("exit_flag"):
            hold.append({"ticket_id": tid, "symbol": r["coin"], "side": "short", "entry_d": str(r.get("entry_d"))[:10],
                         "paper_entry_px": r.get("entry_px"), "paper_stop_px": r.get("stop_px"), "book": "jazz_short"})
        elif st == "open":
            exit_.append({"ticket_id": tid, "symbol": r["coin"], "side": "short", "at": "today_open", "book": "jazz_short",
                          "why": r.get("exit_why") or "call_ended"})
        elif st == "closed" and _d(r.get("exit_d")) and _d(r["exit_d"]) >= asof - dt.timedelta(days=_CLOSED_LOOKBACK_DAYS):
            exit_.append({"ticket_id": tid, "symbol": r["coin"], "side": "short", "why": r.get("exit_reason"),
                          "book": "jazz_short", "at": str(r.get("exit_d"))[:10], "paper_exit_px": r.get("exit_px")})
    # 12-07:`ready` / `asof` 必须在段里 —— 主机的 `short_actions` 没有 ready 就只守止损(12-05 → 07 的段漏了这两个键,
    # 一张空票都开不出来;今天还没有触发日,没有错过的票)。只在 J 扫描推进到 asof 时才给这一段,所以给了就是 ready。
    return {"rule": "T-370 v1", "asof": asof.isoformat(), "ready": True, "state": state,
            "tier": short_tier(call) if state == "short" else 0.0,
            "max_total_frac": max(T370["tiers"]), "enter": enter, "hold": hold, "exit": exit_}


#: 面板状态(dist_200、stable_supply_30d)按「3 天内最新」读:state_daily 的面板行晚一到两天才落(12-06 实测 12-05 还没有),
#: 两个都是慢变量(200 日距离、30 日供应变化)。与 D1 清单「7 天内最新」同一个读法,窗口更紧。
PANEL_MAX_AGE_D = 3


def panel_asof(panel: dict[str, dict], day: dt.date, max_age: int = PANEL_MAX_AGE_D) -> dict:
    """纯函数。day 当天或之前 max_age 天内最近一天的面板读数,两个键各自取;都没有 ⇒ {}。"""
    out: dict[str, float] = {}
    for k in ("dist_200", "stable_supply_30d"):
        for i in range(max_age + 1):
            v = (panel.get((day - dt.timedelta(days=i)).isoformat()) or {}).get(k)
            if v is not None:
                out[k] = v
                break
    return out


def _r_short(exit_px: float, t: dict) -> float:
    e, s = float(t["entry_px"]), float(t["stop_px"])
    return (e - exit_px) / (s - e) - COST * e / (s - e)


def _close_s(t: dict, d: str, px: float, reason: str) -> dict:
    return {**t, "status": "closed", "exit_d": d, "exit_px": px, "exit_reason": reason, "r_mult": _r_short(px, t)}


def s_day(tickets: dict[str, dict], ind: dict[str, dict[str, dict]], day: dt.date, call: Optional[dict],
          panel: dict[str, dict], funding: dict[str, list[dict]]) -> dict[str, dict]:
    """纯函数。空票(T-370 v1)推进一天。panel = {d: {dist_200, stable_supply_30d}};funding = {币: funding_history 行}。"""
    from src.data.evaluation.house_rules import T370
    from src.data.evaluation.house_rules import funding_7d, t370_trigger as trigger_1
    d = day.isoformat()
    changed: dict[str, dict] = {}
    cur = {k: dict(v) for k, v in tickets.items()}

    def put(t):
        cur[t["ticket_id"]] = t
        changed[t["ticket_id"]] = t

    state = (call or {}).get("state") or "on"
    names = set((call or {}).get("battlefield") or []) if state == "short" else set()
    closing = set((call or {}).get("close_coins") or [])
    # 1. 昨天打了出场标记的,今天开盘平
    for t in list(cur.values()):
        b = ind.get(t["coin"], {}).get(d)
        if t["status"] == "open" and t.get("exit_flag") and b:
            put(_close_s(t, d, b["o"], t.get("exit_why") if t.get("exit_why") in ("human", "call_ended") else "call_ended"))
    # 2. pending 今天开盘进:认错线 = 被破那一档 × 1.01,且离进场 ≤ 8%;开盘已在认错线之上 ⇒ 作废
    for t in list(cur.values()):
        b = ind.get(t["coin"], {}).get(d)
        if t["status"] == "pending" and b and _d(t["signal_d"]) < day:
            e = b["o"]
            stop = min(float(t["lo20"]) * T370["stop_above"], e * T370["stop_cap"])
            put({**t, "status": "open" if stop > e else "void", "entry_d": d, "entry_px": e, "stop_px": stop})
    # 3. 在持的:碰到认错线(日内最高)就平,跳空按开盘;否则第 28 天收盘平。不止盈、不移保本
    for t in list(cur.values()):
        b = ind.get(t["coin"], {}).get(d)
        if t["status"] != "open" or t.get("exit_flag") or not b:
            continue
        t = {**t, "bars_held": int(t.get("bars_held") or 0) + 1}
        if b["h"] >= float(t["stop_px"]):
            px = b["o"] if (d > str(t["entry_d"])[:10] and b["o"] >= float(t["stop_px"])) else float(t["stop_px"])
            put(_close_s(t, d, px, "stop"))
        elif (day - _d(t["entry_d"])).days >= T370["horizon_d"]:
            put(_close_s(t, d, b["c"], "expiry"))
        else:
            put(t)
    # 3b. 10 天没有日线 ⇒ 按最后收盘平
    for t in list(cur.values()):
        if t["status"] != "open":
            continue
        days = sorted(k for k in ind.get(t["coin"], {}) if k <= d)
        if days and _d(days[-1]) < day - dt.timedelta(days=NO_DATA_DAYS - 1):
            put(_close_s(t, days[-1], ind[t["coin"]][days[-1]]["c"], "no_data"))
    # 3c. ⓪ 不再是 short / 这个币不在名单里 / 人点名离场 ⇒ 次日开盘平;没进场的 pending 作废
    for t in list(cur.values()):
        out = t["coin"] not in names
        if t["status"] == "open" and not t.get("exit_flag") and (out or t["coin"] in closing):
            put({**t, "exit_flag": True, "exit_why": "human" if (not out and t["coin"] in closing) else "call_ended"})
        elif t["status"] == "pending" and out:
            put({**t, "status": "void", "exit_why": "call_ended"})
    # 4. 新票:⓪ = short、币在名单里、这个币没有 pending / open 的空票、D 日 T-370 v1 触发(house_rules.t370_trigger,与 setup_watch 同一个函数)
    if names:
        busy = {t["coin"] for t in cur.values() if t["status"] in ("pending", "open")}
        p = panel_asof(panel, day)
        frac = short_tier(call) / max(1, len(names))
        for coin in sorted(names):
            b = ind.get(coin, {}).get(d)
            if coin in busy or coin in closing or not b:
                continue
            bars = [{"d": k, "high": v["h"], "low": v["l"], "close": v["c"]} for k, v in sorted(ind[coin].items()) if k <= d]
            hit = trigger_1(bars, day, p.get("dist_200"), p.get("stable_supply_30d"), funding_7d(funding.get(coin) or [], day))
            if not hit:
                continue
            put({"ticket_id": f"{JS_PREFIX}{coin}:{d}", "coin": coin, "call_id": call["id"], "signal_d": d, "side": "short",
                 "atr14": b["atr14"], "ref_close": b["c"], "lo20": hit["lo20"], "notional_frac": round(frac, 6),
                 "risk_mult": 1.0, "status": "pending", "bars_held": 0, "exit_flag": False, "sma_armed": False})
    return changed


def short_inputs_missing(day: dt.date, coins: Iterable[str], panel: dict[str, dict],
                         funding: dict[str, list[dict]]) -> list[str]:
    """纯函数。⓪ = short 的那一天要判触发,缺什么(缺了就不推进 —— 推过去那一天的触发就永远判不了)。"""
    from src.data.evaluation.house_rules import funding_7d
    d = day.isoformat()
    p = panel_asof(panel, day)
    miss = [f"{d} 面板 {k}(3 天内)" for k in ("dist_200", "stable_supply_30d") if p.get(k) is None]
    miss += [f"{d} {c} 资金费" for c in sorted(coins) if funding_7d(funding.get(c) or [], day) is None]
    return miss


# ── J 票状态机(与 r_tickets_scan 逐步同序)──────────────────────────────────────────────────────────────
def indicators(bars: list[tuple]) -> dict[str, dict]:
    """纯函数。[(d, o, h, l, c)] 按日期 → {d: {o,h,l,c,sma20,atr14}}。SMA20 / ATR14 与内核同窗(含当天,不足按已有的)。"""
    out: dict[str, dict] = {}
    closes, trs = [], []
    pc = None
    for d, o, h, l, c in sorted(bars):
        closes.append(c)
        prev = pc if pc is not None else c
        trs.append(max(h - l, abs(h - prev), abs(l - prev)))
        out[str(d)[:10]] = {"o": o, "h": h, "l": l, "c": c, "sma20": sum(closes[-20:]) / len(closes[-20:]),
                            "atr14": sum(trs[-14:]) / len(trs[-14:]), "n": len(closes)}
        pc = c
    return out


def _r(exit_px: float, t: dict) -> float:
    e, s = float(t["entry_px"]), float(t["stop_px"])
    return (exit_px - e) / (e - s) - COST * e / (e - s)


def _close(t: dict, d: str, px: float, reason: str) -> dict:
    return {**t, "status": "closed", "exit_d": d, "exit_px": px, "exit_reason": reason, "r_mult": _r(px, t)}


def j_day(tickets: dict[str, dict], ind: dict[str, dict[str, dict]], day: dt.date, call: Optional[dict]) -> dict[str, dict]:
    """纯函数。推进一天:ticket_id → 行;ind = {coin: indicators()}。返回改过的票(含新开的 pending)。"""
    d = day.isoformat()
    changed: dict[str, dict] = {}
    cur = {k: dict(v) for k, v in tickets.items()}

    def put(t):
        cur[t["ticket_id"]] = t
        changed[t["ticket_id"]] = t

    # 1. 昨天打了出场标记的,今天开盘出
    for t in list(cur.values()):
        b = ind.get(t["coin"], {}).get(d)
        if t["status"] == "open" and t.get("exit_flag") and b:
            why = t.get("exit_why") or "sma20"
            put(_close(t, d, b["o"], why if why in ("human", "flat") else "sma20"))
    # 2. pending 今天开盘成交
    for t in list(cur.values()):
        b = ind.get(t["coin"], {}).get(d)
        if t["status"] == "pending" and b and _d(t["signal_d"]) < day:
            stop = b["o"] - STOP_ATR * float(t["atr14"])
            put({**t, "status": "open" if stop > 0 else "void", "entry_d": d, "entry_px": b["o"], "stop_px": stop})
    # 3. 在持的:计根数 → 止损 → SMA20 标记 → 到期
    for t in list(cur.values()):
        b = ind.get(t["coin"], {}).get(d)
        if t["status"] != "open" or t.get("exit_flag") or not b:
            continue
        t = {**t, "bars_held": int(t.get("bars_held") or 0) + 1}
        if b["l"] <= float(t["stop_px"]):
            px = b["o"] if (d > str(t["entry_d"])[:10] and b["o"] <= float(t["stop_px"])) else float(t["stop_px"])
            put(_close(t, d, px, "stop"))
        elif b["c"] < b["sma20"] and t.get("sma_armed"):
            put({**t, "exit_flag": True, "exit_why": "sma20"})
        elif t["bars_held"] >= TIME_BARS:
            put(_close(t, d, b["c"], "time"))
        else:
            put({**t, "sma_armed": bool(t.get("sma_armed")) or b["c"] > b["sma20"]})
    # 3b. 10 天没有日线 ⇒ 按最后收盘出
    for t in list(cur.values()):
        if t["status"] != "open":
            continue
        days = sorted(k for k in ind.get(t["coin"], {}) if k <= d)
        if days and _d(days[-1]) < day - dt.timedelta(days=NO_DATA_DAYS - 1):
            put(_close(t, days[-1], ind[t["coin"]][days[-1]]["c"], "no_data"))
    # 3c. 人的离场:flat ⇒ 全部;close_coins ⇒ 这些币(开盘出,与 SMA20 标记同一条路)
    state = (call or {}).get("state") or "on"
    closing = set((call or {}).get("close_coins") or [])
    for t in list(cur.values()):
        if t["status"] == "open" and not t.get("exit_flag") and (state in LONG_OUT_STATES or t["coin"] in closing):
            put({**t, "exit_flag": True, "exit_why": "flat" if state in LONG_OUT_STATES else "human"})
    # 4. 战场:on 时,没有 pending / open J 票的币开一张(信号日 = 今天,明天开盘进)
    if call and state == "on":
        busy = {t["coin"] for t in cur.values() if t["status"] in ("pending", "open")}
        for coin in call.get("battlefield") or []:
            b = ind.get(coin, {}).get(d)
            if coin in busy or not b or b["n"] < MIN_BARS or b["atr14"] <= 0:
                continue
            put({"ticket_id": f"{J_PREFIX}{coin}:{d}", "coin": coin, "call_id": call["id"], "signal_d": d,
                 "atr14": b["atr14"], "ref_close": b["c"], "risk_mult": RISK_MULT[int(call.get("conviction") or 1)],
                 "status": "pending", "bars_held": 0, "exit_flag": False, "sma_armed": False})
    return changed


def j_scan_days(tickets: dict[str, dict], ind: dict[str, dict[str, dict]], calls: list[dict], d_from: dt.date,
                d_to: dt.date, panel: Optional[dict] = None, funding: Optional[dict] = None) -> tuple[dict[str, dict], dt.date]:
    """纯函数。从 d_from 推到 d_to(含);返回 (改过的票, 推进到的最后一天)。多头票走 `j_day`,空票(side = short)走 `s_day`。"""
    cur = {k: dict(v) for k, v in tickets.items()}
    changed: dict[str, dict] = {}
    day, last = d_from, d_from - dt.timedelta(days=1)
    while day <= d_to:
        c = governing_call(calls, day)
        ch = j_day({k: v for k, v in cur.items() if v.get("side") != "short"}, ind, day, c)
        cur.update(ch)
        changed.update(ch)
        ch = s_day({k: v for k, v in cur.items() if v.get("side") == "short"}, ind, day, c, panel or {}, funding or {})
        cur.update(ch)
        changed.update(ch)
        last = day
        day += dt.timedelta(days=1)
    return changed, last


# ── 记分(纸面口径;交易所口径见 book_of_truth)────────────────────────────────────────────────────────────
def scorecard(calls: list[dict], j_rows: list[dict], rv2_rows: list[dict],
              flat_opens: Optional[dict[tuple[str, str], float]] = None) -> dict[str, Any]:
    """纯函数。每条判断的账:J 票 R、off / flat 期间被挡下的 R-v2 票(它们的纸面 R = 这个判断的机会成本,负数 = 躲过的)、
    信心档位多拿 / 多亏的 R、flat 提前平掉的 R-v2 票(按平仓那天开盘算的 R − 纸面 R,正数 = 平对了)。"""
    flat_opens = flat_opens or {}
    out = []
    for c in sorted(calls, key=lambda c: _ts(c["at"])):
        cid = c["id"]
        js = [j for j in j_rows if j.get("call_id") == cid]
        governed = [r for r in rv2_rows if r.get("status") in ("pending", "open", "closed") and r.get("signal_d")
                    and (governing_call(calls, r["signal_d"]) or {}).get("id") == cid]
        closed = [r for r in governed if r.get("r_mult") is not None]
        row: dict[str, Any] = {**call_view(c), "j_tickets": len(js),
                               "j_r": round(sum(float(j["r_mult"]) * float(j.get("risk_mult") or 1.0)
                                                for j in js if j.get("r_mult") is not None), 3),
                               "j_open": sum(1 for j in js if j.get("status") in ("pending", "open"))}
        if c["state"] in ("off", "flat"):
            row["blocked_rv2"] = len(governed)
            row["blocked_rv2_r"] = round(sum(float(r["r_mult"]) for r in closed), 3)
        elif int(c.get("conviction") or 1) > 1:
            m = RISK_MULT[int(c["conviction"])] - 1.0
            row["conviction_extra_r"] = round(m * sum(float(r["r_mult"]) for r in closed), 3)
        if c["state"] == "flat":
            eff = _d(c["effective_d"])
            saved = []
            for r in rv2_rows:
                ed, xd = _d(r.get("entry_d")), _d(r.get("exit_d"))
                if r.get("status") not in ("open", "closed") or not ed or ed > eff or (xd and xd <= eff):
                    continue
                o = flat_opens.get((r["symbol"], (eff + dt.timedelta(days=1)).isoformat()))
                if o is None or r.get("r_mult") is None:
                    continue
                e, s = float(r["entry_px"]), float(r["stop_px"])
                saved.append((o - e) / (e - s) - COST * e / (e - s) - float(r["r_mult"]))
            row["flat_saved_r"] = round(sum(saved), 3)
            row["flat_tickets"] = len(saved)
        out.append(row)
    tot = {"calls": len(out), "j_r": round(sum(r["j_r"] for r in out), 3),
           "blocked_rv2_r": round(sum(r.get("blocked_rv2_r", 0.0) for r in out), 3),
           "conviction_extra_r": round(sum(r.get("conviction_extra_r", 0.0) for r in out), 3),
           "flat_saved_r": round(sum(r.get("flat_saved_r", 0.0) for r in out), 3)}
    tot["human_edge_r"] = round(tot["j_r"] - tot["blocked_rv2_r"] + tot["conviction_extra_r"] + tot["flat_saved_r"], 3)
    return {"totals": tot, "calls": out[::-1],
            "note": "单位 B(一张票的风险,纸面 R 与 R-v2 同口径;J 票按自己的风险倍数加权);"
                    "人的边 = J 票 + 信心档位多拿的 − 被挡下的 R-v2 + flat 躲过的。"
                    "J 票的 R 是人的选择本身;交易所成交另见 /internal/executor/book-of-truth"}


# ── IO ───────────────────────────────────────────────────────────────────────────────────────────────────
async def _hl_post(body: dict, timeout: float = 20.0) -> Any:
    import httpx
    async with httpx.AsyncClient(timeout=timeout) as c:
        r = await c.post(HL_INFO, json=body)
        r.raise_for_status()
        return r.json()


async def hl_perp_names() -> Optional[list[str]]:
    """HL 在挂的永续名(不含已下架);读不到 ⇒ None(调用方拒绝,不猜)。"""
    try:
        meta = await _hl_post({"type": "meta"})
        return [a["name"] for a in meta.get("universe") or [] if not a.get("isDelisted")]
    except Exception as e:                                       # noqa: BLE001
        log.warning("[REGIME] HL meta unreachable: %s", e)
        return None


async def hl_daily(coins: Iterable[str], start: dt.date) -> dict[str, list[tuple]]:
    """显式名单的 HL 日线(只取已收盘的,S-644)。执行用途、名单 ≤ 战场 + 在持,不是挂牌扇出(source_policy)。"""
    now_ms = int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)
    start_ms = int(dt.datetime.combine(start, dt.time(0), tzinfo=dt.timezone.utc).timestamp() * 1000)
    out: dict[str, list[tuple]] = {}
    for coin in sorted(set(coins)):
        cs = await _hl_post({"type": "candleSnapshot", "req": {"coin": coin, "interval": "1d", "startTime": start_ms,
                                                                "endTime": now_ms}})
        out[coin] = [(dt.datetime.fromtimestamp(int(k["t"]) / 1000, dt.timezone.utc).date().isoformat(),
                      float(k["o"]), float(k["h"]), float(k["l"]), float(k["c"]))
                     for k in cs or [] if int(k["T"]) < now_ms]
    return out


#: `read_calls` 读的列 = `call_view` 要带出去的每一个键。两处必须说同一件事(`tests/test_regime_call.py` 用只返回点名列的假读库函数核)。
CALL_COLUMNS = "id,at,state,conviction,battlefield,close_coins,note,effective_d,expires_at,source,signed,sig"


async def read_calls() -> list[dict]:
    from src.data.style.header import _read_all
    # S-857:`signed` / `sig` 必须在 select 里 —— `call_view` 承诺把它们原样带给主机。10-22 → 11-14 这里没有这两列:
    # 签名存进了库、却从没到过主机,主机每一轮看到的都是「这条判断没有签名」(J 票不开、风险倍数压回 1),而回执与记分照常。
    return await _read_all("regime_calls", {"select": CALL_COLUMNS, "order": "id.asc"})


async def read_j_tickets() -> list[dict]:
    from src.data.style.header import _read_all
    return await _read_all("j_tickets", {"select": "*", "order": "ticket_id.asc"})


async def post_call(body: Any, now: Optional[dt.datetime] = None) -> dict[str, Any]:
    """校验 → 写一行 regime_calls → 读回(带 id)。"""
    from src.api.store import supabase_insert_table
    now = now or dt.datetime.now(dt.timezone.utc)
    needs_names = bool(isinstance(body, dict) and (body.get("battlefield") or body.get("close")))
    names = await hl_perp_names() if needs_names else []
    row, why = validate_call(body, names, now)
    if row is None:
        return {"ok": False, "rejected": why}
    w = await supabase_insert_table("regime_calls", [row])
    if not w:
        return {"ok": False, "rejected": [f"写不进 regime_calls:{getattr(w, 'why', '')}"]}
    calls = await read_calls()
    mine = [c for c in calls if _ts(c["at"]) == _ts(row["at"])]
    return {"ok": True, "call": call_view(mine[-1] if mine else row),
            "governs_from_asof": row["effective_d"],
            "executes": f"主机在 {(_d(row['effective_d']) + dt.timedelta(days=1)).isoformat()} 00:45 UTC 之后的那一轮执行"}


async def run_j_scan(now: Optional[dt.datetime] = None) -> dict[str, Any]:
    """每小时(R-v2 扫描之前):把 J 票推进到最后一个已收盘的 UTC 日。没有判断也没有 J 票 ⇒ 只推进日期。"""
    from src.api.store import supabase_upsert_table
    from src.data.style.header import _read_all
    now = now or dt.datetime.now(dt.timezone.utc)
    d_to = now.astimezone(dt.timezone.utc).date() - dt.timedelta(days=1)
    st = await _read_all("j_tickets_state", {"select": "last_d", "id": "eq.1"})
    last = _d(st[0]["last_d"]) if st else None
    d_from = (last + dt.timedelta(days=1)) if last else d_to
    if d_from > d_to:
        return {"status": "ok", "reason": "up to date", "last_d": d_to.isoformat()}
    calls = await read_calls()
    rows = await read_j_tickets()
    live = {r["ticket_id"]: r for r in rows if r.get("status") in ("pending", "open")}
    coins = {r["coin"] for r in live.values()}
    short_days: dict[dt.date, set] = {}
    for day in (d_from + dt.timedelta(days=k) for k in range((d_to - d_from).days + 1)):
        c = governing_call(calls, day)
        if c and c.get("state") in ("on", "short"):
            coins |= set(c.get("battlefield") or [])
        if c and c.get("state") == "short":
            short_days[day] = set(c.get("battlefield") or [])
    # T-370 v1 的触发要面板状态与资金费:⓪ = short 的日子缺了 ⇒ 推到缺的前一天为止(下一轮再判,不跳过)
    panel: dict[str, dict] = {}
    funding: dict[str, list[dict]] = {}
    if short_days:
        lo = min(short_days) - dt.timedelta(days=7 + PANEL_MAX_AGE_D)
        st_rows = await _read_all("state_daily", {"select": "d,feature,value", "entity": "eq.panel",
                                                  "feature": "in.(dist_200,stable_supply_30d)", "d": f"gte.{lo.isoformat()}",
                                                  "order": "d.asc"})
        for r in st_rows:
            if r.get("value") is not None:
                panel.setdefault(str(r["d"])[:10], {})[r["feature"]] = float(r["value"])
        for coin in sorted(set().union(*short_days.values())):
            funding[coin] = await _read_all("funding_history", {"select": "funding_time,funding_rate", "venue": "eq.binance_perp",
                                                                "symbol": f"eq.{coin}", "funding_time": f"gte.{lo.isoformat()}",
                                                                "order": "funding_time.asc"})
        for day in sorted(short_days):
            miss = short_inputs_missing(day, short_days[day], panel, funding)
            if miss:
                d_to = day - dt.timedelta(days=1)
                if d_to < d_from:
                    return {"status": "ok", "reason": f"等 T-370 的输入:{'; '.join(miss)}", "last_d": last.isoformat() if last else None}
                break
    ind: dict[str, dict] = {}
    if coins:
        try:
            bars = await hl_daily(coins, d_from - dt.timedelta(days=60))
        except Exception as e:                                   # noqa: BLE001
            return {"status": "refused", "reason": f"HL 日线读不到,停在 {last}:{type(e).__name__}: {str(e)[:160]}"}
        ind = {k: indicators(v) for k, v in bars.items()}
        missing = sorted(k for k in coins if not ind.get(k) or d_to.isoformat() not in ind[k])
        if missing and live and any(live[t]["coin"] in missing for t in live):
            return {"status": "refused", "reason": f"在持 J 票的币 {missing} 在 {d_to} 没有日线,停在 {last}"}
    changed, done = j_scan_days(live, ind, calls, d_from, d_to, panel, funding)
    if changed:
        cols = ("ticket_id", "coin", "call_id", "signal_d", "atr14", "ref_close", "risk_mult", "status", "entry_d",
                "entry_px", "stop_px", "bars_held", "exit_flag", "sma_armed", "exit_why", "exit_d", "exit_px",
                "exit_reason", "r_mult", "notional_frac", "lo20")
        up = [{k: t.get(k) for k in cols} | {"side": t.get("side") or "long", "updated_at": now.isoformat()}
              for t in changed.values()]
        w = await supabase_upsert_table("j_tickets", up, on_conflict="ticket_id")
        if not w:
            return {"status": "error", "reason": f"j_tickets 写不进去:{getattr(w, 'why', '')}"}
    res = {"from": d_from.isoformat(), "to": done.isoformat(), "changed": len(changed), "coins": sorted(coins),
           "open_now": sum(1 for t in {**live, **changed}.values() if t.get("status") == "open"),
           "pending_now": sum(1 for t in {**live, **changed}.values() if t.get("status") == "pending")}
    w = await supabase_upsert_table("j_tickets_state", [{"id": 1, "last_d": done.isoformat(), "last_run_at": now.isoformat(),
                                                         "last_result": json.loads(json.dumps(res, default=str))}],
                                    on_conflict="id")
    if not w:
        return {"status": "error", "reason": f"j_tickets_state 写不进去:{getattr(w, 'why', '')}", "detail": res}
    return {"status": "ok", "reason": f"推进到 {done}:改了 {len(changed)} 张", "detail": res}


async def load_scorecard() -> dict[str, Any]:
    from src.data.style.header import _read_all
    calls, js = await read_calls(), await read_j_tickets()
    rv2 = await _read_all("r_tickets_paper", {"select": "ticket_id,symbol,signal_d,status,entry_d,entry_px,stop_px,"
                                                        "exit_d,exit_px,r_mult", "order": "ticket_id.asc"})
    opens: dict[tuple[str, str], float] = {}
    for c in calls:
        if c["state"] != "flat":
            continue
        eff = _d(c["effective_d"])
        day = (eff + dt.timedelta(days=1)).isoformat()
        syms = sorted({r["symbol"] for r in rv2 if _d(r.get("entry_d")) and _d(r["entry_d"]) <= eff
                       and not (_d(r.get("exit_d")) and _d(r["exit_d"]) <= eff)})
        if syms:
            bars = await _read_all("ohlcv_daily", {"select": "symbol,trade_date,open", "source": "eq.binance_hist",
                                                   "trade_date": f"eq.{day}", "symbol": f"in.({','.join(syms)})"})
            opens.update({(b["symbol"], day): float(b["open"]) for b in bars if b.get("open")})
    return scorecard(calls, js, rv2, opens)
