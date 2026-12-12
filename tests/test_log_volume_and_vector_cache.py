"""S-994 / S-995:两件从线上日志里读出来的事。

S-994 —— Railway 每个副本每秒最多收 500 行日志,多的直接丢。12-10 量过一段 10 秒的线上日志:绝大多数是 httpx 给每个出站请求
记的 INFO(挂载的 MCP 库把根 logger 配成 INFO + Rich,80 列折行,一条记录 4–11 行)。真正的报错被挤掉。
S-995 —— 同一段日志里每四分钟三行 `[VectorStore] Redis SET … failed: HTTP Error 400`:向量缓存的写入从来没有成功过
(给 `/pipeline` 发的是一维数组);而 `/api/v1/cis/embeddings` 把带 NaN 的向量直接交给 JSON,整个回 500。
"""
from __future__ import annotations

import json
import logging
import math
import random
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


def test_per_request_http_client_lines_stay_out_of_the_log_whatever_configures_logging_later():
    import src.api.main  # noqa: F401 —— 导入应用就是配置发生的地方
    root = logging.getLogger()
    saved = (root.level, root.handlers[:])
    seen: list[str] = []

    class Catch(logging.Handler):
        def emit(self, record):
            seen.append(f"{record.name}:{record.levelname}:{record.getMessage()}")
    try:
        logging.basicConfig(level=logging.INFO, handlers=[Catch()], force=True)        # MCP 库在挂载时做的就是这件事(根 logger → INFO)
        for name in ("httpx", "httpcore"):
            assert logging.getLogger(name).getEffectiveLevel() >= logging.WARNING, name
            logging.getLogger(name).info('HTTP Request: GET https://example.invalid/rest/v1/x "HTTP/1.1 200 OK"')
            logging.getLogger(name).warning("真的出事了")
        logging.getLogger("src.data.anything").info("应用自己的 INFO 照常出")
    finally:
        root.setLevel(saved[0])
        root.handlers[:] = saved[1]
    assert not any("HTTP Request" in s for s in seen), "逐请求的那一行不该进日志"
    assert sum("真的出事了" in s for s in seen) == 2 and any("照常出" in s for s in seen)


def test_the_two_settings_sit_before_anything_that_could_configure_logging():
    src = (ROOT / "src" / "api" / "main.py").read_text(encoding="utf-8")
    first_third_party = src.index("\nfrom fastapi import")
    assert src.index('os.environ.setdefault("COLUMNS"') < first_third_party, "列宽要在第一个 Rich 控制台创建之前定下来"
    assert src.index('for _noisy_logger in ("httpx", "httpcore")') < first_third_party


