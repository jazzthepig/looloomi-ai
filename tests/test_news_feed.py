"""新闻流(11-02,Jazz「先做成 All Things AI 那样的 feed」):相关性整词匹配、同一故事多家报只留先到的、
没模型时模板帖子合规、干跑不发、模型吐买卖词整条丢掉。"""
from __future__ import annotations

import asyncio
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from src.data.ops import news_feed as nf  # noqa: E402


@pytest.fixture(autouse=True)
def _no_live_model(monkeypatch):
    """S-987(12-09):这份文件里测模板分支的用例没有关模型 —— 在配了模型地址的机器上,它们会去打真的模型端点,
    `test_run_once_is_dry_without_channel_and_writes_every_new_item` 因此直接红(走了模型分支,模板断言不成立)。
    门的结论不能取决于那台机器的环境变量。默认:没配模型;谁碰到 `_chat` 谁红。要测模型分支的用例照旧自己把这两个换成假的。"""
    from src.data.narrative import llm_narrator as ln
    monkeypatch.setattr(ln, "configured", lambda: False)

    async def reached_the_model(*a, **k):
        raise AssertionError("测试打到了真的模型端点 —— 要测模型分支就自己接假的 _chat")
    monkeypatch.setattr(ln, "_chat", reached_the_model)


def test_relevance_matches_whole_words_and_scores_sources():
    hits, macro = nf.relevance("Hyperliquid liquidations top $1B as Bitcoin slides; SEC weighs stablecoin rules", "")
    assert hits == ["BTC", "HYPE"] and "liquidations" in macro and "sec" in macro
    assert nf.relevance("Solar panel maker raises Series A", "")[0] == [], "sol 不能从 solar 里匹出来"
    assert nf.score(["BTC", "HYPE"], ["sec", "stablecoin", "liquidations", "etf"], "SEC") == 2 * 2 + 3 + 2
    assert nf.score([], [], "Decrypt") < nf.MIN_SCORE, "没点到名字也没宏观词的不发"


def test_same_story_from_a_second_outlet_is_marked_dup():
    a = {"id": "a", "title": "Circle files for IPO on NYSE, seeks $5B valuation", "source": "The Block"}
    b = {"id": "b", "title": "Circle files IPO on NYSE seeking $5B valuation", "source": "CoinDesk"}
    c = {"id": "c", "title": "Fed holds rates, signals one cut this year", "source": "Federal Reserve"}
    out = nf.dedupe([a, b, c], recent=[{"id": "old", "title": "Fed holds rates steady, signals one cut this year"}])
    assert [o["dup_of"] for o in out] == [None, "a", "old"]


def test_template_post_is_html_escaped_and_uses_the_compliance_enum_only():
    it = {"title": "Tether & Circle <rivalry> heats up", "summary_raw": "USDT supply hits record", "source": "DL News",
          "link": "https://example.com/a?b=1&c=2"}
    txt = nf.template_post(it, {"CRCL": {"grade": "C", "signal": "NEUTRAL"}, "USDT": {"grade": None}})
    assert txt.startswith("<b>Tether &amp; Circle &lt;rivalry&gt; heats up</b>")
    assert "CometCloud 视角 · CRCL C · NEUTRAL" in txt and 'href="https://example.com/a?b=1&amp;c=2"' in txt
    import re
    assert not re.search(r"\b(buy|sell|accumulate|avoid|reduce)\b", txt, re.I)


def test_llm_post_drops_banned_words_and_falls_back(monkeypatch):
    from src.data.narrative import llm_narrator as ln
    monkeypatch.setattr(ln, "configured", lambda: True)

    async def chat_bad(msgs, temperature=0.4, max_tokens=1400):
        return "Great news, investors should buy BTC now."

    async def chat_ok(msgs, temperature=0.4, max_tokens=1400):
        return "Circle filed. It matters for stablecoin rails. CometCloud view: CRCL C, NEUTRAL."
    it = {"title": "Circle files", "summary_raw": "", "source": "The Block", "link": "https://x/y"}
    monkeypatch.setattr(ln, "_chat", chat_bad)
    assert asyncio.run(nf.llm_post(it, {})) is None
    monkeypatch.setattr(ln, "_chat", chat_ok)
    out = asyncio.run(nf.llm_post(it, {"CRCL": {"grade": "C", "signal": "NEUTRAL"}}))
    assert out and out.startswith("<b>Circle files</b>") and "CometCloud view" in out


