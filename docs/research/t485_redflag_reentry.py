"""T-485 —— 深跌之后,「200 日线下不开新多」这道红旗挡掉的是风险,还是第一段回升?(只读检验)

问题 0(写在最前,不改):
  0a 落在 ③ 敞口层与 ⓪ 的交界 —— 本卡只回答「现行这道门在这种状态下的账户口径代价」,不产生新信号、不进名册。
  0b 读的是反射(价格相对均线),不是因 —— 所以它最多是 pod 的执行细节,不是来源。
  0c 不挑规则机器:被检验的是一条**已经裁定**的规则(12-01 红旗线);对照臂只有一条(50 日均线)、事先写死、不扫参数。

口径 v2(Seth §Seth-1209h 2026-12-09 11:50 UTC 定的 8 处修补;**改于本轮任何数字之前**):
  ① 段有终点:开段 = 没有未关的段、距上次开段 > 180 天、收盘相对 200 日均线 ≤ −30% 的第一天;
     关段 = 开段后第一次收盘 ≥ 200 日均线(= 现行红旗 (a) 的触发日);数据末仍未关 ⇒ 截断段(单列、不进中位)。
     段内最低 = 开段 → 关段的最低收盘。
  ② J3 的「新低」= 进场**当时已知**的最低(开段 → 进场日),不是事后的段内最低。
  ③ 目标日 > 数据末 ⇒ 该格未到期(None),不拿数据末冒充。
  ④ 周日收盘从**被分析的那条序列自己**取;(d) 每段先报 8 条里可读几条,可读 < 5 ⇒ 不可重建 + 缺哪几条。
  ⑤ 进场后最大回撤限在进场后 365 天内,不足标截断。
  ⑥ 日期一律 UTC(datetime.now(timezone.utc))。
  ⑦ selftest 加一条合成序列,直接打 analyse()。
  ⑧ 随机池分两个:P1 = 开段 → 关段的全部日子(J2 用它);P2 = 最低日之后 → 关段(只作描述)。
     抽日期在 P1 内**均匀**(stratum 固定),不按年分层。

五条回场规则(写死,不调):
  (a) 站回 200 日线(现行红旗) / (b) D1 清单回到持有(生产 weekly_structure + 稳定币 30 日转正)/
  (c) 站上 50 日均线(唯一一条 ≤ 60 天的对照臂)/ (d) 吸筹清单 ≥ 5/8(生产 dossier_context.checklists)/
  (e) 开段日起一直持有。
  规则的进场日在**段内**(开段 → 关段)找;找不到 = 这道门在这一段没开。
  账户 = 开段日起在现金;某规则触发后按当日收盘进场、持有 1 单位;之后不再动。
  零信号对照 = 同段 P1 随机进场日 500 次(apparatus.random_dates_like → null_distribution → percentile_of)。

只读:不写任何表、不改 src/、不改任何规则;读库只经仓库的 `_read_all`(SUPABASE_URL / SUPABASE_KEY 环境变量)。
"""
from __future__ import annotations

import asyncio
import bisect
import json
import math
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.data.evaluation.apparatus import (  # noqa: E402
    long_return, null_distribution, percentile_of, random_dates_like,
)
from src.data.evaluation.house_rules import luw_le, underwater  # noqa: E402
from src.data.execution import dossier_context  # noqa: E402

# ── HOUSE_RULES(研究前三问 + 用了哪些规则、改了哪一条)────────────────────────────────────────
HOUSE_RULES = {
    "layer": "③ 敞口层与 ⓪ 的交界 —— 只算「现行这道门在深跌状态下的账户口径代价」;不开新仓、不做空、"
             "不改任何生产表、不改 src/、不新增 pod;结论交 Jazz",
    "ruler": "逐段 × 五条规则:进场日 / 进场价 / 错过的第一段 / 进场后最大回撤 / 开段日起 180 与 365 天账户收益 / "
             "回本天数(house_rules.underwater 的水下天数);外加同段随机进场日 500 次的分位(apparatus)",
    "uses": ["CYCLE"],
    "rulings": {
        "① 只做多现货": "碰到但不改:五条规则全是多头进场路径(测试的是「什么时候可以重新进场」),本卡不开新仓、不做空",
        "条件 = 盯不是单": "碰到但不改:D1 清单与吸筹清单在生产里是「开始盯」;本卡把它们当回场条件来量代价,"
                           "只是回放,不是下单,⓪ 仍是动手的那一层",
        "空单是票、要 ⓪ 签名": "没碰:这本账没有空头腿",
        "不提前止盈": "没碰:账本没有出场 / 止盈规则(进场后一直持有到数据末)",
        "200 日线是红旗线": "碰到但不改:被检验的 (a) 就是现行红旗(只挡、不开新多);50 日均线只作对照臂、不当机会线",
    },
    "varies": {
        "200 日均线的口径": "S-485:生产 dist_200 算在①面板 NAV 上,本卡算在标的自己的收盘上(卡上原文「线约 70,400」);"
                            "生产口径(200 日窗口、≥ 180 点)与「最近 200 个观测」两种都算,段列表按前者(主)、后者单列敏感性",
        "稳定币条件": "S-485:卡上写「D1 清单回到持有 = 周线结构修好 且 稳定币 30 日转正」;稳定币数据从 2019-01-01 起,"
                      "没有数据的段单列「只有结构」,不拿别的段的条件顶替",
        "吸筹清单": "S-485:用生产 dossier_context.checklists 的吸筹八条原定义(没有调过),逐项 yes / no / unreadable;"
                    "unreadable 不当 no;可读 < 5 ⇒ 本段不可重建",
        "段的终点": "S-485(v2,§Seth-1209h 第 1 条):段 = 开段 → 关段(第一次收盘 ≥ 200 日线);数据末仍未关 = 截断段,"
                    "单列、不进中位",
        "随机池": "S-485(v2,§Seth-1209h 第 1 条):J2 用 P1(开段 → 关段的全部日子,均匀抽);"
                  "P2(最低日之后 → 关段)只作描述",
    },
    "lookbacks": {
        "ma_200_red_flag": (200, "veto"),
        "ma_50_control": (50, "enter"),
        "weekly_sma_10w": (70, "veto"),
        "stable_supply_30d": (30, "veto"),
    },
}

# ── 口径常量(写死) ──────────────────────────────────────────────────────────────────────────
SEG_DIST = -0.30            # 收盘相对 200 日均线 ≤ −30% ⇒ 开一段
SEG_COOLDOWN_D = 180        # 距上次开段 > 180 天才开新段
MA200_D, MA50_D = 200, 50
H180, H365 = 180, 365
MAX_DD_DAYS = 365           # 进场后最大回撤只看进场后 365 天
N_NULL = 500                # 随机进场日 500 次
SEED = 485
ACC_YES = 5                 # 吸筹清单 ≥ 5 / 8
ACC_MIN_READABLE = 5        # 可读 < 5 ⇒ 不可重建
LOOKBACK_D = 110            # dossier_context.LOOKBACK_D:build() 读 110 天窗口

OUT_DIR = Path("/Volumes/CometCloudAI/cometcloud-local/research/t485")
CACHE_DIR = OUT_DIR / "cache"
RESULTS_REPO = ROOT / "docs" / "research" / "T-485_redflag_reentry_results.json"
REPORT_REPO = ROOT / "docs" / "research" / "T-485_redflag_reentry.md"

MACRO_NEEDED = ("btc_mvrv", "btc_hash_30d", "ust_2y", "hy_oas",
                "btc_etf_net_flow_usd", "btc_coinbase_premium")
STATE_NEEDED = ("stable_supply_30d", "funding_7d_ann_binance")

RULES = ("a_200d", "b_d1", "c_50d", "d_accum", "e_hold")
RULE_LABEL = {
    "a_200d": "(a) 站回 200 日线(现行红旗)",
    "b_d1": "(b) D1 清单回到持有(周线结构 [+ 稳定币 30 日转正])",
    "c_50d": "(c) 站上 50 日均线(对照臂)",
    "d_accum": "(d) 吸筹清单 ≥ 5/8",
    "e_hold": "(e) 开段日起一直持有",
}

