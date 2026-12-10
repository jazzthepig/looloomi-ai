"""T-004:持币集中度的源从 Moralis 换到 CoinGecko Analyst 的 onchain top_holders(S-499)。

Moralis 的 key 08-31 起没了,`holder_concentration_history` 停写 36 天;付费的 CG 档早已包含
`/onchain/.../top_holders`(S-268,09-01 登记)。这里钉住:CG 的响应形状能算出集中度,读不到不冒充「没有持有人」。
"""
import asyncio

from src.data.cis import holder_provider as hp

CG_HOLDERS = [{"rank": 1, "percentage": "31.0041"}, {"rank": 2, "percentage": "8.7543"},
              {"rank": 3, "percentage": "5.0"}] + [{"rank": i, "percentage": "1.0"} for i in range(4, 21)]


def test_concentration_from_cg_percentages():
    c = hp._concentration(CG_HOLDERS)
    assert c["n_top"] == 20
    assert abs(c["top10_share"] - (0.310041 + 0.087543 + 0.05 + 7 * 0.01)) < 1e-4
    assert hp._stage_from(c["top10_share"]) < 0.5


def test_fetch_one_uses_cg_and_labels_the_source(monkeypatch):
    async def fake(address, network="eth", holders=50):
        assert network == "arbitrum" and holders == 50
        return {"holders": CG_HOLDERS, "last_updated_at": "2026-10-06T00:00:00Z"}
    monkeypatch.setattr(hp, "get_cg_top_holders", fake)
    row = asyncio.run(hp._fetch_one("ARB", "arbitrum", "0xabc"))
    assert row["source"] == "cg_onchain_top_holders" and row["as_of"] == "2026-10-06T00:00:00Z"


def test_unreadable_is_none_not_an_empty_holder_set(monkeypatch):
    async def fake(address, network="eth", holders=50):
        return {"error": "HTTP 429"}
    monkeypatch.setattr(hp, "get_cg_top_holders", fake)
    assert asyncio.run(hp._fetch_one("UNI", "eth", "0xabc")) is None


def _guard_denial(reason="budget_exhausted:9000/9000"):
    from src.data.market.cg_guard import denied_response
    r = denied_response("GET", "https://pro-api.coingecko.com/api/v3/onchain/x", reason)
    return {"error": f"HTTP {r.status_code}: {r.text[:200]}"}


def _wire(monkeypatch, answers, store):
    """假的 Redis(一个字典)+ 假的 CG:answers[符号] 是这一轮 CG 对它的回答。历史表不写。"""
    by_addr = {addr: sym for sym, (_, addr) in hp._TOKEN_REGISTRY.items()}

    async def cg(address, network="eth", holders=50):
        return answers[by_addr[address]]

    async def rget(key):
        return store.get(key)

    async def rset(key, val, ttl=None):
        store[key] = val
        store["_ttl"] = ttl
        return True

    async def no_history(rows):
        store.setdefault("_history", []).append(sorted(rows))
        return True
    monkeypatch.setattr(hp, "CG_API_KEY", "k")
    monkeypatch.setattr(hp, "get_cg_top_holders", cg)
    monkeypatch.setattr(hp, "_redis_get", rget)
    monkeypatch.setattr(hp, "_redis_set", rset)
    monkeypatch.setattr(hp, "_persist_history", no_history)


