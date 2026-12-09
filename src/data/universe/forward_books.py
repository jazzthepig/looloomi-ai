"""另外两本前向账本,与 World50 账本同日(2026-12-31)开账、在同一个周更循环里记(book 段之后)。

1. **山寨龙头腿**(alt_leaders,台账 S-589 的前向预注册;Jazz 10-16「山寨只拿基本面和资金面好的龙头」):
   宇宙 = CIS 正式序列(cis_official_daily)里的加密名,去掉 BTC(在核心里)与稳定 / 包装币;每 28 天调仓。
   龙头门槛 = 当日市值前 15,且 13 周年化波动 ≤ 宇宙中位数 × 1.5,且 13 周流通量增幅 ≤ 10%(流通量 = 市值 / 价格)。
   打分 = 秩(F) + 秩(O) + 秩(市值) − 秩(vol13),在门槛内算;取前 6 名等权。
   臂:TOP6(规则)· FO6(S-591:同一道门,只按秩 F + 秩 O 挑前 6 —— v1 的打分在门里又把最大最稳的选回来)·
   GATE_EW(门槛内全部等权,对照)· ETH(只持 ETH,对照)。随机 6 名的对照在评估时从 GATE_EW 的成员重抽,不存。
2. **灵活配置组合**(flex,S-585 之后的 v1;Jazz 10-16「维持」):加密腿 = ① 的前向(core_cap_daily cap_a1_u),
   World50 腿 = World50 账本 EW×Mom,现金腿收益记 0(保守,注明);每个记账日回到 35 / 50 / 15(两本账的组合,这一层不计成本)。
   引擎版(S-585)没过,不记。

写什么:forward_book_holdings(调仓日 × 账本 × 臂 × 成分的目标权重)、forward_book_nav(工作日 × 账本 × 臂的净值,开账 = 1,写一次不再改)。
FORWARD_START 之前:不写,只在循环 detail 里放「如果今天调仓,龙头腿选谁」。
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

FORWARD_START = "2026-12-31"
FREEZE_DAYS = 2
ALT_EVERY_DAYS = 28
ALT_TOP_MCAP, ALT_PICK, ALT_VOL_MULT, ALT_SUPPLY_MAX = 15, 6, 1.5, 0.10
CRYPTO_CLASSES = ("L1", "L2", "DeFi", "Infrastructure", "RWA", "Memecoin", "Gaming", "Crypto")
EXCLUDE = {"BTC", "USDT", "USDC", "DAI", "USDE", "FDUSD", "PYUSD", "USDS", "WBTC", "WETH", "STETH", "WSTETH", "PAXG", "XAUT"}
FLEX_WEIGHTS = {"crypto": 0.35, "world50": 0.50, "cash": 0.15}
COST_CRYPTO = 20 / 1e4
RULE_ALT = "alt_leaders_v1:S-589(前 15、波动 ≤ 中位数 × 1.5、流通量 13 周增幅 ≤ 10%;秩 F + O + 市值 − vol13;前 6 等权;28 天)"
RULE_FO6 = "alt_leaders_fo6:S-591(门同 S-589;秩 F + O,同分市值大者先;前 6 等权;28 天)"
ALT_ARMS = ("TOP6", "FO6", "GATE_EW", "ETH")
RULE_FLEX = "flex_v1:加密 ① cap_a1_u 35% / World50 EW×Mom 50% / 现金 15%(收益 0),每周回到目标"
#: S-600(Jazz 10-16「跌破就空仓,熊市赚了就跑,或者开空」):Trader Tom 交易层前向纸面账本,不等 12-31,今天开账
TOM_START = "2026-10-16"
TOM_WARM_FROM = "2024-01-01"     # 规则要 200 天历史;起算日固定 ⇒ 开账那天的状态可复现
#: (资产, 熊市做法, 空头仓位, 出场, 波动率缩放)。X1V = S-601 在没看过的 12 个币上回撤全部变浅的那一版(破 20 日低即平 + 波动率缩放)
TOM_ARMS = {"BTC_H": ("BTC", None, 0.0, "ma", False), "BTC_F": ("BTC", "flat", 0.0, "ma", False), "BTC_FB": ("BTC", "rally", 0.0, "ma", False),
            "BTC_S50": ("BTC", "short", -0.5, "ma", False), "BTC_X1V": ("BTC", "rally", 0.0, "l20", True),
            "ETH_H": ("ETH", None, 0.0, "ma", False), "ETH_F": ("ETH", "flat", 0.0, "ma", False), "ETH_FB": ("ETH", "rally", 0.0, "ma", False),
            "ETH_S50": ("ETH", "short", -0.5, "ma", False), "ETH_X1V": ("ETH", "rally", 0.0, "l20", True),
            "CORE_H": ("CORE", None, 0.0, "ma", False), "CORE_F": ("CORE", "flat", 0.0, "ma", False), "CORE_FB": ("CORE", "rally", 0.0, "ma", False),
            "CORE_X1V": ("CORE", "rally", 0.0, "l20", True)}
#: S-604 + Jazz 10-18(风险事件,「你看看怎么配」):灵活组合按回撤档位配 —— 加密腿 = tom_trader 的 ① X1V,股票 = ACWI(World50 开账前的替身),黄金 = XAUUSD,现金 0;
#: 21 个交易日回到目标。T25 = 最差 5% 回撤 −25% 档(执行器跑稳前用这一档),T35 = −35% 档(悲观摩擦列),H_T25 = 加密持有的 −25% 档作对照
FLEX_X1V_ARMS = {"T25": ({"crypto": 0.30, "equity": 0.30, "gold": 0.20}, "CORE_X1V"),
                 "T35": ({"crypto": 0.40, "equity": 0.40, "gold": 0.20}, "CORE_X1V"),
                 "H_T25": ({"crypto": 0.10, "equity": 0.30, "gold": 0.20}, "CORE_H")}
FLEX_REB_DAYS = 21
RULE_FLEX_X1V = "flex_x1v_v1:S-604(加密 ① X1V / ACWI / XAUUSD / 现金,21 个交易日再平衡,10bp)"
#: S-797(11-10,Jazz「根据风格矢量和对应应用策略优化之前跑过的组合,没通就打通」):第 7b 段的第一条边 —— 天气 → 风格矢量 → 权重。
#: 三条影子臂,都不动钱;同一个核 `flex_alloc.dynamic_mix_nav`(回放用同一个):T25_K = 常数 T25(同一记账,作对照)、
#: RB_T25 = 风险预算(波动倒数、与 T25 同事前风险)、STYLE_T25 = 风格矢量(此刻天气下有优势的腿 ±10pp)。
#: 腿的历史只从前向起算 ⇒ RB 要 40 个共同日才离开 T25;STYLE 读回放末端**冻结**的风格表,研究落地前为 None(= T25)。
#: T-327 再加一条常数对照臂 T20_K(见下),四条都在同一条流水线上记。
FLEX_DYN_ARMS = ("T25_K", "RB_T25", "STYLE_T25")
#: S-797 后果条款「无论判定都冻结」:T-318 回放(2023-01-03 → 2026-10-30,961 个共同日)在全部数据上估出的日均收益(小数);
#: T-320 盲复算到最后一次调仓(10-09)的表逐格同向。回放判 ❌(STYLE 五条全挂),这里只供影子臂前向记 —— 不动钱。
#: 冻结表从这天起生效(之前的调仓一律 T25)—— 前向是「只追加」的:表要是从开账日起算,重算出的路径会和已写的行接不上缝。
STYLE_FROM = "2026-11-10"
STYLE_TABLE_FROZEN: Optional[dict] = {
    "crypto": {"all": 0.001490420899, "up_cold": 0.002910383629, "up_hot": 0.002812127774, "down_cold": -0.0003781174954, "down_hot": -0.0010664395},
    "equity": {"all": 0.0007361101855, "up_cold": 0.0007681545143, "up_hot": 0.0008987992108, "down_cold": 0.0008146577755, "down_hot": -0.0007186149443},
    "gold": {"all": 0.0008611723532, "up_cold": 0.000561456075, "up_hot": 0.0007155140031, "down_cold": 0.001035640862, "down_hot": 0.00180884936},
}
RULE_FLEX_DYN = "flex_dyn_v1:S-797(同腿;21 个共同日调仓;T25_K 常数 / RB 波动倒数同风险 / STYLE 冻结风格表 ±10pp;偏离预算 加密 0–0.9、股金 ±10pp)"
#: T-327(11-10 预注册):常数对照臂 **T20_K** —— 加密 20% / 股 30% / 金 20%(余下 30% 是现金,收益 0)。
#: 为什么要有它:前向只有 T25_K(30/30/20)与 RB_T25 并排;S-800 / S-801 的复核里「常数 20/30/20」
#: 在 W1 反而比 RBv2 好 —— 只看 T25_K,会把 RB 的超额误读成「机制」的功劳。这条臂把那个常数配比也摆上前向,三条并排。
#: **权重与建臂日写死在这里**:不引用 `BASE_T25` / `rb_weights` / `BOUNDS`,所以 RBv2 以后怎么改,
#: 这条臂的权重与起点都不动(前向账本只追加、不改写)。常数臂没有拟合出来的参数(零自由度),
#: 所以与 T25_K 同起点记账(照 T25_K 的建臂方式)才并排可比;建臂日之后才写,之前不写。
T20_K_WEIGHTS: dict[str, float] = {"crypto": 0.20, "equity": 0.30, "gold": 0.20}
T20_K_FROM = "2026-10-16"        # 建臂日:与 T25_K 同一起点(照 T25_K 的建臂方式),写死
#: 影子臂全集 = S-797 的三条 + T-327 的常数对照臂
FLEX_DYN_ARMS_ALL = FLEX_DYN_ARMS + ("T20_K",)
#: S-815(11-11,Jazz「put them up together … so that we can actually make money」):整合账本的第一条前向臂 ——
#: RBv2 的权重 + **闲置现金按稳定币借贷利率计息**(`carry_hl_daily` 的 stable_lend 臂,S-749 的那把尺;真钱账户 11-10 有 54% 是 0 收益的 USDC)。
#: 只多一件事:现金不再记 0。借贷那天的数还没写 ⇒ 那天不写(不拿 0 利息顶上,写了就改不了)。R-v2 的叠加在回放里量(T-342),前向等它有净值表。
HOUSE_ARM = "RB_T25_Y"
HOUSE_FROM = "2026-11-11"
RULE_FLEX_HOUSE = "flex_house_v1:S-815(= RB_T25 的权重与调仓;现金余额按 stable_lend 日收益计息,按日历日复利;建臂 2026-11-11)"
RULE_FLEX_T20K = ("flex_t20k_v1:T-327(建臂日 2026-10-16;常数 加密 0.20 / 股 0.30 / 金 0.20;余 30% 现金收益 0;"
                  "同腿同核同成本 20bp;21 个共同日调仓;权重写死,不随 RBv2 变)")
RULE_TOM = "tom_trader_v2:S-600 / S-601(多头 >200 日线且破 20 日高,盈利加仓到 1.3;跌破即平;F 空仓 / FB 反弹 0.5 +15% 止盈 / S50 开空 −20% 止盈 / X1V 破 20 日低即平 + 波动率缩放)"
#: **Project X**(Jazz 11-30:「我们开发的系统和策略,还有规则不因为我们现在小而改变。但我们可以把我们放开波动的 version 称作 project x」):
#: 生产的规则一条不动;Project X 是并行的另一本前向账 —— 同一个核、同一组输入,每条臂只写明放开了哪一条规则,只记分、不动钱(真钱要 Jazz 签)。
#: v1:PX_CORE_X1 = CORE_X1V 去掉波动率缩放(S-946:① 面板 2019–23 年化 +14pp、最大回撤几乎一样;单资产三分之二变差 ⇒ 按登记不过 ——
#: 这是 Jazz 的 ⓪ 下注,不是检验通过)。
PX_BOOK = "project_x"
PX_START = "2026-11-30"
PX_ARMS = {"PX_CORE_X1": ("CORE", "rally", 0.0, "l20", False)}
RULE_PX = ("project_x_v1:Jazz 11-30(放开波动的版本);PX_CORE_X1 = TOM_ARMS['CORE_X1V'] 去掉波动率缩放(vol=False),"
           "其余规则、输入、预热起点(TOM_WARM_FROM)一字不动;S-946")
#: T-406(Jazz 11-15「向前建」):**状态敞口前向账** —— 两条只有研究回测的策略搬成生产纯函数,每天记一行。
#: 臂 `R6` = 三态敞口(S-823:明显向上 +1.0 / 不明确 +0.3 / 明显向下 −0.3;d 收盘定、d+1 生效;换敞口 10bp;空头收资金费)。
#: 臂 `GATE_S15_V2` / `GATE_S30_V2`(v1 = `GATE_S15` / `GATE_S30`,11-19 作废)= 闸门关着时空大盘(S-819:majors 200 日线闸门**关着**时,空 BTC/ETH 50/50,规模 s;
#: 闸门用**前一天**的;翻转当天扣 5bp × s;空头收资金费)。
#: 闸门序列 = `state_arms.majors_gate_from_ret`(`style_index_pit_daily` 的 eq.majors / eq.cap)——
#: 与研究 `t310_slots.load_gate` 在重叠历史上**逐日相同**(测试 `tests/test_state_arms.py` 证明)。
STATE_ARMS_START = "2026-11-16"          # 起算日:合并(2026-11-15)之后的第一个 UTC 日
STATE_ARMS_WARM_FROM = "2024-01-01"      # 起算前的历史:R6 要 230 天(200 日均线 + 30 日斜率),闸门要 200 天
#: S-898 补二(Jazz 11-23):v1 的 `GATE_S15` / `GATE_S30` 在 2026-11-19 作废 —— 11-20 / 21 / 22 三行是价缺记成的假零
#: (只有资金费);那些行已进锚,**不删不改、不再续写**。另开 v2 两条臂,11-19 收盘 NAV = 1,规则与核不变。
GATE_V1_VOIDED = ("GATE_S15", "GATE_S30")
GATE_V2_START = "2026-11-19"
STATE_ARMS_ARMS = ("R6", "GATE_S15_V2", "GATE_S30_V2")
GATE_S = {"GATE_S15_V2": 0.15, "GATE_S30_V2": 0.30}
RULE_STATE_ARMS = ("state_arms_v1:T-406(R6 = S-823 三态敞口 明显向上 +1.0 / 不明确 +0.3 / 明显向下 −0.3,"
                   "d 收盘定 d+1 生效,换敞口 10bp,空头收资金费;GATE_S15 / GATE_S30 = S-819 闸门关着时空大盘 "
                   "BTC/ETH 50/50,规模 s,闸门用前一天的,翻转扣 5bp×s,空头收资金费;起算 2026-11-16)")
RULE_GATE_V2 = ("state_arms_v1 / gate v2:S-819 闸门关着时空大盘(规则与核同 v1);2026-11-19 收盘另开 —— "
                "v1 的 11-20 → 11-22 三行是价缺记成的 0,作废不改(S-898 补二,Jazz 11-23)")
WRITES_TABLES = ("forward_book_holdings", "forward_book_nav")
WRITES_COLUMNS = {
    "forward_book_holdings": ("book", "arm", "as_of", "key", "weight", "note", "rule"),
    "forward_book_nav": ("book", "arm", "d", "nav", "ret", "as_of", "rule"),
}


# ── 纯函数 ──────────────────────────────────────────────────────────────────

def _ranks(vals: list[float]) -> list[float]:
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    r = [0.0] * len(vals)
    for pos, i in enumerate(order):
        r[i] = float(pos)
    return r


def alt_select(rows: list[dict]) -> dict[str, Any]:
    """rows = [{sym, f, o, mcap, vol13, sup13}]。返回 {"gate": [...], "top": [...], "scores": {...}}。纯函数。"""
    ok = [r for r in rows if r["sym"].upper() not in EXCLUDE
          and all(r.get(k) is not None and math.isfinite(r[k]) for k in ("f", "o", "mcap", "vol13", "sup13"))]
    if not ok:
        return {"gate": [], "top": [], "scores": {}, "fo6": [], "fo_scores": {}}
    vols = sorted(r["vol13"] for r in ok)
    med = vols[len(vols) // 2] if len(vols) % 2 else (vols[len(vols) // 2 - 1] + vols[len(vols) // 2]) / 2
    top = sorted(ok, key=lambda r: -r["mcap"])[:ALT_TOP_MCAP]
    gate = [r for r in top if r["vol13"] <= ALT_VOL_MULT * med and r["sup13"] <= ALT_SUPPLY_MAX]
    if not gate:
        return {"gate": [], "top": [], "scores": {}, "fo6": [], "fo_scores": {}}
    rf, ro, rm, rv = (_ranks([r[k] for r in gate]) for k in ("f", "o", "mcap", "vol13"))
    sc = {r["sym"]: rf[i] + ro[i] + rm[i] - rv[i] for i, r in enumerate(gate)}
    pick = sorted(gate, key=lambda r: (-sc[r["sym"]], -r["mcap"]))[:ALT_PICK]
    fo = {r["sym"]: rf[i] + ro[i] for i, r in enumerate(gate)}                        # S-591:门负责「龙头」,挑选只看 F 与 O
    pick_fo = sorted(gate, key=lambda r: (-fo[r["sym"]], -r["mcap"]))[:ALT_PICK]
    return {"gate": [r["sym"] for r in gate], "top": [r["sym"] for r in pick], "scores": sc,
            "fo6": [r["sym"] for r in pick_fo], "fo_scores": fo}


def vol_and_supply(series: list[tuple[str, float, float]], as_of: str) -> tuple[Optional[float], Optional[float]]:
    """series = [(d, price, mcap)] 旧 → 新。13 周(91 天)年化波动与流通量增幅;不够 ⇒ None。纯函数。"""
    pts = [(d, p, m) for d, p, m in series if d <= as_of and p and p > 0]
    if len(pts) < 70:
        return None, None
    last = [x for x in pts if x[0] > (date.fromisoformat(as_of) - timedelta(days=91)).isoformat()]
    lr = [math.log(b[1] / a[1]) for a, b in zip(last, last[1:])]
    vol = (sum((x - sum(lr) / len(lr)) ** 2 for x in lr) / (len(lr) - 1)) ** 0.5 * math.sqrt(365) if len(lr) > 30 else None
    base = [x for x in pts if x[0] <= (date.fromisoformat(as_of) - timedelta(days=91)).isoformat()]
    if not base or not base[-1][2] or not pts[-1][2]:
        return vol, None
    units0, units1 = base[-1][2] / base[-1][1], pts[-1][2] / pts[-1][1]
    return vol, units1 / units0 - 1


def rebalance_dates(first: str, last: str, every: int = ALT_EVERY_DAYS) -> list[str]:
    out, d = [], date.fromisoformat(first)
    while d.isoformat() <= last:
        out.append(d.isoformat())
        d += timedelta(days=every)
    return out


def flex_step(nav_prev: float, r_crypto: float, r_world50: float) -> float:
    w = FLEX_WEIGHTS
    return nav_prev * (1 + w["crypto"] * r_crypto + w["world50"] * r_world50)


# ── 读库 ────────────────────────────────────────────────────────────────────

async def _get_all(tail: str) -> list[dict]:
    from src.data.universe.world50_book import _get_all as g
    return await g(tail)


def _shift(d: str, days: int) -> str:
    return (date.fromisoformat(d) + timedelta(days=days)).isoformat()


async def alt_inputs(as_of: str) -> list[dict]:
    rows = await _get_all("cis_official_daily?select=symbol,d,pillar_f,pillar_o,asset_class"
                          f"&d=gte.{_shift(as_of, -3)}&d=lte.{as_of}&order=d")
    latest: dict[str, dict] = {}
    for r in rows:
        if r.get("asset_class") in CRYPTO_CLASSES:
            latest[r["symbol"]] = r
    out = []
    for sym, r in latest.items():
        px = await _get_all(f"asset_mcap_daily?select=d,price,mcap&symbol=eq.{sym}"
                            f"&d=gte.{_shift(as_of, -100)}&d=lte.{as_of}&order=d")
        ser = [(x["d"], float(x["price"]), float(x["mcap"]) if x.get("mcap") else None) for x in px if x.get("price")]
        vol, sup = vol_and_supply(ser, as_of)
        mc = ser[-1][2] if ser else None
        out.append({"sym": sym, "f": r.get("pillar_f"), "o": r.get("pillar_o"), "mcap": mc, "vol13": vol, "sup13": sup})
    return out


async def prices(keys: list[str], start: str, end: str) -> dict[str, list[tuple[str, float]]]:
    out = {}
    for k in keys:
        rows = await _get_all(f"asset_mcap_daily?select=d,price&symbol=eq.{k}&d=gte.{start}&d=lte.{end}&order=d")
        out[k] = [(r["d"], float(r["price"])) for r in rows if r.get("price")]
    return out


async def tom_inputs(end: str) -> tuple[dict, dict]:
    """收盘:BTC / ETH = asset_mcap_daily;CORE = ① cap_a1_u 的回放 NAV(multiplier_daily core_u_replay)。
    资金费:funding_history 币安永续按天求和 × 365(CORE 用 BTC 的)。"""
    import pandas as pd
    px = await prices(["BTC", "ETH"], TOM_WARM_FROM, end)
    closes = {k: pd.Series([v for _, v in pts], index=pd.to_datetime([d for d, _ in pts])) for k, pts in px.items() if pts}
    core = await _get_all(f"multiplier_daily?select=d,nav&arm=eq.core_u_replay&d=gte.{TOM_WARM_FROM}&d=lte.{end}&order=d")
    if core:
        closes["CORE"] = pd.Series([float(r["nav"]) for r in core], index=pd.to_datetime([r["d"] for r in core]))
    fund = {}
    for sym in ("BTC", "ETH"):
        rows = await _get_all(f"funding_history?select=funding_time,funding_rate&venue=eq.binance_perp&symbol=eq.{sym}"
                              f"&funding_time=gte.{TOM_WARM_FROM}&order=funding_time")
        if rows:
            df = pd.DataFrame(rows)
            df["d"] = pd.to_datetime(df["funding_time"].str[:10])
            fund[sym] = df.groupby("d")["funding_rate"].sum().astype(float) * 365
    fund["CORE"] = fund.get("BTC")
    return closes, fund


def mix_nav(legs: dict[str, "Any"], weights: dict[str, float], reb: int = FLEX_REB_DAYS, cost: float = COST_CRYPTO):
    """纯函数。legs:{腿: NAV Series},取共同日期;恒定配比,每 reb 个共同日期回到目标(换手 × cost),现金收益 0。
    返回从第一个共同日期起 = 1 的 NAV Series。"""
    import pandas as pd
    df = pd.concat({k: v for k, v in legs.items()}, axis=1).dropna().sort_index()
    if df.empty:
        return pd.Series(dtype=float)
    r = df.pct_change().iloc[1:]
    tgt = pd.Series(weights, dtype=float)
    hold = tgt.copy()
    nav, out = 1.0, {df.index[0]: 1.0}
    for i, (d, row) in enumerate(r.iterrows(), start=1):
        if i % reb == 0:
            nav *= 1 - float((hold - tgt).abs().sum()) * cost
            hold = tgt.copy()
        g = float((hold * row[hold.index]).sum())
        nav *= 1 + g
        grown = hold * (1 + row[hold.index])
        hold = grown / (1 + g)                                  # 权重按当日涨跌漂移;现金 1 − Σ 不动
        out[d] = nav
    return pd.Series(out)


FLEX_TRADFI = (("ACWI", "equity"), ("XAUUSD", "gold"))


def last_weekday(cutoff: str) -> str:
    """纯函数。≤ cutoff 的最后一个工作日(周一至周五;不管节假日 —— 节假日那天腿上本来就没有行,共同日期会跳过它)。"""
    import pandas as pd
    d = pd.Timestamp(cutoff)
    while d.weekday() >= 5:
        d -= pd.Timedelta(days=1)
    return d.date().isoformat()


async def _flex_tradfi_legs(cutoff: str) -> dict[str, "Any"]:
    """股票腿 ACWI、黄金腿 XAUUSD 的日收盘(TOM_START 起)。

    10-18 实测:这两个只由 World50 的周更整段重取写入(6 天一轮),`ohlcv_daily` 停在 10-15,
    灵活组合三条臂一行都写不出来(「腿还没有前向数据」)。腿落后于最后一个工作日时,
    就地把**从开账前一周起**的整段重取一次 —— 走既有的 `tradfi_history.refresh_one`(EODHD,复权),
    不新增取数入口;整段而不是只补最后几天,是为了让窗口里所有行同一个复权口径(否则分红日前后会出一道缝)。"""
    import pandas as pd
    want = last_weekday(cutoff)

    async def read():
        out = {}
        for sym, leg in FLEX_TRADFI:
            rows = await _get_all(f"ohlcv_daily?select=trade_date,close&source=eq.eodhd&symbol=eq.{sym}&trade_date=gte.{TOM_START}&order=trade_date")
            out[leg] = pd.Series({pd.Timestamp(x["trade_date"]): float(x["close"]) for x in rows if x.get("close")})
        return out
    tf = await read()
    stale = [sym for sym, leg in FLEX_TRADFI if tf[leg].empty or tf[leg].index[-1].date().isoformat() < want]
    if stale:
        from src.data.market.tradfi_history import refresh_one
        from src.data.universe.world50 import BENCHMARKS, CANDIDATES
        by_key = {c.key: c for c in (*BENCHMARKS, *CANDIDATES)}
        start = (pd.Timestamp(TOM_START) - pd.Timedelta(days=7)).date().isoformat()
        for sym in stale:
            if sym in by_key:
                await refresh_one(by_key[sym], start=start)
        tf = await read()
    return tf


async def run_flex_x1v(cutoff: str) -> dict[str, Any]:
    """S-604 灵活组合前向:每次从 TOM_START 起整段重算(纯函数、可复现),只追加没写过的天。"""
    import pandas as pd
    from src.api.store import supabase_upsert_table
    if cutoff <= TOM_START:
        return {"ok": True, "waiting": f"从 {TOM_START} 收盘起"}
    have_rows = await _get_all("forward_book_nav?select=arm,d,nav&book=eq.flex_x1v&order=d")
    have = {(r["arm"], r["d"]): float(r["nav"]) for r in have_rows}
    tom = await _get_all(f"forward_book_nav?select=arm,d,nav&book=eq.tom_trader&d=gte.{TOM_START}&order=d")
    tnav: dict[str, dict] = {}
    for r in tom:
        tnav.setdefault(r["arm"], {})[r["d"]] = float(r["nav"])
    tf = await _flex_tradfi_legs(cutoff)
    rows_n, notes = [], []
    for arm, (w, crypto_arm) in FLEX_X1V_ARMS.items():
        c = tnav.get(crypto_arm)
        if not c or tf["equity"].empty or tf["gold"].empty:
            notes.append(f"{arm}: 腿还没有前向数据")
            continue
        legs = {"crypto": pd.Series({pd.Timestamp(d): v for d, v in c.items()}), "equity": tf["equity"], "gold": tf["gold"]}
        nav = mix_nav(legs, w)
        nav = nav[nav.index <= pd.Timestamp(cutoff)]
        done = sorted(d for (a, d) in have if a == arm)
        # 12-09:新行的 ret 对表里的上一行算(见 project_x.append_rows 的说明)—— 表里 nav 的日变化 = ret
        prev, stored = None, (have[(arm, done[-1])] if done else None)
        for d, v in nav.items():
            ds = d.date().isoformat()
            if not (done and ds <= done[-1]):
                base = stored if stored and stored > 0 else prev
                rows_n.append({"book": "flex_x1v", "arm": arm, "d": ds, "nav": float(v),
                               "ret": (float(v) / base - 1) if base else None, "as_of": TOM_START, "rule": RULE_FLEX_X1V})
                stored = None
            prev = float(v)
    dyn = await _flex_dynamic_rows(tnav.get(FLEX_X1V_ARMS["T25"][1]), tf, have, cutoff)
    rows_n += dyn["rows"]
    notes += dyn["notes"]
    if rows_n:
        wr = await supabase_upsert_table("forward_book_nav", rows_n, on_conflict="book,arm,d")
        if not wr.ok:
            return {"ok": False, "why": f"写 forward_book_nav 失败:{(wr.why or '')[:160]}"}
    return {"ok": True, "nav_written": len(rows_n), "dyn_weights": dyn["weights"], **({"notes": notes} if notes else {})}


async def rb_leg_returns(as_of: str, lookback_days: int = 150) -> "Any":
    """Jazz 11-10(T25 是推荐比例、像保险组合一样在带内灵活)+ S-801:真钱 T25 每个再平衡日由 RBv2 定权重,
    用的三条腿与研究同口径 —— 加密 = `TOM_ARMS['CORE_X1V']` 规则作用于 ① NAV(与 tom_trader 同一个核,含空仓期),
    股 = eodhd ACWI,金 = eodhd XAUUSD;只到 as_of,共同日期。返回日收益 DataFrame(列 crypto / equity / gold)。"""
    import pandas as pd
    from src.data.signals.tom import trade_path, trade_returns
    key, bear, size, exit_mode, vol = TOM_ARMS["CORE_X1V"]
    closes, fund = await tom_inputs(as_of)
    c = closes.get(key)
    if c is None or len(c) < 260:
        raise RuntimeError(f"{key} 收盘不足,算不了加密腿")
    crypto = trade_returns(c, trade_path(c, bear, size, exit_mode, vol), fund.get(key))
    start = (pd.Timestamp(as_of) - pd.Timedelta(days=lookback_days)).date().isoformat()
    legs = {"crypto": crypto}
    for sym, leg in FLEX_TRADFI:
        rows = await _get_all(f"ohlcv_daily?select=trade_date,close&source=eq.eodhd&symbol=eq.{sym}"
                              f"&trade_date=gte.{start}&trade_date=lte.{as_of}&order=trade_date")
        px = pd.Series({pd.Timestamp(x["trade_date"]): float(x["close"]) for x in rows if x.get("close")}).sort_index()
        legs[leg] = px.pct_change()
    df = pd.concat(legs, axis=1).dropna().sort_index()
    return df[(df.index >= pd.Timestamp(start)) & (df.index <= pd.Timestamp(as_of))]


async def _flex_dynamic_rows(crypto_nav: Optional[dict], tf: dict, have: dict, cutoff: str) -> dict[str, Any]:
    """S-797 三条影子臂(T25_K / RB_T25 / STYLE_T25)+ T-327 的常数对照臂 T20_K 的 NAV 行;只追加没写过的天。
    天气取 `state_daily` 面板(与 `book_vectors` 同口径)。T20_K 的权重与建臂日写死在本模块顶上的常量里。"""
    import pandas as pd
    from src.data.universe import flex_alloc as fa
    out: dict[str, Any] = {"rows": [], "notes": [], "weights": {}}
    if not crypto_nav or tf["equity"].empty or tf["gold"].empty:
        out["notes"].append("S-797 影子臂:腿还没有前向数据")
        return out
    legs = {"crypto": pd.Series({pd.Timestamp(d): v for d, v in crypto_nav.items()}), "equity": tf["equity"], "gold": tf["gold"]}
    st = await _get_all(f"state_daily?select=d,feature,value&entity=eq.panel&feature=in.(dist_200,vratio_30_180)&d=gte.{TOM_START}&order=d")
    by: dict[str, dict] = {}
    for r in st:
        by.setdefault(str(r["d"])[:10], {})[r["feature"]] = r.get("value")
    weather = {d: fa.weather_of(v.get("dist_200"), v.get("vratio_30_180")) for d, v in by.items()}
    fns = {"T25_K": lambda hist, d: fa.BASE_T25,
           "RB_T25": lambda hist, d: fa.rb_weights(hist),
           "STYLE_T25": lambda hist, d: (fa.style_weights(STYLE_TABLE_FROZEN, weather.get(d.date().isoformat()))
                                         if d.date().isoformat() >= STYLE_FROM else fa.BASE_T25),
           # T20_K:常数臂,每次都返回同一份写死的权重(复制一份,免得下游改到模块常量)
           "T20_K": lambda hist, d: dict(T20_K_WEIGHTS)}
    # 建臂日:只有 T20_K 有(写死);其余三条跟原来一样,从腿的第一个共同日记
    starts = {"T20_K": pd.Timestamp(T20_K_FROM)}
    rules = {"T20_K": RULE_FLEX_T20K}
    # S-815:整合臂 = RB 的权重 + 现金计息。借贷序列读不到 / 还没有 ⇒ 这条臂这一轮不写,说明原因(读不到 ≠ 利息为 0)
    lend = pd.Series(dtype=float)
    try:
        lr = await _get_all(f"carry_hl_daily?select=d,ret&arm=eq.stable_lend&d=gte.{HOUSE_FROM}&order=d")
        lend = pd.Series({pd.Timestamp(r["d"]): float(r["ret"]) for r in lr if r.get("ret") is not None})
    except Exception as e:                                       # noqa: BLE001
        out["notes"].append(f"{HOUSE_ARM}: 借贷序列读不到({type(e).__name__})")
    arms = list(FLEX_DYN_ARMS_ALL)
    if not lend.empty:
        fns[HOUSE_ARM], starts[HOUSE_ARM], rules[HOUSE_ARM] = fns["RB_T25"], pd.Timestamp(HOUSE_FROM), RULE_FLEX_HOUSE
        arms.append(HOUSE_ARM)
    elif not any(HOUSE_ARM in n for n in out["notes"]):
        out["notes"].append(f"{HOUSE_ARM}: {HOUSE_FROM} 起还没有借贷日收益")
    for arm in arms:
        house = arm == HOUSE_ARM
        nav, log = fa.dynamic_mix_nav(legs, fns[arm], reb=FLEX_REB_DAYS, cost=COST_CRYPTO, start=starts.get(arm),
                                      cash_ret=lend if house else None)
        nav = nav[nav.index <= pd.Timestamp(cutoff)]
        if house:
            nav = nav[nav.index <= lend.index.max()]             # 利息还没出的那天先不写
        out["weights"][arm] = log[-1] if log else None
        done = sorted(d for (a, d) in have if a == arm)
        prev, stored = None, (have[(arm, done[-1])] if done else None)      # 12-09:同上,ret 对表里的上一行算
        for d, v in nav.items():
            ds = d.date().isoformat()
            if not (done and ds <= done[-1]):
                base = stored if stored and stored > 0 else prev
                out["rows"].append({"book": "flex_x1v", "arm": arm, "d": ds, "nav": float(v),
                                    "ret": (float(v) / base - 1) if base else None, "as_of": TOM_START,
                                    "rule": rules.get(arm, RULE_FLEX_DYN)})
                stored = None
            prev = float(v)
    return out


async def run_tom_trader(cutoff: str) -> dict[str, Any]:
    """S-600 交易层前向:每次从 TOM_WARM_FROM 整段重算敞口(纯函数、可复现),只写 TOM_START 之后还没写过的天;写过的不改。"""
    return await _trend_book(cutoff, "tom_trader", TOM_ARMS, TOM_START, RULE_TOM)


async def run_project_x(cutoff: str) -> dict[str, Any]:
    """Project X(Jazz 11-30):同一个核、同一组输入,只放开波动(`PX_ARMS`);book = project_x,`PX_START` 起只追加,写过的不改。
    趋势臂写完之后再写组合臂 PX_T25_X1 与 ⓪ 票臂 PX_Z0(`project_x.run_extra`;Jazz 11-30「按顺序两个都加了」)。"""
    trend = await _trend_book(cutoff, PX_BOOK, PX_ARMS, PX_START, RULE_PX)
    try:
        extra = await _px_extra(cutoff)
    except Exception as e:  # noqa: BLE001 —— 另外两条臂写不进去不该拖垮趋势臂
        extra = {"ok": False, "why": f"{type(e).__name__}: {str(e)[:160]}"}
    return {**trend, "ok": bool(trend.get("ok")) and bool(extra.get("ok")), "extra": extra}


async def _px_extra(cutoff: str) -> dict[str, Any]:
    from src.data.universe.project_x import run_extra
    return await run_extra(cutoff)


async def _trend_book(cutoff: str, book: str, arms: dict, start: str, rule: str) -> dict[str, Any]:
    """交易层前向账的公用写法(tom_trader 与 project_x 同一份):整段重算敞口,只追加 start 之后还没写过的天。"""
    import pandas as pd
    from src.api.store import supabase_upsert_table
    from src.data.signals.tom import trade_path, trade_returns
    if cutoff <= start:
        return {"ok": True, "waiting": f"交易层前向从 {start} 收盘起"}
    navs = await _get_all(f"forward_book_nav?select=arm,d,nav&book=eq.{book}&order=d")
    have = {(r["arm"], r["d"]): float(r["nav"]) for r in navs}
    # 每小时被 ③ 的循环叫一次:每条臂都已经写到 cutoff ⇒ 不再读价格(只花一次查询)
    last_by_arm = {a: max(d for (x, d) in have if x == a) for a in {x for (x, _) in have}}
    if set(last_by_arm) >= set(arms) and min(last_by_arm.values()) >= cutoff:
        return {"ok": True, "up_to_date": cutoff}
    closes, fund = await tom_inputs(cutoff)
    rows_n, rows_h, notes = [], [], []
    for arm, (key, bear, size, exit_mode, vol) in arms.items():
        c = closes.get(key)
        if c is None or len(c) < 260:
            notes.append(f"{arm}: {key} 收盘不足")
            continue
        g = pd.Series(1.0, index=c.index) if bear is None else trade_path(c, bear, size, exit_mode, vol)
        r = trade_returns(c, g, fund.get(key))
        r = r[(r.index > pd.Timestamp(start)) & (r.index <= pd.Timestamp(cutoff))]
        done = sorted(d for (a, d) in have if a == arm)
        nav = have[(arm, done[-1])] if done else 1.0
        if not done:
            rows_n.append({"book": book, "arm": arm, "d": start, "nav": 1.0, "ret": None, "as_of": start, "rule": rule})
            if bear is not None:
                rows_h.append({"book": book, "arm": arm, "as_of": start, "key": key,
                               "weight": float(g.get(pd.Timestamp(start), float("nan"))), "note": "exposure set at close", "rule": rule})
        for d, x in r.items():
            ds = d.date().isoformat()
            if done and ds <= done[-1]:
                continue
            nav *= 1 + float(x)
            rows_n.append({"book": book, "arm": arm, "d": ds, "nav": nav, "ret": float(x), "as_of": start, "rule": rule})
            if bear is not None:
                rows_h.append({"book": book, "arm": arm, "as_of": ds, "key": key, "weight": float(g.get(d, float("nan"))),
                               "note": "exposure set at close", "rule": rule})
    for t, rows, oc in (("forward_book_nav", rows_n, "book,arm,d"), ("forward_book_holdings", rows_h, "book,arm,as_of,key")):
        if rows:
            w = await supabase_upsert_table(t, rows, on_conflict=oc)
            if not w.ok:
                return {"ok": False, "why": f"写 {t} 失败:{(w.why or '')[:160]}"}
    last = {a: g for a, g in ((h["arm"], h["weight"]) for h in rows_h)}
    return {"ok": not notes, "nav_written": len(rows_n), "exposure_now": last, **({"notes": notes} if notes else {})}


# ── T-406 状态敞口前向账(R6 三态敞口 + 闸门关时空大盘)──────────────────────

async def state_arms_inputs(end: str) -> tuple[dict, dict, Any]:
    """三样输入(全只读):

    - **收盘** BTC / ETH = `asset_mcap_daily`(同 `tom_inputs` 的来路)。
    - **资金费** = `funding_history`(venue=binance_perp)**按天求和、不年化** —— 研究口径
      (`s823_three_state.py` / `s819_gate_short.py` 都是日费率;`tom_inputs` 里那个 ×365 是年化的,不能照抄)。
    - **闸门** = `style_index_pit_daily`(style=eq.majors、weighting=eq.cap)按 `state_arms.majors_gate_from_ret`
      复原水平 → 自己的 200 日均线。与研究 `t310_slots.load_gate` 在重叠历史上逐日相同(测试证明)。
    """
    import pandas as pd
    from src.data.signals.state_arms import majors_gate_from_ret
    px = await prices(["BTC", "ETH"], STATE_ARMS_WARM_FROM, end)
    closes = {k: pd.Series([v for _, v in pts], index=pd.to_datetime([d for d, _ in pts]))
              for k, pts in px.items() if pts}
    fund: dict[str, Any] = {}
    for sym in ("BTC", "ETH"):
        rows = await _get_all(f"funding_history?select=funding_time,funding_rate&venue=eq.binance_perp&symbol=eq.{sym}"
                              f"&funding_time=gte.{STATE_ARMS_WARM_FROM}&order=funding_time")
        if rows:
            df = pd.DataFrame(rows)
            df["d"] = pd.to_datetime(df["funding_time"].str[:10])
            fund[sym] = df.groupby("d")["funding_rate"].sum().astype(float)
    grows = await _get_all("style_index_pit_daily?select=d,ret&style=eq.majors&weighting=eq.cap&order=d")
    r = pd.Series({pd.Timestamp(x["d"]): float(x["ret"]) for x in grows
                   if x.get("ret") is not None and float(x["ret"]) > -0.95}, dtype=float).sort_index()
    gate = majors_gate_from_ret(r)
    return closes, fund, gate


async def run_state_arms(cutoff: str, *, loader=None, reader=None, writer=None) -> dict[str, Any]:
    """T-406 状态敞口前向账:从 `STATE_ARMS_WARM_FROM` 整段重算(纯函数、可复现),
    **只写 `STATE_ARMS_START` 之后还没写过的天;写过的不改**。

    臂:`R6`(S-823 三态敞口)· `GATE_S15_V2` · `GATE_S30_V2`(S-819 闸门关着时空大盘;v1 两条 11-19 作废、不再写)。
    `loader` / `reader` / `writer` 可注入(测试用假的存取函数);不注入就走真库。
    输入不够时**不写**,并在 notes 里说清是哪条臂、缺哪样输入。
    """
    import pandas as pd
    from src.data.signals.state_arms import (basket_funding, basket_returns, gate_calendar,
                                             gate_short_returns, r6_exposure, r6_returns)

    if cutoff <= STATE_ARMS_START:
        return {"ok": True, "waiting": f"状态敞口前向账从 {STATE_ARMS_START} 收盘起"}
    load = loader or state_arms_inputs
    read = reader or (lambda: _get_all("forward_book_nav?select=arm,d,nav&book=eq.state_arms&order=d"))
    if writer is None:
        async def _default_writer(table: str, rows: list, on_conflict: str):  # noqa: ANN001
            from src.api.store import supabase_upsert_table
            w = await supabase_upsert_table(table, rows, on_conflict=on_conflict)
            return bool(w.ok), (w.why or "")
        write = _default_writer
    else:
        write = writer
    closes, fund, gate = await load(cutoff)
    have_rows = await read()
    have = {(r["arm"], r["d"]): float(r["nav"]) for r in (have_rows or []) if r.get("nav") is not None}
    rows_n: list[dict] = []
    rows_h: list[dict] = []
    notes: list[str] = []
    waiting: list[str] = []
    start, cut = pd.Timestamp(STATE_ARMS_START), pd.Timestamp(cutoff)

    def _hold(arm: str, as_of: str, key: str, weight: float, note: str, rule: str = RULE_STATE_ARMS) -> None:
        rows_h.append({"book": "state_arms", "arm": arm, "as_of": as_of, "key": key,
                       "weight": float(weight), "note": note, "rule": rule})

    def _seed(arm: str, seed_d: str = STATE_ARMS_START, rule: str = RULE_STATE_ARMS) -> tuple[float, list[str]]:
        done = sorted(d for (a, d) in have if a == arm)
        if not done:
            rows_n.append({"book": "state_arms", "arm": arm, "d": seed_d, "nav": 1.0,
                           "ret": None, "as_of": seed_d, "rule": rule})
            return 1.0, done
        return have[(arm, done[-1])], done

    # ── 臂 1:R6(S-823 三态敞口)────────────────────────────────────────
    arm = "R6"
    c = closes.get("BTC")
    warm = int((c.index < start).sum()) if c is not None else 0
    if c is None or warm < 230:
        notes.append(f"{arm}: BTC 收盘不足(起算前 {warm} 天,需 ≥ 230 = 200 日均线 + 30 日斜率)")
    elif fund.get("BTC") is None or len(fund.get("BTC")) == 0:
        notes.append(f"{arm}: BTC 资金费缺失(funding_history 读不到)—— 空头腿收不到资金费,不写")
    else:
        e = r6_exposure(c)
        ret, _, _ = r6_returns(c, e, fund.get("BTC"), start=STATE_ARMS_START, end=cutoff)
        ret = ret[(ret.index > start) & (ret.index <= cut)]
        nav, done = _seed(arm)
        if not done:
            w0 = e[e.index <= start]
            _hold(arm, STATE_ARMS_START, "BTC", float(w0.iloc[-1]) if len(w0) else 0.0, "exposure set at close")
        for d, x in ret.items():
            ds = d.date().isoformat()
            if done and ds <= done[-1]:
                continue
            nav *= 1 + float(x)
            rows_n.append({"book": "state_arms", "arm": arm, "d": ds, "nav": nav, "ret": float(x),
                           "as_of": STATE_ARMS_START, "rule": RULE_STATE_ARMS})
            _hold(arm, ds, "BTC", float(e.get(d, 0.0)), "exposure set at close")

    # ── 臂 2/3:闸门关着时空大盘(S-819)────────────────────────────────
    btc, eth = closes.get("BTC"), closes.get("ETH")
    gate_warm = int((gate.index < start).sum()) if gate is not None and len(gate) else 0
    basket = fnd = gcal = None
    if btc is None or eth is None:
        for arm in GATE_S:
            notes.append(f"{arm}: BTC/ETH 收盘缺失,做不了篮子")
    elif gate_warm < 200:
        for arm in GATE_S:
            notes.append(f"{arm}: 闸门历史不足(起算前 {gate_warm} 天,需 ≥ 200)")
    elif fund.get("BTC") is None or fund.get("ETH") is None:
        for arm in GATE_S:
            notes.append(f"{arm}: BTC/ETH 资金费缺失(funding_history 读不到)—— 空头腿收不到资金费,不写")
    else:
        basket = basket_returns({"BTC": btc, "ETH": eth})
        fnd = basket_funding({k: v for k, v in (("BTC", fund.get("BTC")), ("ETH", fund.get("ETH"))) if v is not None})
        gcal = gate_calendar(basket, fnd, gate, start=str((start - pd.Timedelta(days=10)).date()),
                             end=cutoff)
        # S-898:价缺不许变成 0。gate_calendar 把「资金费有、价格没有」的日子按篮子收益 0 记(研究里是对齐周末用的);
        # CG 停订后 11-20 → 11-22 两条臂因此各写了三行只有资金费的假零。只写到 BTC、ETH 收盘都有、且前一天闸门有值的最后一天。
        known_to = min(btc.index.max(), eth.index.max(), gate.index.max() + pd.Timedelta(days=1))
        if known_to < cut:
            waiting.append(f"GATE: 价格 / 闸门只到 {known_to.date()},等源(不把缺的价记成 0)")
        gstart = pd.Timestamp(GATE_V2_START)                  # v2 的起算日(S-898 补二);v1 的行留在库里,不再写
        for arm, s in GATE_S.items():
            sr, closed = gate_short_returns(gcal[0], gcal[1], gcal[2], s)
            w = sr[(sr.index > gstart) & (sr.index <= min(cut, known_to))]
            assert arm not in GATE_V1_VOIDED, "作废的 v1 臂不许再写"
            nav, done = _seed(arm, GATE_V2_START, RULE_GATE_V2)
            if not done:
                cw = closed[closed.index <= gstart]
                wc = float(cw.iloc[-1]) if len(cw) else False
                _hold(arm, GATE_V2_START, "BTC", -s / 2 if wc else 0.0, "gate closed" if wc else "gate open", RULE_GATE_V2)
                _hold(arm, GATE_V2_START, "ETH", -s / 2 if wc else 0.0, "gate closed" if wc else "gate open", RULE_GATE_V2)
            for d, x in w.items():
                ds = d.date().isoformat()
                if done and ds <= done[-1]:
                    continue
                nav *= 1 + float(x)
                rows_n.append({"book": "state_arms", "arm": arm, "d": ds, "nav": nav, "ret": float(x),
                               "as_of": GATE_V2_START, "rule": RULE_GATE_V2})
                cw = bool(closed.get(d, False))
                _hold(arm, ds, "BTC", -s / 2 if cw else 0.0, "gate closed" if cw else "gate open", RULE_GATE_V2)
                _hold(arm, ds, "ETH", -s / 2 if cw else 0.0, "gate closed" if cw else "gate open", RULE_GATE_V2)

    for t, rows, oc in (("forward_book_nav", rows_n, "book,arm,d"),
                        ("forward_book_holdings", rows_h, "book,arm,as_of,key")):
        if rows:
            ok, why = await write(t, rows, on_conflict=oc)
            if not ok:
                return {"ok": False, "why": f"写 {t} 失败:{str(why)[:160]}"}
    return {"ok": not notes, "nav_written": len(rows_n), "holdings_written": len(rows_h),
            **({"notes": notes} if notes else {}), **({"waiting": waiting} if waiting else {})}


# ── 一轮 ────────────────────────────────────────────────────────────────────

async def run_forward_books(today: Optional[str] = None) -> dict[str, Any]:
    from src.api.store import supabase_upsert_table
    from src.data.universe.world50_book import drift, turnover_cost, weekdays
    today = today or datetime.now(timezone.utc).date().isoformat()
    cutoff = _shift(today, -FREEZE_DAYS)
    tom = await run_tom_trader(_shift(today, -1))
    if cutoff < FORWARD_START:
        sel = alt_select(await alt_inputs(cutoff))
        return {"ok": bool(tom.get("ok")), "waiting": f"前向账本从 {FORWARD_START} 起",
                "preview": {"as_of": cutoff, "alt_gate": sel["gate"], "alt_top6": sel["top"], "alt_fo6": sel["fo6"]}, "tom_trader": tom}
    held = await _get_all("forward_book_holdings?select=book,arm,as_of,key,weight&order=as_of")
    navs = await _get_all("forward_book_nav?select=book,arm,d,nav&order=d")
    book: dict[tuple[str, str], dict[str, dict[str, float]]] = {}
    for r in held:
        book.setdefault((r["book"], r["arm"]), {}).setdefault(r["as_of"], {})[r["key"]] = float(r["weight"])
    nav_of = {(r["book"], r["arm"], r["d"]): float(r["nav"]) for r in navs}
    wrote, notes = 0, []
    # 1) 山寨龙头腿
    for q in rebalance_dates(FORWARD_START, cutoff):
        if ("alt_leaders", "TOP6") in book and q in book[("alt_leaders", "TOP6")]:
            continue
        sel = alt_select(await alt_inputs(q))
        if not sel["top"]:
            notes.append(f"alt {q}: 门槛内没有名字")
            break
        targets = {"TOP6": {k: 1 / len(sel["top"]) for k in sel["top"]},
                   "FO6": {k: 1 / len(sel["fo6"]) for k in sel["fo6"]},
                   "GATE_EW": {k: 1 / len(sel["gate"]) for k in sel["gate"]}, "ETH": {"ETH": 1.0}}
        rows_h, rows_n = [], []
        for arm, new in targets.items():
            prev = sorted(d for d in book.get(("alt_leaders", arm), {}) if d < q)
            if prev:
                p = prev[-1]
                px = await prices(sorted(book[("alt_leaders", arm)][p]), _shift(p, -5), q)
                g, drifted, _ = drift(book[("alt_leaders", arm)][p], px, p, q)
                if g is None:
                    notes.append(f"alt {arm} {q}: 上一段没有价")
                    continue
                nav_q = nav_of[("alt_leaders", arm, p)] * g * (1 - turnover_cost(drifted, new, {k: "crypto" for k in new}))
            else:
                nav_q = 1.0
            rule = RULE_FO6 if arm == "FO6" else RULE_ALT
            sc_of = sel["fo_scores"] if arm == "FO6" else sel["scores"]
            rows_h += [{"book": "alt_leaders", "arm": arm, "as_of": q, "key": k, "weight": w,
                        "note": f"score {sc_of.get(k, 0):.1f}" if arm != "ETH" else None, "rule": rule}
                       for k, w in new.items()]
            rows_n.append({"book": "alt_leaders", "arm": arm, "d": q, "nav": nav_q, "ret": None, "as_of": q, "rule": rule})
            book.setdefault(("alt_leaders", arm), {})[q] = new
            nav_of[("alt_leaders", arm, q)] = nav_q
        for t, rows, oc in (("forward_book_holdings", rows_h, "book,arm,as_of,key"), ("forward_book_nav", rows_n, "book,arm,d")):
            w = await supabase_upsert_table(t, rows, on_conflict=oc)
            if not w.ok:
                return {"ok": False, "why": f"写 {t} 失败:{(w.why or '')[:160]}"}
        wrote += len(rows_n)
    for arm in ALT_ARMS:
        hist = book.get(("alt_leaders", arm))
        if not hist:
            continue
        p = max(hist)
        days = [d for d in weekdays(p, cutoff) if ("alt_leaders", arm, d) not in nav_of]
        if not days:
            continue
        px = await prices(sorted(hist[p]), _shift(p, -5), cutoff)
        rows, last_nav = [], nav_of[("alt_leaders", arm, p)]
        for d in days:
            g, _, n = drift(hist[p], px, p, d)
            if g is None or n < len(hist[p]) * 0.8:
                break
            nav = nav_of[("alt_leaders", arm, p)] * g
            rows.append({"book": "alt_leaders", "arm": arm, "d": d, "nav": nav, "ret": nav / last_nav - 1, "as_of": p,
                         "rule": RULE_FO6 if arm == "FO6" else RULE_ALT})
            last_nav = nav
        if rows:
            w = await supabase_upsert_table("forward_book_nav", rows, on_conflict="book,arm,d")
            if not w.ok:
                return {"ok": False, "why": f"写 alt 净值失败:{(w.why or '')[:160]}"}
            wrote += len(rows)
    # 2) 灵活配置组合:两条腿各自的前向净值 → 每个两边都有的工作日
    core = await _get_all(f"core_cap_daily?select=d,nav&arm=eq.cap_a1_u&d=gte.{_shift(FORWARD_START, -7)}&order=d")
    w50 = await _get_all(f"world50_book_nav?select=d,nav&arm=eq.EWxMom&d=gte.{FORWARD_START}&order=d")
    cmap = {r["d"]: float(r["nav"]) for r in core if r.get("nav")}
    wmap = {r["d"]: float(r["nav"]) for r in w50 if r.get("nav")}
    common = sorted(d for d in wmap if d in cmap and FORWARD_START <= d <= cutoff)
    if common:
        done = sorted(d for (b, a, d) in nav_of if b == "flex")
        rows, prev_d = [], (done[-1] if done else None)
        prev_nav = nav_of.get(("flex", "CONST_35_50_15", prev_d), 1.0) if prev_d else None
        for d in common:
            if done and d <= done[-1]:
                continue
            if prev_d is None:
                rows.append({"book": "flex", "arm": "CONST_35_50_15", "d": d, "nav": 1.0, "ret": None, "as_of": d, "rule": RULE_FLEX})
                prev_d, prev_nav = d, 1.0
                continue
            nav = flex_step(prev_nav, cmap[d] / cmap[prev_d] - 1, wmap[d] / wmap[prev_d] - 1)
            rows.append({"book": "flex", "arm": "CONST_35_50_15", "d": d, "nav": nav, "ret": nav / prev_nav - 1, "as_of": prev_d,
                         "rule": RULE_FLEX})
            prev_d, prev_nav = d, nav
        if rows:
            w = await supabase_upsert_table("forward_book_nav", rows, on_conflict="book,arm,d")
            if not w.ok:
                return {"ok": False, "why": f"写 flex 净值失败:{(w.why or '')[:160]}"}
            wrote += len(rows)
    return {"ok": not notes and bool(tom.get("ok")), "nav_written": wrote, "tom_trader": tom, **({"notes": notes} if notes else {})}
