"""⓪ 案卷的叙事维(12-06;起因:PQC 叙事 12-03 / 04 发酵,新闻流抓到 43 条标题,没有一层把它变成读数)。
守:按主题计数、同标题一天只算一次;z 只看此前的日子(不看未来)、基线只用新闻源换过之后的日子;基线不够 ⇒ 不给 z;
公开的案卷段不带标题原文;因 / 反射分开标。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.state import narrative_surge as N  # noqa: E402


def _rows(day: str, titles: list[str]) -> list[dict]:
    return [{"ts": f"{day}T10:00:00+00:00", "title": t} for t in titles]


def _history(quantum_on_last: int = 40):
    rows = []
    for i in range(12):
        d = f"2026-11-{21 + i:02d}" if 21 + i <= 30 else f"2026-12-{21 + i - 30:02d}"
        rows += _rows(d, [f"market note {d} {k}" for k in range(50)] + ([f"Quantum computing and bitcoin {d}"] if i % 3 == 0 else []))
    rows += _rows("2026-12-03", [f"note {k}" for k in range(60)] + [f"NSA post-quantum push {k}" for k in range(quantum_on_last)]
                  + ["Bitcoin plunges 10%"] * 3)
    return rows


def test_counts_dedupe_titles_and_tag_cause_vs_reflection():
    c = N.daily_counts(_rows("2026-12-03", ["Bitcoin plunges 10%!", "bitcoin PLUNGES 10%", "PQC warning from NSA"]))
    day = c["2026-12-03"]
    assert day["total"] == 2 and day["n"]["price_crash"] == 1 and day["n"]["quantum"] == 1
    assert N.THEMES["quantum"][0] == "cause" and N.THEMES["price_crash"][0] == "reflection"


def test_z_uses_only_prior_days_after_the_source_break_and_flags_the_surge():
    c = N.daily_counts(_history())
    rs = {r["theme"]: r for r in N.readings(c, "2026-12-03")}
    q = rs["quantum"]
    assert q["baseline_days"] == 12 and q["z"] > N.Z_SURGE and q["surge"] and q["kind"] == "cause"
    assert not rs["price_crash"]["surge"]                       # 3 条 < MIN_N
    early = {r["theme"]: r for r in N.readings(c, "2026-11-25")}
    assert early["quantum"]["z"] is None and not early["quantum"]["surge"]   # 基线不到 10 天 ⇒ 不给 z
    c2 = N.daily_counts(_history() + _rows("2026-11-10", ["Quantum quantum"] * 1))
    assert N.readings(c2, "2026-12-03")[0]["baseline_days"] == 12           # 换源之前的日子不进基线
    assert N.readings(c, "2026-12-09") == []                                 # 那天没有标题 ⇒ 不写


def test_case_block_is_public_safe_and_labels_the_state():
    c = N.daily_counts(_history())
    rows = N.readings(c, "2026-12-03")
    b = N.case_block(rows)
    assert b["state"] == "cause_surge" and b["surging"][0]["theme"] == "quantum"
    assert all("titles" not in s for s in b["surging"]) and "titles" not in str(b["themes"])
    assert N.case_block([])["state"] is None
    assert set(rows[0]) <= set(N.WRITES_COLUMNS[N.TABLE])


def test_wired_into_the_decision_loop_and_the_case_file():
    main = (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    seg = main[main.index("async def _decision_record_loop"):main.index("async def _start_decision_record_loop")]
    assert seg.index("narrative_surge import run_once") < seg.index("decision_record import run_once")
    assert "narrative_surge import TABLE" in (ROOT / "src/data/state/layer0_case.py").read_text(encoding="utf-8")
    assert (ROOT / "migrations/2026-12-06_narrative_surge.sql").exists()
