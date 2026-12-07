"""客户门户(Jazz 12-07):只邀请的邮箱验证码登录 + 按客户配置的看板。规矩与配置口径见 `src/data/clients/portal.py`。

公开(浏览器,同源):
    POST /api/v1/client/login/start    {email}            → 一律 {"ok": true}(是不是我们的客户,从这里看不出来)
    POST /api/v1/client/login/verify   {email, code}      → 设会话 Cookie,回客户自己的资料
    POST /api/v1/client/login/adopt    {access_token, refresh_token}  邮件里点链接回来的那条路(验证码之外的备用)
    POST /api/v1/client/logout
    GET  /api/v1/client/me
    GET  /api/v1/client/dashboard[?lang=en|zh]
    GET  /api/v1/client/wallet/nonce?address=…   POST /api/v1/client/wallet/link   POST /api/v1/client/wallet/unlink
内部(X-Internal-Token):
    GET  /internal/clients                 POST /internal/clients/invite
    PATCH /internal/clients/{id}           GET  /internal/clients/{id}/events

## 会话

令牌放在 HttpOnly + Secure + SameSite=Strict 的 Cookie 里,路径限定 `/api/v1/client` —— 页面脚本碰不到令牌,别的站点的请求
带不上它。访问令牌过期就用刷新令牌在这一次请求里换新的(客户无感);刷新令牌 14 天。POST 另查 Origin。

## 只邀请,且不漏名单

要码:形状合法就回 `{"ok": true}`,真正的查表、建 Auth 用户、发码放在后台任务里 —— 有没有这个客户,回答和耗时都一样。
验码:先问 Auth,再查表;失败一律同一句 `code_invalid_or_expired`。限流按邮箱哈希 + IP(同源请求不过全局限流中间件,
所以这里自己限):要码每邮箱 5 次 / 小时、每 IP 30 次 / 小时;验码每邮箱 10 次 / 15 分钟。
"""
from __future__ import annotations

import hashlib
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Header, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from src.api.auth_internal import require_internal_token
from src.data.clients import gotrue, portal
from src.data.clients import store as cstore

_log = logging.getLogger(__name__)
router = APIRouter(tags=["client-portal"])

ACCESS_COOKIE = "cc_ca"
REFRESH_COOKIE = "cc_cr"
COOKIE_PATH = "/api/v1/client"
REFRESH_MAX_AGE = 14 * 86400
VIEW_EVERY_S = 1800
WALLET_NONCE_TTL = 300
_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_SOL_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
#: 验码失败、会话无效时的唯一说法(不区分「没有这个客户」与「码错了」)
CODE_BAD = "code_invalid_or_expired"


# ── 小工具 ─────────────────────────────────────────────────────────────────────────────────────────────

def _json(body: Any, status: int = 200) -> JSONResponse:
    from src.api.store import sanitize_floats
    return JSONResponse(status_code=status, content=sanitize_floats(jsonable_encoder(body)), headers=_NO_STORE)


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()[:24]


def _ip(request: Request) -> str:
    xff = request.headers.get("X-Forwarded-For", "")
    return (request.headers.get("CF-Connecting-IP") or (xff.split(",")[0].strip() if xff else "")
            or (request.client.host if request.client else "?"))


def _origin_ok(request: Request) -> bool:
    """POST 的 Origin 必须是我们自己的站(没有 Origin 的非浏览器请求带不上客户的 Cookie,放行)。"""
    o = (request.headers.get("origin") or "").rstrip("/")
    if not o:
        return True
    from src.api.middleware.rate_limit import _FRONTEND_ORIGINS
    return o in {x.strip().rstrip("/") for x in _FRONTEND_ORIGINS}


async def _over(key: str, limit: int, window_s: int) -> bool:
    from src.api.middleware.rate_limit import _redis_incr
    return (await _redis_incr(key, window_s)) > limit


def _set_session(resp: JSONResponse, s: dict) -> None:
    kw = {"path": COOKIE_PATH, "httponly": True, "secure": True, "samesite": "strict"}
    resp.set_cookie(ACCESS_COOKIE, s["access_token"], max_age=max(60, int(s.get("expires_in") or 3600) - 30), **kw)
    resp.set_cookie(REFRESH_COOKIE, s["refresh_token"], max_age=REFRESH_MAX_AGE, **kw)


def _clear_session(resp: JSONResponse) -> None:
    for k in (ACCESS_COOKIE, REFRESH_COOKIE):
        resp.delete_cookie(k, path=COOKIE_PATH, secure=True, httponly=True, samesite="strict")


