"""S-689 补数(Jazz 10-26「分开来」):符号换算、候选先后、价格校验 —— 撞名不猜,用 Binance 隐含价对。"""
from src.data.market.perp_mcap_backfill import (MAX_CALLS_PER_RUN, accept, implied_prices, order_candidates,
                                                price_check, query_symbol)


def test_query_symbol_prefix_and_specials():
    assert query_symbol("1000SHIB") == ("SHIB", 1000)
    assert query_symbol("1000LUNC") == ("LUNC", 1000)
    assert query_symbol("LUNA2") == ("LUNA", 1)
    assert query_symbol("NEIROETH") == ("NEIRO", 1)
    assert query_symbol("42") == ("42", 1)
    assert query_symbol("OMG") == ("OMG", 1)


def test_candidates_same_name_first_and_deduped():
    assert order_candidates("OMG", ["omg-network-fake", "omisego", "omg", "omisego"])[0] == "omg"
    assert order_candidates("TRU", ["truefi", "trubit", "tru"]) == ["tru", "trubit", "truefi"]


def test_price_check_picks_the_coin_that_trades_at_the_binance_price():
    implied = implied_prices([{"d": f"2024-01-{i:02d}", "oi_value_close": 1000.0 * (1 + i / 100), "oi_close": 100.0}
                              for i in range(1, 32)] + [{"d": "2024-02-01", "oi_value_close": 5, "oi_close": 0}])
    assert len(implied) == 31
    right = [{"d": d, "price": p / 1000 * 1.01} for d, p in implied.items()]    # 1000 前缀:CG 价 × 1000 = 合约价
    wrong = [{"d": d, "price": p * 3} for d, p in implied.items()]
    err, n = price_check(right, implied, 1000)
    assert n == 31 and abs(err - 0.01) < 1e-9 and accept(err, n)
    err2, n2 = price_check(wrong, implied, 1000)
    assert not accept(err2, n2)
    assert not accept(*price_check(right[:10], implied, 1000)), "under 30 overlapping days is not enough"


def test_paced():
    assert MAX_CALLS_PER_RUN <= 3


def test_wrappers_dropped_and_largest_cap_first():
    ids = ["shibaqua", "shiba-inu", "shiba-inu-wormhole", "binance-peg-shib", "shib-on-solana"]
    out = order_candidates("SHIB", ids, {"shiba-inu": 6e9, "shibaqua": 1e5, "shib-on-solana": 2e6})
    assert out[0] == "shiba-inu" and "shiba-inu-wormhole" not in out and "binance-peg-shib" not in out
    assert order_candidates("FXS", ["frax-share-wormhole", "linea-bridged-fxs-linea", "flexstay"]) == ["flexstay"]
    assert "neiro-on-eth" in order_candidates("NEIRO", ["neiro", "neiro-on-eth"]), "-on-eth is the real coin here"


def test_top_up_picks_live_stale_coins_oldest_first():
    from datetime import date
    from src.data.market.perp_mcap_backfill import stale_coins
    resolved = [{"symbol": "1000SHIB", "coin_id": "shiba-inu"}, {"symbol": "OMG", "coin_id": "omisego"},
                {"symbol": "IP", "coin_id": "story-2"}, {"symbol": "VANRY", "coin_id": "vanar-chain"}]
    last_cg = {"shiba-inu": "2026-10-20", "omisego": "2025-01-31", "story-2": "2026-10-26", "vanar-chain": "2026-10-10"}
    last_oi = {"1000SHIB": "2026-10-26", "OMG": "2025-01-31", "IP": "2026-10-26", "VANRY": "2026-10-25"}
    out = stale_coins(resolved, last_cg, last_oi, date(2026, 10, 27))
    assert [m["symbol"] for m in out] == ["VANRY", "1000SHIB"], "delisted OMG skipped; IP already current"


