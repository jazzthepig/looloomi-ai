"""v0.2 L3 配置层(纸面)的规则:① 默认、证据门槛、上限、人工偏置期限、敞口截断、NAV 记账。"""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from src.data.allocation import allocator as al
from src.data.allocation.allocator import CORE, Override, decide, evidence, nav_path

D = date(2026, 11, 1)


def _book(layer="②", n=90, mu=0.5, sigma=0.2, lo=0.1, post=None, status="paper", caveat=""):
    return {"layer": layer, "status": status, "caveat": caveat,
            "evidence": {"n_days": n, "mu": mu, "sigma": sigma, "mu_lo95": lo, "mu_lo_cs": lo,
                         "mu_post": mu if post is None else post}}


def test_core_is_100pct_when_no_evidence():
    out = decide(D, {CORE: _book("①"), "x": {"layer": "②", "status": "paper", "caveat": "",
                                              "evidence": {"n_days": 3}}}, [])
    assert out["weights"] == {CORE: 1.0}
    assert out["exposure"] == 1.0
    assert out["why"][0].startswith(f"① {CORE}: 100.0%")


def test_lower_bound_gate_and_min_days():
    books = {CORE: _book("①"), "neg": _book(lo=-0.01), "young": _book(n=al.MIN_DAYS - 1)}
    assert decide(D, books, [])["weights"] == {CORE: 1.0}


def test_weight_is_continuous_quarter_kelly():
    w = decide(D, {CORE: _book("①"), "x": _book(mu=0.02, sigma=0.5, lo=0.001)}, [])["weights"]
    assert w["x"] == pytest.approx(0.25 * 0.02 / 0.25)
    assert w[CORE] == pytest.approx(1 - w["x"])


def test_non_core_capped_at_single_asset_cap_until_holdings_exist():
    w = decide(D, {CORE: _book("①"), "x": _book(mu=5.0, sigma=0.1)}, [])["weights"]
    assert w["x"] == pytest.approx(al.SINGLE_ASSET_CAP)
    assert al.SINGLE_ASSET_CAP <= al.SINGLE_BOOK_CAP


def test_min_days_is_a_variance_floor_not_a_waiting_period():
    """l3-v3(T-064 / S-514):60 天日期门拿掉;只留插入式方差需要的 20 个点。前向不足 20 天、又没有模拟证据 ⇒ 0。"""
    books = {CORE: _book("①"), "a": _book("④", n=19, mu=5, sigma=0.1), "b": _book("②", n=19, mu=5, sigma=0.1)}
    assert decide(D, books, [])["weights"] == {CORE: 1.0}
    assert al.MIN_DAYS == 20


def _sim(sealed=True, pct=0.97, lo=0.02, mu=0.20, post=0.10, sigma=0.30):
    return {"sealed": sealed, "pct_vs_random": pct,
            "replay_evidence": {"n_days": 645, "mu": mu, "sigma": sigma, "mu_lo_cs": lo, "mu_post": post}}


def test_simulated_evidence_admits_on_day_one_when_sealed_and_beats_random():
    b = dict(_book("③", n=0), sim=_sim())
    out = decide(D, {CORE: _book("①"), "m": b}, [])
    assert out["weights"]["m"] == pytest.approx(min(al.SINGLE_ASSET_CAP, 0.25 * 0.10 / 0.09))
    assert any("模拟证据" in w for w in out["why"])


def test_simulated_path_refuses_unsealed_weak_or_unbounded_evidence():
    for sim in (_sim(sealed=False), _sim(pct=0.94), _sim(lo=-0.01), {"sealed": True, "pct_vs_random": 0.99}):
        b = dict(_book("③", n=0), sim=sim)
        assert decide(D, {CORE: _book("①"), "m": b}, [])["weights"] == {CORE: 1.0}, sim
    assert not al.sim_admits({}) and al.sim_admits(_sim())


