"""T-471 附:直接量 2026-10-12 的「血脉台阶」到底是多少。

T-469 / T-471 卡里写「10-12 处 NAV 台阶 +0.08208476」,并被读成「+8.2%」。
本脚本在数据库里直接核:
  ① 每条回放臂的 nav(d) − nav(d−1)×(1+ret(d)) 的自洽残差 —— 哪几天不为 0、幅度多少;
  ② 该台阶在**相对**口径下是百分之几(NAV 单位 vs 比率)—— 分母是什么;
  ③ 台阶落在哪些前向窗口里(20 / 60 天),给出窗口数与占比。
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, HERE)

from t471_spref import load_sp  # noqa: E402

SP, _ = load_sp()
STEP = "2026-10-12"
ARMS = ("core_u_replay", "core_replay", "mult_v2_replay", "mult_v2_c1_replay", "tom_pd10_replay", "tom_pd13_replay")


async def main():
    from src.data.style.header import _read_all
    out = {}
    for arm in ARMS:
        rows = await _read_all("multiplier_daily", {"select": "d,nav,ret", "arm": f"eq.{arm}", "order": "d.asc"})
        ser = [(str(r["d"])[:10], r.get("nav"), r.get("ret")) for r in rows]
        ser = [(d, float(n), (float(x) if x is not None else None)) for d, n, x in ser if n is not None]
        resid = []
        for i in range(1, len(ser)):
            d0, n0, _ = ser[i - 1]
            d1, n1, r1 = ser[i]
            if r1 is None or not n0:
                continue
            resid.append((d1, n1 - n0 * (1.0 + r1)))
        bad = [(d, round(v, 8)) for d, v in resid if abs(v) > 1e-6]
        out[arm] = {
            "n_days": len(ser),
            "self_consistency_residuals_nonzero": bad,
            "step_at_2026_10_12": next((v for d, v in bad if d == STEP), None),
        }
        # 相对口径:台阶占当天 NAV 的百分之几
        i_step = next((i for i, (d, _, _) in enumerate(ser) if d == STEP), None)
        if i_step is not None and i_step > 0:
            nav_step = ser[i_step][1]
            nav_prev = ser[i_step - 1][1]
            ret_step = ser[i_step][2]
            implied = nav_prev * (1.0 + (ret_step or 0.0))
            out[arm]["nav_at_step"] = round(nav_step, 8)
            out[arm]["nav_prev"] = round(nav_prev, 8)
            out[arm]["ret_at_step"] = ret_step
            out[arm]["nav_implied_by_ret"] = round(implied, 8)
            out[arm]["abs_step_nav_units"] = round(nav_step - implied, 8)
            out[arm]["rel_step_pct"] = round((nav_step / implied - 1.0) * 100.0, 4)
            out[arm]["rel_step_pct_of_prev_nav"] = round((nav_step - implied) / nav_prev * 100.0, 4)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
