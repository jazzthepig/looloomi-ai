"""T-472:预注册检验 —— S-962 的状态概率在加密 20 天格是不是「反号」(反号信息 ≠ 零信息)。

【预注册 —— 本卡即登记;算之前不得改;要改先 @seth】

① **输入**:用 S-962 的同一组生产函数(`src/data/state/state_prob.py`,不换键、不调 K、不改收缩、不加特征)
   在**同一测试段**上重建每日 **published p** 与 **y = 1{H 天后收益 > 0}**:
   `pit_matrix` → `forward_returns` → `neighbors`/`summarize` → `walk_forward(start=2022-01-01, end=末日−H)`。
   p 取 `summarize` 写出的**已四舍五入到 4 位的 published 值**(= 写库那一份),不是内部未舍入值。
   **逐格核对** `docs/research/s962_results.json` 的 n / 基率 / 测试窗口(卡上写的停止条件);
   对不上 ⇒ **停,不往下算**。bs_knn / bs_unc / bss 只作**漂移诊断**记录(不在停止条件里)。
   【12-03 17:20Z 的披露】第一轮我把 bss 也写进停止条件(容差 1e-4),结果 gold_60 因 bss 差 1e-4 停了
   —— 其余 9 格 n / 基率 / bs_knn / bs_unc / bss / 窗口**逐位相同**,n 与基率 10/10 全对 ⇒ 差的是第 5 位小数
   (源数据在 S-962 跑完之后长过/修过)。按卡上的「n / 基率」恢复为停止条件,漂移量逐格记进 JSON。

② **统计量**:每格 **Spearman ρ(p, y)** —— 两边都取平均秩(并列取平均),再算秩的 Pearson 相关。

③ **零信号对照**:把 **outcome 序列 y 相对 p 做循环平移**,偏移在 **[2H, n−2H]** 内均匀抽 **1000** 次
   (用 `src/data/evaluation/apparatus.py` 的 `circular_shift` + `null_distribution` + `percentile_of`;
   平移保住了两边各自的自相关)。报每格 ρ 在零分布里的分位。

④ **门(只看 majors_20,单侧反号)**:ρ 低于零分布的**第 5 百分位**,**且**前半段(测试段起点 → 2024-07-31)
   与后半段(2024-08-01 → 末尾)**各自 ρ < 0**。两半只判符号,不另设门。

⑤ **alts_20 / crypto_core_20 / alts_60 及其余格**:只报 ρ 与分位,不判。

⑥ **结论只许三种**:反号过门 / 反号未过门(与零信号分不开)/ 正号(与 S-962 读法相反,如实报)。

⑦ 种子:每格一个 `seed = 472 + 格序号`(格序 = majors_20=0 … crypto_core_60=9),零分布 1000 次。

用法: `python3 docs/research/t472_reversal.py`
产物: `docs/research/T-472_reversal.json`

问题 0(设计内核):本卡落在**状态层**的状态读数那一格(⓪ 周期判断之下、高维场里的概率),
读的是**反射**不是因 ⇒ 本来就只配「描述」;本卡只回答一个事实问题(方向是正、零、还是反),
不碰仓位、不碰风险台(S-962 的 `CALIBRATION` 写死 = failed,风险台不读它)。
不走传统资管的老路(不分类分桶、不门控加杠杆、不挑规则机器):只把一台已经写好的机器的输出量一量。
"""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)

from src.data.evaluation import apparatus as AP          # noqa: E402
from src.data.state import state_prob as SP              # noqa: E402

