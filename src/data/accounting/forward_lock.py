"""前向记录冻结 —— 锚定过的一天,表里就不再变(S-560)。

## 为什么

六个写入端(core_variants / meta_allocator / feature_arms / multiplier / portfolio_layer / 配置层)每一轮都从回放起点
整条重算、整条 upsert。回放行(起点之前)每天重算没问题 —— 那是模拟;但前向行也跟着被重写:配置层的 `why`
每天换一遍,meta_knn 与 core_variants 的前向 nav / ret 随上游修订而变。10-13 核 T-073 时,6 个锚里前向行被改过的有三张表。
「可验证的前向记录就是产品」,一条记了又改的记录不是记录。

## 规则

- 前向行 = d ≥ 该行的 inception(没有 inception 列的表 = 全是前向)。
- **截止日 = 今天(UTC)− 2。** d ≤ 截止日的前向行一旦在表里,就不再改写;缺的可以晚到补写(循环宕过几天),
  晚到在锚里会显示为「锚后补进」,与「改过」分开报。
- 截止日之后的前向行照写(当天收盘可能还在修订);它们的 NAV 从同一 key 前一行(表里的最终状态)接着乘本轮的 ret
  —— 前面的冻结行不变,后面的就不能按重算出来的新水位写。
- 回放行(d < inception)照写,不锚 —— **但水位要接到已冻结的前向记录上**(12-09):回放每天重算、前向第一行不动,
  两者之间的水位就会越拉越开(实测 12-09:meta_knn 63%、pl_v1cash_replay 7.7%、pl_v3_replay 5.3%、mult_v2_replay 2.0%),
  读 `nav` 的人(L3 的回放证据、相似态概率)在起点那天读到一个不存在的单日涨幅。现在把本轮的回放整段乘一个系数,
  使回放最后一天的 nav = 前向第一行的 nav ÷ (1 + 那一行的 ret);回放的每日 `ret` 一个不变,前向行一个不动。
- 锚定「今天 − 2」那一天(anchor.py,= 刚冻结的那天)。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

FINAL_LAG_DAYS = 2


def cutoff(today: date) -> str:
    """d ≤ 这一天的前向行已冻结。"""
    return (today - timedelta(days=FINAL_LAG_DAYS)).isoformat()


def is_forward(row: dict) -> bool:
    inc = row.get("inception")
    return not inc or str(row["d"]) >= str(inc)


def lock_rows(rows: list[dict], stored: list[dict], key: Optional[str], today: date, *,
              nav: Optional[str] = "nav", ret: Optional[str] = "ret",
              day_level: bool = False) -> tuple[list[dict], dict[str, int]]:
    """纯函数。rows = 本轮整条算出的行;stored = 表里已有的行(至少 d、key、nav,有就带 inception)。

    返回 (要写的行, 统计)。day_level=True:同一天表里有任何一行就整天冻结(配置层:一天一组决定,不能半天换)。
    """
    cut = cutoff(today)
    key_of = (lambda r: r.get(key)) if key else (lambda r: None)
    have_rows = {(str(r["d"]), key_of(r)) for r in stored}
    have_days = {str(r["d"]) for r in stored}
    stats = {"replay": 0, "frozen_skipped": 0, "late_inserted": 0, "written_forward": 0, "rechained": 0, "replay_rebased": 0}
    out: list[dict] = []
    fwd: dict[Any, list[dict]] = {}
    for r in rows:
        if not is_forward(r):
            stats["replay"] += 1
            out.append(r)
            continue
        d = str(r["d"])
        exists = (d in have_days) if day_level else ((d, key_of(r)) in have_rows)
        if d <= cut and exists:
            stats["frozen_skipped"] += 1
            continue
        if d <= cut:
            stats["late_inserted"] += 1
        stats["written_forward"] += 1
        fwd.setdefault(key_of(r), []).append(r)
    if nav and ret:
        out = rebase_before_frozen(out, fwd, stored, key_of, nav, ret, stats)
        for k, todo in fwd.items():
            inc = str(todo[0].get("inception") or "")
            written = {str(r["d"]) for r in todo}
            final = {str(s["d"]): float(s[nav]) for s in stored
                     if key_of(s) == k and s.get(nav) is not None and str(s["d"]) >= inc and str(s["d"]) not in written}
            for r in sorted(todo, key=lambda x: str(x["d"])):
                d = str(r["d"])
                prev = max((x for x in final if x < d), default=None)
                if prev is not None and r.get(ret) is not None:
                    new = round(final[prev] * (1 + float(r[ret])), 8)
                    if r.get(nav) is None or abs(float(r[nav]) - new) > 1e-12:
                        stats["rechained"] += 1
                    r = {**r, nav: new}
                if r.get(nav) is not None:
                    final[d] = float(r[nav])
                out.append(r)
    else:
        for todo in fwd.values():
            out.extend(todo)
    return out, stats


def rebase_before_frozen(replay: list[dict], fwd: dict[Any, list[dict]], stored: list[dict], key_of, nav: str, ret: str,
                         stats: dict[str, int]) -> list[dict]:
    """纯函数(就地改 fwd,返回新的回放行)。每个 key:表里**最早的一行不会在本轮被改写的前向记录**(d1)是锚;
    本轮算出来、排在 d1 之前的行(回放行,以及极少见的、晚到补写在 d1 之前的前向行)整段乘同一个系数 f,使

        nav(d1 之前最后一行) × f × (1 + ret_表里(d1)) = nav_表里(d1)

    **为什么成立(证明)**:段内每一行都乘同一个 f ⇒ 相邻两行的比值不变 ⇒ 段内 nav_t = nav_{t−1}(1 + ret_t) 仍成立;
    接缝处由 f 的定义直接成立;d1 及之后的行不在这里(冻结的不动,新写的由下面的续乘接在表里的最终状态上)。
    没有这样的锚 / 锚那行没有 ret / 段里没有 nav ⇒ 原样。"""
    by_key: dict[Any, list[dict]] = {}
    for s in stored:
        by_key.setdefault(key_of(s), []).append(s)
    rep_by: dict[Any, list[int]] = {}
    for i, r in enumerate(replay):
        rep_by.setdefault(key_of(r), []).append(i)
    replay = list(replay)
    for k in set(rep_by) | set(fwd):
        todo = fwd.get(k, [])
        mine = [replay[i] for i in rep_by.get(k, [])]
        inc = next((str(r["inception"]) for r in mine + todo if r.get("inception")), "")
        written = {str(r["d"]) for r in todo}
        frozen = [s for s in by_key.get(k, []) if s.get(nav) is not None and str(s["d"]) not in written
                  and (not inc or str(s["d"]) >= inc)]
        if not frozen:
            continue
        anchor = min(frozen, key=lambda s: str(s["d"]))
        d1 = str(anchor["d"])
        before = [r for r in mine + todo if str(r["d"]) < d1 and r.get(nav) is not None]
        if not before or anchor.get(ret) is None:
            continue
        last = max(before, key=lambda r: str(r["d"]))
        denom = (1 + float(anchor[ret])) * float(last[nav])
        if denom <= 0 or float(anchor[nav]) <= 0:
            continue
        f = float(anchor[nav]) / denom
        if abs(f - 1) <= 1e-9:
            continue
        stats["replay_rebased"] += 1
        for i in rep_by.get(k, []):
            r = replay[i]
            if str(r["d"]) < d1 and r.get(nav) is not None:
                replay[i] = {**r, nav: round(float(r[nav]) * f, 10)}
        # 12-10(S-991):这个 key 本轮没有前向行要写(全部已冻结)时,不能往 fwd 里放一个空列表 ——
        # lock_rows 接着对 fwd 的每一项取 todo[0],空列表就是 IndexError,整轮什么都不写。
        # 每天 00:00 UTC 到昨天的收盘入库之间,截止日刚好追上表里最新的一天,落在这段时间里的那一轮就是这个形状。
        if todo:
            fwd[k] = [({**r, nav: round(float(r[nav]) * f, 10)} if str(r["d"]) < d1 and r.get(nav) is not None else r) for r in todo]
    return replay


async def write_locked(table: str, rows: list[dict], *, key: Optional[str], on_conflict: str,
                       nav: Optional[str] = "nav", ret: Optional[str] = "ret", day_level: bool = False,
                       has_inception: bool = True, today: Optional[date] = None,
                       chunk: int = 2000) -> dict[str, Any]:
    """读表里已有的前向行 → lock_rows → 分块 upsert。返回 {ok, written, why?, lock: 统计}。读不到就不写(读不到 ≠ 没有)。"""
    from src.api.store import supabase_upsert_table
    from src.data.style.header import _read_all
    today = today or datetime.now(timezone.utc).date()
    fwd = [r for r in rows if is_forward(r)]
    stored: list[dict] = []
    if fwd:
        start = min(str(r["d"]) for r in fwd)
        cols = (["d"] + ([key] if key else []) + ([nav] if nav else []) + ([ret] if nav and ret else [])
                + (["inception"] if has_inception else []))
        try:
            stored = await _read_all(table, {"select": ",".join(cols), "d": f"gte.{start}"})
        except Exception as e:  # noqa: BLE001 — 读不到已有行就不知道哪些冻结了:不写,报出来
            return {"ok": False, "written": 0, "why": f"读 {table} 已有前向行失败:{type(e).__name__}: {e}"}
    out, st = lock_rows(rows, stored, key, today, nav=nav, ret=ret, day_level=day_level)
    for i in range(0, len(out), chunk):
        res = await supabase_upsert_table(table, out[i:i + chunk], on_conflict=on_conflict)
        if not res.ok:
            return {"ok": False, "written": i, "why": res.why, "lock": st}
    return {"ok": True, "written": len(out), "lock": st}
