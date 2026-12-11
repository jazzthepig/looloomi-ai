"""S-1000:状态向量的背景维 —— 读不全就不写;按住的维有名单;循环的记录带上每一维读到了多少。

成因(2026-12-10 实测):`market_state_vectors` 2,566 行里资金费两维一个读数都没有,而 `funding_history` 有 274 万行 ——
`msv_funding_xs` 在 10 秒的读时限里读不完,7 天 71 次重算里 69 次超时,而循环每一次都记 ok。再深一层:每一轮都重写
全部历史行,所以「哪一轮读到、哪一轮没读到」决定的是**整张表**有几维 —— 近邻的距离跟着库的负载换尺。

这里钉的是行为(喂一轮读不全的结果,给落库装探针),不是写法。
"""
from __future__ import annotations

import asyncio
import random
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

import src.api.store as store
import src.data.vector.market_state_writer as W
from src.data.market.single_source import SeriesSource
from src.data.vector.market_state import DIMS, HELD_DIMS, UNWIRED_DIMS, StateVector

ROOT = Path(__file__).resolve().parents[1]
#: 背景维 = `attach_context_dims` 负责的那几维(资金费两维在按住名单里时不在 LIVE 里)。
CONTEXT = ("cis_mean", "cis_disp", "cis_skew", "pct_grade_A", "d_cis_mean", "fng", "oi_mcap", "stable_supply_chg")
FUNDING = ("funding_mean", "funding_disp")
LIVE = [k for k in DIMS if not k.startswith("_reserved") and k not in UNWIRED_DIMS and k not in HELD_DIMS]
PRICE = [k for k in LIVE if k not in CONTEXT and k not in FUNDING]
ERRORS = ("funding", "oi", "cis", "fng", "stable_supply", "total_mcap")


def _days(n: int, start: date = date(2024, 1, 1)) -> list[str]:
    return [(start + timedelta(days=i)).isoformat() for i in range(n)]


def _vectors(rng: random.Random, n: int = 6, empty: frozenset = frozenset()) -> list[StateVector]:
    """每个可达维至少一个读数(`empty` 里的除外);哪几天有读数是随机的。"""
    out = [StateVector(d=d, values={}) for d in _days(n)]
    for k in LIVE:
        if k not in empty:
            for sv in rng.sample(out, rng.randint(1, n)):
                sv.values[k] = rng.uniform(-1, 1)
    return out


# ── 名单 ──────────────────────────────────────────────────────────────────────

def test_held_dims_are_declared_with_a_reason_and_stay_in_the_denominator():
    assert set(HELD_DIMS) <= set(DIMS) and not set(HELD_DIMS) & UNWIRED_DIMS
    assert not any(k.startswith("_reserved") for k in HELD_DIMS)
    assert all(re.search(r"S-\d+", why) for why in HELD_DIMS.values()), "每一维的原因要指到一条台账"
    # 资金费两维只能一起按住 / 一起放开:写者只看 funding_mean 决定读不读。
    assert ("funding_mean" in HELD_DIMS) == ("funding_disp" in HELD_DIMS)
    # 按住 ≠ 摘出分母:其余可达维全填满,完整度也到不了 1.0 —— 缺着就显示为缺着。
    full = StateVector(d="x", values={k: 0.0 for k in LIVE})
    assert (full.source_completeness < 1.0) == bool(HELD_DIMS)


# ── 判据:纯函数 ───────────────────────────────────────────────────────────────

def test_context_problems_names_every_offender_and_nothing_else():
    rng = random.Random(1000)
    for _ in range(400):
        empty = frozenset(rng.sample(LIVE, rng.randint(0, 3)))
        errs = set(rng.sample(ERRORS, rng.randint(0, 3)))
        filled = {f"{e}_error": "读不到" for e in errs}
        filled.update({"oi_mcap": 3, "held": sorted(HELD_DIMS)})          # 非 *_error 的键不是问题
        vecs = _vectors(rng, empty=empty)
        for k in HELD_DIMS:                                               # 按住的维有没有读数都不是问题
            if rng.random() < 0.5:
                vecs[0].values[k] = 1.0
        bad = W.context_problems(filled, vecs)
        assert len(bad) == len(empty) + len(errs), (sorted(empty), sorted(errs), bad)
        for k in empty:
            assert bad.count(f"{k} 整段历史没有一个读数") == 1, (k, bad)
        for e in errs:
            assert sum(b.startswith(f"{e} 读不到(") for b in bad) == 1, (e, bad)


def test_a_complete_pass_has_no_problems_even_though_the_held_dims_are_empty():
    vecs = _vectors(random.Random(3))
    assert all(sv.values.get(k) is None for sv in vecs for k in HELD_DIMS)
    assert W.context_problems({"held": sorted(HELD_DIMS), "cis": 6}, vecs) == []


# ── 读:按住的不读,放开的用够长的时限读 ──────────────────────────────────────────

