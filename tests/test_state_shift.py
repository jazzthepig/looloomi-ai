"""状态跳档(台账 S-974)—— 高维场移动得多快、哪几维在动。

守:① 场 = 融合表的 53 个键,因 / 反射的分法就是登记的那一份(改一个键 = 新登记,这里会红);② 只用当天及以前的数据(改未来
的值,过去的读数一位不动);③ 一次大移动会被说成「剧烈」并记一条换档事件,读不到不被说成「平静」;④ 过线事件(200 日线
那条只是红旗);⑤ 首轮整段记 replay、之后只写新的一天且记 forward、最新一天键不够就等到 d + 1 12:00 UTC;⑥ ⓪ 案卷与
/today 的读法;⑦ 文字里没有交易指令式的词;⑧ 迁移、接口、循环都接上了。
"""
from __future__ import annotations

import datetime as dt
import pathlib
import random
import re

from src.data.state import state_shift as ss

ROOT = pathlib.Path(__file__).resolve().parents[1]

#: S-974 登记的因子空间(台账 2026-12-07 16:25 UTC),逐字照抄 —— 改分法要先改登记
REGISTERED_CAUSE = {
    "chain:dex_to_total_vol", "channel:rwa_30d", "channel:tokenized_30d", "funding_7d_ann_binance", "macro:epu", "macro:gpr",
    "macro:gpr_act", "macro:gpr_threat", "pol:conflict", "pol:sanctions", "pol:trade_war", "pos:alt_crowd_median_ln",
    "pos:alt_smart_minus_crowd_median", "pos:alt_taker_median_ln", "pos:btc_crowd_ln", "pos:btc_smart_minus_crowd",
    "pos:btc_top_pos_ln", "stable_supply_30d", "stable:DAI_30d", "stable:USDC_30d", "stable:USDT_30d", "stablechain:arbitrum_30d",
    "stablechain:bsc_30d", "stablechain:ethereum_30d", "stablechain:solana_30d", "stablechain:tron_30d", "taker_buy_share_30d",
    "venue:coinbase_share_spot30", "venue:korea_share_spot30"}


def _rows(n: int = 900, seed: int = 7, start: str = "2023-01-01", jolt_at: int | None = None, drop: dict | None = None):
    rnd = random.Random(seed)
    level = {k: rnd.uniform(-1, 1) for k in ss.KEYS}
    day0 = dt.date.fromisoformat(start)
    out = []
    for i in range(n):
        for k in ss.KEYS:
            level[k] += rnd.gauss(0, 0.05)
            if jolt_at is not None and i == jolt_at:
                level[k] += 1.5 * (1 if rnd.random() < 0.5 else -1)
        f = dict(level)
        if drop and i in drop:
            for k in drop[i]:
                f.pop(k, None)
        out.append({"d": (day0 + dt.timedelta(days=i)).isoformat(), "f": f})
    return out


# ── ① 场与分法 ─────────────────────────────────────────────────────────────────────────────────────────

def test_the_field_is_the_registered_53_keys_split_as_registered():
    from src.data.state.fused_knn import KEYS as fused
    assert ss.KEYS == tuple(k for k in fused if not k.startswith("cycle:")) and len(ss.KEYS) == 53
    assert set(ss.CAUSE) == REGISTERED_CAUSE and len(ss.CAUSE) == 29
    assert ss.REFLECT == frozenset(ss.KEYS) - REGISTERED_CAUSE and len(ss.REFLECT) == 24
    assert set(ss.LABEL) == set(ss.KEYS), "每个键都有中英文名(动得最多的维度要能读)"
    assert (ss.H, ss.MIN_HIST, ss.ZCAP, ss.MIN_SHARE, ss.JOLT, ss.MOVING) == ((1, 5, 20), 365, 8.0, 0.7, 0.95, 0.80)


# ── ② 只用当天及以前 ───────────────────────────────────────────────────────────────────────────────────

def test_changing_the_future_never_moves_a_past_reading():
    base = _rows(900)
    a = ss.shift_series(base)
    later = [dict(r, f=dict(r["f"])) for r in base]
    for r in later[850:]:
        for k in r["f"]:
            r["f"][k] += 50.0
    b = ss.shift_series(later)
    for x, y in zip(a[:850], b[:850]):
        assert (x["d"], x["p5"], x["pc5"], x["pr5"], x["speeds"]) == (y["d"], y["p5"], y["pc5"], y["pr5"], y["speeds"])
    assert a[-1]["speeds"] != b[-1]["speeds"]


