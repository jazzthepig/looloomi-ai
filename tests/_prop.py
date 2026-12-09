"""属性测试的最小工具(12-09):固定种子、不依赖第三方库(preflight 在 Mac 上跑,不能因为缺一个包而红)。

    @forall(n=200, seed=7)
    def test_x(rng): ...          # rng = random.Random;断言失败 ⇒ 报「第几例、哪个种子」,可原样重放

一个例子失败就是一个反例:信息里带例号与种子,`replay(test_x, case)` 能单独重跑那一例。
"""
from __future__ import annotations

import contextlib
import random
from typing import Any, Callable, Iterator


def _rng(seed: int, case: int) -> random.Random:
    return random.Random(seed * 1_000_003 + case)


def forall(n: int = 200, seed: int = 0) -> Callable[[Callable[[random.Random], None]], Callable[[], None]]:
    def deco(fn: Callable[[random.Random], None]) -> Callable[[], None]:
        def run() -> None:
            for case in range(n):
                try:
                    fn(_rng(seed, case))
                except AssertionError as e:
                    raise AssertionError(f"{fn.__name__}: 反例 —— 第 {case} 例(seed {seed}):{e}") from e
        run.__name__ = fn.__name__
        run.__doc__ = fn.__doc__
        run.prop = (fn, seed, n)          # type: ignore[attr-defined]
        return run
    return deco


def replay(test: Callable[[], None], case: int) -> None:
    """单独重跑一例(调试反例用)。"""
    fn, seed, _ = test.prop               # type: ignore[attr-defined]
    fn(_rng(seed, case))


@contextlib.contextmanager
def patched(obj: Any, **attrs: Any) -> Iterator[None]:
    """临时换掉模块 / 类上的属性,出块还原(属性测试的函数不带 pytest 的 fixture)。"""
    old = {k: getattr(obj, k) for k in attrs}
    try:
        for k, v in attrs.items():
            setattr(obj, k, v)
        yield
    finally:
        for k, v in old.items():
            setattr(obj, k, v)


def close(a: float, b: float, tol: float = 1e-9) -> bool:
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))