def _fake_reads(monkeypatch, rpc_rows: dict | None = None) -> list[tuple]:
    import src.data.style.header as header
    calls: list[tuple] = []

    async def fake_rpc(fn, payload=None, params=None, *, timeout=None):
        calls.append((fn, timeout))
        return (rpc_rows or {}).get(fn, [])

    async def fake_read_all(table, params):
        return []

    monkeypatch.setattr(store, "supabase_rpc_all", fake_rpc)
    monkeypatch.setattr(header, "_read_all", fake_read_all)
    return calls


def test_a_held_funding_dim_is_not_read_at_all(monkeypatch):
    monkeypatch.setattr(W, "HELD_DIMS", {"funding_mean": "S-1000", "funding_disp": "S-1000"})
    calls = _fake_reads(monkeypatch, {"msv_funding_xs": [{"d": "2024-01-01", "n": 9, "mean_rate": 1.0, "sd_rate": 1.0}]})
    vecs = [StateVector(d=d, values={}) for d in _days(4)]
    filled = asyncio.run(W.attach_context_dims(vecs, {"2024-01": ("BTC",)}))
    assert [fn for fn, _ in calls] == ["msv_oi_xs", "msv_cis_xs"], calls
    assert all(t == W.XS_TIMEOUT_S for _, t in calls) and W.XS_TIMEOUT_S > 10, "共享客户端的 10 秒正是原来读不完的那个数"
    assert filled["held"] == ["funding_disp", "funding_mean"]
    assert not any(k.startswith("funding") for k in filled), filled
    assert all(sv.values.get(k) is None for sv in vecs for k in FUNDING)


def test_a_released_funding_dim_is_read_with_the_long_timeout_and_lands(monkeypatch):
    monkeypatch.setattr(W, "HELD_DIMS", {})
    vecs = [StateVector(d=d, values={}) for d in _days(4)]
    calls = _fake_reads(monkeypatch, {"msv_funding_xs": [
        {"d": vecs[0].d, "n": 9, "mean_rate": 0.01, "sd_rate": 0.002},
        {"d": vecs[1].d, "n": 4, "mean_rate": 9.9, "sd_rate": 9.9}]})
    filled = asyncio.run(W.attach_context_dims(vecs, {"2024-01": ("BTC",)}))
    assert ("msv_funding_xs", W.XS_TIMEOUT_S) in calls
    assert (vecs[0].values["funding_mean"], vecs[0].values["funding_disp"]) == (0.01, 0.002)
    assert vecs[1].values.get("funding_mean") is None, "不足 5 个成员的日子不算一个横截面"
    assert filled["funding"] == 1 and filled["held"] == []


def test_a_released_funding_dim_that_cannot_be_read_is_an_error_not_a_blank(monkeypatch):
    monkeypatch.setattr(W, "HELD_DIMS", {})
    monkeypatch.setattr(W, "FUNDING_RETRY_WAIT_S", 0.0)
    _fake_reads(monkeypatch, {"msv_funding_xs": None})
    vecs = [StateVector(d=d, values={}) for d in _days(4)]
    filled = asyncio.run(W.attach_context_dims(vecs, {"2024-01": ("BTC",)}))
    assert "funding_error" in filled and "funding" not in filled
    assert any(b.startswith("funding 读不到(") for b in W.context_problems(filled, vecs))


def test_the_funding_read_is_tried_twice_before_it_is_called_unreadable(monkeypatch):
    """12-11(G):最重的那个横截面第一次读不到(开机那一轮库最忙)⇒ 歇一会儿再试一次;第二次读到就照常落。"""
    import src.data.style.header as header
    monkeypatch.setattr(W, "HELD_DIMS", {})
    monkeypatch.setattr(W, "FUNDING_RETRY_WAIT_S", 0.0)
    vecs = [StateVector(d=d, values={}) for d in _days(4)]
    calls: list[str] = []

    async def fake_rpc(fn, payload=None, params=None, *, timeout=None):
        calls.append(fn)
        if fn == "msv_funding_xs":
            return None if calls.count(fn) == 1 else [{"d": vecs[0].d, "n": 9, "mean_rate": 0.01, "sd_rate": 0.002}]
        return []

    async def fake_read_all(table, params):
        return []

    monkeypatch.setattr(store, "supabase_rpc_all", fake_rpc)
    monkeypatch.setattr(header, "_read_all", fake_read_all)
    filled = asyncio.run(W.attach_context_dims(vecs, {"2024-01": ("BTC",)}))
    assert calls.count("msv_funding_xs") == 2 and filled.get("funding") == 1 and "funding_error" not in filled


# ── 落库:读不全的那一轮一次也碰不到 upsert ──────────────────────────────────────

def _attach(drop: tuple = (), error: str | None = None):
    async def fake(vectors, members):
        for sv in vectors:
            for k in CONTEXT + tuple(f for f in FUNDING if f not in HELD_DIMS):   # 放开之后资金费也是背景维
                if k not in drop:
                    sv.values[k] = 0.5
        filled = {"held": sorted(HELD_DIMS), "oi_mcap": len(vectors)}
        if error:
            filled[f"{error}_error"] = "读不到"
        return filled
    return fake


