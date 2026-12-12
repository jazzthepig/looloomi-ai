"""S-990:三方接得上 —— 发 token 的脚本、服务端的只读入口、lane_bot 交给 lane 的环境。

12-10 查到 `LANE_READ_TOKENS` 是一个「写完了、没有一样是通的」的开关(CLAUDE.md 规则 5b):
- lane_bot 只认 `sb_publishable_` 的 key,而且三条 lane 共用一个文件一把 key ⇒ 变量配了也没有一个读者会用;
- 限流把带着自己 token 的读者算进匿名的 IP 桶(一天 2,000 次;三条 lane 同一个 IP),超限回的还是状态码 200 的 HTML;
- looloomi.ai 不转发 /lane(Cloudflare Pages 只转发 functions/ 下的前缀),照着域名填地址读到的是首页。
下面每一条都是能跑的判据;最后一条把三方真的串起来走一遍。
"""
from __future__ import annotations

import ast
import random
import string
from pathlib import Path
from urllib.parse import urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from scripts import lane_tokens as lt
from scripts.lane_bot import lane_bot as lb
from src.api.middleware import rate_limit as rl
from src.api.routers import lane_read as lr

ROOT = Path(__file__).resolve().parents[1]
URL = "https://svc.example.up.railway.app/lane"
PUB = "sb_publishable_abc123"
OLD_ROAD = f"# Jazz 的文件\nSUPABASE_URL=https://x.supabase.co\nexport SUPABASE_KEY='{PUB}'\n"
ALNUM = string.ascii_letters + string.digits + "-_"


@pytest.fixture(autouse=True)
def _quiet_and_offline(monkeypatch):
    """测试不往真的 .lane_bot/log.txt 写、不碰这台机器的剪贴板、不起任何子进程。"""
    monkeypatch.setattr(lb, "log", lambda msg: None)

    def no_subprocess(*a, **k):
        raise AssertionError(f"测试里不该起子进程:{a[0] if a else k}")
    monkeypatch.setattr(lt.subprocess, "run", no_subprocess)
    monkeypatch.delenv(lr.ENV, raising=False)


def _tok(rng: random.Random, n: int = 43) -> str:
    return lb.READ_TOKEN_PREFIX + "".join(rng.choice(ALNUM) for _ in range(n))


# ── lane_bot:每个读者只拿到自己的那一把 ───────────────────────────────────────────────────────────

def test_a_reader_gets_its_own_token_only_when_address_and_token_are_both_there(tmp_path):
    f = tmp_path / "lane.env"
    tok = "lr_" + "a" * 40
    f.write_text(OLD_ROAD + f"LANE_READ_URL={URL}/\nLANE_READ_TOKEN_LANE_A={tok}\n", encoding="utf-8")
    assert lb.lane_db_env(f, reader="lane-a") == {"LANE_SUPABASE_URL": URL, "LANE_SUPABASE_KEY": tok}
    assert lb.lane_db_env(f, reader="lane-b")["LANE_SUPABASE_KEY"] == PUB, "没有自己的 token ⇒ 老路,不是别人的那把"
    assert lb.lane_db_env(f)["LANE_SUPABASE_KEY"] == PUB, "不报名字 ⇒ 老路"
    f.write_text(OLD_ROAD + f"LANE_READ_TOKEN_LANE_A={tok}\n", encoding="utf-8")
    assert lb.lane_db_env(f, reader="lane-a")["LANE_SUPABASE_KEY"] == PUB, "地址还没写(线上没验通)⇒ 老路"


