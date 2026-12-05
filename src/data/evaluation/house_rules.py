"""现行交易规则的数值部分 —— 研究脚本、模拟与生产共用的那一份(说明见 `docs/RULEBOOK.md`)。

S-930(2026-11-27):S-926 → S-929 连续四轮模拟不合标准,共同的根是「同一条规则在好几个地方各写一份」——
空单定稿只在 `tasks/T-370.json` 的备注里,教义还留着旧写法,每个研究脚本自己重写一遍口径。
从这里起:**改规则 = 同一次提交里改这个文件和 `docs/RULEBOOK.md`**(`tests/test_house_rules.py` 校验两边一致);
生产代码与新研究脚本 import 这里的值,不再各写常量。新研究脚本另要声明 `HOUSE_RULES`(用了哪些、改了哪一条)。
"""
from __future__ import annotations

#: 空头票 —— T-370 v1(11-15 定稿;S-612 / S-865 / S-874 / S-929)。⓪ short 状态要 Jazz 签名,系统只管止损 / 到期 / 上限。
T370 = {
    "lookback": 20,              # 收盘 < 此前 20 根日线的最低价(不含当天)
    "stop_above": 1.01,          # 认错线 = 被破那一档 × 1.01
    "stop_cap": 1.08,            # 且离进场 ≤ 8%
    "horizon_d": 28,             # 拿满 28 天
    "take_profit": None,         # 不提前止盈
    "breakeven_move": False,     # 不移保本
    "auto_add": False,           # 不自动加仓(冲高加仓 = Jazz 单独签名的一笔)
    "tiers": (0.10, 0.20, 0.30),  # 空头总名义占账户,均分到各币
    "funding_7d_positive": True,  # S-886
}

#: 多头票 —— R-v2(真钱:S-829 / S-831;机构规格:S-834 / S-835)
RV2 = {
    "slots": 10,
    "notional_cap": 0.80,
    "risk_per_ticket": 0.0075,
    "risk_per_ticket_institutional": 0.0025,
    "single_source_risk_cap": 0.40,
}

#: ③ 敞口(DECISIONS 10-21 / 11-12):裁定允许的区间 与 生产里现在截的区间
EXPOSURE = {"allowed": (-0.3, 1.3), "production": (0.0, 1.0)}
PORTFOLIO = {"leverage_max": 5}

#: 周期口径(Jazz 12-01「200 日线是 red flag 线而不是机会线 …… 在 crypto 和 AI 主导的周期我认为最长就看 60 日」)。
#: 回看 > lookback_max_d 的窗口只许做 CYCLE_LONG_OK 里的事(挡新风险、减、提示、风险尺度、数据门、描述),
#: 不许触发进场 / 加仓 / 倾斜 / 拦着不减。周期换了由 Jazz 改这里(与 RULEBOOK 同一次提交)。s956 起的研究脚本在
#: HOUSE_RULES["lookbacks"] 里逐个申报窗口 {名字: (天数, 作用)},CI 查。
CYCLE = {"lookback_max_d": 60, "red_flag_ma_d": 200}
CYCLE_LONG_OK = ("veto", "reduce", "warn", "risk_scale", "data_gate", "describe")
CYCLE_SHORT_ACTIONS = ("enter", "add", "tilt", "exit", "hold") + CYCLE_LONG_OK

RULE_SETS = {"T370": T370, "RV2": RV2, "EXPOSURE": EXPOSURE, "PORTFOLIO": PORTFOLIO, "CYCLE": CYCLE}


def lookback_problems(lookbacks: dict) -> list[str]:
    """纯函数:申报的回看窗口有没有违反周期口径。lookbacks = {名字: (天数, 作用)}。"""
    out = []
    for name, v in (lookbacks or {}).items():
        if not (isinstance(v, (tuple, list)) and len(v) == 2 and isinstance(v[0], (int, float)) and isinstance(v[1], str)):
            out.append(f"{name}:要写成 (天数, 作用)")
            continue
        days, act = v
        if act not in CYCLE_SHORT_ACTIONS:
            out.append(f"{name}:作用「{act}」不认识(可选 {CYCLE_SHORT_ACTIONS})")
        elif days > CYCLE["lookback_max_d"] and act not in CYCLE_LONG_OK:
            out.append(f"{name}:{days} 天 > {CYCLE['lookback_max_d']} 天的窗口只能做 {CYCLE_LONG_OK},不能「{act}」(200 日线是红旗线,不是机会线)")
    return out