def test_the_first_readings_wait_for_a_year_of_history():
    s = ss.shift_series(_rows(800))
    first_v = next(i for i, r in enumerate(s) if r["v5"] is not None)
    first_p = next(i for i, r in enumerate(s) if r["p5"] is not None)
    assert first_v >= 365 and first_p >= first_v + 365


# ── ③ 剧烈、换档、读不到 ───────────────────────────────────────────────────────────────────────────────

def test_a_big_move_reads_as_a_jolt_and_logs_a_state_change():
    s = ss.shift_series(_rows(900, jolt_at=860))
    day = s[860]
    assert day["state"] == "jolt" and day["p5"] >= 0.95
    assert any(e["kind"] == "state" and e["space"] == "all" and e["to"] == "jolt" for e in day["events"])
    assert len(day["movers"]) == ss.TOP_N and all(m["en"] and m["zh"] and m["kind"] in ("cause", "reflection")
                                                   for m in day["movers"])
    assert max(abs(m["z"]) for m in day["movers"]) >= 3
    calm = [r["state"] for r in s[760:850] if r["state"]]
    assert calm.count("jolt") <= 0.1 * len(calm), "噪声里不该天天剧烈"


def test_an_unreadable_day_is_not_called_calm_and_breaks_no_streak():
    keys = list(ss.KEYS)
    s = ss.shift_series(_rows(900, drop={880: keys[:30]}))
    gap = s[880]
    assert gap["state"] is None and gap["p5"] is None
    assert not [e for e in gap["events"] if e["kind"] == "state"]
    assert not [e for e in s[881]["events"] if e["kind"] == "state"], "读不到之后的那天不算一次换档"


# ── ④ 过线 ────────────────────────────────────────────────────────────────────────────────────────────

def test_line_crossings_are_logged_and_the_200_day_one_is_a_warning():
    rows = _rows(400)
    rows[300]["f"]["funding_7d_ann_binance"], rows[301]["f"]["funding_7d_ann_binance"] = 0.04, -0.01
    rows[300]["f"]["dist_200"], rows[301]["f"]["dist_200"] = 0.02, -0.03
    s = ss.shift_series(rows)
    ev = {e["key"]: e for e in s[301]["events"] if e["kind"] == "crossing"}
    assert ev["funding_7d_ann_binance"]["side"] == "below" and ev["funding_7d_ann_binance"]["cause"] is True
    assert ev["dist_200"]["cause"] is False and "warning" in ev["dist_200"]["en"] and "风险提示" in ev["dist_200"]["zh"]


# ── ⑤ 写什么、什么时候写 ───────────────────────────────────────────────────────────────────────────────

def test_first_run_backfills_as_replay_then_one_forward_day_at_a_time():
    s = ss.shift_series(_rows(900))
    last = dt.date.fromisoformat(s[-1]["d"])
    now = dt.datetime.combine(last + dt.timedelta(days=1), dt.time(2), tzinfo=dt.timezone.utc)
    rows, why = ss.rows_to_write(s, None, now)
    assert why is None and rows and {r["basis"] for r in rows} == {"replay"} and rows[-1]["d"] == s[-1]["d"]
    assert set(rows[0]) == set(ss.WRITES_COLUMNS[ss.TABLE])
    rows2, _ = ss.rows_to_write(s, s[-2]["d"], now)
    assert [r["d"] for r in rows2] == [s[-1]["d"]] and rows2[0]["basis"] == "forward"
    late = now + dt.timedelta(days=3)
    assert ss.rows_to_write(s, s[-2]["d"], late)[0][0]["basis"] == "replay", "晚了 36 小时以上写的,不是当时的读数"
    assert ss.rows_to_write(s, s[-1]["d"], now) == ([], None)


