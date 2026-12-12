"""查询串里的时间不许带 `+`(12-12)。

`supabase_fresh_t1_symbols` 把 `datetime.isoformat()`(…+00:00)直接拼进 URL:`+` 在查询串里是空格 ⇒ PostgREST 400
「invalid input syntax for type timestamp」⇒ 函数照规矩回 None(问不了)⇒ 每小时的 T2 写端照规矩不写。每一层都「对」,合起来静默。
"""
import asyncio
from urllib.parse import parse_qs, urlsplit

import src.api.store as store


def test_occupancy_query_timestamp_survives_the_query_string(monkeypatch):
    seen = []

    class _R:
        status_code = 200

        def json(self):
            return [{"symbol": "btc"}]

    async def req(method, url, **kw):
        seen.append(url)
        return _R()

    monkeypatch.setattr(store, "_SB_URL", "https://x.supabase.co")
    monkeypatch.setattr(store, "_SB_KEY", "k")
    monkeypatch.setattr(store, "_supabase_request_with_retry", req)
    monkeypatch.setitem(store._T1_OCCUPANCY_CACHE, "syms", None)
    out = asyncio.run(store.supabase_fresh_t1_symbols(max_age_minutes=90))
    assert out == {"BTC"} and seen
    q = urlsplit(seen[0]).query
    assert "+" not in q, "查询串里的 + 会被当成空格"
    ts = parse_qs(q)["recorded_at"][0]
    assert ts.startswith("gte.") and ts.endswith("Z") and "T" in ts