def _unauth(why: str, status: int = 401) -> JSONResponse:
    resp = _json({"ok": False, "why": why}, status)
    _clear_session(resp)
    return resp


async def _resolve(request: Request) -> tuple[Optional[dict], Optional[dict], str]:
    """Cookie → (客户行, 本次换出来的新会话或 None, why)。客户行为 None ⇒ 未登录 / 不是客户 / 已停用。"""
    at = request.cookies.get(ACCESS_COOKIE)
    rt = request.cookies.get(REFRESH_COOKIE)
    user, new, why = None, None, "no_session"
    if at:
        user, why = await gotrue.get_user(at)
    if not user and rt:
        new, why = await gotrue.refresh(rt)
        if new:
            user = new["user"] if (new.get("user") or {}).get("id") else (await gotrue.get_user(new["access_token"]))[0]
    if not user:
        return None, None, "no_session"
    row = await cstore.by_auth_id(user["id"])
    if not row and user.get("email"):
        row = await cstore.by_email(user["email"])
        if row and not row.get("auth_user_id"):
            row = await cstore.patch(row["id"], {"auth_user_id": user["id"]}) or row
        elif row and row.get("auth_user_id") != user["id"]:
            row = None
    if not row:
        return None, new, "not_a_client"
    if row.get("status") not in portal.CAN_LOGIN:
        return None, new, "suspended"
    return row, new, "ok"


def _ok(body: Any, new: Optional[dict]) -> JSONResponse:
    resp = _json(body)
    if new:
        _set_session(resp, new)
    return resp


# ── 登录 ───────────────────────────────────────────────────────────────────────────────────────────────

class StartIn(BaseModel):
    email: str


class VerifyIn(BaseModel):
    email: str
    code: str


class AdoptIn(BaseModel):
    access_token: str
    refresh_token: str
    expires_in: Optional[int] = None


async def _start_bg(email: str) -> None:
    """后台:查表 → 必要时建 Auth 用户 → 发码 → 留痕。不是客户 / 已停用 ⇒ 什么都不做(也不留痕)。"""
    try:
        row = await cstore.by_email(email)
        if not row or row.get("status") not in portal.CAN_LOGIN:
            return
        if not row.get("auth_user_id"):
            uid, why = await gotrue.admin_create_user(email)
            if uid:
                await cstore.patch(row["id"], {"auth_user_id": uid})
            elif why != "exists":
                await cstore.log_event(row["id"], "code_send_failed", {"step": "create_user", "why": why[:160]})
                return
        ok, why = await gotrue.send_otp(email)
        await cstore.log_event(row["id"], "code_sent" if ok else "code_send_failed", {} if ok else {"why": why[:160]})
    except Exception as e:  # noqa: BLE001 —— 后台任务的异常没有人接,记下来
        _log.warning("[client-portal] start failed: %s", type(e).__name__)   # 不记原文:里面可能带着邮箱


@router.post("/api/v1/client/login/start")
async def client_login_start(body: StartIn, request: Request, bg: BackgroundTasks):
    if not _origin_ok(request):
        return _json({"ok": False, "why": "origin"}, 403)
    email = portal.normalize_email(body.email)
    if not email:
        return _json({"ok": False, "why": "email_invalid"}, 400)
    if await _over(f"cp:start:e:{_h(email)}", 5, 3600) or await _over(f"cp:start:ip:{_h(_ip(request))}", 30, 3600):
        return _json({"ok": False, "why": "too_many_requests"}, 429)
    bg.add_task(_start_bg, email)
    return _json({"ok": True})


async def _note_login(row: dict, uid: str, via: str) -> dict:
    fields: dict[str, Any] = {"last_login_at": cstore.now_iso()}
    if not row.get("auth_user_id"):
        fields["auth_user_id"] = uid
    if row.get("status") == "invited":
        fields["status"] = "active"
    out = await cstore.patch(row["id"], fields) or row
    await cstore.log_event(row["id"], "login_ok", {"via": via})
    return out


