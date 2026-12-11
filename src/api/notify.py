"""
Telegram notifications — one helper, two jobs.

Internal ops (now): heartbeat / health alerts to the team channel.
GTM (later): user-facing alerts (grade changes, signal crossings, regime shifts)
to LPs and agents who opt in via the bot — same bot, per-user chat_id.

Config (Railway env — never hardcode the token):
  TELEGRAM_BOT_TOKEN      from BotFather
  TELEGRAM_ALERT_CHAT_ID  default destination for internal ops alerts

Safe by design: if the token is unset, every call is a no-op (returns False) —
no exceptions bubble into the request path.
"""
from __future__ import annotations

import os
import re
import logging
from typing import Optional

import httpx

_log = logging.getLogger("notify")

_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
_DEFAULT_CHAT = os.environ.get("TELEGRAM_ALERT_CHAT_ID", "")
_API = "https://api.telegram.org"

#: 最近一次 getUpdates 看到了什么(S-1004 补注 3)。找群失败时,失败原因里带上它 —— 不然「群找不到」分不出是没有更新、
#: 只有私聊、群名对不上,还是请求本身失败了。私聊只记个数,不记名字。
TELEGRAM_SCAN: dict = {}


def _scrub(text: object) -> str:
    """错误文本里不许出现 token。12-10 之前 httpx 的请求日志把整条 URL(里面就是 bot<token>)写进了 Railway 日志 135 次。"""
    s = str(text)
    if _TOKEN:
        s = s.replace(_TOKEN, "<token>")
    return re.sub(r"bot\d{6,}:[A-Za-z0-9_-]{20,}", "bot<token>", s)


def title_key(title: object) -> str:
    """群名的比较键:不分大小写、不看空格与标点(「Looloomi AI」=「looloomi ai」=「LooloomiAI」)。"""
    return re.sub(r"[\W_]+", "", str(title or "").casefold())


def scan_summary(scan: dict) -> str:
    """纯函数。最近一次 getUpdates 的一句话:失败原因 / HTTP 状态、待处理更新几条、看到哪些 chat。没扫过 ⇒ 空串。"""
    if not scan:
        return ""
    if scan.get("error"):
        return f"getUpdates 失败:{scan['error']}"
    if scan.get("http") != 200:
        return f"getUpdates HTTP {scan.get('http')}:{scan.get('body', '')}"
    chats = scan.get("chats") or []
    return f"getUpdates 待处理 {scan.get('updates', 0)} 条,看到:" + ("、".join(chats) if chats else "没有任何 chat")


def telegram_configured() -> bool:
    return bool(_TOKEN)


async def notify_telegram(
    text: str,
    chat_id: Optional[str] = None,
    parse_mode: Optional[str] = None,
    disable_preview: bool = True,
) -> bool:
    """
    Send a Telegram message. Returns True on success, False on no-op/failure.
    chat_id defaults to TELEGRAM_ALERT_CHAT_ID (the internal ops channel).

    parse_mode defaults to None (plain text) on purpose: ops alerts routinely
    contain underscores / asterisks (asset symbols, git shas, the bot handle),
    which break Telegram's Markdown parser and 400 the whole message. Pass
    "MarkdownV2"/"HTML" explicitly only when the text is properly escaped.
    """
    if not _TOKEN:
        _log.info("[NOTIFY] TELEGRAM_BOT_TOKEN unset — skipping")
        return False
    dest = chat_id or _DEFAULT_CHAT
    if not dest:
        _log.warning("[NOTIFY] no chat_id (set TELEGRAM_ALERT_CHAT_ID) — skipping")
        return False
    body = {"chat_id": dest, "text": text, "disable_web_page_preview": disable_preview}
    if parse_mode:
        body["parse_mode"] = parse_mode
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(f"{_API}/bot{_TOKEN}/sendMessage", json=body)
            if r.status_code == 200 and r.json().get("ok"):
                return True
            _log.warning("[NOTIFY] telegram HTTP %s: %s", r.status_code, r.text[:160])
    except Exception as e:
        _log.warning("[NOTIFY] telegram error: %s", _scrub(e))
    return False


async def telegram_find_chat(title: str) -> Optional[dict]:
    """按群 / 频道名找 chat_id(11-02:Jazz 建了「Looloomi AI」群、加了机器人,但 chat_id 只有 Bot API 看得到)。
    读 getUpdates(没人消费它,待处理更新保留 24 小时):任何一条带 chat.title == title 的更新 ⇒ {id, title, type}。
    找不到 / 没 token ⇒ None。不设 webhook、不消费更新(不带 offset)。"""
    if not _TOKEN or not title:
        return None
    want = title_key(title)
    TELEGRAM_SCAN.clear()
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(f"{_API}/bot{_TOKEN}/getUpdates", params={"limit": 100, "allowed_updates": '["message","my_chat_member","channel_post"]'})
            TELEGRAM_SCAN["http"] = r.status_code
            if r.status_code != 200:
                TELEGRAM_SCAN["body"] = _scrub(r.text[:160])
                _log.warning("[NOTIFY] getUpdates HTTP %s: %s", r.status_code, TELEGRAM_SCAN["body"])
                return None
            result = r.json().get("result") or []
            TELEGRAM_SCAN["updates"] = len(result)
            seen: dict[str, int] = {}
            hit: Optional[dict] = None
            for u in reversed(result):                                   # 新的在前:同名的群以最近出现的那个为准
                for k in ("message", "channel_post", "my_chat_member"):
                    chat = ((u.get(k) or {}).get("chat") or {})
                    if not chat:
                        continue
                    label = "私聊" if chat.get("type") == "private" else f"{chat.get('type')}「{chat.get('title')}」"
                    seen[label] = seen.get(label, 0) + 1
                    if hit is None and want and title_key(chat.get("title")) == want:
                        hit = {"id": str(chat.get("id")), "title": chat.get("title"), "type": chat.get("type")}
            TELEGRAM_SCAN["chats"] = [f"{k} ×{n}" if n > 1 else k for k, n in list(seen.items())[:8]]
            return hit
    except Exception as e:  # noqa: BLE001
        TELEGRAM_SCAN["error"] = _scrub(f"{type(e).__name__}: {e}")[:160]
        _log.warning("[NOTIFY] getUpdates error: %s", TELEGRAM_SCAN["error"])
    return None


def notify_telegram_sync(text: str, chat_id: Optional[str] = None,
                         parse_mode: Optional[str] = None) -> bool:
    """Blocking variant for scripts / non-async callers (deploy gate, cron)."""
    if not _TOKEN:
        return False
    dest = chat_id or _DEFAULT_CHAT
    if not dest:
        return False
    body = {"chat_id": dest, "text": text, "disable_web_page_preview": True}
    if parse_mode:
        body["parse_mode"] = parse_mode
    try:
        with httpx.Client(timeout=10) as client:
            r = client.post(f"{_API}/bot{_TOKEN}/sendMessage", json=body)
            return r.status_code == 200 and r.json().get("ok", False)
    except Exception:
        return False
