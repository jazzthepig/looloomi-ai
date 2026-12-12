"""状态向量最后一天的源还没到:那天先不写,1 小时后再算(12-12;验收那一项 FAIL 的成因)。

12-12 04:05 UTC 那一轮在 12-11 的稳定币市值 / 全市场市值落库之前跑完,12-11 那行 `stable_supply_chg` / `oi_mcap`
写成空,下一轮要等 24 小时。性质:最后一天里「前一天有、今天空」的可达维 = 源未到;声明过的空维(HELD / 预留)不算。
"""
from __future__ import annotations

import src.api.main as M
from src.data.vector.market_state import DIMS, HELD_DIMS, StateVector
from src.data.vector.market_state_writer import trailing_gaps

LIVE = [k for k in DIMS if not k.startswith("_reserved") and k not in HELD_DIMS]


def _sv(d: str, missing: tuple[str, ...] = ()) -> StateVector:
    return StateVector(d, {k: (None if k in missing else 0.5) for k in LIVE})


def test_source_not_arrived_on_last_day_is_named():
    vs = [_sv("2026-12-09"), _sv("2026-12-10"), _sv("2026-12-11", ("stable_supply_chg", "oi_mcap"))]
    assert trailing_gaps(vs) == {"2026-12-11": ["stable_supply_chg", "oi_mcap"]}


def test_complete_last_day_has_no_gap_and_order_does_not_matter():
    assert trailing_gaps([_sv("2026-12-11"), _sv("2026-12-10")]) == {}
    vs = [_sv("2026-12-11", ("fng",)), _sv("2026-12-10")]
    assert trailing_gaps(vs) == {"2026-12-11": ["fng"]}


def test_declared_empty_dims_and_dims_empty_yesterday_too_are_not_gaps():
    """HELD / 预留维永远空;前一天也空的维不是「今天没到」,是另一件事(context_problems 管整段没有)。"""
    vs = [_sv("2026-12-10", ("oi_mcap",)), _sv("2026-12-11", ("oi_mcap",))]
    assert trailing_gaps(vs) == {}
    assert all(k not in LIVE for k in HELD_DIMS)
    assert trailing_gaps([_sv("2026-12-11")]) == {}


def test_loop_retries_hourly_while_awaiting_then_falls_back_to_daily():
    sleep, n = M._market_state_next_sleep(True, 0)
    assert (sleep, n) == (M._MARKET_STATE_RETRY_S, 1)
    sleeps = [sleep]
    for _ in range(M._MARKET_STATE_MAX_RETRIES):
        sleep, n = M._market_state_next_sleep(True, n)
        sleeps.append(sleep)
    assert sleeps.count(M._MARKET_STATE_RETRY_S) == M._MARKET_STATE_MAX_RETRIES
    assert sleeps[-1] == M._MARKET_STATE_INTERVAL_S and n == 0, "源停了不能每小时全量重算到永远"
    assert M._market_state_next_sleep(False, 3) == (M._MARKET_STATE_INTERVAL_S, 0)
