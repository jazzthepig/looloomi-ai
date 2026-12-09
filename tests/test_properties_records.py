"""属性测试 · 记录与证据管道(12-09,Jazz「把修过的每一个 bug 都变成属性测试;找出隐式不变量,证明或找反例」)。

每条属性 = 一句对所有输入都该成立的话 + 几百个固定种子的随机例。docstring 第一行写不变量,「来自」写它是从哪个 bug 来的。
反例 = 断言信息里的「第几例 / 种子」,`tests._prop.replay(test, case)` 原样重放。

这一份管:NAV 记录(冻结 / 续乘 / 回放水位)、30 天结算的两条腿、预测结算的窗口、摄取的日界。
"""
from __future__ import annotations

import asyncio
import datetime as dt
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests._prop import close, forall, patched  # noqa: E402

D0 = dt.date(2026, 9, 1)


def _days(n: int) -> list[str]:
    return [(D0 + dt.timedelta(days=i)).isoformat() for i in range(n)]


# ── 1. 前向记录:冻结的不改、表里的 nav 是一条链(含回放 → 前向的接缝) ─────────────────────────────────────────

@forall(n=250, seed=11)
def test_table_nav_is_one_chain_across_replay_and_forward_after_any_run_sequence(rng):
    """不变量:任意多轮「整条重算 → lock_rows → upsert」之后,每个 key 在表里相邻两行都有 nav_t = nav_{t−1}(1 + ret_t);
    冻结的前向行(d ≤ 今天 − 2、已在表里)一个字节不变。
    来自:12-09 实测回放 | 前向接缝 —— meta_knn 63%、pl_v3_replay 5.3%、mult_v2_replay 2.0%(回放每天重算、前向第一行不动)。"""
    from src.data.accounting.forward_lock import cutoff, is_forward, lock_rows
    n_total, inc_i = 40, rng.randint(5, 15)
    days = _days(n_total)
    arms = ["a", "b"][:rng.randint(1, 2)]
    base = {arm: [rng.uniform(-0.05, 0.05) for _ in range(n_total)] for arm in arms}
    table: dict[tuple[str, str], dict] = {}
    t = inc_i + rng.randint(1, 3)                       # 「今天」的下标;本轮算到 t − 1
    while t <= n_total:
        today = D0 + dt.timedelta(days=t)
        rows = []
        for arm in arms:
            # 回放段每轮都被上游修订一遍;前向段最近几天也可能变(冻结的那些变了也不该写进去)
            rets = [r + (rng.uniform(-0.01, 0.01) if (i < inc_i or rng.random() < 0.3) else 0.0) for i, r in enumerate(base[arm])]
            nav = 1.0
            for i in range(t):
                nav *= 1 + rets[i]
                rows.append({"d": days[i], "arm": arm, "ret": rets[i], "nav": nav, "inception": days[inc_i]})
        fwd = [r for r in rows if is_forward(r)]
        start = min(r["d"] for r in fwd)
        stored = [dict(v) for v in table.values() if v["d"] >= start]
        before = {k: dict(v) for k, v in table.items()}
        out, _ = lock_rows(rows, stored, "arm", today)
        cut = cutoff(today)
        for r in out:
            if is_forward(r) and r["d"] <= cut:
                assert (r["arm"], r["d"]) not in before, f"冻结的行被改写:{r['arm']} {r['d']}"
            table[(r["arm"], r["d"])] = dict(r)
        for k, v in before.items():
            if v["d"] >= days[inc_i] and v["d"] <= cut:
                assert table[k] == v, f"冻结的行变了:{k}"
        for arm in arms:
            seq = sorted((v for (a, _), v in table.items() if a == arm), key=lambda v: v["d"])
            for p, c in zip(seq, seq[1:]):
                assert close(c["nav"], p["nav"] * (1 + c["ret"]), 1e-7), \
                    f"{arm} {c['d']}:nav {c['nav']:.8f} ≠ 前一行 {p['nav']:.8f} × (1 + {c['ret']:.6f})(今天 {today})"
        t += rng.randint(1, 4)                          # 循环可能宕几天:晚到的行补写,不改已有的


