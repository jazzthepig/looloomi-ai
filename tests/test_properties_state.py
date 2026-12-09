"""属性测试 · 状态层、提醒、挑选力与权重(12-09;工具与写法见 tests/_prop.py 与 test_properties_records.py)。

这一份管纯函数:按时点(未来改不了过去)、提醒只发一次、打乱只换主人不改分布、权重加总为 1、分位在 [0, 1]。
能证明的在 docstring 里写一句证明;随机例是用来找反例的,不是证明本身。
"""
from __future__ import annotations

import asyncio
import datetime as dt
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests._prop import close, forall, patched  # noqa: E402

D0 = dt.date(2026, 10, 1)


def _iso(i: int) -> str:
    return (D0 + dt.timedelta(days=i)).isoformat()


# ── 1. 状态:按时点 ────────────────────────────────────────────────────────────────────────────────────────

@forall(n=300, seed=51)
def test_state_label_carry_uses_only_the_recent_past(rng):
    """不变量:给当天打标的向量里,沿用的特征来自**严格更早**、且不超过 N 天的那一天;最新的齐全日 = 按定义逐日判出来的最后一天;
    训练矩阵只含 13 维当天齐全的日子(沿用值不进训练)。
    来自:12-08 —— VIX 周末没值,状态地图周末从不打标(近 14 天只写了 6 天)。"""
    from src.data.state import state_map as sm
    carry = {"macro:vix": rng.randint(1, 4)}
    rows = []
    for i in range(rng.randint(1, 14)):
        f = {k: (rng.uniform(-1, 1) if rng.random() < 0.9 else None) for k in sm.FEATURES}
        if rng.random() < 0.4:
            f["macro:vix"] = None
        rows.append({"d": _iso(i), "f": {k: v for k, v in f.items() if v is not None or rng.random() < 0.5}})
    got = sm.latest_vector(rows, carry)
    want, last_seen = None, {}
    for r in rows:                                               # 按定义重算一遍(对照实现)
        vec, used = [], {}
        for k in sm.FEATURES:
            x = r["f"].get(k)
            if isinstance(x, (int, float)):
                vec.append(float(x))
                last_seen[k] = (r["d"], float(x))
            elif k in carry and k in last_seen and \
                    (dt.date.fromisoformat(r["d"]) - dt.date.fromisoformat(last_seen[k][0])).days <= carry[k]:
                vec.append(last_seen[k][1])
                used[k] = last_seen[k][0]
            else:
                vec = None
                break
        if vec is not None:
            want = (r["d"], vec, used)
    assert got == want
    if got:
        d, _, used = got
        assert all(src < d and (dt.date.fromisoformat(d) - dt.date.fromisoformat(src)).days <= carry[k] for k, src in used.items())
        assert set(used) <= set(carry), "只有登记为休市的特征才沿用"
    ds, X = sm.matrix(rows)
    full = [r["d"] for r in rows if all(isinstance(r["f"].get(k), (int, float)) for k in sm.FEATURES)]
    assert ds == full and X.shape == (len(full), len(sm.FEATURES))


def test_cycle_row_is_done_only_when_enough_components_landed():
    """不变量(穷举 0 … 9 个分量 × 版本对 / 不对):「已写完」⇔ 版本对 且 分量数 ≥ MIN_COMPONENTS。
    来自:12-09 —— 00:13 UTC 只到了 1 / 9 个分量,12-07 那行被记成写完,定格 23 小时。"""
    import src.api.store as store
    import src.data.state.cycle_vector as cv
    import src.data.style.header as hdr
    from tests.test_cycle_vector import _synth
    state, macro = _synth(400)
    for n in range(0, 10):
        for same in (True, False):
            async def read_all(t, params, n=n, same=same):
                if t == cv.TABLE:
                    return [{"d": "2020-02-04", "code_ref": cv.CODE_REF if same else "old", "n_components": n}]
                return state if t == "state_daily" else macro

            async def ups(t, rows, on_conflict):
                return True
            with patched(hdr, _read_all=read_all), patched(store, supabase_upsert_table=ups):
                r = asyncio.run(cv.run_once(dt.datetime(2020, 2, 5, 9, 0, tzinfo=dt.timezone.utc)))
            assert (r.get("status") == "already_done") == (same and n >= cv.MIN_COMPONENTS), (n, same, r.get("status"))


