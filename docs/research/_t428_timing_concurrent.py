"""T-428 ⑥:16 片并发读的计时(卡 ⑥ / 预注册 S4)。

跑的是生产入口 `_s642_inputs`(读 ohlcv_daily binance_hist + style_index_pit_daily majors/cap 闸门),
不新开取数路径。读一次、算一次;结果落 Mac 数据根 research/t428/timing_concurrent.json。
S4 判定线:read_s ≤ 22 s(上一轮单流 109.1 s,先验 0.8)。
"""
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.data.universe.state_book import _s642_inputs, _s642_member  # noqa: E402

OUT = Path("/Volumes/CometCloudAI/cometcloud-local/research/t428")
CUTOFF = "2026-11-22"


async def main() -> None:
    t0 = time.time()
    bars, gate = await _s642_inputs(CUTOFF)
    t1 = time.time()
    m = await asyncio.to_thread(_s642_member, bars, gate, CUTOFF)
    t2 = time.time()
    n = sum(len(v) for v in bars.values())
    res = {
        "rows": n,
        "read_s_concurrent": round(t1 - t0, 1),
        "compute_s": round(t2 - t1, 2),
        "known_to": m.get("known_to"),
        "symbols": len(bars),
        "gate_rows": len(gate),
        "cutoff": CUTOFF,
        "s4_holds": bool((t1 - t0) <= 22),
    }
    print(json.dumps(res, ensure_ascii=False))
    try:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "timing_concurrent.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
        print("written:", OUT / "timing_concurrent.json")
    except Exception as e:  # noqa: BLE001
        print("write failed:", e)


asyncio.run(main())
