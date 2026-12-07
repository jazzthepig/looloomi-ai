"""clients / client_events 的读写(Supabase REST,服务端密钥)。表结构:migrations/2026-12-07_client_portal.sql。

读:按邮箱、按 Auth 用户 id、按行 id、全表。写:邀请走 upsert(按邮箱,不把 active 降回 invited)、配置改动走 PATCH、
留痕走 insert(只追加)。失败一律返回 None / False + 记日志 —— 门户读不到客户行就当没登录,不猜。
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Optional

from src.api.store import _get_supabase_client, supabase_insert_table, supabase_upsert_table

_log = logging.getLogger(__name__)
CLIENTS_TABLE = "clients"
EVENTS_TABLE = "client_events"
_COLS = ("id,email,auth_user_id,display_name,organisation,kind,status,language,base_ccy,product_lines,modules,"
         "wallet_address,wallet_chain,wallet_linked_at,notes,invited_at,last_login_at,created_at,updated_at")


def _base() -> tuple[str, dict[str, str]]:
    url = os.environ.get("SUPABASE_URL", "").rstrip("/")
    key = os.environ.get("SUPABASE_KEY", "")
    return url, {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}


async def _select(params: dict[str, str]) -> Optional[list[dict]]:
    url, h = _base()
    if not url:
        return None
    try:
        r = await _get_supabase_client().get(f"{url}/rest/v1/{CLIENTS_TABLE}", headers=h,
                                             params={"select": _COLS, **params})
        if r.status_code == 200:
            return r.json()
        _log.warning("[clients] select by %s → HTTP %s %s", sorted(params), r.status_code, r.text[:160])   # 只记列名,不记邮箱
    except Exception as e:  # noqa: BLE001
        _log.warning("[clients] select failed: %s", e)
    return None


async def _one(params: dict[str, str]) -> Optional[dict]:
    rows = await _select({**params, "limit": "1"})
    return rows[0] if rows else None


async def by_email(email: str) -> Optional[dict]:
    return await _one({"email": f"eq.{email}"})


async def by_auth_id(uid: str) -> Optional[dict]:
    return await _one({"auth_user_id": f"eq.{uid}"})


async def by_id(cid: str) -> Optional[dict]:
    return await _one({"id": f"eq.{cid}"})


async def by_wallet(address: str) -> Optional[dict]:
    return await _one({"wallet_address": f"eq.{address}"})


async def list_all() -> Optional[list[dict]]:
    return await _select({"order": "created_at.desc"})


async def patch(cid: str, fields: dict[str, Any]) -> Optional[dict]:
    """按 id 改几列,返回改后的整行。没有这一行 / 写失败 ⇒ None。"""
    url, h = _base()
    if not url or not fields:
        return None
    try:
        r = await _get_supabase_client().patch(f"{url}/rest/v1/{CLIENTS_TABLE}", params={"id": f"eq.{cid}", "select": _COLS},
                                               headers={**h, "Prefer": "return=representation"},
                                               content=json.dumps(fields, default=str))
        if r.status_code == 200 and r.json():
            return r.json()[0]
        _log.warning("[clients] patch %s → HTTP %s %s", cid, r.status_code, r.text[:160])
    except Exception as e:  # noqa: BLE001
        _log.warning("[clients] patch failed: %s", e)
    return None


async def invite(row: dict[str, Any]) -> Optional[dict]:
    """按邮箱 upsert 一位客户(只带进来的列会被改)。已是 active 的不降回 invited;suspended 的要显式改 status 才回来。"""
    existing = await by_email(row["email"])
    if existing and existing.get("status") in ("active", "suspended") and row.get("status") == "invited":
        row = {k: v for k, v in row.items() if k != "status"}
    res = await supabase_upsert_table("clients", [row], on_conflict="email")
    if not res.ok:
        _log.warning("[clients] invite upsert failed: %s", res.why)
        return None
    return await by_email(row["email"])


async def log_event(client_id: Optional[str], kind: str, detail: Optional[dict] = None) -> bool:
    if not client_id:
        return False
    res = await supabase_insert_table("client_events", [{"client_id": client_id, "kind": kind, "detail": detail or {}}])
    return bool(res.ok)


async def events(client_id: str, limit: int = 100) -> Optional[list[dict]]:
    url, h = _base()
    if not url:
        return None
    try:
        r = await _get_supabase_client().get(f"{url}/rest/v1/{EVENTS_TABLE}", headers=h,
                                             params={"select": "at,kind,detail", "client_id": f"eq.{client_id}",
                                                     "order": "at.desc", "limit": str(limit)})
        if r.status_code == 200:
            return r.json()
    except Exception as e:  # noqa: BLE001
        _log.warning("[clients] events failed: %s", e)
    return None


async def recent_events(since_iso: str) -> Optional[list[dict]]:
    url, h = _base()
    if not url:
        return None
    try:
        r = await _get_supabase_client().get(f"{url}/rest/v1/{EVENTS_TABLE}", headers=h,
                                             params={"select": "client_id,at,kind", "at": f"gte.{since_iso}",
                                                     "order": "at.desc", "limit": "2000"})
        if r.status_code == 200:
            return r.json()
    except Exception as e:  # noqa: BLE001
        _log.warning("[clients] recent events failed: %s", e)
    return None


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
