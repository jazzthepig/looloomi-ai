"""`coin_mcap_deepen`:cg_coin_mcap_daily 往前补 —— 只写现有第一天之前、接缝对得上才写、闸门拒绝不算做过、深补不进缓存。"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.market import coin_mcap_deepen as M  # noqa: E402


def test_plan_puts_the_stablecoins_first_and_skips_what_is_done_or_already_deep():
    fd = [{"coin_id": "aave", "first_d": "2019-12-31"}, {"coin_id": "usd-coin", "first_d": "2019-12-31"},
          {"coin_id": "zzz", "first_d": "2026-09-14"}, {"coin_id": "tether", "first_d": "2019-12-31"},
          {"coin_id": "old", "first_d": "2013-04-28"}, {"coin_id": "seen", "first_d": "2020-01-01"},
          {"coin_id": "retry", "first_d": "2022-11-30"}]
    todo = M.plan(fd, {"seen": "ok", "retry": "error"})
    assert [c for c, _ in todo] == ["tether", "usd-coin", "aave", "retry", "zzz"]


def test_only_rows_strictly_before_the_existing_first_day_are_written():
    pts = [{"d": "2013-04-27", "price": 1.0, "mcap": 1.0}, {"d": "2018-01-01", "price": 2.0, "mcap": 2.0},
           {"d": "2019-12-30", "price": 3.0, "mcap": None}, {"d": "2019-12-31", "price": 4.0, "mcap": 4.0}]
    rows = M.older_rows("tether", pts, "2019-12-31")
    assert [r["d"] for r in rows] == ["2018-01-01", "2019-12-30"]
    assert all(r["source"] == M.SOURCE and r["coin_id"] == "tether" and "volume" not in r for r in rows)


def test_the_seam_must_match_the_existing_first_row():
    pts = [{"d": "2019-12-31", "price": 1.01}]
    assert M.seam_check(pts, "2019-12-31", 1.0)[0]
    assert not M.seam_check(pts, "2019-12-31", 1.5)[0]
    assert not M.seam_check([], "2019-12-31", 1.0)[0]                 # 那天没有点 ⇒ 核不了 ⇒ 不写
    assert not M.seam_check(pts, "2019-12-31", None)[0]


def test_guard_refusals_stop_the_round_and_404_is_final():
    assert M.denied("Server error '503 Service Unavailable' for url 'https://pro-api.coingecko.com/...'")
    assert M.denied("breaker_open:HTTP 401 auth/plan rejected") and M.denied("Client error '429 Too Many Requests'")
    assert not M.denied("Client error '404 Not Found'") and M.gone("Client error '404 Not Found'")


def test_checkpoints_are_read_back_by_version():
    rows = [{"detail": {"v": M.VERSION, "done": {"tether": "ok", "x": "seam"}}}, {"detail": {"v": 0, "done": {"y": "ok"}}},
            {"detail": {"v": M.VERSION, "done": {"tether": "error"}}}]
    assert M.done_from(rows) == {"tether": "ok", "x": "seam"}


def test_the_deep_pull_bypasses_both_caches():
    """进程内 `_cache` 不淘汰:几百个多年序列进去,容器内存会被吃满 ⇒ 深补必须 cache=False,且 cache=False 真的不读不写。"""
    src = (ROOT / "src/data/market/coin_mcap_deepen.py").read_text(encoding="utf-8")
    assert "cache=False" in src
    dl = ast.parse((ROOT / "src/data/market/data_layer.py").read_text(encoding="utf-8"))
    fn = next(n for n in dl.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "get_cg_market_chart_range")
    assert "cache" in [a.arg for a in fn.args.args]
    body = ast.get_source_segment((ROOT / "src/data/market/data_layer.py").read_text(encoding="utf-8"), fn)
    assert "if cache:" in body and "if not cache:\n            return result" in body
