"""S-965:现货 BTC ETF 净流入是「因」还是「影」—— 对 BTC 与 ① 之后 30 天(口径与门见台账 S-965,先登记后计算)。

数据(私有,取数口径写在文件里):~/Projects/looloomi-private/research_data/s965_weekly.json
—— 每个周一 t:28 / 7 天净流入(可得日 ∈ 窗口,百万美元)、BTC 市值 / 价格(t、t ± 30)、① 回放 core_u_replay(t、t + 30)。

用法(仓库根目录):
    python3 docs/research/s965_etf_flows.py --selftest
    python3 docs/research/s965_etf_flows.py --from-json ~/Projects/looloomi-private/research_data/s965_weekly.json
"""
from __future__ import annotations

import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from src.data.evaluation.apparatus import block_permute, null_distribution, p_upper  # noqa: E402

HOUSE_RULES = {
    "layer": "⓪ 案卷的流动性维(描述输入);任何敞口用途另立编号",
    "ruler": "Spearman(4 周净流入 / BTC 市值, BTC 之后 30 天对数收益),8 周块置换;残差版检验因不是影",
    "uses": ["CYCLE"],
    "rulings": {"① 只做多现货": "没碰:只量一个读数和之后收益的关系,不下单、不定仓位",
                "条件 = 盯不是单": "没碰:过了也只进案卷作描述",
                "空单是票、要 ⓪ 签名": "没碰",
                "不提前止盈": "没碰"},
    "varies": {"读的因": "S-965:现货 ETF 申赎(S-738 国库净买入 ❌ 之后的第二个原因层因子)"},
    "lookbacks": {"flow_28d": (28, "describe"), "flow_7d": (7, "describe"), "past_ret_30d": (30, "describe"),
                  "horizon": (30, "describe")},
}

OUT = "docs/research/s965_results.json"
SEED, N_PERM, BLOCK = 965, 1000, 8
HALF = "2025-07-01"


def _rank(x: np.ndarray) -> np.ndarray:
    o = np.argsort(x, kind="mergesort")
    r = np.empty(len(x))
    r[o] = np.arange(len(x))
    # 平均名次处理并列
    vals = x[o]
    i = 0
    while i < len(x):
        j = i
        while j + 1 < len(x) and vals[j + 1] == vals[i]:
            j += 1
        if j > i:
            r[o[i:j + 1]] = (i + j) / 2
        i = j + 1
    return r


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    ra, rb = _rank(a), _rank(b)
    return float(np.corrcoef(ra, rb)[0, 1])


def perm_p(sig: np.ndarray, tgt: np.ndarray, seed: int = SEED) -> dict:
    actual = spearman(sig, tgt)
    null = null_distribution(lambda rng: spearman(block_permute(sig, BLOCK, rng).astype(float), tgt), N_PERM, seed, actual)
    return {"rho": round(actual, 4), "p_upper": round(float(p_upper(actual, null)), 4), "n": int(len(sig))}


def run(path: str) -> dict:
    d = json.load(open(os.path.expanduser(path)))
    t = np.array(d["t"])
    f28 = np.array(d["f28"], float) / (np.array(d["mcap_bn"], float) * 1e3)          # 百万美元 / 百万美元
    f7 = np.array(d["f7"], float) / (np.array(d["mcap_bn"], float) * 1e3)
    p0, p30, pm30 = (np.array(d[k], float) for k in ("p0", "p30", "pm30"))
    c0, c30 = np.array(d["c0"], float), np.array(d["c30"], float)
    r = np.log(p30 / p0)
    past = np.log(p0 / pm30)
    rc = np.log(c30 / c0)
    beta = np.polyfit(past, f28, 1)
    resid = f28 - np.polyval(beta, past)
    first = t < HALF
    out = {"n_mondays": int(len(t)), "window": [str(t[0]), str(t[-1])],
           "a_main": perm_p(f28, r),
           "b_resid": perm_p(resid, r, SEED + 1),
           "c_halves": {"first": round(spearman(f28[first], r[first]), 4), "second": round(spearman(f28[~first], r[~first]), 4),
                        "n": [int(first.sum()), int((~first).sum())]},
           "d_lag": "退化:可得日 = 交易日 + 1,周一当天不会有新的流入,再晚一天的窗口与原窗口逐周相同 —— 这一条恒过、不提供信息",
           "report_only": {"reflexivity_rho_past30_vs_flow": round(spearman(past, f28), 4),
                           "flow7_rho": perm_p(f7, r, SEED + 2),
                           "core_rho": perm_p(f28, rc, SEED + 3),
                           "median_fwd_when_inflow": round(float(np.median(r[f28 > 0])), 4),
                           "median_fwd_when_outflow": round(float(np.median(r[f28 <= 0])), 4),
                           "n_inflow_outflow": [int((f28 > 0).sum()), int((f28 <= 0).sum())],
                           "resid_beta_on_past30": [round(float(beta[0]), 6), round(float(beta[1]), 6)]}}
    a, b, c = out["a_main"], out["b_resid"], out["c_halves"]
    out["gate"] = {"a": a["rho"] >= 0.10 and a["p_upper"] < 0.05, "b": b["rho"] >= 0.08 and b["p_upper"] < 0.10,
                   "c": c["first"] > 0 and c["second"] > 0, "d": True}
    out["gate"]["pass"] = all(out["gate"][k] for k in "abcd")
    return out


def selftest() -> None:
    rng = np.random.default_rng(1)
    n = 140
    x = rng.normal(size=n)
    y = 0.6 * x + rng.normal(size=n) * 0.5
    assert spearman(x, y) > 0.5 and abs(spearman(x, rng.normal(size=n))) < 0.3
    assert abs(spearman(np.array([1, 2, 2, 3.0]), np.array([1, 2, 2, 3.0])) - 1) < 1e-12
    res = perm_p(x, y)
    assert res["p_upper"] < 0.01
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    elif "--from-json" in sys.argv:
        res = run(sys.argv[sys.argv.index("--from-json") + 1])
        json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1)
        print(json.dumps(res, ensure_ascii=False, indent=1))