def _recompute(monkeypatch, attach):
    """跑一次真的 `recompute_all`:面板过得了每一条地板,逐日计算换成廉价的假向量,落库装探针。"""
    import src.data.market.binance_hist_repair as repair
    days = _days(760, date(2022, 1, 1))
    rng = random.Random(7)
    panel = {f"S{i:02d}": {d: (100.0 + rng.random(), 1000.0 + i) for d in days} for i in range(30)}
    writes: list[tuple] = []

    async def fake_fetch(start, *, source=W.PANEL_SOURCE):
        return panel, SeriesSource("binance_hist", 30 * len(days), days[0], days[-1], 30)

    def fake_compute(panel_, spec, *, members=None):
        return [StateVector(d=d, values={k: rng.uniform(-1, 1) for k in PRICE}) for d in days[300:]]

    async def no_regime(vectors):
        return 0

    async def no_perp_only():
        return set()

    async def spy(table, rows, on_conflict=None):
        writes.append((table, len(rows)))
        return True

    monkeypatch.setattr(W, "fetch_panel", fake_fetch)
    monkeypatch.setattr(W, "compute_vectors", fake_compute)
    monkeypatch.setattr(W, "attach_context_dims", attach)
    monkeypatch.setattr(W, "attach_regime", no_regime)
    monkeypatch.setattr(repair, "perp_only_symbols", no_perp_only)
    monkeypatch.setattr(store, "supabase_upsert_table", spy)
    return asyncio.run(W.recompute_all(days[0])), writes


def test_a_complete_pass_is_written_and_carries_what_each_dim_read(monkeypatch):
    res, writes = _recompute(monkeypatch, _attach())
    assert res.ok and not res.refused, res.reason
    assert writes == [("market_state_vectors", 460)] and res.rows == 460
    assert res.context == {"held": sorted(HELD_DIMS), "oi_mcap": 460}
    assert res.loop_detail()["context"] is res.context


@pytest.mark.parametrize("error", ERRORS)
def test_a_pass_with_an_unreadable_dim_never_reaches_upsert(monkeypatch, error):
    res, writes = _recompute(monkeypatch, _attach(error=error))
    assert writes == [], f"{error} 读不到的那一轮写了 {writes} —— 那一维会在全部历史行里一起变成空"
    assert (res.ok, res.refused, res.rows) == (False, False, 0), "读不到是出错,不是拒绝:系统并不健康"
    assert f"{error} 读不到" in res.reason and "S-1000" in res.reason
    assert res.loop_detail()["context"][f"{error}_error"] == "读不到"


@pytest.mark.parametrize("dim", CONTEXT)
def test_a_pass_where_a_dim_came_back_empty_never_reaches_upsert(monkeypatch, dim):
    """没有报错、只是一个读数都没有(源表空了、过滤条件错了)—— 和读不到在表里长得一样。"""
    res, writes = _recompute(monkeypatch, _attach(drop=(dim,)))
    assert writes == [] and not res.ok and not res.refused
    assert f"{dim} 整段历史没有一个读数" in res.reason


# ── 读库:分页 RPC 把读时限交给每一页 ───────────────────────────────────────────

class _Resp:
    def __init__(self, body, status: int = 200):
        self._body, self.status_code, self.text = body, status, ""

    def json(self):
        return self._body


def _pages(monkeypatch) -> list[dict]:
    seen: list[dict] = []
    pages = [[{"i": i} for i in range(1000)], [{"i": 1000}]]

    async def fake(method, url, **kw):
        seen.append(kw)
        return _Resp(pages[len(seen) - 1])

    monkeypatch.setattr(store, "_SB_URL", "https://x.supabase.co")
    monkeypatch.setattr(store, "_SB_KEY", "k")
    monkeypatch.setattr(store, "_supabase_request_with_retry", fake)
    return seen


def test_rpc_all_hands_its_timeout_to_every_page(monkeypatch):
    seen = _pages(monkeypatch)
    out = asyncio.run(store.supabase_rpc_all("msv_oi_xs", {"p_from": "2019-12-01"}, {"order": "d.asc"}, timeout=60.0))
    assert len(out) == 1001 and [kw["timeout"] for kw in seen] == [60.0, 60.0]


def test_rpc_all_leaves_the_shared_client_timeout_alone_unless_asked(monkeypatch):
    seen = _pages(monkeypatch)
    asyncio.run(store.supabase_rpc_all("core_alpha_daily", {"p_start": "2023-01-01"}))
    assert len(seen) == 2 and all("timeout" not in kw for kw in seen)


# ── 循环:记录里有 context ──────────────────────────────────────────────────────

def test_the_loop_records_the_detail_the_result_carries():
    src = (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    body = src[src.index("async def _market_state_loop"):]
    body = body[:body.index("@app.on_event")]
    assert body.count("res.loop_detail()") == 2, "心跳与 loop_attempt 各一处,用同一份明细"
    bad = W.RecomputeResult(False, False, 0, None, None, "x", context={"oi_error": "读不到"})
    assert bad.loop_detail() == {"ok": False, "refused": False, "rows": 0, "zscore_pass": None,
                                 "context": {"oi_error": "读不到"}}
    assert W.RecomputeResult(True, False, 1, "p", None).loop_detail()["context"] is None