def test_nothing_that_looks_like_a_database_key_passes_as_a_read_token(tmp_path):
    f = tmp_path / "lane.env"
    for bad in ("sb_" + "secret_" + "x" * 40, "eyJhbGciOiJIUzI1NiJ9." + "e" * 40, "lr_short", "x" * 50, "lr_" + "a" * 30 + ",b", "lr_" + "a" * 30 + ":b", ""):
        assert not lb.read_token_ok(bad), bad
        f.write_text(f"LANE_READ_URL={URL}\nLANE_READ_TOKEN_LANE_A={bad}\n", encoding="utf-8")
        assert lb.lane_db_env(f, reader="lane-a") == {}, f"不合格的 token 且没有 publishable ⇒ 什么都不给:{bad!r}"
    for bad_url in ("http://svc.example/lane", "https://svc.example/", "https://svc.example/lane/rest", "https://x.supabase.co", ""):
        assert not lb.read_url_ok(bad_url), bad_url
        f.write_text(OLD_ROAD + f"LANE_READ_URL={bad_url}\nLANE_READ_TOKEN_LANE_A=lr_{'a' * 40}\n", encoding="utf-8")
        assert lb.lane_db_env(f, reader="lane-a")["LANE_SUPABASE_KEY"] == PUB, bad_url


def test_property_no_reader_is_ever_handed_another_readers_token(tmp_path):
    rng = random.Random(990)
    f = tmp_path / "lane.env"
    for _ in range(300):
        names = rng.sample(["lane-a", "lane-b", "lane-c", "weekly", "partner-x", "agent_7", "lane.d"], rng.randint(1, 6))
        toks = {n: _tok(rng) for n in names}
        missing = set(rng.sample(names, rng.randint(0, len(names))))
        with_url = rng.random() < 0.7
        lines = [OLD_ROAD.rstrip("\n")] + [f"{lb.read_token_var(n)}={t}" for n, t in toks.items() if n not in missing]
        if with_url:
            lines.append(f"LANE_READ_URL={URL}")
        rng.shuffle(lines)
        f.write_text("\n".join(lines) + "\n", encoding="utf-8")
        for n in names:
            got = lb.lane_db_env(f, reader=n)["LANE_SUPABASE_KEY"]
            want = toks[n] if with_url and n not in missing else PUB
            assert got == want, (n, names, missing, with_url)
            assert got not in {t for m, t in toks.items() if m != n}


def test_every_place_lane_bot_fetches_credentials_names_the_reader():
    tree = ast.parse((ROOT / "scripts/lane_bot/lane_bot.py").read_text(encoding="utf-8"))
    calls = [c for c in ast.walk(tree) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "lane_db_env"]
    assert len(calls) >= 2, "lane 的轮次与每周脚本各取一次"
    for c in calls:
        assert any(k.arg == "reader" for k in c.keywords), f"第 {c.lineno} 行取凭证没报读者名 ⇒ 这条路永远走匿名的 key"


# ── 发 token 的脚本:纯函数 ─────────────────────────────────────────────────────────────────────────

def test_a_generated_token_is_accepted_by_both_ends():
    seen = set()
    for _ in range(1000):
        t = lt.new_token()
        assert lb.read_token_ok(t) and len(t) >= lr.MIN_TOKEN_LEN and "," not in t and ":" not in t
        seen.add(t)
    assert len(seen) == 1000


def test_property_what_the_script_puts_on_the_clipboard_is_what_the_server_reads_back():
    rng = random.Random(991)
    real = lt.load_names()
    assert lb.WEEKLY_READER in real and any(n.startswith("lane-") for n in real)
    for _ in range(300):
        names = real if rng.random() < 0.3 else rng.sample(["lane-a", "lane-b", "lane-c", "weekly", "partner-x", "agent_7"], rng.randint(1, 6))
        toks = {n: lt.new_token() for n in names}
        assert lr.readers(lt.railway_value(toks)) == {t: n for n, t in toks.items()}
        for n, t in toks.items():
            assert lr.who(t, None, lr.readers(lt.railway_value(toks))) == n


def test_readers_come_from_the_enabled_lanes_plus_the_weekly_scripts():
    cfg = {"lanes": {"lane-a": {"enabled": True}, "lane-b": {"enabled": False}, "lane-c": {}}}
    assert lt.readers_of(cfg) == ["lane-a", "lane-c", "weekly"]
    assert lt.readers_of({}) == ["weekly"]


def _key(line: str):
    s = line.strip()
    return s.removeprefix("export ").split("=", 1)[0].strip() if "=" in s and not s.startswith("#") else None


