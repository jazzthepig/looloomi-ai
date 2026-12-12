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


# ── 门里不往外连(S-987,2026-12-09)────────────────────────────────────────────
#
# preflight.sh 的头注写着「实测零外发请求」。12-09 量到的不是:Mac 上一轮门里 21 个测试往外连 —— 两个情景用例每轮对
# 生产库发 758 次真的写请求(全是 401,355 秒);十来个测试读到的是线上真实的表(真钱账户那几张也在内),结论因此取决于
# 那一刻库里有什么;一个测试把请求发给了假主机名 `test`,而那台机器的 DNS 把它解析到了一个真的公网地址。
# 这些在沙盒里都看不见(没有凭证 ⇒ 请求发不出去)。先上了只记不拦的记录器量了一轮(16:39),这里改成闸:
# 门模式下,测试对非本机地址的 DNS 查询与连接一律当场拒绝(和「没有网络」同一个错),名单上的除外;每一次尝试照旧记到
# `_reports/preflight_network_attempts.jsonl`,门的最后一步对名单(`preflight_profile.py --network-check`)。

#: 允许往外连的测试:键 = pytest 的 nodeid,或模块式测试的 `tests/<文件>`;值 = 连哪、为什么。**新增一项必须写理由。**
ONLINE_BY_DESIGN = {
    "tests/test_cis_cg_less_fallback.py::test_real_data_switch_off_is_byte_identical":
        "只读生产库:用真实的 2026-11-19 输入对拍「开关关 ⇒ 输出逐字节不变」;没有凭证时自己 skip",
    "tests/test_cis_cg_less_fallback.py::test_real_data_switch_on_actually_takes_over":
        "只读生产库:同一份真实输入,验证兜底真的接管",
    "tests/test_internal_routes_reject_anonymous.py":
        "匿名请求打公开登记的 /internal/ 路由,处理函数真的跑(一条去读线上站点)。拦掉网络之后 ⓠ 时钟那条回的是"
        "「网络错误的 503」,这份守卫会把它判成路由坏了,所以留在名单上。12-12 起匿名读库已关(S-1008):处理函数读库拿到的是 401,"
        "用一把无效 key 对真库实测过,守卫照样通过 —— 它要的是「路由在」,不是「读得到数据」",
}

#: 12-09 16:39 在 Mac 上量到会往外连、但并不打算连的测试。现在都被拦下 —— 它们在没有网络时本来就通过(逐个验过)。
#: **只减不增**:新名字不许加进来;给它接假的边界,或者写进 ONLINE_BY_DESIGN 并说明理由。量到某一条不再往外连了就删掉它。
#: 17:18 那一批(闸上线后第一轮)量到:6 个读线上表的 pytest 用例已经不再往外连(conftest 的默认把那一层关了),从名单删去 —— 17 → 11。
KNOWN_REACHERS = (
    "tests/test_sizing_cannot_invert.py",
    "tests/test_value_added_dollars.py",
    "tests/test_production_can_write.py",
    "tests/test_strategy_vector_smoke.py",
    "tests/test_fusion_paper_mark_date_upsert.py",
    "tests/test_market_state_writer.py",
    "tests/test_forward_record_uses_shared_retry.py",
    "tests/test_store_result.py::test_supabase_insert_table_empty_rows_returns_store_result_fail",
    "tests/test_store_result.py::test_supabase_insert_table_empty_table_name_returns_store_result_fail",
    "tests/test_store_result.py::test_supabase_upsert_table_empty_on_conflict_returns_store_result_fail",
    "tests/test_backfill_deep_panel_route.py::test_real_run_uses_the_same_collector",
)


def _net_note_target(target) -> str:
    """纯函数。`socket` 的地址 / 主机名 → 要记的主机;本机地址与空值 ⇒ ''(不记、不拦)。"""
    host = target[0] if isinstance(target, tuple) and target else target
    if isinstance(host, (bytes, bytearray)):
        host = host.decode("ascii", "replace")
    host = str(host or "").strip().lower()
    if not host or host in ("none", "localhost", "testserver", "0.0.0.0", "::", "::1") or host.startswith("127."):
        return ""
    return host


def net_who(current_test, argv) -> str:
    """纯函数。这一次往外连算在谁头上:pytest 里 = nodeid(去掉 setup / call / teardown);模块式 = `tests/<文件>`;
    两者都认不出(收集阶段、别的入口)⇒ 原样返回,它不会在任何名单上。"""
    if current_test:
        return str(current_test).split(" (")[0]
    a0 = str(argv[0]).replace("\\", "/") if argv else ""
    i = a0.rfind("/tests/")
    if i >= 0:
        return "tests/" + a0[i + len("/tests/"):]
    return a0 or "(unknown)"


