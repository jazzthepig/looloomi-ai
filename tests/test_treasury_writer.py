"""决策流落库循环的守卫 (S-292)。

Jazz:「我们建了那么多东西,必须要连通呀,现在就像买了显卡、存储、网卡,
但是服务器不是连通的。」

所以本文件断言的不是「循环能跑」,而是**它插进了四个面**:

    loop_beat (S-282)           失败要落到可查询的地方
    producer_freshness (S-278)  表要被判活
    watch_census (S-279)        表要进覆盖清册
    Supabase                    数据要真的落地

`signal_outcomes` 死 123 天是「循环有了但心跳没接」;
`market_state_vectors` 停 27 天是「写了一次但从没上日程」。**两个前车都在隔壁。**

## 实跑发现的那条(2026-09-04)

    BTC   按家数 19.4%  ·  **按持仓 87.0%**
    ETH   按家数 61.8%  ·  **按持仓 22.9%**   ← 最大的 BitMine 解析不出来

**ETH 看家数还行、看持仓很糟。** 只报一个口径,这个洞看不见。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.data.entity.writer import (                            # noqa: E402
    COINS, LOOP_NAME, MAX_ENTITIES_PER_RUN, _cg_headers, run_once,
)

_FAIL: list = []


def _check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'✓' if ok else '✗'} {label}" + (f"\n      {detail}" if not ok else ""))
    if not ok:
        _FAIL.append(f"{label}{(' — ' + detail) if detail else ''}")


class _Resp:
    def __init__(self, code, body): self.status_code, self._b = code, body
    def json(self): return self._b


class _Client:
    """假 CG。**大持仓解析得出、小持仓解析不出** —— 实测的真实分布。"""
    def __init__(self):
        self.calls = []

    async def get(self, url, params=None):
        self.calls.append(url)
        if "companies/public_treasury" in url:
            return _Resp(200, {"companies": [
                {"name": "Strategy", "symbol": "MSTR", "total_holdings": 845050},
                {"name": "MARA Holdings", "symbol": "MARA", "total_holdings": 35303},
            ]})
        if url.endswith("/public_treasury/strategy"):
            return _Resp(200, {"id": "strategy"})
        if "transaction_history" in url:
            pg = (params or {}).get("page", 1)
            if pg > 1:
                return _Resp(200, {"transactions": []})
            return _Resp(200, {"transactions": [{
                "date": 1597104000000, "source_url": "https://x/8-k.pdf",
                "coin_id": "bitcoin", "type": "buy", "holding_net_change": 21454.0,
                "transaction_value_usd": 250000000.0, "holding_balance": 21454.0,
                "average_entry_value_usd": 11652.0}]})
        return _Resp(404, {})


def _run(**kw):
    written = []

    async def q(table, cols):
        return kw.get("known", [])

    async def up(table, rows, oc):
        written.append((table, len(rows)))
        return True

    res = asyncio.run(run_once(client=kw.get("client") or _Client(),
                               supabase_query=q, supabase_upsert=up,
                               today="2026-09-04"))
    return res, written


def t_the_loop_is_wired_into_all_four_surfaces():
    """**本文件的理由。** 一块没连线的卡和没买这块卡是一样的。"""
    main = (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    _check("① 循环存在", "async def _treasury_decisions_loop" in main)
    _check("① 且被 create_task 调度",
           "_asyncio.create_task(_treasury_decisions_loop())" in main)
    _check("② 心跳接了(成功与失败两条路都接)",
           main.count(f'_beat("{LOOP_NAME}"') >= 2,
           f"只找到 {main.count(chr(34) + LOOP_NAME + chr(34))} 处")

    from src.data.market.producer_freshness import EXPECTED
    _check("③ 表在判活清单里", "treasury_decisions" in EXPECTED)
    spec = EXPECTED.get("treasury_decisions")
    _check("③ 且两个时钟都声明了",
           spec and spec.write_col and spec.event_col,
           str(spec))
    _check("③ 死亡线放宽到 21 天(企业不是每天买)",
           spec and spec.dead_after_days >= 14, str(spec.dead_after_days if spec else None))

    from src.data.market.watch_census import COVERAGE
    _check("④ 表在覆盖清册里", "treasury_decisions" in COVERAGE)
    _check("④ 实体表也在", "treasury_entities" in COVERAGE)


def t_user_agent_is_not_optional():
    """裸客户端被 Cloudflare 1010 拦成 403,而 403 会被读成「没有这个能力」。"""
    import os
    os.environ["COINGECKO_API_KEY"] = "test-key"
    h = _cg_headers()
    _check("带 User-Agent", "User-Agent" in h, str(sorted(h)))
    _check("带 pro key 头", "x-cg-pro-api-key" in h)
    os.environ.pop("COINGECKO_API_KEY")
    _check("无 key 时返回空头(不伪造)", _cg_headers() == {})


def t_known_entities_are_not_reprobed():
    """解析结果几乎不变;每天重探 180 家是每月一万次额度。"""
    c = _Client()
    _run(client=c, known=[{"entity_id": "strategy", "name": "Strategy"}])
    probes = [u for u in c.calls
              if u.endswith("/public_treasury/strategy")]
    _check("已知实体不再被 probe", not probes,
           f"仍探了 {len(probes)} 次")

    c2 = _Client()
    _run(client=c2, known=[])
    _check("未知实体会被 probe",
           any(u.endswith("/public_treasury/strategy") for u in c2.calls))


def t_unresolved_entities_are_returned_not_dropped():
    res, _ = _run(known=[])
    btc = res["coins"].get("bitcoin") or {}
    names = {u["name"] for u in btc.get("unresolved", [])}
    _check("未解析的被带出来", "MARA Holdings" in names, str(names))
    _check("并带持仓(说明代价)",
           all(u["holdings"] > 0 for u in btc.get("unresolved", [])))
    _check("两个覆盖率口径都在",
           {"coverage_by_count", "coverage_by_holdings"} <= set(btc.get("resolution", {})),
           str(btc.get("resolution")))


def t_zero_written_is_legal_and_says_so():
    """企业不是每天买 —— 0 条不是故障。**陈旧由事件时钟判,不由这里判。**"""
    class _Empty(_Client):
        async def get(self, url, params=None):
            if "transaction_history" in url:
                return _Resp(200, {"transactions": []})
            return await super().get(url, params)

    res, written = _run(client=_Empty(), known=[])
    _check("0 条时不报错", res["n_written"] == 0, str(res["n_written"]))
    _check("reason 写明 0 条合法", "0 条是合法的" in res["reason"], res["reason"][:80])
    _check("并指向事件时钟才是陈旧判据", "事件时钟" in res["reason"])


def t_batch_cap_exists():
    _check(f"每轮上限 {MAX_ENTITIES_PER_RUN} 存在且合理",
           0 < MAX_ENTITIES_PER_RUN <= 200, str(MAX_ENTITIES_PER_RUN))
    _check("两个 coin 都跑", set(COINS) == {"bitcoin", "ethereum"}, str(COINS))


class _BigClient:
    """n_res 家解析得出、n_unres 家解析不出;每个请求都记下来。"""
    def __init__(self, n_res: int, n_unres: int):
        self.calls: list = []
        self.res = [f"Res Co {i}" for i in range(n_res)]
        self.unres = [f"Ghost Co {i}" for i in range(n_unres)]

    async def get(self, url, params=None):
        self.calls.append(url)
        if url.endswith("/companies/public_treasury/bitcoin"):
            # 交错排:解析不出的和解析得出的混在一起,排名靠后的两种都有
            both = [x for pair in zip(self.unres + [None] * len(self.res), self.res + [None] * len(self.unres)) for x in pair if x]
            return _Resp(200, {"companies": [{"name": n, "symbol": "", "total_holdings": 1000 - i}
                                             for i, n in enumerate(both)]})
        if url.endswith("/companies/public_treasury/ethereum"):
            return _Resp(200, {"companies": []})
        if "transaction_history" in url:
            return _Resp(200, {"transactions": []})
        slug = url.rsplit("/", 1)[-1]
        return _Resp(200, {"id": slug}) if slug.startswith("res-co-") else _Resp(404, {})


def _run_big(client, memo: dict, today: str, known: list):
    async def q(table, cols):
        return list(known)

    async def up(table, rows, oc):
        if table == "treasury_entities":
            known.extend({"entity_id": r["entity_id"], "name": r["name"]} for r in rows)
        return True

    async def mg(key):
        return memo.get(key)

    async def ms(key, ttl_s):
        memo[key] = ttl_s

    return asyncio.run(run_once(client=client, supabase_query=q, supabase_upsert=up, today=today,
                                memo_get=mg, memo_set=ms))


def t_property_everyone_gets_a_turn_and_nothing_is_asked_twice_in_its_window():
    """**性质** (S-979)。对任意规模的名单:

    ① 不饿死:跑若干轮之后,**每一家**解析不出的都被探过、**每一个**已解析的实体都取过决策流 ——
       不管它排在名单第几(原来只取前 60 个,排在后面的永远轮不到);
    ② 不重复:同一天之内,一个实体的决策流只取一次;一个探到 404 的候选 id 在 RESOLVE_RETRY_DAYS 天内只问一次;
    ③ 每轮真的发出去的探测 ≤ MAX_PROBES_PER_RUN、决策流 ≤ MAX_ENTITIES_PER_RUN(每个币);
    ④ 过了一天,决策流每个实体重新取一次;探测仍然不重问。
    """
    import random
    from src.data.entity.writer import MAX_PROBES_PER_RUN
    rng = random.Random(979)
    for _ in range(12):
        n_res, n_unres = rng.randint(1, 150), rng.randint(0, 200)
        c = _BigClient(n_res, n_unres)
        memo: dict = {}
        known: list = []
        rounds = 0
        while True:
            before = len(c.calls)
            r = _run_big(c, memo, "2026-12-09", known)
            rounds += 1
            new = c.calls[before:]
            probes = [u for u in new if "transaction_history" not in u and "/companies/" not in u]
            decs = [u for u in new if "transaction_history" in u]
            _check(f"[{n_res}/{n_unres}] 第 {rounds} 轮探测 {len(probes)} ≤ {MAX_PROBES_PER_RUN}", len(probes) <= MAX_PROBES_PER_RUN)
            _check(f"[{n_res}/{n_unres}] 第 {rounds} 轮决策流 {len(decs)} ≤ {MAX_ENTITIES_PER_RUN}", len(decs) <= MAX_ENTITIES_PER_RUN)
            if not probes and not decs:
                break
            if rounds > 40:
                _check("有界轮数内收敛", False, f"{rounds} 轮还在发请求")
                break
        probed = {u.rsplit("/", 1)[-1] for u in c.calls if "transaction_history" not in u and "/companies/" not in u}
        fetched = [u.split("/public_treasury/")[1].split("/")[0] for u in c.calls if "transaction_history" in u]
        _check(f"[{n_res}/{n_unres}] 每一家解析不出的都被探过", all(f"ghost-co-{i}" in probed for i in range(n_unres)),
               str(sorted(set(f"ghost-co-{i}" for i in range(n_unres)) - probed)[:4]))
        _check(f"[{n_res}/{n_unres}] 每一个已解析的实体都取过决策流", set(fetched) == {f"res-co-{i}" for i in range(n_res)},
               f"{len(set(fetched))} / {n_res}")
        _check(f"[{n_res}/{n_unres}] 同一天一个实体只取一次", len(fetched) == len(set(fetched)), f"{len(fetched)} vs {len(set(fetched))}")
        ghost_probes = [u.rsplit("/", 1)[-1] for u in c.calls if u.rsplit("/", 1)[-1].startswith("ghost-co-")]
        _check(f"[{n_res}/{n_unres}] 探到 404 的 id 不重问", len(ghost_probes) == len(set(ghost_probes)))
        # 过了一天
        before = len(c.calls)
        for _k in range(rounds + 1):
            _run_big(c, memo, "2026-12-10", known)
        new = c.calls[before:]
        decs2 = [u.split("/public_treasury/")[1].split("/")[0] for u in new if "transaction_history" in u]
        _check(f"[{n_res}/{n_unres}] 第二天每个实体重新取一次", sorted(decs2) == sorted(f"res-co-{i}" for i in range(n_res)),
               f"{len(decs2)} / {n_res}")
        _check(f"[{n_res}/{n_unres}] 第二天不重探 404 的 id",
               not [u for u in new if u.rsplit("/", 1)[-1].startswith("ghost-co-")])


def t_a_lost_memo_means_ask_again_not_skip():
    """记号读不到(Redis 不通)⇒ 当作没问过。**宁可多问一次,不可因为读不到记号就不干活。**"""
    c = _BigClient(3, 2)

    async def q(table, cols):
        return [{"entity_id": f"res-co-{i}", "name": f"Res Co {i}"} for i in range(3)]

    async def up(table, rows, oc):
        return True

    async def mg(key):
        raise RuntimeError("redis down")

    async def ms(key, ttl_s):
        raise RuntimeError("redis down")

    for _ in range(2):
        asyncio.run(run_once(client=c, supabase_query=q, supabase_upsert=up, today="2026-12-09", memo_get=mg, memo_set=ms))
    decs = [u for u in c.calls if "transaction_history" in u]
    _check("两轮都取了(3 个实体 × 2 轮)", len(decs) == 6, str(len(decs)))


def t_only_a_404_is_remembered_as_absent():
    """闸门拒绝 / 5xx 是「读不到」,不是「没有这个 id」—— 不记,下一轮照问。"""
    class _Denied(_BigClient):
        async def get(self, url, params=None):
            if url.rsplit("/", 1)[-1].startswith("ghost-co-"):
                self.calls.append(url)
                return _Resp(503, {"error": "coingecko_guard"})
            return await super().get(url, params)
    c = _Denied(1, 2)
    memo: dict = {}
    known: list = []
    _run_big(c, memo, "2026-12-09", known)
    _run_big(c, memo, "2026-12-09", known)
    ghost = [u for u in c.calls if u.rsplit("/", 1)[-1].startswith("ghost-co-")]
    _check("503 的候选 id 两轮都问了(没被记成「没有」)", len(ghost) == 4, str(len(ghost)))
    _check("记号里没有它们", not [k for k in memo if "ghost-co" in k], str(list(memo)[:4]))


def t_one_run_a_day_would_starve_the_tail_so_the_loop_catches_up():
    """反例 + 修法 (S-979)。上限数的是这一轮发出去的请求;**如果一天只跑一轮**,第二天记号换了日期,
    名单前 60 个又排在最前面 ⇒ 排在后面的照样永远轮不到。所以循环在「有没轮到的」时 10 分钟后接着来。"""
    n = 95
    known = [{"entity_id": f"res-co-{i}", "name": f"Res Co {i}"} for i in range(n)]
    # ① 一天只跑一轮:5 天下来只有前 60 个取过
    c, memo = _BigClient(n, 0), {}
    for day in range(9, 14):
        _run_big(c, memo, f"2026-12-{day:02d}", list(known))
    got = {u.split("/public_treasury/")[1].split("/")[0] for u in c.calls if "transaction_history" in u}
    _check("反例:一天一轮 ⇒ 5 天只取过 60 个", len(got) == MAX_ENTITIES_PER_RUN, str(len(got)))
    # ② 循环的做法:有留到下一轮的就接着跑
    c2, memo2 = _BigClient(n, 0), {}
    for day in range(9, 14):
        today = f"2026-12-{day:02d}"
        before = len(c2.calls)
        for _ in range(10):
            r = _run_big(c2, memo2, today, list(known))
            if not (r["n_decisions_deferred"] or r["n_probes_deferred"]):
                break
        day_got = [u.split("/public_treasury/")[1].split("/")[0] for u in c2.calls[before:] if "transaction_history" in u]
        _check(f"{today}:每个实体恰好取一次", sorted(day_got) == sorted(f"res-co-{i}" for i in range(n)), f"{len(day_got)} / {n}")
    main_py = (ROOT / "src" / "api" / "main.py").read_text(encoding="utf-8")
    seg = main_py[main_py.index("async def _treasury_decisions_loop():"):]
    seg = seg[:seg.index("#: 面板日线同步的间隔")]
    _check("循环读 run_once 报的两个「留到下一轮」", "n_decisions_deferred" in seg and "n_probes_deferred" in seg)
    _check("有没轮到的 ⇒ 短间隔接着来", "_asyncio.sleep(_TREASURY_CATCHUP_S if _deferred else _TREASURY_INTERVAL_S)" in seg)


def main() -> int:
    for fn in [v for k, v in sorted(globals().items()) if k.startswith("t_")]:
        print(f"\n▸ {fn.__name__}")
        fn()
    print("\n" + ("✓ 全部通过" if not _FAIL else f"✗ {len(_FAIL)} 条失败"))
    for f in _FAIL:
        print("   " + f)
    return 1 if _FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