PRE_REGISTERED = """\
## 判据(算之前写下的 —— v2:口径按 §Seth-1209h 补全,补全发生在本轮任何数字之前)

- **J1(对照臂胜)**:(c) 的「开段日起 365 天账户收益」中位数 > (a) 的中位数,**且** (c) 的「进场后最大回撤」中位数
  不比 (a) 差 10 个百分点以上(即中位回撤 (c) ≥ 中位回撤 (a) − 10pp)。
- **J2(红旗比随机更差)**:(a) 相对「同段随机进场日」(**P1 = 开段 → 关段的全部日子**,均匀抽)的分位中位 < 0.5 ——
  深跌之后站回 200 日线进场,比在同一段里随便挑一天进场还差(分位越低越差)。分位用「开段日起 365 天账户收益」;
  目标日 > 数据末 ⇒ 该段未到期、不评。
- **J3(假突破成本)**:(c) 进场之后又创**当时已知**的段内新低(收盘跌破「开段 → 进场日」这段里已知的最低收盘)的段数 ÷ 总段数。

中位只对**完整段**算(数据末仍未关的截断段单列、不进中位);段数少 ⇒ 中位只是摘要,**逐段列表是主产物**;
本卡不改任何规则、不外推成新信号,结论交 Jazz。

**口径修补记录(Seth §Seth-1209h,8 条,全部在本轮任何数字之前改完)**:① 段加终点(开段 → 关段 = 第一次收盘 ≥ 200 日线),
数据末仍未关 = 截断段单列;② J3 的新低改用「进场当时已知」的最低;③ 目标日 > 数据末 ⇒ 未到期(不拿数据末冒充);
④ 周日收盘取自被分析的那条序列自己,(d) 报可读条数(< 5 ⇒ 不可重建);⑤ 进场后最大回撤限在 365 天内;
⑥ 日期一律 UTC;⑦ selftest 加一条打 analyse() 的合成序列;⑧ 随机池分 P1(J2 用)/P2(描述),P1 内均匀抽。
"""

REVISION_NOTE = """\
## 口径修订记录(本轮相对 v1 的改动 —— 全部在跑之前改完)

| # | 改动 | 为什么要 |
|---|---|---|
| 1 | 段有终点:关段 = 开段后第一次收盘 ≥ 200 日线;数据末仍未关 = 截断段(单列、不进中位) | v1 的段是「连续 ≤ −30% 的第一小段」,段内最低与随机池都错:5 段随机池为空、6 段的段内最低比真低高 8%–56%(Seth §Seth-1209h 第 1 条、lane-c §C-auto-1209-1209 第 2 条) |
| 2 | J3 的「新低」= 进场当时已知(开段 → 进场日)的最低收盘 | v1 用事后的段内最低 ⇒ 假阳性 |
| 3 | 目标日 > 数据末 ⇒ 该格未到期(None) | v1 的 close_at_or_before 拿数据末冒充到期值,2026 的段会报出「365 天收益」 |
| 4 | 周日收盘取自被分析的那条序列自己;(d) 报 8 条里可读几条(< 5 ⇒ 不可重建 + 缺哪几条) | v1 只取 binance_hist 的 BTC 周日 ⇒ 2011/2014 段 (b) 被记成「未触发」,其实是「读不到」 |
| 5 | 进场后最大回撤限在进场后 365 天内(不足标截断) | v1 一直算到数据末:2019 年进场会吃到 2020-03 |
| 6 | `datetime.now(timezone.utc).date()` | Mac 在 JST:15:00 UTC 之后写出的日期会错一天(规则 5c) |
| 7 | selftest 加一条合成序列,直接打 analyse() | v1 的 10 项 selftest 没有一项碰 analyse() |
| 8 | 随机池:P1 = 开段 → 关段全部日子(J2 用)、P2 = 最低日之后 → 关段(描述);P1 内均匀抽(不按年分层) | 只从最低日之后抽 = 给随机臂看了答案;按年分层会让长段偏到开段那年 |
| + | 段内最低 = 开段 → 关段的最低收盘 | 跟 ① 一起改 |
| + | 进场日在**段内**找;「开段 → 进场日」的已知最低 = 错过的第一段 | 五条规则同一段内比,才是同口径 |
| + | 加「对照口径 II」:各自进场日起 180/365 天(secondary,不参与 J1 判定) | lane-c 第 3 条:两条线的暴露天数不同,只报开段日起算会混口径 |
"""


# ── 小工具 ──────────────────────────────────────────────────────────────────────────────────
def _d(s: str) -> date:
    return date.fromisoformat(str(s)[:10])


def _utc_today() -> date:
    """今天(UTC)。Mac 在 JST,`date.today()` 会错一天(规则 5c)。"""
    return datetime.now(timezone.utc).date()


def _pct(x, digits: int = 1) -> str:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "—"
    return f"{x * 100:.{digits}f}%"


def _num(x, digits: int = 2) -> str:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "—"
    return f"{x:,.{digits}f}"


def _series(rows, dkey: str, vkey: str) -> dict:
    out: dict[str, float] = {}
    for r in rows:
        d = str(r.get(dkey) or "")[:10]
        v = r.get(vkey)
        if not d or v is None:
            continue
        try:
            out[d] = float(v)
        except (TypeError, ValueError):
            continue
    return out


class Rows:
    """按日排序的行集合,用来切 110 天窗口(bisect,不做全表扫描)。"""

    def __init__(self, rows, dkey: str = "d"):
        self.rows = sorted(rows, key=lambda r: str(r.get(dkey) or "")[:10])
        self.dates = [str(r.get(dkey) or "")[:10] for r in self.rows]

    def window(self, d: str, days: int = LOOKBACK_D) -> list:
        lo = (_d(d) - timedelta(days=days)).isoformat()
        i = bisect.bisect_left(self.dates, lo)
        j = bisect.bisect_right(self.dates, str(d)[:10])
        return self.rows[i:j]


# ── 取数(只读,经仓库的 _read_all) ─────────────────────────────────────────────────────────
async def _fetch() -> dict:
    from src.data.style.header import _read_all
    out: dict = {}
    out["btc_macro"] = await _read_all("macro_daily", {"select": "d,value", "series": "eq.btc_price_usd",
                                                        "order": "d.asc"})
    out["macro"] = await _read_all("macro_daily", {"select": "d,series,value",
                                                    "series": f"in.({','.join(MACRO_NEEDED)})",
                                                    "order": "d.asc,series.asc"})
    out["state"] = await _read_all("state_daily", {"select": "d,feature,value", "entity": "eq.panel",
                                                   "feature": f"in.({','.join(STATE_NEEDED)})",
                                                   "order": "d.asc,feature.asc"})
    for sym in ("BTC", "ETH"):
        out[f"ohlcv_{sym}"] = await _read_all("ohlcv_daily", {"select": "trade_date,close", "symbol": f"eq.{sym}",
                                                             "source": "eq.binance_hist", "order": "trade_date.asc"})
    return out


def load_data() -> dict:
    """缓存优先:Mac 数据根 research/t485/cache/ 下有原始行就直接用,否则去库里读一次并落盘。"""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    raw: dict = {}
    for key in ("btc_macro", "macro", "state", "ohlcv_BTC", "ohlcv_ETH"):
        p = CACHE_DIR / f"{key}.json"
        if p.exists():
            raw[key] = json.loads(p.read_text(encoding="utf-8"))
        else:
            raw[key] = None
    if any(v is None for v in raw.values()):
        got = asyncio.run(_fetch())
        for k, v in got.items():
            raw[k] = v
            (CACHE_DIR / f"{k}.json").write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
    return raw


# ── 均线 / 段 ────────────────────────────────────────────────────────────────────────────
def ma_obs(closes: dict, dates: list, n: int) -> dict:
    """最近 n 个观测的均值(200 日均线 = 最近 200 根日线)。不足 n 根 ⇒ 没有值。"""
    out: dict[str, float] = {}
    vals = [closes[d] for d in dates]
    for i, d in enumerate(dates):
        if i + 1 >= n:
            out[d] = sum(vals[i + 1 - n:i + 1]) / n
    return out


def ma_days(closes: dict, dates: list, n: int, min_pts: int = 180) -> dict:
    """生产口径:窗口 = (d − n 日, d] 内的点,窗口内 ≥ min_pts 个点才有值(生产 dist_200 的做法)。"""
    out: dict[str, float] = {}
    for d in dates:
        lo = (_d(d) - timedelta(days=n)).isoformat()
        pts = [closes[x] for x in dates if lo < x <= d]
        if len(pts) >= min_pts:
            out[d] = sum(pts) / len(pts)
    return out


