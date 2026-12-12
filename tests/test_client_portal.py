"""客户门户 v1(Jazz 12-07):只邀请的邮箱验证码登录 + 按客户配置的看板。

守六件事:
① 配置的取值与迁移里的 CHECK 是同一份清单;校验把列表规范化、拒掉没登记的字段和值。
② **按产品线筛,从不按成绩筛**:一条线里的账本一本不丢(退役、冻结、有问题、不足 20 天的照样在);每个登记过的层 / 线都有归属。
③ 客户看得到的自己里没有 notes、Auth 用户 id、内部 id;账本 id 里的人名换成岗位名;客户可见的文字里没有交易指令式的词。
④ 读不到的一段进 missing,不拿别的顶替;资本账户只对 investor / internal 显示,而且在有份额数据之前写「尚未开立」。
⑤ 登录:要码对「是客户」和「不是客户」回答一模一样;验码失败只有一种说法;会话 Cookie 是 HttpOnly + Secure + SameSite=Strict、
   路径限定在 /api/v1/client;访问令牌过期时用刷新令牌在同一次请求里续上;停用的客户进不来;别的站点的 POST 被拒。
⑥ 内部端点要 X-Internal-Token。
"""
from __future__ import annotations

import pathlib
import re

import pytest

from src.data.clients import portal

ROOT = pathlib.Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations/2026-12-07_client_portal.sql"

#: 证据面的真实形状(/api/v1/proof/books,12-07 取样,删到每类一两行)
PROOF = {
    "status": "ok", "as_of": "2026-12-06",
    "books": [
        {"id": "core_cap", "layer": "①", "evidence_class": "forward", "window": ["2026-10-03", "2026-12-06"],
         "forward_days": 65, "total_return": -0.4585, "core_return_same_window": -0.4585, "excess_vs_core": 0.0,
         "excess_ann": None, "anytime_lower_bound_ann": None},
        {"id": "beta_plus_w", "layer": "②", "evidence_class": "retired", "window": ["2026-10-02", "2026-12-06"],
         "forward_days": 65, "total_return": -0.4672, "core_return_same_window": -0.4585, "excess_vs_core": -0.0087,
         "excess_ann": -0.0061, "anytime_lower_bound_ann": -2.47},
        {"id": "beta_plus_60w", "layer": "②", "evidence_class": "forward_young", "window": ["2026-12-03", "2026-12-06"],
         "forward_days": 4, "total_return": -0.139, "core_return_same_window": -0.193, "excess_vs_core": 0.0536,
         "excess_ann": None, "anytime_lower_bound_ann": None},
        {"id": "hl_jev", "layer": "①+③", "evidence_class": "forward", "window": ["2026-10-02", "2026-12-06"],
         "forward_days": 65, "total_return": -0.166, "core_return_same_window": -0.4585, "excess_vs_core": 0.292,
         "excess_ann": 2.28, "anytime_lower_bound_ann": -1.34},
        {"id": "carry_hl", "layer": "④", "evidence_class": "caveat", "caveat": "按名义本金记", "window": ["2026-11-06", "2026-12-06"],
         "forward_days": 31, "total_return": -0.0009, "core_return_same_window": -0.3755, "excess_vs_core": 0.3746,
         "excess_ann": 5.23, "anytime_lower_bound_ann": -4.25},
        {"id": "causal_paper", "layer": "④", "evidence_class": "frozen", "window": ["2026-10-02", "2026-10-19"],
         "forward_days": 13, "total_return": 0.029, "core_return_same_window": -0.063, "excess_vs_core": 0.092,
         "excess_ann": None, "anytime_lower_bound_ann": None},
        {"id": "r_v2", "layer": "单票", "evidence_class": "caveat", "window": ["2026-10-20", "2026-12-06"],
         "forward_days": 48, "total_return": 0.0, "core_return_same_window": -0.422, "excess_vs_core": 0.422,
         "excess_ann": 3.94, "anytime_lower_bound_ann": -2.08},
        {"id": "zero_jazz", "layer": "⓪", "evidence_class": "forward_young", "window": ["2026-12-01", "2026-12-06"],
         "forward_days": 6, "total_return": -0.2021, "core_return_same_window": -0.2021, "excess_vs_core": 0.0,
         "excess_ann": None, "anytime_lower_bound_ann": None,
         "zero_ruler": {"max_dd": -0.259, "core_max_dd": -0.259, "dd_cut": 0.0, "uw_days": 5, "core_uw_days": 5}},
        {"id": "brand_new_book", "layer": "Ⓧ", "evidence_class": "forward_young", "forward_days": 1},
    ],
    "other_lines": {"status": "ok", "rows": [
        {"id": "world50_ew", "line": "world50", "name": "World50 equal weight (default)", "thesis": "The 50 largest…",
         "opens": "2026-10-28", "benchmark": None, "live": False, "evidence_class": "forward", "forward_days": 26,
         "window": ["2026-10-29", "2026-12-03"], "total_return": -0.0633},
        {"id": "flex_x1v_t25", "line": "flex", "name": "Flexible mix at the -25% drawdown tier", "thesis": "The mix…",
         "opens": "2026-10-16", "benchmark": "flex_x1v:H_T25", "live": False, "evidence_class": "forward",
         "forward_days": 34, "window": ["2026-10-19", "2026-12-04"], "total_return": -0.0307,
         "benchmark_return_same_window": -0.0783, "excess_vs_benchmark": 0.0476, "excess_ann": 0.53,
         "anytime_lower_bound_ann": -0.19},
        {"id": "t25_live", "line": "flex", "name": "Real money: the live account at the -25% tier", "thesis": "The system's…",
         "opens": "2026-11-30", "benchmark": "flex_x1v:T25", "live": True, "evidence_class": "forward_young",
         "forward_days": 6, "window": ["2026-12-01", "2026-12-06"], "total_return": 0.0078,
         "benchmark_return_same_window": 0.0059, "excess_vs_benchmark": 0.0018, "excess_ann": None},
        {"id": "alt_top6", "line": "alt_leaders", "name": "Alt leaders, six", "thesis": "Inside the gate…",
         "opens": "2026-12-31", "benchmark": "alt_leaders:GATE_EW", "live": False, "evidence_class": "not_started"},
        {"id": "tom_btc_x1v", "line": "tom_trader", "name": "Trend trader on BTC", "thesis": "Same rules…",
         "opens": "2026-10-16", "benchmark": "tom_trader:BTC_H", "live": False, "evidence_class": "forward",
         "forward_days": 51, "total_return": 0.0, "benchmark_return_same_window": -0.43, "excess_vs_benchmark": 0.43},
    ]},
    "execution": {"status": "ok", "rows": [{"sleeve": "t25_legs_live", "n_intents": 3, "live": True}], "how_to_read": "…"},
}
TODAY = {"status": "ok", "d": "2026-12-06", "plan_for": "2026-12-07", "is_latest": True, "history": {"first": "2026-12-01"},
         "as_of": {"decision": "2026-12-06"}, "zero": {"governing": {"state": "short"}}, "desk": {"crypto_exposure": 0.0},
         "legs": [{"leg": "crypto"}], "legs_other": [], "tickets": None, "pods": [{"key": "core_cap"}],
         "account_curve": {"total": 0.0078}, "bridge": {"windows": {}}, "missing": [], "how_to_read": {}, "compliance": "…"}