@forall(n=300, seed=12)
def test_appended_row_ret_is_the_move_between_stored_marks(rng):
    """不变量:只追加的前向账本里,新行的 ret = 新行 nav ÷ 表里上一行 nav − 1(表里 nav 的日变化 = ret);写过的日子不出现。
    来自:12-09 实测 forward_book_nav 1,247 行里 158 行 nav 的日变化 ≠ ret(传统资产收盘晚到 ⇒ 重算的昨天 ≠ 记下的昨天)。"""
    from src.data.universe.project_x import append_rows
    n = rng.randint(3, 20)
    idx = pd.date_range("2026-11-01", periods=n, freq="D")
    path, v = [], 1.0
    for _ in range(n):
        v *= 1 + rng.uniform(-0.04, 0.04)
        path.append(v)
    nav = pd.Series(path, index=idx)
    k = rng.randint(0, n - 2)
    done_last = idx[k].date().isoformat()
    cutoff = idx[rng.randint(k, n - 1)].date().isoformat()
    stored_last = path[k] * (1 + rng.uniform(-0.01, 0.01))          # 表里记下的那天 ≠ 今天重算出来的那天
    rows = append_rows("b", "A", nav, done_last, "2026-11-01", "r", cutoff, stored_last=stored_last)
    assert all(done_last < r["d"] <= cutoff for r in rows), "写过的日子 / 截止之后的日子不该出现"
    prev = stored_last
    for r in rows:
        assert close(r["nav"], prev * (1 + r["ret"]), 1e-9), f"{r['d']}:ret 对的不是表里的上一行"
        prev = r["nav"]
    assert [r["nav"] for r in rows] == [float(path[i]) for i in range(k + 1, k + 1 + len(rows))], "nav 仍取重算的水位(读的人读 nav)"


# ── 2. 30 天结算:收益的两条腿同源 ─────────────────────────────────────────────────────────────────────────

class _Prices:
    """每个源一个价位区间:ohlcv ≈ 100、外部源 ≈ 1000、落库价 ≈ 3 —— 两条腿不同源,收益会是 ±90% / +900% 级别,一眼可见。"""

    def __init__(self, rng, syms, days):
        self.oh = {(s, d): rng.uniform(90, 110) for s in syms for d in days if rng.random() < 0.6}
        self.ext = {(s, d): rng.uniform(900, 1100) for s in syms for d in days if rng.random() < 0.6}


@forall(n=200, seed=21)
def test_resolved_return_never_mixes_price_sources(rng):
    """不变量:结算出的 30 天收益,入口与出口取自同一个价源;配不成对 ⇒ 不可量(且不再记成 cross_source),不拼接。
    来自:S-976 —— 落库价当入口、ohlcv 当出口,08-18 起 ~260 条全记成 UNMEASURABLE,公开准确率停在 8 月。"""
    from src.data.signals import outcome_tracker as ot
    now = dt.datetime.now(dt.timezone.utc)
    sig_dt = (now - dt.timedelta(days=rng.randint(31, 60))).replace(hour=0, minute=0, second=0, microsecond=0)
    tgt = sig_dt + dt.timedelta(days=ot.OUTCOME_LOOKBACK_DAYS)
    tradfi_cls = sorted(ot._TRADFI_CLASSES)[0]
    syms = ["AAA", "BBB", "CCC", ot._CRYPTO_BENCH, ot._TRADFI_BENCH]
    px = _Prices(rng, syms, [sig_dt.date(), tgt.date()])
    pending = [{"id": i + 1, "symbol": rng.choice(syms[:3]), "asset_class": rng.choice(["crypto", tradfi_cls]),
                "entry_price": rng.choice([None, rng.uniform(1, 5)]), "signal_date": sig_dt.isoformat(), "signal": "OUTPERFORM"}
               for i in range(rng.randint(1, 4))]
    patches: dict[int, dict] = {}

    async def get_pending(client, limit):
        return pending

    async def oh(client, symbol, target, window_days=4):
        return px.oh.get((symbol.upper(), target.date()))

    async def cg(symbol, target, age_days):
        return px.ext.get((symbol.upper(), target.date()))

    def yf(symbol, target):
        return px.ext.get((symbol.upper(), target.date()))

    async def patch(client, row_id, data):
        patches[row_id] = data
        return True

    with patched(ot, _SB_URL="https://x.supabase.co", _SB_KEY="k", _sb_get_pending=get_pending, _ohlcv_close_at=oh,
                 _crypto_price_at=cg, _tradfi_price_at_sync=yf, _sb_patch=patch):
        asyncio.run(ot.run_outcome_tracker(dry_run=False, limit=10))
    for sid, p in patches.items():
        src = p.get("outcome_source") or ""
        assert not src.startswith("cross_source"), f"#{sid} 仍记成跨源:{src}"
        if p.get("return_pct_30d") is not None:
            assert abs(p["return_pct_30d"]) < 30, f"#{sid} 收益 {p['return_pct_30d']:.1f}% —— 两条腿不同源({src})"
            assert "signal_entry_price" not in src, f"#{sid} 用了落库价当一条腿:{src}"
        if p.get("alpha_30d") is not None:
            assert abs(p["alpha_30d"]) < 60, f"#{sid} alpha {p['alpha_30d']:.1f}% —— 基准两条腿不同源({src})"
        if p.get("outcome_30d") == "UNMEASURABLE":
            assert p.get("return_pct_30d") is None and p.get("alpha_30d") is None


