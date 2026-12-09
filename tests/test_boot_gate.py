"""S-988:重启一次哪些开机重跑是白跑 —— 只量不跳。判据的每一半都要「知道」才算数。"""
from __future__ import annotations

import asyncio
import datetime as dt
import random
from pathlib import Path

from src.api import boot_gate as bg

ROOT = Path(__file__).resolve().parents[1]
BASE = dt.datetime(2026, 12, 9, 0, 0, tzinfo=dt.timezone.utc)


def test_property_last_due_is_the_latest_scheduled_instant_not_after_now():
    rng = random.Random(988)
    for _ in range(600):
        now = BASE + dt.timedelta(seconds=rng.randint(0, 3 * 86400))
        h, m = rng.randint(0, 23), rng.randint(0, 59)
        d = bg.last_due(now, ("daily", h, m))
        assert d <= now < d + dt.timedelta(days=1) and (d.hour, d.minute, d.second) == (h, m, 0)
        n = rng.choice([1800, 6 * 3600, 12 * 3600, 86400])
        assert bg.last_due(now, ("every", n)) == now - dt.timedelta(seconds=n)


def test_property_would_skip_iff_all_three_are_known_and_hold():
    """随机:上次成功的时刻(可能没有)、当时的代码(可能没有)、现在的代码(可能算不出)、两种节拍。
    性质:would_skip ⇔ 三件事都知道 ∧ 上次成功不早于该跑的时刻 ∧ 代码相同。每个裁决都带一句理由。"""
    rng = random.Random(988)
    for _ in range(3000):
        now = BASE + dt.timedelta(seconds=rng.randint(0, 2 * 86400))
        cadence = ("daily", rng.randint(0, 23), rng.randint(0, 59)) if rng.random() < 0.5 else ("every", rng.choice([3600, 6 * 3600, 86400]))
        last = None if rng.random() < 0.15 else now - dt.timedelta(seconds=rng.randint(0, 2 * 86400))
        then = rng.choice([None, "", "aaa", "bbb"])
        cur = rng.choice([None, "", "aaa", "bbb"])
        v = bg.verdict(now, cadence, last, then, cur)
        want = bool(last is not None and last >= bg.last_due(now, cadence) and then and cur and then == cur)
        assert v["would_skip"] is want, (cadence, last, then, cur, v)
        assert isinstance(v["why"], str) and len(v["why"]) > 5


def _tree(tmp_path: Path) -> Path:
    files = {
        "src/a/__init__.py": "",
        "src/a/entry.py": "from . import helper\nfrom src.b import deep\n\ndef f():\n    from data.c import lazy   # 函数体里的 import、`data.` 写法\n    import json\n",
        "src/a/helper.py": "from .sibling import x\n",
        "src/a/sibling.py": "x = 1\n",
        "src/b/__init__.py": "",
        "src/b/deep.py": "import os\nimport src.b.leaf\n",
        "src/b/leaf.py": "LEAF = 1\n",
        "src/data/__init__.py": "",
        "src/data/c.py": "lazy = 1\n",
        "src/unrelated.py": "U = 1\n",
        "src/api/main.py": "async def _x_loop():\n    return 1\n\n\nasync def _y_loop():\n    return 2\n",
    }
    for rel, text in files.items():
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    return tmp_path


def test_the_closure_follows_lazy_relative_and_aliased_imports_and_nothing_else(tmp_path):
    root = _tree(tmp_path)
    got = {str(f.relative_to(root)) for f in bg.closure(("src.a.entry",), root)}
    assert got == {"src/a/entry.py", "src/a/__init__.py", "src/a/helper.py", "src/a/sibling.py", "src/b/__init__.py",
                   "src/b/deep.py", "src/b/leaf.py", "src/data/__init__.py", "src/data/c.py"}, got
    assert bg.closure(("not.a.module",), root) == [] and bg.module_file("os", root) is None