def find_segments(dates: list, closes: dict, ma: dict, thresh: float = SEG_DIST,
                  cooldown: int = SEG_COOLDOWN_D) -> list:
    """**有终点的段**(v2,§Seth-1209h 第 1 条)。

    开段 = 没有未关的段、距上次开段 > cooldown 个日历天、收盘相对 200 日均线 ≤ thresh 的第一天;
    关段 = 开段后第一次收盘 ≥ 200 日均线(= 现行红旗 (a) 的触发日);
    数据末仍未关 ⇒ truncated=True(单列、不进中位)。

    返回 [{start, end, truncated}]。"""
    segs: list = []
    cur: dict | None = None
    last_start: str | None = None
    for d in dates:
        m = ma.get(d)
        if m is None:
            continue
        if cur is None:
            dist = closes[d] / m - 1.0
            if dist <= thresh and (last_start is None or (_d(d) - _d(last_start)).days > cooldown):
                cur = {"start": d, "end": None, "truncated": True}
                segs.append(cur)
                last_start = d
        else:
            if closes[d] >= m:                      # 关段
                cur["end"] = d
                cur["truncated"] = False
                cur = None
    return segs


# ── 账户口径 ──────────────────────────────────────────────────────────────────────────────
def close_on_or_before(dates: list, closes: dict, target: str | None):
    """**未到期就是 None**(v2 第 3 条):目标日 > 数据末 ⇒ (None, None),不拿数据末冒充;
    否则取 ≤ 目标日的最后一个观测日。"""
    if target is None:
        return None, None
    t = str(target)[:10]
    if not dates or t > dates[-1]:
        return None, None
    i = bisect.bisect_right(dates, t) - 1
    if i < 0:
        return None, None
    return dates[i], closes[dates[i]]


def account_return(closes: dict, entry: str | None, target: str | None, entry_price) -> float | None:
    """开段日起到 target 的账户收益:进场前持现金(收益 0),进场后 = 收盘(target)/进场价 − 1。"""
    if target is None:
        return None
    if entry is None or entry > target:
        return 0.0
    return long_return(entry_price, closes.get(target))


def max_dd_after(closes: dict, dates: list, entry: str, entry_price: float,
                 max_days: int = MAX_DD_DAYS):
    """进场之后的最大回撤(收盘口径),**限在进场后 max_days 个日历天内**(v2 第 5 条)。
    返回 (回撤, 是否因数据不足而截断)。"""
    i = bisect.bisect_left(dates, entry)
    lim = (_d(entry) + timedelta(days=max_days)).isoformat()
    j = bisect.bisect_right(dates, lim)
    window = dates[i:j]
    worst = 0.0
    for d in window:
        r = closes[d] / entry_price - 1.0
        if r < worst:
            worst = r
    truncated = bool(dates) and (_d(dates[-1]) - _d(entry)).days < max_days
    return worst, truncated


def nav_curve(dates: list, closes: dict, seg_start: str, entry: str | None, entry_price) -> list:
    """账户净值曲线:进场前 = 1.0(持现金),进场后 = 收盘/进场价。"""
    pts = []
    for d in dates:
        if d < seg_start:
            continue
        if entry is None or d < entry:
            pts.append((d, 1.0))
        else:
            pts.append((d, closes[d] / entry_price))
    return pts


def first_recover(dates: list, closes: dict, level: float, frm: str) -> int | None:
    """从 frm 的**次日**起,第一次收盘 ≥ level 的天数(0 = 次日即达标);到数据末都没到 ⇒ None。"""
    i = bisect.bisect_left(dates, frm) + 1
    for k in range(i, len(dates)):
        if closes[dates[k]] >= level:
            return (_d(dates[k]) - _d(frm)).days
    return None


# ── 生产件上下文(生产 dossier_context) ──────────────────────────────────────────────────
def build_context_union(dates: list, state: Rows, macro: Rows) -> dict:
    """每个日期算一次生产的 dossier_context.build,只取 (b)/(d) 需要的读数。

    吸筹八条与周线结构无关(八条里没有一条用 weekly_*),所以这一遍与标的无关 ⇒ 三个资产共用一次,
    周日收盘单独按资产算(§Seth-1209h 第 4 条)。"""
    out: dict = {}
    for d in dates:
        ctx = dossier_context.build(d, state.window(d), macro.window(d), None)
        acc = (ctx.get("checklists") or {}).get("accumulation") or {}
        items = acc.get("items") or {}
        unread = int(acc.get("unreadable", 0))
        out[d] = {
            "stable_supply_30d": ctx.get("stable_supply_30d"),
            "acc_yes": int(acc.get("yes", 0)),
            "acc_no": int(acc.get("no", 0)),
            "acc_unreadable": unread,
            "acc_readable": 8 - unread,
            "acc_items": items,
        }
    return out


def weekly_map(dates: list, sunday_closes: list) -> tuple[dict, str | None]:
    """被分析的那条序列自己的周日收盘 → 生产 weekly_structure 的 weekly_down。
    返回 (逐日 weekly_down, 第一个可算日(第 10 个周日))。"""
    sdates = [d for d, _ in sunday_closes]
    out: dict = {}
    for d in dates:
        i = bisect.bisect_right(sdates, d)
        ws = dossier_context.weekly_structure(d, sunday_closes[:i])
        out[d] = ws.get("weekly_down") if ws else None
    first = sunday_closes[9][0] if len(sunday_closes) >= 10 else None
    return out, first