@forall(n=4, seed=52)
def test_field_speed_is_point_in_time_and_concentration_is_a_share(rng):
    """不变量:① 只给前 c 天算出来的读数 = 给全部天数算出来的前 c 条(未来改不了过去);② 档位 = state_of(分位);
    ③ 5 天速度的「最大一维占比」∈ (0, 1],且那一维确实是当天 |z| 最大的之一。
    证明(①):每个统计量在打完当天的分之后才吸收当天的值(Welford / 插入排序都在读之后写),所以第 t 条只依赖前 t 天。
    来自:S-974 的预注册(按时点)+ 12-08(12-07 的因子维「剧烈」58% 来自一个坏值)。"""
    from src.data.state import state_shift as ss
    from tests.test_state_shift import _rows
    rows = _rows(520, seed=rng.randint(1, 99))
    full = ss.shift_series(rows)
    c = rng.randint(380, 519)
    part = ss.shift_series(rows[:c])
    for x, y in zip(part, full[:c]):
        assert (x["d"], x["p5"], x["pc5"], x["pr5"], x["speeds"], x["state"], x["movers"]) == \
               (y["d"], y["p5"], y["pc5"], y["pr5"], y["speeds"], y["state"], y["movers"]), x["d"]
    for rec in full:
        assert rec["state"] == ss.state_of(rec["p5"]) and rec["cause_state"] == ss.state_of(rec["pc5"])
        for space in ("all", "cause", "reflect"):
            sp = rec["speeds"][f"{space}_5"]
            if sp.get("top1") is not None:
                assert 0 < sp["top1"] <= 1 + 1e-9 and sp["top1_key"] in ss.KEYS
        if rec["movers"] and rec["speeds"]["all_5"].get("top1_key"):
            assert close(abs(rec["movers"][0]["z"]), max(abs(m["z"]) for m in rec["movers"]))


# ── 2. ⓪ 提醒:一件事只说一次 ──────────────────────────────────────────────────────────────────────────────

@forall(n=400, seed=61)
def test_a_sent_prompt_is_never_sent_again(rng):
    """不变量:把这一轮的新提醒记成已发,再跑同一批读数 ⇒ 一条都不出;「一次性」的几类(清单翻转 / 到期 / 场剧烈)换一天也不再出。
    证明:fresh 只放行 (去重日, kind, key) 不在已发集合里的;已发集合并上它放行的那些之后,同一批的每一条都在集合里。"""
    from src.data.execution import zero_prompt as Z
    kinds = sorted(Z.ONCE_KINDS) + ["trigger", "narrative"]
    prompts = [{"kind": rng.choice(kinds), "key": rng.choice("abc"), "text": "t"} for _ in range(rng.randint(0, 8))]
    d = D0 + dt.timedelta(days=rng.randint(0, 30))
    sent = {(rng.choice(["-", d.isoformat()]), rng.choice(kinds), rng.choice("abc")) for _ in range(rng.randint(0, 4))}
    new = Z.fresh(prompts, d, sent)
    sent2 = sent | {(p["_dedupe_d"], p["kind"], p["key"]) for p in new}
    assert Z.fresh(prompts, d, sent2) == []
    later = Z.fresh(prompts, d + dt.timedelta(days=1), sent2)
    assert all(p["kind"] not in Z.ONCE_KINDS for p in later), "一次性的提醒换一天又出来了"


@forall(n=400, seed=62)
def test_field_jolt_is_keyed_by_the_first_day_of_its_episode(rng):
    """不变量:最后一天在「剧烈」⇒ 恰好一条提醒,key = 这一段连续剧烈的第一天(所以一段只发一次);最后一天不是 d 或不剧烈 ⇒ 没有。
    来自:S-974 → ⓪ 提醒(field_jolt)。"""
    from src.data.execution import zero_prompt as Z
    n = rng.randint(1, 10)
    seq = [rng.choice(["calm", "moving", "jolt", "jolt"]) for _ in range(n)]
    cseq = [rng.choice(["calm", "jolt"]) for _ in range(n)]
    rows = [{"d": _iso(i), "state": s, "cause_state": c, "p5": 0.97, "pc5": 0.96, "pr5": 0.5,
             "movers": [{"zh": "x", "z": 3.0}]} for i, (s, c) in enumerate(zip(seq, cseq))]
    d = D0 + dt.timedelta(days=n - 1 + rng.choice([0, 0, 0, 1]))
    got = {p["key"] for p in Z.field_prompts(rows, d, None)}
    want = set()
    if d == D0 + dt.timedelta(days=n - 1):
        for space, s in (("all", seq), ("cause", cseq)):
            if s[-1] == "jolt":
                i = n - 1
                while i > 0 and s[i - 1] == "jolt":
                    i -= 1
                want.add(f"{space}:{_iso(i)}")
    assert got == want