def test_run_once_is_dry_without_channel_and_writes_every_new_item(monkeypatch):
    import src.api.notify as notify
    import src.api.store as store
    import src.data.style.header as hdr
    sent, up = [], []
    now = dt.datetime(2026, 11, 2, 12, 0, tzinfo=dt.timezone.utc)

    async def fetch(_now):
        return [{"id": "n1", "source": "The Block", "title": "Hyperliquid volumes hit record as HYPE rallies", "link": "https://t/1",
                 "published_at": None, "fetched_at": _now.isoformat(), "summary_raw": "perps dex"},
                {"id": "n2", "source": "Decrypt", "title": "Celebrity launches memecoin", "link": "https://t/2",
                 "published_at": None, "fetched_at": _now.isoformat(), "summary_raw": ""},
                {"id": "old", "source": "Decrypt", "title": "already here", "link": "https://t/old",
                 "published_at": None, "fetched_at": _now.isoformat(), "summary_raw": ""}], ["SEC"]

    async def read_all(t, params):
        if t == nf.TABLE:
            return [{"id": "old", "title": "already here", "posted_at": None}]
        if t == "cis_official_daily":
            return [{"symbol": "HYPE", "d": "2026-11-01", "grade": "B", "signal": "STRONG OUTPERFORM"}]
        raise AssertionError(t)

    async def ups(t, rows, on_conflict):
        up.extend(rows)
        return True

    async def tg(text, chat_id=None, parse_mode=None, disable_preview=True):
        sent.append((chat_id, text))
        return True
    monkeypatch.setattr(nf, "fetch_items", fetch)
    monkeypatch.setattr(hdr, "_read_all", read_all)
    monkeypatch.setattr(store, "supabase_upsert_table", ups)
    monkeypatch.setattr(notify, "notify_telegram", tg)
    monkeypatch.setattr(notify, "telegram_configured", lambda: True)
    monkeypatch.delenv("TELEGRAM_FEED_CHAT_ID", raising=False)
    found = {}

    async def find(title):
        return found.get(title)

    async def rget(key):
        return None, "miss"

    async def rset(key, data, ttl=7200):
        return True
    monkeypatch.setattr(notify, "telegram_find_chat", find)
    monkeypatch.setattr(store, "redis_get_key_status", rget)
    monkeypatch.setattr(store, "redis_set_key", rset)
    r = asyncio.run(nf.run_once(now))
    # S-1004:token 配着、有候选、群找不到 —— 以前这里断言的是 r["ok"],那正是 12-02 起九天没人知道推送停了的原因。
    assert not r["ok"] and r["status"] == "failed" and "1 条没发出去" in r["why"]
    assert r["dry"] and r["new"] == 2 and r["candidates"] == 1 and r["posted"] == 0 and sent == []
    assert {x["id"] for x in up} == {"n1", "n2"} and next(x for x in up if x["id"] == "n1")["hits"] == ["HYPE"]
    assert "STRONG OUTPERFORM" in next(x for x in up if x["id"] == "n1")["post_text"]
    assert r["failed_sources"] == ["SEC"]
    up.clear()
    monkeypatch.setenv("TELEGRAM_FEED_CHAT_ID", "-100123")
    r = asyncio.run(nf.run_once(now))
    assert r["posted"] == 1 and sent[0][0] == "-100123" and "<b>Hyperliquid volumes" in sent[0][1]
    assert next(x for x in up if x["id"] == "n1")["posted_at"] == now.isoformat()
    # 没 env 时按群名从 getUpdates 找(11-02 Jazz 建的「Looloomi AI」群)
    monkeypatch.delenv("TELEGRAM_FEED_CHAT_ID", raising=False)
    found["Looloomi AI"] = {"id": "-4001", "title": "Looloomi AI", "type": "group"}
    sent.clear()
    r = asyncio.run(nf.run_once(now))
    assert r["posted"] == 1 and sent[0][0] == "-4001" and "getUpdates" in r["chat"]


