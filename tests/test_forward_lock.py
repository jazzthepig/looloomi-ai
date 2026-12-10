"""S-560:锚定之后前向记录还在被改写(配置层 why、meta_knn、core_variants 的前向 nav / ret)。

六个整条重算的写入端写之前都过 forward_lock:d ≤ 今天 − 2 的前向行已存在就不再改;晚到的可以补;
未冻结的新行 NAV 从前一行已存的接着乘;回放行(d < inception)照写。
"""
from __future__ import annotations

import ast
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.accounting.forward_lock import cutoff, lock_rows  # noqa: E402

TODAY = date(2026, 10, 13)          # 截止日 10-11


def _r(d, nav, ret, arm="a", inc="2026-10-08"):
    return {"d": d, "arm": arm, "nav": nav, "ret": ret, "inception": inc}


def test_frozen_forward_rows_are_not_rewritten_and_new_rows_chain_from_the_stored_nav() -> None:
    assert cutoff(TODAY) == "2026-10-11"
    stored = [_r("2026-10-08", 1.00, 0.0), _r("2026-10-09", 1.10, 0.10), _r("2026-10-10", 1.21, 0.10),
              _r("2026-10-11", 1.21, 0.0), _r("2026-10-12", 1.30, 0.07)]
    # 本轮整条重算:上游修订让历史水位全变了(1.0 → 2.0 起),最后两天的 ret 是 +1% / +2%
    rows = [_r("2026-10-07", 1.9, 0.0), _r("2026-10-08", 2.0, 0.0), _r("2026-10-09", 2.2, 0.1), _r("2026-10-10", 2.4, 0.09),
            _r("2026-10-11", 2.5, 0.04), _r("2026-10-12", 2.525, 0.01), _r("2026-10-13", 2.5755, 0.02)]
    out, st = lock_rows(rows, stored, "arm", TODAY)
    days = {r["d"]: r for r in out}
    assert "2026-10-07" in days, "回放行照写"
    assert not {"2026-10-08", "2026-10-09", "2026-10-10", "2026-10-11"} & set(days), "冻结的前向行不写"
    assert abs(days["2026-10-12"]["nav"] - 1.21 * 1.01) < 1e-9, "未冻结的 10-12 从 10-11 已存 NAV 接着乘"
    assert abs(days["2026-10-13"]["nav"] - 1.21 * 1.01 * 1.02) < 1e-9
    assert st["frozen_skipped"] == 4 and st["replay"] == 1


def test_late_rows_for_frozen_days_may_be_inserted_but_never_replace() -> None:
    stored = [_r("2026-10-08", 1.0, 0.0)]
    rows = [_r("2026-10-08", 9.9, 0.0), _r("2026-10-09", 9.9, 0.05)]
    out, st = lock_rows(rows, stored, "arm", TODAY)
    assert [r["d"] for r in out] == ["2026-10-09"] and abs(out[0]["nav"] - 1.05) < 1e-9
    assert st["late_inserted"] == 1


def test_allocation_days_freeze_as_a_whole_and_keys_are_independent() -> None:
    stored = [{"d": "2026-10-10", "book": "core_cap"}]
    rows = [{"d": "2026-10-10", "book": "core_cap", "why": ["new text"]}, {"d": "2026-10-10", "book": "new_book"},
            {"d": "2026-10-12", "book": "core_cap"}]
    out, _ = lock_rows(rows, stored, "book", TODAY, nav=None, ret=None, day_level=True)
    assert [(r["d"], r["book"]) for r in out] == [("2026-10-12", "core_cap")], "冻结的那天一组决定整体不动"
    other = lock_rows([_r("2026-10-09", 2.0, 0.0, arm="b")], [_r("2026-10-09", 1.0, 0.0, arm="a")], "arm", TODAY)[0]
    assert other and other[0]["arm"] == "b", "别的臂在同一天已有行,不冻结这个臂"


