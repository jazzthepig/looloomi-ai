#!/usr/bin/env python3
"""⓪ 台 —— Jazz 在自己 Mac 上签 ⓪ 判断的本机页面(Jazz 12-11:「在 Claude 里,或者在 Mac 上运行的 app / 前端也可以」)。

    python3 scripts/zero_desk.py            # 打开 http://127.0.0.1:8737,浏览器里看、改、签
    python3 scripts/zero_desk.py --port 0   # 随便找一个空端口

## 为什么是本机页面,不是线上页面
签名密钥只在这台 Mac(`~/.cometcloud/regime_call.key`)和东京主机上;Railway 和库里只存签名,主机自己验(S-666:主机不信上游)。
线上页面签不了名 —— 除非把密钥交给 Railway,那就拆了这道防线。所以签名这一步留在本机:这个页面就是
`scripts/regime_call.py` 的一个界面,签法、接口、记分完全相同(同一个 `sign_body`、同一个 `POST /internal/regime-call`)。

## 分工:Claude 准备,Jazz 签
任何人(Claude、lane、Seth)都可以写一份**草稿** `.zero_desk/draft.json` —— 状态、档位、战场、到期、理由、谁准备的。
草稿不签名、不提交、不动钱;页面打开时把它填进表单,Jazz 看、改,**手打一遍状态词**确认,才签。签完草稿归档,不会被签第二次。
**agent 不签:**这个页面没有给 agent 的接口(没有 MCP 工具,只有给浏览器的表单)。

## 防线
只听 127.0.0.1;Host 头不是本机就拒(防 DNS rebinding);每次启动一个随机口令,写进页面,提交时必须带回(别的网站伪造不了);
没有本机密钥就拒绝签(不签名的判断主机不认,签了等于没签,不如不让它发生);每次签名追加一行审计(不含签名与密钥)。
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import secrets
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional

ROOT = Path(__file__).resolve().parent.parent
DESK_DIR = ROOT / ".zero_desk"
DRAFT = DESK_DIR / "draft.json"
AUDIT = DESK_DIR / "audit.jsonl"
STATES = ("on", "off", "flat", "short")
SYMBOL = re.compile(r"^[A-Z0-9]{1,15}$")


# ── 纯函数 ────────────────────────────────────────────────────────────────────

def validate_call(form: dict) -> tuple[Optional[dict], list[str]]:
    """表单 → (要签的判断, 问题清单)。问题非空 ⇒ 不签。确认词必须等于状态 —— 手打一遍,不是点一下。"""
    why: list[str] = []
    state = str(form.get("state") or "").strip().lower()
    if state not in STATES:
        why.append(f"状态要是 {'/'.join(STATES)} 之一")
    if str(form.get("confirm") or "").strip().lower() != state or not state:
        why.append("确认词要和状态一模一样(手打一遍)")
    try:
        conviction = int(form.get("conviction") or 1)
    except (TypeError, ValueError):
        conviction = 0
    if conviction not in (1, 2, 3):
        why.append("档位要是 1 / 2 / 3")
    try:
        days = int(form.get("days") or 14)
    except (TypeError, ValueError):
        days = 0
    if not 1 <= days <= 30:
        why.append("到期天数要在 1 – 30")

    def syms(key: str) -> list[str]:
        raw = form.get(key) or []
        items = raw if isinstance(raw, list) else str(raw).split(",")
        out = [str(x).strip().upper() for x in items if str(x).strip()]
        bad = [x for x in out if not SYMBOL.match(x)]
        if bad:
            why.append(f"{key} 里有不像币名的:{bad[:3]}")
        if len(out) > 10:
            why.append(f"{key} 最多 10 个")
        return out

    battlefield, close = syms("battlefield"), syms("close")
    note = str(form.get("note") or "").strip()
    if not note:
        why.append("写一句为什么(会进记分卡)")
    if len(note) > 500:
        why.append("理由 500 字以内")
    if why:
        return None, why
    return {"state": state, "conviction": conviction, "days": days, "battlefield": battlefield,
            "close": close, "note": note}, []


def host_ok(host: Optional[str], port: int) -> bool:
    return (host or "") in (f"127.0.0.1:{port}", f"localhost:{port}")


def load_draft(path: Path = DRAFT) -> Optional[dict]:
    """草稿读不懂 ⇒ None(页面照开,表单空着),不抛。"""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def archive_draft(path: Path = DRAFT, now: Optional[dt.datetime] = None) -> Optional[Path]:
    if not path.exists():
        return None
    ts = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    dest = path.with_name(f"draft.signed-{ts}.json")
    path.rename(dest)
    return dest


def strip_sig(obj: Any) -> Any:
    """签名本身不上屏(S-857)。"""
    if isinstance(obj, dict):
        return {k: strip_sig(v) for k, v in obj.items() if k not in ("signed", "sig")}
    if isinstance(obj, list):
        return [strip_sig(v) for v in obj]
    return obj


# ── 页面 ──────────────────────────────────────────────────────────────────────

PAGE = """<!doctype html><meta charset="utf-8"><title>⓪ 台</title>
<style>body{font:14px/1.5 -apple-system,system-ui,sans-serif;max-width:880px;margin:24px auto;padding:0 16px;color:#111}
h1{font-size:20px}h2{font-size:15px;margin-top:22px}pre{background:#f5f5f5;padding:10px;overflow:auto;font-size:12px}
label{display:block;margin:8px 0 2px}input,select,textarea{font:inherit;width:100%;padding:6px;box-sizing:border-box}
button{margin-top:12px;padding:8px 16px;font:inherit}.muted{color:#666}.err{color:#b00}.ok{color:#070}</style>
<h1>⓪ 台 <span class="muted">· 本机签名(密钥只在这台 Mac)</span></h1>
<p class="muted">草稿谁都能写(<code>.zero_desk/draft.json</code>),签名只能在这里由你手打确认。签完草稿归档。</p>
<h2>现在生效的判断</h2><pre id="status">读取中…</pre>
<h2>系统的 ⓪ 读数(今天页)</h2><pre id="today">读取中…</pre>
<h2>草稿</h2><div id="draftmeta" class="muted">__DRAFTMETA__</div>
<form id="f">
<label>状态</label><select name="state">__STATE_OPTIONS__</select>
<label>档位</label><select name="conviction"><option>1</option><option>2</option><option>3</option></select>
<label>战场(逗号分隔)</label><input name="battlefield" value="__BATTLEFIELD__">
<label>下一轮出场(逗号分隔)</label><input name="close" value="__CLOSE__">
<label>到期天数</label><input name="days" value="__DAYS__">
<label>为什么</label><textarea name="note" rows="3">__NOTE__</textarea>
<label>确认:把状态词再打一遍</label><input name="confirm" autocomplete="off">
<button type="submit">签名并提交</button></form>
<p id="out"></p>
<script>
const T = "__TOKEN__";
const conv = "__CONVICTION__"; document.querySelector('[name=conviction]').value = conv || "1";
async function j(p){const r=await fetch(p,{headers:{'X-Desk-Token':T}});return r.json();}
j('/api/status').then(d=>{document.getElementById('status').textContent=JSON.stringify(d,null,1)});
j('/api/today').then(d=>{document.getElementById('today').textContent=JSON.stringify(d,null,1)});
document.getElementById('f').onsubmit=async e=>{e.preventDefault();
 const f=Object.fromEntries(new FormData(e.target).entries());
 const r=await fetch('/api/sign',{method:'POST',headers:{'Content-Type':'application/json','X-Desk-Token':T},body:JSON.stringify(f)});
 const d=await r.json();const o=document.getElementById('out');
 o.className=r.ok?'ok':'err';o.textContent=r.ok?('已签名并提交:'+JSON.stringify(d.call)):('没有提交:'+(d.problems||[d.error]).join(';'));};
</script>"""


def render(token: str, draft: Optional[dict]) -> str:
    d = draft or {}
    esc = lambda x: html.escape(str(x if x is not None else ""), quote=True)          # noqa: E731
    lst = lambda v: ",".join(v) if isinstance(v, list) else str(v or "")             # noqa: E731
    state = str(d.get("state") or "").lower()
    opts = "".join(f'<option value="{s}"{" selected" if s == state else ""}>{s}</option>' for s in STATES)
    meta = ("没有草稿 —— 表单是空的。" if not draft else
            f"由 {esc(d.get('prepared_by') or '?')} 在 {esc(d.get('prepared_at') or '?')} 准备:{esc(d.get('why') or '')}")
    page = PAGE
    for k, v in (("__TOKEN__", esc(token)), ("__DRAFTMETA__", meta), ("__STATE_OPTIONS__", opts),
                 ("__BATTLEFIELD__", esc(lst(d.get("battlefield")))), ("__CLOSE__", esc(lst(d.get("close")))),
                 ("__DAYS__", esc(d.get("days") or 14)), ("__NOTE__", esc(d.get("note") or "")),
                 ("__CONVICTION__", esc(d.get("conviction") or 1))):
        page = page.replace(k, v)
    return page


# ── 服务 ──────────────────────────────────────────────────────────────────────

def make_server(port: int, *, signer: Callable[[dict], dict], poster: Callable[[dict], dict],
                status_fn: Callable[[], Any], today_fn: Callable[[], Any], has_key: Callable[[], bool],
                draft_path: Path = DRAFT, audit_path: Path = AUDIT, token: Optional[str] = None) -> ThreadingHTTPServer:
    tok = token or secrets.token_urlsafe(24)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):                                      # 不往终端刷每个请求
            return

        def _send(self, code: int, body: Any, ctype: str = "application/json; charset=utf-8") -> None:
            data = body.encode("utf-8") if isinstance(body, str) else json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _guard(self, need_token: bool) -> bool:
            if not host_ok(self.headers.get("Host"), self.server.server_address[1]):
                self._send(403, {"error": "只接受本机地址"})
                return False
            if need_token and not secrets.compare_digest(self.headers.get("X-Desk-Token") or "", tok):
                self._send(403, {"error": "口令不对 —— 从本机打开的页面提交"})
                return False
            return True

        def do_GET(self):                                               # noqa: N802
            if self.path == "/":
                if self._guard(False):
                    self._send(200, render(tok, load_draft(draft_path)), "text/html; charset=utf-8")
                return
            if not self._guard(True):
                return
            try:
                if self.path == "/api/status":
                    self._send(200, strip_sig(status_fn()))
                elif self.path == "/api/today":
                    self._send(200, today_fn())
                else:
                    self._send(404, {"error": "没有这个地址"})
            except Exception as e:                                      # noqa: BLE001 —— 读不到要说读不到
                self._send(502, {"error": f"读不到:{type(e).__name__}: {str(e)[:200]}"})

        def do_POST(self):                                              # noqa: N802
            if self.path != "/api/sign" or not self._guard(True):
                if self.path != "/api/sign":
                    self._send(404, {"error": "没有这个地址"})
                return
            try:
                form = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0) or 0) or b"{}")
            except ValueError:
                self._send(400, {"problems": ["请求不是 JSON"]})
                return
            call, problems = validate_call(form if isinstance(form, dict) else {})
            if problems:
                self._send(400, {"problems": problems})
                return
            if not has_key():
                self._send(409, {"problems": ["这台 Mac 没有签名密钥 —— 先跑 python3 scripts/regime_call.py keygen;不签名的判断主机不认"]})
                return
            try:
                r = poster(signer(call))
            except SystemExit as e:                                     # regime_call._call 出错时 sys.exit
                self._send(502, {"problems": [f"提交失败:{e}"]})
                return
            except Exception as e:                                      # noqa: BLE001
                self._send(502, {"problems": [f"提交失败:{type(e).__name__}: {str(e)[:200]}"]})
                return
            archived = archive_draft(draft_path)
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            with audit_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "call": call,
                                     "draft": archived.name if archived else None}, ensure_ascii=False) + "\n")
            self._send(200, {"ok": True, "call": strip_sig((r or {}).get("call") or call)})

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    srv.desk_token = tok                                                # type: ignore[attr-defined]
    return srv


def main(argv: Optional[list[str]] = None) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import regime_call as rc                                            # 同一个签法、同一个接口
    import urllib.request
    ap = argparse.ArgumentParser(description="⓪ 台:本机签名页面")
    ap.add_argument("--port", type=int, default=8737)
    ap.add_argument("--api", default=rc.os.environ.get("COMETCLOUD_API", rc.API))
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)

    def today() -> Any:
        with urllib.request.urlopen("https://looloomi.ai/api/v1/today", timeout=30) as r:
            return (json.loads(r.read()) or {}).get("zero")

    srv = make_server(a.port, signer=rc.sign_body, poster=lambda b: rc._call("POST", "/internal/regime-call", a.api, b),
                      status_fn=lambda: rc._call("GET", "/internal/regime-call", a.api), today_fn=today,
                      has_key=lambda: rc._key() is not None)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"⓪ 台:{url}  (Ctrl-C 关)")
    if not a.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
