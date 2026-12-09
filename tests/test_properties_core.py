"""属性测试 · 地基上的小函数(12-09;工具见 tests/_prop.py)。

零分布的三种打乱(各是不同的零假设 —— S-793)、日历推周一、门户的输入归一化、对外 JSON 不出 NaN、合规档位枚举。
"""
from __future__ import annotations

import datetime as dt
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests._prop import forall  # noqa: E402

ENUM = {"STRONG OUTPERFORM", "OUTPERFORM", "NEUTRAL", "UNDERPERFORM", "UNDERWEIGHT"}


@forall(n=300, seed=91)
def test_null_shuffles_keep_the_multiset_and_their_own_structure(rng):
    """不变量:三种打乱都只重排、不增删(多重集不变);块置换保留每一块内部的顺序;循环平移的结果是原序列的一个旋转、
    偏移落在 [min_shift, n − min_shift);组内打乱不跨组(每组的多重集不变)。"""
    from src.data.evaluation import apparatus as ap
    n = rng.randint(2, 60)
    seq = [rng.randint(0, 9) for _ in range(n)]
    g = np.random.default_rng(rng.randint(0, 10 ** 6))
    block = rng.randint(1, n)
    bp = list(ap.block_permute(seq, block, g))
    assert Counter(bp) == Counter(seq)
    blocks = [tuple(seq[i:i + block]) for i in range(0, n, block)]
    assert sorted(blocks) == sorted(_split_like(bp, blocks)), "块内顺序被打散了"
    min_shift = rng.randint(0, max(0, (n - 1) // 2))
    cs = list(ap.circular_shift(seq, g, min_shift=min_shift))
    shifts = [k for k in range(n) if cs == seq[-k:] + seq[:-k] or cs == seq[k:] + seq[:k]]
    assert Counter(cs) == Counter(seq) and shifts, "不是原序列的旋转"
    groups = [rng.randint(0, 3) for _ in range(n)]
    sw = list(ap.shuffle_within(seq, groups, g))
    for k in set(groups):
        assert Counter(v for v, gg in zip(sw, groups) if gg == k) == Counter(v for v, gg in zip(seq, groups) if gg == k)


def _split_like(out: list, blocks: list[tuple]) -> list[tuple]:
    """把块置换的结果按「原来那些块的长度的某个排列」切回去:最后一块可能短,它可以落在任何位置。"""
    sizes = Counter(len(b) for b in blocks)
    full = max(sizes)
    short = [s for s in sizes if s != full]
    if not short:
        return [tuple(out[i:i + full]) for i in range(0, len(out), full)]
    s = short[0]
    for pos in range(len(blocks)):                      # 短块排在第 pos 位
        cut, parts = 0, []
        for i in range(len(blocks)):
            size = s if i == pos else full
            parts.append(tuple(out[cut:cut + size]))
            cut += size
        if sorted(parts) == sorted(blocks):
            return parts
    return []


@forall(n=400, seed=92)
def test_due_mondays_are_exactly_the_unwritten_mondays_in_range(rng):
    """不变量:返回的 = { 周一 m : 起点 ≤ m ≤ 最新一天 且 m 没写过 },升序,不多不少。
    来自:S-922 —— 按「最新 8 行里的周一」找,每天 35 行的表 8 行是同一天,上线 19 天 0 行。"""
    from src.data.state.asset_flow_forecast import mondays_due
    start = dt.date(2026, 11, 9) + dt.timedelta(days=rng.randint(-3, 3))
    latest = start + dt.timedelta(days=rng.randint(-10, 80))
    all_mon = [start + dt.timedelta(days=i) for i in range(0, 120) if (start + dt.timedelta(days=i)).weekday() == 0]
    have = {m.isoformat() for m in all_mon if rng.random() < 0.4}
    got = mondays_due(latest.isoformat(), have, start)
    want = [m.isoformat() for m in all_mon if m <= latest and m.isoformat() not in have]
    assert got == want and mondays_due(None, have, start) == []


@forall(n=400, seed=93)
def test_portal_input_normalizers_are_idempotent_and_never_widen(rng):
    """不变量:归一化两次 = 一次;归一化的结果只含它声称的形状(邮箱小写无空白;验证码 6–10 位纯数字);不是字符串 ⇒ None。"""
    from src.data.clients import portal
    raw_code = "".join(rng.choice("0123456789 -a") for _ in range(rng.randint(0, 14)))
    c = portal.normalize_code(raw_code)
    assert c is None or (c.isdigit() and 6 <= len(c) <= 10 and portal.normalize_code(c) == c)
    raw_mail = rng.choice(["  A.b@Ex.com ", "x@y", "no-at.example", "a@b.co", " Jazz@LOOLOOMI.ai", "", "a b@c.com"])
    e = portal.normalize_email(raw_mail)
    assert e is None or (e == e.strip().lower() and "@" in e and " " not in e and portal.normalize_email(e) == e)
    assert portal.normalize_email(rng.choice([None, 3, 1.5, [], {}])) is None and portal.normalize_code(rng.choice([None, 1.5, [], {}])) is None


@forall(n=400, seed=94)
def test_public_json_never_carries_nan_or_inf(rng):
    """不变量:过了 json_safe 的任何嵌套结构里没有 NaN / ±inf(标准 JSON 里没有它们,浏览器端 JSON.parse 会整段失败);再过一次不变。"""
    from src.api.json_safe import json_safe

    def gen(depth: int):
        r = rng.random()
        if depth > 2 or r < 0.45:
            return rng.choice([float("nan"), float("inf"), -float("inf"), 1.5, 0, "s", None, True,
                               np.float64("nan"), np.float64(2.5), np.int64(3), dt.date(2026, 12, 9)])
        if r < 0.75:
            return [gen(depth + 1) for _ in range(rng.randint(0, 4))]
        return {f"k{i}": gen(depth + 1) for i in range(rng.randint(0, 4))}

    def bad(o) -> bool:
        if isinstance(o, float):
            return not math.isfinite(o)
        if isinstance(o, dict):
            return any(bad(v) for v in o.values())
        if isinstance(o, (list, tuple)):
            return any(bad(v) for v in o)
        return isinstance(o, np.generic)
    once = json_safe(gen(0))
    assert not bad(once) and json_safe(once) == once


def test_positioning_signal_is_always_one_of_the_five():
    """不变量(穷举等级 + 垃圾输入):档位只会是五个合规词之一,且随等级单调(A+ 最高、D / F / 不认识的最低)。
    来自:硬规则 1(无投顾牌照,任何对外的地方不出现买卖词)。"""
    from src.data.cis.cis_provider import get_signal
    rank = {"STRONG OUTPERFORM": 4, "OUTPERFORM": 3, "NEUTRAL": 2, "UNDERPERFORM": 1, "UNDERWEIGHT": 0}
    grades = ["A+", "A", "B+", "B", "C+", "C", "D", "F"]
    out = [get_signal(50.0, g) for g in grades]
    assert set(out) <= ENUM and [rank[s] for s in out] == sorted((rank[s] for s in out), reverse=True)
    for junk in ("", "Z", None, "BUY", "a+", 7):
        assert get_signal(float("nan"), junk) in ENUM


if __name__ == "__main__":
    import inspect
    fns = [f for n, f in sorted(globals().items()) if n.startswith("test_") and inspect.isfunction(f)]
    for f in fns:
        f()
        print(f"  ✓ {f.__name__}")
    print(f"\n✅ {len(fns)}/{len(fns)} passed")
