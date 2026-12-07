"""客户门户 v1 —— 纯逻辑:配置校验、客户看得到的自己、看板组装(Jazz 12-07「客户登录页 + 客户定制 dashboard」)。

IO 在别处:`gotrue.py`(Supabase Auth 邮箱验证码)、`store.py`(clients / client_events 表)。这里没有网络,全可离线测。

## 规矩(Jazz 12-07 的三个选择 + 合规)

1. **只邀请。** clients 表里有一行 = 能要验证码。没有这一行的邮箱,要码时得到的回答与有这一行时**一字不差**
   (谁是我们的客户不从登录页漏出去)。
2. **配置由我们按客户设**:可见的产品线、模块、语言、基准货币。**按产品线和模块筛,从不按成绩筛** —— 一条线里退役、
   冻结、出过事的账本照样列出。只给潜在客户看好看的那几本 = 挑数据(GIPS 不许,我们也不做);`evidence_lines` 里
   没有任何按收益或证据等级丢行的分支,测试守着。
3. **潜在客户先上。** 看板里全是已经公开的真实数据(今天的决策回执、真钱曲线、证据面),只是按客户裁剪、换成客户的语言。
   个人资本账户要等有了认购 / 份额数据才开;在那之前那一块写「尚未开立」,不放示意数字(规矩 9:不造数)。

**不给客户贴「风险档」。** 替客户评风险承受能力是适当性评估,那是持牌动作;「可见产品线」做同样的裁剪,不评人。
基准货币 v1 只是标注:看板上的数字全是以美元计的百分比收益,没有金额,所以不换算;以后资本账户开了才用得上。
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Optional

LINES = ("crypto", "multi_asset", "world50", "alt_leaders", "trend", "tickets", "research")
MODULES = ("today", "curve", "pods", "evidence", "execution", "account")
KINDS = ("prospect", "investor", "internal")
STATUSES = ("invited", "active", "suspended")
LANGS = ("en", "zh")
CCYS = ("USD", "HKD", "USDC", "USDT")
DEFAULT_LINES = ("crypto", "multi_asset")
DEFAULT_MODULES = ("today", "curve", "evidence")
#: 能登录的状态(suspended 拿不到验证码,已有的会话下一次请求就被拒)
CAN_LOGIN = ("invited", "active")
#: 配置里能改的字段。id / auth_user_id / 钱包 / 时间戳只由服务端写。
CONFIG_FIELDS = ("display_name", "organisation", "kind", "status", "language", "base_ccy", "product_lines", "modules", "notes")
#: 客户看得到的自己。notes、auth_user_id、内部 id 不出门。
PROFILE_FIELDS = ("email", "display_name", "organisation", "kind", "status", "language", "base_ccy", "product_lines",
                  "modules")

LINE_LABEL = {
    "crypto": ("Crypto allocation", "加密配置"),
    "multi_asset": ("Multi-asset mix, including the live account", "多资产组合(含真钱账户)"),
    "world50": ("World50", "World50"),
    "alt_leaders": ("Alt leaders", "山寨龙头"),
    "trend": ("Trend rules", "趋势规则"),
    "tickets": ("Breakout tickets", "突破单票"),
    "research": ("Long/short and event research (paper)", "多空与事件研究(纸面)"),
}
LINE_DESC = {
    "crypto": ("Holding the 24-name crypto core, and every book that tilts, times or protects it - each judged against "
               "simply holding the core over the same days.",
               "持有 24 个币的加密核心,以及在它之上做倾斜、择时、防守的每一本账;每一本都和同期「只持有核心」比。"),
    "multi_asset": ("Crypto, global equities, gold and cash in one mix sized to a drawdown tier. The live account runs this "
                    "line with real money.",
                    "加密、全球股票、黄金、现金按回撤档配比。真钱账户跑的就是这条线。"),
    "world50": ("The 50 largest listed assets - companies, gold, crypto - held equally.",
                "全球最大的 50 个资产(公司、黄金、加密)等权持有。"),
    "alt_leaders": ("Leading non-BTC coins picked by a pre-registered score, against every name that passes the gate.",
                    "按事先登记的打分挑非 BTC 龙头,对照通过门槛的全部名字。"),
    "trend": ("Trend rules on the crypto core, BTC and ETH: held and added to only while making money, flat on a 20-day low.",
              "加密核心、BTC、ETH 上的趋势规则:只在赚钱时持有和加仓,跌破 20 日低点就空仓。"),
    "tickets": ("Single-name long tickets after deep drawdowns and high-volume breakouts, each with a fixed risk stop.",
                "深跌后放量突破的单币多头票,每张固定风险止损。"),
    "research": ("Long/short and event books kept for the record; most are frozen or retired.",
                 "多空与事件账本,留作记录;大多已冻结或退役。"),
}
MODULE_LABEL = {
    "today": ("Today's decision", "今天的决定"),
    "curve": ("Live record", "真钱记录"),
    "pods": ("The risk desk's roster", "风险台名册"),
    "evidence": ("Forward evidence by product line", "按产品线的前向证据"),
    "execution": ("Execution quality", "执行质量"),
    "account": ("Your capital account", "你的资本账户"),
}

#: 证据面账本的层 → 产品线。没登记的层落进 research —— 宁可放在最不显眼的线里,也不悄悄消失。
BOOK_LINE = {"⓪": "crypto", "①": "crypto", "①+③": "crypto", "②": "crypto", "③": "crypto", "ⓠ": "crypto",
             "组合层": "crypto", "单票": "tickets", "④": "research", "事件": "research", "—": "research"}
#: 证据面「其他产品线」的 line → 产品线。没登记的同样落进 research。
OTHER_LINE = {"flex": "multi_asset", "world50": "world50", "alt_leaders": "alt_leaders", "tom_trader": "trend"}
LAYER_LABEL = {"组合层": ("Portfolio layer", "组合层"), "单票": ("Tickets", "单票"), "事件": ("Event", "事件")}

#: 中文名(英文名与一句话用 combine.PUBLIC / 证据面自己的英文;这里只补中文名,一句话中文版以后补)
NAME_ZH = {
    "core_cap": "核心持仓", "core_cap_c40": "核心持仓,单币 40% 上限(对照)", "beta_core": "等权 + 波动率目标",
    "beta_plus_w": "动量倾斜(周频)", "beta_plus_m": "动量倾斜(月频)", "cis_tilt": "CIS 倾斜",
    "multiplier": "敞口择时(0.7–1.3 倍)", "tom_overlay": "盈利加仓覆盖(0.7–1.3 倍)",
    "q_overlay": "相位匹配覆盖(0–1.3 倍)", "q_slow": "相位匹配覆盖,只在趋势下方降敞口",
    "multiplier_v1": "敞口择时 v1(对照)", "multiplier_c1": "敞口择时,只降不升(0.7–1 倍)",
    "tom_overlay_10": "盈利加仓覆盖,上限 1 倍", "q_overlay_c1": "相位匹配覆盖,上限 1 倍",
    "beta_plus_60w": "60 日动量倾斜(周频)", "beta_plus_60m": "60 日动量倾斜(月频)",
    "portfolio_layer": "组合层(0–1 倍)", "portfolio_layer_v2": "组合层 v2(对照)",
    "tokenization_tilt": "代币化基础设施倾斜", "treatment_tilt": "持有人待遇倾斜",
    "hl_mech": "四币规则仓位", "hl_jev": "四币人工仓位", "carry_hl": "资金费套息(对冲)",
    "causal_paper": "资金费率多空", "scalable_book": "多策略多空", "combined_book": "多空合成", "dingge_paper": "事件驱动",
    "fusion_paper": "多 sleeve 融合多空", "two_layer_paper": "两层账本", "r_v2": "突破单票", "r_v4": "突破单票,只留大币红旗",
    "zero_chk": "周期清单(⓪)", "zero_jazz": "管理人的周期判断(⓪)",
    "world50_ew": "World50 等权(默认)", "world50_ewxmom": "World50 等权 + 动量倾斜(仅记录)",
    "alt_top6": "山寨龙头六只(基本面 + 资金流 + 规模 − 波动)", "alt_fo6": "山寨龙头六只(基本面 + 资金流)",
    "alt_gate_ew": "龙头门槛内等权", "flex_35_50_15": "灵活组合固定权重(35% 加密 / 50% World50 / 15% 现金)",
    "flex_x1v_t25": "灵活组合 −25% 回撤档(纸面)", "t25_live": "真钱:−25% 档的真钱账户",
    "tom_core_x1v": "趋势规则 · 加密核心", "tom_btc_x1v": "趋势规则 · BTC", "tom_eth_x1v": "趋势规则 · ETH",
}
BENCH_LABEL = {
    "core": ("Holding the crypto core", "持有加密核心"),
    "world50:EW": ("World50 equal weight", "World50 等权"),
    "alt_leaders:GATE_EW": ("Every name in the leader gate, equal weight", "龙头门槛内全部等权"),
    "flex_x1v:H_T25": ("The -25% tier with its crypto leg simply held", "加密腿只持有的 −25% 档"),
    "flex_x1v:T25": ("The -25% tier on paper", "−25% 档的纸面记录"),
    "tom_trader:CORE_H": ("Holding the crypto core", "持有加密核心"),
    "tom_trader:BTC_H": ("Holding BTC", "持有 BTC"),
    "tom_trader:ETH_H": ("Holding ETH", "持有 ETH"),
}
EVIDENCE_LABEL = {
    "forward": ("Forward record", "前向记录"),
    "forward_young": ("Forward, under 20 days", "前向,不足 20 天"),
    "not_started": ("Opens later", "尚未开始"),
    "caveat": ("Known issue", "有已知问题"),
    "retired": ("Retired", "已退役"),
    "frozen": ("Frozen", "已冻结"),
    "no_record": ("Not readable", "读不到"),
}

HOW_TO_READ = {
    "scope": "This view is configured for you by product line and module. Within a line every book is listed - including "
             "retired, frozen and young ones - so nothing is selected by how it performed.",
    "evidence": "Each row is a forward record: total return over its window, the named benchmark over the same days, and the "
                "difference. Annualised figures appear only after 20 forward days; before that a few days of noise would read "
                "as hundreds of percent a year. live = a real-money account; everything else is a paper record.",
    "today": "Today's decision, the readings it was made on, and the live account's legs as weights - the same record that is "
             "public at /today, nothing recomputed for this view.",
    "currency": "Figures are percentage returns measured in US dollars; no amounts are shown, so your reporting currency "
                "changes no number here yet.",
    "account": "Your capital account opens when a subscription settles. Until then this section says so and shows no "
               "illustrative numbers.",
}
COMPLIANCE = ("Describes what CometCloud's own books and account did; positioning language only. Not investment advice, "
              "not an offer, and not a forecast.")

_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")
_CODE_RE = re.compile(r"^\d{6,10}$")


def normalize_email(s: Any) -> Optional[str]:
    """去空格、小写、格式看得过去 ⇒ 邮箱;否则 None。只做形状校验(收不收得到信由发码那一步说)。"""
    if not isinstance(s, str):
        return None
    e = s.strip().lower()
    if len(e) > 254 or not _EMAIL_RE.match(e):
        return None
    return e


def normalize_code(s: Any) -> Optional[str]:
    """验证码:6–10 位数字(Supabase Auth 默认 6 位,项目里可调到 10)。中间的空格 / 横线去掉。"""
    if not isinstance(s, (str, int)):
        return None
    c = re.sub(r"[\s-]", "", str(s))
    return c if _CODE_RE.match(c) else None


def _canon_list(v: Any, allowed: tuple[str, ...]) -> tuple[Optional[list[str]], Optional[str]]:
    if isinstance(v, str):
        v = [x for x in re.split(r"[,\s]+", v) if x]
    if not isinstance(v, (list, tuple)):
        return None, "must be a list"
    bad = [x for x in v if x not in allowed]
    if bad:
        return None, f"unknown {bad} (allowed: {', '.join(allowed)})"
    keep = set(v)
    return [x for x in allowed if x in keep], None       # 规范顺序、去重


def validate_config(patch: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """配置补丁 → (干净的补丁, 问题)。只收 CONFIG_FIELDS;列表按规范顺序去重;空字符串的文字字段 = 清空(None)。"""
    clean: dict[str, Any] = {}
    problems: list[str] = []
    for k, v in (patch or {}).items():
        if k not in CONFIG_FIELDS:
            problems.append(f"{k}: not a configurable field")
            continue
        if k in ("display_name", "organisation", "notes"):
            if v is None or (isinstance(v, str) and not v.strip()):
                clean[k] = None
            elif isinstance(v, str) and len(v.strip()) <= (2000 if k == "notes" else 120):
                clean[k] = v.strip()
            else:
                problems.append(f"{k}: text up to {2000 if k == 'notes' else 120} characters")
        elif k in ("kind", "status", "language", "base_ccy"):
            allowed = {"kind": KINDS, "status": STATUSES, "language": LANGS, "base_ccy": CCYS}[k]
            if v in allowed:
                clean[k] = v
            else:
                problems.append(f"{k}: one of {', '.join(allowed)}")
        else:
            lst, why = _canon_list(v, LINES if k == "product_lines" else MODULES)
            if why:
                problems.append(f"{k}: {why}")
            elif not lst:
                problems.append(f"{k}: at least one")
            else:
                clean[k] = lst
    return clean, problems


def public_profile(row: Mapping[str, Any]) -> dict[str, Any]:
    """客户看得到的自己:PROFILE_FIELDS + 绑定的钱包(地址与链)。notes / auth_user_id / id 不在里面。"""
    out = {k: row.get(k) for k in PROFILE_FIELDS}
    out["product_lines"] = [x for x in LINES if x in (row.get("product_lines") or [])]
    out["modules"] = [x for x in MODULES if x in (row.get("modules") or [])]
    out["wallet"] = ({"address": row.get("wallet_address"), "chain": row.get("wallet_chain"),
                      "linked_at": row.get("wallet_linked_at")} if row.get("wallet_address") else None)
    return out


def _pair(m: Mapping[str, tuple[str, str]], k: Any, i: int) -> Optional[str]:
    v = m.get(k) if k is not None else None
    return v[i] if v else None


def _book_row(r: Mapping[str, Any], i: int, public: Mapping[str, tuple[str, str]], pod_key: Mapping[str, str]) -> dict:
    bid = r.get("id")
    en_name, en_desc = public.get(bid, (None, None))
    layer = r.get("layer")
    return {
        "id": pod_key.get(bid, bid),
        "name": (NAME_ZH.get(bid) if i else None) or en_name or bid,
        "desc": en_desc,
        "layer": layer, "layer_label": _pair(LAYER_LABEL, layer, i) or layer,
        "evidence_class": r.get("evidence_class"), "evidence_label": _pair(EVIDENCE_LABEL, r.get("evidence_class"), i),
        "live": False, "opens": None,
        "window": r.get("window"), "forward_days": r.get("forward_days"),
        "total_return": r.get("total_return"),
        "benchmark": "core", "benchmark_label": BENCH_LABEL["core"][i],
        "benchmark_return": r.get("core_return_same_window"),
        "excess": r.get("excess_vs_core"),
        "excess_ann": r.get("excess_ann"), "anytime_lower_bound_ann": r.get("anytime_lower_bound_ann"),
        "zero_ruler": r.get("zero_ruler"),
    }


def _other_row(r: Mapping[str, Any], i: int) -> dict:
    rid = r.get("id")
    bench = r.get("benchmark")
    return {
        "id": rid,
        "name": (NAME_ZH.get(rid) if i else None) or r.get("name") or rid,
        "desc": r.get("thesis"),
        "layer": None, "layer_label": None,
        "evidence_class": r.get("evidence_class"), "evidence_label": _pair(EVIDENCE_LABEL, r.get("evidence_class"), i),
        "live": bool(r.get("live")), "opens": r.get("opens"),
        "window": r.get("window"), "forward_days": r.get("forward_days"),
        "total_return": r.get("total_return"),
        "benchmark": bench, "benchmark_label": _pair(BENCH_LABEL, bench, i) or bench,
        "benchmark_return": r.get("benchmark_return_same_window"),
        "excess": r.get("excess_vs_benchmark"),
        "excess_ann": r.get("excess_ann"), "anytime_lower_bound_ann": r.get("anytime_lower_bound_ann"),
        "zero_ruler": None,
    }


def evidence_lines(proof: Optional[Mapping[str, Any]], lines: Iterable[str], lang: str = "en",
                   public: Optional[Mapping[str, tuple[str, str]]] = None,
                   pod_key: Optional[Mapping[str, str]] = None) -> list[dict]:
    """证据面(`/api/v1/proof/books` 的响应体)→ 按客户的产品线分组。**每条线里的行一本不丢**:没有按收益、证据等级
    或任何成绩筛的分支(规矩 2)。行序 = 证据面自己的顺序(配置层登记序)。真钱那一行排在它那条线的最前面。"""
    if public is None:
        from src.data.accounting.combine import PUBLIC as public          # noqa: N811 —— 惰性:纯函数测试可注入
    if pod_key is None:
        from src.data.execution.today_view import POD_KEY as pod_key      # noqa: N811
    i = 1 if lang == "zh" else 0
    want = [x for x in LINES if x in set(lines or [])]
    groups: dict[str, list[dict]] = {x: [] for x in want}
    if proof:
        for r in proof.get("books") or []:
            line = BOOK_LINE.get(r.get("layer"), "research")
            if line in groups:
                groups[line].append(_book_row(r, i, public, pod_key))
        other = proof.get("other_lines") or {}
        for r in (other.get("rows") or []) if other.get("status") == "ok" else []:
            line = OTHER_LINE.get(r.get("line"), "research")
            if line in groups:
                groups[line].append(_other_row(r, i))
    out = []
    for x in want:
        rows = sorted(groups[x], key=lambda row: 0 if row["live"] else 1)     # 稳定排序:只把真钱提前,其余不动
        out.append({"id": x, "label": LINE_LABEL[x][i], "desc": LINE_DESC[x][i], "rows": rows})
    return out


#: 「今天」载荷里各模块的键(其余公共键 d / plan_for / as_of / missing / how_to_read / compliance 总在)
TODAY_KEYS = {"today": ("zero", "desk", "legs", "legs_other", "tickets"), "curve": ("account_curve", "bridge"),
              "pods": ("pods",)}
_TODAY_COMMON = ("status", "d", "plan_for", "is_latest", "as_of", "missing", "how_to_read", "compliance")


def today_subset(today: Optional[Mapping[str, Any]], modules: Iterable[str]) -> Optional[dict]:
    """`/api/v1/today` 的响应体裁到客户的模块。时光机(history)不进门户 v1。没有任何相关模块 ⇒ None。"""
    mods = set(modules or [])
    keys = [k for m, ks in TODAY_KEYS.items() if m in mods for k in ks]
    if not today or not keys:
        return None
    out = {k: today.get(k) for k in _TODAY_COMMON if k in today}
    out.update({k: today.get(k) for k in keys})
    return out


def build_dashboard(row: Mapping[str, Any], today: Optional[Mapping[str, Any]], proof: Optional[Mapping[str, Any]],
                    lang: Optional[str] = None, why: Optional[Mapping[str, str]] = None,
                    public: Optional[Mapping[str, tuple[str, str]]] = None,
                    pod_key: Optional[Mapping[str, str]] = None) -> dict[str, Any]:
    """纯函数。一位客户的看板 = 他的配置 × 已经公开的两份载荷(今天、证据面)。读不到的那一份进 `missing`,
    不拿别的东西顶替;资本账户只对 investor / internal 显示,且在有份额数据之前写「尚未开立」。"""
    lang = lang if lang in LANGS else (row.get("language") if row.get("language") in LANGS else "en")
    i = 1 if lang == "zh" else 0
    mods = [m for m in MODULES if m in set(row.get("modules") or [])]
    lines = [x for x in LINES if x in set(row.get("product_lines") or [])]
    why = dict(why or {})
    missing: list[dict] = []
    sections: dict[str, Any] = {}

    if any(m in mods for m in TODAY_KEYS):
        if today and today.get("status") == "ok":
            sections["today"] = today_subset(today, mods)
        else:
            missing.append({"section": "today", "why": why.get("today") or (today or {}).get("why") or "unreadable"})
    if "evidence" in mods:
        if proof and proof.get("status") == "ok":
            sections["evidence"] = {"as_of": proof.get("as_of"), "lines": evidence_lines(proof, lines, lang, public, pod_key)}
        else:
            missing.append({"section": "evidence", "why": why.get("proof") or "unreadable"})
    if "execution" in mods:
        ex = (proof or {}).get("execution") or {}
        if ex.get("status") == "ok":
            sections["execution"] = {"rows": ex.get("rows") or [], "how_to_read": ex.get("how_to_read")}
        else:
            missing.append({"section": "execution", "why": ex.get("why") or why.get("proof") or "unreadable"})
    if "account" in mods and row.get("kind") in ("investor", "internal"):
        sections["account"] = {"status": "not_opened",
                               "text": ("Your capital account opens when your first subscription settles. Nothing is shown "
                                        "before that - no illustrative figures.",
                                        "你的资本账户在第一笔认购交收后开立。在那之前这里不放任何示意数字。")[i]}

    return {
        "status": "ok", "lang": lang,
        "client": public_profile(row),
        "modules": [{"id": m, "label": MODULE_LABEL[m][i]} for m in mods
                    if m != "account" or row.get("kind") in ("investor", "internal")],
        "lines": [{"id": x, "label": LINE_LABEL[x][i]} for x in lines],
        "sections": sections,
        "missing": missing,
        "how_to_read": HOW_TO_READ,
        "compliance": COMPLIANCE,
    }