@router.post("/api/v1/client/login/verify")
async def client_login_verify(body: VerifyIn, request: Request, bg: BackgroundTasks):
    if not _origin_ok(request):
        return _json({"ok": False, "why": "origin"}, 403)
    email, code = portal.normalize_email(body.email), portal.normalize_code(body.code)
    if not email or not code:
        return _json({"ok": False, "why": CODE_BAD}, 401)
    if await _over(f"cp:verify:e:{_h(email)}", 10, 900):
        return _json({"ok": False, "why": "too_many_requests"}, 429)
    s, why = await gotrue.verify_otp(email, code)       # 先问 Auth、再查表:有没有这个客户,耗时一样
    row = await cstore.by_email(email)
    if not s:
        if row:
            bg.add_task(cstore.log_event, row["id"], "login_failed", {"why": why[:80]})
        return _json({"ok": False, "why": CODE_BAD}, 401)
    uid = (s.get("user") or {}).get("id")
    if not row or row.get("status") not in portal.CAN_LOGIN or (row.get("auth_user_id") and row["auth_user_id"] != uid):
        bg.add_task(gotrue.logout, s["access_token"])
        return _json({"ok": False, "why": CODE_BAD}, 401)
    row = await _note_login(row, uid, "code")
    resp = _json({"ok": True, "client": portal.public_profile(row)})
    _set_session(resp, s)
    return resp


@router.post("/api/v1/client/login/adopt")
async def client_login_adopt(body: AdoptIn, request: Request):
    """邮件里点链接回来:页面从地址栏的 #access_token=… 取出令牌交给这里,换成 HttpOnly Cookie(页面随即抹掉地址栏)。"""
    if not _origin_ok(request):
        return _json({"ok": False, "why": "origin"}, 403)
    user, _why = await gotrue.get_user(body.access_token)
    if not user:
        return _unauth(CODE_BAD)
    row = await cstore.by_auth_id(user["id"]) or (await cstore.by_email(user["email"]) if user.get("email") else None)
    if (not row or row.get("status") not in portal.CAN_LOGIN
            or (row.get("auth_user_id") and row["auth_user_id"] != user["id"])):
        await gotrue.logout(body.access_token)
        return _unauth(CODE_BAD)
    row = await _note_login(row, user["id"], "link")
    resp = _json({"ok": True, "client": portal.public_profile(row)})
    _set_session(resp, {"access_token": body.access_token, "refresh_token": body.refresh_token,
                        "expires_in": body.expires_in or 3600})
    return resp


@router.post("/api/v1/client/logout")
async def client_logout(request: Request):
    if not _origin_ok(request):
        return _json({"ok": False, "why": "origin"}, 403)
    at = request.cookies.get(ACCESS_COOKIE)
    if at:
        user, _ = await gotrue.get_user(at)
        row = await cstore.by_auth_id(user["id"]) if user else None
        if row:
            await cstore.log_event(row["id"], "logout", {})
        await gotrue.logout(at)
    resp = _json({"ok": True})
    _clear_session(resp)
    return resp


# ── 客户自己的页面 ────────────────────────────────────────────────────────────────────────────────────

@router.get("/api/v1/client/me")
async def client_me(request: Request):
    row, new, why = await _resolve(request)
    if not row:
        return _unauth(why if why != "not_a_client" else "no_session", 403 if why == "suspended" else 401)
    return _ok({"ok": True, "client": portal.public_profile(row)}, new)


async def _payload(fn) -> tuple[Optional[dict], Optional[str]]:
    """调一个公开端点的处理函数(同一进程、同一份缓存),把它的三种结局摊平成 (响应体, why)。"""
    try:
        out = await fn()
    except Exception as e:  # noqa: BLE001 —— HTTPException 也在这里(detail 是那一段读不到的原因)
        return None, str(getattr(e, "detail", None) or f"{type(e).__name__}")[:200]
    if isinstance(out, JSONResponse):
        try:
            import json as _j
            j = _j.loads(out.body)
        except Exception:  # noqa: BLE001
            j = {}
        return None, str(j.get("why") or j.get("detail") or f"HTTP {out.status_code}")[:200]
    if isinstance(out, dict):
        return out, None
    return None, "unexpected payload"


async def _note_view(row: dict) -> None:
    """看板被打开 ⇒ 留痕,每位客户每 30 分钟最多一条(给我们看谁在看,不是给客户看的)。"""
    try:
        from src.api.store import redis_get_key, redis_set_key
        k = f"cp:view:{row['id']}"
        if await redis_get_key(k):
            return
        await redis_set_key(k, {"at": cstore.now_iso()}, ttl=VIEW_EVERY_S)
        await cstore.log_event(row["id"], "view", {})
    except Exception as e:  # noqa: BLE001
        _log.debug("[client-portal] view note failed: %s", e)