def test_a_thin_latest_day_waits_until_noon_of_the_next_day():
    keys = list(ss.KEYS)
    s = ss.shift_series(_rows(900, drop={899: keys[:8]}))
    last = dt.date.fromisoformat(s[-1]["d"])
    early = dt.datetime.combine(last + dt.timedelta(days=1), dt.time(3), tzinfo=dt.timezone.utc)
    rows, why = ss.rows_to_write(s, s[-2]["d"], early)
    assert rows == [] and why and "12:00" in why
    after = dt.datetime.combine(last + dt.timedelta(days=1), dt.time(12, 30), tzinfo=dt.timezone.utc)
    rows, why = ss.rows_to_write(s, s[-2]["d"], after)
    assert [r["d"] for r in rows] == [s[-1]["d"]] and why is None


# ── ⑥ 读法 ────────────────────────────────────────────────────────────────────────────────────────────

def test_the_case_block_reads_the_latest_day_and_the_week():
    s = ss.shift_series(_rows(900, jolt_at=896))
    tab = [{k: r.get(k) for k in ("d", "state", "cause_state", "reflect_state", "p5", "pc5", "pr5", "speeds", "movers", "events")}
           | {"basis": "forward"} for r in s[-9:]]
    today = dt.date.fromisoformat(s[-1]["d"]) + dt.timedelta(days=1)
    blk = ss.case_block(tab, today)
    assert blk["state"] == s[-1]["state"] and blk["pct"]["5d"] == s[-1]["p5"] and blk["basis"] == "forward"
    assert any(e["d"] == s[896]["d"] and e["kind"] == "state" for e in blk["events_7d"])
    assert "not a forecast" in blk["note"]
    assert ss.case_block(tab, today + dt.timedelta(days=5))["state"] is None, "停了几天 ⇒ 读不到,不拿旧的顶"
    assert ss.case_block([], today)["state"] is None


def test_today_carries_the_movement_tile_or_nothing():
    from src.data.execution.today_view import zero_section
    mv = {"state": "jolt", "d": "2026-12-05", "pct": {"5d": 0.991}, "cause": {"pct_5d": 0.62}, "reflection": {"pct_5d": 0.998},
          "movers": [{"en": "Momentum, 20 days", "zh": "20 日动量", "z": -5.1, "kind": "reflection", "key": "mom_20"}] * 4}
    z = zero_section({"movement": mv}, None, {})
    assert z["movement"]["state"] == "jolt" and z["movement"]["pct_5d"] == 0.991 and len(z["movement"]["movers"]) == 3
    assert "key" not in z["movement"]["movers"][0]
    assert zero_section({"movement": {"state": None}}, None, {})["movement"] is None


# ── ⑦ 文字 ────────────────────────────────────────────────────────────────────────────────────────────

def test_no_transactional_wording_in_what_this_says():
    from tests.test_compliance_language import _FORBIDDEN
    texts = [t for pair in ss.LABEL.values() for t in pair]
    texts += [t for _, a, b in ss.CROSSINGS.values() for t in (*a, *b)]
    texts += [t for pair in list(ss.STATE_WORDS.values()) + list(ss.SPACE_WORDS.values()) for t in pair]
    texts.append(ss.case_block([], dt.date(2026, 12, 7))["note"])
    bad = [t for t in texts if _FORBIDDEN.search(t)]
    assert not bad, bad


# ── ⑧ 接线 ────────────────────────────────────────────────────────────────────────────────────────────

def test_migration_interface_and_loop_are_wired():
    sql = (ROOT / "migrations/2026-12-07_state_shift.sql").read_text(encoding="utf-8")
    for col in ss.WRITES_COLUMNS[ss.TABLE]:
        assert re.search(rf"^\s+{col}\s", sql, re.M), col
    assert "enable row level security" in sql and "revoke all on public.state_shift_daily from anon, authenticated" in sql
    agent = (ROOT / "src/api/routers/agent.py").read_text(encoding="utf-8")
    i = agent.index('@router.get("/api/v1/state/shifts")')
    assert "require_internal_token" not in agent[i:i + 2500].split("\n\n\n")[0], "公开的读数"
    main = (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    assert "async def _state_shift_loop" in main and "_iteration_result(\"_state_shift_loop\"" in main
    l0 = (ROOT / "src/data/state/layer0_case.py").read_text(encoding="utf-8")
    assert "case_block as _shift_block" in l0 and 'out["missing"].append("movement")' in l0
