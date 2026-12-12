"""事件循环卡顿的测量(src/api/loop_stall.py,S-862 补二)。

每次部署后两段 75–175 秒的停顿是从 loop_attempt 的空白和边缘日志里量出来的;谁在占着循环,要在卡住的当时看栈。
这里钉住:状态机什么时候算卡、什么时候抓栈、什么时候算结束;抓到的栈里有调用它的那一行;真线程真循环跑一遍。
"""
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.api import loop_stall as ls            # noqa: E402


def test_a_short_pause_is_not_a_stall_and_a_long_one_is_sampled_as_it_grows():
    st, grabbed = {}, []

    def grab():
        grabbed.append(1)
        return ["src/api/main.py:1 _x_loop", "src/data/x.py:9 heavy"]
    assert ls.observe(st, now=103.0, tick=100.0, grab=grab) is None and not st.get("cur"), "3 秒不算卡"
    assert ls.observe(st, now=105.5, tick=100.0, grab=grab) is None and st["cur"]["lag_s"] == 5.5
    assert len(grabbed) == 1, "一过 5 秒就抓第一次"
    ls.observe(st, now=110.0, tick=100.0, grab=grab)
    assert len(grabbed) == 1, "5 到 15 秒之间不重复抓"
    ls.observe(st, now=116.0, tick=100.0, grab=grab)
    ls.observe(st, now=131.0, tick=100.0, grab=grab)
    assert len(grabbed) == 3 and [s["lag_s"] for s in st["cur"]["samples"]] == [5.5, 16.0, 31.0]
    ended = ls.observe(st, now=204.2, tick=204.0, grab=grab)
    assert ended is not None and ended["lag_s"] == 31.0 and st["cur"] is None, "循环又转了 ⇒ 这次卡顿结束,交出来"
    assert ls.observe(st, now=205.0, tick=204.8, grab=grab) is None, "结束之后不重复交"


def test_the_sentence_names_the_line_and_the_loop_it_came_from():
    stall = {"at": "2026-11-14 08:35:42", "lag_s": 104.0, "samples": [
        {"lag_s": 5.2, "frames": ["src/api/main.py:3300 _core_pit_loop", "src/data/signals/core_pit.py:88 run_once",
                                  "src/data/signals/core_pit.py:140 build", "[frame.py:9000 apply]"]},
        {"lag_s": 15.1, "frames": ["src/api/main.py:3300 _core_pit_loop", "src/data/signals/core_pit.py:140 build",
                                   "[generic.py:1200 _reduce]"]},
        {"lag_s": 30.0, "frames": ["src/api/main.py:2100 _other_loop", "src/data/other.py:5 f"]}]}
    assert ls.where(stall) == "src/data/signals/core_pit.py:140 build", "三次采样里两次在同一行 ⇒ 说这一行"
    txt = ls.describe(stall)
    assert "104.0 秒" in txt and "core_pit.py:140 build" in txt and "_core_pit_loop" in txt and "frame.py:9000 apply" in txt
    assert "没抓到" in ls.describe({"at": "x", "lag_s": 6.0, "samples": [{"lag_s": 5.0, "frames": ["[selectors.py:1 select]"]}]})


def test_frames_keep_repo_code_outermost_first_plus_the_innermost_library_frames():
    def inner():
        return ls.app_frames(sys._getframe(), root=str(ROOT))

    def outer():
        return inner()
    fr = outer()
    mine = [f for f in fr if not f.startswith("[")]
    assert mine[-1].startswith("tests/test_loop_stall.py:") and mine[-1].endswith(" inner")
    assert mine[-2].endswith(" outer"), "外层在前:读的人顺着就能找到是哪条循环进来的"
    assert not any("site-packages" in f for f in mine)


def test_the_virtualenv_inside_the_repo_is_not_our_code():
    """线上的虚拟环境在仓库目录里(.venv/)。11-14 第一次抓到的卡顿:「卡在 .venv/…/numpy/_core/_methods.py:61 _any」
    —— 那是库,要改的是 signal_attribution.py:224。"""
    assert ls._is_library(".venv/lib/python3.12/site-packages/numpy/_core/_methods.py")
    assert ls._is_library("venv/lib/python3.12/site-packages/httpcore/_backends/sync.py")
    assert ls._is_library(".venv/bin/uvicorn")
    assert not ls._is_library("src/data/cis/signal_attribution.py") and not ls._is_library("scripts/compute_regime_fitness.py")
    stall = {"at": "x", "lag_s": 10.6, "samples": [{"lag_s": 5.6, "frames": [
        "src/api/main.py:1883 _signal_attribution_loop", "src/data/cis/signal_attribution.py:224 build_rows",
        "[_methods.py:61 _any]"]}]}
    assert ls.where(stall) == "src/data/cis/signal_attribution.py:224 build_rows"