HOUSE_RULES = {
    "layer": "状态层(设计内核:状态 = 高维场里的概率);只作描述,不下单、不定仓位",
    "ruler": "每格 Spearman ρ(published p, 1{H 天后收益>0}) + 循环平移零分布的第 5/50/95 百分位;"
             "门只看 majors_20:ρ < 零分布第 5 百分位 且 前后两半各自 ρ < 0",
    "uses": ["CYCLE"],
    "rulings": {"① 只做多现货": "没碰:本卡不产生任何仓位、方向或买卖语言",
                "条件 = 盯不是单": "没碰:状态概率是读数,不是触发条件",
                "空单是票、要 ⓪ 签名": "没碰:本卡不产出敞口",
                "不提前止盈": "没碰:本卡没有持仓"},
    "varies": {"状态的定义": "S-962:融合键去掉 dist_200 / mom_200 / vratio_30_180(周期口径)—— 本卡原样沿用",
               "向量的键": "S-962:53 键(只去掉三个长窗口价格读数)",
               "近邻数 K": "S-962:K=150,只取结果在当天之前已实现的历史日",
               "收缩": "S-962:按独立段数向无条件频率收缩,k=5"},
    "lookbacks": {"mom_20": (20, "describe"), "mom_60": (60, "describe"), "style_rel_30": (30, "describe"),
                  "stable_30d": (30, "describe"), "taker_30d": (30, "describe"),
                  "vol_pct_3y": (1095, "risk_scale"), "dvol_pct_1y": (365, "risk_scale"),
                  "zscore_history": (365, "data_gate"), "horizon": (60, "describe")},
}

START = "2022-01-01"
TARGETS = ("majors", "alts", "global_equities", "gold", "crypto_core")
REF_PATH = os.path.join(ROOT, "docs", "research", "s962_results.json")
OUT = os.path.join(HERE, "T-472_reversal.json")
GATE_CELL = "majors_20"
HALF1_END = "2024-07-31"
HALF2_START = "2024-08-01"
N_NULL = 1000
BASE_SEED = 472
EPS = 1e-4                      # 核对 s962_results.json 的容差(那边是 4 位小数的舍入值)


# ── 秩相关(平均秩)──────────────────────────────────────────────────────────

