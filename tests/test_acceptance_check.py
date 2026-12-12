"""验收体检的判断部分(纯函数):全好的假数据全过;每坏一处,正好是管那一处的那一项 FAIL;读不到不算通过。"""
from __future__ import annotations

import copy
import datetime as dt
import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("acceptance_check", Path(__file__).resolve().parents[1] / "scripts" / "acceptance_check.py")
A = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(A)

TODAY = dt.date(2026, 12, 11)


def _good() -> dict:
    ok = lambda j: {"status": 200, "json": j}                       # noqa: E731
    vec = [0.1] * 24
    for i in A.HELD_IDX:
        vec[i] = None
    return {
        "livez_edge": ok({"ok": True, "build": "abcd1234"}), "livez_direct": ok({"ok": True, "build": "abcd1234"}),
        "health": ok({"status": "healthy"}),
        "universe": ok({"universe": [{"symbol": f"S{i}", "signal": "NEUTRAL"} for i in range(58)],
                        "official": {"applied": True, "d": "2026-12-10"}}),
        "anchors": ok({"anchors": [{"d": (TODAY - dt.timedelta(days=2 + i)).isoformat()} for i in range(64)]}),
        "books": ok({"books": [{}] * 33, "integrity": {"chain_breaks": 0, "records": 21}}),
        "today": ok({"d": "2026-12-10", "is_latest": True, "desk": {"signal": "UNDERWEIGHT"}}),
        "embeddings": ok({"dims": 27, "dim_labels": ["x"] * 27}),
        "market_state": ok({"data": [{"d": "2026-12-09", "vec_full": vec}]}),
        "lane_anon": {"status": 401, "json": None},
        "anchor_bytes": {"status": 200, "d": "2026-12-09", "digest": "ab" * 32, "sha256": "ab" * 32},
    }


def _failed(p: dict) -> list[str]:
    return [r["name"] for r in A.evaluate(p, TODAY) if not r["ok"]]


def test_good_payloads_pass_every_check():
    res = A.evaluate(_good(), TODAY)
    assert len(res) == 14 and all(r["ok"] for r in res), [r for r in res if not r["ok"]]


def _set(p, path, value):
    node = p
    for k in path[:-1]:
        node = node[k]
    node[path[-1]] = value


@pytest.mark.parametrize("path,value,name", [
    (("livez_direct", "json", "build"), "ffff0000", "线上在答、两条入口是同一个构建"),
    (("health", "json", "status"), "degraded", "健康端点"),
    (("universe", "json", "universe"), [{"signal": "NEUTRAL"}] * 12, "CIS 宇宙的规模"),
    (("universe", "json", "official", "d"), "2026-12-05", "正式分是最近的日线"),
    (("today", "json", "desk", "signal"), "BUY", "信号用语只有五档(合规)"),
    (("anchors", "json", "anchors"), [{"d": "2026-11-20"}] * 64, "前向记录的锚在走"),
    (("books", "json", "integrity", "chain_breaks"), 1, "NAV 链没有断点"),
    (("books", "json", "books"), [{}] * 3, "账本公开面"),
    (("today", "json", "is_latest"), False, "今天页的决定是最近的"),
    (("embeddings", "json", "dims"), 18, "资产向量:维数与标签对得上"),
    (("market_state", "json", "data"), [{"d": "2026-12-09", "vec_full": [0.1] * 24}], "状态向量:空的正好是声明过的那几维"),
    (("market_state", "json", "data"), [{"d": "2026-11-30", "vec_full": [None if i in A.HELD_IDX else 0.1 for i in range(24)]}], "状态向量在更新"),
    (("lane_anon", "status"), 200, "读库入口不认匿名"),
])
def test_each_corruption_fails_exactly_its_own_check(path, value, name):
    p = copy.deepcopy(_good())
    _set(p, path, value)
    assert _failed(p) == [name]


def test_what_cannot_be_read_is_a_fail_not_a_pass():
    p = {k: {"status": 0, "json": None, "error": "timeout"} for k in _good()}
    res = A.evaluate(p, TODAY)
    assert len(res) == 14 and not any(r["ok"] for r in res)


def test_a_newly_empty_dim_and_a_suddenly_filled_held_dim_are_both_caught():
    for change in ({3: None}, {11: None}, {21: 0.7}):               # 11 = 资金费:进表之后再空掉也要红
        p = copy.deepcopy(_good())
        vec = p["market_state"]["json"]["data"][0]["vec_full"]
        for i, v in change.items():
            vec[i] = v
        assert _failed(p) == ["状态向量:空的正好是声明过的那几维"]


def test_anchor_bytes_that_do_not_hash_to_the_digest_fail():
    p = _good()
    p["anchor_bytes"] = {**p["anchor_bytes"], "sha256": "cd" * 32}
    assert _failed(p) == ["最新一天锚的字节自己重算对得上摘要"]
    p["anchor_bytes"] = {"status": 0, "d": None}
    assert _failed(p) == ["最新一天锚的字节自己重算对得上摘要"], "读不到 ≠ 通过"
