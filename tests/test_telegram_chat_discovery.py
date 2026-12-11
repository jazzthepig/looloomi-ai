"""S-1004 补注 3:找群失败要说清看到了什么;群名不分大小写与空格;错误文本里不许有 token;不自己认一个没指定的群。

12-11 的情形:Jazz 私聊机器人发了 /start,期望它「认出来」—— 私聊没有群名,也不是要发的那个群。原来的失败原因只有一句
「getUpdates 里没有叫『Looloomi AI』的群」,分不出是没有更新、只有私聊、群名对不上,还是请求失败。
"""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

import src.api.notify as N
import src.api.store as store
import src.data.ops.news_feed as nf

#: 假 token,运行时拼出来 —— 文件里写成一整串的话,它本身就会被「被跟踪文件里不许有 key」那道守卫当成真 key(12-11 就这样红了一次)。
TOKEN = "123456789:" + "AA" + "Fake" * 8 + "x"
PRIVATE = {"update_id": 1, "message": {"chat": {"id": 7001, "type": "private", "first_name": "Jazz", "username": "jazz_x"}, "text": "/start"}}
GROUP = {"update_id": 2, "message": {"chat": {"id": -100555, "type": "supergroup", "title": "Looloomi AI"}, "text": "/start@CometCloudAI_bot"}}
OTHER = {"update_id": 3, "my_chat_member": {"chat": {"id": -4002, "type": "group", "title": "CometCloud AI"}}}


class _Resp:
    def __init__(self, status: int, body):
        self.status_code, self._body = status, body
        self.text = json.dumps(body, ensure_ascii=False)

    def json(self):
        return self._body


def _use(monkeypatch, *, updates=None, status=200, body=None, exc=None):
    calls: list[str] = []

    class Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, params=None):
            calls.append(url)
            if exc is not None:
                raise exc
            return _Resp(status, body if body is not None else {"ok": True, "result": updates or []})

    monkeypatch.setattr(N, "_TOKEN", TOKEN)
    monkeypatch.setattr(N.httpx, "AsyncClient", Client)
    return calls


def _no_cache(monkeypatch):
    sets: list = []

    async def rget(key):
        return None, "miss"

    async def rset(key, data, ttl=7200):
        sets.append((key, data, ttl))
        return True

    monkeypatch.setattr(store, "redis_get_key_status", rget)
    monkeypatch.setattr(store, "redis_set_key", rset)
    monkeypatch.delenv("TELEGRAM_FEED_CHAT_ID", raising=False)
    monkeypatch.delenv("TELEGRAM_FEED_CHAT_TITLE", raising=False)
    return sets


def test_title_matching_ignores_case_spaces_and_punctuation_but_not_the_name():
    k = N.title_key
    assert k("Looloomi AI") == k("looloomi ai") == k("LooloomiAI") == k("  LOOLOOMI-AI ") == "looloomiai"
    assert k("Looloomi AI") != k("CometCloud AI") and k(None) == "" and k("") == ""


def test_the_group_is_found_by_its_title_in_any_spelling(monkeypatch):
    _use(monkeypatch, updates=[PRIVATE, GROUP, OTHER])
    assert asyncio.run(N.telegram_find_chat("looloomi ai")) == {"id": "-100555", "title": "Looloomi AI", "type": "supergroup"}


def test_a_miss_says_what_was_seen_and_private_chats_are_only_counted(monkeypatch):
    _use(monkeypatch, updates=[PRIVATE, PRIVATE, OTHER])
    assert asyncio.run(N.telegram_find_chat("Looloomi AI")) is None
    s = N.scan_summary(N.TELEGRAM_SCAN)
    assert "待处理 3 条" in s and "私聊 ×2" in s and "group「CometCloud AI」" in s
    assert "Jazz" not in s and "jazz_x" not in s and "7001" not in s, "私聊的名字和 id 不进原因 —— 原因会写进库"


def test_a_refused_request_is_reported_with_its_status(monkeypatch):
    _use(monkeypatch, status=409, body={"ok": False, "error_code": 409, "description": "Conflict: terminated by other getUpdates request"})
    assert asyncio.run(N.telegram_find_chat("Looloomi AI")) is None
    s = N.scan_summary(N.TELEGRAM_SCAN)
    assert "409" in s and "Conflict" in s


def test_an_error_never_carries_the_token(monkeypatch):
    calls = _use(monkeypatch, exc=httpx.ConnectError(f"failed: https://api.telegram.org/bot{TOKEN}/getUpdates?limit=100"))
    assert asyncio.run(N.telegram_find_chat("Looloomi AI")) is None and calls
    s = N.scan_summary(N.TELEGRAM_SCAN)
    assert "ConnectError" in s and TOKEN not in s and "FakeToken" not in s
    assert N._scrub(f"x bot{TOKEN}/y") == "x bot<token>/y" and N._scrub("bot987654321:ZZZZZZZZZZZZZZZZZZZZZZZZZ") == "bot<token>"


def test_a_private_start_does_not_find_the_group_and_the_reason_says_so(monkeypatch):
    """12-11 那一次:只有私聊里的 /start。不缓存任何东西,原因里写明看到了私聊、该去群里点名机器人。"""
    sets = _no_cache(monkeypatch)
    _use(monkeypatch, updates=[PRIVATE])
    chat, why = asyncio.run(nf.resolve_feed_chat())
    assert chat == "" and sets == []
    assert "私聊" in why and "/start@" in why and "Looloomi AI" in why and "待处理 1 条" in why


def test_an_unnamed_group_is_never_adopted_on_its_own(monkeypatch):
    """机器人在另一个群里(哪怕是我们自己的品牌名),没被指定就不发过去 —— 发到错的群就是对错的人公开发内容。"""
    sets = _no_cache(monkeypatch)
    _use(monkeypatch, updates=[OTHER, PRIVATE])
    chat, why = asyncio.run(nf.resolve_feed_chat())
    assert chat == "" and sets == [] and "CometCloud AI" in why


def test_a_named_list_of_titles_is_honoured_in_order(monkeypatch):
    sets = _no_cache(monkeypatch)
    monkeypatch.setenv("TELEGRAM_FEED_CHAT_TITLE", "Desk A, looloomi ai")
    assert nf.feed_titles() == ["Desk A", "looloomi ai"]
    _use(monkeypatch, updates=[GROUP, OTHER])
    chat, why = asyncio.run(nf.resolve_feed_chat())
    assert chat == "-100555" and "Looloomi AI" in why and sets and sets[-1][1]["id"] == "-100555"


def test_summary_of_nothing_is_empty():
    assert N.scan_summary({}) == "" and "失败" in N.scan_summary({"error": "ReadTimeout: "})
