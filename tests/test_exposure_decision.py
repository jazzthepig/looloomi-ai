"""③ 每日决定(11-03,S-709):桶、前向收益不偷看、基率向无条件收缩、分歧标记、情景条目、合规文案、一轮 run_once。"""
from __future__ import annotations

import asyncio
import datetime as dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.execution import exposure_decision as x  # noqa: E402


def _state(mom, **shares):
    s = {"mom_200": mom}
    for r in x.REGIMES:
        s[f"regime_share_30d:{r}"] = shares.get(r, 0.0)
    return s


def test_bucket_is_trend_sign_times_dominant_regime():
    assert x.bucket_of(_state(0.04, RISK_ON=0.2, TIGHTENING=0.8)) == "up|TIGHTENING"
    assert x.bucket_of(_state(-0.1, RISK_OFF=0.5, RISK_ON=0.5)) in ("down|RISK_ON", "down|RISK_OFF")
    assert x.bucket_of({}) == "unknown"


def test_forward_returns_use_calendar_days_and_never_the_future():
    closes = {"2026-01-01": 100.0, "2026-01-31": 110.0, "2026-02-15": 90.0}
    fwd = x.forward_returns(closes)
    assert list(fwd) == ["2026-01-01"] and abs(fwd["2026-01-01"] - 0.10) < 1e-9, "只有 d+30 那天有收盘的 d 才算"


def test_base_rates_shrink_small_buckets_toward_unconditional():
    buckets, fwd = {}, {}
    i = 0

    def add(bk, n, pd, pf):
        nonlocal i
        for j in range(n):
            d = f"d{i}"
            i += 1
            fwd[d] = -0.2 if j < n * pd else (0.0 if j < n * (pd + pf) else 0.2)
            buckets[d] = bk
    add("up|RISK_ON", 2000, 0.2, 0.5)
    add("down|TIGHTENING", 70, 0.0, 0.56)
    p, n, used = x.base_rates(buckets, fwd, "down|TIGHTENING")
    assert used == "down|TIGHTENING" and n == 70 and 0.1 < p["down"] < 0.2, "70 个重叠日 ≈ 2 段,P(跌) 不能是 0"
    assert abs(sum(p.values()) - 1) < 0.01
    p2, n2, used2 = x.base_rates(buckets, fwd, "up|RISK_OFF")
    assert used2 == "all" and n2 == 2070 and abs(p2["down"] - 0.2) < 0.02, "没见过的桶 ⇒ 无条件"


def test_flag_only_when_rule_and_base_rates_disagree():
    assert x.flag_for(1.0, {"down": 0.45, "flat": 0.4, "up": 0.15}).startswith("规则与基率分歧")
    assert x.flag_for(0.0, {"down": 0.1, "flat": 0.4, "up": 0.5}).startswith("规则与基率分歧")
    assert x.flag_for(1.0, {"down": 0.2, "flat": 0.5, "up": 0.3}) is None
    assert x.flag_for(None, {"down": 0.2, "flat": 0.5, "up": 0.3}) is not None


def test_scenario_entries_and_rationale_are_machine_checkable_and_compliant():
    es = x.scenario_entries("2026-11-02", 100000.0, {"down": 0.2, "flat": 0.5, "up": 0.3})
    assert [e["id"] for e in es] == ["X-2026-11-02-down", "X-2026-11-02-flat", "X-2026-11-02-up"]
    assert es[0]["op"] == "lt" and es[0]["hi"] == 90000.0 and es[2]["op"] == "gt" and es[2]["lo"] == 110000.0
    assert all(e["horizon_d"] == "2026-12-02" and e["variable"] == "close:BTC" for e in es)
    from src.data.evaluation.scenario_ledger import validate
    assert all(not validate({**e, "author": x.AUTHOR}, dt.date(2026, 11, 3)) for e in es)
    txt = x.rationale("2026-11-02", 0.0, "down|TIGHTENING", {"down": 0.13, "flat": 0.52, "up": 0.35}, 70, "down|TIGHTENING",
                      {"mom_200": 0.044, "funding_7d_ann": 0.08, "oi_chg_30d": -0.12, "breadth_above_ma50": 0.0, "liq_sell_5pct": 0.0,
                       "liq_buy_15pct": 1.7, "events_7d": {"delisting": 3}}, None)
    assert "敞口 0%" in txt and "13%" in txt and "涨 15% 被迫买入 1.7 倍" in txt and "delisting 3" in txt and "+4.4%" in txt
    assert not re.search(r"\b(buy|sell|accumulate|avoid|reduce)\b", txt, re.I)
    assert "不是对任何人的建议" in x.post_text({"d": "2026-11-02", "rationale": txt})


