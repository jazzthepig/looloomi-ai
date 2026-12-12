"""S-1004:群找不到时,贴文不许静默。

2026-11-02 建群,chat_id 缓存 30 天且只在第一次找到时写;12-02 13:10 UTC 过期,之后新闻推送与 ③ 的每日决定九天一条都没
发出去,两条循环每一轮都记 ok(「干跑」)。这里钉三件事:在用的群不过期;token 配着而群找不到 ⇒ 不是 ok;写了没发的那一条
每小时再试,群回来就补发。
"""
from __future__ import annotations

import asyncio
import datetime as dt
import itertools

import pytest

import src.api.notify as notify
import src.api.store as store
import src.data.execution.exposure_decision as X
import src.data.ops.news_feed as nf
import src.data.style.header as hdr

NOW = dt.datetime(2026, 12, 11, 5, 0, tzinfo=dt.timezone.utc)
D = "2026-12-10"


def _redis(monkeypatch, cached):
    sets: list[tuple] = []

    async def rget(key):
        return cached, "ok"

    async def rset(key, data, ttl=7200):
        sets.append((key, data, ttl))
        return True

    monkeypatch.setattr(store, "redis_get_key_status", rget)
    monkeypatch.setattr(store, "redis_set_key", rset)
    return sets


def _finder(monkeypatch, found):
    async def find(title):
        return found
    monkeypatch.setattr(notify, "telegram_find_chat", find)


# ── 找群 ──────────────────────────────────────────────────────────────────────

def test_a_chat_in_use_never_expires(monkeypatch):
    monkeypatch.delenv("TELEGRAM_FEED_CHAT_ID", raising=False)
    chat = {"id": "-4001", "title": "Looloomi AI", "type": "group"}
    sets = _redis(monkeypatch, chat)
    _finder(monkeypatch, None)                                        # getUpdates 里早就没有它了
    for _ in range(3):
        assert asyncio.run(nf.resolve_feed_chat())[0] == "-4001"
    assert sets == [(nf.CHAT_KEY, chat, nf.CHAT_TTL_S)] * 3, "每次命中都续期 —— 原来一次都不续,30 天后推送静悄悄地停了"


def test_env_wins_and_discovery_caches_and_nothing_found_is_empty(monkeypatch):
    sets = _redis(monkeypatch, None)
    _finder(monkeypatch, {"id": "-7", "title": "Looloomi AI", "type": "group"})
    monkeypatch.setenv("TELEGRAM_FEED_CHAT_ID", "-100")
    assert asyncio.run(nf.resolve_feed_chat()) == ("-100", "env") and sets == []
    monkeypatch.delenv("TELEGRAM_FEED_CHAT_ID")
    assert asyncio.run(nf.resolve_feed_chat())[0] == "-7" and sets[-1][2] == nf.CHAT_TTL_S
    _finder(monkeypatch, None)
    n = len(sets)
    chat, why = asyncio.run(nf.resolve_feed_chat())
    assert chat == "" and "getUpdates" in why and len(sets) == n


# ── 判据:纯函数 ───────────────────────────────────────────────────────────────

def test_unsent_is_exactly_configured_and_no_chat_and_something_to_send():
    for configured, chat, n in itertools.product((True, False), ("", "-100"), (0, 1, 5)):
        why = nf.unsent_reason(configured, chat, "找不到", n)
        assert (why is not None) == (configured and not chat and n > 0), (configured, chat, n)
        if why:
            assert f"{n} 条没发出去" in why and "找不到" in why


def test_a_decision_that_was_not_posted_is_not_ok_unless_posting_is_off():
    base = {"ok": True, "d": D, "posted": False, "why": "…"}
    for configured, posted, chat in itertools.product((True, False), (True, False), ("", "-100")):
        r = X.with_post_status(dict(base), configured=configured, posted=posted, chat=chat, why="getUpdates 里没有")
        assert r["ok"] == (not configured or posted), (configured, posted, chat)
        if not r["ok"]:
            assert r["status"] == "unposted" and ("群找不到" in r["why"]) == (not chat) and r["d"] == D


# ── 写了没发的那一条:每小时再试 ───────────────────────────────────────────────

def _late(monkeypatch, *, chat, send_ok=True, row=True, write_ok=True):
    sent, ups = [], []

    async def resolve():
        return (chat, "redis(Looloomi AI)") if chat else ("", "getUpdates 里没有叫「Looloomi AI」的群")

    async def read_all(table, params):
        assert table == X.TABLE and params["d"] == f"eq.{D}"
        return [{"d": D, "rationale": "规则敞口 0.0。", "posted_at": None, "rule_exposure": 0.0}] if row else []

    async def tg(text, chat_id=None, parse_mode=None, disable_preview=True):
        sent.append((chat_id, text))
        return send_ok

    async def ups_(table, rows, on_conflict=None):
        ups.append((table, rows, on_conflict))
        return write_ok

    monkeypatch.setattr(nf, "resolve_feed_chat", resolve)
    monkeypatch.setattr(hdr, "_read_all", read_all)
    monkeypatch.setattr(notify, "notify_telegram", tg)
    monkeypatch.setattr(store, "supabase_upsert_table", ups_)
    return asyncio.run(X._post_late(D, NOW)), sent, ups


def test_while_the_chat_is_missing_every_hour_says_so_and_sends_nothing(monkeypatch):
    r, sent, ups = _late(monkeypatch, chat="")
    assert not r["ok"] and r["status"] == "unposted" and "群找不到" in r["why"] and sent == [] and ups == []


def test_when_the_chat_comes_back_the_same_text_goes_out_once_and_the_time_is_recorded(monkeypatch):
    r, sent, ups = _late(monkeypatch, chat="-4001")
    assert r["ok"] and r["status"] == "posted_late" and r["posted"]
    assert len(sent) == 1 and sent[0][0] == "-4001" and D in sent[0][1] and "规则敞口 0.0。" in sent[0][1]
    assert len(ups) == 1 and ups[0][0] == X.TABLE and ups[0][2] == "d"
    assert ups[0][1][0]["posted_at"] == NOW.isoformat() and ups[0][1][0]["rule_exposure"] == 0.0, "整行写回,只多一个时间"


def test_a_failed_send_records_no_time(monkeypatch):
    r, sent, ups = _late(monkeypatch, chat="-4001", send_ok=False)
    assert not r["ok"] and "发送失败" in r["why"] and len(sent) == 1 and ups == []


@pytest.mark.parametrize("posted_at,configured,expect", [(None, True, "late"), ("2026-12-11T03:00:00+00:00", True, "done"),
                                                         (None, False, "done")])
def test_run_once_retries_only_an_unposted_row_while_posting_is_on(monkeypatch, posted_at, configured, expect):
    called = []

    async def read_all(table, params):
        return [{"d": D, "posted_at": posted_at}]

    async def late(d, now):
        called.append(d)
        return {"ok": True, "status": "posted_late"}

    monkeypatch.setattr(hdr, "_read_all", read_all)
    monkeypatch.setattr(notify, "telegram_configured", lambda: configured)
    monkeypatch.setattr(X, "_post_late", late)
    r = asyncio.run(X.run_once(NOW))
    assert (called == [D]) == (expect == "late")
    assert r["status"] == ("posted_late" if expect == "late" else "already_done")