def doc_read_rel(path: str, root: str, cwd: str):
    """纯函数。被打开的路径 → 相对仓库根的写法(正斜杠);不在仓库里 ⇒ None。相对路径按当前目录算。"""
    p = path if _os.path.isabs(path) else _os.path.join(cwd, path)
    p = _os.path.normpath(p)
    root = _os.path.normpath(root) + _os.sep
    if not p.startswith(root):
        return None
    return p[len(root):].replace(_os.sep, "/")


def net_allowed(who: str) -> bool:
    """纯函数。只认 ONLINE_BY_DESIGN:整条 nodeid,或者模块式测试的文件名。"""
    return who in ONLINE_BY_DESIGN


if _os.environ.get("DISABLE_BACKGROUND_LOOPS", "").lower() in ("1", "true", "yes"):
    import errno as _errno
    import json as _json
    import socket as _socket
    import sys as _sys

    _NET_LOG = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))),
                             "_reports", "preflight_network_attempts.jsonl")
    _real_getaddrinfo = _socket.getaddrinfo
    _real_connect = _socket.socket.connect

    def _net_gate(kind, target):
        """本机 ⇒ (True, '');否则记一笔并返回 (名单上?, 主机)。记录失败不影响判定。"""
        host = _net_note_target(target)
        if not host:
            return True, ""
        who = net_who(_os.environ.get("PYTEST_CURRENT_TEST"), _sys.argv)
        ok = net_allowed(who)
        try:
            _os.makedirs(_os.path.dirname(_NET_LOG), exist_ok=True)
            with open(_NET_LOG, "a", encoding="utf-8") as f:
                f.write(_json.dumps({"who": who, "kind": kind, "host": host, "blocked": not ok}, ensure_ascii=False) + "\n")
        except Exception:                                    # noqa: BLE001
            pass
        return ok, host

    _WHY = "门里不往外连(S-987):{} —— 给这个测试接假的边界,或写进 tests.ONLINE_BY_DESIGN 并说明理由"

    def _gated_getaddrinfo(host, *args, **kwargs):
        ok, h = _net_gate("dns", host)
        if not ok:
            raise _socket.gaierror(_socket.EAI_NONAME, _WHY.format(h))
        return _real_getaddrinfo(host, *args, **kwargs)

    def _gated_connect(self, address):
        if self.family in (_socket.AF_INET, _socket.AF_INET6):
            ok, h = _net_gate("connect", address)
            if not ok:
                raise OSError(_errno.ENETUNREACH, _WHY.format(h))
        return _real_connect(self, address)

    _socket.getaddrinfo = _gated_getaddrinfo
    _socket.socket.connect = _gated_connect

    # ── S-996:谁读了状态文档 ────────────────────────────────────────────────────────────────────
    # 只改状态文档的提交走短闸(scripts/docs_gate.py),短闸只跑「读这些文件的那几条」。那份读者清单不能靠猜:
    # 门模式下把每一次对状态文档的读记到 _reports/preflight_doc_reads.jsonl,全闸最后一步对清单。只记录,不拦。
    try:
        from scripts.docs_gate import eligible_file as _doc_eligible
    except Exception:                                        # noqa: BLE001 —— 清单读不到就不记;全闸照常
        _doc_eligible = None
    if _doc_eligible is not None:
        _DOC_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))) + _os.sep
        _DOC_LOG = _os.path.join(_DOC_ROOT, "_reports", "preflight_doc_reads.jsonl")
        _doc_seen: set = set()
        _doc_busy = [False]

        def _doc_hook(event, args):
            if event != "open" or _doc_busy[0]:
                return
            try:
                path = args[0]
                if not isinstance(path, str):
                    return
                rel = doc_read_rel(path, _DOC_ROOT, _os.getcwd())
                if rel is None or not _doc_eligible(rel):
                    return
                who = net_who(_os.environ.get("PYTEST_CURRENT_TEST"), _sys.argv)
                if (who, rel) in _doc_seen:
                    return
                _doc_seen.add((who, rel))
                _doc_busy[0] = True
                try:
                    _os.makedirs(_os.path.dirname(_DOC_LOG), exist_ok=True)
                    with open(_DOC_LOG, "a", encoding="utf-8") as f:
                        f.write(_json.dumps({"who": who, "path": rel}, ensure_ascii=False) + "\n")
                finally:
                    _doc_busy[0] = False
            except Exception:                                # noqa: BLE001 —— 记录失败不影响任何测试
                _doc_busy[0] = False

        _sys.addaudithook(_doc_hook)