# ── 主流程 ────────────────────────────────────────────────────────────────────────────────
def analyse(asset: str, closes: dict, ctx: dict, weekly: dict, mvrv: dict, source: str,
            weekly_from: str | None = None, weekly_note: str = "") -> dict:
    dates = sorted(closes)
    ma200 = ma_obs(closes, dates, MA200_D)
    ma200_days = ma_days(closes, dates, MA200_D)
    ma50 = ma_obs(closes, dates, MA50_D)
    data_end = dates[-1]

    segs = find_segments(dates, closes, ma200)
    out_segs = []
    for i, seg in enumerate(segs):
        sd = seg["start"]
        truncated = bool(seg["truncated"])
        ed = seg["end"] if seg["end"] else data_end       # 截断段的「关段」= 数据末
        seg_dates = dates[bisect.bisect_left(dates, sd):bisect.bisect_left(dates, ed) + 1]
        trough_d = min(seg_dates, key=lambda x: closes[x])
        trough_px = closes[trough_d]
        start_px = closes[sd]
        m = mvrv.get(sd) if mvrv else None
        if m is None and mvrv:
            m = mvrv[max(k for k in mvrv if k <= sd)] if any(k <= sd for k in mvrv) else None

        # ── 五条规则的进场日(在**段内**找) ──
        entry: dict = {}
        entry["e_hold"] = sd
        for d in seg_dates:
            if d in ma200 and closes[d] >= ma200[d]:
                entry["a_200d"] = d
                break
        for d in seg_dates:
            if d in ma50 and closes[d] >= ma50[d]:
                entry["c_50d"] = d
                break
        # (b) / (d):生产 dossier_context
        b_fire, b_mode, b_detail = None, "none", ""
        d_fire, d_detail = None, ""
        d_maybe, d_unreadable = None, []
        d_read_max, d_read_best = 0, None
        for d in seg_dates:
            c = ctx.get(d) or {}
            wd = weekly.get(d)
            ss = c.get("stable_supply_30d")
            if b_fire is None and wd is False:
                if ss is None:
                    b_fire, b_mode, b_detail = d, "structure_only", "本段无稳定币数据 ⇒ 只用周线结构"
                elif ss > 0:
                    b_fire, b_mode, b_detail = d, "full", f"周线结构修好 + 稳定币 30 日转正({ss:+.4f})"
            readable = int(c.get("acc_readable", 0))
            yes_n = int(c.get("acc_yes", 0))
            if readable > d_read_max:
                d_read_max, d_read_best = readable, d
            if d_fire is None and yes_n >= ACC_YES and readable >= ACC_MIN_READABLE:
                d_fire = d
                items = c.get("acc_items") or {}
                d_unreadable = sorted(k for k, v in items.items() if v == "unreadable")
                d_detail = (f"吸筹 {yes_n}/8 yes,可读 {readable}/8,{len(d_unreadable)} 项读不到"
                            + (f"({'、'.join(d_unreadable)})" if d_unreadable else ""))
            elif d_fire is None and d_maybe is None and yes_n + int(c.get("acc_unreadable", 0)) >= ACC_YES:
                d_maybe = d
            if b_fire is not None and d_fire is not None:
                break
        entry["b_d1"] = b_fire
        entry["d_accum"] = d_fire
        # 覆盖度:(b) 要 10 根**本序列**的周日收盘;(d) 要 8 条里可读 ≥ 5
        b_recon = bool(weekly_from) and sd >= weekly_from
        b_note = ("" if b_recon else
                  (weekly_note or f"周线结构数据从 {weekly_from} 起(需 10 根周日收盘)⇒ 本段 (b) **不可重建**,"
                                  f"其进场日 = 数据起点、不是信号"))
        d_recon = d_read_max >= ACC_MIN_READABLE
        d_note = "" if d_recon else (f"(d) 吸筹八条里最多只读得到 {d_read_max}/8(< 5)⇒ 本段 (d) **不可重建**"
                                     + (f"(读不到:{ '、'.join(sorted(k for k, v in ((ctx.get(d_read_best) or {}).get('acc_items') or {}).items() if v == 'unreadable')) })"
                                        if d_read_best else ""))

        # ── 每条规则的账户口径 ──
        rows = []
        for r in RULES:
            ed2 = entry.get(r)
            if ed2 is None:
                rows.append({"rule": r, "entry_date": None, "entry_price": None, "missed_first": None,
                             "max_dd": None, "max_dd_trunc": None, "ret_180": None, "ret_365": None,
                             "ret_180_from_entry": None, "ret_365_from_entry": None, "luw": None,
                             "luw_censored": None, "recover_to_start": None, "nav_payback": None,
                             "payback_from_start": None, "new_low_after": None, "known_low": None,
                             "note": "本段内未触发"})
                continue
            ep = closes[ed2]
            j = bisect.bisect_left(dates, ed2)
            known_low = min(closes[x] for x in dates[bisect.bisect_left(dates, sd):j + 1])
            missed = ep / known_low - 1.0
            dd, dd_trunc = max_dd_after(closes, dates, ed2, ep)
            t180 = (_d(sd) + timedelta(days=H180)).isoformat()
            t365 = (_d(sd) + timedelta(days=H365)).isoformat()
            d180, c180 = close_on_or_before(dates, closes, t180)
            d365, c365 = close_on_or_before(dates, closes, t365)
            r180 = account_return(closes, ed2, d180, ep) if d180 else None
            r365 = account_return(closes, ed2, d365, ep) if d365 else None
            # 对照口径 II:各自进场日起 180 / 365 天
            e180 = (_d(ed2) + timedelta(days=H180)).isoformat()
            e365 = (_d(ed2) + timedelta(days=H365)).isoformat()
            de180, ce180 = close_on_or_before(dates, closes, e180)
            de365, ce365 = close_on_or_before(dates, closes, e365)
            r180e = account_return(closes, ed2, de180, ep) if de180 else None
            r365e = account_return(closes, ed2, de365, ep) if de365 else None
            pts = nav_curve(dates, closes, sd, ed2, ep)
            uw = underwater(pts)
            payback = first_recover(dates, closes, ep, ed2)        # 进场 → 净值回到 1.0
            payback_start = first_recover(dates, closes, ep, sd)   # 开段日 → 净值回到 1.0
            rec_start = first_recover(dates, closes, start_px, sd)
            after = dates[j + 1:]                                   # 进场**之后**(不含进场当天)
            new_low = any(closes[x] < known_low for x in after)
            rows.append({"rule": r, "entry_date": ed2, "entry_price": round(ep, 2),
                         "missed_first": round(missed, 4), "max_dd": round(dd, 4), "max_dd_trunc": dd_trunc,
                         "ret_180": None if r180 is None else round(r180, 4),
                         "ret_365": None if r365 is None else round(r365, 4),
                         "ret_180_from_entry": None if r180e is None else round(r180e, 4),
                         "ret_365_from_entry": None if r365e is None else round(r365e, 4),
                         "luw": uw["days"], "luw_censored": uw["censored_from"],
                         "recover_to_start": rec_start, "nav_payback": payback,
                         "payback_from_start": payback_start,
                         "new_low_after": new_low, "known_low": round(known_low, 2), "note": ""})

        # ── 随机进场日对照(v2 第 8 条:P1 = 开段 → 关段的全部日子) ──
        pool_all = list(seg_dates)
        pool_p2 = [x for x in seg_dates if x > trough_d]
        horizon, hlabel = None, None
        for h, tag in ((H365, "365"), (H180, "180")):
            tgt = (_d(sd) + timedelta(days=h)).isoformat()
            if close_on_or_before(dates, closes, tgt)[0] is not None:
                horizon, hlabel = tgt, tag
                break
        tgt_day = close_on_or_before(dates, closes, horizon)[0] if horizon else None
        pool = [x for x in pool_all if tgt_day is None or x <= tgt_day]
        ctrl = {"pool_n_p1": len(pool_all), "pool_n_p1_in_window": len(pool),
                "pool_n_p2": len(pool_p2), "horizon": hlabel, "horizon_date": tgt_day, "rules": {}}
        if pool and tgt_day:
            for r in RULES:
                ed2 = entry.get(r)
                if ed2 is None:
                    ctrl["rules"][r] = {"pct_ret": None, "pct_dd": None, "note": "本段内未触发"}
                    continue
                ep = closes[ed2]
                actual_ret = account_return(closes, ed2, tgt_day, ep)
                actual_dd, _ = max_dd_after(closes, dates, ed2, ep)

                def _fn(rng, _ev=sd, _pool=pool, _tgt=tgt_day):
                    (_k, rd) = random_dates_like([("seg", _ev)], {"seg": _pool}, rng,
                                                 stratum=lambda _x: "seg")[0]
                    if rd is None:
                        return float("nan")
                    return account_return(closes, rd, _tgt, closes[rd])

                def _fn_dd(rng, _ev=sd, _pool=pool):
                    (_k, rd) = random_dates_like([("seg", _ev)], {"seg": _pool}, rng,
                                                 stratum=lambda _x: "seg")[0]
                    if rd is None:
                        return float("nan")
                    return max_dd_after(closes, dates, rd, closes[rd])[0]

                note = ""
                try:
                    null = null_distribution(_fn, N_NULL, SEED + i, actual_ret)
                    pct_r = percentile_of(actual_ret, null)
                except Exception as ex:                                   # noqa: BLE001 —— NoOpNull 等
                    null, pct_r = None, None
                    note = f"零分布不可用:{type(ex).__name__}"
                try:
                    null_dd = null_distribution(_fn_dd, N_NULL, SEED + 1000 + i, actual_dd)
                    pct_d = percentile_of(actual_dd, null_dd)
                except Exception as ex:                                   # noqa: BLE001
                    null_dd, pct_d = None, None
                    note = (note + " | " if note else "") + f"回撤零分布不可用:{type(ex).__name__}"
                ctrl["rules"][r] = {"pct_ret": pct_r, "pct_dd": pct_d,
                                    "actual_ret": actual_ret, "actual_dd": actual_dd, "note": note}
        out_segs.append({
            "asset": asset, "source": source, "seg_no": i + 1,
            "start": sd, "end": seg["end"], "end_used": ed, "truncated": truncated,
            "seg_days": len(seg_dates),
            "start_px": round(start_px, 2),
            "dist_200_at_start": round(start_px / ma200[sd] - 1.0, 4) if sd in ma200 else None,
            "trough_date": trough_d, "trough_px": round(trough_px, 2),
            "trough_from_start": round(trough_px / start_px - 1.0, 4),
            "mvrv_at_start": m,
            "mvrv_date": (max(k for k in mvrv if k <= sd) if mvrv and any(k <= sd for k in mvrv) else None),
            "b_mode": b_mode, "b_detail": b_detail, "d_detail": d_detail,
            "b_recon": b_recon, "b_note": b_note, "d_recon": d_recon, "d_note": d_note,
            "d_maybe": d_maybe, "d_unreadable": d_unreadable, "d_readable_max": d_read_max,
            "rows": rows, "control": ctrl,
        })
    return {"asset": asset, "source": source, "n_days": len(dates), "first": dates[0], "last": data_end,
            "ma200_at_end": round(ma200[data_end], 2) if data_end in ma200 else None,
            "ma200_days_at_end": round(ma200_days[data_end], 2) if data_end in ma200_days else None,
            "close_at_end": round(closes[data_end], 2), "segments": out_segs}


def _median(xs):
    v = sorted(x for x in xs if x is not None)
    if not v:
        return None
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2.0