def test_forward_evidence_can_veto_the_simulation():
    fwd = {"n_days": 30, "mu": -0.5, "sigma": 0.3, "mu_lo_cs": -0.9, "mu_hi_cs": -0.05, "mu_post": -0.1}
    b = {"layer": "③", "status": "paper", "caveat": "", "evidence": fwd, "sim": _sim()}
    out = decide(D, {CORE: _book("①"), "m": b}, [])
    assert out["weights"] == {CORE: 1.0} and any("前向否决" in w for w in out["why"])


def test_weight_uses_shrunk_mean_and_gate_uses_anytime_bound():
    """权重吃收缩后的均值,不是原始均值;门槛看任意时刻下界,不看固定 2 标准误。"""
    w = decide(D, {CORE: _book("①"), "x": _book(mu=1.0, post=0.02, sigma=0.5, lo=0.001)}, [])["weights"]
    assert w["x"] == pytest.approx(0.25 * 0.02 / 0.25)
    ev = {"n_days": 90, "mu": 1.0, "sigma": 0.5, "mu_lo95": 0.3, "mu_lo_cs": -0.01, "mu_post": 0.05}
    assert decide(D, {CORE: _book("①"), "x": {"layer": "②", "status": "paper", "caveat": "", "evidence": ev}},
                  [])["weights"] == {CORE: 1.0}


def test_anytime_gate_does_not_inflate_under_daily_peeking():
    """S-485 / T-050 验收:零超额日超额、每天重看,一年内曾被放进去的比例 ≤ 5%(l3-v1 为 17%)。
    厚尾(t3)路径;门槛函数与 evidence() 用的是同一个 cs_halfwidth。"""
    rng = np.random.default_rng(485)
    R, T, s_d = 1500, 365, 0.30 / np.sqrt(365)
    x = s_d * rng.standard_t(3, (R, T)) / np.sqrt(3)
    n = np.arange(1, T + 1)
    c, c2 = np.cumsum(x, 1), np.cumsum(x * x, 1)
    m = c / n
    sd = np.sqrt(np.maximum((c2 - n * m * m) / np.maximum(n - 1, 1), 1e-18))
    v, rho = n * sd ** 2, al.CS_RHO_DAYS * sd ** 2
    half = np.sqrt((v + rho) * np.log((v + rho) / (rho * al.CS_ALPHA ** 2))) / n
    adm = ((m - half) > 0)[:, al.MIN_DAYS - 1:]
    assert adm.any(1).mean() <= 0.05
    assert al.cs_halfwidth(100, 0.01) == pytest.approx(half_ref(100, 0.01))


def half_ref(n, s):
    v, rho = n * s * s, al.CS_RHO_DAYS * s * s
    return np.sqrt((v + rho) * np.log((v + rho) / (rho * al.CS_ALPHA ** 2))) / n


def test_weight_ramps_with_evidence_instead_of_jumping_to_cap():
    """同样的观测超额,天数越多收缩越少;刚过门槛时不会顶到 40%。"""
    s = 0.30 / np.sqrt(365)
    m = s * 4 / np.sqrt(60)
    w60 = 0.25 * al.shrink(m, s, 60) * 365 / (s * s * 365)
    w365 = 0.25 * al.shrink(m, s, 365) * 365 / (s * s * 365)
    assert 0 < w60 < w365 and w60 < al.SINGLE_ASSET_CAP


def test_sum_never_exceeds_one():
    books = {CORE: _book("①"), **{f"x{i}": _book(mu=5, sigma=0.1) for i in range(4)}}
    w = decide(D, books, [])["weights"]
    assert sum(w.values()) == pytest.approx(1.0)
    assert w[CORE] == pytest.approx(0.0)


def test_caveat_or_dormant_gets_zero():
    books = {CORE: _book("①"), "c": _book(caveat="数字不可信"), "r": _book(status="retired_by_design")}
    assert decide(D, books, [])["weights"] == {CORE: 1.0}