def test_property_editing_the_env_file_touches_only_the_named_keys():
    rng = random.Random(992)
    keys = ["SUPABASE_URL", "SUPABASE_KEY", "LANE_READ_URL", "LANE_READ_TOKEN_LANE_A", "LANE_READ_TOKEN_WEEKLY", "OTHER"]
    for _ in range(300):
        lines = []
        for _ in range(rng.randint(0, 8)):
            kind = rng.random()
            if kind < 0.2:
                lines.append("# " + "".join(rng.choice(ALNUM + " =") for _ in range(rng.randint(0, 20))))
            elif kind < 0.3:
                lines.append("")
            else:
                lines.append(("export " if rng.random() < 0.2 else "") + rng.choice(keys) + "=" + "".join(rng.choice(ALNUM) for _ in range(rng.randint(1, 12))))
        text = "\n".join(lines) + ("\n" if lines else "")
        set_ = {k: "".join(rng.choice(ALNUM) for _ in range(8)) for k in rng.sample(keys, rng.randint(0, 3))}
        remove = frozenset(rng.sample([k for k in keys if k not in set_], rng.randint(0, 2)))
        out = lt.update_env_text(text, set_, remove)
        want = {k: v for k, v in lb.parse_env(text).items() if k not in remove and k not in set_}
        # 没点名的键:值不变(同名多行时 parse_env 取最后一行,前后一致);点名的:换成新值、只留一行;要去掉的:没了
        assert lb.parse_env(out) == {**want, **set_}, (text, set_, remove)
        named = set(set_) | set(remove)
        assert [ln for ln in out.splitlines() if _key(ln) not in named] == [ln for ln in lines if _key(ln) not in named], "没点名的行逐字节原样、次序不变"
        for k in set_:
            assert sum(1 for ln in out.splitlines() if _key(ln) == k) == 1
        assert lt.update_env_text(out, set_, remove) == out, "再做一次不变"


def test_property_the_switch_happens_only_when_every_reader_reads_and_a_made_up_token_is_refused():
    rng = random.Random(993)
    for _ in range(500):
        res = {f"r{i}": (rng.choice([200, 200, 200, 401, 403, 429, 500, 0]), rng.random() < 0.85) for i in range(rng.randint(0, 5))}
        wrong = rng.choice([401, 401, 401, 200, 403, 429, 0])
        ok, why = lt.verdict(res, wrong)
        assert ok == (bool(res) and wrong == 401 and all(v == (200, True) for v in res.values())), (res, wrong, why)
        assert why
    assert lt.verdict({"lane-a": (200, False)}, 401) == (False, "lane-a 200 但不是数据"), "回了 200 的 HTML(首页壳)不算通"
    assert not lt.verdict({"lane-a": (200, True)}, 200)[0], "编的 token 也读得到 ⇒ 入口没在验,绝不切"


def test_the_probe_table_is_on_the_allowlist_and_the_default_address_reaches_the_backend():
    assert lt.PROBE_OBJ in lr.ALLOW
    assert lb.read_url_ok(lt.DEFAULT_URL)
    host = urlparse(lt.DEFAULT_URL).hostname or ""
    proxied = {p.name for p in (ROOT / "functions").iterdir() if p.is_dir()}
    assert host.endswith(".up.railway.app") or "lane" in proxied, \
        "looloomi.ai 由 Cloudflare Pages 提供,只转发 functions/ 下的前缀;/lane 不在其中时经它读到的是首页的 HTML"


# ── 限流:有名字的读者各自一个桶 ───────────────────────────────────────────────────────────────────

def _server(monkeypatch, counts=None):
    """真的 lane_read 路由 + 真的限流中间件;上游(PostgREST)、日志、Redis 计数换成假的。"""
    rows, keys = [], []

    async def up(obj, query, headers, method):
        return 200, b'[{"d":"2026-12-09"}]', {"content-range": "0-0/*", "content-type": "application/json"}

    async def log(row):
        rows.append(row)

    async def incr(key, ttl):
        keys.append(key)
        return (counts or (lambda k: 1))(key)
    monkeypatch.setattr(lr, "_upstream", up)
    monkeypatch.setattr(lr, "_log", log)
    monkeypatch.setattr(rl, "_redis_incr", incr)
    app = FastAPI()
    app.add_middleware(rl.RateLimitMiddleware)
    app.include_router(lr.router)

    @app.get("/api/v1/x")
    async def x():
        return {"ok": True}
    return TestClient(app), rows, keys


