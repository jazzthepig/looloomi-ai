"""S-962:状态 = 相似态概率 —— 校准(整体交易升级第 2 步;口径与门见台账 S-962,先登记后计算)。

逐日滚动,每个测试日只用当时可知的信息(状态向量按时点标准化;近邻只取结果已实现的日子)给 P(H 天后 > 0),
对照同日的无条件频率,算 Brier 技巧分与 H 天块自助 90% 区间。生产内核 = `src/data/state/state_prob.py`(同一组函数)。

用法(仓库根目录):
    python3 docs/research/s962_state_prob_calibration.py --selftest
    python3 docs/research/s962_state_prob_calibration.py --from-json ~/Projects/looloomi-private/research_data/s962_feature_matrix.json
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from src.data.state import state_prob as SP  # noqa: E402

HOUSE_RULES = {
    "layer": "状态层(设计内核:状态 = 高维场里的概率);供决策记录与风险台读",
    "ruler": "P(H 天后 > 0) 的 Brier 技巧分(对无条件频率),H 天块自助 90% 区间;过 = 大币 20 天与 60 天的区间下界都 > 0",
    "uses": ["CYCLE"],
    "rulings": {"① 只做多现货": "没碰:只给状态概率,不下单、不定仓位",
                "条件 = 盯不是单": "没碰:概率是读数,不是触发",
                "空单是票、要 ⓪ 签名": "没碰",
                "不提前止盈": "没碰"},
    "varies": {"状态的定义": "S-962:手切的格子(200 日线上下 × 波动)→ 融合向量的 150 个相似历史日",
               "向量的键": "S-962:融合键去掉 dist_200 / mom_200 / vratio_30_180(周期口径)"},
    "lookbacks": {"mom_20": (20, "describe"), "mom_60": (60, "describe"), "style_rel_30": (30, "describe"),
                  "stable_30d": (30, "describe"), "vol_pct_3y": (1095, "risk_scale"), "dvol_pct_1y": (365, "risk_scale"),
                  "zscore_history": (365, "data_gate"), "horizon": (60, "describe")},
}

OUT = "docs/research/s962_results.json"
START = "2022-01-01"
TARGETS = ("majors", "alts", "global_equities", "gold", "crypto_core")


def run(path: str) -> dict:
    data = json.load(open(os.path.expanduser(path)))
    dates, X = SP.pit_matrix([{"d": r["d"], "f": {k: r["f"].get(k) for k in SP.KEYS}} for r in data["rows"]])
    t = data["targets"]
    levels = {"majors": t["majors"], "alts": t["alts"], "global_equities": t["ACWI"], "gold": t["XAUUSD"],
              "crypto_core": t["core_u_replay"], "multiplier_c1": t["mult_v2_c1_replay"],
              "tom_overlay_10": t["tom_pd10_replay"], "cis_tilt": t["cis_a1_u_replay"]}
    levels = {k: [(d, float(v)) for d, v in s] for k, s in levels.items()}
    last = dates[-1]
    out = {"keys": len(SP.KEYS), "vector_days": len(dates), "first_full_vector": next(
        (d for d, row in zip(dates, X) if (~np.isnan(row)).sum() >= SP.MIN_OVERLAP * len(SP.KEYS)), None), "calibration": {}}
    import datetime as dt
    for tgt in TARGETS:
        for h in SP.HORIZONS:
            fwd = SP.forward_returns(levels[tgt], h)
            end = (dt.date.fromisoformat(last) - dt.timedelta(days=h)).isoformat()
            rows = SP.walk_forward(dates, X, fwd, h, START, end)
            out["calibration"][f"{tgt}_{h}"] = {**SP.brier_skill(rows, h), "first": rows[0]["d"] if rows else None,
                                                "last": rows[-1]["d"] if rows else None}
            if rows:
                p = np.array([r["p"] for r in rows]); y = np.array([r["y"] for r in rows])
                bins = np.clip((p * 5).astype(int), 0, 4)
                out["calibration"][f"{tgt}_{h}"]["reliability"] = [
                    {"bin": f"{b/5:.1f}-{(b+1)/5:.1f}", "n": int((bins == b).sum()),
                     "p_mean": round(float(p[bins == b].mean()), 3) if (bins == b).any() else None,
                     "hit": round(float(y[bins == b].mean()), 3) if (bins == b).any() else None} for b in range(5)]
    g20, g60 = out["calibration"]["majors_20"], out["calibration"]["majors_60"]
    out["gate"] = {"majors_20_lo_gt_0": bool(g20.get("bss_ci90", [0])[0] > 0),
                   "majors_60_lo_gt_0": bool(g60.get("bss_ci90", [0])[0] > 0)}
    out["gate"]["pass"] = out["gate"]["majors_20_lo_gt_0"] and out["gate"]["majors_60_lo_gt_0"]
    out["today"] = SP.state_rows(last, dates, X, levels)
    return out


def selftest() -> None:
    rows = [{"d": f"2020-{m:02d}-{dd:02d}", "f": {k: float(i % 7 + (j % 3)) for j, k in enumerate(SP.KEYS)}}
            for i, (m, dd) in enumerate([(mm, x) for mm in range(1, 13) for x in range(1, 29)])]
    dates, X = SP.pit_matrix(rows, min_hist=30)
    assert np.isnan(X[:30]).all() and not np.isnan(X[40]).all()          # 前 30 天没有历史 ⇒ 读不到
    lv = [(d, 100.0 * (1.01 ** i)) for i, d in enumerate(dates)]
    f = SP.forward_returns(lv, 20)
    assert all(v > 0 for v in f.values())
    nb = SP.neighbors(dates, X, dates[-1], f, 20, k=50)
    assert not nb.get("why") and all(x <= dates[-1] for x in nb["near"])
    import datetime as dt
    cutoff = (dt.date.fromisoformat(dates[-1]) - dt.timedelta(days=20)).isoformat()
    assert max(nb["near"]) <= cutoff                                      # 只取结果已实现的
    s = SP.summarize(nb["near"], nb["eligible"], f, 20)
    assert s["p_pos"] == 1.0 and s["p_unc"] == 1.0
    assert abs(SP.shrink(1.0, 3, 0.5) - (3 + 2.5) / 8) < 1e-12
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--from-json" in sys.argv:
        res = run(sys.argv[sys.argv.index("--from-json") + 1])
        json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
        print(json.dumps({k: v for k, v in res.items() if k != "today"}, ensure_ascii=False, indent=1, default=str)[:6000])
