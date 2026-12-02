"""S-961(Jazz 12-02「整体升级」):名册里写着「不合口径」的书不能是 paper —— 记录照记、不进配置。

不合的口径 = 12-01 周期口径(200 日线只许挡 / 减;机会回看 ≤ 60 天)与 0c(③ 层不门控加杠杆)。以后谁把「200 日线上 ⇒ 加」
「线上不许减」或 ③ 层的 1.3 倍重新放回名册当候选,这里先红。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data.accounting.registry import BOOKS  # noqa: E402


def test_books_that_break_the_cycle_ruling_are_not_candidates():
    bad = [b.id for b in BOOKS if b.cycle and b.status == "paper"]
    assert not bad, f"这些书写着不合口径却还是 paper(会进 L3 配置):{bad}"


def test_the_known_breakers_are_marked_and_their_compliant_versions_are_registered():
    by = {b.id: b for b in BOOKS}
    for bid in ("multiplier", "multiplier_v1", "q_slow", "q_overlay", "tom_overlay", "beta_plus_w", "beta_plus_m"):
        assert by[bid].cycle and by[bid].status == "retired_by_design", bid
    pairs = {"multiplier_c1": "mult_v2_c1", "tom_overlay_10": "tom_pd10", "q_overlay_c1": "q_v2_c1",
             "beta_plus_60w": "momentum_60d_w", "beta_plus_60m": "momentum_60d_m"}
    for bid, arm in pairs.items():
        assert by[bid].arm == arm and by[bid].status == "paper" and not by[bid].cycle, bid


def test_no_registered_arm_is_capped_above_one_at_the_strategy_layer():
    """0c:③ / ⓠ 层的候选都封顶 1.0(杠杆只在组合层)。"""
    from src.data.signals import multiplier as mx
    assert mx.CAP_C1 == 1.0
    capped = {"mult_v2_c1", "tom_pd10", "q_v2_c1"}
    live = {b.arm for b in BOOKS if b.status == "paper" and b.layer in ("③", "ⓠ")}
    assert live <= capped, f"③ / ⓠ 层还在候选里的臂:{sorted(live - capped)}"
