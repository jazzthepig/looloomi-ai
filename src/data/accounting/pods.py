"""Pod 规格(整体交易升级第 3 步,Jazz 12-03「继续」):名册里每本 paper 书写成一个 pod —— 读什么(因 / 反射)、
当下的假设、风险预算、回撤止损、复查线、退场条件。

设计内核:pod = 一个**当下**的利基假设,带风险预算、回撤止损、按状态的证据;问题 0b:只读反射 ⇒ 它最多是 pod 的执行细节,
不是来源。所以这里给每本书一个 **role**:

- `core`      ① 本身(默认持有,其余权重从它拨出)。
- `source`    读到至少一个「因」(实体决定、拥挤付费、主题论点)—— 可以作为来源向风险台要预算。
- `execution` 只读反射(价格、均线、动量、波动)—— 按 0b 是 ① 的执行细节(持有多少 / 怎么持有),不是来源;
              前向照记。风险台(l3-v4)仍按同一条前向超额证据准入它 —— 回本时间这把尺要比 40–60 天长得多的前向
              才量得出,还没接;它挣到的钱在归因里记成「① 的持有方式」,不记成来源。
- `control`   为判一个决定留的对照臂,永远不配资。
- `zero`      ⓪(S-968,12-04):① × 在场 / 现金 —— 系统的盯盘清单与 Jazz 的判断各一条。**永不从 ① 拨钱**:动手是 Jazz 的签
              (11-30「清单 + 你签」),Jazz 的 ⓪ 照旧经 `regime_calls` 管风险台敞口。不设止损 / 复查线(停不停是人的判断);
              尺 = ⓪ 的尺(`zero_view`):同窗口最大回撤对 ①、削掉的回撤、两边当前水下天数、对 ① 的超额。

**两把尺(`ruler`):** 多头倾斜与叠加按对 ① 的超额曲线;④ 套息与单票钱曲线按**自己的 NAV**(它们对 ① 的「超额」
主要是 ① 自己的涨跌 —— RULEBOOK:对冲 / 套息按整个账户看)。
**止损与复查线怎么定(写死,不拍脑袋):** 有同规则模拟的用模拟(套息 S-733、单票 S-956);有回放的(同一规则在 2023-01-02 → 2026-10-01 的整段回放,对 ① 回放
`core_u_replay`),止损 = 回放里最深的超额回撤(前向比它更深 ⇒ 已经走出这条假设自己的历史范围),复查线 = 回放里最长的
超额水下天数;没有回放的用 `DEFAULT_*`,`basis` 写明「默认,待第 4 步按证据定」。超额曲线 = Π(1 + r_pod − r_①):
风险台从 ① 拨一份给它,挣的就是这个差(与 `allocator.evidence` 同一口径)。
**退场条件(统一):** 前向收益的任意时刻**上界** < 0(`allocator.evidence` 的 `mu_hi_cs`;按各自的尺:excess = 对 ①
的超额,own = 自己的收益对 0)⇒ 提请退场(Jazz 签)。
**预算:** = 配置层的单本上限(`allocator.book_cap`,L4 没建之前按可能全仓一个币算)。按状态 × 证据分预算没做:
状态概率(S-962)校准没过,能用的状态只有 ⓪ 与大盘红旗,它们在风险台(l3-v4)里管敞口,不管单本预算。
**风险台怎么用这里(l3-v4,S-964):** 对照与自身尺的书不从 ① 拿钱;`stopped` ⇒ 0(回收资本);`review` ⇒ 减半。

回放事实(12-03 量,SQL 见台账 S-963):超额终值 推力 1.007 / Tom 0.911 / CIS 倾斜 0.942 / 组合层 0.576 ——
四本里只有推力在回放里没输给 ①;① 自己 2025-10 高点之后水下 360 天(到 10-01),四本同样没回本。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Optional

ROLES = ("core", "source", "execution", "control", "zero")
RULERS = ("excess", "own", "zero")
READ_KINDS = ("cause", "reflection", "thesis")
REPLAY_WINDOW = ("2023-01-02", "2026-10-01")
DEFAULT_STOP_EXCESS_DD = 0.15
DEFAULT_REVIEW_UW_DAYS = 180
DEFAULT_BASIS = "没有同规则回放 ⇒ 默认(15% 超额回撤 / 180 天),有了前向证据再定"
KILL = ("前向收益的任意时刻上界 < 0(allocator.evidence 的 mu_hi_cs;excess 尺 = 对 ① 的超额,own 尺 = 自己的收益对 0)"
        "⇒ 提请退场,Jazz 签")


@dataclass(frozen=True)
class Pod:
    id: str
    role: str
    reads: tuple[tuple[str, str], ...]
    hypothesis: str
    stop_excess_dd: Optional[float] = DEFAULT_STOP_EXCESS_DD
    review_uw_days: Optional[int] = DEFAULT_REVIEW_UW_DAYS
    basis: str = DEFAULT_BASIS
    replay: Optional[dict] = None
    #: excess = 对 ① 的超额曲线(多头倾斜 / 叠加);own = 自己的 NAV(④ 套息、单票钱曲线:它们对 ① 的「超额」主要是 ① 自己的涨跌)
    ruler: str = "excess"

    @property
    def reads_cause(self) -> bool:
        return any(k in ("cause", "thesis") for _, k in self.reads)


def _replay(worst_dd: float, longest_uw: int, end: float, arm: str) -> dict:
    return {"arm": arm, "bench": "core_u_replay", "window": REPLAY_WINDOW, "worst_excess_dd": worst_dd,
            "longest_excess_uw_days": longest_uw, "excess_nav_end": end}


PODS: dict[str, Pod] = {p.id: p for p in (
    Pod("core_cap", "core", (("24 名市值加权持有", "reflection"),),
        "持有市场吃 beta;FoF 的本体。其余 pod 的权重都从这里拨出。", None, None, "① 不设止损:它就是基准"),
    Pod("core_cap_c40", "control", (("同 ①,单币 ≤ 40%", "reflection"),),
        "对照:解除单币上限这个决定(S-556)对不对。", None, None, "对照臂,不配资"),
    Pod("beta_core", "execution", (("等权", "reflection"), ("波动率目标", "reflection")),
        "等权 + 波动率目标持有同一个面板,比市值加权少吃大币集中、在高波动时少挨打。"),
    Pod("cis_tilt", "source",
        (("CIS 基本面 / 链上支柱", "cause"), ("CIS 动量 / 情绪支柱", "reflection")),
        "在 ① 内按 CIS 超配基本面与链上更好的币,超额来自 CIS 里读因的支柱。回放里 2023-03 之后一直没跑赢 ①。",
        0.1129, 1291, "同规则回放 cis_a1_u_replay:最深超额回撤 11.3%、最长超额水下 1291 天",
        _replay(-0.1129, 1291, 0.9422, "cis_a1_u_replay")),
    Pod("multiplier_c1", "execution", (("200 日线(只减)", "reflection"), ("波动", "reflection")),
        "200 日线下且高波动时把 ① 降到 0.7,封顶 1.0:在崩塌里少挨打,代价是反弹里少拿。",
        0.1042, 302, "同规则回放 mult_v2_c1_replay:最深超额回撤 10.4%、最长超额水下 302 天",
        _replay(-0.1042, 302, 1.0073, "mult_v2_c1_replay")),
    Pod("tom_overlay_10", "execution", (("① 自己的 NAV:55 日新高 / 20 日低 / 200 日线", "reflection"),),
        "只看 ① 自己的路径:破 20 日低且在 200 日线下降到 0.7,盈利时加回 1.0,封顶 1.0。",
        0.1898, 1116, "同规则回放 tom_pd10_replay:最深超额回撤 19.0%、最长超额水下 1116 天",
        _replay(-0.1898, 1116, 0.9112, "tom_pd10_replay")),
    Pod("q_overlay_c1", "execution", (("历史价格相位相似度 q", "reflection"),),
        "历史相位相似时调 ① 的敞口(只减不加,封顶 1.0)。回放只有 2026-08 起,不够定止损。"),
    Pod("beta_plus_60w", "execution", (("14 / 28 / 56 日动量", "reflection"), ("60 日高点", "reflection")),
        "面板内超配近 60 天趋势强、接近 60 日新高的币(周频)。"),
    Pod("beta_plus_60m", "execution", (("14 / 28 / 56 日动量", "reflection"), ("60 日高点", "reflection")),
        "同上,月频。"),
    Pod("portfolio_layer", "execution",
        (("3 年波动分位", "reflection"), ("成交额 30/180", "reflection"), ("SPY 21 日", "reflection"),
         ("① 30 日", "reflection"), ("200 日线(只减)", "reflection")),
        "组合层 0–1 敞口,可以空仓。阈值看过 2023–26 才定,回放是描述;回放里超额终值 0.58。",
        0.6281, 1103, "同规则回放 pl_v3_replay:最深超额回撤 62.8%、最长超额水下 1103 天(阈值看过这段,只作描述)",
        _replay(-0.6281, 1103, 0.5764, "pl_v3_replay")),
    Pod("portfolio_layer_v2", "control", (("同组合层,旧底仓", "reflection"),),
        "对照:换底仓之前的同一规则。", None, None, "对照臂,不配资"),
    Pod("tokenization_tilt", "source", (("代币化基础设施名单(静态主题)", "thesis"),),
        "TradFi 上链的通路与发行是长期主题:在面板内给这批名字 25% 倾斜。名单不随数据变 —— 是论点,不是读数。"),
    Pod("treatment_tilt", "source", (("协议收入分给持有人的比例(发行方的决定)", "cause"),),
        "把可分配利润分给持有人的发行方,长期跑赢留着不分的;慢变量,与动量不相关(S-711)。"),
    Pod("hl_mech", "execution", (("4 币价格规则", "reflection"),),
        "HL 4 币现货按机械规则缩放仓位。"),
    Pod("hl_jev", "execution", (("4 币价格规则", "reflection"), ("Jev 的人工判断", "thesis")),
        "同 hl_mech,Jev 回答四类问题参与调整 —— 人的判断是唯一不是反射的输入。"),
    Pod("carry_hl", "source", (("永续多头付的资金费(拥挤付费)", "cause"),),
        "永续多头为杠杆付资金费,空方按名义收:现货多 + 永续空,过去 7 天费率为正才开。2025 年以来年化 2–6%,对手是稳定币借贷。",
        0.0027, DEFAULT_REVIEW_UW_DAYS,
        "同规则模拟 S-733 的 B(HL 自己的已实现费率 2023-05 → 2026-07):最深回撤 0.27%;复查线没有模拟数 ⇒ 默认 180 天",
        {"sim": "S-733 B", "worst_own_dd": -0.0027}, "own"),
    Pod("r_v2", "execution", (("深跌筑底后放量突破", "reflection"), ("ATR / SMA20", "reflection"),
                              ("单币与大币 200 日线(只挡)", "reflection")),
        "真钱票源的纸面钱曲线:凸性单票,2.5×ATR 止损、破 SMA20 出。只读价格。",
        0.2703, 436, "同规则模拟 S-956 的 P(2020-08 → 2026-11,扣资金费,账户口径):最深回撤 27.0%、最长水下 436 天",
        {"sim": "S-956 P (s200_on)", "worst_own_dd": -0.2703, "longest_own_uw_days": 436}, "own"),
    Pod("zero_chk", "zero", (("周线结构(10 周均线、4 周前)", "reflection"), ("稳定币 30 日供应", "cause"),
                             ("主动买盘 30 日", "cause")),
        "边际流动性在抽 × 结构坏 = 转向:防守到结构修好且流动性回来。回放(S-950 / S-951,RB 账户)里是最好的一条加密腿写法,"
        "代价是顶部确认晚、牛市里少拿一点。", None, None,
        "⓪ 不设止损:动手是 Jazz 的签;尺 = 在崩塌里削掉多少回撤、回本多快(对 ①)",
        {"sim": "S-951 RB_T25", "window": ("2019-07-22", "2026-11-27"), "with_checklist": "+342% / −27%",
         "hold_core": "+221% / −32%"}, ruler="zero"),
    Pod("zero_jazz", "zero", (("Jazz 的 ⓪ 判断(regime_calls)", "thesis"),),
        "人读风格 / 流动性周期给出「何时在场」;与系统的清单并排记分,同一把尺。", None, None,
        "⓪ 不设止损:这条记的就是人的判断;尺同上", ruler="zero"),
    Pod("r_v4", "execution", (("深跌筑底后放量突破", "reflection"), ("ATR / SMA20", "reflection"),
                              ("大币 200 日线(只挡)", "reflection")),
        "同 R-v2,去掉单币 200 日线。",
        0.2977, 425, "同规则模拟 S-956 的 none_on(单币不挡、大币红旗挡):最深回撤 29.8%、最长水下 425 天",
        {"sim": "S-956 none_on", "worst_own_dd": -0.2977, "longest_own_uw_days": 425}, "own"),
)}


# ── 纯函数 ──────────────────────────────────────────────────────────────────

def own_curve(nav):
    """自己的 NAV 归一到 1(ruler = own)。"""
    s = nav.dropna().sort_index()
    return s / float(s.iloc[0]) if len(s) else s


def excess_curve(nav, bench):
    """pd.Series × 2 → 超额曲线 Π(1 + r_pod − r_①)(同日对齐;前一天作起点 = 1)。"""
    import pandas as pd
    a = nav.dropna().sort_index().pct_change()
    b = bench.dropna().sort_index().pct_change()
    ex = (a - b).dropna()
    if ex.empty:
        return pd.Series(dtype=float)
    start = ex.index[0] - pd.Timedelta(days=1)
    return pd.concat([pd.Series([1.0], index=[start]), (1 + ex).cumprod()])


def _dd_uw(s) -> tuple[float, float, int]:
    """(最大回撤, 当前回撤, 当前水下天数) —— 水下天数 = 最近一次新高到最后一天的日历日。"""
    vals = [float(v) for v in s.values]
    peak, peak_d, mdd = vals[0], s.index[0], 0.0
    for d, v in zip(s.index, vals):
        if v >= peak - 1e-12:
            peak, peak_d = v, d
        mdd = min(mdd, v / peak - 1)
    cur = vals[-1] / peak - 1
    return mdd, cur, (0 if cur >= -1e-12 else (s.index[-1].date() - peak_d.date()).days)


def zero_view(nav, core) -> dict[str, Any]:
    """纯函数。⓪ 的尺(S-968):同一段日期上 ⓪ 腿与 ① 的最大回撤、削掉的回撤(正 = 浅了多少)、当前水下天数、对 ① 的超额。
    少于 2 个共同日 ⇒ unreadable。"""
    import pandas as pd
    if nav is None or core is None:
        return {"stop_state": "unreadable", "why": "⓪ 腿或 ① 读不到"}
    df = pd.concat([nav.dropna().rename("z"), core.dropna().rename("c")], axis=1, join="inner").sort_index()
    if len(df) < 2:
        return {"stop_state": "unreadable", "why": "共同日少于 2 天"}
    z, c = df["z"] / df["z"].iloc[0], df["c"] / df["c"].iloc[0]
    zm, zc, zu = _dd_uw(z)
    cm, cc, cu = _dd_uw(c)
    return {"stop_state": "n/a", "ruler": "zero", "since": str(df.index[0].date()), "days": int(len(df) - 1),
            "max_dd": round(zm, 5), "core_max_dd": round(cm, 5), "dd_cut": round(zm - cm, 5),
            "uw_days": zu, "core_uw_days": cu, "dd": round(zc, 5), "core_dd": round(cc, 5),
            "excess": round(float(z.iloc[-1] / c.iloc[-1] - 1), 5)}


def check(pod: Pod, curve, evidence: Optional[dict]) -> dict[str, Any]:
    """一个 pod 当天的检查:超额回撤、当前这一段超额水下天数、止损 / 复查 / 退场。读不到 ⇒ unreadable。
    ⓪(role zero)不在这里查 —— 它的尺是 `zero_view`(要 ⓪ 腿与 ① 两条水平,不是超额曲线)。"""
    if pod.role in ("core", "control", "zero"):
        return {"stop_state": "n/a"}
    if curve is None or len(curve) < 2:
        return {"stop_state": "unreadable", "why": "前向超额曲线读不到(少于 2 天)"}
    vals = [float(v) for v in curve.values]
    peak, peak_d = vals[0], curve.index[0]
    for d, v in zip(curve.index, vals):
        if v >= peak - 1e-12:
            peak, peak_d = v, d
    last_d, last = curve.index[-1], vals[-1]
    dd = last / peak - 1
    uw = 0 if last >= peak - 1e-12 else (last_d.date() - peak_d.date()).days
    mu_hi = (evidence or {}).get("mu_hi_cs")
    kill = mu_hi is not None and math.isfinite(mu_hi) and mu_hi < 0
    state, why = "ok", []
    if pod.stop_excess_dd is not None and dd <= -pod.stop_excess_dd:
        state = "stopped"
        why.append(f"{'超额' if pod.ruler == 'excess' else ''}回撤 {dd * 100:.1f}% 超过止损 {pod.stop_excess_dd * 100:.1f}%")
    if pod.review_uw_days is not None and uw > pod.review_uw_days:
        state = "stopped" if state == "stopped" else "review"
        why.append(f"{'超额' if pod.ruler == 'excess' else ''}水下 {uw} 天超过复查线 {pod.review_uw_days} 天")
    if kill:
        state = "stopped" if state == "stopped" else "review"
        why.append("前向超额任意时刻上界 < 0 ⇒ 提请退场")
    return {"stop_state": state, "dd": round(dd, 5), "uw_days": int(uw), "kill": bool(kill), "ruler": pod.ruler,
            "why": ";".join(why) or "在假设自己的范围内", "since": str(curve.index[0].date())}


def spec_view(pod: Pod) -> dict[str, Any]:
    return {"role": pod.role, "ruler": pod.ruler, "reads": [list(r) for r in pod.reads], "hypothesis": pod.hypothesis,
            "stop_excess_dd": pod.stop_excess_dd, "review_uw_days": pod.review_uw_days, "basis": pod.basis,
            "replay": pod.replay, "kill": KILL if pod.role in ("source", "execution") else None}


def role_sentence(pod: Pod) -> str:
    causes = [n for n, k in pod.reads if k in ("cause", "thesis")]
    if pod.role == "source":
        return f"来源 pod,读因:{'、'.join(causes)}。"
    if pod.role == "execution":
        return "只读反射 ⇒ ① 的执行细节,不是来源(问题 0b)。" if not causes else \
            f"执行 pod(反射为主,另有 {'、'.join(causes)})。"
    return {"core": "① 本身。", "control": "对照臂,不配资。",
            "zero": "⓪ 的记录:不从 ① 拨钱,动手是 Jazz 的签。"}.get(pod.role, "")