PATH = f"/lane/rest/v1/{lt.PROBE_OBJ}?{lt.PROBE_QUERY}"


def test_a_named_reader_is_not_counted_in_the_anonymous_ip_bucket(monkeypatch):
    tok = "lr_" + "a" * 40
    anon_full = lambda k: 10 ** 6 if ":ip:" in k else 1                      # noqa: E731 —— 这个 IP 的匿名额度早就用完了
    c, rows, keys = _server(monkeypatch, anon_full)
    monkeypatch.setenv(lr.ENV, f"lane-a:{tok}")
    r = c.get(PATH, headers={"apikey": tok})
    assert r.status_code == 200 and r.json() == [{"d": "2026-12-09"}], "同一个 IP 的匿名桶满了,有名字的读者照样读"
    assert keys == ["rl:rpm:reader:lane-a"], "按名字记、没有日上限、不碰 IP 桶"
    assert rows[-1]["reader"] == "lane-a"
    keys.clear()
    for headers in ({"apikey": "x" * 40}, {}, {"Authorization": "Bearer nope" + "y" * 30}):
        r = c.get(PATH, headers=headers)
        assert r.status_code == 429 and r.headers["content-type"].startswith("application/json"), \
            "token 不对的请求仍在匿名桶里;超限是 JSON 429,不是状态码 200 的 HTML(脚本解析不了)"
    assert all(":ip:" in k for k in keys)