PUBLIC = {"core_cap": ("Core holding", "24 names."), "beta_plus_w": ("Momentum tilt (weekly)", "…"),
          "hl_jev": ("Four-coin discretionary sizing", "…"), "zero_jazz": ("Manager's cycle call (layer zero)", "…")}
POD_KEY = {"zero_jazz": "zero_manager", "hl_jev": "hl_discretionary"}
ROW = {"id": "7d7c1d1e-2b55-4a4e-9a51-1b9c1c0b3a11", "email": "client@example.com", "auth_user_id": "u-1",
       "display_name": "A. Client", "organisation": "Family Office", "kind": "prospect", "status": "active", "language": "en",
       "base_ccy": "HKD", "product_lines": ["multi_asset", "crypto"], "modules": ["evidence", "today", "curve"],
       "notes": "met at the HK fintech week; wants the gold leg", "wallet_address": None, "wallet_chain": None}


def _sql_array(col: str) -> list[str]:
    """clients 表里这一列 CHECK 的取值(从这一列的定义取到下一列开头;default 里的值不算)。"""
    sql = MIGRATION.read_text(encoding="utf-8")
    i = sql.index(f"\n  {col} ")
    nxt = re.compile(r"\n  [a-z_]+ {2,}").search(sql, i + 1)
    seg = sql[i:nxt.start() if nxt else len(sql)]
    return re.findall(r"'([a-zA-Z0-9_]+)'::text", seg[seg.index("check"):])


