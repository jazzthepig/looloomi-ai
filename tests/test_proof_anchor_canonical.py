"""/api/v1/proof/anchors/{d}/canonical 给出的就是被哈希的那串字节(12-12;/chain 在浏览器里核它)。"""
import asyncio
import hashlib

from src.data.accounting.anchor import canonical, digest_of


def test_canonical_bytes_hash_to_the_digest_and_keep_non_ascii_and_float_forms():
    payload = {"d": "2026-12-10", "z": 1e-05, "k": 0.5, "名": "资金费", "rows": [{"b": 2, "a": None}]}
    body = canonical(payload)
    assert hashlib.sha256(body).hexdigest() == digest_of(payload)
    assert "资金费".encode() in body and b"1e-05" in body, "浏览器不该重写规范化 —— Python 的浮点写法(1e-05)JS 不会这么写"


def test_route_serves_the_stored_payload_bytes(monkeypatch):
    import src.data.style.header as hd
    from src.api.routers import ohlcv
    payload = {"d": "2026-12-10", "schema": "T-073 anchor v2", "v": 3.2e-07}

    async def read_all(table, params):
        assert table == "forward_anchor_daily" and params["d"] == "eq.2026-12-10"
        return [{"d": "2026-12-10", "digest": digest_of(payload), "payload": payload}]

    monkeypatch.setattr(hd, "_read_all", read_all)
    r = asyncio.run(ohlcv.proof_anchor_canonical("2026-12-10"))
    assert hashlib.sha256(r.body).hexdigest() == r.headers["x-anchor-digest"] == digest_of(payload)
    assert "immutable" in r.headers["cache-control"]
