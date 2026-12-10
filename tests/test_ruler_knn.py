"""S-1001:状态向量上的三把尺 —— 旧尺与线上逐位相同;掩码尺不把「没有这一维」当成距离;七组等权;不偷看;命题能进台账。"""
from __future__ import annotations

import datetime as dt
import inspect
import random

import pytest

import src.data.execution.exposure_decision as X
from src.data.evaluation import scenario_ledger as SL
from src.data.state import ruler_knn as R
from src.data.vector.market_state import DIMS, HELD_DIMS

N = len(DIMS)


def _days(n: int, start: dt.date = dt.date(2023, 1, 1)) -> list[str]:
    return [(start + dt.timedelta(days=i)).isoformat() for i in range(n)]


def _world(rng: random.Random, n: int = 420, holes: float = 0.25):
    days = _days(n)
    closes, p = {}, 100.0
    for d in days:
        p *= 1.0 + rng.gauss(0, 0.03)
        closes[d] = p
    full = {d: [None if rng.random() < holes else rng.gauss(0, 1.5) for _ in range(N)] for d in days}
    legacy = {d: [round(x or 0.0, 4) for x in v] for d, v in full.items()}
    return days, closes, legacy, full


# ── 旧尺:和线上现行的近邻臂是同一个数 ─────────────────────────────────────────────

def test_the_legacy_ruler_reproduces_the_live_arm_exactly():
    rng = random.Random(1001)
    for _ in range(25):
        days, closes, legacy, _ = _world(rng, n=260)
        d = days[-1]
        fwd = X.forward_returns({k: v for k, v in closes.items() if k < d})
        assert fwd == R.forward_returns({k: v for k, v in closes.items() if k < d}, X.HORIZON_D)
        cutoff = (dt.date.fromisoformat(d) - dt.timedelta(days=X.KNN_EXCLUDE_DAYS)).isoformat()
        cut = {k: v for k, v in legacy.items() if k <= cutoff}
        k = rng.choice([10, 40, 400])                     # 400 > 候选数:两边都要退回基率
        live = X.knn_rates(cut, fwd, legacy[d], k=k)
        near = R.nearest(legacy, legacy[d], [x for x in legacy if x <= cutoff and x in fwd], R.dist_legacy, k)
        mine = R.rates(near, fwd, band=X.BAND, horizon=X.HORIZON_D, shrink_k=X.SHRINK_K)
        assert mine == live, (k, mine, live)


# ── 掩码尺 ────────────────────────────────────────────────────────────────────

def test_masked_distance_ignores_what_only_one_day_has_and_the_legacy_one_does_not():
    rng = random.Random(7)
    for _ in range(300):
        a = [rng.gauss(0, 1) for _ in range(N)]
        b = [None if i >= 14 else rng.gauss(0, 1) for i in range(N)]      # b 是「只有 14 维的年代」
        base_m, base_k = R.dist_masked(a, b), R.dist_legacy(a, b)
        a2 = list(a)
        a2[rng.randrange(14, N)] += rng.choice([-1, 1]) * rng.uniform(1, 4)   # 只动 b 没有的那几维
        assert R.dist_masked(a2, b) == base_m
        assert R.dist_legacy(a2, b) != base_k
        assert R.dist_masked(a, b) == R.dist_masked(b, a)


def test_masked_distance_needs_enough_shared_dims_and_clips_the_tails():
    a = [0.0] * N
    assert R.dist_masked(a, [None] * N) is None, "全空的一天(z 的热身期)不是「和谁都很像」,是不能比"
    few = [0.0] * (R.MIN_SHARED - 1) + [None] * (N - R.MIN_SHARED + 1)
    assert R.dist_masked(a, few) is None and R.dist_masked(a, [0.0] * R.MIN_SHARED + [None] * (N - R.MIN_SHARED)) == 0.0
    far, capped = [0.0] * N, [0.0] * N
    far[0], capped[0] = 50.0, R.CLIP
    assert R.dist_masked(a, far) == R.dist_masked(a, capped), "一维 z = 50 和 z = 3 在这把尺上是同一个距离"
    assert R.dist_masked(a, far) <= 2 * R.CLIP / N ** 0.5 + 1e-12


# ── 七组等权 ──────────────────────────────────────────────────────────────────

