"""Liveness SLO — surface silent failures within 24h, not 42 days.

THE PROBLEM THIS FIXES. A loop can be silently dead for weeks before someone
notices. The `_hyperliquid_loop` 234 持续一次请求 · 写入 0 行 funding entry
in M-119 was one such finding; the 9-job engine had multiple `last_run_at`
in the 10000-98524s range when S-323 was diagnosed. Every one of those was
someone noticing by accident, not by alarm. **A control that requires human
memory to fire is a control that does not fire.**

THE FIX. Every loop has a max-age budget. last_ok_at + last_run_at + age_s
together produce a 3-value liveness verdict:

    live   — within budget (last_ok_at < max_age_h ago OR loop is intentionally
             refusing as a defensive posture)
    stale  — over budget but recoverable (age > max_age_h, < 4×max_age_h)
    dead   — clearly gone (never_ran, no record, OR age > 4×max_age_h)

Three-valued on purpose (S-166 / S-180 shape). "Stale" is not the same as
"dead", and neither is the same as "actively refusing" — collapsing them
gives you a panel that says green when 3 loops have not produced a row in
18 hours. The shape that hid eleven missing tables for weeks is the same
shape this SLO exists to prevent.

USAGE. `compute_liveness_summary(loop_rows)` returns n_live/n_stale/n_dead
plus the per-loop breakdown. Wired into `/internal/data-freshness` (next
commit) so the same endpoint that reports loop verdicts now also reports
their liveness — one surface, no second thing to remember to look at.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


# Per-loop max-age budgets (hours). Marker loops (paper books) are most
# critical — they write the NAV. Fan-out loops (panel collection) run weekly
# by design. High-freq writers are 24h because they should fire hourly.
LIVENESS_SLOS: dict[str, dict] = {
    # Marker loops — 48h budget (must run daily; 48h = 2 missed days = stale)
    "_beta_core_loop":           {"max_age_h": 48, "kind": "marker"},
    "_hl_book_loop":             {"max_age_h": 48, "kind": "marker"},   # S-413
    "_tokenization_tilt_loop":   {"max_age_h": 48, "kind": "marker"},   # S-427
    "_core_cap_loop":            {"max_age_h": 48, "kind": "marker"},   # S-473 ① 市值加权核心
    "_cis_tilt_loop":            {"max_age_h": 48, "kind": "marker"},   # T-052 ② CIS 倾斜
    "_multiplier_loop":          {"max_age_h": 48, "kind": "marker"},   # T-063 ③ 推力
    "_meta_allocator_loop":      {"max_age_h": 30, "kind": "marker"},   # T-075 类比元配置
    "_anchor_loop":              {"max_age_h": 30, "kind": "marker"},   # T-073 前向记录锚定
    "_core_variants_loop":       {"max_age_h": 30, "kind": "marker"},   # T-072 ① 候选定义
    "_stable_lending_loop":      {"max_age_h": 30, "kind": "collector"},  # S-513 稳定币借贷 APY(日更)
    "_world50_history_loop":     {"max_age_h": 7 * 24 + 6, "kind": "collector"},  # T-098 World50:每天醒、重的段周更(6 天门);预算仍按周 —— 一段连失败一周才算死
    "_chain_activity_loop":      {"max_age_h": 30, "kind": "collector"},  # S-526 链 TVL / 手续费 / DEX 成交量(日更)
    "_feature_arms_loop":        {"max_age_h": 30, "kind": "marker"},   # S-528 CIS 特征臂
    "_signal_attribution_loop":  {"max_age_h": 14, "kind": "marker"},   # S-529 每个信号的归因(6 小时一轮)
    "_cis_inputs_loop":          {"max_age_h": 30, "kind": "collector"},  # S-531 CIS 标准缺的维度(日更)
    "_cis_rebuild_loop":         {"max_age_h": 30, "kind": "marker"},   # S-531 CIS 按时点重建(12 小时一轮)
    "_cis_official_loop":        {"max_age_h": 3, "kind": "marker"},    # S-533 正式 CIS 日终发布(每小时看一次)
    "_standard_outcomes_loop":   {"max_age_h": 26, "kind": "marker"},   # S-540 正式序列的 30 日结果(日更 07:00)
    "_perp_mcap_backfill_loop":  {"max_age_h": 1, "kind": "collector"},  # S-689 面板外名字的 CG 市值补数(10 分钟一轮,补完后只读本库)
    "_oi_snapshot_loop":         {"max_age_h": 2, "kind": "collector"},  # S-690 真钱过滤:d 收盘 OI/市值快照(00:05 UTC)+ 每小时对归档核
    "_executor_host_watch_loop": {"max_age_h": 3, "kind": "marker"},
    "_decision_record_loop":     {"max_age_h": 30, "kind": "marker"},   # 12-03 交易决策记录 + 状态概率(S-962;每小时看一次,一天写一份)     # 10-28 真钱腿:主机 2 小时没回报 ⇒ 不 ok;3 小时 ⇒ critical
    "_portfolio_targets_loop":   {"max_age_h": 3, "kind": "marker"},     # 10-29 组合层目标表(T25 真钱):每小时醒,一天写一次
    "_live_account_loop":        {"max_age_h": 3, "kind": "marker"},     # 10-29 P1 真钱账户每日快照(主机心跳 → live_account_daily)
    "_exec_quality_loop":        {"max_age_h": 3, "kind": "marker"},     # 10-30 执行质量日表(fill_log 的消费者)
    "_mcap_deepen_loop":         {"max_age_h": 8, "kind": "marker"},     # 10-30 S-700 一次性补齐(做完每 6h 空转一次)
    "_core_pit_loop":            {"max_age_h": 8, "kind": "marker"},     # 10-30 S-700 按时点 ① 回放臂 cap_pit24(6h)
    "_daily_digest_loop":        {"max_age_h": 2, "kind": "marker"},     # 11-01 每日 Telegram 简报(01:00 UTC;每 20 分钟看一眼)
    "_dead_host_guard_loop":     {"max_age_h": 2, "kind": "marker"},
    "_venue_depth_loop":         {"max_age_h": 2, "kind": "marker"},
    "_scenario_ledger_loop":     {"max_age_h": 3, "kind": "marker"},     # 11-02 情景台账结算(每小时)     # 11-02 T-082 B:HL 盘口深度(00/08/16 一批,每 20 分钟看一眼)     # 11-02 主机死了的那一段:现货越线 / 永续裸仓 ⇒ Telegram(10 分钟)
    "_vc_rounds_loop":           {"max_age_h": 6, "kind": "collector"},  # 10-28 VC 融资轮:公开新闻标题 → vc_funding_rounds(每小时)
    "_public_cache_warm_loop":   {"max_age_h": 1, "kind": "collector"},  # 10-29 面板冷启动预热(回环,每 4 分钟)
    "_style_pit_loop":           {"max_age_h": 30, "kind": "marker"},   # T-067 时点风格指数(日更)
    "_portfolio_layer_loop":     {"max_age_h": 30, "kind": "marker"},   # T-070 组合层 0–1 敞口
    "_binance_hf_loop":          {"max_age_h": 30, "kind": "collector"},  # S-509 小时线 + 资金费率(日更)
    "_state_daily_loop":         {"max_age_h": 30, "kind": "marker"},   # T-048 L1 状态层
    "_rr_matrix_loop":           {"max_age_h": 36, "kind": "marker"},   # T-045 评估层
    "_holder_refresh_loop":      {"max_age_h": 14, "kind": "marker"},   # T-004 持币集中度(6h)
    "_regime_daily_loop":        {"max_age_h": 24, "kind": "marker"},   # S-475 5b 指纹日更
    "_price_agreement_loop":     {"max_age_h": 24, "kind": "marker"},   # S-484 T-044b 跨源价格守卫
    "_beta_plus_loop":           {"max_age_h": 48, "kind": "marker"},   # S-429
    "_style_header_loop":        {"max_age_h": 24, "kind": "marker"},   # T-039
    "_interpret_loop":           {"max_age_h": 24, "kind": "marker"},   # T-040
    "_channels_loop":            {"max_age_h": 48, "kind": "marker"},   # 上游通道
    "_allocation_loop":          {"max_age_h": 24, "kind": "marker"},   # v0.2 L3 纸面配置
    "_causal_paper_loop":        {"max_age_h": 48, "kind": "marker"},
    "_combined_book_loop":       {"max_age_h": 48, "kind": "marker"},
    "_dingge_paper_loop":        {"max_age_h": 48, "kind": "marker"},
    "_factor_tilt_loop":         {"max_age_h": 48, "kind": "marker"},
    "_fusion_paper_loop":        {"max_age_h": 48, "kind": "marker"},
    "_pod_aggregator_loop":      {"max_age_h": 48, "kind": "marker"},
    "_scalable_book_loop":       {"max_age_h": 48, "kind": "marker"},
    "_two_layer_paper_loop":     {"max_age_h": 48, "kind": "marker"},
    # High-freq — 24h budget
    "_forward_record_loop":      {"max_age_h": 24, "kind": "high_freq"},
    "_outcome_tracker_loop":     {"max_age_h": 24, "kind": "high_freq"},
    # S-361: 写者存在于 2026-08-27,零调用者,表停 42 天才被发现。
    # 48h 而非 24h —— 全量重算依赖 binance_hist 面板,那个源本身会有间隔。
    "_market_state_loop":        {"max_age_h": 48, "kind": "high_freq"},
    "_hyperliquid_loop":         {"max_age_h": 24, "kind": "high_freq"},
    "_metering_flush_loop":      {"max_age_h": 24, "kind": "high_freq"},
    # Fan-out — 168h (weekly) budget
    "_cg_panel_loop":            {"max_age_h": 168, "kind": "fanout"},
    "_deep_panel_loop":          {"max_age_h": 168, "kind": "fanout"},
    # A-21 · vault tick (per-minute mark-to-market). ETH ERC-20 vault,
    # not Drift. _vault_tick_<vault_id>_loop is the dynamic name per
    # vault_id; the liveness module accepts loop names not in this dict
    # via DEFAULT_MAX_AGE_H. We register the family-shape entry here so
    # the kind is correctly "vault" (not "unknown").
    "_vault_tick_loop":          {"max_age_h": 1, "kind": "vault"},  # family entry
}

DEFAULT_MAX_AGE_H = 48


@dataclass(frozen=True)
class LivenessVerdict:
    """Three-valued liveness verdict for one loop."""
    loop: str
    verdict: str           # "live" | "stale" | "dead"
    age_s: Optional[int]   # max(age since last_ok, age since last_run); None = no record
    last_ok_at: Optional[int]
    last_run_at: Optional[int]
    budget_remaining_h: float
    reason: str

    def as_dict(self) -> dict:
        return {
            "loop": self.loop,
            "verdict": self.verdict,
            "age_s": self.age_s,
            "last_ok_at": self.last_ok_at,
            "last_run_at": self.last_run_at,
            "budget_remaining_h": round(self.budget_remaining_h, 2),
            "reason": self.reason,
        }


def compute_liveness_for_loop(
    loop_name: str,
    last_ok_at: Optional[int],
    last_run_at: Optional[int],
    age_s: Optional[int],
    verdict: Optional[str],
) -> LivenessVerdict:
    """Compute one loop's liveness verdict.

    Args:
        loop_name:    loop identifier (e.g. "_beta_core_loop")
        last_ok_at:   Unix timestamp of last successful run, or None
        last_run_at:  Unix timestamp of last attempt (success or fail), or None
        age_s:        Seconds since the last attempt, or None
        verdict:      Loop verdict string ("ok" / "failing" / "refusing" /
                      "never_ran"), or None

    Two clocks drive liveness:
      1. `age_s` = time since last ATTEMPT. Small + failing = the loop is
         running but the work is wrong (e.g. breaker OPEN).
      2. time-since-last-ok = now - last_ok_at. Even if the loop fires every
         hour, if every fire fails, last_ok_at stays weeks old.

    A loop is `live` only when last_ok_at is within budget. `age_s` only
    matters when last_ok_at is recent — otherwise the loop is producing
    no useful output regardless of how often it tries.

    Returns:
        LivenessVerdict with verdict ∈ {"live", "stale", "dead"}.
    """
    slo = LIVENESS_SLOS.get(loop_name, {"max_age_h": DEFAULT_MAX_AGE_H, "kind": "unknown"})
    # Force-mark family — the 9 paper-book beat keys look like `_book_<name>_loop`
    # (set by POST /internal/force-mark/{book} on each call). Match by prefix
    # so we don't need 9 explicit entries and so future books inherit the same
    # budget. Same 48h / marker-kind as the daily cron beats — the cadence IS
    # 24h, the 48h is the operational tolerance (1 missed day = stale, not dead).
    if loop_name.startswith("_book_") and loop_name.endswith("_loop"):
        slo = {"max_age_h": 48, "kind": "marker"}
    max_age_h = slo["max_age_h"]
    max_age_s = max_age_h * 3600

    # dead: never_ran OR no record at all
    if verdict == "never_ran" or last_run_at is None or age_s is None:
        return LivenessVerdict(
            loop=loop_name, verdict="dead", age_s=age_s,
            last_ok_at=last_ok_at, last_run_at=last_run_at,
            budget_remaining_h=0.0,
            reason=f"never_ran / no record (kind={slo['kind']}, budget={max_age_h}h)"
        )

    # Compute the EFFECTIVE age: max of (age_s, time_since_last_ok).
    # A loop firing every hour but failing every fire has small age_s
    # but last_ok_at weeks old — that's still dead.
    if last_ok_at is None or last_ok_at == 0:
        effective_age_s = max_age_s * 1000          # effectively never
    else:
        # now = last_run_at + age_s. time_since_ok = now - last_ok_at.
        now_s = (last_run_at or 0) + (age_s or 0)
        time_since_ok_s = max(0, now_s - last_ok_at)
        effective_age_s = max(age_s or 0, time_since_ok_s)

    budget_remaining_h = (max_age_s - effective_age_s) / 3600

    if effective_age_s > 4 * max_age_s:
        return LivenessVerdict(
            loop=loop_name, verdict="dead", age_s=age_s,
            last_ok_at=last_ok_at, last_run_at=last_run_at,
            budget_remaining_h=budget_remaining_h,
            reason=(f"effective_age={effective_age_s/3600:.1f}h > 4× budget "
                    f"({max_age_h*4}h, kind={slo['kind']}) — "
                    f"last_ok_at={last_ok_at or 'never'}")
        )
    if effective_age_s > max_age_s:
        return LivenessVerdict(
            loop=loop_name, verdict="stale", age_s=age_s,
            last_ok_at=last_ok_at, last_run_at=last_run_at,
            budget_remaining_h=budget_remaining_h,
            reason=(f"effective_age={effective_age_s/3600:.1f}h > budget "
                    f"({max_age_h}h, kind={slo['kind']}) — "
                    f"last_ok_at={last_ok_at or 'never'}")
        )
    return LivenessVerdict(
        loop=loop_name, verdict="live", age_s=age_s,
        last_ok_at=last_ok_at, last_run_at=last_run_at,
        budget_remaining_h=budget_remaining_h,
        reason=f"age={age_s/3600:.1f}h within budget ({max_age_h}h, kind={slo['kind']})"
    )


def compute_liveness_summary(loop_rows: list[dict]) -> dict:
    """Compute liveness for all loops + summary counts.

    Args:
        loop_rows: list of dicts, each with keys:
            - "loop"        (str, required)
            - "last_ok_at"  (int | None)
            - "last_run_at" (int | None)
            - "age_s"       (int | None)
            - "verdict"     (str | None)

    Returns:
        {
            "n_total":   int,
            "n_live":    int,
            "n_stale":   int,
            "n_dead":    int,
            "dead_loops":   [str, ...],
            "stale_loops":  [str, ...],
            "per_loop":     {loop_name: LivenessVerdict.as_dict(), ...},
            "overall":       "healthy" | "degraded" | "critical",
        }
    """
    per_loop: dict[str, dict] = {}
    dead: list[str] = []
    stale: list[str] = []
    frozen: list[str] = []
    # 冻结的账本(src/data/accounting/frozen.py)停写是**按裁决**,不是故障。那份登记表的
    # docstring 早写着「判活器对它的表判不适用而不是死了」,而这里一直没接 —— 10-29 实测
    # 六本 ④ 冻结账本把 overall 永久钉在 critical,真正的 critical(执行主机)跟它们混在一起。
    # **一个永远响的警报等于没有警报。** 读不到登记表 ⇒ 不豁免(宁可吵,不可哑)。
    try:
        from src.data.accounting.frozen import frozen_loops
        _frozen = frozen_loops()
    except Exception:                                            # noqa: BLE001
        _frozen = {}

    for row in loop_rows:
        loop = row.get("loop")
        if not loop:
            continue
        if loop in _frozen:
            f = _frozen[loop]
            per_loop[loop] = {"loop": loop, "verdict": "frozen", "age_s": row.get("age_s"),
                              "last_ok_at": row.get("last_ok_at"), "last_run_at": row.get("last_run_at"),
                              "budget_remaining_h": None,
                              "reason": f"frozen since {f.since} by ruling — not a fault (src/data/accounting/frozen.py)"}
            frozen.append(loop)
            continue
        v = compute_liveness_for_loop(
            loop_name=loop,
            last_ok_at=row.get("last_ok_at"),
            last_run_at=row.get("last_run_at"),
            age_s=row.get("age_s"),
            verdict=row.get("verdict"),
        )
        per_loop[loop] = v.as_dict()
        if v.verdict == "dead":
            dead.append(loop)
        elif v.verdict == "stale":
            stale.append(loop)

    n_dead = len(dead)
    n_stale = len(stale)
    n_live = sum(1 for v in per_loop.values() if v["verdict"] == "live")

    # Overall verdict — the headline the operator reads first.
    # critical: any marker loop dead OR stale (the NAV books MUST run;
    #           stale marker = NAV hasn't been struck within 2 days = the
    #           same operational alarm as dead marker, just with hours
    #           of recoverability instead of days)
    # degraded: any non-marker dead or stale
    # healthy:  everything else
    marker_loops_problem = sorted(
        [l for l in (dead + stale)
         if LIVENESS_SLOS.get(l, {}).get("kind") == "marker"]
    )
    if marker_loops_problem:
        overall = "critical"
    elif n_dead > 0 or n_stale > 0:
        overall = "degraded"
    else:
        overall = "healthy"

    return {
        "n_total": len(per_loop) - len(frozen),   # live + stale + dead;冻结的另计 n_frozen
        "n_live": n_live,
        "n_stale": n_stale,
        "n_dead": n_dead,
        "n_frozen": len(frozen),
        "dead_loops": sorted(dead),
        "stale_loops": sorted(stale),
        "frozen_loops": sorted(frozen),
        "marker_loops_problem": marker_loops_problem,
        "per_loop": per_loop,
        "overall": overall,
    }


__all__ = [
    "LIVENESS_SLOS", "DEFAULT_MAX_AGE_H",
    "LivenessVerdict",
    "compute_liveness_for_loop", "compute_liveness_summary",
]