def test_run_once_writes_row_scenarios_and_posts(monkeypatch):
    import src.api.notify as notify
    import src.api.store as store
    import src.data.style.header as hdr
    import src.data.execution.host_plan as hp
    import src.data.ops.news_feed as nf
    import src.data.evaluation.scenario_ledger as sl
    up, sent, subs = [], [], []
    now = dt.datetime(2026, 11, 3, 5, 0, tzinfo=dt.timezone.utc)

    async def hist():
        buckets = {f"2025-{m:02d}-{dd:02d}": "down|TIGHTENING" for m in range(1, 13) for dd in range(1, 29)}
        closes = {}
        base = dt.date(2025, 1, 1)
        for i in range(400):
            closes[(base + dt.timedelta(days=i)).isoformat()] = 100.0 + (i % 7)
        closes["2026-11-02"] = 100.0
        return buckets, closes

    async def today(d):
        return _state(-0.05, TIGHTENING=1.0, **{"dist_200": -0.07, "funding_7d_ann": 0.08, "oi_chg_30d": -0.12, "breadth_above_ma50": 0.0})

    async def read_all(t, params):
        if t == x.TABLE:
            return []
        if t == "multiplier_daily":
            return [{"m": 0.5}]
        if t == "events":
            return [{"kind": "delisting"}]
        raise AssertionError(t)

    async def plan(asof):
        return {"ok": True, "targets": {"BTC": 0.0, "ETH": 0.0}}

    async def submit(entries, author, now=None):
        subs.append((author, [e["id"] for e in entries]))
        return {"ok": True, "written": 3, "ids": [e["id"] for e in entries]}

    async def ups(t, rows, on_conflict):
        up.extend(rows)
        return True

    async def chat():
        return "-100", "redis"

    async def tg(text, chat_id=None, parse_mode=None, disable_preview=True):
        sent.append(text)
        return True

    async def liq():
        return {"sell_5pct": 0.0, "buy_15pct": 1.7}
    monkeypatch.setattr(x, "_history", hist)
    monkeypatch.setattr(x, "_today_state", today)
    monkeypatch.setattr(x, "_liq_shock", liq)
    monkeypatch.setattr(hdr, "_read_all", read_all)
    monkeypatch.setattr(hp, "plan_core", plan)
    monkeypatch.setattr(sl, "submit", submit)
    monkeypatch.setattr(store, "supabase_upsert_table", ups)
    monkeypatch.setattr(nf, "resolve_feed_chat", chat)
    monkeypatch.setattr(notify, "notify_telegram", tg)
    monkeypatch.setattr(notify, "telegram_configured", lambda: True)
    r = asyncio.run(x.run_once(now))
    assert r["ok"] and r["d"] == "2026-11-02" and r["exposure"] == 0.0 and r["scenarios"] == 3 and r["posted"]
    assert subs[0][0] == x.AUTHOR and up[0]["mult_m"] == 0.5 and up[0]["inputs"]["events_7d"] == {"delisting": 1}
    assert up[0]["inputs"]["liq_buy_15pct"] == 1.7 and "③ 每日决定" in sent[0]
    assert up[0]["inputs"]["bucket_today"] == "down|TIGHTENING" and abs(sum(up[0]["inputs"]["probs_uncond"].values()) - 1) < 0.01