def test_the_four_places_the_watch_named_stay_off_the_event_loop():
    """2026-11-14 09:18–09:24,看门线程点名的四处(合计 181 秒):市场态的逐日计算、信号归因的 build_rows、
    regime fitness 的同步请求与计算、信号工厂的同步拉数与回测。它们在 async 函数里**直接**被调用就是回归。"""
    import ast
    sites = {
        "src/data/vector/market_state_writer.py": ("recompute_all", {"compute_vectors", "zscore_expanding", "zscore_columns"}),
        "src/data/cis/signal_attribution.py": ("run_once", {"build_rows"}),
        # T-062 (2026-11-19): the five heavy names above moved into
        # src/research/validation/regime_fitness.py; the endpoint is now a thin
        # wrapper whose one heavy call is `_run` — and `_run` must be threaded,
        # same rule, same watch.
        "src/api/routers/admin.py": ("trigger_regime_fitness", {"_run"}),
        "src/research/factory/signal_factory.py": ("recalibrate_and_log", {"run", "walkforward_combined"}),
    }
    for path, (fn_name, heavy) in sites.items():
        tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
        fn = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == fn_name)
        direct = sorted({c.func.id for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                         and c.func.id in heavy})
        assert not direct, f"{path}::{fn_name} 直接调用了 {direct} —— 同步重活要走 asyncio.to_thread,否则整个进程跟着停"
        threaded = {a.id for c in ast.walk(fn) if isinstance(c, ast.Call) and ast.unparse(c.func) == "asyncio.to_thread"
                    for a in c.args[:1] if isinstance(a, ast.Name)}
        assert heavy <= threaded, f"{path}::{fn_name} 里这些没进线程:{sorted(heavy - threaded)}"


def test_the_regime_track_loop_keeps_its_supabase_read_and_write_off_the_loop():
    """T-062 (2026-11-19): `compute_today_track_ex` reads `fusion_paper_nav` and
    writes the track — both synchronous Supabase REST. Called straight from the
    async loop it stops the whole process for the duration (the S-427/S-429
    failure mode the watch thread names). The watch had not named this one yet."""
    import ast
    main = ast.parse((ROOT / "src/api/main.py").read_text(encoding="utf-8"))
    loop = next(n for n in ast.walk(main) if isinstance(n, ast.AsyncFunctionDef)
                and n.name == "_fusion_paper_regime_track_loop")
    assert not [c for c in ast.walk(loop) if isinstance(c, ast.Call)
                and getattr(c.func, "id", "") == "compute_today_track_ex"], (
        "compute_today_track_ex 直接调用了 —— 同步的 Supabase 读+写会把事件循环停住")
    assert "to_thread(compute_today_track_ex" in ast.unparse(loop)