def run() -> dict:
    raw = load_data()
    btc_macro = _series(raw["btc_macro"], "d", "value")
    macro_rows = raw["macro"]
    macro_map = {}
    for r in macro_rows:
        macro_map.setdefault(r["series"], {})[str(r["d"])[:10]] = r["value"]
    mvrv = {k: v for k, v in macro_map.get("btc_mvrv", {}).items() if v is not None}
    state = Rows(raw["state"])
    macro = Rows(macro_rows)
    btc_bin = _series(raw["ohlcv_BTC"], "trade_date", "close")
    eth_bin = _series(raw["ohlcv_ETH"], "trade_date", "close")

    # ── 生产上下文(与标的无关的部分,三个资产共用一遍) ──
    union = sorted(set(btc_macro) | set(btc_bin) | set(eth_bin))
    ctx = build_context_union(union, state, macro)

    # ── 各资产自己的周日收盘(§Seth-1209h 第 4 条) ──
    def sunds(closes: dict):
        return [(d, px) for d, px in sorted(closes.items()) if _d(d).weekday() == 6]

    w_macro, wf_macro = weekly_map(sorted(btc_macro), sunds(btc_macro))
    w_bin, wf_bin = weekly_map(sorted(btc_bin), sunds(btc_bin))
    w_eth, wf_eth = weekly_map(sorted(eth_bin), sunds(eth_bin))
    no_sun = "该序列没有周日收盘(binance_hist 只有交易日)⇒ 本资产的 (b) 全部不可重建"

    # 两源逐日差(BTC:macro_daily vs binance_hist)
    common = sorted(set(btc_macro) & set(btc_bin))
    diffs = [(d, btc_macro[d] / btc_bin[d] - 1.0) for d in common]
    ad = sorted(abs(x) for _, x in diffs)
    overlap = {
        "n_common_days": len(common), "first": common[0] if common else None, "last": common[-1] if common else None,
        "median_diff": round(_median([x for _, x in diffs]), 6) if diffs else None,
        "mean_abs_diff": round(sum(ad) / len(ad), 6) if ad else None,
        "p95_abs_diff": round(ad[int(0.95 * (len(ad) - 1))], 6) if ad else None,
        "max_abs_diff": round(ad[-1], 6) if ad else None,
        "n_gt_1pct": sum(1 for x in ad if x > 0.01), "n_gt_0_5pct": sum(1 for x in ad if x > 0.005),
        "last_macro": btc_macro.get(common[-1]) if common else None,
        "last_binance": btc_bin.get(common[-1]) if common else None,
        "worst_days": sorted(diffs, key=lambda kv: -abs(kv[1]))[:5],
    }

    res = {
        "card": "T-485", "generated_at": _utc_today().isoformat(),
        "revision": "v2 —— 按 §Seth-1209h(2026-12-09 11:50 UTC)的 8 处修补改于本轮任何数字之前",
        "pre_registered": PRE_REGISTERED,
        "segments_def": {"dist": SEG_DIST, "cooldown_d": SEG_COOLDOWN_D, "ma200": MA200_D, "ma50": MA50_D,
                         "h180": H180, "h365": H365, "max_dd_days": MAX_DD_DAYS,
                         "n_null": N_NULL, "seed": SEED, "pool": "P1 = 开段→关段全部日子(均匀)"},
        "overlap_btc_two_sources": overlap,
        "assets": [],
    }
    res["assets"].append(analyse("BTC", btc_macro, ctx, w_macro, mvrv,
                                 "macro_daily.btc_price_usd", wf_macro))
    res["assets"].append(analyse("BTC", btc_bin, ctx, w_bin, mvrv,
                                 "ohlcv_daily binance_hist", wf_bin, no_sun))
    res["assets"].append(analyse("ETH", eth_bin, ctx, w_eth, {},
                                 "ohlcv_daily binance_hist", wf_eth, no_sun))
    res["weekly_from"] = {"macro_daily.btc_price_usd": wf_macro,
                          "ohlcv_daily binance_hist": wf_bin,
                          "eth_binance_hist": wf_eth}

    # 口径敏感性:200 日均线用生产口径(200 日窗口、≥ 180 点)时的段起点
    sens = {}
    for a in res["assets"]:
        closes = {"macro_daily.btc_price_usd": btc_macro}.get(a["source"], btc_bin if a["asset"] == "BTC" else eth_bin)
        dates = sorted(closes)
        md_ma = ma_days(closes, dates, MA200_D)
        sg = find_segments(dates, closes, md_ma)
        sens[a["source"] + "|" + a["asset"]] = [{"start": s["start"], "end": s["end"], "truncated": s["truncated"]} for s in sg]
    res["ma200_days_sensitivity"] = sens

    # ── 判据判定(中位只对完整段) ──
    primary = res["assets"][0]["segments"]              # BTC 主源(macro)
    complete = [s for s in primary if not s["truncated"]]

    def pick(segs, rule, key):
        return [r[key] for s in segs for r in s["rows"] if r["rule"] == rule]

    j1a = _median(pick(complete, "c_50d", "ret_365"))
    j1b = _median(pick(complete, "a_200d", "ret_365"))
    j1c = _median(pick(complete, "c_50d", "max_dd"))
    j1d = _median(pick(complete, "a_200d", "max_dd"))
    j1 = (j1a is not None and j1b is not None and j1c is not None and j1d is not None
          and j1a > j1b and j1c >= j1d - 0.10)
    pcts = [s["control"]["rules"].get("a_200d", {}).get("pct_ret") for s in complete]
    pcts = [p for p in pcts if p is not None]
    j2 = (_median(pcts) is not None and _median(pcts) < 0.5) if pcts else None
    segs_c = [s for s in complete if next((r for r in s["rows"] if r["rule"] == "c_50d"), {}).get("entry_date")]
    newlow = [s for s in segs_c
              if next((r for r in s["rows"] if r["rule"] == "c_50d"), {}).get("new_low_after")]
    j3 = len(newlow) / len(segs_c) if segs_c else None

    # 对照口径 II(secondary):各自进场日起 365 天
    s2a = _median(pick(complete, "c_50d", "ret_365_from_entry"))
    s2b = _median(pick(complete, "a_200d", "ret_365_from_entry"))

    res["judgments"] = {
        "J1": {"verdict": bool(j1), "median_ret365_c": j1a, "median_ret365_a": j1b,
               "median_dd_c": j1c, "median_dd_a": j1d, "n_complete_segments": len(complete),
               "n_segments_total": len(primary),
               "note": "(c) 365 天中位 > (a) 且 (c) 回撤中位不比 (a) 差 10pp 以上"},
        "J2": {"verdict": j2, "median_pct_a": _median(pcts), "n_segments_with_pct": len(pcts),
               "n_complete_segments": len(complete),
               "note": "(a) 相对 P1 随机进场日的 365 天账户收益分位中位 < 0.5"},
        "J3": {"verdict": j3, "n_new_low": len(newlow), "n_segments": len(segs_c),
               "n_complete_segments": len(complete),
               "note": "(c) 进场后又创当时已知段内新低的段数 ÷ (c) 触发过的段数"},
        "secondary_entry_anchored": {
            "median_ret365_from_entry_c": s2a, "median_ret365_from_entry_a": s2b,
            "note": "对照口径 II(不参与 J1 判定):各自进场日起 365 天的账户收益中位"},
    }
    return res