def test_loop_is_registered_and_table_is_in_the_migration():
    src = (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    assert "_news_feed_loop" in src and "_start_news_feed_loop" in src
    mig = (ROOT / "migrations/2026-11-02_feed_items.sql").read_text(encoding="utf-8")
    for col in nf.WRITES_COLUMNS[nf.TABLE]:
        assert col in mig, col


def test_third_party_price_targets_are_not_reposted_and_boilerplate_is_stripped():
    """11-02 第一批真帖:Coinbase「price target slashed 53%」、Bitwise「fair value $197,000」—— 别人的目标价转一下也是我们在说。"""
    assert nf.unpostable("Coinbase downgraded; price target slashed 53%", "") == "含「price target」"
    assert nf.unpostable("Bitcoin's \"Fair Value\" of $197,000", "") == "含「fair value」"
    assert nf.unpostable("Strategy resumes Bitcoin purchases with $66M", "") is None, "purchase 是新闻事实,不是建议"
    assert nf.clean_summary("Andre details BTC as a liquidity canary. This post Bitwise: X first appeared on Bitcoin Magazine.") \
        == "Andre details BTC as a liquidity canary."
    assert nf.clean_summary("Plain body.") == "Plain body."


def test_narrator_status_never_carries_the_key():
    """11-03:httpx 把整段 Authorization 头写进异常,状态口把它原样回给了 curl(密钥进了聊天记录)。"""
    from src.data.narrative import llm_narrator as ln
    ln._note("LocalProtocolError: Illegal header value b'Bearer sk-cp-opaiJT32bm7mWkn73v5YVH5tjtqFUZsK \\n  aJ7jTMe0EFp'")
    assert "opaiJT32" not in ln.LAST_ERROR["why"] and "aJ7jTMe0" not in ln.LAST_ERROR["why"] and "Illegal header value" in ln.LAST_ERROR["why"]
    ln._note("HTTP 401: invalid api key sk-cp-abcdefghijklmnopqrstuvwxyz")
    assert "abcdefghij" not in ln.LAST_ERROR["why"]
    src = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "mcp[cli]>=1.6.0,<2" in src, "mcp 2.x 改名 FastMCP,不钉死 /mcp 整个不挂"


def test_configured_but_failing_llm_is_reported_as_degraded(monkeypatch):
    """11-03:key 带换行 / URL 少 /v1 时帖子悄悄回落模板,库里看不出 —— 配了模型却没用上 ⇒ 这一轮记 degraded + 原因。"""
    from src.data.narrative import llm_narrator as ln
    import src.api.notify as notify
    import src.api.store as store
    import src.data.style.header as hdr
    now = dt.datetime(2026, 11, 3, 3, 0, tzinfo=dt.timezone.utc)

    async def fetch(_now):
        return [{"id": "n9", "source": "The Block", "title": "Hyperliquid volumes hit record", "link": "https://t/9",
                 "published_at": None, "fetched_at": _now.isoformat(), "summary_raw": "x"}], []

    async def read_all(t, params):
        return [] if t == nf.TABLE else [{"symbol": "HYPE", "d": "2026-11-02", "grade": "B", "signal": "OUTPERFORM"}]

    async def ups(t, rows, on_conflict):
        return True

    async def chat_fail(msgs, temperature=0.4):
        ln._note("HTTP 401: invalid key")
        return None
    monkeypatch.setattr(nf, "fetch_items", fetch)
    monkeypatch.setattr(hdr, "_read_all", read_all)
    monkeypatch.setattr(store, "supabase_upsert_table", ups)
    monkeypatch.setattr(notify, "telegram_configured", lambda: False)
    monkeypatch.setenv("TELEGRAM_FEED_CHAT_ID", "-1")
    monkeypatch.setattr(ln, "configured", lambda: True)
    monkeypatch.setattr(ln, "_chat", chat_fail)
    r = asyncio.run(nf.run_once(now))
    assert r["ok"] is False and r["status"] == "degraded" and "401" in r["reason"] and r["candidates"] == 1


def test_reasoning_model_thinking_never_reaches_the_channel(monkeypatch):
    """11-05:MiniMax-M3 回复带 <think>…</think> —— 剥掉再发;思考段没闭合(被截断)就整条弃用,绝不把思考发进群。"""
    from src.data.narrative import llm_narrator as ln
    monkeypatch.setattr(ln, "configured", lambda: True)
    it = {"title": "Circle files", "summary_raw": "", "source": "The Block", "link": "https://x/y"}

    async def chat_think(msgs, temperature=0.4, max_tokens=1400):
        return "<think>The user wants a post. Facts: CRCL C.</think>\nCircle filed. It matters for stablecoin rails."

    async def chat_cut(msgs, temperature=0.4, max_tokens=1400):
        return "<think>The user wants a post and I am still thinking about"
    monkeypatch.setattr(ln, "_chat", chat_think)
    out = asyncio.run(nf.llm_post(it, {}))
    assert out and "think" not in out.lower() and "Circle filed." in out
    monkeypatch.setattr(ln, "_chat", chat_cut)
    assert asyncio.run(nf.llm_post(it, {})) is None


def test_coingecko_news_and_insights_parse_with_coin_tags():
    now = dt.datetime(2026, 11, 6, tzinfo=dt.timezone.utc)
    cmap = {"bitcoin": "BTC", "wrapped-solana": "SOL"}
    news = nf.cg_news_items([{"title": "Fed holds; bitcoin steadies", "url": "https://x.example/a", "posted_at": "2026-11-06T01:00:00Z",
                              "type": "news", "source_name": "Crypto Briefing", "related_coin_ids": ["bitcoin", "unknown-coin"]},
                             {"title": "How options work", "url": "https://x.example/g", "type": "guide", "related_coin_ids": ["bitcoin"]},
                             {"title": "", "url": "https://x.example/b"}], now, cmap)
    assert len(news) == 1 and news[0]["cg_hits"] == ["BTC"] and news[0]["source"].startswith(nf.CG_NEWS_SOURCE)
    ins = nf.cg_insight_items([{"title": "Solana memecoin launches surge", "description": "Rising launches.", "posted_at": "2026-06-15T03:56:19Z",
                                "related_coin_ids": ["wrapped-solana"]},
                               {"title": "no coin", "posted_at": "2026-06-15T03:56:19Z", "related_coin_ids": []}], now, cmap)
    assert len(ins) == 1 and ins[0]["cg_hits"] == ["SOL"] and ins[0]["link"] == "https://www.coingecko.com/en/coins/wrapped-solana"
    assert ins[0]["id"] != nf.item_id(ins[0]["link"]), "同一币的多条洞察不能因为链接相同而互相覆盖"


def test_eodhd_news_maps_symbols_and_strips_html():
    now = dt.datetime(2026, 11, 20, tzinfo=dt.timezone.utc)
    rows = [
        {"date": "2026-11-20T12:00:00+00:00", "title": "Bitcoin steadies", "content": "<p>ETH mentioned.</p>",
         "link": "https://news.example/a", "symbols": ["BTC-USD.CC", "ETH-USD.CC", "AAPL.US"]},
        {"title": "", "link": "https://news.example/b", "symbols": ["BTC-USD.CC"]},
        {"title": "Circle files", "link": "https://news.example/c", "symbols": "COIN.US, MSTR.US"},
    ]
    items = nf.eodhd_news_items(rows, now)
    assert len(items) == 2
    assert items[0]["vendor_hits"] == ["BTC", "ETH"] and items[0]["summary_raw"] == "ETH mentioned."
    assert items[0]["source"] == nf.EODHD_NEWS_SOURCE and items[0]["published_at"] == "2026-11-20T12:00:00+00:00"
    assert items[1]["vendor_hits"] == ["COIN", "MSTR"]
    assert nf.eodhd_symbol_hit("HYPE-USD.CC") == "HYPE"
    assert nf.eodhd_symbol_hit("BRK-B.US") is None


def test_cg_news_does_not_call_the_network_unless_explicitly_live(monkeypatch):
    import src.data.market.data_layer as dl
    monkeypatch.delenv("CG_NEWS_LIVE", raising=False)
    monkeypatch.setattr(dl, "CG_API_KEY", "present")

    def boom():
        raise AssertionError("CoinGecko news was called")

    monkeypatch.setattr(dl, "_get_cg_client", boom)
    now = dt.datetime(2026, 11, 20, tzinfo=dt.timezone.utc)
    items, failed = asyncio.run(nf.fetch_cg(now))
    assert items == [] and failed == []


def test_fetch_eodhd_is_one_call_and_does_not_leak_the_key(monkeypatch):
    import src.data.market.data_layer as dl
    nf._eodhd_news_cache = None
    monkeypatch.setattr(dl, "EODHD_KEY", "secret-token-value")
    monkeypatch.setattr(dl, "EODHD_BASE", "https://eodhd.example/api")
    calls = []

    class Resp:
        def raise_for_status(self):
            return None

        def json(self):
            return [{"date": "2026-11-20T00:00:00+00:00", "title": "Bitcoin steadies after the Fed",
                     "content": "Funding stays positive.", "link": "https://n/1", "symbols": ["BTC-USD.CC"]}]

    class Client:
        async def get(self, url, params=None, timeout=None):
            calls.append((url, dict(params or {})))
            return Resp()

    monkeypatch.setattr(dl, "_get_misc_client", lambda: Client())
    now = dt.datetime(2026, 11, 20, tzinfo=dt.timezone.utc)
    items, failed = asyncio.run(nf.fetch_eodhd(now))
    again, failed2 = asyncio.run(nf.fetch_eodhd(now))
    assert failed == [] and failed2 == [] and len(calls) == 1 and len(items) == 1 and again[0]["id"] == items[0]["id"]
    assert calls[0][0] == "https://eodhd.example/api/news"
    assert calls[0][1]["s"] == ",".join(nf.EODHD_NEWS_SYMBOLS)
    assert calls[0][1]["limit"] == "50"
    assert "secret-token-value" not in str(items) and "secret-token-value" not in str(failed)
    nf._eodhd_news_cache = None


def test_fetch_eodhd_without_a_key_fails_the_source_only(monkeypatch):
    import src.data.market.data_layer as dl
    nf._eodhd_news_cache = None
    monkeypatch.setattr(dl, "EODHD_KEY", "")
    items, failed = asyncio.run(nf.fetch_eodhd(dt.datetime(2026, 11, 20, tzinfo=dt.timezone.utc)))
    assert items == [] and failed == [nf.EODHD_NEWS_SOURCE]


# ── S-901(11-23):EODHD 新闻上线 22 小时 0 行,失败原因哪里都没记 ──────────────────────────────

class _Resp:
    def __init__(self, code=200, payload=None, text=""):
        self.status_code, self._payload, self.text = code, payload, text

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def _eodhd_env(monkeypatch, answer):
    """answer(params) → _Resp 或抛异常。返回记录调用的列表。"""
    import src.data.market.data_layer as dl
    nf._eodhd_news_cache = None
    nf._eodhd_state.update({"batch_bad_until": 0.0, "off_until": 0.0, "turn": 0})
    nf.EODHD_LAST.clear()
    monkeypatch.setattr(dl, "EODHD_KEY", "secret-token-value")
    monkeypatch.setattr(dl, "EODHD_BASE", "https://eodhd.example/api")
    calls = []

    class Client:
        async def get(self, url, params=None, timeout=None):
            calls.append(dict(params or {}))
            return answer(dict(params or {}))

    monkeypatch.setattr(dl, "_get_misc_client", lambda: Client())
    return calls


def _row(n, sym="BTC-USD.CC"):
    return {"date": "2026-11-23T00:00:00+00:00", "title": f"Bitcoin story {n}", "content": "x", "link": f"https://n/{n}",
            "symbols": [sym]}


def test_eodhd_batch_rejected_falls_back_to_single_symbols_and_records_why(monkeypatch):
    def answer(p):
        if "," in p["s"]:
            return _Resp(422, text='{"message":"Unprocessable"} https://eodhd.example/api/news?api_token=secret-token-value&s=x')
        return _Resp(200, [_row(p["s"], p["s"])])
    calls = _eodhd_env(monkeypatch, answer)
    now = dt.datetime(2026, 11, 23, 8, tzinfo=dt.timezone.utc)
    items, failed = asyncio.run(nf.fetch_eodhd(now))
    picks = nf.eodhd_single_picks(0)
    assert failed == [] and len(items) == len(picks) == 4
    assert [c["s"] for c in calls] == [",".join(nf.EODHD_NEWS_SYMBOLS)] + picks
    assert nf.EODHD_LAST["ok"] and nf.EODHD_LAST["mode"] == "single" and nf.EODHD_LAST["n"] == 4
    assert "HTTP 422" in nf.EODHD_LAST["why"] and "secret-token-value" not in str(nf.EODHD_LAST)
    # 6 小时内不再试一笔多代号;轮换往前走
    nf._eodhd_news_cache = None
    calls.clear()
    asyncio.run(nf.fetch_eodhd(now + dt.timedelta(minutes=20)))
    assert [c["s"] for c in calls] == nf.eodhd_single_picks(1) and all("," not in c["s"] for c in calls)
    assert calls[0]["limit"] == str(nf.EODHD_SINGLE_LIMIT) and calls[0]["api_token"] == "secret-token-value"


def test_eodhd_empty_batch_also_falls_back(monkeypatch):
    calls = _eodhd_env(monkeypatch, lambda p: _Resp(200, [] if "," in p["s"] else [_row(p["s"])]))
    items, failed = asyncio.run(nf.fetch_eodhd(dt.datetime(2026, 11, 23, 8, tzinfo=dt.timezone.utc)))
    assert failed == [] and len(items) == 4 and len(calls) == 5
    assert "一笔多代号 → HTTP 200,0 行" in nf.EODHD_LAST["why"]


def test_eodhd_auth_failure_stops_the_source_and_says_so(monkeypatch):
    calls = _eodhd_env(monkeypatch, lambda p: _Resp(403, text="Forbidden. Please contact support@eodhd.com"))
    now = dt.datetime(2026, 11, 23, 8, tzinfo=dt.timezone.utc)
    items, failed = asyncio.run(nf.fetch_eodhd(now))
    assert items == [] and failed == [nf.EODHD_NEWS_SOURCE] and len(calls) == 1, "授权类失败换参数没用 —— 不再逐个代号去撞"
    assert nf.EODHD_LAST["refused"] and "HTTP 403" in nf.EODHD_LAST["why"] and "Forbidden" in nf.EODHD_LAST["why"]
    items, failed = asyncio.run(nf.fetch_eodhd(now + dt.timedelta(minutes=20)))
    assert len(calls) == 1 and failed == [nf.EODHD_NEWS_SOURCE] and "HTTP 403" in nf.EODHD_LAST["why"], "暂停期间不打,但原因还在"
    assert nf.EODHD_LAST["at"] == (now + dt.timedelta(minutes=20)).isoformat()


def test_eodhd_exception_text_never_reaches_the_reason(monkeypatch):
    def answer(p):
        raise RuntimeError("GET https://eodhd.example/api/news?api_token=secret-token-value failed")
    _eodhd_env(monkeypatch, answer)
    items, failed = asyncio.run(nf.fetch_eodhd(dt.datetime(2026, 11, 23, 8, tzinfo=dt.timezone.utc)))
    assert items == [] and failed == [nf.EODHD_NEWS_SOURCE]
    assert "secret-token-value" not in str(nf.EODHD_LAST) and "RuntimeError" in nf.EODHD_LAST["why"]
    assert nf._scrub("x api_token=abc123&y", "") == "x api_token=***&y"


def test_eodhd_single_picks_rotate_through_every_symbol():
    seen = set()
    for turn in range(len(nf.EODHD_NEWS_SYMBOLS)):
        p = nf.eodhd_single_picks(turn)
        assert p[:2] == list(nf.EODHD_SINGLE_ALWAYS) and len(p) == 2 + nf.EODHD_SINGLE_ROTATE and len(set(p)) == len(p)
        seen.update(p)
    assert seen == set(nf.EODHD_NEWS_SYMBOLS)


def test_eodhd_result_is_recorded_as_its_own_loop_row():
    src = (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    seg = src[src.index("async def _news_feed_loop"):src.index("async def _start_news_feed_loop")]
    assert 'await _iteration_result("_news_feed_eodhd", _eo)' in seg, "失败:带原因记 refused / error"
    assert 'await _record_loop_attempt("_news_feed_eodhd", "ok", reason=' in seg and '"mode": _eo.get("mode")' in seg, \
        "成了也要记是哪条路成的 —— 否则读不出原来那种写法错在哪"
    nf_src = (ROOT / "src/data/ops/news_feed.py").read_text(encoding="utf-8")
    assert nf_src.count('"eodhd": eodhd') >= 3, "run_once 的三个出口都要带这一轮 EODHD 的结果"