def test_a_reader_over_its_own_limit_gets_a_json_429_with_retry_after(monkeypatch):
    tok = "lr_" + "b" * 40
    c, rows, keys = _server(monkeypatch, lambda k: rl._LANE_READER_RPM + 1)
    monkeypatch.setenv(lr.ENV, f"lane-b:{tok}")
    r = c.get(PATH, headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 429 and r.json()["error"] == "rate_limit_exceeded" and r.headers["retry-after"] == "60"
    assert not rows, "被限流的请求没到路由"
    assert rl._is_page_request("/lane/rest/v1/ohlcv_daily") is False


def test_property_the_limiter_and_the_route_agree_on_who_is_a_reader(monkeypatch):
    rng = random.Random(994)
    toks = {"lane-a": "lr_" + "a" * 40, "lane-b": "lr_" + "b" * 40, "weekly": "lr_" + "w" * 40}
    c, rows, keys = _server(monkeypatch)
    monkeypatch.setenv(lr.ENV, lt.railway_value(toks))
    for _ in range(200):
        name = rng.choice(list(toks) + ["nobody", "none"])
        tok = toks.get(name, "lr_" + "z" * 40)
        headers = {} if name == "none" else rng.choice([{"apikey": tok}, {"Authorization": f"Bearer {tok}"}, {"apikey": tok, "Authorization": "Bearer junk" + "q" * 30}])
        on_lane = rng.random() < 0.8
        keys.clear()
        r = c.get(PATH if on_lane else "/api/v1/x", headers=headers)
        is_reader = name in toks
        if on_lane:
            assert (r.status_code == 200) == is_reader and (r.status_code == 401) == (not is_reader)
            assert keys[0] == (f"rl:rpm:reader:{name}" if is_reader else keys[0]) and (":reader:" in keys[0]) == is_reader
        else:
            assert r.status_code == 200 and ":reader:" not in keys[0], "token 只在 /lane/ 上算数;别的路径带着它也按原来的规则限流"


# ── 三方串起来走一遍 ───────────────────────────────────────────────────────────────────────────────

def test_end_to_end_generate_wait_paste_activate_withdraw_rotate(tmp_path, monkeypatch, capsys):
    env_file = tmp_path / ".cometcloud" / "lane.env"
    env_file.parent.mkdir()
    env_file.write_text(OLD_ROAD, encoding="utf-8")
    c, rows, keys = _server(monkeypatch)
    copied: list[str] = []
    monkeypatch.setattr(lt, "clipboard_set", lambda v: copied.append(v) or True)
    monkeypatch.setattr(lt, "clipboard_clear_if", lambda v: None)

    def via_app(url, token, timeout=10.0):
        assert url == URL
        r = c.get(PATH, headers={"apikey": token})
        try:
            return r.status_code, isinstance(r.json(), list)
        except ValueError:
            return r.status_code, False
    monkeypatch.setattr(lt, "probe", via_app)
    names = lt.load_names()
    var = lb.read_token_var

    # 1. Railway 还没配:token 写了、地址没写、退出码 1 —— 每个读者都还在老路上,读不会断
    assert lt.cmd_run(env_file, URL, 0, "") == 1
    kv1 = lb.parse_env(env_file.read_text(encoding="utf-8"))
    assert all(lb.read_token_ok(kv1[var(n)]) for n in names) and lt.URL_VAR not in kv1
    assert kv1["SUPABASE_KEY"] == PUB and env_file.read_text(encoding="utf-8").startswith("# Jazz 的文件\n"), "原有的行原样还在"
    assert oct(env_file.stat().st_mode & 0o777) == "0o600"
    assert all(lb.lane_db_env(env_file, reader=n)["LANE_SUPABASE_KEY"] == PUB for n in names)
    assert len(copied) == 1 and lr.readers(copied[0]) == {kv1[var(n)]: n for n in names}

    # 2. Jazz 把剪贴板里的那一行贴进 Railway;再跑一次:不重新生成、验通、写地址
    monkeypatch.setenv(lr.ENV, copied[0])
    assert lt.cmd_run(env_file, URL, 0, "") == 0
    kv2 = lb.parse_env(env_file.read_text(encoding="utf-8"))
    assert {n: kv2[var(n)] for n in names} == {n: kv1[var(n)] for n in names} and kv2[lt.URL_VAR] == URL and len(copied) == 1
    rows.clear()
    for n in names:
        env = lb.lane_db_env(env_file, reader=n)
        assert env == {"LANE_SUPABASE_URL": URL, "LANE_SUPABASE_KEY": kv2[var(n)]}
        assert c.get(PATH, headers={"apikey": env["LANE_SUPABASE_KEY"]}).status_code == 200
    assert [r["reader"] for r in rows] == names, "每个读者用 lane_bot 交给它的那一把读,日志里记的是它自己的名字"

    # 3. 屏幕上从头到尾没有出现过任何一把 token
    shown = capsys.readouterr()
    assert not any(t in shown.out + shown.err for t in kv2.values() if t.startswith(lb.READ_TOKEN_PREFIX))

    # 4. 撤回:地址去掉,所有人回老路;token 还在
    assert lt.cmd_off(env_file) == 0
    assert all(lb.lane_db_env(env_file, reader=n)["LANE_SUPABASE_KEY"] == PUB for n in names)
    assert lt.cmd_run(env_file, URL, 0, "") == 0 and lb.lane_db_env(env_file, reader="lane-a")["LANE_SUPABASE_KEY"] == kv2[var("lane-a")]

    # 5. 给一个人换一把:只有他的变了;Railway 那头是旧值 ⇒ 没验通之前所有人先回老路,新值在剪贴板里
    assert lt.cmd_run(env_file, URL, 0, "lane-b") == 1
    kv3 = lb.parse_env(env_file.read_text(encoding="utf-8"))
    assert kv3[var("lane-b")] != kv2[var("lane-b")] and all(kv3[var(n)] == kv2[var(n)] for n in names if n != "lane-b")
    assert lt.URL_VAR not in kv3 and all(lb.lane_db_env(env_file, reader=n)["LANE_SUPABASE_KEY"] == PUB for n in names)
    assert len(copied) == 2 and lr.readers(copied[1])[kv3[var("lane-b")]] == "lane-b"
    monkeypatch.setenv(lr.ENV, copied[1])
    assert lt.cmd_run(env_file, URL, 0, "") == 0
    assert c.get(PATH, headers={"apikey": kv2[var("lane-b")]}).status_code == 401, "换下来的那把作废了"
    assert lt.cmd_run(env_file, URL, 0, "nobody") == 2 and lt.cmd_run(env_file, "http://not-https/lane", 0, "") == 2