# ── 报告 ──────────────────────────────────────────────────────────────────────────────────
def write_report(res: dict) -> None:
    L: list[str] = []
    L.append("# T-485 · 深跌之后,「200 日线下不开新多」挡掉的是风险,还是第一段回升?")
    L.append("")
    L.append(f"> 只读检验 · 卡 T-485 · 跑于 {res['generated_at']}(UTC) · {res['revision']} · 不改任何规则、不写任何表")
    L.append("")
    L.append(PRE_REGISTERED)
    L.append("")
    L.append(REVISION_NOTE)
    L.append("")
    L.append("## 问题 0(先于任何结论)")
    L.append("")
    L.append("- **0a 落在哪一层**:③ 敞口层与 ⓪ 的交界。这本账只回答「现行这道门在这种状态下的账户口径代价」,"
             "不产生新信号、不进名册、不改任何规则 —— 结论交 Jazz。")
    L.append("- **0b 读因还是读反射**:读的是**反射**(价格相对均线)。均线是波前过后的痕迹,不是因;"
             "所以它最多是 pod 的执行细节,不是来源 —— 本卡的产出只能是「这道门的代价是多少」,不能是「怎么改门」。")
    L.append("- **0c 是不是传统资管的老路**:不是。它不做资产类别分桶、不做风险平价、不做门控加杠杆、"
             "不用回测挑规则机器 —— 被检验的是一条**已经裁定**的规则,对照臂只一条且事先写死。")
    L.append("")
    ov = res["overlap_btc_two_sources"]
    L.append("## ① 数据与口径")
    L.append("")
    L.append(f"- **BTC 两源重叠逐日差**(先报):macro_daily.btc_price_usd vs ohlcv_daily(binance_hist),"
             f"共同 {ov['n_common_days']} 天({ov['first']} → {ov['last']})。"
             f"中位差 {_pct(ov['median_diff'], 3)},平均绝对差 {_pct(ov['mean_abs_diff'], 3)},"
             f"p95 绝对差 {_pct(ov['p95_abs_diff'], 2)},最大绝对差 {_pct(ov['max_abs_diff'], 2)};"
             f"|差| > 0.5% 的天数 {ov['n_gt_0_5pct']},> 1% 的天数 {ov['n_gt_1pct']}。")
    if ov["worst_days"]:
        L.append("- 差最大的几天:" + "; ".join(f"{d} {_pct(v, 2)}" for d, v in ov["worst_days"]))
    L.append("- **BTC 主源 = macro_daily.btc_price_usd**(2011-01-01 起,单条连续序列,不做拼接);"
             "binance_hist 作交叉核对(重叠段逐日差 + 各自的段列表)。**ETH 只有 binance_hist**(2017-08-17 起)。")
    L.append("- **200 日均线两种口径都算**:「最近 200 个观测」(主)与生产口径(200 日窗口、≥ 180 点)。段列表按前者;"
             "后者只报段起点(口径敏感性)。")
    L.append("- **段的定义(v2,写死)**:开段 = 没有未关的段、距上次开段 > 180 天、收盘相对 200 日均线 ≤ −30% 的第一天;"
             "**关段 = 开段后第一次收盘 ≥ 200 日均线**(= 现行红旗 (a) 的触发日);数据末仍未关 ⇒ **截断段**(单列、不进中位)。")
    L.append("- **五条规则的进场日在段内找**(开段 → 关段);段内没触发 = 这道门在这一段没开。"
             "(a) 因此恒等于关段日。")
    L.append("- **账户**:开段日起在现金;规则触发当日按收盘进场、持有 1 单位;之后不动(无出场、无止盈)。")
    L.append("- **未到期**:目标日 > 数据末 ⇒ 该格为「未到期」(不拿数据末冒充)。")
    L.append("- **回本时间**:用生产 `house_rules.underwater` 的水下天数(账户净值曲线:进场前 1.0,进场后 收盘/进场价)。")
    L.append("- **进场后最大回撤**限在**进场后 365 天**内;数据不足 ⇒ 标「截断」。")
    L.append("- **随机进场日对照**:同段 **P1 = 开段 → 关段的全部日子**(均匀抽,500 次)→ "
             "`apparatus.random_dates_like` → `null_distribution` → `percentile_of`;"
             "P2(最低日之后 → 关段)只作描述,不作判据。")
    wf = res.get("weekly_from", {})
    L.append(f"- **周日收盘取自被分析的那条序列自己**:macro_daily.btc_price_usd 第一个可算周线日 = "
             f"{wf.get('macro_daily.btc_price_usd')}(2011 起有周日);binance_hist 的 BTC/ETH 序列**没有周日收盘**"
             f"(只有交易日)⇒ 这两条资产的 (b) 全部不可重建(不是「未触发」)。")
    L.append("- **(d) 的「未触发」有时不是真的 no**:读不到的项若都算 yes 也够 5/8 ⇒ 标「不可判定」并给最早可能触发日;"
             "每段另报 8 条里可读几条(< 5 ⇒ 本段 (d) 不可重建)。")
    L.append("")
    L.append("| 资产 | 源 | 天数 | 区间 | 末日收盘 | 末日 200 日均线(最近200个观测) | 末日 200 日均线(生产口径) |")
    L.append("|---|---|---|---|---|---|---|")
    for a in res["assets"]:
        L.append(f"| {a['asset']} | {a['source']} | {a['n_days']} | {a['first']} → {a['last']} | "
                 f"{_num(a['close_at_end'])} | {_num(a['ma200_at_end'])} | {_num(a['ma200_days_at_end'])} |")
    L.append("")
    L.append("### 口径敏感性:200 日均线改用生产口径时的段")
    L.append("")
    L.append("| 资产 · 源 | 段起点(生产口径 200 日线) |")
    L.append("|---|---|")
    for k, v in res.get("ma200_days_sensitivity", {}).items():
        L.append(f"| {k} | " + (", ".join(f"{x['start']}→{x['end'] or '未关'}" for x in v) or "(无段)") + " |")
    L.append("")
    L.append("## ② 段列表")
    L.append("")
    for a in res["assets"]:
        L.append(f"### {a['asset']} · {a['source']}")
        L.append("")
        if not a["segments"]:
            L.append("- (无段)")
            L.append("")
            continue
        L.append("| 段 | 开段日 | 关段日(= (a) 触发) | 状态 | 段长(天) | 开段收盘 | 开段相对 200 日线 | "
                 "段内最低收盘(日期) | 自开段跌到最低 | MVRV(开段) | 价格回到开段日收盘(天) | P1 天数 | P2 天数 |")
        L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for s in a["segments"]:
            mv = _num(s["mvrv_at_start"], 3) if s["mvrv_at_start"] is not None else "—(无该序列)"
            rs = next((r["recover_to_start"] for r in s["rows"] if r["recover_to_start"] is not None), None)
            L.append(f"| {s['seg_no']} | {s['start']} | {s['end'] or '未关(数据末)'} | "
                     f"{'截断' if s['truncated'] else '完整'} | {s['seg_days']} | {_num(s['start_px'])} | "
                     f"{_pct(s['dist_200_at_start'])} | {_num(s['trough_px'])}({s['trough_date']}) | "
                     f"{_pct(s['trough_from_start'])} | {mv} | {rs if rs is not None else '未回到'} | "
                     f"{s['control'].get('pool_n_p1')} | {s['control'].get('pool_n_p2')} |")
        L.append("")
    L.append("## ③ 逐段 × 五条规则")
    L.append("")
    L.append("列:进场日 / 进场价 · 错过的第一段(「开段 → 进场日」当时已知的最低收盘 → 进场价)· "
             "进场后最大回撤(≤ 进场后 365 天)· 开段日起 180 与 365 天账户收益 · 各自进场日起 180 与 365 天(对照口径 II)· "
             "回本天数(进场 → 净值回到 1.0 = 收盘回到进场价)/ 回本天数(开段日 → 净值回到 1.0)· 最长水下"
             "(`house_rules.underwater`;括号内 = 末段起点,该段到数据末仍在水下)· "
             "随机进场日分位(365 天账户收益 / 进场后回撤)")
    L.append("")
    for a in res["assets"]:
        if not a["segments"]:
            continue
        L.append(f"### {a['asset']} · {a['source']}")
        L.append("")
        L.append("| 段 | 规则 | 进场日 | 进场价 | 错过的第一段 | 进场后最大回撤 | 180天(自开段) | 365天(自开段) | "
                 "180天(自进场) | 365天(自进场) | 回本(进场→1.0) | 回本(开段→1.0) | 最长水下 | 随机分位(收益/回撤) |")
        L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for s in a["segments"]:
            for r in s["rows"]:
                ctrl = s["control"]["rules"].get(r["rule"], {})
                pct = (f"{_num(ctrl.get('pct_ret'), 3)} / {_num(ctrl.get('pct_dd'), 3)}"
                       if ctrl.get("pct_ret") is not None or ctrl.get("pct_dd") is not None else "—")
                luw = "—" if r["luw"] is None else f"{r['luw']}" + (f"(末段起 {r['luw_censored']})" if r["luw_censored"] else "")
                pb_e = "—" if r["nav_payback"] is None else str(r["nav_payback"])
                pb_s = "—" if r["payback_from_start"] is None else str(r["payback_from_start"])
                dd = "—" if r["max_dd"] is None else _pct(r["max_dd"]) + ("(截断)" if r.get("max_dd_trunc") else "")
                L.append(f"| {s['seg_no']} | {RULE_LABEL[r['rule']]} | {r['entry_date'] or '段内未触发'} | "
                         f"{_num(r['entry_price'])} | {_pct(r['missed_first'])} | {dd} | "
                         f"{_pct(r['ret_180'])} | {_pct(r['ret_365'])} | {_pct(r['ret_180_from_entry'])} | "
                         f"{_pct(r['ret_365_from_entry'])} | {pb_e} | {pb_s} | {luw} | {pct} |")
        L.append("")
        for s in a["segments"]:
            notes = []
            if s.get("b_note"):
                notes.append(s["b_note"])
            if s["b_mode"] in ("structure_only", "full"):
                notes.append(f"(b) {s['b_detail']}")
            if s.get("d_note"):
                notes.append(s["d_note"])
            if s["d_detail"]:
                notes.append(f"(d) {s['d_detail']}")
            if not s["d_detail"] and s.get("d_maybe"):
                notes.append(f"(d) 未触发,但最早可能触发日 {s['d_maybe']}(读不到的项若都算 yes 也够线)⇒ 「未触发」不可判定")
            if s["truncated"]:
                notes.append("**截断段**(数据末仍未关)⇒ 单列,不进中位")
            if s["control"].get("pool_n_p1_in_window") == 0:
                notes.append("随机对照池在窗口内为空 ⇒ 本段不做分位")
            if notes:
                L.append(f"- 段 {s['seg_no']}:" + "；".join(notes))
        L.append("")
    j = res["judgments"]
    L.append("## ④ 判据判定")
    L.append("")
    L.append(f"- **J1** = {_pct(j['J1']['median_ret365_c'])} (c) vs {_pct(j['J1']['median_ret365_a'])} (a) 365 天中位;"
             f"回撤中位 {_pct(j['J1']['median_dd_c'])} vs {_pct(j['J1']['median_dd_a'])} ⇒ "
             f"**{'成立' if j['J1']['verdict'] else '不成立'}**"
             f"(完整段 {j['J1']['n_complete_segments']} / 全部 {j['J1']['n_segments_total']} 段)")
    L.append(f"- **J2** = (a) 的随机分位中位 {_num(j['J2']['median_pct_a'], 3)}(n={j['J2']['n_segments_with_pct']} 段可评) ⇒ "
             f"**{'成立' if j['J2']['verdict'] else ('不成立' if j['J2']['verdict'] is not None else '不可评')}**")
    L.append(f"- **J3** = {j['J3']['n_new_low']} / {j['J3']['n_segments']} 段((c) 触发过的段) ⇒ "
             f"**{_pct(j['J3']['verdict'])}**")
    sec = j.get("secondary_entry_anchored", {})
    L.append(f"- **对照口径 II**(secondary,不参与 J1 判定):各自进场日起 365 天账户收益中位 "
             f"(c) {_pct(sec.get('median_ret365_from_entry_c'))} vs (a) {_pct(sec.get('median_ret365_from_entry_a'))}。")
    L.append("")
    L.append("## ⑤ 限制")
    L.append("")
    L.append("- 段数少 ⇒ 中位只是摘要,逐段列表是主产物;不作统计显著性主张。")
    L.append("- 200 日均线算在标的自己的收盘上;生产的 `dist_200` 算在 ① 面板 NAV 上(口径不同,见 ① 节)。")
    L.append("- (b)/(d) 用生产的 `dossier_context` 时点重建;读不到的项记 unreadable,不当 no;"
             "(d) 的「未触发」若属于「读不到也够线」的情形,已标「不可判定」。")
    L.append("- (b) 的周线结构取自**被分析的那条序列自己**的周日收盘:macro 源的 BTC 段有(2011 起);"
             "binance_hist 的 BTC / ETH 序列没有周日收盘 ⇒ 这两条资产的 (b) 不可重建(生产 D1 清单本身是 BTC 级读数)。")
    L.append("- 2011 年那段的 200 日均线只有 2011-01-01 起的数据可算 ⇒ 真 MA200 更高 ⇒ 那段的开段日是**上界**(真实可能更早)。")
    L.append("- 收盘价口径,无成交成本、无滑点、无资金费(现货持有);回本天数要**收盘**回到进场价才算数,盘中触达不算。")
    L.append("- 截断段(数据末仍未关)不进中位;「未到期」的格子是「还没到日子」,不是 0。")
    L.append("- 规则在**段内**找进场日:这道门在段外开不开,不在这本账的口径里。")
    L.append("")
    L.append("## ⑥ 读数(交 Jazz)")
    L.append("")
    prim = res["assets"][0]["segments"]
    comp = [s for s in prim if not s["truncated"]]
    L.append(f"主源 BTC(macro_daily)共 {len(prim)} 段(完整 {len(comp)}、截断 {len(prim) - len(comp)})。"
             f"逐规则中位(中位只是摘要,逐段列表才是主产物):")
    L.append("")
    L.append("| 规则 | 中位错过的第一段 | 中位进场后最大回撤 | 中位 365 天账户收益(自开段) | 中位 365 天(自进场) | "
             "中位回本天数(开段→1.0) | 随机分位中位(收益) |")
    L.append("|---|---|---|---|---|---|---|")
    for r in RULES:
        rs = [x for s in comp for x in s["rows"] if x["rule"] == r and x["entry_date"]]
        if not rs:
            continue
        pcts = [s["control"]["rules"].get(r, {}).get("pct_ret") for s in comp]
        pcts = [p for p in pcts if p is not None]
        L.append(f"| {RULE_LABEL[r]} | {_pct(_median([x['missed_first'] for x in rs]))} | "
                 f"{_pct(_median([x['max_dd'] for x in rs]))} | {_pct(_median([x['ret_365'] for x in rs]))} | "
                 f"{_pct(_median([x['ret_365_from_entry'] for x in rs]))} | "
                 f"{_median([x['payback_from_start'] for x in rs if x['payback_from_start'] is not None])} | "
                 f"{_num(_median(pcts), 3) if pcts else '—'} |")
    L.append("")
    L.append("- **(a) 这道门挡掉的是风险还是第一段回升**:见 J2 —— (a) 的进场日相对「同段随机进场日(P1)」的 365 天收益分位中位"
             f"{_num(j['J2']['median_pct_a'], 3)}(n={j['J2']['n_segments_with_pct']} 段可评)。分位 < 0.5 ⇒ "
             "深跌之后等红旗撤,比在同一段里随便挑一天进场更差。")
    L.append("- **(c) 对照臂并没有全面更好**:J1 判据(365 天中位更高且回撤中位不比 (a) 差 10pp 以上)"
             f"⇒ **{'成立' if j['J1']['verdict'] else '不成立'}**;J3 假突破成本 = "
             f"{j['J3']['n_new_low']}/{j['J3']['n_segments']} 段 = {_pct(j['J3']['verdict'])}。")
    L.append("- **只读**:不改任何规则、不写任何表、不进名册。结论交 Jazz —— 这是「这道门在这种状态下的账户口径代价」,"
             "不是「怎么改门」。")
    L.append("")
    REPORT_REPO.write_text("\n".join(L) + "\n", encoding="utf-8")
    RESULTS_REPO.write_text(json.dumps(res, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


# ── selftest ─────────────────────────────────────────────────────────────────────────────
def _synthetic() -> tuple[dict, list]:
    """合成序列(v2 第 7 条):跌到 200 日线下 −40% → 反弹站上 50 日 → 二次探底创新低 → 站回 200 日。"""
    n = 420
    px: list[float] = []
    for i in range(n):
        if i < 200:
            px.append(100.0)
        elif i < 240:
            px.append(100.0 - (100.0 - 62.0) * (i - 199) / 41.0)
        elif i < 280:
            px.append(62.0 + (88.0 - 62.0) * (i - 239) / 41.0)
        elif i < 300:
            px.append(88.0 - (88.0 - 55.0) * (i - 279) / 20.0)   # i=299 恰好落在 55.0(第二个底)
        else:
            px.append(55.0 + (130.0 - 55.0) * (i - 300) / 120.0)  # 从 55.0 连续起涨
    base = date(2018, 1, 1)
    closes = {(base + timedelta(days=i)).isoformat(): px[i] for i in range(n)}
    return closes, sorted(closes)


def _selftest() -> None:
    print("== T-485 selftest ==")
    ok = True

    # 1) 均线:最近 n 个观测
    closes = {f"2020-01-{i+1:02d}": 100.0 + i for i in range(10)}
    dates = sorted(closes)
    m = ma_obs(closes, dates, 3)
    assert abs(m["2020-01-03"] - 101.0) < 1e-9, m
    assert "2020-01-02" not in m
    print("  [ok] ma_obs:最近 n 个日线的均值,不足 n 根没有值")

    # 2) 段:开段 / 关段 / 冷却(真实日历日)
    base = date(2015, 1, 1)
    dd = [(base + timedelta(days=i)).isoformat() for i in range(900)]
    ser = {d: 100.0 for d in dd}
    for d in dd[300:340]:
        ser[d] = 60.0
    for d in dd[341:381]:        # 第二次探底落在冷却期(距上次开段 41 天 ≤ 180)⇒ 不得再开一段
        ser[d] = 60.0
    ma = {d: 100.0 for d in dd}
    segs = find_segments(dd, ser, ma)
    assert len(segs) == 1, segs
    assert segs[0]["start"] == dd[300], segs
    assert segs[0]["end"] == dd[340], segs            # 关段 = 回到 100(= 200 日线)
    assert segs[0]["truncated"] is False
    print("  [ok] find_segments:开段日 = 首次满足日;关段 = 第一次收盘 ≥ 200 日线")

    # 3) 段:数据末仍未关 ⇒ 截断段
    ser2 = {d: 100.0 for d in dd}
    for d in dd[800:]:
        ser2[d] = 60.0
    segs2 = find_segments(dd, ser2, ma)
    assert len(segs2) == 1 and segs2[0]["truncated"] is True and segs2[0]["end"] is None, segs2
    print("  [ok] find_segments:数据末仍未关 ⇒ 截断段(truncated=True,end=None)")

    # 4) 段:冷却期之后再触发 ⇒ 开新段
    segs3 = find_segments(dd, ser, ma)
    assert len(segs3) == 1, segs3
    for d in dd[700:740]:
        ser[d] = 60.0
    segs4 = find_segments(dd, ser, ma)
    assert len(segs4) == 2 and segs4[1]["start"] == dd[700], segs4
    print("  [ok] find_segments:冷却期(> 180 天)之外再触发 ⇒ 开新段")

    # 5) 未到期:目标日 > 数据末 ⇒ None(不拿数据末冒充)
    ds = ["2020-01-01", "2020-01-02", "2020-01-03"]
    cs = {"2020-01-01": 100.0, "2020-01-02": 90.0, "2020-01-03": 120.0}
    assert close_on_or_before(ds, cs, "2020-01-03") == ("2020-01-03", 120.0)
    assert close_on_or_before(ds, cs, "2020-01-04") == (None, None)
    assert close_on_or_before(ds, cs, "2020-01-02") == ("2020-01-02", 90.0)
    print("  [ok] close_on_or_before:目标日 > 数据末 ⇒ None(未到期)")

    # 6) 账户口径:进场前持现金 = 0 收益
    assert account_return(cs, None, "2020-01-03", None) == 0.0
    assert abs(account_return(cs, "2020-01-02", "2020-01-03", 90.0) - (120.0 / 90.0 - 1)) < 1e-9
    print("  [ok] account_return:进场前持现金(0),进场后 = 收盘/进场价 − 1")

    # 7) 最大回撤:限在进场后 365 天内
    c2 = {"2020-01-01": 100.0, "2020-01-02": 80.0, "2020-01-03": 110.0}
    ddv, tr = max_dd_after(c2, sorted(c2), "2020-01-01", 100.0)
    assert abs(ddv + 0.20) < 1e-9 and tr is True, (ddv, tr)
    print("  [ok] max_dd_after:进场后最大回撤(收盘口径)+ 数据不足标截断")

    # 8) 回本:house_rules.underwater / luw_le 都在场
    pts = [("2020-01-01", 1.0), ("2020-01-02", 0.9), ("2020-01-03", 1.1)]
    uw = underwater(pts)
    assert uw["days"] == 2 and uw["censored_from"] is None, uw
    pts2 = pts + [("2020-01-04", 0.8), ("2020-01-05", 0.85)]
    uw2 = underwater(pts2)
    assert uw2["days"] == 2 and uw2["censored_from"] == "2020-01-03", uw2
    print("  [ok] house_rules.underwater:水下天数(高点日→回到高点日)与末段截断标记")

    # 9) HOUSE_RULES:回看窗口申报不得违反周期口径
    from src.data.evaluation.house_rules import lookback_problems
    probs = lookback_problems(HOUSE_RULES["lookbacks"])
    assert not probs, probs
    print("  [ok] HOUSE_RULES.lookbacks:周期口径无冲突")

    # 10) v2 第 7 条:合成序列直接打 analyse()
    syn, syn_dates = _synthetic()
    syn_ctx = {d: {"stable_supply_30d": None, "acc_yes": 0, "acc_no": 0, "acc_unreadable": 8,
                   "acc_readable": 0, "acc_items": {}} for d in syn_dates}
    syn_weekly = {d: None for d in syn_dates}
    out = analyse("SYN", syn, syn_ctx, syn_weekly, {}, "synthetic", None, "合成序列没有周日收盘")
    assert len(out["segments"]) == 1, out["segments"]
    seg = out["segments"][0]
    assert seg["truncated"] is False, seg
    assert seg["start"] >= syn_dates[205] and seg["start"] <= syn_dates[240], seg["start"]
    rows = {r["rule"]: r for r in seg["rows"]}
    assert rows["a_200d"]["entry_date"] == seg["end"], (rows["a_200d"], seg["end"])
    assert rows["c_50d"]["entry_date"] is not None, rows["c_50d"]
    assert rows["c_50d"]["entry_date"] < seg["trough_date"], (rows["c_50d"]["entry_date"], seg["trough_date"])
    assert abs(seg["trough_px"] - 55.0) < 1e-6, seg["trough_px"]          # 段内最低 = 第二个底
    assert rows["c_50d"]["new_low_after"] is True, rows["c_50d"]
    assert rows["a_200d"]["ret_365"] is None, rows["a_200d"]              # 未到期 ⇒ None
    assert seg["control"]["pool_n_p1"] > 0, seg["control"]
    print("  [ok] analyse(合成序列):(a) 进场 = 关段日;段内最低 = 第二个底;(c) new_low=True;365 天未到期 = None;P1 非空")

    # 11) 情景文件:每条 validate() 为空
    sc = ROOT / "docs" / "research" / "scenarios" / "lane-a-T-485.json"
    if sc.exists():
        from src.data.evaluation.scenario_ledger import validate
        d = json.loads(sc.read_text(encoding="utf-8"))
        today = _utc_today()
        for e in d.get("entries", []):
            why = validate({**e, "author": d.get("author")}, today)
            assert not why, (e.get("id"), why)
        print(f"  [ok] 情景文件 {sc.name}:{len(d.get('entries', []))} 条 validate() 全空")
    else:
        print("  [--] 情景文件还没写(本轮稍后写)")

    # 12) 合规:脚本与报告里不出现买卖词
    src = Path(__file__).read_text(encoding="utf-8")
    body = src.split("def _selftest", 1)[0] + src.split("def _selftest", 1)[1].split("# ── 报告", 1)[0]
    for w in ("买入", "卖出", "BUY", "SELL", "ACCUMULATE", "AVOID"):
        assert w not in body, f"脚本里出现了买卖词:{w}"
    if REPORT_REPO.exists():
        rep = REPORT_REPO.read_text(encoding="utf-8")
        for w in ("买入", "卖出", "BUY", "SELL", "ACCUMULATE", "AVOID"):
            assert w not in rep, f"报告里出现了买卖词:{w}"
    print("  [ok] 合规:无买卖词")

    # 13) 生产件在场
    for mod in ("src.data.evaluation.apparatus", "src.data.evaluation.house_rules",
                "src.data.execution.dossier_context"):
        __import__(mod)
    assert hasattr(dossier_context, "weekly_structure") and hasattr(dossier_context, "checklists")
    print("  [ok] 生产件:apparatus / house_rules / dossier_context")

    if not ok:
        raise SystemExit(1)
    print("== selftest 通过 ==")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "--selftest"
    if cmd == "--selftest":
        _selftest()
    else:
        res = run()
        write_report(res)
        print("段数(BTC macro / BTC binance / ETH):",
              [(len(a["segments"]), sum(1 for s in a["segments"] if s["truncated"])) for a in res["assets"]])
        print("判据:", json.dumps({k: v.get("verdict") for k, v in res["judgments"].items()
                                   if isinstance(v, dict)}, ensure_ascii=False))
        print("报告:", REPORT_REPO)