def test_property_the_fingerprint_changes_exactly_when_something_in_the_closure_or_the_loop_body_changes(tmp_path):
    root = _tree(tmp_path)
    inside = ["src/a/entry.py", "src/a/helper.py", "src/a/sibling.py", "src/b/deep.py", "src/b/leaf.py", "src/data/c.py", "src/b/__init__.py"]
    rng = random.Random(988)
    fp = bg.fingerprint("_x_loop", ("src.a.entry",), root)
    assert len(fp) == 12 and fp == bg.fingerprint("_x_loop", ("src.a.entry",), root)
    for i in range(40):
        kind = rng.choice(["inside", "outside", "own_body", "other_body"])
        if kind == "inside":
            f = root / rng.choice(inside)
            f.write_text(f.read_text(encoding="utf-8") + f"# edit {i}\n", encoding="utf-8")
        elif kind == "outside":
            (root / "src/unrelated.py").write_text(f"U = {i}\n", encoding="utf-8")
        else:
            m = root / "src/api/main.py"
            old = "return 1" if kind == "own_body" else "return 2"
            text = m.read_text(encoding="utf-8")
            line = next(ln for ln in text.splitlines() if ln.strip().startswith(old))
            m.write_text(text.replace(line, line + f"  # {i}", 1), encoding="utf-8")
        new = bg.fingerprint("_x_loop", ("src.a.entry",), root)
        assert (new != fp) is (kind in ("inside", "own_body")), (kind, i)
        fp = new


def _row(name, at, build, ms=1000):
    return {"loop_name": name, "at": at.isoformat(), "build": build, "elapsed_ms": ms}


def test_plan_counts_only_what_is_proven_and_reads_the_code_of_the_build_that_ran():
    now = BASE + dt.timedelta(hours=15)
    specs = {n: {"modules": (), "cadence": ("every", 6 * 3600)} for n in ("_a_loop", "_b_loop", "_c_loop", "_d_loop", "_e_loop")}
    codes = {n: "now" for n in specs}
    ok_rows = [
        _row("_a_loop", now - dt.timedelta(hours=1), "B2", 446_500),      # 新近 + 那个构建记的代码与现在相同 ⇒ 白跑
        _row("_a_loop", now - dt.timedelta(hours=9), "B1", 1),            # 更早的一行不该盖过最近的
        _row("_b_loop", now - dt.timedelta(hours=1), "B0"),               # 新近,但 B0 没有留下代码记录 ⇒ 不算
        _row("_c_loop", now - dt.timedelta(hours=1), "B2"),               # 新近,代码变了 ⇒ 该跑
        _row("_d_loop", now - dt.timedelta(hours=7), "B2"),               # 早于该跑的时刻 ⇒ 该跑
        _row("_zz_loop", now, "B2"),                                      # 没登记的不管
    ]
    gate_rows = [{"build": "B2", "detail": {"codes": {"_a_loop": "now", "_c_loop": "old", "_d_loop": "now"}}},
                 {"build": "B1", "detail": {"codes": {"_a_loop": "older"}}}, {"build": "Bx", "detail": None}]
    p = bg.plan(now, specs, codes, ok_rows, gate_rows)
    assert p["would_skip"] == ["_a_loop"] and p["saved_s"] == 446.5 and p["mode"] == "record_only" and p["n"] == 5
    assert set(p["would_run"]) == {"_b_loop", "_c_loop", "_d_loop", "_e_loop"}
    assert "没有记录" in p["would_run"]["_b_loop"] and "代码变了" in p["would_run"]["_c_loop"]
    assert "早于" in p["would_run"]["_d_loop"] and "没有读到" in p["would_run"]["_e_loop"]


def test_property_plan_partitions_the_registry_and_sums_only_the_skipped():
    rng = random.Random(988)
    names = [f"_l{i}_loop" for i in range(8)]
    for _ in range(300):
        now = BASE + dt.timedelta(seconds=rng.randint(0, 86400))
        specs = {n: {"modules": (), "cadence": rng.choice([("every", 6 * 3600), ("daily", 7, 0)])} for n in names}
        codes = {n: rng.choice(["x", "y", ""]) for n in names}
        ok_rows = [_row(rng.choice(names + ["_other"]), now - dt.timedelta(seconds=rng.randint(0, 2 * 86400)), rng.choice(["B1", "B2", "B3"]), rng.randint(0, 500_000))
                   for _i in range(rng.randint(0, 30))] + [{"loop_name": names[0], "at": "garbage", "build": "B1"}]
        gate_rows = [{"build": b, "detail": {"codes": {n: rng.choice(["x", "y"]) for n in names if rng.random() < 0.7}}} for b in ("B1", "B2") if rng.random() < 0.8]
        p = bg.plan(now, specs, codes, ok_rows, gate_rows)
        assert set(p["would_skip"]) | set(p["would_run"]) == set(names) and not set(p["would_skip"]) & set(p["would_run"])
        latest = {}
        for r in ok_rows:
            t = bg._ts(r.get("at"))
            if r["loop_name"] in specs and t and (r["loop_name"] not in latest or t > latest[r["loop_name"]][0]):
                latest[r["loop_name"]] = (t, r)
        assert abs(p["saved_s"] - sum(float(latest[n][1].get("elapsed_ms") or 0) / 1000 for n in p["would_skip"])) < 0.11
        for n in p["would_skip"]:
            assert codes[n] and latest[n][0] >= bg.last_due(now, specs[n]["cadence"])