@forall(n=300, seed=22)
def test_prediction_legs_come_as_a_pair_from_one_source(rng):
    """不变量:预测结算的入口 / 出口成对取自一个源 —— 库里两头都有用库里的,否则外部源两头都有用外部的,否则不结。
    来自:S-976 补注(每条腿各自回退到外部源 = S-241 的形状又一次)。"""
    from src.data.signals import prediction_resolver as pr
    e = dt.datetime(2026, 8, 10, tzinfo=dt.timezone.utc)
    x = e + dt.timedelta(days=30)
    oh = {d: rng.uniform(90, 110) for d in (e.date(), x.date()) if rng.random() < 0.6}
    ext = {d: rng.uniform(900, 1100) for d in (e.date(), x.date()) if rng.random() < 0.6}

    async def f_oh(client, sym, when, window_days=4):
        return oh.get(when.date()) if sym == "SOL" else None

    async def f_cg(sym, when, age):
        return ext.get(when.date()) if sym == "SOL" else None

    with patched(pr, _ohlcv_close_at=f_oh, _crypto_price_at=f_cg):
        ret, _, _, exit_px = asyncio.run(pr._resolve_alpha(None, "SOL", "crypto", e, 30, {}))
    if len(oh) == 2:
        assert close(ret, oh[x.date()] / oh[e.date()] - 1) and exit_px == oh[x.date()]
    elif len(ext) == 2:
        assert close(ret, ext[x.date()] / ext[e.date()] - 1) and exit_px == ext[x.date()]
    else:
        assert ret is None, f"配不成对却结了:ret {ret}"


# ── 3. 预测结算:有方向、取得到价的,不会被别的行挡住 ──────────────────────────────────────────────────────────

class _Resp:
    def __init__(self, status, data=None):
        self.status_code, self._d = status, data if data is not None else []

    def json(self):
        return self._d


@forall(n=200, seed=31)
def test_directional_resolvable_predictions_are_never_starved(rng):
    """不变量:一轮写出的条数 = min(limit, 前 4 × limit 条「有方向、未结」里取得到价的条数);中性行与已结的行一条不写。
    来自:S-976 补注 —— 中性行从不进结果表 ⇒ 每轮的窗口都是同一批最老的中性行,conviction 08-21 起一条没结。"""
    from src.data.signals import prediction_resolver as pr
    limit = rng.randint(1, 5)
    rows = [{"id": i, "symbol": rng.choice(["OK", "DEAD"]), "snapshot_date": "2026-08-%02d" % rng.randint(1, 28),
             "direction": rng.choice(["long", "short", "neutral", "neutral", "neutral"])} for i in range(1, rng.randint(2, 60))]
    rows.sort(key=lambda r: (r["snapshot_date"], r["id"]))
    done = {str(r["id"]) for r in rows if rng.random() < 0.2}
    posts: list[str] = []

    class Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None, headers=None, timeout=None):
            first = (params or {}).get("offset") == "0"
            if url.endswith("/prediction_outcomes"):
                return _Resp(200, [{"ref_id": i} for i in sorted(done)] if first else [])
            return _Resp(200, rows if first else [])

        async def post(self, url, params=None, content=None, headers=None, timeout=None):
            posts.append(content)
            return _Resp(201)

    async def alpha(client, sym, cls, when, horizon, cache):
        return (None, None, None, None) if sym == "DEAD" else (0.05, 0.0, 0.05, 1.0)

    with patched(pr.httpx, AsyncClient=Client), patched(pr, _SB_URL="https://x.supabase.co", _SB_KEY="k",
                                                        refuse_write=lambda *_: None, _resolve_alpha=alpha):
        res = asyncio.run(pr.resolve_source("conviction", limit=limit, dry_run=False))
    cand = [r for r in rows if str(r["id"]) not in done and r["direction"] != "neutral"][:limit * 4]
    want, n = [], 0
    for r in cand:
        if n >= limit:
            break
        if r["symbol"] == "OK":
            want.append(r["id"])
            n += 1
    got = sorted(int(__import__("json").loads(c)[0]["ref_id"] if c.strip().startswith("[") else __import__("json").loads(c)["ref_id"])
                 for c in posts)
    assert res["status"] == "ok" and got == sorted(want), f"limit {limit}:写了 {got},该写 {sorted(want)}"