def test_groups_cover_exactly_the_sourced_dims_and_weigh_equally():
    sourced = [k for k in DIMS if not k.startswith("_reserved") and k != "stability_OS"]
    assert sorted(k for ks in R.GROUPS.values() for k in ks) == sorted(sourced) and len(R.GROUPS) == 7
    idx = {k: i for i, k in enumerate(DIMS)}
    a = [0.0] * N
    one, five = list(a), list(a)
    one[idx["fng"]] = 1.2                                             # 一维的组动 1.2
    for k in R.GROUPS["quality"]:
        five[idx[k]] = 1.2                                            # 五维的组每一维都动 1.2
    assert R.dist_group7(a, one) == pytest.approx(R.dist_group7(a, five)), "组等权:五维的组不比一维的组声音大"
    assert R.dist_legacy(a, five) > 2 * R.dist_legacy(a, one), "旧尺上五维的组声音大五倍(平方和)"


def test_group_ruler_skips_a_group_one_day_lacks_and_refuses_when_too_few_remain():
    idx = {k: i for i, k in enumerate(DIMS)}
    a = [0.5] * N
    b = [0.5] * N
    for k in R.GROUPS["quality"] + R.GROUPS["leverage"]:
        b[idx[k]] = None
    assert R.dist_group7(a, b) == 0.0
    for g in ("trend", "vol"):
        for k in R.GROUPS[g]:
            b[idx[k]] = None
    assert R.dist_group7(a, b) is None, "只剩 3 组 < MIN_GROUPS"
    if "funding_mean" in HELD_DIMS:                                    # 按住期间资金费是空的:杠杆组只靠 oi_mcap
        c = [0.5] * N
        c[idx["funding_mean"]] = c[idx["funding_disp"]] = None
        assert R.dist_group7(a, c) == 0.0


# ── 一天的各臂:不偷看 ──────────────────────────────────────────────────────────

def _arms(days, closes, legacy, full, d, k=25):
    return R.arms_for_day(d, closes, legacy, full, k=k, shrink_k=X.SHRINK_K, exclude_days=X.KNN_EXCLUDE_DAYS)


def test_nothing_on_or_after_the_decision_day_can_move_an_arm():
    rng = random.Random(42)
    for _ in range(8):
        days, closes, legacy, full = _world(rng)
        i = rng.randrange(300, 400)
        d = days[i]
        base = _arms(days, closes, legacy, full, d)
        assert set(base["arms"]) == {"U", "U7", "K7", "M", "M7", "R", "R7"}, "30 天的 K 不在这里出:线上那条原样不动"
        c2, l2, f2 = dict(closes), dict(legacy), dict(full)
        cutoff = (dt.date.fromisoformat(d) - dt.timedelta(days=X.KNN_EXCLUDE_DAYS)).isoformat()
        for x in days:
            if x >= d:
                c2[x] = closes[x] * rng.uniform(0.3, 3.0)             # 决定日当天及之后的价格
            if x > d or (cutoff < x < d and x not in base["vector_d"].values()):
                f2[x] = [rng.gauss(0, 9) for _ in range(N)]           # 之后的向量、以及还不够老的向量
                l2[x] = list(f2[x])
        assert _arms(days, c2, l2, f2, d) == base


def test_each_arm_is_a_probability_and_the_neighbours_are_shared_across_horizons():
    rng = random.Random(3)
    days, closes, legacy, full = _world(rng)
    out = _arms(days, closes, legacy, full, days[-1])
    for key, a in out["arms"].items():
        assert a["probs"] and abs(sum(a["probs"].values()) - 1) < 0.005, key
    assert out["arms"]["M"]["n"] == out["arms"]["M7"]["n"] == 25
    thin = _arms(days, closes, legacy, {d: [None] * N for d in days}, days[-1])
    assert thin["arms"]["M"]["probs"] is None and thin["arms"]["R7"]["probs"] is None and thin["arms"]["U7"]["probs"]


# ── 命题:能进台账,不撞 id,旧臂的 30 天那组不重复写 ────────────────────────────────

