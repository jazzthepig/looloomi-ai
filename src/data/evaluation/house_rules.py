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

RULE_SETS = {"T370": T370, "RV2": RV2, "EXPOSURE": EXPOSURE, "PORTFOLIO": PORTFOLIO}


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
