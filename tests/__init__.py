# Tests package.
#
# ── BOOTING THE APP MUST NOT RUN THE APP (S-161, 2026-08-13) ─────────────────
#
# Several suites do `with TestClient(app):` to prove routes resolve and startup
# handlers don't throw. That fires 30 background loops, and the loops do their
# work on the FIRST iteration and sleep afterwards — Moralis holder maps,
# CoinGecko Pro, Binance klines, the paper-book marks. With no network egress
# they fail instantly and preflight takes 47s; on a laptop with internet they
# execute a full daily cycle and the gate appears to hang, printing
# `[HEARTBEAT]` last, which is simply the final line before the work starts.
#
# WHY IT LIVES HERE AND NOT IN EACH FILE. The first fix patched
# scripts/smoke_test.py only. preflight boots the app from THREE places —
# smoke_test.py, tests/conftest.py and tests/test_no_route_is_shadowed.py — so
# two of them kept running the loops and the hang persisted, which cost another
# round and one more wrong diagnosis. `tests/` is a package, so this module runs
# before any `python3 -m tests.X`: one place, and it covers the suite somebody
# adds next month.
#
# SUPPRESSED BY COROUTINE NAME, and that is load-bearing rather than a
# heuristic. Of the 31 tasks main.py's startup handlers create, 30 are named
# `*_loop` and exactly one is not: `_run()`, the MCP session manager — whose
# handler then does `await _ready.wait()` with `_ready` set INSIDE `_run`.
# Declining to schedule that one does not skip work, it deadlocks the boot
# forever. An earlier attempt suppressed all 31 indiscriminately and did exactly
# that, visible only on a machine where the `mcp` package is installed.
#
# Default OFF. preflight opts in via DISABLE_BACKGROUND_LOOPS=1, and
# src/api/main.py is untouched, so production behaviour is bit-identical.
import os as _os

if _os.environ.get("DISABLE_BACKGROUND_LOOPS", "").lower() in ("1", "true", "yes"):
    import asyncio as _asyncio

    _real_create_task = _asyncio.create_task
    SKIPPED_LOOPS: list[str] = []

    def _filtered_create_task(coro, *args, **kwargs):
        name = getattr(getattr(coro, "cr_code", None), "co_name", "")
        if "_loop" in name:
            SKIPPED_LOOPS.append(name)
            coro.close()          # else Python warns "coroutine never awaited"
            return None
        return _real_create_task(coro, *args, **kwargs)

    _asyncio.create_task = _filtered_create_task


# ── 门里谁在往外打(S-987,2026-12-09)── 只记,不拦 ─────────────────────────────
#
# preflight.sh 的头注写着「实测零外发请求」。12-09 量到的不是:大 pytest 行里两个测试每跑一次门就对生产库发 758 次
# 真的写请求(没有写钥匙,全是 401;355 秒),另有 9 个测试在配了凭证的机器上会往外打,其中一个因此直接红。
# 这类事在沙盒里看不见(没有凭证 ⇒ 请求发不出去 ⇒ 0.02 秒),所以由门自己记:任何测试对非本机地址的 DNS 查询或
# 连接,连同是哪个测试,落到 `_reports/preflight_network_attempts.jsonl`(preflight 每次开跑先清空)。
# 这一步不改任何行为 —— 原来能连上的照样连上。先在 Mac 的真实环境里量,再改成拦截。
def _net_note_target(target) -> str:
    """纯函数。`socket` 的地址 / 主机名 → 要记的主机;本机地址与空值 ⇒ ''(不记)。"""
    host = target[0] if isinstance(target, tuple) and target else target
    if isinstance(host, (bytes, bytearray)):
        host = host.decode("ascii", "replace")
    host = str(host or "").strip().lower()
    if not host or host in ("none", "localhost", "testserver", "0.0.0.0", "::", "::1") or host.startswith("127."):
        return ""
    return host


if _os.environ.get("DISABLE_BACKGROUND_LOOPS", "").lower() in ("1", "true", "yes"):
    import json as _json
    import socket as _socket
    import sys as _sys

    _NET_LOG = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))),
                             "_reports", "preflight_network_attempts.jsonl")
    _real_getaddrinfo = _socket.getaddrinfo
    _real_connect = _socket.socket.connect

    def _net_note(kind, target):
        try:
            host = _net_note_target(target)
            if not host:
                return
            who = _os.environ.get("PYTEST_CURRENT_TEST") or " ".join(_sys.argv[:2])
            _os.makedirs(_os.path.dirname(_NET_LOG), exist_ok=True)
            with open(_NET_LOG, "a", encoding="utf-8") as f:
                f.write(_json.dumps({"who": who, "kind": kind, "host": host}, ensure_ascii=False) + "\n")
        except Exception:                                    # noqa: BLE001 —— 记录器自己绝不能让测试变红
            pass

    def _noting_getaddrinfo(host, *args, **kwargs):
        _net_note("dns", host)
        return _real_getaddrinfo(host, *args, **kwargs)

    def _noting_connect(self, address):
        if self.family in (_socket.AF_INET, _socket.AF_INET6):
            _net_note("connect", address)
        return _real_connect(self, address)

    _socket.getaddrinfo = _noting_getaddrinfo
    _socket.socket.connect = _noting_connect