def test_the_cache_write_sends_a_list_of_commands_and_a_200_with_an_error_is_not_a_write(monkeypatch):
    from src.data.vector import store
    body = store.pipeline_body("cis:embeddings", '{"BTC": [0.1]}', 600)
    assert body == [["SET", "cis:embeddings", '{"BTC": [0.1]}', "EX", "600"]], "/pipeline 收的是命令的数组(二维);一维 ⇒ 400"
    assert store.pipeline_ok(b'[{"result":"OK"}]')
    for bad in (b'[{"error":"ERR wrong number of arguments"}]', b'{"error":"Unauthorized"}', b"[]", b"not json", b'[{"result":"OK"},{"error":"x"}]'):
        assert not store.pipeline_ok(bad), bad

    sent = {}

    class Resp:
        def __init__(self, raw):
            self.raw = raw

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self.raw

    def fake_urlopen(req, timeout=None):
        sent["url"], sent["body"] = req.full_url, json.loads(req.data)
        return Resp(sent.get("answer", b'[{"result":"OK"}]'))
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("UPSTASH_REDIS_REST_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("UPSTASH_REDIS_REST_TOKEN", "t")
    assert store._redis_set("k", "v", 60) is True
    assert sent["url"].endswith("/pipeline") and isinstance(sent["body"][0], list) and sent["body"] == [["SET", "k", "v", "EX", "60"]]
    sent["answer"] = b'[{"error":"ERR"}]'
    assert store._redis_set("k", "v", 60) is False, "回了 200 但那条命令报错 ⇒ 没写成"


def test_the_embeddings_endpoint_answers_when_vectors_carry_unmeasured_dims(monkeypatch):
    from src.api.routers import vector
    nan = float("nan")
    emb = {"BTC": [0.5, nan, 0.25] + [0.1] * 15, "ETH": [nan] * 18}
    monkeypatch.setattr(vector, "_embeddings_read_through", lambda: (emb, {"source": "record"}))
    monkeypatch.setattr(vector, "_load_store", lambda: (lambda: emb, lambda: {"computed_at": 1.0}, lambda: 12.0))
    app = FastAPI()
    app.include_router(vector.router)
    c = TestClient(app)
    r = c.get("/api/v1/cis/embeddings")
    assert r.status_code == 200, r.text[:200]
    body = r.json()
    assert body["total"] == 2 and body["embeddings"]["BTC"][:3] == [0.5, None, 0.25] and body["embeddings"]["ETH"] == [None] * 18
    one = c.get("/api/v1/cis/embeddings?symbol=eth")
    assert one.status_code == 200 and one.json()["vector"] == [None] * 18 and one.json()["dims"] == 18
    assert c.get("/api/v1/cis/embeddings?symbol=NOPE").status_code == 404
    assert math.isnan(emb["BTC"][1]), "内存里的向量不动(相似度计算靠 NaN 跳过没量到的维度)"


def test_the_embeddings_endpoint_reports_the_real_length_and_labels_every_dim(monkeypatch):
    """S-995 补注 1:回答里写死「18 维」、给 18 个标签,而库里的向量是 27 维。这个接口此前一直 500,所以没人见过。"""
    from src.api.routers import vector
    from src.data.vector import embedder
    assert len(embedder.ASSET_DIM_LABELS) == embedder.ASSET_DIMS_V2 == 27 and len(set(embedder.ASSET_DIM_LABELS)) == 27
    assert list(embedder.ASSET_DIM_LABELS[:18]) == ["F/100", "M/100", "O/100", "S/100", "A/100", "CIS/100", "log_mcap/15", "chg_24h_norm",
                                                     "chg_7d_norm", "chg_30d_norm", "vol_mcap", "funding_rate", "oi_mcap_ratio", "ath_proximity",
                                                     "las/100", "confidence", "asset_class_enc", "regime_alignment"], "v1 的 18 个标签逐字不变"
    emb = {"NEW": [0.1] * 27, "OLD": [0.2] * 18}
    monkeypatch.setattr(vector, "_embeddings_read_through", lambda: (emb, {}))
    monkeypatch.setattr(vector, "_load_store", lambda: (lambda: emb, lambda: {}, lambda: None))
    app = FastAPI()
    app.include_router(vector.router)
    c = TestClient(app)
    allv = c.get("/api/v1/cis/embeddings").json()
    assert allv["dims"] == 27 and allv["dims_seen"] == [18, 27] and allv["dim_labels"] == list(embedder.ASSET_DIM_LABELS)
    new, old = c.get("/api/v1/cis/embeddings?symbol=new").json(), c.get("/api/v1/cis/embeddings?symbol=old").json()
    assert new["dims"] == 27 and new["dim_labels"] == list(embedder.ASSET_DIM_LABELS) and len(new["vector"]) == 27
    assert old["dims"] == 18 and old["dim_labels"] == list(embedder.ASSET_DIM_LABELS[:18])
    assert vector._dim_labels(28) is None and vector._dim_labels(0) == [], "超出定义的长度不给标签"


def test_property_json_safe_nulls_exactly_the_non_finite_floats_and_the_result_always_serialises():
    from src.api.routers.vector import _json_safe
    rng = random.Random(995)
    for _ in range(300):
        vec = [rng.choice([float("nan"), rng.uniform(-3, 3), 0.0, 1, None, float("inf"), float("-inf"), "x", True]) for _ in range(rng.randint(0, 20))]
        out = _json_safe({"X": vec, "meta": {"n": (1, float("nan"))}})
        json.dumps(out, allow_nan=False)                                   # 响应就是这样序列化的:不许抛
        assert len(out["X"]) == len(vec) and out["meta"]["n"] == [1, None]
        for a, b in zip(vec, out["X"]):
            if isinstance(a, float) and not math.isfinite(a):
                assert b is None
            else:
                assert a == b and type(a) is type(b)
