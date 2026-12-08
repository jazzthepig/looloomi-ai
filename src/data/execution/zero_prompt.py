"""⓪ 提醒(12-07,Seth · 高维线;S-971):系统的 ⓪ 读数与 Jazz 生效的 ⓪ 判断对不上时,给他发一条带签名命令的提醒。

## 为什么

12-03 / 04 BTC 两天 −23%。那之前系统的 ⓪ 读数全都亮着:D1 清单 11-29 起防守、形态 #1(= T-370 v1 的触发)11-14
起就开着、12-03 量子叙事暴增 —— 而 Jazz 的 ⓪ 是 11-27 到期后的系统默认 on。读数进了日报的一行,但**没有一条
「读数与你的判断对不上,要签吗」的提醒**,也没有可以直接复制的命令。设计内核第 2 条:「条件成立 = 开始盯,不是下单;
动手是 ⓪ 的判断,系统交付盯盘清单与提醒」—— 提醒这一半没建。

**这里只发提醒:不动钱、不改判断、不替他签。** 每条提醒带一行可以直接复制的 `scripts/regime_call.py` 命令(签名在他的 Mac 上)。

## 五种提醒(每个事件只发一次,`zero_prompts` 按 (d, kind, key) 去重)

- `checklist_diverge`:D1 清单最新的周日是**防守**,而生效的 ⓪ 是 on(或没有)⇒ 提醒「清单说防守」;清单是**持有**,
  而生效的是 off / flat / short ⇒ 提醒「清单回到持有」。key = 清单那个周日 —— 对不上的话每周一次。
- `t370_trigger`:昨天收盘 BTC / ETH 满足 T-370 v1 的触发(`house_rules.t370_trigger`;面板状态 3 天内最新,
  资金费 7 日 > 0),而生效的 ⓪ 不是 short 或这个币不在名单里 ⇒ 不会开空票,提醒并附 short 命令。key = 币。
- `narrative_cause`:昨天有「读因」的主题暴增(`narrative_surge_daily`)。只描述(领先性未检验,S-970)。key = 主题。
- `call_expiring`:生效的 Jazz ⓪ 48 小时内到期(到期后回到系统默认 on)。key = 判断 id。
- `field_jolt`(12-07,S-974):昨天整个场或因子维的 5 天速度 ≥ 自己历史的 95 分位(`state_shift_daily`)。一段剧烈只发一次,
  key = 这一段的第一天。只描述 —— 地震仪,不是预报;12-03 / 04 那种日子,这一条会在第一天响。

判活:`select d, kind, key, sent from zero_prompts order by created_at desc limit 10`;`loop_attempt` 的 `_zero_prompt`。
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Iterable, Optional

from src.data.state.state_shift import TOP1_WARN

TABLE = "zero_prompts"
WRITES_TABLES = (TABLE,)
WRITES_COLUMNS = {"zero_prompts": ("d", "kind", "key", "text", "sent")}
DEFEND_OK = ("off", "flat", "short")
EXPIRY_WARN_H = 48
CMD = "python3 scripts/regime_call.py"


def _d(x: Any) -> Optional[dt.date]:
    if x is None or x == "":
        return None
    return x if isinstance(x, dt.date) and not isinstance(x, dt.datetime) else dt.date.fromisoformat(str(x)[:10])


def _pct(x: Optional[float], nd: int = 1) -> str:
    return "—" if x is None else f"{x * 100:+.{nd}f}%"


def checklist_prompt(checklist: Optional[dict], call: Optional[dict]) -> Optional[dict]:
    """纯函数。checklist = forward_book_holdings 最新一行 {as_of, weight, note};call = 生效的 Jazz 判断(没有 ⇒ None = 系统默认 on)。"""
    if not checklist or checklist.get("weight") is None:
        return None
    defend = float(checklist["weight"]) == 0.0
    state = (call or {}).get("state") or "on"
    who = f"你生效的 ⓪ 是 {state}" + ("" if call else "(系统默认 —— 没有生效的签名判断)")
    asof = str(checklist["as_of"])[:10]
    if defend and state not in DEFEND_OK:
        if call is None:          # 12-07 Jazz「清单当默认」:没有生效判断时风险台已按清单把加密腿降到 0
            text = (f"⓪ 提醒 · 盯盘清单(D1){asof} 周日:防守 —— 周线结构坏 且 稳定币 30 日在流出({checklist.get('note') or ''})。"
                    "你没有生效的签名判断 ⇒ 风险台已按清单把真钱加密腿降到 0(12-07「清单当默认」)。要改:\n"
                    f"{CMD} on --note \"不跟清单\"   (照常持有)\n"
                    f"{CMD} short --battlefield BTC,ETH --conviction 2 --note \"清单防守\"   (再加 T-370 空票:收盘破 20 日低才开)")
        else:
            text = (f"⓪ 提醒 · 盯盘清单(D1){asof} 周日:防守 —— 周线结构坏 且 稳定币 30 日在流出({checklist.get('note') or ''})。"
                    f"{who} —— 你签的判断优先于清单。要跟清单:\n{CMD} off --note \"清单防守\"   (不开新多头)\n"
                    f"{CMD} flat --note \"清单防守\"   (多头全平)\n"
                    f"{CMD} short --battlefield BTC,ETH --conviction 2 --note \"清单防守\"   (T-370 空票:收盘破 20 日低才开)\n"
                    "不签 = 照现在的判断。清单的前向记录见决策记录的 zero_chk。")
        return {"kind": "checklist_diverge", "key": asof, "text": text}
    if not defend and state in DEFEND_OK:
        text = (f"⓪ 提醒 · 盯盘清单(D1){asof} 周日:回到持有(结构修好、流动性回来)。{who}。"
                f"要跟清单:{CMD} on --note \"清单回到持有\"。不签 = 照现在的判断(到期后自动回到 on)。")
        return {"kind": "checklist_diverge", "key": asof, "text": text}
    return None


def trigger_prompts(d: dt.date, bars: dict[str, list[dict]], panel: dict[str, dict], funding: dict[str, list[dict]],
                    call: Optional[dict]) -> list[dict]:
    """纯函数。昨天(d)BTC / ETH 的 T-370 v1 触发 ⇒ 生效的 ⓪ 不是 short 或币不在名单里时,一条提醒。"""
    from src.data.evaluation.house_rules import funding_7d, t370_trigger
    from src.data.execution.regime_call import SHORT_COINS, panel_asof
    state = (call or {}).get("state") or "on"
    names = set((call or {}).get("battlefield") or []) if state == "short" else set()
    p = panel_asof(panel, d)
    out = []
    for coin in SHORT_COINS:
        f7 = funding_7d(funding.get(coin) or [], d)
        hit = t370_trigger(bars.get(coin) or [], d, p.get("dist_200"), p.get("stable_supply_30d"), f7)
        if not hit or coin in names:
            continue
        why = "你生效的 ⓪ 不是 short" if state != "short" else f"{coin} 不在你的空单名单 {sorted(names)} 里"
        text = (f"⓪ 提醒 · {coin} {d} 收盘 {hit['entry']:g} 跌破此前 20 日最低 {hit['lo20']:g};面板线下 · 稳定币在抽 · "
                f"资金费 7 日 {_pct(f7, 3)} —— T-370 v1 的触发。{why} ⇒ 系统不会开这张空票。要开:\n"
                f"{CMD} short --battlefield {','.join(sorted(names | {coin}))} --conviction 2 --note \"{coin} {d} 破位\"\n"
                "签了之后按规则在**下一次**收盘破位时开(这一根已经过去,不追)。")
        out.append({"kind": "t370_trigger", "key": coin, "text": text})
    return out


def narrative_prompts(rows: Iterable[dict]) -> list[dict]:
    """纯函数。narrative_surge_daily 昨天暴增且读因的行 ⇒ 每个主题一条(只描述)。"""
    out = []
    for r in rows:
        if not r.get("surge") or r.get("kind") != "cause":
            continue
        text = (f"⓪ 提醒 · 叙事:{r['theme']}(读因的主题){str(r['d'])[:10]} {r['n']} 条标题、份额对此前 21 天 z {float(r['z']):.1f}。"
                "只描述 —— 领先性未检验(S-970);⓪ 案卷 narrative 段有全部主题。")
        out.append({"kind": "narrative_cause", "key": r["theme"], "text": text})
    return out


def expiry_prompt(call: Optional[dict], now: dt.datetime) -> Optional[dict]:
    """纯函数。生效的 Jazz 判断 48 小时内到期 ⇒ 一条提醒(附续签命令)。"""
    if not call or not call.get("expires_at"):
        return None
    exp = dt.datetime.fromisoformat(str(call["expires_at"]).replace("Z", "+00:00"))
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=dt.timezone.utc)
    left_h = (exp - now).total_seconds() / 3600
    if not (0 < left_h <= EXPIRY_WARN_H):
        return None
    bf = ",".join(call.get("battlefield") or [])
    args = f"{call['state']}" + (f" --battlefield {bf}" if bf else "") + f" --conviction {call.get('conviction') or 1}"
    text = (f"⓪ 提醒 · 你的 ⓪ {call['state']}(id {call.get('id')})在 {str(call['expires_at'])[:16]} UTC 到期(约 {left_h:.0f} 小时);"
            f"到期后回到系统默认 on。要续:\n{CMD} {args} --days 14 --note \"续\"")
    return {"kind": "call_expiring", "key": str(call.get("id")), "text": text}


#: 跨日去重的几类:同一个周日 / 同一条判断 / 同一段剧烈只提醒一次(d 不参与去重)
ONCE_KINDS = ("checklist_diverge", "call_expiring", "field_jolt")


def field_prompts(rows: list[dict], d: dt.date, call: Optional[dict]) -> list[dict]:
    """纯函数(S-974 → S-971):`state_shift_daily` 截至 d 的几行 ⇒ 场在**剧烈**移动(全空间或因子维 p5 ≥ 0.95)的那一段
    发一条提醒,一段只发一次(key = 这一段剧烈的第一天)。只描述 —— 地震仪,不是预报;判断是人的。"""
    rows = sorted((r for r in rows if _d(r.get("d")) and _d(r["d"]) <= d), key=lambda r: str(r["d"]))
    if not rows or _d(rows[-1]["d"]) != d:
        return []
    out = []
    for space, col, word in (("all", "state", "整个场"), ("cause", "cause_state", "因子维")):
        if rows[-1].get(col) != "jolt":
            continue
        start = rows[-1]["d"]
        for r in reversed(rows[:-1]):
            if r.get(col) != "jolt":
                break
            start = r["d"]
        last = rows[-1]
        movers = "、".join(f"{m.get('zh')} {float(m.get('z') or 0):+.1f}z" for m in (last.get("movers") or [])[:3])
        pct = last.get("p5") if space == "all" else last.get("pc5")
        conc = ((last.get("speeds") or {}).get(f"{space}_5") or {})
        single = ""
        if (conc.get("top1") or 0) >= TOP1_WARN:
            from src.data.state.state_shift import LABEL
            k = conc.get("top1_key") or ""
            single = (f"注意:这一段速度的 {float(conc['top1']) * 100:.0f}% 来自一个维度({LABEL.get(k, (k, k))[1]})"
                      f"—— 先看这一维的数可不可信,再看场。")
        state = (call or {}).get("state") or "on"
        who = (f"你生效的 ⓪ 是 {state}(到期 {str(call.get('expires_at'))[:10]})" if call
               else "你没有生效的签名判断(风险台按清单)")
        text = (f"⓪ 提醒 · {word}在剧烈移动:{str(last['d'])[:10]} 5 天速度在自己历史的 {float(pct or 0) * 100:.0f} 分位"
                f"(全场 {float(last.get('p5') or 0) * 100:.0f} / 因子维 {float(last.get('pc5') or 0) * 100:.0f} / "
                f"反射维 {float(last.get('pr5') or 0) * 100:.0f});动得最多:{movers or '—'}。{single}"
                f"这一段从 {str(start)[:10]} 起。{who}。地震仪,不是预报(S-974);要重判:\n"
                f"{CMD} brief   (先看)\n{CMD} off --note \"场在剧烈移动\"   (不加新风险)")
        out.append({"kind": "field_jolt", "key": f"{space}:{str(start)[:10]}", "text": text})
    return out


def fresh(prompts: list[dict], d: dt.date, sent_keys: set[tuple[str, str, str]]) -> list[dict]:
    """纯函数。去掉已经发过的((d, kind, key);checklist / 到期 / 剧烈三类的 d 不参与 —— 同一个周日 / 同一条判断 /
    同一段剧烈只提醒一次)。"""
    out = []
    for p in prompts:
        dd = "-" if p["kind"] in ONCE_KINDS else d.isoformat()
        if (dd, p["kind"], p["key"]) not in sent_keys:
            out.append({**p, "d": d.isoformat(), "_dedupe_d": dd})
    return out


async def run_once(now: Optional[dt.datetime] = None) -> dict[str, Any]:
    from src.api.notify import notify_telegram, telegram_configured
    from src.api.store import supabase_upsert_table
    from src.data.execution.regime_call import PANEL_MAX_AGE_D, SHORT_COINS, governing_call, read_calls
    from src.data.state.narrative_surge import TABLE as NT
    from src.data.style.header import _read_all
    now = now or dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(dt.timezone.utc).date()
    d = today - dt.timedelta(days=1)
    call = governing_call(await read_calls(), today)
    ck = await _read_all("forward_book_holdings", {"select": "as_of,weight,note", "book": "eq.cis_default", "arm": "eq.RB_CORE_CHK",
                                                   "key": "eq.crypto_leg", "order": "as_of.desc", "limit": "1"})
    prompts: list[dict] = []
    p = checklist_prompt(ck[0] if ck else None, call)
    if p:
        prompts.append(p)
    lo = (d - dt.timedelta(days=40)).isoformat()
    bars: dict[str, list[dict]] = {}
    funding: dict[str, list[dict]] = {}
    for s in SHORT_COINS:
        rows = await _read_all("ohlcv_daily", {"select": "trade_date,high,low,close", "source": "eq.binance_hist", "symbol": f"eq.{s}",
                                               "trade_date": f"gte.{lo}", "order": "trade_date.asc"})
        bars[s] = [{"d": str(r["trade_date"])[:10], "high": r["high"], "low": r["low"], "close": r["close"]} for r in rows
                   if _d(r["trade_date"]) <= d and None not in (r.get("high"), r.get("low"), r.get("close"))]
        funding[s] = await _read_all("funding_history", {"select": "funding_time,funding_rate", "venue": "eq.binance_perp",
                                                         "symbol": f"eq.{s}", "funding_time": f"gte.{(d - dt.timedelta(days=7)).isoformat()}",
                                                         "order": "funding_time.asc"})
        funding[s] = [r for r in funding[s] if _d(str(r["funding_time"])[:10]) <= d]
    st = await _read_all("state_daily", {"select": "d,feature,value", "entity": "eq.panel", "feature": "in.(dist_200,stable_supply_30d)",
                                         "d": f"gte.{(d - dt.timedelta(days=PANEL_MAX_AGE_D)).isoformat()}", "order": "d.asc"})
    panel: dict[str, dict] = {}
    for r in st:
        if r.get("value") is not None:
            panel.setdefault(str(r["d"])[:10], {})[r["feature"]] = float(r["value"])
    prompts += trigger_prompts(d, bars, panel, funding, call)
    prompts += narrative_prompts(await _read_all(NT, {"select": "d,theme,kind,n,z,surge", "d": f"eq.{d.isoformat()}", "surge": "is.true"}))
    p = expiry_prompt(call, now)
    if p:
        prompts.append(p)
    try:                                           # S-974:场在剧烈移动 ⇒ 一段一条;读不到只少这一类
        from src.data.state.state_shift import TABLE as ST
        prompts += field_prompts(await _read_all(ST, {"select": "d,state,cause_state,p5,pc5,pr5,movers,speeds",
                                                      "d": f"gte.{(d - dt.timedelta(days=10)).isoformat()}", "order": "d.asc"}),
                                 d, call)
    except Exception:                              # noqa: BLE001
        pass
    if not prompts:
        return {"ok": True, "d": d.isoformat(), "sent": 0, "why": "没有新的提醒"}
    # 只认**发出去了**的:Telegram 一时没发出去,下一轮再试(读数不变就是同一条)
    have = await _read_all(TABLE, {"select": "d,kind,key", "sent": "is.true", "order": "created_at.desc", "limit": "500"})
    sent_keys = {(str(r["d"])[:10] if r["kind"] not in ONCE_KINDS else "-", r["kind"], r["key"]) for r in have}
    new = fresh(prompts, d, sent_keys)
    if not new:
        return {"ok": True, "d": d.isoformat(), "sent": 0, "why": f"{len(prompts)} 条都已发过"}
    rows = []
    for p in new:
        ok = bool(telegram_configured() and await notify_telegram(p["text"]))
        rows.append({"d": d.isoformat(), "kind": p["kind"], "key": p["key"], "text": p["text"], "sent": ok})
    w = await supabase_upsert_table(TABLE, rows, on_conflict="d,kind,key")
    if not w.ok:
        return {"ok": False, "why": f"写 {TABLE} 失败:{(w.why or '')[:200]}", "sent": sum(r["sent"] for r in rows)}
    return {"ok": True, "d": d.isoformat(), "sent": sum(r["sent"] for r in rows), "kinds": [r["kind"] + ":" + r["key"] for r in rows]}
