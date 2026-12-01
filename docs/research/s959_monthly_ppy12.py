"""T-466:S-959 的 World50 **月频**臂按 `periods_per_year=12` 重算(T-465 复核第 ② 条)。

背景(T-465 复核,lane-b 只读):S-959 的 World50 三臂是**月度**序列(每月末一个观测),但成绩单沿用了
`cycle_report.report` 的日频默认 `periods_per_year=365` ⇒ 配对块自助用了块长 20 **个月**、当期只有
45 个月 ⇒ 有效块 ≈ 2.25 个 ⇒ 「分不开」与「显著更差」两个读数都站不住(年化还按 365 ⇒ MDE/年 被放大
30 倍)。T-465 §需要@seth 第 2 条:重算授权由 T-466 这张卡给。

这张卡**只换成绩单口径**:World50 三臂(P 生产 6 / 12 个月季调、U 1 / 2 个月月调、R 反转对照)全部由
`s959_tilt_60d` 的原函数产出 —— **核一字不改**(不重取数、不加变体、不改一行业务逻辑);只把成绩单换成
`cycle_report.report(arms, base='P', hold='HOLD', periods_per_year=12)` + `gate(rep, 'U')`,并与日频块长
那版并排(只报)。有效块数 = 当期月数 / 块长;< 8 ⇒ 照写「不可读」(不改块长、不换检验)。

「核一字不改」的两道证据(都写进结果 JSON):
1. 两版(periods_per_year=365 / 12)的臂**逐点相同** —— 换口径只动成绩单,没动臂;
2. 日频版**逐位复现已交付的** `docs/research/s959_results.json`(T-463 交付件)—— 证明这次重算没动
   S-959 已经算过的数。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from typing import Any, Optional

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from src.data.evaluation import cycle_report as CR  # noqa: E402
from src.data.evaluation.apparatus import ab_test  # noqa: E402
import s959_tilt_60d as S959  # noqa: E402

HOUSE_RULES = {
    "layer": "pod:② 层 World50 的一个倾斜(等权 × 动量分)—— 在名册里,不是 ⓪ 的判断;"
             "这张卡只重算它的成绩单口径(块长 / 年化),不新增任何 pod",
    "ruler": "cycle_report 成绩单(全窗口 / 2023 起当期 / S-951 事件段;对生产版与对持有①的 ln 超额、"
             "回本时间、配对块自助)+ 年化换手",
    "uses": ["CYCLE"],
    "rulings": {
        "① 只做多现货": "碰到但不改:World50 的 tilt_weights 都是正权重 —— 这张卡只重算成绩单口径,不改多空方向",
        "条件 = 盯不是单": "碰到 ⇒ 回放里信号 = 建仓(只为与生产同尺比);前向换规则要 Jazz 点头,⓪ 仍是动手的那一层",
        "空单是票、要 ⓪ 签名": "没碰:这条腿只做多,没有空头",
        "不提前止盈": "没碰:这条腿没有出场 / 止盈规则(只重设权重)",
    },
    "varies": {
        "World50 A/B 口径": "S-959:臂、调度、成本、成员规则全部不动;只把成绩单的 periods_per_year 从 365(日频默认)"
                            "换成 12(月频)⇒ 配对块自助的块长 20 个月 → 3 个月(这是 T-465 复核第 ② 条的重算授权)",
        "被测基线 P 的长回看": "S-959:P 仍是生产口径(6 / 12 个月动量、季末调仓),只当基线,不作本次的提议;"
                              "P 那两个 > 60 天的窗口按台账登记在 base_lookbacks(报不判)",
    },
    "lookbacks": {
        "mom14": (14, "tilt"), "mom28": (28, "tilt"), "mom56": (56, "tilt"), "hh60": (60, "tilt"),
        "eligible_180d": (180, "data_gate"),
        "mom_2m": (60, "tilt"), "mom_1m": (30, "tilt"),
        "vol_36m": (1096, "risk_scale"), "eligible_7_month_ends": (210, "data_gate"),
    },
    "base_lookbacks": {
        "base_p_mom_6m": (180, "tilt"), "base_p_mom_12m": (365, "tilt"),
    },
    "base_lookbacks_note": "报不判:被测基线 P 自己的长窗口(6 / 12 个月动量)申报在 base_lookbacks,"
                            "不进 lookbacks 的 CI 咬合(T-465 §需要@seth 第 4 条:这不等于 P 没问题 ——"
                            "P 本人仍在周期裁定的违规类里,只是这次不判)",
    "lookbacks_note": "照抄 s959(逐个窗口与 s959 一致,含 β+ 那条腿的 mom14 / mom28 / mom56 / hh60 / "
                      "eligible_180d —— β+ 是日频序列、ppy=365 本来就对,本卡不重算它,照抄是为了能与 "
                      "s959 的申报逐位对照);本卡只跑 World50 臂,实际用到的是 mom_2m / mom_1m / "
                      "vol_36m / eligible_7_month_ends 四个",
}

OUT = os.path.join(ROOT, "docs/research/s959_monthly_ppy12_results.json")
#: T-463 交付件(S-959 的结果),本卡用它当「核一字不改」的第二道证据
DELIVERED = os.path.join(ROOT, "docs/research/s959_results.json")
#: 有效块数下限:当期月数 / 块长 < 8 ⇒ 读数「不可读」(照 T-465 §探索性 3 的要求写进限制)
MIN_BLOCKS = 8
#: 两版口径:日频块长那版(365)与月频那版(12)
PPY_DAILY, PPY_MONTHLY = 365, 12


# ── 跑 s959 的 World50 三臂(原样),只把成绩单的 periods_per_year 换掉 ──────────

def _run_world50(periods_per_year: int) -> dict[str, Any]:
    """跑 `s959_tilt_60d.world50_part()`(原函数,核一字不改),只把成绩单的 periods_per_year 换掉。

    实现:临时替换 `cycle_report.report` 的入口(try/finally 复原)—— `arms` 原样传下去,只多一个
    `periods_per_year`。三臂的每一个数仍由 s959 的原函数算出;本函数顺带把 `arms` 捕获下来(要拿
    当期序列算 R vs U 的干净对照 —— cycle_report 只给「对基线」的 A/B)。
    """
    orig = CR.report
    box: dict[str, Any] = {}

    def patched(arms, base, hold, **kw):
        box["arms"] = arms
        kw["periods_per_year"] = periods_per_year
        return orig(arms, base=base, hold=hold, **kw)

    CR.report = patched
    try:
        part = S959.world50_part()
    finally:
        CR.report = orig
    return {"part": part, "arms": box["arms"]}


def _cycle_arrays(arms: dict[str, pd.Series]) -> tuple[dict[str, np.ndarray], int, str, str]:
    """当期(2023-01 起)的四条臂,口径与 cycle_report 一致:对齐到同一组日期(任一臂缺 ⇒ 那天都不计)。"""
    df = pd.DataFrame(arms).sort_index().dropna()
    cyc = df.loc[df.index >= pd.Timestamp(CR.CYCLE_FROM)]
    return ({k: cyc[k].values for k in cyc.columns}, int(len(cyc)),
            str(cyc.index[0].date()), str(cyc.index[-1].date()))


def _same_arms(a: dict[str, pd.Series], b: dict[str, pd.Series]) -> dict[str, Any]:
    """两版的臂必须逐点相同(换口径没动臂)。"""
    if set(a) != set(b):
        return {"identical": False, "why": f"臂名不同 {sorted(set(a) ^ set(b))}"}
    bad = []
    for k in sorted(a):
        x, y = a[k], b[k]
        if not x.index.equals(y.index) or not np.allclose(x.values, y.values, atol=0, rtol=0):
            bad.append(k)
    return {"identical": not bad, "arms": sorted(a), "mismatch": bad}


def _diff(a: Any, b: Any, path: str = "", out: Optional[list] = None) -> list:
    """逐位比较(只比 a 里有的键 —— a 是「参照的老版」)。"""
    out = [] if out is None else out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(a):
            if k not in b:
                out.append(f"{path}.{k}: 缺")
                continue
            _diff(a[k], b[k], f"{path}.{k}", out)
    elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            out.append(f"{path}: 长度 {len(a)} vs {len(b)}")
        else:
            for i, (x, y) in enumerate(zip(a, b)):
                _diff(x, y, f"{path}[{i}]", out)
    elif (isinstance(a, (int, float)) and not isinstance(a, bool)
          and isinstance(b, (int, float)) and not isinstance(b, bool)):
        if not (abs(float(a) - float(b)) <= 1e-12 + 1e-9 * abs(float(b))):
            out.append(f"{path}: {a} vs {b}")
    elif a != b:
        out.append(f"{path}: {a!r} vs {b!r}")
    return out


def _ab_row(a: str, b: str, cyc: dict[str, np.ndarray], n_months: int,
            mean_block: float, ppy: int, res: dict) -> dict[str, Any]:
    """一行可比读数(log_diff / CI95 / p / 块长 / 有效块数 / underpowered)。"""
    ld = float(res["log_diff_total"])
    return {
        "a": a, "b": b,
        "log_diff": ld,
        "log_diff_meaning": "ln(b) − ln(a)(当期,总差)",
        "ci95": [float(res["ci95_log_diff"][0]), float(res["ci95_log_diff"][1])],
        "p_b_le_a": float(res["p_b_le_a"]), "p_b_ge_a": float(res["p_b_ge_a"]),
        "p_direction": float(res["p_b_le_a"] if ld < 0 else res["p_b_ge_a"]),
        "verdict": res["verdict"],
        "underpowered": bool(res["underpowered"]),
        "mean_block": mean_block, "block_unit": "month",
        "n_months": n_months,
        "effective_blocks": round(n_months / mean_block, 3),
        "effective_blocks_ge_min": bool(n_months / mean_block >= MIN_BLOCKS),
        "se_log_diff": float(res["se_log_diff"]),
        "mde_log_diff_total": float(res["mde_log_diff_total"]),
        "mde_log_diff_per_year": res["mde_log_diff_per_year"],
        "cum_a": float(res["cum_a"]), "cum_b": float(res["cum_b"]),
        "n_boot": int(res["n_boot"]),
    }


def _side_by_side(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """并排表(日频块长那版 vs 月频那版;只报,不改判据)。"""
    key = {}
    for r in rows:
        key.setdefault((r["a"], r["b"]), {})[r["口径"]] = r
    out = []
    for (a, b), v in key.items():
        d, m = v.get("日频块长(365)"), v.get("月频块长(12)")
        out.append({
            "比较": f"{a} vs {b}", "a": a, "b": b,
            "日频": d, "月频": m,
            "log_diff 日频 → 月频": (d["log_diff"], m["log_diff"]) if d and m else None,
            "CI95 日频": d["ci95"] if d else None, "CI95 月频": m["ci95"] if m else None,
            "p 日频 → 月频": ((d["p_direction"], m["p_direction"]) if d and m else None),
            "有效块数 日频 → 月频": ((d["effective_blocks"], m["effective_blocks"]) if d and m else None),
            "读数 月频": ("不可读" if m and not m["effective_blocks_ge_min"] else "可读") if m else None,
        })
    return out


def run() -> dict[str, Any]:
    daily = _run_world50(PPY_DAILY)
    monthly = _run_world50(PPY_MONTHLY)
    d_rep, m_rep = daily["part"]["report"], monthly["part"]["report"]
    cyc, n_months, first_m, last_m = _cycle_arrays(monthly["arms"])

    # ── 核一字不改:① 两版臂逐点相同;② 日频版逐位复现已交付的 s959_results.json ──
    same = _same_arms(daily["arms"], monthly["arms"])
    delivered = json.load(open(DELIVERED, encoding="utf-8"))
    diffs = _diff(delivered["world50"]["report"], d_rep)
    gate_diffs = _diff(delivered["world50"]["gate"], daily["part"]["gate"])
    extra_diffs = _diff(delivered["world50"]["arms_extra"], daily["part"]["arms_extra"])

    rows: list[dict[str, Any]] = []
    for ppy, part, rep in ((PPY_DAILY, daily["part"], d_rep), (PPY_MONTHLY, monthly["part"], m_rep)):
        mb = float(rep["mean_block"])
        tag = "日频块长(365)" if ppy == PPY_DAILY else "月频块长(12)"
        for arm in ("U", "HOLD", "R"):
            r = _ab_row("P", arm, cyc, n_months, mb, ppy, ab_test(cyc["P"], cyc[arm], mean_block=mb, days_per_year=ppy))
            r["口径"] = tag
            rows.append(r)
        # 反转 vs U:干净的对照(同为月调、只差动量取负)—— cycle_report 只给「对基线」的 A/B
        r = _ab_row("U", "R", cyc, n_months, mb, ppy, ab_test(cyc["U"], cyc["R"], mean_block=mb, days_per_year=ppy))
        r["口径"] = tag
        rows.append(r)

    by = {(r["口径"], r["a"], r["b"]): r for r in rows}
    out: dict[str, Any] = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "card": "T-466", "ledger": "S-959 月频重算(T-465 复核第 ② 条)",
        "status": "未复核",
        "house_rules": HOUSE_RULES,
        "panel": {"path": S959.WORLD50_PANEL, "window": monthly["part"]["window"],
                  "replay_loop_matches_production": monthly["part"]["replay_loop_matches_production"]},
        "core_unchanged": {
            "arms_identical_between_ppy": same,
            "daily_report_vs_delivered_s959_results": {"diffs": diffs, "identical": not diffs},
            "daily_gate_vs_delivered": {"diffs": gate_diffs, "identical": not gate_diffs},
            "daily_arms_extra_vs_delivered": {"diffs": extra_diffs, "identical": not extra_diffs},
        },
        "cycle_window": {"cycle_from": CR.CYCLE_FROM, "n_months": n_months,
                         "first_month_end": first_m, "last_month_end": last_m,
                         "min_effective_blocks": MIN_BLOCKS},
        "daily": {"periods_per_year": PPY_DAILY, "mean_block": d_rep["mean_block"],
                  "effective_blocks": round(n_months / float(d_rep["mean_block"]), 3),
                  "readable": "可读" if n_months / float(d_rep["mean_block"]) >= MIN_BLOCKS else "不可读",
                  "gate": daily["part"]["gate"], "ab": {f"{r['a']}_vs_{r['b']}": r for r in rows
                                                        if r["口径"] == "日频块长(365)"}},
        "monthly": {"periods_per_year": PPY_MONTHLY, "mean_block": m_rep["mean_block"],
                    "effective_blocks": round(n_months / float(m_rep["mean_block"]), 3),
                    "readable": "可读" if n_months / float(m_rep["mean_block"]) >= MIN_BLOCKS else "不可读",
                    "gate": monthly["part"]["gate"], "ab": {f"{r['a']}_vs_{r['b']}": r for r in rows
                                                            if r["口径"] == "月频块长(12)"}},
        "side_by_side": _side_by_side(rows),
        "cycle_ln": {k: float(m_rep["cycle"][k]["ln"]) for k in m_rep["cycle"]},
        "cycle_ln_vs_base": {k: float(m_rep["cycle"][k]["ln_vs_base"]) for k in m_rep["cycle"]},
        "notes": [
            "臂、调度、成本、成员规则、核全部照 s959 原样;只有成绩单的 periods_per_year 换了(365 → 12)。",
            "门(cycle_report.gate)不依赖块长 ⇒ 两版相同。",
            "有效块数 = 当期月数 / 块长;< 8 的读数照写「不可读」。",
        ],
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    return out


def selftest() -> None:
    out = run()
    same = out["core_unchanged"]["arms_identical_between_ppy"]
    assert same["identical"], f"两版的臂不一致:{same}"
    assert out["core_unchanged"]["daily_report_vs_delivered_s959_results"]["identical"], \
        f"日频版没有逐位复现已交付的 s959_results.json:{out['core_unchanged']['daily_report_vs_delivered_s959_results']['diffs'][:5]}"
    assert out["core_unchanged"]["daily_gate_vs_delivered"]["identical"], "门与已交付件不一致"
    assert out["monthly"]["mean_block"] == 3, f"月频块长不是 3:{out['monthly']['mean_block']}"
    assert out["daily"]["mean_block"] == 20, f"日频块长不是 20:{out['daily']['mean_block']}"
    assert out["cycle_window"]["n_months"] == 45, f"当期月数不是 45:{out['cycle_window']['n_months']}"
    assert out["daily"]["effective_blocks"] < MIN_BLOCKS, "日频版的有效块数不该 ≥ 8"
    assert out["monthly"]["effective_blocks"] >= MIN_BLOCKS, "月频版的有效块数该 ≥ 8"
    print("selftest ok")


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--run", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
    if a.run:
        o = run()
        print(json.dumps({"daily": {k: v for k, v in o["daily"].items() if k != "ab"},
                          "monthly": {k: v for k, v in o["monthly"].items() if k != "ab"}},
                         ensure_ascii=False, indent=1))
        for row in o["side_by_side"]:
            print(json.dumps(row, ensure_ascii=False))