# ── 3. 挑选力看板:尺本身的性质 ────────────────────────────────────────────────────────────────────────────

@forall(n=400, seed=71)
def test_spread_ruler_is_antisymmetric_and_order_only(rng):
    """不变量:① 把分全部取负 ⇒ 差取负(顶与底对调);② 分做任意严格单调变换 ⇒ 差不变(尺只看排序);
    ③ 方向分:差 = 方向 × 超额的均值,对超额线性。分互不相同、名字 ≥ 9 个时成立。"""
    from src.data.evaluation import selection_board as sb
    names = [f"N{i:02d}" for i in range(rng.randint(9, 25))]
    sc = {n: rng.uniform(-3, 3) for n in names}
    x = {n: rng.uniform(-0.3, 0.3) for n in names}
    s = sb.day_spread(sc, x, "continuous")
    assert close(sb.day_spread({n: -v for n, v in sc.items()}, x, "continuous"), -s)
    assert close(sb.day_spread({n: math.exp(v) + 2 * v for n, v in sc.items()}, x, "continuous"), s)
    dr = {n: rng.choice([-1.0, 0.0, 1.0]) for n in names}
    a = sb.day_spread(dr, x, "directional")
    if a is not None:
        assert close(sb.day_spread(dr, {n: 2 * v for n, v in x.items()}, "directional"), 2 * a)
        assert close(sb.day_spread({n: -v for n, v in dr.items()}, x, "directional"), -a)


@forall(n=300, seed=72)
def test_null_shuffle_only_changes_who_holds_which_score(rng):
    """不变量:固定置换是当天在场名字上的一个双射 —— 分的多重集不变;同一组键 ⇒ 同一个映射(分的持续性留在本底里);
    本底分位与正的天数占比都在 [0, 1]。"""
    from src.data.evaluation import selection_board as sb
    names = [f"N{i:02d}" for i in range(rng.randint(9, 20))]
    keys = {n: rng.random() for n in names}
    day = {n: rng.uniform(-2, 2) for n in rng.sample(names, rng.randint(9, len(names)))}
    p = sb._permuted(day, keys)
    assert sorted(p.values()) == sorted(day.values()) and set(p) == set(day) and p == sb._permuted(dict(day), keys)
    days = [(_iso(i), {n: rng.uniform(-2, 2) for n in names}, {n: rng.uniform(-0.2, 0.2) for n in names}) for i in range(5)]
    st = sb.window_stats(days, "continuous", n_null=20, seed=rng.randint(0, 9))
    assert 0 <= st["null_pct"] <= 1 and 0 <= st["pos_share"] <= 1 and st["n_days"] == 5


@forall(n=300, seed=73)
def test_percentile_and_p_values_stay_in_range_and_mirror(rng):
    """不变量:分位 ∈ [0, 1];单侧 p ∈ [1/(n+1), 1](永不为 0);把实际值与零分布同时取负 ⇒ 分位变成 1 − 分位(中秩的对称性)。
    证明(镜像):#{x < a} + #{x = a}/2 与 #{−x < −a} + #{x = a}/2 = #{x > a} + #{x = a}/2 相加 = n。"""
    from src.data.evaluation import apparatus as ap
    null = [rng.choice([rng.uniform(-1, 1), 0.0, 0.5]) for _ in range(rng.randint(1, 40))]
    a = rng.choice([rng.uniform(-1.5, 1.5), 0.0, 0.5])
    q = ap.percentile_of(a, null)
    assert 0 <= q <= 1 and close(q + ap.percentile_of(-a, [-v for v in null]), 1.0)
    for p in (ap.p_upper(a, null), ap.p_lower(a, null)):
        assert 1 / (len(null) + 1) - 1e-12 <= p <= 1
    assert ap.percentile_of(float("nan"), null) is None and ap.percentile_of(a, []) is None


# ── 4. 权重:加总、上限、钉住 ──────────────────────────────────────────────────────────────────────────────