# ── ① 清单 ────────────────────────────────────────────────────────────────────────────────────────────

def test_the_lists_are_the_migrations_lists():
    assert _sql_array("product_lines") == list(portal.LINES)
    assert _sql_array("modules") == list(portal.MODULES)
    assert _sql_array("kind") == list(portal.KINDS)
    assert _sql_array("status") == list(portal.STATUSES)
    assert _sql_array("language") == list(portal.LANGS)
    assert _sql_array("base_ccy") == list(portal.CCYS)
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "enable row level security" in sql and "revoke all on public.clients, public.client_events from anon, authenticated" in sql


def test_config_is_canonicalised_and_strays_are_refused():
    clean, problems = portal.validate_config({"product_lines": "world50, crypto,crypto", "modules": ["evidence", "today"],
                                              "language": "zh", "display_name": "  Mr Chan  ", "notes": ""})
    assert not problems
    assert clean == {"product_lines": ["crypto", "world50"], "modules": ["today", "evidence"], "language": "zh",
                     "display_name": "Mr Chan", "notes": None}
    _, problems = portal.validate_config({"product_lines": ["crypto", "options"], "kind": "vip", "risk_tier": "high",
                                          "modules": [], "auth_user_id": "x"})
    joined = " | ".join(problems)
    for frag in ("options", "kind", "risk_tier: not a configurable field", "modules: at least one", "auth_user_id"):
        assert frag in joined, joined


def test_email_and_code_shapes():
    assert portal.normalize_email("  Client@Example.COM ") == "client@example.com"
    for bad in ("", "a@", "@b.com", "a b@c.com", None, 3, "x" * 250 + "@b.com"):
        assert portal.normalize_email(bad) is None, bad
    assert portal.normalize_code("123 456") == "123456" and portal.normalize_code("12345678") == "12345678"
    for bad in ("12a456", "123", "", None):
        assert portal.normalize_code(bad) is None, bad


# ── ② 按产品线,不按成绩 ─────────────────────────────────────────────────────────────────────────────────

def _lines(lines, lang="en", proof=PROOF):
    return portal.evidence_lines(proof, lines, lang, public=PUBLIC, pod_key=POD_KEY)


def test_every_book_in_a_line_is_listed_whatever_its_record():
    out = {g["id"]: g for g in _lines(portal.LINES)}
    crypto = [r["id"] for r in out["crypto"]["rows"]]
    assert crypto == ["core_cap", "beta_plus_w", "beta_plus_60w", "hl_discretionary", "zero_manager"], crypto
    classes = {r["evidence_class"] for g in out.values() for r in g["rows"]}
    assert {"retired", "frozen", "caveat", "forward_young", "not_started"} <= classes, classes
    n_in = len(PROOF["books"]) + len(PROOF["other_lines"]["rows"])
    assert sum(len(g["rows"]) for g in out.values()) == n_in, "全部产品线都选上时,一行不少"


def test_flipping_every_result_changes_no_row_count():
    """把每一行的收益、超额、证据等级全翻过来,每条线的行数一个不变 —— 筛选里没有成绩这个维度。"""
    import copy
    flipped = copy.deepcopy(PROOF)
    for r in flipped["books"] + flipped["other_lines"]["rows"]:
        for k in ("total_return", "excess_vs_core", "excess_vs_benchmark", "excess_ann"):
            if r.get(k) is not None:
                r[k] = -r[k] - 1.0
        r["evidence_class"] = {"forward": "retired", "retired": "forward"}.get(r.get("evidence_class"), "frozen")
    for lines in (["crypto"], ["multi_asset", "trend"], list(portal.LINES)):
        a = [len(g["rows"]) for g in _lines(lines)]
        b = [len(g["rows"]) for g in _lines(lines, proof=flipped)]
        assert a == b, (lines, a, b)


def test_every_registered_layer_and_line_has_a_home():
    from src.data.accounting.other_lines import LINES as OTHER
    from src.data.accounting.registry import BOOKS
    assert {b.layer for b in BOOKS} <= set(portal.BOOK_LINE), {b.layer for b in BOOKS} - set(portal.BOOK_LINE)
    assert {ln.line for ln in OTHER} <= set(portal.OTHER_LINE), {ln.line for ln in OTHER} - set(portal.OTHER_LINE)
    assert set(portal.BOOK_LINE.values()) | set(portal.OTHER_LINE.values()) <= set(portal.LINES)