@pytest.mark.parametrize("h,days", [("7d", 7), ("14d", 14), ("1m", 30)])
def test_override_expires(h, days):
    o = Override(date(2026, 11, 1), -0.5, h, "test")
    assert o.active_on(date(2026, 11, 1))
    assert o.active_on(date(2026, 11, 1) + pd.Timedelta(days=days - 1))
    assert not o.active_on(date(2026, 11, 1) + pd.Timedelta(days=days))
    assert not o.active_on(date(2026, 10, 31))


def test_delegate_means_no_override():
    o = Override(D, -0.5, "delegate", "全委托")
    assert not o.active_on(D)
    assert decide(D, {CORE: _book("①")}, [o])["exposure"] == 1.0


def test_exposure_clipped_both_ends():
    lo = decide(D, {CORE: _book("①")}, [Override(D, -1.3, "7d", "x")])
    hi = decide(D, {CORE: _book("①")}, [Override(D, 0.5, "7d", "x"), Override(D, 0.5, "14d", "y")])
    assert lo["exposure"] == pytest.approx(-0.3) and hi["exposure"] == pytest.approx(1.3)
    assert any("截到边界" in s for s in lo["why"])


def test_evidence_forward_lower_bound():
    idx = pd.date_range("2026-10-01", periods=100, freq="D")
    rng = np.random.default_rng(0)
    b = pd.Series(np.cumprod(1 + rng.normal(0, 0.02, 100)), index=idx)
    a = b * np.cumprod(np.full(100, 1.003))
    ev = evidence(a, b)
    assert ev["n_days"] == 99 and ev["mu"] > 0 and ev["mu_lo95"] <= ev["mu"]
    assert ev["mu_lo_cs"] < ev["mu_lo95"] and 0 < ev["mu_post"] < ev["mu"]
    assert evidence(a, None) == {"n_days": 0}


def test_nav_uses_previous_day_weights_and_exposure():
    days = [date(2026, 10, 1), date(2026, 10, 2), date(2026, 10, 3)]
    dec = {days[0]: {"weights": {CORE: 1.0}, "exposure": 0.5},
           days[1]: {"weights": {CORE: 1.0}, "exposure": 1.0},
           days[2]: {"weights": {CORE: 1.0}, "exposure": 1.0}}
    r = pd.Series([0.10, np.nan], index=pd.to_datetime(["2026-10-02", "2026-10-03"]))
    rows = nav_path(days, dec, {CORE: r})
    assert rows[0]["nav"] == 1.0
    assert rows[1]["ret"] == pytest.approx(0.05)
    assert rows[2]["ret"] == 0.0 and rows[2]["missing_returns"] == [CORE]


def test_forward_window_starts_at_inception():
    idx = pd.date_range("2026-09-01", "2026-10-10", freq="D")
    s = pd.Series(1.0, index=idx)
    w = al.forward_window(s, pd.Timestamp("2026-10-05"))
    assert w.index.min() == pd.Timestamp(al.INCEPTION) - pd.Timedelta(days=1)
    assert w.index.max() == pd.Timestamp("2026-10-05")


def test_routes_registered():
    from src.api.routers.ohlcv import router
    paths = {r.path for r in router.routes}
    assert "/internal/allocation/override" in paths and "/internal/allocation/latest" in paths


def test_core_against_itself_is_strict_json_and_scores_zero():
    """S-489:① 对它自己的超额恒为 0 ⇒ 波动 0 ⇒ 半宽 inf。l3-v2 上线后把 -Infinity 写进 evidence,
    PostgREST 以 PGRST102 拒收整批,配置停了 13 小时。不可估的量必须是 None,且 decide 照常给 0。"""
    import json
    idx = pd.date_range("2026-10-01", periods=80, freq="D")
    core = pd.Series(np.cumprod(1 + np.random.default_rng(1).normal(0, 0.02, 80)), index=idx)
    ev = evidence(core, core)
    json.dumps(ev, allow_nan=False)
    assert ev["mu_lo_cs"] is None and ev["sigma"] == 0.0
    out = decide(D, {CORE: _book("①"), "twin": {"layer": "②", "status": "paper", "caveat": "", "evidence": ev}}, [])
    assert out["weights"] == {CORE: 1.0}
    json.dumps(out, allow_nan=False)


