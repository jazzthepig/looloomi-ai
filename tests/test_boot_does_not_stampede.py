"""S-482:部署后循环别同时开火。上限 180 秒那版,51 个循环里 43 个落在同一个 30 秒窗口,Supabase 熔断每次部署都打开。

11-06:反方向的病 —— 最慢的第一轮在 23 分钟,构建只活 15–18 分钟,40 个循环整个上午没跑过。
两条判据一起守:**窗口密度**和**最慢的那一个**。
"""
import random
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _wants():
    src = (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    return [int(x) for x in re.findall(r"_boot_delay\((\d+)\)", src)]


def _schedule(seed):
    from src.api.main import _boot_slot
    ws = _wants()
    random.Random(seed).shuffle(ws)          # 调用次序未知 → 随机多试几种
    seen = Counter()
    out = []
    for seq, w in enumerate(ws):
        out.append(_boot_slot(w, seen[w], seq))
        seen[w] += 1
    return sorted(out)


def test_no_30s_window_holds_more_than_ten_first_runs():
    for seed in range(50):
        ds = _schedule(seed)
        worst = max(sum(1 for d in ds if a <= d < a + 30) for a in ds)
        assert worst <= 10, f"{worst} 个循环在同一个 30 秒窗口里第一次开火 (seed {seed})"


def test_slowest_first_run_beats_a_busy_build():
    from src.api.main import _BOOT_DELAY_CAP_S
    assert _BOOT_DELAY_CAP_S <= 14 * 60
    assert max(_schedule(0)) <= _BOOT_DELAY_CAP_S + 1


def test_boot_delay_keeps_order_and_bounded():
    from src.api.main import _BOOT_DELAY_CAP_S, _boot_delay
    for _ in range(14):                     # 走一圈错开序列,次序都得保住
        assert _boot_delay(120) < _boot_delay(150) < _boot_delay(300) < _boot_delay(900) < _boot_delay(3600)
    assert _boot_delay(3600) <= _BOOT_DELAY_CAP_S + 150


def test_order_preserved_across_every_distinct_want():
    from src.api.main import _boot_slot
    ws = sorted(set(_wants()))
    lo = [_boot_slot(w, 0, 0) for w in ws]          # 同值里最早的
    hi = [_boot_slot(w, 99, 6) for w in ws]         # 同值里最晚的(槽 + 最大错开量)
    for a in range(len(ws) - 1):
        if ws[a + 1] <= 300:                         # 头部原样(S-482),不归这次管
            continue
        assert hi[a] < lo[a + 1], (ws[a], ws[a + 1], hi[a], lo[a + 1])


# ── S-984:启动处理函数不许等 ────────────────────────────────────────────────
# 11-03 → 12-09 有一个启动处理函数直接 `await _asyncio.sleep(_boot_delay(120))`。处理函数是一个接一个跑的,
# 应用要等最后一个返回才接请求:每次部署多两分钟才起来,preflight 里开机三次就是六分钟(实测 1,285 秒里的 366 秒)。
# 判据不是「不许 sleep」而是「只许等名单上的东西」—— 下一个直接等网络的处理函数同样会被拦下。
import ast

#: 启动处理函数里允许直接 await 的调用,和它为什么不算等。新增一项要写出理由。
STARTUP_MAY_AWAIT = {
    "_frozen_skip": "判断是同步的,那两条记录在它起的任务里 —— 它自己什么都不等(test_frozen_skip_itself_waits_for_nothing)",
    "_ready.wait": "MCP 会话管理器起来之前不能接请求 —— 启动路径本来就依赖它(S-161)",
}


def _is_startup(fn):
    return any(isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "on_event"
               and d.args and getattr(d.args[0], "value", None) == "startup"
               for d in fn.decorator_list)


def _direct_awaits(fn):
    """处理函数自己等的东西。嵌套定义里的 await 属于它起的任务,不算。"""
    out = []

    def walk(node):
        for c in ast.iter_child_nodes(node):
            if isinstance(c, (ast.AsyncFunctionDef, ast.FunctionDef, ast.Lambda)):
                continue
            if isinstance(c, ast.Await):
                out.append(c)
            walk(c)

    walk(fn)
    return out


def _waits(source):
    """[(处理函数名, 它直接等的那一句)] —— 名单之外的。"""
    bad = []
    for fn in ast.walk(ast.parse(source)):
        if isinstance(fn, (ast.AsyncFunctionDef, ast.FunctionDef)) and _is_startup(fn):
            for a in _direct_awaits(fn):
                callee = ast.unparse(a.value.func) if isinstance(a.value, ast.Call) else ast.unparse(a.value)
                if callee not in STARTUP_MAY_AWAIT:
                    bad.append((fn.name, ast.unparse(a)[:90]))
    return bad


def test_no_startup_handler_waits():
    src = (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    n = sum(1 for fn in ast.walk(ast.parse(src))
            if isinstance(fn, (ast.AsyncFunctionDef, ast.FunctionDef)) and _is_startup(fn))
    assert n >= 100, f"只找到 {n} 个启动处理函数 —— 判据看不见它要看的东西"
    bad = _waits(src)
    assert not bad, (f"启动处理函数在直接等:{bad}。应用要等所有启动处理函数返回才接请求 —— "
                     f"把等待放进 create_task 起的协程里(名字带 _loop),处理函数立刻返回")


def test_frozen_skip_itself_waits_for_nothing():
    """名单上的 `_frozen_skip` 之所以可以被启动处理函数 await,是因为它自己不等任何东西:九个冻结循环以前在这里
    一个个等完十八次写库往返(开机探针里看得见:9 次 401,每次 0.45 秒),排在应用开始接请求之前。"""
    src = (ROOT / "src/api/main.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.AsyncFunctionDef) and n.name == "_frozen_skip")
    assert [ast.unparse(a) for a in _direct_awaits(fn)] == [], "名单上的函数自己在等 —— 那启动处理函数就在等"
    assert any(isinstance(c, ast.Call) and ast.unparse(c.func).endswith("create_task") for c in ast.walk(fn))


def test_the_walker_sees_a_wait_and_only_a_wait():
    """守卫自己的对照:直接等的要抓到(包括藏在 if / try 里的),放进任务里的不抓,名单上的不抓。"""
    head = "import asyncio as _asyncio\nfrom fastapi import FastAPI\napp = FastAPI()\n"
    direct = head + '@app.on_event("startup")\nasync def h():\n    await _asyncio.sleep(120)\n'
    hidden = head + ('@app.on_event("startup")\nasync def h():\n    try:\n        if True:\n'
                     '            await fetch_something()\n    except Exception:\n        pass\n')
    in_task = head + ('@app.on_event("startup")\nasync def h():\n    async def _later_loop():\n'
                      '        await _asyncio.sleep(120)\n    _asyncio.create_task(_later_loop())\n')
    listed = head + '@app.on_event("startup")\nasync def h():\n    await _frozen_skip("b", "l", "T")\n'
    not_startup = head + '@app.on_event("shutdown")\nasync def h():\n    await _asyncio.sleep(1)\n'
    assert _waits(direct) == [("h", "await _asyncio.sleep(120)")]
    assert _waits(hidden) == [("h", "await fetch_something()")]
    assert _waits(in_task) == [] and _waits(listed) == [] and _waits(not_startup) == []


def test_property_any_await_outside_the_list_is_caught_wherever_it_sits():
    """随机生成处理函数:若干句名单内 / 名单外的 await,随机嵌进 if / try / for / with,随机夹几个嵌套定义。
    性质:报出来的恰好是名单外、且不在嵌套定义里的那些 —— 一个不多,一个不少。"""
    rng = random.Random(984)
    listed = ["_frozen_skip('b', 'l', 'T')", "_ready.wait()"]
    unlisted = ["_asyncio.sleep(120)", "client.get(url)", "_record('x')", "ev.wait()", "store.read()"]
    wraps = [lambda b: b,
             lambda b: "if flag:\n" + _indent(b),
             lambda b: "try:\n" + _indent(b) + "except Exception:\n    pass\n",
             lambda b: "for _ in range(2):\n" + _indent(b),
             lambda b: "async with lock:\n" + _indent(b)]
    for _ in range(300):
        body, expect = "", []
        for _k in range(rng.randint(1, 6)):
            kind = rng.choice(("listed", "unlisted", "nested"))
            if kind == "listed":
                stmt = f"await {rng.choice(listed)}\n"
            elif kind == "unlisted":
                call = rng.choice(unlisted)
                stmt = f"await {call}\n"
                expect.append(f"await {call}")
            else:
                stmt = f"async def _n{_k}_loop():\n    await {rng.choice(unlisted)}\n_asyncio.create_task(_n{_k}_loop())\n"
            for _d in range(rng.randint(0, 3)):
                stmt = rng.choice(wraps)(stmt)
            body += stmt
        src = '@app.on_event("startup")\nasync def h():\n' + _indent(body)
        got = [w for _, w in _waits(src)]
        assert got == expect, (src, got, expect)


def _indent(block):
    return "".join("    " + line + "\n" for line in block.splitlines())