@router.get("/api/v1/client/dashboard")
async def client_dashboard(request: Request, bg: BackgroundTasks, lang: Optional[str] = None):
    row, new, why = await _resolve(request)
    if not row:
        return _unauth(why if why != "not_a_client" else "no_session", 403 if why == "suspended" else 401)
    mods = set(row.get("modules") or [])
    today = proof = None
    whys: dict[str, str] = {}
    if mods & set(portal.TODAY_KEYS):
        from src.api.routers.agent import today_receipt
        today, w = await _payload(today_receipt)
        if w:
            whys["today"] = w
    if mods & {"evidence", "execution"}:
        from src.api.routers.ohlcv import proof_books
        proof, w = await _payload(proof_books)
        if w:
            whys["proof"] = w
    body = portal.build_dashboard(row, today, proof, lang=lang, why=whys)
    bg.add_task(_note_view, row)
    return _ok(body, new)


# ── 钱包(登录后绑;v1 只收 Solana —— 复用钱包登录那套 Ed25519 验签)────────────────────────────────────

def _wallet_message(address: str, nonce: str) -> str:
    """签的这句话里写明站点(looloomi.ai):别的站骗你签同一句话时,钱包弹窗里看得见不是这里。"""
    return f"CometCloud AI (looloomi.ai)\nLink this wallet to my client account.\nWallet: {address}\nNonce: {nonce}"


class WalletLinkIn(BaseModel):
    address: str
    nonce: str
    signature: str


@router.get("/api/v1/client/wallet/nonce")
async def client_wallet_nonce(request: Request, address: str):
    row, new, why = await _resolve(request)
    if not row:
        return _unauth("no_session")
    if not _SOL_RE.match(address or ""):
        return _json({"ok": False, "why": "address_invalid"}, 400)
    from src.api.store import redis_set_key
    nonce = secrets.token_hex(16)
    stored = await redis_set_key(f"cp:wnonce:{row['id']}", {"nonce": nonce, "address": address}, ttl=WALLET_NONCE_TTL)
    if not stored:
        return _json({"ok": False, "why": "nonce_storage_unavailable"}, 503)
    return _ok({"ok": True, "nonce": nonce, "message": _wallet_message(address, nonce), "expires_in": WALLET_NONCE_TTL}, new)


@router.post("/api/v1/client/wallet/link")
async def client_wallet_link(body: WalletLinkIn, request: Request):
    if not _origin_ok(request):
        return _json({"ok": False, "why": "origin"}, 403)
    row, new, why = await _resolve(request)
    if not row:
        return _unauth("no_session")
    from src.api.store import redis_get_key, redis_set_key
    k = f"cp:wnonce:{row['id']}"
    data = await redis_get_key(k) or {}
    await redis_set_key(k, {}, ttl=1)                     # 一个 nonce 只用一次,验签成不成功都作废
    if not data.get("nonce") or data.get("nonce") != body.nonce or data.get("address") != body.address:
        return _json({"ok": False, "why": "nonce_expired_or_mismatch"}, 400)
    from src.api.routers.auth import _verify_solana_signature
    if not _verify_solana_signature(body.address, _wallet_message(body.address, body.nonce), body.signature):
        return _json({"ok": False, "why": "signature_invalid"}, 401)
    other = await cstore.by_wallet(body.address)
    if other and other.get("id") != row["id"]:
        return _json({"ok": False, "why": "wallet_linked_to_another_account"}, 409)
    out = await cstore.patch(row["id"], {"wallet_address": body.address, "wallet_chain": "solana",
                                         "wallet_linked_at": cstore.now_iso()})
    if not out:
        return _json({"ok": False, "why": "write_failed"}, 503)
    await cstore.log_event(row["id"], "wallet_linked", {"address": body.address, "chain": "solana"})
    return _ok({"ok": True, "client": portal.public_profile(out)}, new)


@router.post("/api/v1/client/wallet/unlink")
async def client_wallet_unlink(request: Request):
    if not _origin_ok(request):
        return _json({"ok": False, "why": "origin"}, 403)
    row, new, why = await _resolve(request)
    if not row:
        return _unauth("no_session")
    if not row.get("wallet_address"):
        return _ok({"ok": True, "client": portal.public_profile(row)}, new)
    out = await cstore.patch(row["id"], {"wallet_address": None, "wallet_chain": None, "wallet_linked_at": None})
    if not out:
        return _json({"ok": False, "why": "write_failed"}, 503)
    await cstore.log_event(row["id"], "wallet_unlinked", {"address": row.get("wallet_address")})
    return _ok({"ok": True, "client": portal.public_profile(out)}, new)


