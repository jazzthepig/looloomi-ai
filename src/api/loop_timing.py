"""一轮循环用了多久 —— 不改任何一条循环,在两个公共点上量(S-981)。

## 为什么

`loop_attempt.elapsed_ms` 这一列从建表起就在,`_record_loop_attempt` 也收这个参数,但 144 条循环没有一个调用点传它:
12-09 实测 24 小时 3,451 行,**有值的 0 行**。于是「哪条循环一轮要多久」「一次重启把哪些循环的活重做了一遍、各花多久」
「哪条循环越跑越慢」全都答不上来 —— 事件循环卡顿是靠看门线程一处一处撞出来的(分配 7–10 秒、状态图 6.3 秒、30 日结果 5.2 秒)。

## 怎么量

每条循环都是同一个形状:`while True: 干活 → 记一笔 → await _asyncio.sleep(间隔)`。两个公共点:

- **醒来**:`main.py` 里的 `_asyncio` 换成本模块的 `TimedAsyncio`(其余属性原样转给 asyncio),它的 `sleep()` 在返回时给
  **当前任务**记下时刻;
- **记账**:`_record_loop_attempt` 没收到 `elapsed_ms` 时,用「这条任务上一次醒来到现在」。

所以量到的是墙上时间(含等库、等外网),不是 CPU 时间;一轮里记了好几笔的循环,每一笔都是「醒来到这一笔」。
循环体里自己 `import asyncio` 再 sleep 的(各数据模块的限速等待)不经过这里,不会把计时打断。

**只记录,不改行为:**任何一步出错都退回 None(那一行的 elapsed_ms 照旧是空),绝不让计时把循环带倒。
"""
from __future__ import annotations

import asyncio
import time
import weakref
from typing import Any, Optional

_WOKE: "weakref.WeakKeyDictionary[Any, float]" = weakref.WeakKeyDictionary()


def note_woke() -> None:
    """当前任务刚从一次 sleep 里醒来。不在任务里(没有事件循环)就什么也不做。"""
    try:
        t = asyncio.current_task()
        if t is not None:
            _WOKE[t] = time.monotonic()
    except Exception:                                   # noqa: BLE001
        pass


def elapsed_ms() -> Optional[int]:
    """当前任务上一次醒来到现在的毫秒数;从没记过(启动后第一轮之前没 sleep 过的任务)⇒ None。"""
    try:
        t = asyncio.current_task()
        w = _WOKE.get(t) if t is not None else None
        return None if w is None else max(0, int((time.monotonic() - w) * 1000))
    except Exception:                                   # noqa: BLE001
        return None


class TimedAsyncio:
    """`asyncio` 的薄代理:除了 `sleep()` 醒来时调一次 `note_woke()`,别的一律原样转发(每次现取,
    所以测试与启动冒烟对 `asyncio.create_task` 的替换照样生效)。"""
    __slots__ = ()

    def __getattr__(self, name: str) -> Any:
        return getattr(asyncio, name)

    async def sleep(self, delay: float, result: Any = None) -> Any:
        out = await asyncio.sleep(delay, result)
        note_woke()
        return out
