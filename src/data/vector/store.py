"""
Vector Embedding Store — CometCloud AI
=======================================
Redis-backed persistence for 18-dim asset embeddings.
Upserted after every CIS universe compute; read by the similarity/cluster endpoints.

Keys:
  cis:embeddings          — JSON {symbol: [18 floats]}         TTL: 4h
  cis:regime_embedding    — JSON [12 floats] macro fingerprint  TTL: 4h
  cis:embedding_meta      — JSON {computed_at, asset_count, regime, version}
"""

import json
import logging
import time
from typing import Optional

# The version the EMBEDDER produces — never a literal here. See the note at the
# `schema_version` key below. Imported lazily-safe at module scope because the
# embedder has no import-time dependency on the store (one-way edge).
from src.data.vector.embedder import SCHEMA_VERSION as _EMBEDDER_SCHEMA_VERSION

_logger = logging.getLogger(__name__)

_EMBED_KEY  = "cis:embeddings"
_REGIME_KEY = "cis:regime_embedding"
_META_KEY   = "cis:embedding_meta"
_TTL        = 14_400  # 4 hours


# ── Redis helpers (shared pattern from data_layer.py) ────────────────────────

def _redis_get(key: str) -> Optional[str]:
    """Synchronous Upstash REST GET."""
    import os, urllib.request
    url   = os.environ.get("UPSTASH_REDIS_REST_URL", "")
    token = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")
    if not url or not token:
        return None
    try:
        req = urllib.request.Request(
            f"{url}/get/{key}",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(req, timeout=3) as r:
            data = json.loads(r.read())
            return data.get("result")
    except Exception as e:
        _logger.debug(f"[VectorStore] Redis GET {key} failed: {e}")
        return None


def pipeline_body(key: str, value: str, ttl: int) -> list[list[str]]:
    """纯函数。Upstash REST `/pipeline` 的请求体:命令的数组,这里只有一条 SET … EX。"""
    return [["SET", key, value, "EX", str(int(ttl))]]


def pipeline_ok(raw: bytes) -> bool:
    """纯函数。`/pipeline` 的回答是每条命令一个对象;任何一条带 error、或回答不是这个形状 ⇒ 没写成(200 不等于写成了)。"""
    try:
        res = json.loads(raw)
    except ValueError:
        return False
    return isinstance(res, list) and bool(res) and all(isinstance(x, dict) and "error" not in x and "result" in x for x in res)


def _redis_set(key: str, value: str, ttl: int = _TTL) -> bool:
    """Synchronous Upstash REST SET EX."""
    import os, urllib.request
    url   = os.environ.get("UPSTASH_REDIS_REST_URL", "")
    token = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "")
    if not url or not token:
        return False
    try:
        # 12-10(S-995):/pipeline 收的是「命令的数组」(二维)。这里原来发的是一条命令本身(一维)⇒ Upstash 回 400,
        # 每个 CIS 周期三次、每四分钟一轮,日志里一直有这行 WARNING,而这份缓存从来没有过数据(读的一侧每次都落到库里那份)。
        payload = json.dumps(pipeline_body(key, value, ttl)).encode()
        req = urllib.request.Request(
            f"{url}/pipeline",
            data=payload,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            return pipeline_ok(r.read())
    except Exception as e:
        _logger.warning(f"[VectorStore] Redis SET {key} failed: {e}")
        return False


# ── Public API ────────────────────────────────────────────────────────────────

def save_embeddings(
    embeddings: dict[str, list[float]],
    macro_regime: str = "Neutral",
    regime_vec: list[float] | None = None,
) -> bool:
    """
    Persist asset embeddings and optional regime fingerprint to Redis.
    Called after every CIS universe compute.

    Parameters
    ----------
    embeddings    : {symbol: [18 floats]}
    macro_regime  : current regime string (stored in meta)
    regime_vec    : 12-dim regime fingerprint (optional)

    Returns True if write succeeded.
    """
    # I1: v2 vectors carry NaN for unmeasured dims. `json.dumps` emits a bare `NaN` token
    # (invalid JSON — Upstash/JS JSON.parse rejects it), so serialize NaN → null and restore
    # null → NaN on load. Without this the whole embedding blob fails to parse downstream.
    ok1 = _redis_set(_EMBED_KEY, json.dumps(_nan_to_null(embeddings), allow_nan=False))

    if regime_vec is not None:
        _redis_set(_REGIME_KEY, json.dumps(_nan_to_null(regime_vec), allow_nan=False))

    dims = len(next(iter(embeddings.values()))) if embeddings else 0
    meta = {
        "computed_at": time.time(),
        "asset_count": len(embeddings),
        "regime": macro_regime,
        "version": "v4.3",
        # IMPORTED, not typed (2026-08-12, S-144). This was the literal `2` with a
        # comment claiming it was `embedder.SCHEMA_VERSION`. The embedder went to 3
        # on 2026-08-09 and every vector written since was stamped 2, so the store
        # asserted a version it was not producing and the drift was invisible in
        # exactly the field designed to reveal it. A version stamp that does not
        # track the thing it versions is worse than no stamp: it converts an
        # obvious "unknown version" into a confident wrong one.
        "schema_version": _EMBEDDER_SCHEMA_VERSION,
        "dims": dims,             # whatever was ACTUALLY written — never a constant
    }
    ok2 = _redis_set(_META_KEY, json.dumps(meta))

    if ok1:
        _logger.info(f"[VectorStore] Saved {len(embeddings)} embeddings (regime={macro_regime})")
    return ok1 and ok2


def _nan_to_null(obj):
    """Recursively replace float NaN with None (→ JSON null) for safe serialization (I1)."""
    if isinstance(obj, float):
        return None if obj != obj else obj          # NaN is the only value != itself
    if isinstance(obj, dict):
        return {k: _nan_to_null(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_nan_to_null(v) for v in obj]
    return obj


def _null_to_nan(vec: list) -> list[float]:
    """Restore JSON null → float NaN so cosine_similarity's NaN-skip logic sees unmeasured dims."""
    return [float("nan") if v is None else float(v) for v in vec]


def load_embeddings() -> dict[str, list[float]]:
    """
    Load asset embeddings from Redis. Returns {} on miss/error. JSON null (an unmeasured v2 dim)
    is restored to NaN so downstream similarity treats it as a skipped coordinate, not a 0.
    """
    raw = _redis_get(_EMBED_KEY)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return {sym: _null_to_nan(vec) for sym, vec in data.items()}
    except Exception as e:
        _logger.warning(f"[VectorStore] Failed to parse embeddings: {e}")
        return {}


def load_meta() -> dict:
    """Load embedding metadata (computed_at, regime, asset_count)."""
    raw = _redis_get(_META_KEY)
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except Exception:
        return {}


def embedding_age_seconds() -> float | None:
    """Return seconds since embeddings were last computed, or None if no metadata."""
    meta = load_meta()
    ts = meta.get("computed_at")
    if not ts:
        return None
    return time.time() - float(ts)