# ── 内部:邀请、配置、名单 ───────────────────────────────────────────────────────────────────────────────

@router.get("/internal/clients")
async def internal_clients(x_internal_token: str = Header(None)):
    """全部客户 + 近 7 天打开看板 / 登录的次数(谁在看)。"""
    require_internal_token(x_internal_token)
    rows = await cstore.list_all()
    if rows is None:
        return _json({"status": "error", "why": "clients table unreadable"}, 503)
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    evs = await cstore.recent_events(since) or []
    stat: dict[str, dict[str, Any]] = {}
    for e in evs:
        s = stat.setdefault(e["client_id"], {"views_7d": 0, "logins_7d": 0, "last_view": None})
        if e["kind"] == "view":
            s["views_7d"] += 1
            s["last_view"] = s["last_view"] or e["at"]
        elif e["kind"] == "login_ok":
            s["logins_7d"] += 1
    out = [{**r, **stat.get(r["id"], {"views_7d": 0, "logins_7d": 0, "last_view": None})} for r in rows]
    return _json({"status": "ok", "n": len(out), "login_url": gotrue.PORTAL_URL, "clients": out})


@router.post("/internal/clients/invite")
async def internal_clients_invite(body: dict, x_internal_token: str = Header(None)):
    """邀请(或更新)一位客户:{email, display_name?, organisation?, kind?, language?, base_ccy?, product_lines?, modules?,
    notes?}。没给的配置用表的默认(prospect · en · USD · crypto+multi_asset · today+curve+evidence)。顺带建 Auth 用户。
    **不发邮件** —— 由我们亲自告诉客户去 /client 输入邮箱;他要码时才发。"""
    lane = require_internal_token(x_internal_token)
    email = portal.normalize_email((body or {}).get("email"))
    if not email:
        return _json({"status": "error", "why": "email missing or malformed"}, 400)
    clean, problems = portal.validate_config({k: v for k, v in (body or {}).items()
                                              if k in portal.CONFIG_FIELDS and v is not None})
    if problems:
        return _json({"status": "error", "problems": problems}, 400)
    saved = await cstore.invite({"email": email, "status": clean.pop("status", "invited"), **clean})
    if not saved:
        return _json({"status": "error", "why": "write failed (see logs)"}, 503)
    auth_note = "already bound"
    if not saved.get("auth_user_id"):
        uid, auth_note = await gotrue.admin_create_user(email)
        if uid:
            saved = await cstore.patch(saved["id"], {"auth_user_id": uid}) or saved
    await cstore.log_event(saved["id"], "invited", {"by": lane, "config": {k: v for k, v in clean.items() if k != "notes"}})
    return _json({"status": "ok", "client": saved, "auth_user": auth_note, "login_url": gotrue.PORTAL_URL})


@router.patch("/internal/clients/{client_id}")
async def internal_clients_patch(client_id: str, body: dict, x_internal_token: str = Header(None)):
    """改配置(只收 portal.CONFIG_FIELDS);每次改动留一条 config_changed(谁、改了哪几项、前后值;notes 只记改过)。"""
    lane = require_internal_token(x_internal_token)
    if not _UUID_RE.match(client_id or ""):
        return _json({"status": "error", "why": "client id is a uuid"}, 400)
    clean, problems = portal.validate_config(body or {})
    if problems or not clean:
        return _json({"status": "error", "problems": problems or ["nothing to change"]}, 400)
    before = await cstore.by_id(client_id)
    if not before:
        return _json({"status": "error", "why": "no such client"}, 404)
    after = await cstore.patch(client_id, clean)
    if not after:
        return _json({"status": "error", "why": "write failed (see logs)"}, 503)
    diff = {k: ([before.get(k), after.get(k)] if k != "notes" else "changed")
            for k in clean if before.get(k) != after.get(k)}
    if diff:
        await cstore.log_event(client_id, "config_changed", {"by": lane, "diff": diff})
    return _json({"status": "ok", "client": after, "changed": sorted(diff)})


@router.get("/internal/clients/{client_id}/events")
async def internal_clients_events(client_id: str, x_internal_token: str = Header(None)):
    require_internal_token(x_internal_token)
    if not _UUID_RE.match(client_id or ""):
        return _json({"status": "error", "why": "client id is a uuid"}, 400)
    evs = await cstore.events(client_id)
    if evs is None:
        return _json({"status": "error", "why": "events unreadable"}, 503)
    return _json({"status": "ok", "n": len(evs), "events": evs})
