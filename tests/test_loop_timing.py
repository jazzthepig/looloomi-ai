"""一轮循环用了多久(S-981):醒来 → 记账之间的墙上时间进 loop_attempt.elapsed_ms,一条循环都不用改。"""
import asyncio
import random
from pathlib import Path

from src.api import loop_timing as lt

ROOT = Path(__file__).resolve().parents[1]


def test_property_each_task_measures_its_own_iteration():
    """**性质**:并发的多条「循环」各量各的 —— 一条任务量到的用时 ≥ 它自己醒来后干的活,且不被别的任务的 sleep 重置;
    每次醒来重新起算;从没 sleep 过的任务读到 None(不是 0)。"""
    rng = random.Random(981)
    proxy = lt.TimedAsyncio()

    async def loop(work_s: float, rounds: int, out: list):
        assert lt.elapsed_ms() is None, "还没醒来过 ⇒ None"
        for _ in range(rounds):
            await proxy.sleep(0.001)                    # 循环自己的间隔:醒来时起算
            await asyncio.sleep(work_s)                 # 干活(数据模块里用的是裸 asyncio.sleep,不打断计时)
            out.append(lt.elapsed_ms())

    async def go():
        specs = [(rng.choice([0.0, 0.01, 0.03]), rng.randint(1, 4)) for _ in range(12)]
        outs = [[] for _ in specs]
        await asyncio.gather(*[loop(w, r, o) for (w, r), o in zip(specs, outs)])
        return specs, outs

    specs, outs = asyncio.run(go())
    for (work_s, rounds), got in zip(specs, outs):
        assert len(got) == rounds and all(g is not None for g in got)
        assert all(g >= int(work_s * 1000) - 1 for g in got), (work_s, got)
        assert all(g < work_s * 1000 + 400 for g in got), "每次醒来重新起算,不累计前几轮"


def test_outside_a_task_it_is_none_and_never_raises():
    assert lt.elapsed_ms() is None
    lt.note_woke()                                      # 没有事件循环:什么也不做,不抛


def test_the_proxy_forwards_everything_else_live():
    proxy = lt.TimedAsyncio()
    assert proxy.gather is asyncio.gather and proxy.TimeoutError is asyncio.TimeoutError
    real = asyncio.create_task
    try:
        marker = object()
        asyncio.create_task = marker                    # 启动冒烟 / tests/__init__ 就是这样换掉它的
        assert proxy.create_task is marker, "每次现取:替换必须照样生效"
    finally:
        asyncio.create_task = real


def test_main_fills_elapsed_when_the_call_site_did_not(monkeypatch):
    src = (ROOT / "src" / "api" / "main.py").read_text(encoding="utf-8")
    assert "_asyncio = _TimedAsyncio()" in src
    assert "import asyncio as _asyncio\nimport datetime as _dt" not in src, "模块级的 _asyncio 只有代理这一个"
    assert "_record_loop_attempt as _record_loop_attempt_raw" in src
    import src.api.main as m
    seen = {}

    async def raw(loop_name, outcome, reason=None, *, elapsed_ms=None, detail=None, writer=None):
        seen[loop_name] = elapsed_ms
        return True

    monkeypatch.setattr(m, "_record_loop_attempt_raw", raw)

    async def one_iteration():
        await m._asyncio.sleep(0.001)
        await asyncio.sleep(0.02)
        await m._record_loop_attempt("_x_loop", "ok")
        await m._record_loop_attempt("_y_loop", "ok", elapsed_ms=7)

    asyncio.run(one_iteration())
    assert seen["_x_loop"] is not None and 15 <= seen["_x_loop"] < 500, seen
    assert seen["_y_loop"] == 7, "调用点给了就用调用点的"