# ── 4. 摄取:日界 ───────────────────────────────────────────────────────────────────────────────────────────

@forall(n=400, seed=41)
def test_gdelt_never_stores_a_day_that_is_not_over(rng):
    """不变量:给了 today,存下的每一行 d ≤ today(= 最晚是昨天那一整天);行数 = 已收完的合法日子数。
    来自:12-08 —— GDELT 回一个「今天」的边界点,被存成 d = 明天、值是噪声(conflict 14.3 对 7–9),S-974 的 12-07 前向行吃到它。"""
    from src.data.market import political_intensity as pi
    today = D0 + dt.timedelta(days=rng.randint(0, 400))
    pts, n_ok = [], 0
    for _ in range(rng.randint(0, 30)):
        if rng.random() < 0.1:
            pts.append({"date": "garbage", "value": 1})
            continue
        day = today + dt.timedelta(days=rng.randint(-20, 2))
        pts.append({"date": day.strftime("%Y%m%dT000000Z"), "value": rng.uniform(-5, 20)})
        n_ok += day < today
    rows = pi.gdelt_rows({"timeline": [{"data": pts}]}, "conflict", today=today)
    assert len(rows) == n_ok and all(r["d"] <= today.isoformat() for r in rows), f"today {today}:{[r['d'] for r in rows][-3:]}"


@forall(n=200, seed=42)
def test_every_stale_series_gets_its_turn(rng):
    """不变量:把 rot 推进一圈,每一条落后的序列都至少被排到一次(坏的那几条挡不住别的)。
    来自:S-863 —— 三条一直不通的序列排在队首,其余的被饿死。"""
    from src.data.market import political_intensity as pi
    series = pi.all_series()
    today = D0 + dt.timedelta(days=rng.randint(0, 200))
    last = {t: (today - dt.timedelta(days=rng.randint(-1, 5))).isoformat() for t in series if rng.random() < 0.8}
    stale = {t for t in series if t not in last or last[t] < today.isoformat()}
    seen: set[str] = set()
    for k in range(len(series) + 1):
        got = pi.due_topics(last, today, series, rot=k * pi.GDELT_PER_ROUND)
        assert len(got) <= pi.GDELT_PER_ROUND and set(got) <= stale
        seen |= set(got)
    assert seen == stale, f"没轮到:{sorted(stale - seen)[:4]}"


def test_public_accuracy_counts_resolved_calls_not_exited_ones():
    """不变量(接线):信号流准确率的分母 = 30 天结算了的(alpha_30d 非空),不是退出了的。来自:S-976。"""
    src = (ROOT / "src/api/routers/signals.py").read_text(encoding="utf-8")
    seg = src[src.index("# ── Tracked Calls"):]
    seg = seg[:seg.index("accuracy = {")]
    assert '"alpha_30d": "not.is.null"' in seg and '"exit_date": "not.is.null"' not in seg


if __name__ == "__main__":
    import inspect
    fns = [f for n, f in sorted(globals().items()) if n.startswith("test_") and inspect.isfunction(f)]
    for f in fns:
        f()
        print(f"  ✓ {f.__name__}")
    print(f"\n✅ {len(fns)}/{len(fns)} passed")
