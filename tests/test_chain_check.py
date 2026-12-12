"""账本连续性的常设检查(S-979):回执的形状、「读不到不是通过」、清单与迁移是同一份、循环接上了。"""
import asyncio
import random
import re
from pathlib import Path

from src.data.accounting import chain_check as cc

ROOT = Path(__file__).resolve().parents[1]
MIG = ROOT / "migrations" / "2026-12-09_nav_chain_breaks.sql"


def _row(i, rng):
    return {"tbl": rng.choice(cc.CHAIN_TABLES), "key": f"arm{rng.randint(0, 3)}", "d": f"2026-12-{rng.randint(1, 28):02d}",
            "kind": rng.choice(cc.KINDS), "nav": 1.0 + i / 100, "prev_nav": 1.0, "ret": 0.01, "cost": 0.0,
            "gap_bp": round(rng.uniform(-50, 50), 3), "prev_d": "2026-12-01"}


def test_property_the_receipt_is_ok_iff_there_is_nothing_to_report():
    """**性质**:ok ⇔ 函数回了 0 行。读不到(None / 不是 list)永远不 ok —— 未知不是健康。"""
    rng = random.Random(979)
    for bad in (None, {}, "x", 0, {"message": "permission denied"}):
        r = cc.summarize(bad, "2026-12-02")
        assert r["ok"] is False and r["n"] is None and "没查成" in r["why"], r
    assert cc.summarize([], "2026-12-02")["ok"] is True
    for _ in range(300):
        rows = [_row(i, rng) for i in range(rng.randint(1, 60))]
        r = cc.summarize(rows, "2026-12-02")
        assert r["ok"] is False and r["status"] == "error"
        assert r["n"] == len(rows) == sum(r["by_table"].values()) == sum(r["by_kind"].values())
        assert len(r["breaks"]) == min(len(rows), cc.MAX_LISTED)
        # 列出来的是**最近**的那些,且 why 里点名的那一处就是最近的一处
        ds = [b["d"] for b in r["breaks"]]
        assert ds == sorted(ds, reverse=True)
        assert ds[0] == max(x["d"] for x in rows) and ds[0] in r["why"]
        assert all(t in r["why"] for t in r["by_table"])


def test_the_table_list_and_the_migration_are_one_list():
    sql = MIG.read_text(encoding="utf-8")
    body = sql[sql.index("with u as ("):sql.index("), w as (")]
    in_sql = re.findall(r"from public\.(\w+)", body)
    assert sorted(in_sql) == sorted(cc.CHAIN_TABLES), (sorted(set(in_sql) ^ set(cc.CHAIN_TABLES)))
    assert len(in_sql) == len(set(in_sql))
    labels = re.findall(r"select '(\w+)'", body)
    assert labels == in_sql, "union 里每一行的标签必须就是它读的那张表"
    # 判据本身:三项相乘;只给服务端;不变量写在文件头
    assert "abs(nav - pnav * (1 + ret) * (1 - cost)) > p_tol * greatest(1, abs(nav))" in sql
    assert "from public, anon, authenticated" in sql and "to service_role" in sql


def test_run_once_asks_the_database_function_for_the_last_week(monkeypatch):
    import src.api.store as store
    seen = {}

    async def rpc(fn, payload=None):
        seen["fn"], seen["payload"] = fn, payload
        return [{"tbl": "multiplier_daily", "key": "m_v1|2026-10-01", "d": "2026-12-08", "kind": "chain",
                 "nav": 1.05, "prev_nav": 1.0, "ret": 0.02, "cost": 0, "gap_bp": 300.0, "prev_d": "2026-12-07"}]
    monkeypatch.setattr(store, "supabase_rpc", rpc)
    r = asyncio.run(cc.run_once(today="2026-12-09"))
    assert seen == {"fn": "nav_chain_breaks", "payload": {"p_since": "2026-12-02"}}
    assert r["ok"] is False and r["n"] == 1 and "multiplier_daily" in r["why"] and "300.0bp" in r["why"]

    async def rpc_none(fn, payload=None):
        return None
    monkeypatch.setattr(store, "supabase_rpc", rpc_none)
    assert asyncio.run(cc.run_once(today="2026-12-09"))["ok"] is False


def test_the_loop_is_scheduled_and_records_what_it_found():
    main = (ROOT / "src" / "api" / "main.py").read_text(encoding="utf-8")
    assert "async def _nav_chain_loop" in main and "chain_check import run_once" in main
    seg = main[main.index("async def _nav_chain_loop"):]
    seg = seg[:seg.index("@app.on_event")]
    assert "_record_loop_attempt" in seg and '"breaks"' in seg and "_beat(" in seg
    assert "_asyncio.create_task(_nav_chain_loop())" in main


def test_property_public_integrity_never_turns_an_unread_check_into_a_zero():
    """**性质**(证据面的「连续性」一段):① 没查成 ⇒ unavailable 且**没有任何计数字段**;② chain_breaks 恰好等于
    不是隔日记账的行数;隔日记账单列、不计入、也不隐藏;③ 对外文字里没有台账编号、没有结论句、没有买卖词。"""
    import json
    rng = random.Random(981)
    for bad in (None, {}, "x", {"message": "permission denied"}):
        r = cc.public_integrity(bad, "2026-12-09T12:00:00+00:00")
        assert r["status"] == "unavailable" and "chain_breaks" not in r and "records" not in r, r
    for _ in range(300):
        rows = [_row(i, rng) for i in range(rng.randint(0, 50))]
        r = cc.public_integrity(rows, "2026-12-09T12:00:00+00:00")
        n_gap = sum(1 for x in rows if x["kind"] == "day_gap")
        assert r["status"] == "ok" and r["chain_breaks"] == len(rows) - n_gap
        assert len(r["multi_day_marks"]) == min(n_gap, cc.MAX_LISTED) and len(r["breaks"]) == min(len(rows) - n_gap, cc.MAX_LISTED)
        assert all(set(m) == {"record", "key", "d", "prev_d"} for m in r["multi_day_marks"])
    clean = cc.public_integrity([], "2026-12-09T12:00:00+00:00")
    assert clean["chain_breaks"] == 0 and clean["records"] == len(cc.CHAIN_TABLES) and clean["checked_from"] == cc.PUBLIC_SINCE
    text = json.dumps(clean, ensure_ascii=False)
    import re as _re
    assert not _re.search(r"\bS-\d{2,4}\b|\bT-\d{2,4}\b", text), "对外文字不带台账 / 卡编号"
    assert not _re.search(r"(?i)\b(buy|sell|accumulate|avoid|reduce)\b", text)
    assert "/api/v1/proof/anchors/{d}" in clean["how_to_verify"], "外人自己核的入口"


def test_the_proof_surface_carries_the_integrity_section_and_survives_its_failure():
    src = (ROOT / "src" / "api" / "routers" / "ohlcv.py").read_text(encoding="utf-8")
    seg = src[src.index("async def proof_books"):src.index("# ── T-074 / S-522")]
    assert "load_public_integrity()" in seg and '"integrity": integrity' in seg
    assert seg.index("load_public_integrity()") < seg.index('integrity = {"status": "unavailable"'), "读不到只影响这一段"