def test_the_registry_says_what_main_says():
    """登记的每条循环:在 main.py 里存在;入口模块的文件存在,而且就是循环体里 import 的那个;节拍与循环体里写的一致。"""
    main = (ROOT / "src" / "api" / "main.py").read_text(encoding="utf-8")
    assert len(bg.SPECS) >= 10
    for name, spec in bg.SPECS.items():
        body = bg.loop_source(name, main)
        assert body, f"{name} 不在 main.py 里"
        for m in spec["modules"]:
            assert bg.module_file(m) is not None, m
            assert m in body, f"{name} 的循环体里没有 import {m}"
        c = spec["cadence"]
        want = f"_sleep_until_utc({c[1]}, {c[2]})" if c[0] == "daily" else f"{c[1] // 3600} * 3600"
        assert want in body, f"{name}:登记的节拍 {c} 在循环体里找不到 `{want}`"
    codes = bg.fingerprints()
    assert set(codes) == set(bg.SPECS) and all(len(v) == 12 for v in codes.values())
    assert len(set(codes.values())) > 1, "每条循环的指纹都一样 —— 闭包没在起作用"


def test_it_only_records_and_no_loop_consults_it():
    """这一版不让任何循环少跑一轮:main.py 里只有 `_boot_gate_loop` 自己提到这个模块,而且它只写一条记录。"""
    main = (ROOT / "src" / "api" / "main.py").read_text(encoding="utf-8")
    body = bg.loop_source("_boot_gate_loop", main)
    assert body and "boot_gate import run_once" in body and "_record_loop_attempt(" in body and '_beat("_boot_gate_loop"' in body
    assert main.count("boot_gate import") == 1 and "would_skip" not in main.replace(body, ""), "别的循环在读这个裁决了 —— 那就不是只量了"
    assert bg.MODE == "record_only"
    src = (ROOT / "src" / "api" / "boot_gate.py").read_text(encoding="utf-8")
    assert "supabase_insert" not in src and "supabase_upsert" not in src, "这个模块自己不写任何表"


def test_an_unreadable_history_is_reported_not_guessed(monkeypatch):
    import src.data.style.header as hdr

    async def boom(table, params):
        raise RuntimeError("upstream exploded")
    monkeypatch.setattr(hdr, "_read_all", boom)
    monkeypatch.setattr(bg, "fingerprints", lambda: {"_a_loop": "x"})
    r = asyncio.run(bg.run_once(BASE))
    assert r["ok"] is False and r["mode"] == "record_only" and "would_skip" not in r and "读 loop_attempt 失败" in r["why"]


def test_run_once_reads_both_kinds_of_rows_and_says_it_skipped_nothing(monkeypatch):
    import src.data.style.header as hdr
    now = BASE + dt.timedelta(hours=15)
    name = next(iter(bg.SPECS))
    asked = []

    async def read_all(table, params):
        asked.append(params.get("loop_name"))
        if params.get("loop_name") == f"eq.{bg.LOOP}":
            return [{"build": "B9", "detail": {"codes": {name: "same"}}, "at": now.isoformat()}]
        return [_row(name, now - dt.timedelta(minutes=30), "B9", 446_500)]
    monkeypatch.setattr(hdr, "_read_all", read_all)
    monkeypatch.setattr(bg, "fingerprints", lambda: {n: "same" for n in bg.SPECS})
    r = asyncio.run(bg.run_once(now))
    assert r["ok"] and r["would_skip"] == [name] and r["saved_s"] == 446.5 and len(r["would_run"]) == len(bg.SPECS) - 1
    assert "只记录" in r["why"] and len(asked) == 2 and asked[0].startswith("in.(")