@forall(n=500, seed=81)
def test_capped_weights_sum_to_one_respect_the_cap_and_keep_order(rng):
    """不变量:权重加总 = 1;没有一个超过上限;市值大的权重不小于市值小的(压上限不换序)。
    证明(加总):每一轮 固定的 + 剩余份额 × 归一化 = Σfixed + (1 − Σfixed) = 1;轮数 ≤ n + 1 因为每轮至少多固定一个。"""
    from src.data.signals.core_cap import capped_weights
    n = rng.randint(1, 24)
    mcap = {f"C{i}": 10 ** rng.uniform(0, 6) for i in range(n)}
    cap = rng.choice([1.0, 0.4, 0.25, max(0.4, 1.0 / n)])
    if n * cap < 1:
        return
    w = capped_weights(mcap, rng.choice([1.0, 0.5]), cap)
    assert close(sum(w.values()), 1.0, 1e-9) and max(w.values()) <= cap + 1e-9 and min(w.values()) > 0
    order = sorted(mcap, key=mcap.get)
    assert all(w[a] <= w[b] + 1e-12 for a, b in zip(order, order[1:]))


@forall(n=500, seed=82)
def test_tilts_move_weight_around_without_creating_any(rng):
    """不变量:① CIS 倾斜后加总仍 = 1,z 全为 0 ⇒ 与 ① 相同;② 钉住的名字权重一分不动、总和不变、z 越高的非钉住名字相对 ① 越多;
    ③ 截面 z 均值 0、样本标准差 1;资金费 z = −z(费率)。
    证明(②):非钉住的在「剩余份额」内归一化 ⇒ Σ = Σ钉住 + 剩余份额 = Σ①。"""
    from src.data.signals import cis_tilt as ct
    names = [f"C{i}" for i in range(rng.randint(3, 20))]
    raw = {n: rng.uniform(0.01, 1) for n in names}
    tot = sum(raw.values())
    w = {n: v / tot for n, v in raw.items()}
    scores = {n: (rng.uniform(0, 100) if rng.random() < 0.85 else None) for n in names}
    z = ct.cis_z(scores, names)
    have = [z[n] for n in names if scores[n] is not None]
    if len(have) >= 2 and any(abs(v) > 0 for v in have):
        assert close(sum(have), 0.0, 1e-9) and close(sum(v * v for v in have) / (len(have) - 1), 1.0, 1e-9)
    assert all(z[n] == 0.0 for n in names if scores[n] is None), "缺分 ⇒ 不倾斜"
    t = ct.tilted_weights(w, z, cap=1.0)
    assert close(sum(t.values()), 1.0, 1e-9)
    t0 = ct.tilted_weights(w, {n: 0.0 for n in names}, cap=1.0)
    assert all(close(t0[n], w[n], 1e-9) for n in names)
    pinned = tuple(names[:2])
    pt = ct.pinned_tilt(w, z, pinned=pinned)
    assert all(pt[n] == w[n] for n in pinned) and close(sum(pt.values()), 1.0, 1e-9)
    rest = [n for n in names if n not in pinned]
    hi, lo = max(rest, key=lambda n: z[n]), min(rest, key=lambda n: z[n])
    assert pt[hi] / w[hi] >= pt[lo] / w[lo] - 1e-12
    fz = ct.funding_z({n: scores[n] for n in rest}, rest)
    zz = ct.cis_z({n: scores[n] for n in rest}, rest)
    assert all(close(fz[n], -zz[n]) for n in rest)


def test_idle_is_not_a_refusal_for_the_hl_book():
    """不变量:昨天那根已经记过 ⇒ ok 且不是拒绝(没活干 ≠ 拒绝)。来自:12-08 —— 每天 23 轮被记成 refused,与真拒绝混在一起。"""
    import pandas as pd
    from src.data.signals import hl_book_daily as hb
    target = pd.Timestamp.now(tz="UTC").tz_localize(None).normalize() - pd.Timedelta(days=1)

    async def recent(n):
        return [{"d": target.date().isoformat(), "is_decision": False, "jev_error": None}]
    with patched(hb, _read_recent=recent):
        r = asyncio.run(hb.run_once())
    assert r["ok"] and not r["refused"] and r["written"] == 0 and r.get("skipped")


if __name__ == "__main__":
    import inspect
    fns = [f for n, f in sorted(globals().items()) if n.startswith("test_") and inspect.isfunction(f)]
    for f in fns:
        f()
        print(f"  ✓ {f.__name__}")
    print(f"\n✅ {len(fns)}/{len(fns)} passed")