def test_property_every_stale_coin_gets_a_turn_and_a_dark_one_is_asked_once_per_period():
    """**性质** (S-979):① 不饿死 —— 待续补的每一个币,在有界的轮数内一定轮到;② 久未更新的币每个周期恰好问一次;
    ③ 每轮不超过 MAX_CALLS_PER_RUN 个、不重复、都来自待续补清单。

    起因:原来取「最旧的三个」。最旧的三个 45 天内一行都没有、问不出东西 ⇒ 每 10 分钟还是它们三个,
    后面 38 个一个月没轮到(12-09 实测 41 / 43 个停在 11-06 前后)。
    """
    import random
    from datetime import date, timedelta
    from src.data.market.perp_mcap_backfill import DARK_AFTER_D, DARK_PERIOD_SLOTS, plan
    rng = random.Random(979)
    today = date(2026, 12, 9)
    for _ in range(120):
        n_coins = rng.randint(1, 70)
        stale = [{"symbol": f"S{i}", "coin_id": f"c{i}"} for i in range(n_coins)]
        last_cg = {}
        for m in stale:
            kind = rng.choice(("none", "dark", "recent"))
            if kind == "dark":
                last_cg[m["coin_id"]] = (today - timedelta(days=rng.randint(DARK_AFTER_D + 1, 44))).isoformat()
            elif kind == "recent":
                last_cg[m["coin_id"]] = (today - timedelta(days=rng.randint(2, DARK_AFTER_D))).isoformat()
        stale.sort(key=lambda m: (last_cg.get(m["coin_id"], ""), m["symbol"]))          # 与 stale_coins 同序:最旧在前
        dark = {m["symbol"] for m in stale
                if not last_cg.get(m["coin_id"]) or (today - date.fromisoformat(last_cg[m["coin_id"]])).days > DARK_AFTER_D}
        recent = {m["symbol"] for m in stale} - dark
        s0 = rng.randint(0, 10 ** 6)
        dark_slots = -(-len(dark) // MAX_CALLS_PER_RUN)
        period = max(DARK_PERIOD_SLOTS, dark_slots + (1 if recent else 0))
        recent_slots = period - dark_slots
        bound = period * (1 + -(-len(recent) // (MAX_CALLS_PER_RUN * recent_slots))) if recent else period
        seen: dict = {}
        for slot in range(s0, s0 + bound):
            got = plan(stale, last_cg, today, slot)
            syms = [m["symbol"] for m in got]
            assert len(syms) <= MAX_CALLS_PER_RUN and len(set(syms)) == len(syms)
            assert all(m in stale for m in got)
            for x in syms:
                seen.setdefault(x, []).append(slot)
        assert set(seen) == {m["symbol"] for m in stale}, f"饿死了:{sorted({m['symbol'] for m in stale} - set(seen))[:5]}"
        # 久未更新的:任意一个完整周期里恰好一次
        base = (s0 // period + 1) * period
        for x in dark:
            hits = sum(1 for slot in range(base, base + period) if x in [m["symbol"] for m in plan(stale, last_cg, today, slot)])
            assert hits == 1, (x, hits)
    assert plan([], {}, today, 5) == []


def test_the_old_shape_starved_and_the_new_one_does_not():
    """12-09 的实际形状:队首三个问不出东西。旧取法 144 轮问的都是它们;新取法一个周期内 41 个全部轮到。"""
    from datetime import date
    from src.data.market.perp_mcap_backfill import DARK_PERIOD_SLOTS, plan, stale_coins
    today = date(2026, 12, 9)
    resolved = [{"symbol": f"S{i:02d}", "coin_id": f"c{i:02d}"} for i in range(41)]
    last_cg = {m["coin_id"]: "2026-11-06" for m in resolved[3:]}                   # 队首三个 45 天内没有行
    last_oi = {m["symbol"]: "2026-12-08" for m in resolved}
    stale = stale_coins(resolved, last_cg, last_oi, today)
    assert [m["symbol"] for m in stale[:3]] == ["S00", "S01", "S02"]
    old = {m["symbol"] for _ in range(144) for m in stale[:MAX_CALLS_PER_RUN]}
    assert old == {"S00", "S01", "S02"}
    new = {m["symbol"] for slot in range(1000, 1000 + DARK_PERIOD_SLOTS) for m in plan(stale, last_cg, today, slot)}
    assert new == {m["symbol"] for m in resolved}