def luw_le(a: dict, b: dict):
    """尺:a 的回本时间 ≤ b 的?三值(True / False / None = 不可评)。**唯一实现**,s950 起的研究脚本 import 这一个(CI 查)。

    a、b = {"days": 最长水下天数, "censored_from": 窗口末仍在水下时那段的起点(高点日),否则 None}。
    窗口末仍在水下 ⇒ 天数只是**下界**(真值 ≥ days)。按区间判:
    - a 已回本:a.days ≤ b.days ⇒ True(b 的真值只会更长);a.days > b.days ⇒ b 已回本则 False,b 还在水下则不可评;
    - a 还在水下:b 已回本且 a.days > b.days ⇒ False;其余 ⇒ 不可评(谁先回本未定,含两边从同一高点截断)。
    三值合取里不可评 ≠ 过。12-01 Seth 定(DECISIONS 11-15「尺交 Seth」):S-940 一族把「同一高点截断」判不可评、
    T-447 判 ✗,两种读法并存(T-451 / T-455);S-940 的写法另在两处偏乐观(a 还在水下但天数较少 ⇒ 判 True)。
    重算 S-942 – S-949 的所有判据:没有一条判语变(台账「回本时间的读法统一」)。"""
    a_open, b_open = bool(a.get("censored_from")), bool(b.get("censored_from"))
    if not a_open:
        if a["days"] <= b["days"]:
            return True
        return None if b_open else False
    if not b_open and a["days"] > b["days"]:
        return False
    return None


def underwater(points, end=None) -> dict:
    """尺的另一半:一条水平序列的最长水下天数,输出正好是 `luw_le` 要的形状。**唯一实现**,s956 起研究脚本用这一个(CI 查)。

    points = [(日期 ISO 字符串, 水平)] 升序,第一个点是起点(起点即第一个高点);水平可以是净值也可以是累计 R(只比大小)。
    end = 窗口末日期(默认最后一个点)。水下一段 = 从高点日到第一次回到 ≥ 高点的那天(日历天)。
    **窗口末还在水下 ⇒ censored_from = 那一段的高点日**(不论它比已回本的最长段长还是短 —— 天数只是下界);
    days = max(已回本各段, 末段到 end 的天数)。T-460 查出 s954 / s955 各写的一份在「末段较短」时漏标截断,所以收进这里。"""
    import datetime as _dt
    if not points:
        return {"days": 0, "censored_from": None}
    pts = [(str(d)[:10], float(v)) for d, v in points]
    peak_d, peak, worst, open_from = pts[0][0], pts[0][1], 0, None
    for d, v in pts[1:]:
        if v >= peak - 1e-12:
            if open_from is not None:
                worst = max(worst, (_dt.date.fromisoformat(d) - _dt.date.fromisoformat(open_from)).days)
                open_from = None
            peak, peak_d = v, d
        elif open_from is None:
            open_from = peak_d
    if open_from is None:
        return {"days": worst, "censored_from": None}
    e = str(end or pts[-1][0])[:10]
    return {"days": max(worst, (_dt.date.fromisoformat(e) - _dt.date.fromisoformat(open_from)).days), "censored_from": open_from}


def t370_trigger(bars, d, t, l, f7):
    """T-370 v1 空单的触发(**唯一实现**;12-05 起生产的空票 `regime_call.s_day` 与形态记分 `setup_watch` 都用这一个)。
    bars = 该币日线 [{d, high, low, close}] 按日升序;D 日收盘 < 此前 `lookback` 根日线的最低价(不含 D)、面板线下
    (t = dist_200 < 0)、稳定币抽(l = stable_supply_30d < 0)、7 日资金费 f7 > 0 ⇒ {entry, lo20, stop};否则 None。缺数也是 None。"""
    import datetime as _dt
    if t is None or l is None or f7 is None or not (t < 0 and l < 0 and f7 > 0):
        return None
    day = d if isinstance(d, _dt.date) and not isinstance(d, _dt.datetime) else _dt.date.fromisoformat(str(d)[:10])
    i = next((k for k, b in enumerate(bars) if str(b["d"])[:10] == day.isoformat()), None)
    n = T370["lookback"]
    if i is None or i < n:
        return None
    lo20 = min(float(b["low"]) for b in bars[i - n:i])
    entry = float(bars[i]["close"])
    if not entry < lo20:
        return None
    return {"entry": entry, "lo20": lo20, "stop": min(lo20 * T370["stop_above"], entry * T370["stop_cap"])}


def funding_7d(rows, d):
    """T-370 的资金费条件:rows = [{funding_time, funding_rate}];先按 UTC 日求均值,再对 [D − 6, D] 里有数的日子求均值;
    D 当天没有 ⇒ None(**唯一实现**,同上)。"""
    import datetime as _dt
    day = d if isinstance(d, _dt.date) and not isinstance(d, _dt.datetime) else _dt.date.fromisoformat(str(d)[:10])
    by: dict = {}
    for r in rows:
        if r.get("funding_rate") is None:
            continue
        x = _dt.date.fromisoformat(str(r["funding_time"])[:10])
        if day - _dt.timedelta(days=6) <= x <= day:
            by.setdefault(x, []).append(float(r["funding_rate"]))
    if not by or day not in by:
        return None
    return sum(sum(v) / len(v) for v in by.values()) / len(by)
