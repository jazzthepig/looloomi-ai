"""T-471:独立重算 S-962 的状态概率校准(台账 S-962 复核;不改 src/)。

从 lane 可读表重建输入(feature_matrix_daily / style_index_pit_daily / ohlcv_daily /
multiplier_daily / cis_tilt_daily),调用生产内核 src/data/state/state_prob.py 的同一组函数,
重算每个标的 × 每个期限的 Brier 技巧分与 90% 区间,并与 docs/research/s962_results.json 逐格对照。

用法: python3 docs/research/t471_rebuild.py
产物: docs/research/t471_rebuild.json
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from t471_spref import load_sp  # noqa: E402

SP, SP_SHA = load_sp()
print(f"生产内核 state_prob.py sha256={SP_SHA}", flush=True)

REF_PATH = os.environ.get("T471_REF", os.path.expanduser("~/Projects/looloomi-ai/docs/research/s962_results.json"))
REF = json.load(open(REF_PATH))
OUT = os.path.join(HERE, "t471_rebuild.json")
START = "2022-01-01"
TARGETS = ("majors", "alts", "global_equities", "gold", "crypto_core")


async def build():
    from src.data.style.header import _read_all
    t0 = time.time()
    fm = await _read_all("feature_matrix_daily", {"select": "d,f", "d": "gte.2019-01-01", "order": "d.asc"})
    print(f"feature_matrix_daily: {len(fm)} rows, {time.time() - t0:.1f}s", flush=True)
    levels = await SP.load_levels()
    print("levels:", {k: (len(v), v[0][0], v[-1][0]) for k, v in levels.items()}, flush=True)
    return fm, levels


def main():
    fm, levels = asyncio.run(build())
    dates, X = SP.pit_matrix([{"d": r["d"], "f": {k: (r.get("f") or {}).get(k) for k in SP.KEYS}} for r in fm])
    print(f"vector: {len(dates)} days, first_full={next((d for d, row in zip(dates, X) if (~np.isnan(row)).sum() >= SP.MIN_OVERLAP * len(SP.KEYS)), None)}", flush=True)
    last = dates[-1]
    out = {
        "built_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "state_prob_sha256": SP_SHA,
        "ref_path": REF_PATH,
        "keys": len(SP.KEYS),
        "vector_days": len(dates),
        "first_full_vector": next((d for d, row in zip(dates, X) if (~np.isnan(row)).sum() >= SP.MIN_OVERLAP * len(SP.KEYS)), None),
        "last_vector_date": last,
        "level_span": {k: [v[0][0], v[-1][0], len(v)] for k, v in levels.items()},
        "calibration": {},
        "vs_ref": {},
    }
    for tgt in TARGETS:
        for h in SP.HORIZONS:
            t0 = time.time()
            fwd = SP.forward_returns(levels[tgt], h)
            end = (dt.date.fromisoformat(last) - dt.timedelta(days=h)).isoformat()
            rows = SP.walk_forward(dates, X, fwd, h, START, end)
            cell = {**SP.brier_skill(rows, h),
                    "first": rows[0]["d"] if rows else None,
                    "last": rows[-1]["d"] if rows else None}
            out["calibration"][f"{tgt}_{h}"] = cell
            ref = REF["calibration"].get(f"{tgt}_{h}", {})
            out["vs_ref"][f"{tgt}_{h}"] = {
                "n": [cell.get("n"), ref.get("n")],
                "bss": [cell.get("bss"), ref.get("bss")],
                "bss_delta": round(float(cell.get("bss", 0)) - float(ref.get("bss", 0)), 6),
                "ci90": [cell.get("bss_ci90"), ref.get("bss_ci90")],
                "base_rate": [cell.get("base_rate"), ref.get("base_rate")],
                "bs_knn": [cell.get("bs_knn"), ref.get("bs_knn")],
                "bs_unc": [cell.get("bs_unc"), ref.get("bs_unc")],
                "window": [[cell.get("first"), cell.get("last")], [ref.get("first"), ref.get("last")]],
                "secs": round(time.time() - t0, 1),
            }
            print(f"{tgt}_{h}: bss={cell.get('bss')} (ref {ref.get('bss')})  n={cell.get('n')} (ref {ref.get('n')})  {time.time()-t0:.0f}s", flush=True)
    g20 = out["calibration"]["majors_20"]
    g60 = out["calibration"]["majors_60"]
    out["gate"] = {"majors_20_lo_gt_0": bool(g20.get("bss_ci90", [0])[0] > 0),
                   "majors_60_lo_gt_0": bool(g60.get("bss_ci90", [0])[0] > 0)}
    out["gate"]["pass"] = out["gate"]["majors_20_lo_gt_0"] and out["gate"]["majors_60_lo_gt_0"]
    out["ref_gate"] = REF.get("gate")
    out["today"] = SP.state_rows(last, dates, X, levels)
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print("gate:", out["gate"], " ref:", out["ref_gate"], flush=True)
    print("wrote", OUT, flush=True)


if __name__ == "__main__":
    main()