def test_a_round_that_fetches_nothing_does_not_wipe_the_last_good_map(monkeypatch):
    """12-09 23:56 UTC:当日 CoinGecko 额度用完,8 个代币 152 毫秒内全被闸门挡下 —— refresh_holder_map 照样把一张空表写进 Redis,
    盖掉了上一份;之后 6 小时 CIS 的 cause_proximity 对这 8 个名字退回兜底值,循环记的是 error。读不到 ≠ 没有。"""
    syms = sorted(hp._TOKEN_REGISTRY)
    good = {"holders": CG_HOLDERS, "last_updated_at": "2026-12-09T17:56:00Z"}
    store: dict = {}
    _wire(monkeypatch, {s: good for s in syms}, store)
    assert sorted(asyncio.run(hp.refresh_holder_map())) == syms and sorted(store[hp._HOLDER_MAP_KEY]) == syms
    before = dict(store[hp._HOLDER_MAP_KEY])

    _wire(monkeypatch, {s: _guard_denial() for s in syms}, store)                 # 额度用完:闸门一个都不让问
    assert asyncio.run(hp.refresh_holder_map()) == {}
    assert store[hp._HOLDER_MAP_KEY] == before, "一个都没取到 ⇒ 上一份原样留着"
    assert sorted(hp.last_errors) == syms and store["_history"] == [syms], "历史表只记真取到的那一轮"
    why = hp.gate_refused(hp.last_errors)
    assert why and "budget_exhausted" in why and "8 个代币" in why, "全部被闸门挡下 = 按设计拒绝(refused),不是 error"

    bad = {"error": "HTTP 500: upstream"}
    _wire(monkeypatch, {s: (bad if s in syms[:3] else {"holders": CG_HOLDERS, "last_updated_at": "2026-12-10T06:00:00Z"}) for s in syms}, store)
    got = asyncio.run(hp.refresh_holder_map())
    assert sorted(got) == syms[3:] and sorted(store[hp._HOLDER_MAP_KEY]) == syms, "没取到的 3 个沿用上一份"
    assert all(store[hp._HOLDER_MAP_KEY][s]["as_of"] == "2026-12-09T17:56:00Z" for s in syms[:3]), "沿用的行带着它原来的时间"
    assert all(store[hp._HOLDER_MAP_KEY][s]["as_of"] == "2026-12-10T06:00:00Z" for s in syms[3:])
    assert hp.gate_refused(hp.last_errors) is None and sorted(hp.last_errors) == syms[:3], "真去问了没答上来 ≠ 闸门拒绝"

    _wire(monkeypatch, {s: (bad if i % 2 else _guard_denial("breaker_open:429")) for i, s in enumerate(syms)}, store)
    assert asyncio.run(hp.refresh_holder_map()) == {} and hp.gate_refused(hp.last_errors) is None, "混着真失败 ⇒ error"
    assert hp.gate_refused({}) is None


def test_property_the_written_map_never_loses_a_listed_token_it_had(monkeypatch):
    import random
    rng = random.Random(992)
    names = [f"T{i}" for i in range(12)]
    for _ in range(500):
        registry = set(rng.sample(names, rng.randint(1, 12)))
        prev = rng.choice([None, "junk", {s: {"as_of": "old", "top10": rng.random()} for s in rng.sample(names, rng.randint(0, 12))}])
        fresh = {s: {"as_of": "new", "top10": rng.random()} for s in rng.sample(sorted(registry), rng.randint(0, len(registry)))}
        out = hp.merged_map(prev, fresh, registry)
        if not fresh:
            assert out is None, "一个都没取到 ⇒ 不写"
            continue
        had = set(prev) & registry if isinstance(prev, dict) else set()
        assert set(out) == set(fresh) | had, "这一轮取到的 + 上一份里仍在名单上的;名单外的不带"
        assert all(out[s] is fresh[s] for s in fresh) and all(out[s] is prev[s] for s in had - set(fresh))


def test_the_map_outlives_a_missed_round_and_the_loop_tells_refused_from_error():
    import re
    from pathlib import Path
    main = (Path(__file__).resolve().parents[1] / "src" / "api" / "main.py").read_text(encoding="utf-8")
    a, b = map(int, re.search(r"_HOLDER_REFRESH_INTERVAL_S = (\d+) \* (\d+)", main).groups())
    assert hp._MAP_TTL >= 2 * a * b, "TTL 不比刷新间隔长 ⇒ 一轮失败这张表就过期,「留着上一份」是空话"
    body = main[main.index("async def _holder_refresh_loop"):main.index("async def _start_holder_refresh_loop")]
    assert "gate_refused(last_errors)" in body and '("refused" if _gate else "error")' in body and "refused=bool(_gate)" in body


def test_no_moralis_left_in_the_holder_path():
    import inspect
    src = inspect.getsource(hp)
    assert "get_token_holders" not in src and "MORALIS_KEY" not in src