def test_the_two_synchronous_requests_named_after_the_first_fix_are_off_the_loop_too():
    """S-863 / T-380:四处大的搬走之后,看门线程又点了两处各 5 秒的同步请求 —— CoinGecko 榜单、DefiLlama 收入。"""
    import ast
    tc = ast.parse((ROOT / "scripts/trending_collector.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tc) if isinstance(n, ast.AsyncFunctionDef) and n.name == "collect_trending")
    assert not [c for c in ast.walk(fn) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "trending_rows"]
    assert "asyncio.to_thread(trending_rows)" in ast.unparse(fn)
    main = ast.parse((ROOT / "src/api/main.py").read_text(encoding="utf-8"))
    loop = next(n for n in ast.walk(main) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_conviction_loop")
    assert not [c for c in ast.walk(loop) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "get_watchlist"]
    assert "to_thread(get_watchlist)" in ast.unparse(loop)
    ce = ast.parse((ROOT / "src/data/narrative/conviction_engine.py").read_text(encoding="utf-8"))
    rt = next(n for n in ast.walk(ce) if isinstance(n, ast.AsyncFunctionDef) and n.name == "resolve_and_track")
    assert not [c for c in ast.walk(rt) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_closes_by_date"]


def test_the_hourly_funding_average_is_off_the_loop():
    """11-14 15:46 与 16:46(同一个构建、相隔一小时):看门线程两次点到 `cis_tilt.py:160`(fund_means)各约 6–7 秒 ——
    不是部署后的一次性零头,是 `_cis_tilt_loop` 每小时把整个进程停一次。compute_path 早就在线程里,漏的是它前面这一步。"""
    import ast
    tree = ast.parse((ROOT / "src/data/signals/cis_tilt.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_fund_at")
    assert not [c for c in ast.walk(fn) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "fund_means"], "fund_means 又被直接调用了"
    assert "asyncio.to_thread(fund_means, rows, rebal_days)" in ast.unparse(fn)


def test_the_cis_input_assembly_is_off_the_loop_and_unchanged():
    """11-15 07:01:看门线程点到 `rebuild.py` 的 `_series` ← `_standard_outcomes_loop`(5.9 秒):`load_inputs` 读完库之后,
    对几十万行(资金费 50 万行起)逐名字各扫一遍,全在事件循环里。现在整段拼装进线程,并且先按键分组再取 —— 结果逐个相同。"""
    import ast
    import pandas as pd
    from src.data.cis import rebuild as rb
    tree = ast.parse((ROOT / "src/data/cis/rebuild.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "load_inputs")
    names = {c.func.id for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
    assert not names & {"_series", "col", "_assemble"}, f"load_inputs 直接调用了 {sorted(names & {'_series', 'col', '_assemble'})}"
    assert "asyncio.to_thread(_assemble," in ast.unparse(fn)
    days = [f"2026-01-{i:02d}" for i in range(1, 29)]
    mc = [{"coin_id": c, "d": d, "price": 1.0 + i + k, "mcap": 10.0 * (i + 1), "volume": 5.0 + k}
          for k, c in enumerate(("bitcoin", "ethereum")) for i, d in enumerate(days)]
    hl = [{"symbol": s, "trade_date": d, "high": 2.0 + i, "low": 0.5 + i} for s in ("BTC", "ETH") for i, d in enumerate(days)]
    fund = [{"symbol": s, "d": d, "funding_rate": 0.0001 * (i + 1)} for s in ("BTC", "ETH") for i, d in enumerate(days)]
    tf = [{"symbol": "SPY", "trade_date": d, "close": 500.0 + i, "high": 501.0 + i, "low": 499.0 + i, "volume": 1e6} for i, d in enumerate(days)]
    macro = [{"series": k, "d": d, "value": 10.0 + i} for k in ("fng", "vix", "total_mcap") for i, d in enumerate(days)]
    ptvl = [{"symbol": "AAVE", "d": d, "tvl_usd": 1e9 + i} for i, d in enumerate(days)]
    ctvl = [{"gecko_id": "arbitrum", "d": d, "tvl_usd": 2e9 + i} for i, d in enumerate(days)]
    out = rb._assemble(mc, hl, [], tf, macro, ptvl, ctvl, fund, [], {"BTC": "bitcoin", "ETH": "ethereum"}, [], ["SPY"],
                       pd.Timestamp("2026-01-28"))
    static, crypto, mig, tradfi, tvl, macro_s, funding = out
    assert crypto["ETH"][0].equals(rb._series(mc, "coin_id", "price", "ethereum"))
    assert crypto["BTC"][3].equals(rb._series(hl, "symbol", "high", "BTC"))
    assert tradfi["SPY"][0].equals(rb._series(tf, "symbol", "close", "SPY"))
    assert tvl["AAVE"].equals(rb._series(ptvl, "symbol", "tvl_usd", "AAVE")) and tvl["ARB"].equals(rb._series(ctvl, "gecko_id", "tvl_usd", "arbitrum"))
    assert funding["ETH"] == rb._series(fund, "symbol", "funding_rate", "ETH").to_dict() and len(tvl["OP"]) == 0


def test_the_schema_scan_walks_our_source_not_the_virtualenv_and_not_on_the_loop():
    """S-863 核验:`/internal/schema-drift` 把整个仓库(含线上的 .venv)用 rglob 走了两遍,在事件循环里各停 25–27 秒;
    preflight 每跑一次就请求它一次。现在只走生产目录、剪掉虚拟环境,而且在线程里走 —— 文件清单与原来逐个相同。"""
    import ast
    from src.api import schema_manifest as sm
    got = sm._prod_files()
    assert all(d.startswith("src/") for d in sm._PROD_DIRS), "下面只在 src/ 里对比旧走法;生产目录出了 src/ 这条对比要跟着改"
    old_way = [p for p in sorted((sm._ROOT / "src").rglob("*.py")) if sm._is_prod(p)]     # 整仓 rglob 太慢,不在测试里重演
    assert got == old_way and len(got) > 100, f"新旧走法的文件清单必须相同({len(got)} vs {len(old_way)})"
    assert not [p for p in got if ".venv" in p.parts or "site-packages" in p.parts]
    src = (ROOT / "src/api/schema_manifest.py").read_text(encoding="utf-8")
    assert src.count('_ROOT.rglob("*.py")') == 0 or "sorted(_ROOT.rglob" not in src.replace('`[p for p in sorted(_ROOT.rglob("*.py")) if _is_prod(p)]`', ""), (
        "整仓 rglob 回来了 —— 线上一次二十多秒")
    ri = ast.parse((ROOT / "src/api/routers/research_intake.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(ri) if isinstance(n, ast.AsyncFunctionDef) and n.name == "schema_drift")
    direct = [c.func.id for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
              and c.func.id in ("write_tables_by_provenance", "write_columns_by_provenance")]
    assert not direct, f"schema_drift 里直接调用了 {direct} —— 要走 asyncio.to_thread"


def test_a_real_block_on_a_real_loop_is_caught_with_the_blocking_line(monkeypatch):
    monkeypatch.setattr(ls, "STALL_S", 0.25)
    monkeypatch.setattr(ls, "SAMPLE_AT", (0.25, 0.6, 1.2))
    monkeypatch.setattr(ls, "SAMPLE_S", 0.05)
    monkeypatch.setattr(ls, "TICK_S", 0.02)
    ls.stop()
    ls.drain()

    def the_blocking_call():
        time.sleep(0.9)                                  # 同步睡:事件循环在这一行上一动不动

    async def main():
        assert ls.start() is True and ls.start() is False, "重复启动无害"
        for _ in range(5):
            await asyncio.sleep(0.05)
        the_blocking_call()
        for _ in range(12):                              # 让出控制权,看门线程看到循环又转了
            await asyncio.sleep(0.05)
        got = ls.drain()
        ls.stop()
        return got
    got = asyncio.run(main())
    for _ in range(40):                                  # 停了之后看门线程在下一拍退出
        if not ls.watching():
            break
        time.sleep(0.05)
    assert not ls.watching(), "stop() 之后线程要退出 —— 探针 / 测试进程里不能留一条一直在抓栈的线程"
    assert len(got) == 1, f"一次阻塞 = 一条记录,拿到 {len(got)}"
    assert 0.5 <= got[0]["lag_s"] <= 3.0, got[0]["lag_s"]
    assert "the_blocking_call" in ls.where(got[0]), ls.describe(got[0])
    assert ls.drain() == [], "取走即清"


def test_the_app_starts_the_watch_and_reports_both_stalls_and_quiet():
    src = (ROOT / "src" / "api" / "main.py").read_text(encoding="utf-8")
    i = src.index("async def _loop_stall_loop(")
    body = src[i:src.index("\n\n\n", i)]
    assert '_beat("_loop_stall_loop"' in body and "_record_loop_attempt(" in body, "卡顿要进心跳,也要进 loop_attempt"
    assert "drain()" in body and "describe(" in body
    assert body.count('"ok"') >= 1, "没有卡顿也要定期记一条 ok —— 否则「没卡」和「没在看」分不出来"
    assert "_ls.start()" in body and "_ls.stop()" in body, "看门线程跟着这条循环起、跟着它停"
    j = src.index("async def _start_loop_stall_watch(")
    handler = src[j:src.index("\n\n\n", j)]
    assert "create_task(_loop_stall_loop())" in handler
    assert "start()" not in handler, (
        "启动钩子里只许起那条 *_loop 任务:启动探针按名字跳过 *_loop(S-161),钩子里直接起线程的话,探针里也会跑")


def test_the_allocation_day_loop_is_off_the_event_loop():
    """12-09:`allocator.run_once` 里「每天 × 每本账」的证据窗口与 pod 状态是纯 CPU(pandas),两次启动各把进程停了 7–10 秒
    (看门线程点名 allocator.py forward_window ← _allocation_loop)。它必须在线程里跑。"""
    import ast
    tree = ast.parse((ROOT / "src/data/allocation/allocator.py").read_text(encoding="utf-8"))
    run = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "run_once")
    src = ast.unparse(run)
    assert "await asyncio.to_thread(_decide_all)" in src and "await asyncio.to_thread(nav_path" in src
    inner = next(n for n in ast.walk(run) if isinstance(n, ast.FunctionDef) and n.name == "_decide_all")
    assert "forward_window(" in ast.unparse(inner) and "pod_state(" in ast.unparse(inner), "重的那段在线程函数里"
    outside = [n for n in run.body if not (isinstance(n, ast.FunctionDef) and n.name == "_decide_all")]
    assert not any("pod_state(" in ast.unparse(n) for n in outside), "事件循环上不再直接算 pod 状态"


def test_the_standard_outcome_rows_are_computed_off_the_event_loop():
    """12-09 11:41:分配循环那一处修掉之后,看门线程点到下一个 —— `standard_outcomes.py` 的 `_ret` ← `_standard_outcomes_loop`
    (5.2 秒)。`outcome_rows` 是纯函数(逐名字 × 逐日取值),必须在线程里算;放进线程前后结果逐行相同。"""
    import ast
    import asyncio
    import pandas as pd
    from src.data.cis import standard_outcomes as so
    tree = ast.parse((ROOT / "src/data/cis/standard_outcomes.py").read_text(encoding="utf-8"))
    run = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "run_once")
    src = ast.unparse(run)
    assert "await asyncio.to_thread(outcome_rows," in src
    assert src.count("outcome_rows(") == 0, "事件循环上不再直接调用"
    idx = pd.date_range("2026-01-01", periods=120, freq="D")
    closes = {f"C{i}": pd.Series([100.0 + i + 0.5 * k for k in range(120)], index=idx) for i in range(12)}
    closes["BTC"] = pd.Series([50000.0 + 10 * k for k in range(120)], index=idx)
    classes = {k: "Crypto" for k in closes}
    points = {f"C{i}": [{"d": "2026-02-10", "signal": "NEUTRAL", "grade": "B", "provenance": "published"}] for i in range(12)}
    direct = so.outcome_rows(points, closes, classes, frozenset({"Equity"}), idx[-1])

    async def threaded():
        return await asyncio.to_thread(so.outcome_rows, points, closes, classes, frozenset({"Equity"}), idx[-1])
    strip = lambda rows: [{k: v for k, v in r.items() if k != "computed_at"} for r in rows]
    assert len(direct) == 12 and strip(asyncio.run(threaded())) == strip(direct)


def test_the_protocol_history_download_is_parsed_off_the_event_loop(monkeypatch):
    """S-986:12-09 15:16:42 整个进程停了 9.1 秒 —— `_fetch_defillama_tvl` 在事件循环上解压、解析一个协议的整段历史。
    行为判据,不看写法:取数那一步阻塞 0.4 秒的时候,循环上的另一个协程照常在走;换算结果与原来一致。"""
    import asyncio
    import time

    from src.data.market import protocol_engine as pe
    now = time.time()
    payload = {"tvl": [{"date": now - 40 * 86400, "totalLiquidityUSD": 1_000_000.0},
                       {"date": now - 7 * 86400, "totalLiquidityUSD": 2_000_000.0},
                       {"date": now - 3600, "totalLiquidityUSD": 3_000_000.0}],
               "currentChainTvls": {"Ethereum": 3_000_000.0, "borrowed": 9e9}, "mcap": 5, "category": "Lending"}
    seen = []

    def blocking(url, timeout=8):
        seen.append(url)
        time.sleep(0.4)                       # 同步阻塞:如果它跑在事件循环上,下面的计数器这 0.4 秒一下都走不了
        return 200, payload

    monkeypatch.setattr(pe, "_get_json_blocking", blocking)

    async def go():
        ticks = 0
        done = asyncio.Event()

        async def ticker():
            nonlocal ticks
            while not done.is_set():
                await asyncio.sleep(0.01)
                ticks += 1

        tk = asyncio.create_task(ticker())
        out = await pe._fetch_defillama_tvl("s986-test-slug")
        done.set()
        await tk
        return out, ticks

    out, ticks = asyncio.run(go())
    assert seen == ["https://api.llama.fi/protocol/s986-test-slug"]
    assert ticks >= 15, f"取数的 0.4 秒里循环只走了 {ticks} 下 —— 阻塞的那一步还在事件循环上"
    assert out["tvl"] == 3_000_000.0 and out["tvl_basis"] == "defillama_tvl"
    assert out["tvl_7d_ago"] == 2_000_000.0 and out["change_7d"] == 50.0
    assert out["tvl_30d_ago"] == 1_000_000.0 and out["change_30d"] == 200.0
    assert out["chains"] == ["Ethereum", "borrowed"] and out["mcap"] == 5 and out["category"] == "Lending"

    monkeypatch.setattr(pe, "_get_json_blocking", lambda url, timeout=8: (404, None))
    assert asyncio.run(pe._fetch_defillama_tvl("s986-missing")) is None          # 读不到 = 不知道,不是 0
    monkeypatch.setattr(pe, "_get_json_blocking", lambda url, timeout=8: (200, ["not", "a", "dict"]))
    assert asyncio.run(pe._fetch_defillama_tvl("s986-odd")) is None