def test_an_unregistered_layer_lands_in_research_rather_than_vanishing():
    research = [g for g in _lines(["research"]) if g["id"] == "research"][0]
    assert "brand_new_book" in [r["id"] for r in research["rows"]]


def test_the_live_account_leads_its_line_and_benchmarks_are_named():
    ma = _lines(["multi_asset"])[0]
    assert [r["id"] for r in ma["rows"]] == ["t25_live", "flex_x1v_t25"]
    live, paper = ma["rows"]
    assert live["live"] is True and live["benchmark_label"] == "The -25% tier on paper" and live["excess_ann"] is None
    assert paper["benchmark_label"].startswith("The -25% tier with its crypto leg")
    zh = _lines(["multi_asset", "crypto"], "zh")
    assert zh[0]["label"] == "加密配置" and zh[1]["rows"][0]["name"].startswith("真钱")


# ── ③ 不出门的东西 ───────────────────────────────────────────────────────────────────────────────────────

def test_the_client_never_sees_notes_auth_ids_or_person_names():
    import json
    body = portal.build_dashboard(ROW, TODAY, PROOF, public=PUBLIC, pod_key=POD_KEY)
    prof = body["client"]
    assert "notes" not in prof and "auth_user_id" not in prof and "id" not in prof
    assert prof["product_lines"] == ["crypto", "multi_asset"] and prof["modules"] == ["today", "curve", "evidence"]
    text = json.dumps(body, ensure_ascii=False)
    assert "fintech week" not in text and "u-1" not in text
    ids = [r["id"] for g in body["sections"]["evidence"]["lines"] for r in g["rows"]]
    assert not [i for i in ids if re.search(r"jazz|jev", i, re.I)], ids


def test_client_facing_text_has_no_transactional_wording():
    from tests.test_compliance_language import _FORBIDDEN
    texts = [portal.COMPLIANCE]
    for m in (portal.LINE_LABEL, portal.LINE_DESC, portal.MODULE_LABEL, portal.BENCH_LABEL, portal.EVIDENCE_LABEL):
        texts += [s for pair in m.values() for s in pair]
    texts += list(portal.HOW_TO_READ.values()) + list(portal.NAME_ZH.values())
    bad = [t for t in texts if _FORBIDDEN.search(t)]
    assert not bad, bad


# ── ④ 读不到就说读不到 ──────────────────────────────────────────────────────────────────────────────────

def test_modules_shape_the_today_payload():
    sub = portal.today_subset(TODAY, ["today"])
    assert "desk" in sub and "legs" in sub and "account_curve" not in sub and "pods" not in sub and "history" not in sub
    sub = portal.today_subset(TODAY, ["curve", "pods"])
    assert "account_curve" in sub and "bridge" in sub and "pods" in sub and "desk" not in sub
    assert portal.today_subset(TODAY, ["evidence"]) is None


def test_an_unreadable_payload_is_listed_not_filled():
    body = portal.build_dashboard(ROW, None, {"status": "error"}, why={"today": "HTTP 503"}, public=PUBLIC, pod_key=POD_KEY)
    assert body["sections"] == {}
    assert {m["section"] for m in body["missing"]} == {"today", "evidence"}
    assert [m["why"] for m in body["missing"] if m["section"] == "today"] == ["HTTP 503"]


def test_the_capital_account_is_for_investors_and_says_it_is_not_open():
    with_account = {**ROW, "modules": ["account", "evidence"]}
    assert "account" not in portal.build_dashboard(with_account, None, PROOF, public=PUBLIC, pod_key=POD_KEY)["sections"]
    inv = portal.build_dashboard({**with_account, "kind": "investor"}, None, PROOF, lang="zh", public=PUBLIC, pod_key=POD_KEY)
    acct = inv["sections"]["account"]
    assert acct["status"] == "not_opened" and "示意" in acct["text"] and not re.search(r"\d", acct["text"])
    assert inv["lang"] == "zh" and inv["modules"][0]["label"] == "按产品线的前向证据"


# ── ⑤ 登录与会话(GoTrue 与表都换成内存里的假货)───────────────────────────────────────────────────────

class _Fake:
    def __init__(self):
        self.rows = {ROW["email"]: dict(ROW)}
        self.events: list[tuple] = []
        self.sent: list[str] = []
        self.created: list[str] = []
        self.sessions = {"good-access": {"id": "u-1", "email": ROW["email"]}}
        self.refreshable = {"good-refresh": "new-access"}