def test_nothing_forward_to_write_plus_a_rebase_is_not_an_error() -> None:
    """12-10 00:03 UTC `_core_pit_loop`:IndexError: list index out of range。当时表里最新一天是 12-08、截止日也是 12-08
    ⇒ 这个臂的前向行全部已冻结、本轮一行前向都不写;而历史补数让回放段的水平变了、需要重定基。
    重定基把一个空列表放进了「要写的前向行」,下一步对它取第 0 项。"""
    inc, today = "2026-10-30", date(2026, 12, 10)
    replay = [_r("2026-10-28", 5.0, 0.01, inc=inc), _r("2026-10-29", 5.1, 0.02, inc=inc)]
    fwd = [_r("2026-10-30", 5.2, 0.0196, inc=inc), _r("2026-12-08", 6.0, 0.01, inc=inc)]
    stored = [_r("2026-10-30", 5.5, 0.0196, inc=inc), _r("2026-12-08", 6.3, 0.01, inc=inc)]
    out, st = lock_rows(replay + fwd, stored, "arm", today)
    assert st["frozen_skipped"] == 2 and st["written_forward"] == 0 and st["replay_rebased"] == 1
    assert [r["d"] for r in out] == ["2026-10-28", "2026-10-29"], "回放行照写,冻结的前向行一行不出"
    assert abs(out[1]["nav"] * (1 + 0.0196) - 5.5) < 1e-6, "接缝:回放最后一行 ×(1 + 表里锚那天的收益)= 表里锚那天的净值"
    assert abs(out[1]["nav"] / out[0]["nav"] - 5.1 / 5.0) < 1e-9, "段内相邻两行的比值不变"


def _random_case(rng):
    """随机的一轮:1–3 个臂,各有回放段(起点之前)与前向段;表里已有前向段的一个随机子集(水平可以不同、ret 可以缺);今天随机。"""
    from datetime import timedelta
    base = date(2026, 10, 1)
    rows, stored = [], []
    for arm in ("a", "b", "c")[: rng.randint(1, 3)]:
        inc_i = rng.randint(2, 8)
        inc = (base + timedelta(days=inc_i)).isoformat()
        nav = rng.uniform(0.5, 9.0)
        for i in range(rng.randint(0, inc_i), inc_i):                          # 回放段
            ret = rng.uniform(-0.1, 0.1)
            nav *= 1 + ret
            rows.append(_r((base + timedelta(days=i)).isoformat(), round(nav, 8), round(ret, 8), arm=arm, inc=inc))
        level = nav * rng.choice([1.0, 1.0, rng.uniform(0.6, 1.6)])              # 表里冻结时的水平,常常与本轮算出来的不同
        for i in range(inc_i, inc_i + rng.randint(0, 9)):                       # 前向段
            ret = rng.uniform(-0.1, 0.1)
            nav *= 1 + ret
            level *= 1 + ret
            d = (base + timedelta(days=i)).isoformat()
            if rng.random() < 0.9:
                rows.append(_r(d, round(nav, 8), round(ret, 8), arm=arm, inc=inc))
            if rng.random() < 0.7:
                stored.append(_r(d, round(level, 8) if rng.random() < 0.95 else None, round(ret, 8) if rng.random() < 0.9 else None, arm=arm, inc=inc))
    rng.shuffle(rows)
    rng.shuffle(stored)
    return rows, stored, base + timedelta(days=rng.randint(0, 22))