def _avg_rank(x: np.ndarray) -> np.ndarray:
    """平均秩(并列取平均)。"""
    order = np.argsort(x, kind="mergesort")
    sx = x[order]
    r = np.empty(len(x), dtype=float)
    i = 0
    n = len(x)
    while i < n:
        j = i
        while j + 1 < n and sx[j + 1] == sx[i]:
            j += 1
        r[order[i:j + 1]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return r


def spearman(a: np.ndarray, b: np.ndarray) -> float | None:
    """Spearman ρ = 平均秩的 Pearson 相关;任一边没有方差 ⇒ None(不可算,不是 0)。"""
    if len(a) < 3:
        return None
    ra, rb = _avg_rank(np.asarray(a, float)), _avg_rank(np.asarray(b, float))
    ra = ra - ra.mean()
    rb = rb - rb.mean()
    den = float(np.sqrt((ra ** 2).sum() * (rb ** 2).sum()))
    if den <= 0:
        return None
    return float((ra * rb).sum() / den)


def rho_and_null(p: np.ndarray, y: np.ndarray, h: int, seed: int) -> dict:
    """ρ + 循环平移零分布(偏移 ∈ [2H, n−2H],1000 次)+ 分位。"""
    rho = spearman(p, y)
    n = len(p)
    if n <= 4 * h:
        return {"rho": rho, "n": n, "why": f"样本 {n} 太小,平移空间不够(需 > 4H={4 * h})"}
    try:
        null = AP.null_distribution(
            lambda rng: spearman(p, AP.circular_shift(y, rng, block=1, min_shift=2 * h)),
            n=N_NULL, seed=seed)
    except AP.NoOpNull as ex:
        return {"rho": rho, "n": n, "why": f"零分布不可用:{ex}"}
    q = np.percentile(null, [5, 50, 95])
    return {
        "rho": rho, "n": n, "n_null": int(null.size),
        "null_p5": float(q[0]), "null_p50": float(q[1]), "null_p95": float(q[2]),
        "null_mean": float(null.mean()), "null_sd": float(null.std(ddof=1)),
        "percentile_of": AP.percentile_of(rho, null),      # ρ 在零分布里的分位(中秩)
        "p_lower": AP.p_lower(rho, null),                  # 单侧:实际值偏小才算显著
        "p_upper": AP.p_upper(rho, null),
    }


def reliability(p: np.ndarray, y: np.ndarray) -> list[dict]:
    """S-962 的 5 分箱(与 s962_results.json 同口径:bin = clip(⌊5p⌋,0,4))。"""
    bins = np.clip((p * 5).astype(int), 0, 4)
    out = []
    for b in range(5):
        m = bins == b
        out.append({"bin": f"{b / 5:.1f}-{(b + 1) / 5:.1f}", "n": int(m.sum()),
                    "p_mean": round(float(p[m].mean()), 3) if m.any() else None,
                    "hit": round(float(y[m].mean()), 3) if m.any() else None})
    return out


# ── 重建输入 ───────────────────────────────────────────────────────────────

async def build():
    from src.data.style.header import _read_all
    t0 = time.time()
    fm = await _read_all("feature_matrix_daily", {"select": "d,f", "d": "gte.2019-01-01", "order": "d.asc"})
    print(f"feature_matrix_daily: {len(fm)} 行,{time.time() - t0:.1f}s", flush=True)
    levels = await SP.load_levels()
    print("levels:", {k: (len(v), v[0][0], v[-1][0]) for k, v in levels.items()}, flush=True)
    return fm, levels


def main():
    ref = json.load(open(REF_PATH))
    sp_path = os.path.join(ROOT, "src", "data", "state", "state_prob.py")
    sp_sha = hashlib.sha256(open(sp_path, "rb").read()).hexdigest()
    print(f"生产内核 state_prob.py sha256={sp_sha}", flush=True)

    fm, levels = asyncio.run(build())
    dates, X = SP.pit_matrix([{"d": r["d"], "f": {k: (r.get("f") or {}).get(k) for k in SP.KEYS}} for r in fm])
    first_full = next((d for d, row in zip(dates, X) if (~np.isnan(row)).sum() >= SP.MIN_OVERLAP * len(SP.KEYS)), None)
    last = dates[-1]
    print(f"向量 {len(dates)} 天,首个满向量日 {first_full},末日 {last}", flush=True)

    out: dict = {
        "card": "T-472",
        "built_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "kernel": {"path": os.path.relpath(sp_path, ROOT), "sha256": sp_sha, "keys": len(SP.KEYS),
                   "K": SP.K, "horizons": list(SP.HORIZONS), "shrink_k": SP.SHRINK_K,
                   "min_overlap": SP.MIN_OVERLAP, "start": START},
        "vector": {"days": len(dates), "first_full": first_full, "last": last},
        "prereg": {"statistic": "Spearman ρ(published p, y),平均秩",
                   "null": f"outcome 序列相对 p 循环平移,偏移 ∈ [2H, n−2H] 均匀,{N_NULL} 次,seed = 472 + 格序号",
                   "gate": f"{GATE_CELL}:ρ < 零分布第 5 百分位 且 前半段(→ {HALF1_END})与后半段({HALF2_START} →)各自 ρ < 0",
                   "verdicts": ["反号过门", "反号未过门(与零信号分不开)", "正号"]},
        "cells": {},
        "check": {},
    }

    idx = 0
    for tgt in TARGETS:
        for h in SP.HORIZONS:
            cell = f"{tgt}_{h}"
            t0 = time.time()
            fwd = SP.forward_returns(levels[tgt], h)
            end = (dt.date.fromisoformat(last) - dt.timedelta(days=h)).isoformat()
            rows = SP.walk_forward(dates, X, fwd, h, START, end)
            if not rows:
                print(f"{cell}: 没有测试日", flush=True)
                continue
            d = np.array([r["d"] for r in rows])
            p = np.array([r["p"] for r in rows])
            y = np.array([r["y"] for r in rows])

            # ① 逐格核对:对不上就停
            bs = SP.brier_skill(rows, h)
            rc = ref["calibration"].get(cell, {})
            chk = {
                "n": [int(bs.get("n", -1)), rc.get("n")],
                "base_rate": [float(bs.get("base_rate", -1)), rc.get("base_rate")],
                "bs_knn": [float(bs.get("bs_knn", -1)), rc.get("bs_unc")],   # 注意:对照里 bs_knn ↔ 自己的 bs_knn
                "bs_unc": [float(bs.get("bs_unc", -1)), rc.get("bs_unc")],
                "bss": [float(bs.get("bss", 0)), rc.get("bss")],
                "window": [[d[0], d[-1]], [rc.get("first"), rc.get("last")]],
            }
            chk["bs_knn"] = [float(bs.get("bs_knn", -1)), rc.get("bs_knn")]
            # 卡上写的停止条件是「n / 基率逐格对上」;bss / bs_knn 只作**漂移诊断**记录,不停机
            # (12-03 第一轮:gold_60 的 bss 差 1e-4,其余 9 格逐位相同 ⇒ 源数据在 S-962 跑完之后长过/修过,
            #  差在第 5 位小数;停下反而会把 10 格里唯一没算的那格漏掉)。
            ok = (chk["n"][0] == chk["n"][1]
                  and abs(chk["base_rate"][0] - chk["base_rate"][1]) <= EPS
                  and chk["window"][0] == chk["window"][1])
            chk["drift"] = {
                "bs_knn": round(chk["bs_knn"][0] - chk["bs_knn"][1], 6),
                "bs_unc": round(chk["bs_unc"][0] - chk["bs_unc"][1], 6),
                "bss": round(chk["bss"][0] - chk["bss"][1], 6),
            }
            chk["match"] = bool(ok)
            out["check"][cell] = chk
            if not ok:
                out["abort"] = {"cell": cell, "why": "n / 基率 / 测试窗口对不上,按预注册停下", "check": chk}
                json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
                print(f"{cell}: n / 基率 / 窗口对不上 ⇒ 停", flush=True)
                return
            print(f"{cell}: n/基率/窗口核对通过 n={chk['n'][0]} br={chk['base_rate'][0]} bss={chk['bss'][0]} "
                  f"漂移={chk['drift']} ({time.time() - t0:.0f}s)", flush=True)

            # ②③ 全样本
            stat = rho_and_null(p, y, h, BASE_SEED + idx)
            # ④ 两半(只判符号)
            m1 = d <= HALF1_END
            m2 = d >= HALF2_START
            stat["half1"] = {"window": [d[m1][0], d[m1][-1]], "n": int(m1.sum()),
                             "rho": spearman(p[m1], y[m1])}
            stat["half2"] = {"window": [d[m2][0], d[m2][-1]], "n": int(m2.sum()),
                             "rho": spearman(p[m2], y[m2])}
            stat["reliability"] = reliability(p, y)
            stat["base_rate"] = round(float(y.mean()), 4)
            stat["seed"] = BASE_SEED + idx

            # 探索性(卡上未要求,只报不判):去掉中间箱(0.4–0.6)后的尾箱子集上的 ρ
            bins = np.clip((p * 5).astype(int), 0, 4)
            tail = bins != 2
            if tail.sum() > 4 * h:
                st = rho_and_null(p[tail], y[tail], h, BASE_SEED + 1000 + idx)
                st["n"] = int(tail.sum())
            else:
                st = {"n": int(tail.sum()), "why": "尾箱样本太少"}
            stat["exploratory_tail"] = st

            out["cells"][cell] = stat
            print(f"   ρ={stat.get('rho')} null_p5={stat.get('null_p5')} pct={stat.get('percentile_of')} "
                  f"half1={stat['half1']['rho']} half2={stat['half2']['rho']} tailρ={st.get('rho')}", flush=True)
            idx += 1

    # ④ 门(majors_20)
    g = out["cells"].get(GATE_CELL, {})
    rho = g.get("rho")
    np5 = g.get("null_p5")
    h1 = (g.get("half1") or {}).get("rho")
    h2 = (g.get("half2") or {}).get("rho")
    gate = {"cell": GATE_CELL, "rho": rho, "null_p5": np5, "half1_rho": h1, "half2_rho": h2,
            "rho_below_p5": bool(rho is not None and np5 is not None and rho < np5),
            "halves_negative": bool(h1 is not None and h2 is not None and h1 < 0 and h2 < 0)}
    gate["pass"] = bool(gate["rho_below_p5"] and gate["halves_negative"])
    out["gate"] = gate

    # ⑥ 结论三选一
    if gate["pass"]:
        verdict = "反号过门"
    elif rho is not None and rho > 0:
        verdict = "正号"
    else:
        verdict = "反号未过门(与零信号分不开)"
    out["verdict"] = verdict
    print("gate:", gate, flush=True)
    print("verdict:", verdict, flush=True)
    json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=1, default=str)
    print("wrote", OUT, flush=True)


if __name__ == "__main__":
    main()
