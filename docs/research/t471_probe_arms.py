"""T-471 附:multiplier_daily / cis_tilt_daily 里所有 *_replay 臂在 2026-10-12 的跳变。

T-469 说「mult_v2_replay / core_u_replay 在 2026-10-12 有一次 +8.2% 的血脉台阶」——
本脚本把每条臂在 10-12 的日跳变都量出来,看 +8.2% 落在哪条臂上。
"""
from __future__ import annotations

import asyncio
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

from t471_spref import load_sp  # noqa: E402

SP, _ = load_sp()
STEP = "2026-10-12"


async def main():
    from src.data.style.header import _read_all
    out = {}
    for table in ("multiplier_daily", "cis_tilt_daily"):
        arms = sorted({r["arm"] for r in await _read_all(table, {"select": "arm", "order": "arm.asc"})})
        per_arm = {}
        for arm in arms:
            rows = await _read_all(table, {"select": "d,nav", "arm": f"eq.{arm}",
                                           "d": "gte.2026-09-25", "d": "lte.2026-10-25", "order": "d.asc"})
            ser = [(r["d"], float(r["nav"])) for r in rows if r.get("nav") is not None]
            jumps = {}
            for i in range(1, len(ser)):
                if ser[i - 1][1]:
                    jumps[ser[i][0]] = round(ser[i][1] / ser[i - 1][1] - 1.0, 5)
            at = jumps.get(STEP)
            big = sorted(jumps.items(), key=lambda kv: -abs(kv[1]))[:3]
            per_arm[arm] = {"n": len(ser), "jump_at_step": at, "top3_jumps": big,
                            "nav_at_step": next((v for d, v in ser if d == STEP), None)}
        out[table] = per_arm
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