def test_submissions_validate_against_the_ledger_and_never_touch_the_live_30d_ids():
    rng = random.Random(9)
    days, closes, legacy, full = _world(rng)
    d = days[-1]
    subs = R.submissions(d, closes[d], _arms(days, closes, legacy, full, d)["arms"])
    assert [a for a, _ in subs] == sorted({"seth:exposure-knn", R.AUTHOR_MASKED, R.AUTHOR_GROUP7, R.AUTHOR_UNCOND})
    today = dt.date.fromisoformat(d) + dt.timedelta(days=1)
    ids = []
    for author, es in subs:
        assert len(es) <= 50
        for e in es:
            assert SL.validate({**e, "author": author}, today) == [], (e["id"], SL.validate({**e, "author": author}, today))
            h = int((dt.date.fromisoformat(e["horizon_d"]) - dt.date.fromisoformat(d)).days)
            assert h in R.HORIZONS and f"{R.HORIZONS[h]:.0%}" in e["statement"] and f"{h} 天" in e["scenario"]
            ids.append(e["id"])
    assert len(ids) == len(set(ids)) == 21
    live = {e["id"] for e in X.scenario_entries(d, closes[d], {"down": .3, "flat": .4, "up": .3}, prefix="K")}
    assert not live & set(ids) and {i for i in ids if i.startswith("K")} == {f"K7-{d}-{s}" for s in ("down", "flat", "up")}


def test_scoring_identities():
    assert R.brier3({"down": 0.0, "flat": 1.0, "up": 0.0}, 0.01, 0.05) == 0.0
    assert R.brier3({"down": 1 / 3, "flat": 1 / 3, "up": 1 / 3}, -0.2, 0.05) == pytest.approx(2 / 9)
    assert R.rates(None, {"2024-01-01": 0.2, "2024-01-02": -0.2}, band=0.05, horizon=7, shrink_k=5.0) == ({"down": 0.5, "flat": 0.0, "up": 0.5}, 0, 0)


def test_segments_are_counted_at_the_statement_horizon():
    """独立段按命题自己的期限数:相隔 8 天的六个近邻,对 7 天命题是六段,对 30 天命题是一段。"""
    near = [(dt.date(2024, 1, 1) + dt.timedelta(days=8 * i)).isoformat() for i in range(6)]
    fwd = {d: 0.0 for d in near}
    assert R.rates(near, fwd, band=0.05, horizon=7, shrink_k=5.0)[1:] == (6, 6)
    assert R.rates(near, fwd, band=0.10, horizon=30, shrink_k=5.0)[1:] == (6, 1)


def test_replay_sees_a_planted_signal_and_not_a_shuffled_one():
    rng = random.Random(11)
    days, closes, _, _ = _world(rng, n=520, holes=0.0)
    f7 = R.forward_returns(closes, 7)
    leak = {d: [f7.get(d, 0.0) / 0.05] * 12 + [None] * (N - 12) for d in days}
    leg = {d: [x or 0.0 for x in v] for d, v in leak.items()}
    seen = R.replay(closes, leg, leak, start=days[260], k=30, n_boot=200)["7"]
    assert seen["n"] >= 30 and seen["M-U"]["hi"] < 0 and seen["K-U"]["hi"] < 0, seen
    sh = days[:]
    random.Random(5).shuffle(sh)
    perm = {d: leak[s] for d, s in zip(days, sh)}
    blind = R.replay(closes, {d: [x or 0.0 for x in v] for d, v in perm.items()}, perm, start=days[260], k=30, n_boot=200)["7"]
    assert blind["M-U"]["hi"] > 0, "打乱日期之后还「显著更好」= 仪器自己在造信号"


# ── 接线:只记不动 ──────────────────────────────────────────────────────────────

def test_the_daily_decision_records_the_arms_without_touching_the_post_or_the_live_arm():
    src = inspect.getsource(X.run_once)
    assert src.count("_rk.daily(") == 1 and src.count("_rk.submissions(") == 1
    assert 'scenario_entries(d, closes[d], pk, prefix="K"), AUTHOR_KNN' in src, "线上现行的 30 天近邻命题原样"
    assert src.index("text = rationale(") < src.index("for _author, _entries in rk_subs")
    assert "rulers" not in inspect.getsource(X.rationale) and "rulers" not in inspect.getsource(X.post_text)
    assert not any(ln.strip().startswith("ids += list(_s") for ln in src.split("\n")), "对照臂的 id 不进 scenario_ids(那一列别的地方在数)"
