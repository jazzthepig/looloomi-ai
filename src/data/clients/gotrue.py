"""Supabase Auth(GoTrue)的 REST —— 客户门户的登录 IO。浏览器不直连 Supabase:每一次都由 API 代办。

用到的五个端点(都在 `{SUPABASE_URL}/auth/v1` 下):

    POST /admin/users                       建用户(email_confirm=true;只给 clients 表里的邮箱建)
    POST /otp?redirect_to=…                 发邮箱一次性验证码(create_user=false:没有用户就不发)
    POST /verify                            {type: email, email, token} → 会话
    POST /token?grant_type=refresh_token    换新会话
    GET  /user                              访问令牌 → 用户(进程内按令牌哈希缓存 60 秒)
    POST /logout?scope=local                作废这一个会话的刷新令牌

邮件里出现的是验证码还是链接,取决于 Supabase 控制台里 Magic Link 模板有没有 `{{ .Token }}` —— 这是 Jazz 那边的设置,
代码两种都接(链接走 `/api/v1/client/login/adopt`)。默认的发件服务只发给项目团队成员的邮箱;给外部客户发要先配自定义 SMTP。

返回 `(结果, why)`:结果为 None 时 why 是给日志看的一句短话 —— 从不原样回给客户(登录页的回答一律统一)。
"""
from __future__ import annotations

import hashlib
import os
import time
from typing import Any, Optional

from src.api.store import _get_supabase_client

#: 门户的地址:验证码邮件里那条备用链接点回这里(要在 Supabase Auth 的 Redirect URLs 白名单里,否则回落到 Site URL)
PORTAL_URL = os.environ.get("CLIENT_PORTAL_URL", "https://looloomi.ai/client")
_USER_TTL_S = 60.0
_USER_CACHE: dict[str, tuple[float, dict]] = {}


def _base() -> tuple[str, str]:
    return os.environ.get("SUPABASE_URL", "").rstrip("/"), os.environ.get("SUPABASE_KEY", "")


def _headers(bearer: Optional[str] = None) -> dict[str, str]:
    _, key = _base()
    return {"apikey": key, "Authorization": f"Bearer {bearer or key}", "Content-Type": "application/json"}


def _err(resp: Any) -> str:
    try:
        j = resp.json()
        code = j.get("error_code") or j.get("error") or j.get("code")
        msg = j.get("msg") or j.get("error_description") or j.get("message") or ""
        return f"HTTP {resp.status_code} {code}: {str(msg)[:120]}"
    except Exception:  # noqa: BLE001
        return f"HTTP {resp.status_code}: {(getattr(resp, 'text', '') or '')[:120]}"


def _configured() -> Optional[str]:
    url, key = _base()
    if not url or not key:
        return "SUPABASE_URL / SUPABASE_KEY not set in this process"
    return None


def session_of(j: Any) -> Optional[dict]:
    """GoTrue 的会话 JSON → 我们只留的四样(访问令牌、刷新令牌、有效秒数、用户 id + 邮箱)。形状不对 ⇒ None。"""
    if not isinstance(j, dict) or not j.get("access_token") or not j.get("refresh_token"):
        return None
    user = j.get("user") or {}
    return {"access_token": j["access_token"], "refresh_token": j["refresh_token"],
            "expires_in": int(j.get("expires_in") or 3600),
            "user": {"id": user.get("id"), "email": (user.get("email") or "").lower() or None}}


async def admin_create_user(email: str) -> tuple[Optional[str], str]:
    """建 Auth 用户(邮箱已确认)。返回 (用户 id, why)。已存在 ⇒ (None, "exists") —— 调用方照样发码,验证时再按邮箱绑定。"""
    bad = _configured()
    if bad:
        return None, bad
    url, _ = _base()
    try:
        r = await _get_supabase_client().post(f"{url}/auth/v1/admin/users", headers=_headers(),
                                              json={"email": email, "email_confirm": True,
                                                    "app_metadata": {"cometcloud_client": True}})
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {str(e)[:120]}"
    if r.status_code in (200, 201):
        return (r.json() or {}).get("id"), "created"
    if r.status_code == 422 and "exist" in (r.text or "").lower():
        return None, "exists"
    return None, _err(r)


async def send_otp(email: str) -> tuple[bool, str]:
    """发验证码。create_user=false:Auth 里没有这个用户就不发(只邀请的第二道闸)。"""
    bad = _configured()
    if bad:
        return False, bad
    url, _ = _base()
    try:
        r = await _get_supabase_client().post(f"{url}/auth/v1/otp", headers=_headers(),
                                              params={"redirect_to": PORTAL_URL},
                                              json={"email": email, "create_user": False})
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {str(e)[:120]}"
    if r.status_code in (200, 201, 204):
        return True, "sent"
    return False, _err(r)


async def verify_otp(email: str, code: str) -> tuple[Optional[dict], str]:
    bad = _configured()
    if bad:
        return None, bad
    url, _ = _base()
    try:
        r = await _get_supabase_client().post(f"{url}/auth/v1/verify", headers=_headers(),
                                              json={"type": "email", "email": email, "token": code})
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {str(e)[:120]}"
    if r.status_code == 200:
        s = session_of(r.json())
        return (s, "ok") if s else (None, "verify returned no session")
    return None, _err(r)


async def refresh(refresh_token: str) -> tuple[Optional[dict], str]:
    bad = _configured()
    if bad:
        return None, bad
    url, _ = _base()
    try:
        r = await _get_supabase_client().post(f"{url}/auth/v1/token", headers=_headers(),
                                              params={"grant_type": "refresh_token"},
                                              json={"refresh_token": refresh_token})
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {str(e)[:120]}"
    if r.status_code == 200:
        s = session_of(r.json())
        return (s, "ok") if s else (None, "refresh returned no session")
    return None, _err(r)


def _tkey(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def get_user(access_token: str) -> tuple[Optional[dict], str]:
    """访问令牌 → {id, email}。60 秒进程内缓存(按令牌的哈希存,令牌本身不留)。过期 / 作废 ⇒ (None, why)。"""
    if not access_token:
        return None, "no token"
    k = _tkey(access_token)
    now = time.monotonic()
    hit = _USER_CACHE.get(k)
    if hit and now - hit[0] < _USER_TTL_S:
        return hit[1], "cached"
    bad = _configured()
    if bad:
        return None, bad
    url, _ = _base()
    try:
        r = await _get_supabase_client().get(f"{url}/auth/v1/user", headers=_headers(bearer=access_token))
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {str(e)[:120]}"
    if r.status_code != 200:
        return None, _err(r)
    j = r.json() or {}
    user = {"id": j.get("id"), "email": (j.get("email") or "").lower() or None}
    if not user["id"]:
        return None, "user without id"
    if len(_USER_CACHE) > 512:
        _USER_CACHE.clear()
    _USER_CACHE[k] = (now, user)
    return user, "ok"


def forget(access_token: Optional[str]) -> None:
    if access_token:
        _USER_CACHE.pop(_tkey(access_token), None)


async def logout(access_token: str) -> bool:
    """作废这一个会话(scope=local)。失败不要紧:Cookie 照样清掉,访问令牌最多再活到它自己过期。"""
    forget(access_token)
    if _configured() or not access_token:
        return False
    url, _ = _base()
    try:
        r = await _get_supabase_client().post(f"{url}/auth/v1/logout", headers=_headers(bearer=access_token),
                                              params={"scope": "local"})
        return r.status_code in (200, 204)
    except Exception:  # noqa: BLE001
        return False