def test_property_the_lock_is_total_and_keeps_its_three_promises() -> None:
    """对任意一轮输入:① 不抛错;② 冻结的前向行一行不出、回放行一行不少也不重;③ 回放段重定基只是整段乘同一个系数
    (段内相邻两行的比值不变),并且接缝对得上表里的锚;④ 新写的前向行从表里的最终状态接着乘。"""
    import random

    from src.data.accounting.forward_lock import is_forward
    rng = random.Random(991)
    shapes = {"rebased": 0, "nothing_forward": 0, "rebased_and_nothing_forward": 0}
    for _ in range(3000):
        rows, stored, today = _random_case(rng)
        out, st = lock_rows([dict(r) for r in rows], [dict(s) for s in stored], "arm", today)      # ① 不抛错
        cut = cutoff(today)
        have = {(s["d"], s["arm"]) for s in stored}
        replay_in = [r for r in rows if not is_forward(r)]
        fwd_in = [r for r in rows if is_forward(r)]
        replay_out = [r for r in out if not is_forward(r)]
        fwd_out = [r for r in out if is_forward(r)]
        assert sorted((r["d"], r["arm"]) for r in replay_out) == sorted((r["d"], r["arm"]) for r in replay_in)                # ②
        want_fwd = sorted((r["d"], r["arm"]) for r in fwd_in if not (r["d"] <= cut and (r["d"], r["arm"]) in have))
        assert sorted((r["d"], r["arm"]) for r in fwd_out) == want_fwd, "冻结 = 截止日之前且表里已有;其余每行出一次"
        assert st["replay"] == len(replay_in) and st["written_forward"] == len(fwd_out) and st["frozen_skipped"] == len(fwd_in) - len(fwd_out)
        shapes["rebased"] += bool(st["replay_rebased"])
        shapes["nothing_forward"] += bool(replay_in) and not fwd_out
        shapes["rebased_and_nothing_forward"] += bool(st["replay_rebased"]) and not fwd_out
        for arm in {r["arm"] for r in rows}:
            before = {r["d"]: r["nav"] for r in replay_in if r["arm"] == arm}
            after = {r["d"]: r["nav"] for r in replay_out if r["arm"] == arm}
            written = {r["d"] for r in fwd_out if r["arm"] == arm}
            frozen = sorted((s for s in stored if s["arm"] == arm and s["nav"] is not None and s["d"] not in written and s["d"] >= s["inception"]),
                            key=lambda s: s["d"])
            ratios = {d: after[d] / before[d] for d in before}
            if frozen:                                                                                                        # ③
                d1 = frozen[0]["d"]
                seg = [ratios[d] for d in sorted(ratios) if d < d1]
                assert all(abs(x - seg[0]) < 1e-7 for x in seg), "锚之前的回放行整段乘同一个系数"
                assert all(abs(ratios[d] - 1) < 1e-12 for d in ratios if d >= d1)
                late = [r for r in fwd_out if r["arm"] == arm and r["d"] < d1 and r["nav"] is not None]
                last = max([(d, after[d]) for d in after if d < d1] + [(r["d"], r["nav"]) for r in late], default=None)
                if last and frozen[0]["ret"] is not None and seg and abs(seg[0] - 1) > 1e-8 and not late:
                    assert abs(last[1] * (1 + frozen[0]["ret"]) / frozen[0]["nav"] - 1) < 1e-6, "接缝对得上表里的锚"
            else:
                assert all(abs(x - 1) < 1e-12 for x in ratios.values()), "没有锚 ⇒ 回放行原样"
            final = {s["d"]: s["nav"] for s in stored if s["arm"] == arm and s["nav"] is not None and s["d"] >= s["inception"] and s["d"] not in written}
            for r in sorted((r for r in fwd_out if r["arm"] == arm), key=lambda r: r["d"]):                                    # ④
                prev = max((d for d in final if d < r["d"]), default=None)
                if prev is not None and r["ret"] is not None:
                    assert abs(r["nav"] - round(final[prev] * (1 + r["ret"]), 8)) < 1e-12, "新写的前向行从前一行的最终净值接着乘"
                if r["nav"] is not None:
                    final[r["d"]] = r["nav"]
    assert min(shapes.values()) >= 30, f"随机输入要真的走到这三种形状:{shapes}"


def test_every_full_path_writer_goes_through_the_lock() -> None:
    writers = ["src/data/signals/core_variants.py", "src/data/signals/meta_allocator.py",
               "src/data/signals/feature_arms.py", "src/data/signals/multiplier.py",
               "src/data/signals/portfolio_layer.py", "src/data/allocation/allocator.py",
               "src/data/signals/cis_tilt.py"]          # T-088 起回放 + 前向一起写
    for w in writers:
        src = (ROOT / w).read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "run_once")
        body = ast.get_source_segment(src, fn) or ""
        assert "write_locked(" in body, f"{w}: run_once 必须经 forward_lock 写"
        assert "supabase_upsert_table(" not in body, f"{w}: run_once 直接 upsert 会绕过冻结"
    alloc = (ROOT / "src/data/allocation/allocator.py").read_text(encoding="utf-8")
    assert 'WRITES_TABLES = ("allocation_daily", "allocation_nav_daily")' in alloc, "schema_manifest 要看得见这两张表"
