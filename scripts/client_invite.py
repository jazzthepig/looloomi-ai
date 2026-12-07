#!/usr/bin/env python3
"""客户门户的名单与配置(在 Mac 上跑;接口在 src/api/routers/client_portal.py,口径在 src/data/clients/portal.py)。

    python3 scripts/client_invite.py add  --email a@b.com --name "张先生" --org "某家办" --lang zh \
                                          --lines crypto,multi_asset --modules today,curve,evidence [--kind prospect]
    python3 scripts/client_invite.py list
    python3 scripts/client_invite.py set  a@b.com --modules today,curve,evidence,execution
    python3 scripts/client_invite.py set  a@b.com --status suspended          停用(下一次请求就进不来)
    python3 scripts/client_invite.py events a@b.com

`add` 只把人放进名单并建好 Auth 用户,**不发邮件**:由我们亲自告诉客户去 https://looloomi.ai/client 输入邮箱,
他要码时系统才发。产品线:crypto multi_asset world50 alt_leaders trend tickets research;
模块:today curve pods evidence execution account(account 只对 investor / internal 显示,有份额数据前写「尚未开立」)。
不给的配置用表的默认:prospect · en · USD · crypto,multi_asset · today,curve,evidence。
INTERNAL_TOKEN 先读环境变量,没有再读仓库根目录 .env 里那一行;不打印。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://web-production-0cdf76.up.railway.app"


def _token() -> str:
    t = os.environ.get("INTERNAL_TOKEN", "").strip()
    if t:
        return t
    env = Path(__file__).resolve().parent.parent / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("INTERNAL_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    sys.exit("没有 INTERNAL_TOKEN(环境变量或仓库 .env)")


def _call(method: str, path: str, api: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(api.rstrip("/") + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"X-Internal-Token": _token(), "Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=60).read())
    except urllib.error.HTTPError as e:
        if e.code in (404, 405):
            sys.exit(f"HTTP {e.code}:线上还没有 {path} —— 等 Railway 部署到含客户门户的提交再试。")
        sys.exit(f"HTTP {e.code}: {e.read().decode()[:600]}")


def _config(a: argparse.Namespace) -> dict:
    out = {"display_name": a.name, "organisation": a.org, "kind": a.kind, "language": a.lang, "base_ccy": a.ccy,
           "status": getattr(a, "status", None), "notes": a.notes,
           "product_lines": a.lines.split(",") if a.lines else None,
           "modules": a.modules.split(",") if a.modules else None}
    return {k: v for k, v in out.items() if v is not None}


def _find(who: str, api: str) -> dict:
    rows = _call("GET", "/internal/clients", api).get("clients") or []
    w = who.strip().lower()
    hit = [r for r in rows if r.get("id") == w or (r.get("email") or "").lower() == w]
    if not hit:
        sys.exit(f"名单里没有 {who}")
    return hit[0]


def _line(r: dict) -> str:
    return (f"{r.get('email'):<34} {r.get('kind', ''):<9} {r.get('status', ''):<9} {r.get('language', '')} "
            f"{','.join(r.get('product_lines') or []):<28} {','.join(r.get('modules') or []):<34} "
            f"登录 {str(r.get('last_login_at') or '—')[:16]} · 7 天打开 {r.get('views_7d', 0)} 次")


def main() -> None:
    ap = argparse.ArgumentParser(description="客户门户名单与配置")
    ap.add_argument("action", choices=["add", "list", "set", "events"])
    ap.add_argument("who", nargs="?", help="set / events:邮箱或客户 id")
    ap.add_argument("--email")
    ap.add_argument("--name")
    ap.add_argument("--org")
    ap.add_argument("--kind", choices=["prospect", "investor", "internal"])
    ap.add_argument("--lang", choices=["en", "zh"])
    ap.add_argument("--ccy", choices=["USD", "HKD", "USDC", "USDT"])
    ap.add_argument("--status", choices=["invited", "active", "suspended"])
    ap.add_argument("--lines", help="逗号分隔:crypto,multi_asset,world50,alt_leaders,trend,tickets,research")
    ap.add_argument("--modules", help="逗号分隔:today,curve,pods,evidence,execution,account")
    ap.add_argument("--notes", help="只给内部看")
    ap.add_argument("--api", default=os.environ.get("COMETCLOUD_API", API))
    a = ap.parse_args()

    if a.action == "list":
        j = _call("GET", "/internal/clients", a.api)
        print(f"{j.get('n', 0)} 位 · 登录页 {j.get('login_url')}")
        for r in j.get("clients") or []:
            print(_line(r))
    elif a.action == "add":
        if not a.email:
            sys.exit("add 要 --email")
        j = _call("POST", "/internal/clients/invite", a.api, {"email": a.email, **_config(a)})
        print(_line(j["client"]))
        print(f"Auth 用户:{j.get('auth_user')} · 请客户打开 {j.get('login_url')} 输入这个邮箱,收验证码登录")
    elif a.action == "set":
        if not a.who:
            sys.exit("set 要一个邮箱或客户 id")
        cfg = _config(a)
        if not cfg:
            sys.exit("没有要改的(--lines / --modules / --lang / --kind / --status / --name / --org / --ccy / --notes)")
        r = _find(a.who, a.api)
        j = _call("PATCH", f"/internal/clients/{r['id']}", a.api, cfg)
        print(_line(j["client"]))
        print("改了:" + (", ".join(j.get("changed") or []) or "没有变化"))
    else:
        if not a.who:
            sys.exit("events 要一个邮箱或客户 id")
        r = _find(a.who, a.api)
        for e in _call("GET", f"/internal/clients/{r['id']}/events", a.api).get("events") or []:
            print(f"{str(e.get('at'))[:19]}  {e.get('kind'):<16} {json.dumps(e.get('detail') or {}, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