def test_wiring():
    assert "_exposure_decision_loop" in (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    mig = (ROOT / "migrations/2026-11-03_exposure_decision.sql").read_text(encoding="utf-8")
    for col in x.WRITES_COLUMNS[x.TABLE]:
        assert col in mig, col


def test_knn_rates_shrink_by_independent_segments_and_fall_back_when_thin():
    import random
    random.seed(1)
    vectors, fwd = {}, {}
    base = dt.date(2020, 1, 1)
    for i in range(2000):
        d = (base + dt.timedelta(days=i)).isoformat()
        v = [random.gauss(0, 1) for _ in range(4)]
        vectors[d] = v
        fwd[d] = -0.2 if v[0] > 1.0 else (0.2 if v[0] < -1.0 else 0.0)
    p, k, segs = x.knn_rates(vectors, fwd, [1.5, 0, 0, 0])
    assert k == 150 and segs >= 10 and p["down"] > 0.4 > p["up"], "近邻都在 v0 高的那边 ⇒ P(跌) 明显高于无条件"
    assert abs(sum(p.values()) - 1) < 0.01
    p2, k2, s2 = x.knn_rates(dict(list(vectors.items())[:50]), fwd, [1.5, 0, 0, 0])
    assert k2 == 0 and abs(p2["down"] - 0.155) < 0.05, "样本不够 ⇒ 无条件"
    p3, k3, _ = x.knn_rates(vectors, fwd, [1.5, 0])
    assert k3 == 0, "维度不一致 ⇒ 不当近邻"
    es = x.scenario_entries("2026-11-02", 100000.0, p, prefix="K")
    assert es[0]["id"] == "K-2026-11-02-down" and "近邻臂" in es[0]["scenario"]
    txt = x.rationale("2026-11-02", 0.0, "all", {"down": 0.22, "flat": 0.45, "up": 0.33}, 3334, "all",
                      {"mom_200": 0.04, "probs_knn": p, "knn_segments": segs}, None)
    # 12-11(H):近邻基率照算、照记,但不印进贴文 —— 回放里它在方向上没有超出历史基率(S-1001 / S-1003)。
    assert "近邻基率" not in txt and "近邻" not in txt and "历史基率" in txt and "各记各的分" in txt


def test_knn_uses_the_latest_vector_within_three_days(monkeypatch):
    """11-04 实测:d 的状态向量 d+1 08:00 才有,决定 02:00 发 ⇒ 近邻臂一直是空。用 ≤ d 最近 3 天内的那条,并记下用了哪天。"""
    import src.api.notify as notify
    import src.api.store as store
    import src.data.style.header as hdr
    import src.data.execution.host_plan as hp
    import src.data.ops.news_feed as nf
    import src.data.evaluation.scenario_ledger as sl
    up, subs = [], []
    now = dt.datetime(2026, 11, 4, 2, 0, tzinfo=dt.timezone.utc)
    base = dt.date(2025, 1, 1)
    closes = {(base + dt.timedelta(days=i)).isoformat(): 100.0 + (i % 9) for i in range(680)}
    closes["2026-11-03"] = 100.0
    vectors = {(base + dt.timedelta(days=i)).isoformat(): [float(i % 5), 1.0] for i in range(600)}
    vectors["2026-11-02"] = [2.0, 1.0]                     # d−1 有,d 没有

    async def hist():
        return {k: "x" for k in closes}, closes

    async def vecs():
        return vectors

    async def today(d):
        return _state(-0.05, TIGHTENING=1.0)

    async def read_all(t, params):
        return [] if t in (x.TABLE, "events") else [{"m": 0.5}]

    async def plan(asof):
        return {"ok": True, "targets": {"BTC": 0.0, "ETH": 0.0}}

    async def submit(entries, author, now=None):
        subs.append(author)
        return {"ok": True, "written": 3, "ids": [e["id"] for e in entries]}

    async def ups(t, rows, on_conflict):
        up.extend(rows)
        return True

    async def chat():
        return "", "dry"

    async def liq():
        return {"sell_5pct": None, "buy_15pct": None}
    monkeypatch.setattr(x, "_history", hist)
    monkeypatch.setattr(x, "_vectors", vecs)
    monkeypatch.setattr(x, "_today_state", today)
    monkeypatch.setattr(x, "_liq_shock", liq)
    monkeypatch.setattr(hdr, "_read_all", read_all)
    monkeypatch.setattr(hp, "plan_core", plan)
    monkeypatch.setattr(sl, "submit", submit)
    monkeypatch.setattr(store, "supabase_upsert_table", ups)
    monkeypatch.setattr(nf, "resolve_feed_chat", chat)
    monkeypatch.setattr(notify, "telegram_configured", lambda: False)
    r = asyncio.run(x.run_once(now))
    assert r["ok"] and up[0]["inputs"]["knn_vector_d"] == "2026-11-02" and up[0]["inputs"]["probs_knn"] and x.AUTHOR_KNN in subs


def test_pgvector_string_is_parsed():
    """11-06:pgvector 经 PostgREST 是字符串;按列表逐个 float 会在 '[' 上抛错,近邻臂三天 knn_n = 0。"""
    from src.data.execution import exposure_decision as ed
    assert ed.parse_vec("[0.28559154,0.479505,-0.9392035]") == [0.2856, 0.4795, -0.9392]
    assert ed.parse_vec([1, 2]) == [1.0, 2.0] and ed.parse_vec("not a vector") == [] and ed.parse_vec(None) == []


def test_joint_model_z_is_described_not_ruled():
    """Jazz 11-06「yes」:S-741 的 z 进 ③ 的描述;不改敞口、不进规则。"""
    from src.data.execution import exposure_decision as ed
    probs = {"down": 0.2, "flat": 0.5, "up": 0.3}
    base = {"mom_200": 0.05, "funding_7d_ann": 0.1, "oi_chg_30d": 0.0, "breadth_above_ma50": 0.4}
    t = ed.rationale("2026-11-05", 0.0, "down|RISK_OFF", probs, 100, "bucket", {**base, "joint_z": -0.2, "joint_d": "2026-11-05"}, None)
    assert "z = -0.20" in t and "不进规则" in t and "未过" in t, "证据状态要跟着数字一起说"
    assert "联合模型" not in ed.rationale("2026-11-05", 0.0, "down|RISK_OFF", probs, 100, "bucket", base, None)
    import inspect
    assert "joint" not in inspect.getsource(ed.rule_exposure) and "joint" not in inspect.getsource(ed.flag_for), "z 不进规则 / 分歧标记"


def test_the_daily_decision_names_the_rule_that_sets_real_money():
    """12-07 第 5 步开:日报 / feed 的那句「③ 加密腿敞口」要写风险台,不能还写 X1V。"""
    from src.data.execution import exposure_decision as ED
    t = ED.rationale("2026-12-08", 0.0, "down|RISK_OFF", {"down": 0.4, "flat": 0.4, "up": 0.2}, 100, "bucket",
                     {"rule_name": "中心风险台(第 5 步;没有生效判断时清单当默认)"}, None)
    assert "中心风险台" in t and "X1V" not in t
    assert "X1V 趋势规则" in ED.rationale("2026-12-08", 1.0, "up|RISK_ON", {"down": 0.2, "flat": 0.5, "up": 0.3}, 0, "all", {}, None)



def test_the_legacy_arm_keeps_its_ruler_when_funding_enters_the_table():
    """12-11(G):资金费进了状态向量,旧近邻臂读到的向量在那两位上仍是 0 —— 它的前向记录不换尺。"""
    from src.data.vector.market_state import DIMS
    assert tuple(DIMS[i] for i in x.LEGACY_ZERO_IDX) == ("funding_mean", "funding_disp")
    v = [float(i + 1) for i in range(24)]
    out = x.legacy_ruler(v)
    assert [i for i, (a, b) in enumerate(zip(v, out)) if a != b] == [11, 12] and out[11] == out[12] == 0.0
    assert x.legacy_ruler(out) == out and v[11] == 12.0, "幂等,且不改传进来的那份"


def test_vectors_are_put_on_the_legacy_ruler_whether_cached_or_freshly_read(monkeypatch):
    import src.api.store as store
    import src.data.style.header as hdr
    row = "[" + ",".join(str(float(i + 1)) for i in range(24)) + "]"

    async def miss(key):
        return None, "miss"

    async def hit(key):
        return {"vectors": {"2026-12-10": [float(i + 1) for i in range(24)]}}, "ok"

    async def rset(key, data, ttl=7200):
        return True

    async def read_all(table, params):
        return [{"d": "2026-12-10", "vec": row}]

    monkeypatch.setattr(store, "redis_set_key", rset)
    monkeypatch.setattr(hdr, "_read_all", read_all)
    for getter in (miss, hit):
        monkeypatch.setattr(store, "redis_get_key_status", getter)
        v = asyncio.run(x._vectors())["2026-12-10"]
        assert v[11] == v[12] == 0.0 and v[10] == 11.0 and v[13] == 14.0