# ── l3-v4(S-964,整体交易升级第 4 步):风险台读 pod 规格、止损、⓪ 与红旗、现金袖 ──────────────────────────────

def _pod(role="source", ruler="excess", stop="ok"):
    return {"role": role, "ruler": ruler, "stop_state": stop, "why": "测试"}


def test_v4_pod_spec_decides_who_can_take_money_from_core():
    strong = dict(mu=5.0, sigma=0.1)
    books = {CORE: _book("①"),
             "src": {**_book(**strong), "pod": _pod()},
             "ctl": {**_book(**strong), "pod": _pod(role="control")},
             "own": {**_book(**strong), "pod": _pod(ruler="own")},
             "stp": {**_book(**strong), "pod": _pod(stop="stopped")}}
    out = decide(D, books, [])
    assert set(out["weights"]) == {CORE, "src"}
    why = " ".join(out["why"])
    assert "对照臂" in why and "自身尺" in why and "止损触发" in why


def test_v4_review_halves_the_weight():
    full = decide(D, {CORE: _book("①"), "x": {**_book(mu=0.02, sigma=0.5, lo=0.001), "pod": _pod()}}, [])["weights"]["x"]
    half = decide(D, {CORE: _book("①"), "x": {**_book(mu=0.02, sigma=0.5, lo=0.001), "pod": _pod(stop="review")}}, [])["weights"]["x"]
    assert half == pytest.approx(full * al.REVIEW_FACTOR)


def test_v4_zero_call_and_red_flag():
    books = {CORE: _book("①")}
    up = [Override(D, 0.3, "7d", "加杠杆")]
    assert decide(D, books, up, zero={"state": "on"})["exposure"] == pytest.approx(1.3)
    off = decide(D, books, up, zero={"state": "off", "id": 3})
    assert off["exposure"] == 1.0 and any("封顶" in w for w in off["why"])
    red = decide(D, books, up, zero={"state": "on"}, red_flag=True)
    assert red["exposure"] == 1.0
    down = [Override(D, -0.4, "7d", "减")]
    assert decide(D, books, down, zero={"state": "on"}, red_flag=True)["exposure"] == pytest.approx(0.6)   # 红旗不挡减仓
    flat = decide(D, books, up, zero={"state": "flat", "id": 4}, cash={"sleeve": "carry", "why": "x"})
    assert flat["exposure"] == 0.0 and flat["cash"]["sleeve"] == "carry" and any("现金袖 100%" in w for w in flat["why"])
    strong = {CORE: _book("①"), "x": {**_book(mu=5.0, sigma=0.1), "pod": _pod()}}
    assert decide(D, strong, [], zero={"state": "on"}, red_flag=True)["weights"]["x"] > 0          # ② 倾斜不算新多头


def test_v4_cash_choice_prefers_carry_unless_stopped_or_proven_worse_than_lending():
    assert al.cash_choice({"mu_hi_cs": 0.02}, "ok", True, True)["sleeve"] == "carry"
    assert al.cash_choice(None, "ok", True, True)["sleeve"] == "carry"
    assert al.cash_choice({"mu_hi_cs": -0.01}, "ok", True, True)["sleeve"] == "lend"
    assert al.cash_choice({"mu_hi_cs": 0.05}, "stopped", True, True)["sleeve"] == "lend"
    assert al.cash_choice(None, None, False, False)["sleeve"] is None


