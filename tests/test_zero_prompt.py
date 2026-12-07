"""⓪ 提醒(S-971,12-07):系统的 ⓪ 读数与 Jazz 生效的判断对不上 ⇒ 一条带签名命令的提醒;对得上 ⇒ 不吵。
钉住 12-03 那一天:清单防守 + 形态 #1 触发 + 量子叙事暴增,而 Jazz 的 ⓪ 是到期后的系统默认 —— 三条都该发。"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.execution import zero_prompt as Z  # noqa: E402

D = dt.date(2026, 12, 3)
CK_DEFEND = {"as_of": "2026-11-29", "weight": 0.0, "note": "周线结构坏=True;稳定币30日=-0.0355"}
CK_HOLD = {"as_of": "2026-12-13", "weight": 1.0, "note": ""}
SHORT = {"id": 3, "state": "short", "conviction": 2, "battlefield": ["BTC", "ETH"], "expires_at": "2026-12-20T03:28:52+00:00"}


def _bars(last_close: float, last_low: float):
    rows = [{"d": (D - dt.timedelta(days=25 - i)).isoformat(), "high": 60000.0, "low": 58800.0, "close": 59000.0} for i in range(25)]
    rows.append({"d": D.isoformat(), "high": 59600.0, "low": last_low, "close": last_close})
    return rows


def _inputs():
    panel = {"2026-12-02": {"dist_200": -0.25, "stable_supply_30d": -0.033}}                 # 3 天内最新
    funding = {c: [{"funding_time": f"{(D - dt.timedelta(days=k)).isoformat()}T08:00:00+00:00", "funding_rate": 0.00004}
                   for k in range(7)] for c in ("BTC", "ETH")}
    bars = {"BTC": _bars(52853.0, 50855.0), "ETH": _bars(59000.0, 58900.0)}                  # ETH 没破
    return bars, panel, funding


def test_the_12_03_day_prompts_checklist_trigger_and_narrative_when_the_call_is_the_default():
    assert Z.checklist_prompt(CK_DEFEND, None)["kind"] == "checklist_diverge"
    p = Z.checklist_prompt(CK_DEFEND, None)["text"]
    assert "防守" in p and "清单当默认" in p and "regime_call.py short --battlefield BTC,ETH" in p and "regime_call.py on" in p
    q = Z.checklist_prompt(CK_DEFEND, {"id": 4, "state": "on"})["text"]
    assert "优先于清单" in q and "regime_call.py off" in q and "regime_call.py flat" in q
    bars, panel, funding = _inputs()
    (t,) = Z.trigger_prompts(D, bars, panel, funding, None)
    assert t["key"] == "BTC" and "52853" in t["text"] and "short --battlefield BTC " in t["text"] and "不追" in t["text"]
    (n,) = Z.narrative_prompts([{"d": "2026-12-03", "theme": "quantum", "kind": "cause", "n": 43, "z": 9.6, "surge": True},
                                {"d": "2026-12-03", "theme": "price_crash", "kind": "reflection", "n": 31, "z": 6.6, "surge": True}])
    assert n["key"] == "quantum" and "S-970" in n["text"]


def test_no_noise_when_the_call_already_matches():
    bars, panel, funding = _inputs()
    assert Z.checklist_prompt(CK_DEFEND, SHORT) is None and Z.checklist_prompt(CK_DEFEND, {**SHORT, "state": "off"}) is None
    assert Z.trigger_prompts(D, bars, panel, funding, SHORT) == []                            # BTC 已在空单名单里
    assert Z.trigger_prompts(D, bars, {"2026-12-02": {"dist_200": 0.1, "stable_supply_30d": -0.03}}, funding, None) == []
    back = Z.checklist_prompt(CK_HOLD, SHORT)
    assert back and "回到持有" in back["text"] and "regime_call.py on" in back["text"]
    assert Z.checklist_prompt(CK_HOLD, None) is None


def test_expiry_reminder_carries_the_renewal_command():
    now = dt.datetime(2026, 12, 18, 12, tzinfo=dt.timezone.utc)
    e = Z.expiry_prompt(SHORT, now)
    assert e and "short --battlefield BTC,ETH --conviction 2 --days 14" in e["text"]
    assert Z.expiry_prompt(SHORT, dt.datetime(2026, 12, 10, tzinfo=dt.timezone.utc)) is None
    assert Z.expiry_prompt(None, now) is None


def test_dedupe_sends_each_event_once_and_weekly_for_the_checklist():
    ps = [{"kind": "checklist_diverge", "key": "2026-11-29", "text": "x"}, {"kind": "t370_trigger", "key": "BTC", "text": "y"}]
    first = Z.fresh(ps, D, set())
    assert len(first) == 2
    sent = {("-", "checklist_diverge", "2026-11-29"), ("2026-12-03", "t370_trigger", "BTC")}
    assert Z.fresh(ps, D, sent) == []
    assert [p["kind"] for p in Z.fresh(ps, D + dt.timedelta(days=1), sent)] == ["t370_trigger"]   # 同一周日的清单不再发
    assert set(first[0]) - {"_dedupe_d"} <= set(Z.WRITES_COLUMNS[Z.TABLE]) | {"text"}


def test_wired_before_the_decision_record_and_never_touches_money():
    main = (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    seg = main[main.index("async def _decision_record_loop"):main.index("async def _start_decision_record_loop")]
    assert seg.index("zero_prompt import run_once") < seg.index("decision_record import run_once")
    src = (ROOT / "src/data/execution/zero_prompt.py").read_text(encoding="utf-8")
    for banned in ("supabase_insert_table(\"regime_calls\"", "post_call", "order_perp", "j_tickets\", ["):
        assert banned not in src