@pytest.fixture()
def app(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from src.api.routers import client_portal as cp
    from src.data.clients import gotrue
    from src.data.clients import store as cstore

    f = _Fake()

    async def by_email(e):
        return dict(f.rows[e]) if e in f.rows else None

    async def by_auth_id(uid):
        return next((dict(r) for r in f.rows.values() if r.get("auth_user_id") == uid), None)

    async def patch(cid, fields):
        for r in f.rows.values():
            if r["id"] == cid:
                r.update(fields)
                return dict(r)
        return None

    async def log_event(cid, kind, detail=None):
        f.events.append((cid, kind, detail))
        return True

    async def send_otp(e):
        f.sent.append(e)
        return True, "sent"

    async def admin_create_user(e):
        f.created.append(e)
        return "u-new", "created"

    async def verify_otp(e, code):
        if code == "123456" and e in f.rows:
            return {"access_token": "good-access", "refresh_token": "good-refresh", "expires_in": 3600,
                    "user": {"id": f.rows[e].get("auth_user_id") or "u-1", "email": e}}, "ok"
        return None, "HTTP 403 otp_expired"

    async def get_user(t):
        u = f.sessions.get(t)
        return (dict(u), "ok") if u else (None, "HTTP 403 bad_jwt")

    async def refresh(t):
        a = f.refreshable.get(t)
        if not a:
            return None, "HTTP 400 invalid_grant"
        f.sessions[a] = {"id": "u-1", "email": ROW["email"]}
        return {"access_token": a, "refresh_token": "rotated", "expires_in": 3600, "user": {"id": "u-1", "email": ROW["email"]}}, "ok"

    async def logout(t):
        return True

    for mod, name, fn in ((cstore, "by_email", by_email), (cstore, "by_auth_id", by_auth_id), (cstore, "patch", patch),
                          (cstore, "log_event", log_event), (gotrue, "send_otp", send_otp),
                          (gotrue, "admin_create_user", admin_create_user), (gotrue, "verify_otp", verify_otp),
                          (gotrue, "get_user", get_user), (gotrue, "refresh", refresh), (gotrue, "logout", logout)):
        monkeypatch.setattr(mod, name, fn)

    async def _no_view(row):
        return None
    monkeypatch.setattr(cp, "_note_view", _no_view)

    async def _never_over(key, limit, window_s):
        # S-987:节流计数走线上的 Redis(`rate_limit._redis_incr`)—— 配了 Redis 的机器上这些测试每个请求都真的去加一下。
        return False
    monkeypatch.setattr(cp, "_over", _never_over)

    a = FastAPI()
    a.include_router(cp.router)
    return TestClient(a), f


def _cookies(resp) -> dict[str, str]:
    return {h.split("=", 1)[0]: h for h in resp.headers.get_list("set-cookie")}


def test_asking_for_a_code_reads_the_same_for_clients_and_strangers(app):
    c, f = app
    a = c.post("/api/v1/client/login/start", json={"email": "Client@Example.com"})
    b = c.post("/api/v1/client/login/start", json={"email": "stranger@example.com"})
    assert a.status_code == b.status_code == 200 and a.json() == b.json() == {"ok": True}
    assert f.sent == ["client@example.com"], "只给名单里的人发码"
    assert ("7d7c1d1e-2b55-4a4e-9a51-1b9c1c0b3a11", "code_sent", {}) in f.events
    assert c.post("/api/v1/client/login/start", json={"email": "not-an-email"}).status_code == 400


def test_a_suspended_client_gets_no_code(app):
    c, f = app
    f.rows[ROW["email"]]["status"] = "suspended"
    assert c.post("/api/v1/client/login/start", json={"email": ROW["email"]}).json() == {"ok": True}
    assert f.sent == []


def test_an_invited_client_without_an_auth_user_gets_one_then_a_code(app):
    c, f = app
    f.rows[ROW["email"]].update({"auth_user_id": None, "status": "invited"})
    c.post("/api/v1/client/login/start", json={"email": ROW["email"]})
    assert f.created == [ROW["email"]] and f.sent == [ROW["email"]]
    assert f.rows[ROW["email"]]["auth_user_id"] == "u-new"


def test_a_good_code_sets_a_locked_down_session_and_activates_the_invite(app):
    c, f = app
    f.rows[ROW["email"]]["status"] = "invited"
    r = c.post("/api/v1/client/login/verify", json={"email": ROW["email"], "code": "123 456"})
    assert r.status_code == 200 and r.json()["client"]["email"] == ROW["email"] and "notes" not in r.json()["client"]
    ck = _cookies(r)
    assert set(ck) == {"cc_ca", "cc_cr"}
    for v in ck.values():
        low = v.lower()
        assert "httponly" in low and "secure" in low and "samesite=strict" in low and "path=/api/v1/client" in low, v
    assert f.rows[ROW["email"]]["status"] == "active" and f.rows[ROW["email"]]["last_login_at"]
    assert r.headers.get("cache-control") == "no-store"


def test_a_bad_code_and_an_unknown_email_fail_the_same_way(app):
    c, _ = app
    a = c.post("/api/v1/client/login/verify", json={"email": ROW["email"], "code": "000000"})
    b = c.post("/api/v1/client/login/verify", json={"email": "stranger@example.com", "code": "123456"})
    d = c.post("/api/v1/client/login/verify", json={"email": ROW["email"], "code": "abc"})
    assert a.status_code == b.status_code == d.status_code == 401
    assert a.json() == b.json() == d.json() == {"ok": False, "why": "code_invalid_or_expired"}


def test_the_session_cookie_opens_the_page_and_an_expired_one_is_renewed(app):
    c, _ = app
    assert c.get("/api/v1/client/me").status_code == 401
    r = c.get("/api/v1/client/me", headers={"Cookie": "cc_ca=good-access"})
    assert r.status_code == 200 and r.json()["client"]["display_name"] == "A. Client"
    r = c.get("/api/v1/client/me", headers={"Cookie": "cc_ca=expired; cc_cr=good-refresh"})
    assert r.status_code == 200
    assert "cc_ca=new-access" in _cookies(r)["cc_ca"] and "cc_cr=rotated" in _cookies(r)["cc_cr"]
    r = c.get("/api/v1/client/me", headers={"Cookie": "cc_ca=expired; cc_cr=spent"})
    assert r.status_code == 401 and "max-age=0" in _cookies(r)["cc_ca"].lower(), "失效的会话顺手清掉 Cookie"


def test_a_suspended_client_is_turned_away_mid_session(app):
    c, f = app
    f.rows[ROW["email"]]["status"] = "suspended"
    r = c.get("/api/v1/client/me", headers={"Cookie": "cc_ca=good-access"})
    assert r.status_code == 403 and r.json()["why"] == "suspended"


def test_posts_from_another_site_are_refused(app):
    c, _ = app
    r = c.post("/api/v1/client/login/start", json={"email": ROW["email"]}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = c.post("/api/v1/client/logout", headers={"Origin": "https://looloomi.ai", "Cookie": "cc_ca=good-access"})
    assert r.status_code == 200 and "max-age=0" in _cookies(r)["cc_cr"].lower()


def test_the_dashboard_is_built_from_the_public_payloads(app, monkeypatch):
    from src.api.routers import agent, ohlcv
    c, _ = app

    async def today_receipt(d=None):
        return TODAY

    async def proof_books():
        return PROOF
    monkeypatch.setattr(agent, "today_receipt", today_receipt)
    monkeypatch.setattr(ohlcv, "proof_books", proof_books)
    r = c.get("/api/v1/client/dashboard?lang=zh", headers={"Cookie": "cc_ca=good-access"})
    assert r.status_code == 200
    j = r.json()
    assert j["lang"] == "zh" and set(j["sections"]) == {"today", "evidence"}
    assert [g["id"] for g in j["sections"]["evidence"]["lines"]] == ["crypto", "multi_asset"]
    assert "notes" not in j["client"] and j["client"]["base_ccy"] == "HKD"


# ── ⑥ 内部端点 ──────────────────────────────────────────────────────────────────────────────────────────

def test_internal_endpoints_need_the_token(app):
    c, _ = app
    assert c.get("/internal/clients").status_code == 401
    assert c.post("/internal/clients/invite", json={"email": "x@y.com"}).status_code == 401
    assert c.patch(f"/internal/clients/{ROW['id']}", json={"language": "zh"}).status_code == 401
    src = (ROOT / "src/api/routers/client_portal.py").read_text(encoding="utf-8")
    for block in src.split("@router.")[1:]:
        if block.startswith(('get("/internal', 'post("/internal', 'patch("/internal')):
            assert "require_internal_token(x_internal_token)" in block, block[:80]


def test_the_router_is_mounted():
    src = (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    assert "app.include_router(client_portal_router)" in src