def test_v4_idle_cash_earns_the_sleeve():
    days = [date(2026, 12, 1), date(2026, 12, 2)]
    dec = {days[0]: {"weights": {CORE: 1.0}, "exposure": 0.0, "cash": {"sleeve": "carry"}},
           days[1]: {"weights": {CORE: 1.0}, "exposure": 0.0, "cash": {"sleeve": "carry"}}}
    core = pd.Series([-0.10], index=pd.to_datetime(["2026-12-02"]))
    carry = pd.Series([0.001], index=pd.to_datetime(["2026-12-02"]))
    rows = nav_path(days, dec, {CORE: core, "cash:carry": carry})
    assert rows[1]["ret"] == pytest.approx(0.001) and rows[1]["cash_sleeve"] == "carry"
    rows = nav_path(days, dec, {CORE: core})
    assert rows[1]["ret"] == 0.0 and rows[1]["missing_returns"] == ["cash:carry"]


def test_v4_red_flag_reads_the_panel_dist_200():
    s = pd.Series([0.05, -0.02], index=pd.to_datetime(["2026-12-01", "2026-12-02"]))
    assert al.red_flag_on(s, date(2026, 12, 2)) and not al.red_flag_on(s, date(2026, 12, 1))
    assert not al.red_flag_on(s, date(2026, 12, 9))                 # 读数过期 ⇒ 不亮(读不到不是信号)
    assert not al.red_flag_on(None, date(2026, 12, 2))


def test_v4_pod_state_uses_the_same_kernel_as_the_decision_record():
    idx = pd.date_range("2026-10-01", "2026-12-02", freq="D")
    core = pd.Series(np.linspace(1.0, 1.2, len(idx)), index=idx)
    navs = {CORE: core, "multiplier_c1": core.where(idx < "2026-11-20", core * 0.85), "carry_hl": pd.Series(1.0, index=idx)}
    ts = pd.Timestamp("2026-12-02")
    cw = al.forward_window(core, ts)
    assert al.pod_state("multiplier_c1", navs, ts, cw)["stop_state"] == "stopped"
    c = al.pod_state("carry_hl", navs, ts, cw)
    assert c["ruler"] == "own" and c["dd"] == 0.0
    assert al.pod_state("core_cap_c40", navs, ts, cw)["stop_state"] == "n/a"
    assert al.pod_state("not_a_book", navs, ts, cw) is None



# ── l3-v5(12-07,Jazz「清单当默认」):没有生效的 Jazz ⓪ 时,清单(D1)防守 ⇒ 当天按 flat ────────────────────────
def test_checklist_default_only_without_a_signed_call_and_only_from_its_start_day():
    from datetime import date as _date
    rows = [("2026-11-29", True), ("2026-12-06", True)]
    assert al.checklist_on(rows, _date(2026, 12, 8)) == ("2026-12-06", True)
    assert al.checklist_on(rows, _date(2026, 12, 6)) == ("2026-11-29", True)             # 周日当天用上一个周日
    assert al.checklist_on(rows, _date(2026, 12, 25)) is None                             # 14 天没新行 ⇒ 读不到
    default = {"state": "on", "source": "system_default"}
    z = al.zero_default(default, ("2026-12-06", True), _date(2026, 12, 8))
    assert z["state"] == "flat" and z["source"] == "checklist" and "清单当默认" in z["why"]
    assert al.zero_default(default, ("2026-12-06", True), _date(2026, 12, 7)) is default   # 生效日之前不改写历史
    signed = {"state": "on", "source": "jazz", "id": 9}
    assert al.zero_default(signed, ("2026-12-06", True), _date(2026, 12, 9)) is signed     # 签了的永远优先
    assert al.zero_default(default, ("2026-12-06", False), _date(2026, 12, 9)) is default
    dec = al.decide(_date(2026, 12, 9), {al.CORE: {"layer": "①", "status": "paper", "caveat": "", "evidence": {}}}, [], zero=z)
    assert dec["exposure"] == 0.0 and any("清单" in w for w in dec["why"])
