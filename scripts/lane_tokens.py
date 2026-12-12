#!/usr/bin/env python3
"""给每个读研究数据的人发一把自己的 token —— Jazz 在 Mac 上跑,一条命令加一次粘贴(S-990)。

为什么要有这个脚本:`/lane/rest/v1/<表>`(`src/api/routers/lane_read.py`)只认 Railway 变量 `LANE_READ_TOKENS` 里的 token。
token 是密钥,只能 Jazz 生成、Jazz 放;而 12-10 查到两头都没接上 —— lane_bot 只认 `sb_publishable_` 开头的 key、
三条 lane 共用一个文件一把 key,变量就算配了也没有一个读者会用它。这里把「生成 → 放 → 验 → 切」串起来:

    python3 scripts/lane_tokens.py
        1. 给 lanes.json 里每条启用的 lane 和每周脚本各生成一把(已经有的沿用),写进 ~/.cometcloud/lane.env(权限 600);
        2. 把 Railway 要填的那一行值放进剪贴板 —— **屏幕上不显示**;
        3. 等:每 15 秒拿每一把去问线上的入口,同时拿一把错的去问;全部 200、错的 401 才算通;
        4. 通了才把入口地址写进 lane.env。lane_bot 看到「地址 + 自己的 token」两样都在,下一次叫醒就走有名字的入口,
           读的每一次都记在 data_access_log。地址没写之前,所有人照旧走 publishable key —— 中途停在哪一步都不会断读。

    中途关掉窗口没关系:再跑一次接着等,token 不会重新生成。

    python3 scripts/lane_tokens.py --status           谁有 token、切没切、线上通不通(只显示名字,不显示值)
    python3 scripts/lane_tokens.py --off              撤回:去掉地址 ⇒ 所有人回到 publishable key(token 留着)
    python3 scripts/lane_tokens.py --rotate lane-b    给某一个人换一把;新值要再贴一次 Railway,验通之前所有人先回老路

入口地址为什么是 railway.app 而不是 looloomi.ai:looloomi.ai 的页面由 Cloudflare Pages 提供,只有 functions/ 下的四个前缀
(/api /internal /mcp /mcp-sse)转发到后端;/lane 不在其中,经 looloomi.ai 问到的是首页的 HTML(200),不是数据。

之后还有两步不在这里(lane_read.py 的「切换」):看 data_access_log 一整天;再删掉全部 `to anon` 的只读策略。
删掉之后就没有老路了,那时 --rotate 的空档 = 从换 token 到 Railway 生效这几分钟。
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.lane_bot.lane_bot import (LANE_ENV_FILE, READ_TOKEN_PREFIX, WEEKLY_READER, parse_env,  # noqa: E402
                                       read_token_ok, read_token_var, read_url_ok)

RAILWAY_VAR = "LANE_READ_TOKENS"
URL_VAR = "LANE_READ_URL"
DEFAULT_URL = "https://web-production-0cdf76.up.railway.app/lane"
#: 拿来问线上的那张表:在只读名单上、每天都有行(tests/test_lane_tokens.py 钉住它在名单里)。
PROBE_OBJ = "cis_official_daily"
PROBE_QUERY = "select=d&limit=1"
POLL_S = 15
WAIT_MIN = 45
UA = "cometcloud-lane-tokens/1"


# ── 纯函数 ────────────────────────────────────────────────────────────────────────────────────────

def readers_of(cfg: dict) -> list[str]:
    """lanes.json → 要发 token 的名字:每条启用的 lane + 每周脚本。"""
    names = {n for n, lc in (cfg.get("lanes") or {}).items() if lc.get("enabled", True)}
    return sorted(names | {WEEKLY_READER})


def new_token() -> str:
    """`lr_` + 43 个 URL 安全字符(256 位)。前缀让它不会被当成 Supabase 的任何一把 key。"""
    return READ_TOKEN_PREFIX + secrets.token_urlsafe(32)


def railway_value(tokens: dict[str, str]) -> str:
    """{名字: token} → Railway 变量的值(`lane-a:<token>,lane-b:<token>`)。服务端 `lane_read.readers()` 读的就是这个形状。"""
    return ",".join(f"{name}:{tok}" for name, tok in sorted(tokens.items()))


def tokens_in(kv: dict[str, str], names: list[str]) -> dict[str, str]:
    """lane.env 里已经有、而且合格的 token。"""
    out = {n: kv.get(read_token_var(n), "") for n in names}
    return {n: t for n, t in out.items() if read_token_ok(t)}


def update_env_text(text: str, set_: dict[str, str], remove: frozenset[str] = frozenset()) -> str:
    """改 lane.env 的文本:`set_` 里的键换成新值(没有就追加在末尾),`remove` 里的键整行去掉;其余每一行原样不动。"""
    done: set[str] = set()
    out: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        key = s.removeprefix("export ").split("=", 1)[0].strip() if "=" in s and not s.startswith("#") else None
        if key in remove:
            continue
        if key in set_:
            if key not in done:
                out.append(f"{key}={set_[key]}")
                done.add(key)
            continue
        out.append(line)
    out += [f"{k}={v}" for k, v in set_.items() if k not in done]
    return "\n".join(out) + "\n" if out else ""


def verdict(results: dict[str, tuple[int, bool]], wrong_status: int) -> tuple[bool, str]:
    """每个读者的 (状态码, 回的是不是一个 JSON 数组) + 一把错 token 的状态码 → 通没通、一句为什么。

    通 = 每个读者 200 且是数据;并且错的那把被拒(401)。错的那把也 200 ⇒ 入口没在验 token,绝不能切过去。"""
    if not results:
        return False, "没有读者"
    if wrong_status == 200:
        return False, "一把随便编的 token 也读到了数据 —— 入口没在验 token,不切"
    bad = {n: s for n, (s, is_rows) in sorted(results.items()) if s != 200 or not is_rows}
    if bad:
        return False, " · ".join(f"{n} {s if s != 200 else '200 但不是数据'}" for n, s in bad.items())
    if wrong_status != 401:
        return False, f"读者都通了,但错的 token 得到的是 {wrong_status} 而不是 401 —— 不确定入口在验什么,不切"
    return True, f"{len(results)} 把都通了,错的那把 401"


# ── 读写与联网 ────────────────────────────────────────────────────────────────────────────────────

def read_env(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def write_env(path: Path, text: str) -> None:
    """600、先写临时文件再改名:写到一半断电也不会留下半个文件。"""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def probe(url: str, token: str, timeout: float = 10.0) -> tuple[int, bool]:
    """拿一把 token 问一次。→ (状态码, 回的是不是一个 JSON 数组);连不上记 0。"""
    req = urllib.request.Request(f"{url.rstrip('/')}/rest/v1/{PROBE_OBJ}?{PROBE_QUERY}",
                                 headers={"apikey": token, "Accept": "application/json", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body, status = r.read(200_000), r.status
    except urllib.error.HTTPError as e:
        return e.code, False
    except Exception:                                            # noqa: BLE001 —— 超时 / DNS / 断线一律算「还没通」
        return 0, False
    try:
        return status, isinstance(json.loads(body), list)
    except ValueError:
        return status, False


def check(url: str, tokens: dict[str, str]) -> tuple[bool, str]:
    """完整的一轮:每个读者一问,外加一把错的。"""
    return verdict({n: probe(url, t) for n, t in tokens.items()}, probe(url, new_token())[0])


def knock(url: str, tokens: dict[str, str]) -> tuple[bool, str]:
    """等的时候只拿第一把去问(每 15 秒 1 个请求):还没配好的时候这些请求都算在本机 IP 的匿名额度里(一天 2,000 次),不白花。
    第一把通了才跑完整的一轮。"""
    first = sorted(tokens)[0]
    status, is_rows = probe(url, tokens[first])
    if status != 200 or not is_rows:
        return False, f"{first} {status if status != 200 else '200 但不是数据'}(其余等它通了再问)"
    return check(url, tokens)


def clipboard_set(value: str) -> bool:
    try:
        return subprocess.run(["pbcopy"], input=value, text=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def clipboard_clear_if(value: str) -> None:
    """剪贴板里还是我们放的那一行 ⇒ 清掉;已经被别的内容换掉就不动。"""
    try:
        if subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=10).stdout == value:
            subprocess.run(["pbcopy"], input="", text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass


def load_names() -> list[str]:
    return readers_of(json.loads((ROOT / "scripts" / "lane_bot" / "lanes.json").read_text(encoding="utf-8")))


# ── 命令 ──────────────────────────────────────────────────────────────────────────────────────────

def cmd_status(path: Path, url: str) -> int:
    kv, names = parse_env(read_env(path)), load_names()
    have = tokens_in(kv, names)
    active = kv.get(URL_VAR, "")
    print(f"文件  {path}")
    print("token " + " · ".join(f"{n} {'有' if n in have else '没有'}" for n in names))
    print(f"入口  {'已切:' + active if read_url_ok(active) else '没切(所有人走 publishable key)'}")
    if have:
        ok, why = check(active if read_url_ok(active) else url, have)
        print(f"线上  {'✓' if ok else '✗'} {why}")
    return 0


def cmd_off(path: Path) -> int:
    write_env(path, update_env_text(read_env(path), {}, frozenset({URL_VAR})))
    print("已撤回:入口地址去掉了,所有人回到 publishable key(token 还在,再跑一次本脚本即可重新切上)。")
    return 0


def cmd_run(path: Path, url: str, wait_min: int, rotate: str) -> int:
    if not read_url_ok(url):
        print(f"✗ 入口地址不合格(要 https、以 /lane 结尾):{url}", file=sys.stderr)
        return 2
    text, names = read_env(path), load_names()
    kv = parse_env(text)
    have = tokens_in(kv, names)
    if rotate:
        if rotate != "all" and rotate not in names:
            print(f"✗ 没有这个读者:{rotate}(有:{' · '.join(names)})", file=sys.stderr)
            return 2
        for n in (names if rotate == "all" else [rotate]):
            have.pop(n, None)
    fresh = [n for n in names if n not in have]
    tokens = {n: have.get(n) or new_token() for n in names}
    if fresh or rotate:
        # 有新 token ⇒ Railway 那头的值过期了:先把地址拿掉(回老路),验通之后再写回去。
        write_env(path, update_env_text(text, {read_token_var(n): tokens[n] for n in names}, frozenset({URL_VAR})))
        print(f"token 已写进 {path}(600):新生成 {len(fresh)} 把({' · '.join(fresh) or '无'}),沿用 {len(names) - len(fresh)} 把。")
    ok, why = check(url, tokens)
    if not ok:
        value = railway_value(tokens)
        if clipboard_set(value):
            print("\nRailway 要填的值已经在剪贴板里(屏幕上不显示)。现在去:\n"
                  "  Railway → lavish-balance → web → Variables → New Variable\n"
                  f"  名字  {RAILWAY_VAR}\n  值    直接 ⌘V\n  然后  Add → 左上角 Deploy\n\n"
                  "这个窗口开着就行,通了它自己会说;关掉也没事,再跑一次接着等。")
        else:
            side = path.with_name("LANE_READ_TOKENS.value")
            write_env(side, value + "\n")
            print(f"\n这台机器没有 pbcopy;值写在 {side}(600),用完请删掉。变量名 {RAILWAY_VAR}。")
        deadline, last, beat = time.time() + wait_min * 60, "", time.time()
        while not ok and time.time() < deadline:
            if why != last or time.time() - beat > 300:
                print(f"  … {time.strftime('%H:%M:%S')}  {why}")
                last, beat = why, time.time()
            time.sleep(POLL_S)
            ok, why = knock(url, tokens)
        clipboard_clear_if(value)
        if not ok:
            print(f"\n✗ {wait_min} 分钟内没等到({why})。token 留着,随时再跑一次接着等。", file=sys.stderr)
            return 1
    write_env(path, update_env_text(read_env(path), {URL_VAR: url.rstrip("/")}))
    print(f"\n✓ {why}。入口地址已写进 {path},lane 下一次被叫醒就走这条路。\n"
          "一天后判活(Supabase SQL):\n"
          "  select reader, count(*), max(at) from data_access_log where at > now() - interval '1 day' group by 1;")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--off", action="store_true")
    ap.add_argument("--rotate", default="", metavar="读者名|all")
    ap.add_argument("--url", default=os.environ.get(URL_VAR, DEFAULT_URL))
    ap.add_argument("--wait", type=int, default=WAIT_MIN, metavar="分钟")
    ap.add_argument("--env-file", default=str(LANE_ENV_FILE))
    a = ap.parse_args()
    path = Path(a.env_file).expanduser()
    if a.status:
        return cmd_status(path, a.url)
    if a.off:
        return cmd_off(path)
    return cmd_run(path, a.url, a.wait, a.rotate)


if __name__ == "__main__":
    sys.exit(main())
