# T-452 —— S-940 – S-943(多资产)的设计复核:只对规则与算式,不重算

- **复核对象**:台账「S-940 – S-943 共用口径」(`REFUTATION_LEDGER.md:36820–36828`)、S-940 预注册(`:36830–36836`)、S-941(`:36839–36844`)、S-942(`:36847–36854`)、S-943(`:36857–36863`)、结果(`:36865–36886`,标「未复核」)。
- **脚本**:`docs/research/s940_multi_asset.py`,415 行,**sha256 前 12 位 = `53a0a52aec97`**(与卡上写的相同 ✓)。本次**没有运行、没有改一行**;只对着原文逐条核。
- **对的生产件**:`src/data/universe/flex_alloc.py`、`src/data/signals/tom.py`、`src/data/universe/forward_books.py`、`src/data/evaluation/house_rules.py`、`docs/RULEBOOK.md`。
- **结论**:**(a) ✓ · (b) ✓(一句要收紧)· (c) ✓(三处登记没写死)· (d) ✓(一处要写死)· (e) ✗(漏写 5 条)**。四条判据(n1–n4 / r1–r4)的算式与方向全部对上登记,没有被写反、也没有偷换基准;问题集中在**登记没写死的实现细节**与**一句取数表述**(① 序列不是生产那条)。

---

## (a) 核与权重 —— ✓

### 三条腿的臂:原样调生产核

| 项 | 脚本 | 生产 | 结论 |
|---|---|---|---|
| 调仓间隔 | `REB = 21`(52) | `FLEX_REB_DAYS = 21`(`forward_books.py:49`) | ✓ |
| 换手成本 | `COST = 20/1e4`(52) | `COST_CRYPTO = 20/1e4`(`forward_books.py:29`) | ✓ |
| 核 | `FA.dynamic_mix_nav(...)`(118–125) | 同一函数(`flex_alloc.py:121`) | ✓ |
| 权重 | `FA.rb_weights(h, base)`(125) | `fa.rb_weights(hist)`(`forward_books.py:373`,默认 base=`BASE_T25`、默认 BOUNDS) | ✓ |
| 常数臂 | `lambda h, d: dict(base3)`(282、283、284) | `fa.BASE_T25`(`forward_books.py:372`) | ✓ |
| 共同日 | `pd.concat(legs3, axis=1).dropna().index`(275) | 核内 `df = pd.concat(legs, axis=1).dropna()`(`flex_alloc.py:131`) | ✓ 同一条 |
| 股 / 金 | eodhd ACWI / XAUUSD(257) | `FLEX_TRADFI = (("ACWI","equity"),("XAUUSD","gold"))`(`forward_books.py:252`) | ✓ |

臂与登记一一对上(:36833):LIVE = 生产 RBv2(现金收益 0)(281)· T25_K = 常数 30/30/20(282)· HOLD = 同样 30/30/20、加密腿换成「持有 ①」(283)· G6040 = ACWI 60 / AGG 40 常数(284)· ACWI 单持(286–288)· ① 单持(286–288)。

### 多于三条腿时的覆盖:方式正确、一定还原

- `legs_override`(:102–115):`FA.LEGS = tuple(legs)`;边界用 **`FA.BOUNDS.clear()` + `FA.BOUNDS.update(bounds)`** —— **原地改是必须的**:`clip_to_budget(w, bounds=BOUNDS)`(`flex_alloc.py:55`)的默认参数在**定义时**绑定了那个 dict 对象;若改成 `FA.BOUNDS = {...}` 重新绑定,默认参数仍指旧对象,覆盖不会生效。脚本的做法对 ✓。
- LEGS 覆盖对三处都生效,因为那三处都是**调用时读模块全局**、不是 import 时拷贝:`clip_to_budget` 的 `for k in LEGS`(`flex_alloc.py:57`)· `rb_weights` 的 `rets[list(LEGS)]` 与 `b = [base[k] for k in LEGS]`(`flex_alloc.py:66`、`:72`)· `dynamic_mix_nav` 的 `reindex(list(LEGS))`(`flex_alloc.py:139`、`:149`)。
- 还原:`try/finally`(:110–115)保证一定还原;`selftest()` 前后各断言一次 `FA.LEGS == legs0 and FA.BOUNDS == b0`(:368–371、:400)✓。
- **RP 的嵌套覆盖**(:149–150):`rp_weights_fn` 内层 `with legs_override(live_names, live_bounds)` 包住 `FA.rb_weights(hist[list(live_names)], live_base)`。内层保存的是**外层当时**的 LEGS/BOUNDS,退出时还原回外层(4 腿),外层退出再还原回原值 ✓ —— 嵌套不串、不会把 3 腿边界漏给 4 腿臂。
- 还原的是**内容**不是对象(:105 `old_bounds = dict(FA.BOUNDS)`):因为 `clip_to_budget` 的默认参数绑的是同一个对象,内容还原就够 ✓。

**一条要记的(不是错)**:内层 `legs_override` 用 `live_bounds`(3 腿边界)覆盖外层的 4 腿边界,退出时按快照还原 —— 顺序对,但这条依赖「`clip_to_budget` 只在 `rb_weights` 里被调、且 `rb_weights` 只在嵌套里以 3 腿调用」这一现状;以后若有人在 4 腿上下文里直接调 `rb_weights`,必须同样套 `legs_override`。

---

## (b) 加密腿 —— ✓(规则与算式逐条对上;「= 生产现状」那句要收紧)

| 登记原文 | 实现 | 结论 |
|---|---|---|
| 「加密腿 X1V = 生产 `trade_path(①, 'rally', 0, 'l20', vol=True)` + `trade_returns`」(:36823) | :44–45 `KEY, BEAR, SIZE, EXIT, VOL = TOM_ARMS["CORE_X1V"]` + `assert (BEAR, SIZE, EXIT, VOL) == ("rally", 0.0, "l20", True)`;`trade_path(core, BEAR, SIZE, EXIT, VOL)`、`trade_returns(core, g, fund_ann)`(:76–77) | ✓ 生产 `TOM_ARMS["CORE_X1V"] = ("CORE","rally",0.0,"l20",True)`(`forward_books.py:43`)完全一致;断言会在生产改了臂时炸掉 |
| 「① = `core_variants_daily` cap_pit24,2019-01-01 起」(:36823) | `CORE_FROM = 2019-01-01`(:49)+ `core = core[core.index >= CORE_FROM]`(:253) | ✓ |
| 「资金费 = BTC 币安永续按天求和 × 365」(:36823) | `fund = ser(j["fund"]) * 365`(:254) | ✓ 与生产 `funding_history` 币安永续按天求和 × 365(`forward_books.py:224`)同一算法 |
| 「2020-01 以前 `trade_returns` 默认 10%」(:36823) | `trade_returns` 内 `f = funding_ann.reindex(s.index).ffill().fillna(0.10)/365`(`tom.py:131`) | ✓ 缺值才取 10%(年化),有值按日率 |
| 腿 NAV 的构造 | `nav = concat([Series([1.0], index=[core.index[0]]), (1+r).cumprod()])`(:81) | ✓ 与生产 `run_tom_trader` 的 `nav *= 1 + float(x)`(`forward_books.py:448`)同一算法;核内再取 `pct_change`(`flex_alloc.py:134`)⇒ 加密腿日收益 = `trade_returns`,不重复计费 |

**LIVE_Y2 的「空仓部分计息」与 `trade_returns` 的 g 前移一天一致 ✓**:脚本 `idle = (1 - g.reindex(core.index).shift(1)).clip(lower=0, upper=1)`(:79)用的正是 `g[d-1]`;`trade_returns` 里 `gp = g.reindex(s.index).shift(1)`(`tom.py:129`)、`r = gp*px - …`(`tom.py:132`)也是 g[d-1] 作用于 d ⇒ **两侧同一天**。登记式「加密腿日收益 r′ = r + max(0, 1 − g_前一日) × y(g > 1 的日子不变)」(:36842)与实现逐项对上:`g>1` 时 `1-g<0` ⇒ clip 到 0(登记那句「g > 1 的日子不变」)✓;`g=0.5`(rally 腿)时算 0.5 —— 这是**登记式本身**的要求,不是实现自己加的 ✓。

**要收紧的一句(登记表述,不是实现错)**:登记写 LIVE「**= 生产现状**」(:36833)、加密腿「生产 `trade_path(① …)`」(:36823),但生产的前向 ① 取的是 `multiplier_daily` arm `eq.core_u_replay`(= ① cap_a1_u 的回放 NAV,`forward_books.py:214`),本研究用的是 `core_variants_daily` 的 `cap_pit24`(登记 :36823 亦如此写)。**这两条不是同一条序列** —— T-411 已量过(2025-03-02:生产 +12.33% / 库 cap_pit24 +14.18% / 研究面板 0.00%;`tasks/BOARD.md` T-411 行)。所以 LIVE 是「**生产规则 + 研究序列**」,不是逐位生产现状。规则与算式仍 ✓(登记自己写的就是 cap_pit24),但「= 生产现状」这句应改成「= 生产规则;① 用 cap_pit24,与生产前向 CORE 非同一条」。

---

## (c) 共用口径 —— ✓(三处实现细节登记没写死)

- **窗口 J0**:J0_FROM = 2019-07-22(:50),`j0 = common[common >= J0_FROM][0]`(:276)✓ = 登记「判的起点 J0 = 2019-07-22 起第一个共同日(X1V 200 天预热之后)」(:36825);共同日 = 三条腿都有价的日子(:275)= 传统资产的工作日 ✓。
- **终点**:`end = common[common <= END][-1]`,END = 2026-11-27(:50、:277)✓ = 登记「终点 = 2026-11-27 前最后一个共同日」。
- **分段**:D = [j0, 2022-12-31]、H = [2023-01-01, end](:229 `("D", j0, split-1d)`、`("H", split, end)`)✓ = 登记(:36825)。
  - **登记没写死的第一处**:段内净值按 `seg()` 以「区间内**第一个观测**」归一(:160–162),而 H 段的第一个观测是 2023-01-01 之后的第一个共同日(结果文件里 H 的第一块从 2023-01-03 起)。⇒ **D 段末与 H 段首之间的那一笔涨跌既不在 D 也不在 H**(两段各自归一一次)。登记只给了日历区间,没写段边界那一笔归谁。整窗口径(ALL)不受影响(连续,`:229`)。
- **现金 y**:`cash_yield`(:67–71)= `max(0, fed_funds − 0.30)/100/365`,日历日、ffill ✓ = 登记「`macro_daily` fed_funds(年化 %)− 0.30 个百分点(代币化国债的费),按日历日 /365,下限 0」(:36823);核里的用法 `(1 − Σhold) × _between(cash_ret, prev, d)`(`flex_alloc.py:145`)= 登记「`cash_ret` 按 (上一个共同日, 当天] 复利」(:36824)✓ —— 现金按**日历日**复利,不是按共同日。
- **接缝规则**:`splice()`(:85–97)= 重叠段(≥ 2022-09-01)eodhd/yfinance 比值的中位数偏离 1 ≤ 0.5% 且 q90 − q10 ≤ 1% 才接,yfinance 段乘该中位数 ✓ **逐字对上登记**(:36823);不过 ⇒ 该腿不报 ✓(结果:TLT/TIP/EEM 三条都判「数据不可用」,中位 0.909 / 0.928 / 0.955、q90−q10 0.121 / 0.085 / 0.071 ⇒ 与登记 :36882 写的「0.91 / 0.93 / 0.96、0.07 – 0.12」同量级 ✓)。
  - **登记没写死的第三处**:脚本另加了「重叠不足 60 天 ⇒ 不可用」的可用性门槛(:91–92),登记只写了两个比值判据。本窗口重叠 1030 / 1030 / 952 天,没触发。
- **LUW 右截断与同高点「不可评」**:`luw()`(:165–176)按**日历天**算最长水下段,段末仍在水下 ⇒ 算到段末并标 `censored_from` ✓ = 登记「段末仍在水下 ⇒ 算到段末(右截断)」(:36826);`luw_le()`(:179–183)在两条臂 `censored_from` 相同时返回 `None` ⇒ 三值语义下的「不可评」✓ = 登记「两条臂都从同一个高点日起被段末截断 ⇒ 这一对的 LUW 比较『不可评』」(:36826);合取用 `tri_and`(:241–246)✓ = 登记「每条判据三值 …… 无假而有不可评 ⇒ 不可判,不算过」(:36827)。
- **91 天块与状态**:`blocks()`(:204–215)= 从段起点每 91 个日历天一块、不足一块丢掉 ✓;块超额 = (1 + 臂块收益)/(1 + 参照块收益) − 1 ✓ = 登记(:36826);状态 = 块首日(≤ 那天的最后一个观测)① 对自己 200 日均线 × ACWI 对自己 200 日均线(:193–201,`core.rolling(200).mean()` / `acwi.rolling(200).mean()`,`at(d)` 取 ≤ d 的最后一个观测)✓ **逐字对上登记**。
  - **登记没写死的第二处**:块收益取「块内第一个观测 → 末个观测」(:209–211),不是「上一块末值 → 本块末值」;块起始日若不是交易日,块内第一个观测是下一个交易日 ⇒ 每块起点的一小段被丢掉。登记只写了「块超额 = …」,没写块收益怎么取 —— 按 RULEBOOK「每个判据的算式写进预注册」,这里应写死。
  - 另:`by_state`(:218–222)把状态为 `None` 的块也收成一个桶(键 `None`),而 n4 / r4 的聚合用 `if bl["state"]` 把它们滤掉(:333、:347)⇒ 两套处理。本窗口 ① 的 200 日均线在 j0 当天已可用(① 自 2019-01-01 起,200 个观测 ≈ 2019-07-20),没有 `None` 块(结果里三个状态桶都是字符串键)—— 口径上是隐患,本窗口未触发。

---

## (d) S-942 / S-943 逐条对照 —— ✓(一处要写死)

### S-942(登记 :36850–36851;脚本 :293–295、:332–340)

| 判据(登记原文) | 实现(行号) | 结论 |
|---|---|---|
| (n1)「H 段 LUW_DUR4 ≤ LUW_LIVE_Y」 | :338 `luw_le(Dd["H"]["luw"], L["H"]["luw"])` | ✓ 三值(同高点截断 ⇒ None ⇒ 不可判) |
| (n2)「H 段 ln_DUR4 ≥ ln_LIVE_Y − 0.02」 | :338 `bool(Dd["H"]["ln"] >= L["H"]["ln"] - 0.02)` | ✓ |
| (n3)「D 段最大回撤 DUR4 不深于 LIVE_Y」 | :339 `bool(Dd["D"]["max_dd"] >= L["D"]["max_dd"])`(max_dd 为负,越大越浅) | ✓ |
| (n4)「D + H 两段合起来,ACWI 在 200 日线下的块,块超额(对 LIVE_Y)均值 ≥ 0」 | :332–334 取 D、H 两段全部块、状态以 `e↓` 结尾者求均值;:339 `bool(m4 >= 0)` | ✓(D、H 两段合起来 ✓;参照 = LIVE_Y ✓,`report(..., "LIVE_Y", ...)` :327) |
| 「全过才过」 | :340 `tri_and([...])` | ✓ |

臂 DUR4 逐项对上登记(:36850):腿 = 加密 X1V / ACWI / XAUUSD / AGG(:295 `{**legs3, "dur": B["agg"]}`)✓ · 底 = 30/30/20/20、现金 0(:293 `base4 = {**base3, "dur": 0.20}`)✓ · 边界 加密 (0.20,0.40)/股 (0.20,0.40)/金 (0.10,0.30)/久期 (0.10,0.30)(:294 `bounds4 = {**bounds3, "dur": (0.10, 0.30)}`;前三档 = 生产 `BOUNDS`(:32))✓ · 权重算法 = 生产 `rb_weights`(:295 走 `run_rb` → `FA.rb_weights`;其中「63 日波动倒数、缩放到底的事前波动、按边界截断、合计 > 1 等比缩回」正是 `flex_alloc.py:64–78` 的原逻辑)✓ · 截断后剩下的现金按 y 计息(:295 `cash_ret=y`)✓。

### S-943(登记 :36860–36861;脚本 :132–155、:300–319、:341–354)

- 「63 个共同日的日波动(下限 0.002)倒数,归一到合计 1」→ :137–142 `hist[list(names)].dropna().tail(FA.VOL_WINDOW)`(63)、`SIGMA_FLOOR`(0.002)、`(1/sig)/(1/sig).sum()` ✓
- 「加密 > 0.40 ⇒ 截到 0.40,多出来的按其余三条腿的比例分掉」→ :143–148 ✓
- 「再整体乘以 k = min(L, σ_LIVE / σ_RP)」→ :152–153;σ_RP 与 σ_LIVE 用**同一份 63 日协方差**(:140 `cov`);σ_LIVE 用当天 LIVE 目标权重(:149–151 `FA.rb_weights(hist[list(live_names)], live_base)`)✓ = 登记「σ = 同一份 63 日协方差下的事前组合波动,σ_LIVE = LIVE_Y 当天目标权重的事前波动」✓(LIVE_Y 与 LIVE 目标权重相同,:290 只多传 `cash_ret=y` ✓)
- 「融资:合计 > 1 时,核的 `cash_ret`(1 − Σw)× y 就是按 y 借钱」→ 核内 `(1 − Σhold) × _between(cash_ret, …)`(`flex_alloc.py:145`);Σw>1 ⇒ 系数为负 ⇒ 付 y ✓
- 「另加利差 1.0%/年:`overlay_ret` = −max(0, Σ目标权重 − 1) × 0.01 / 365(按目标权重近似,写明)」→ :313–318 `borrow = ts.reindex(cal, method="ffill").fillna(1.0).sub(1.0).clip(lower=0)`(Σ目标权重 ffilled 到日历日)、`ov = -(borrow * SPREAD/365)` ✓ —— 近似方式与登记一致(按**目标**权重,不按漂移后的 `hold`),脚本与登记都写明了 ✓

| 判据(登记原文) | 实现(行号) | 结论 |
|---|---|---|
| (r1)「H 段 LUW ≤ LIVE_Y」 | :350 `luw_le(R["H"]["luw"], rep943["LIVE_Y"]["H"]["luw"])` | ✓ 三值 |
| (r2)「H 段 ln ≥ LIVE_Y」 | :350 `bool(R["H"]["ln"] >= rep943["LIVE_Y"]["H"]["ln"])` | ✓ |
| (r3)「D、H 两段最大回撤都不比 LIVE_Y 深 3 个百分点以上」 | :351 `bool(all(R[t]["max_dd"] >= rep943["LIVE_Y"][t]["max_dd"] - 0.03 for t in ("D","H")))` | ✓ |
| (r4)「D + H 合起来,四种状态里至少三种的块超额(对 LIVE_Y)均值 ≥ 0」 | :344–349 合并 D+H 的块、按状态求均值、数「均值 ≥ 0」的状态数、:352 `ok_states >= 3` | ✓(方向对) |

**要写死的一处**:实现只数「**出现过**的状态」(:344–349 的 `st` 字典按块建),登记写的是「四种状态里至少三种」。本窗口只出现三种(c↑e↑ / c↓e↑ / c↓e↓)⇒ 「出现过的三种」与「四种里的三种」在这个窗口恰好同义;若某状态整段没出现,两种读法结论会分岔(不出现的状态凑不满三种 ⇒ 必不过)。登记应写死「只数出现过的状态」还是「四种都要算」。

---

## (e) HOUSE_RULES 的 varies —— ✗(漏写 5 条)

脚本 :35–43 的声明本身合规:`uses = ["EXPOSURE", "PORTFOLIO"]` ✓ 都在 `house_rules.RULE_SETS` 里(`house_rules.py:36`)✓;四条 `varies` 每条都带 S-编号 ✓(CI 要求:`tests/test_house_rules.py:103`)✓。

**卡上点名的那条 ✓**:常数 T25_K 对 RBv2 的那句**没有被写成判定** —— 台账把它放在结果里并明确标「一处登记以外的观察」(:36878),S-940 预注册写的是「**不判**」(:36835),脚本里 S-940 也没有 judge(`run()` 只产出 `S942_judge` / `S943_judge`,:360)✓。

**但有几条行为,登记与 varies 都没写**:

1. **RP 观测不足时的回退**(:138–139):`len(win) < FA.MIN_OBS(40)` ⇒ 权重直接取 `live_base`(crypto .30 / equity .30 / gold .20 / **dur 0**),**既不乘 k、也不受加密 0.40 截断**。登记(:36860)只写了「每次调仓:63 个共同日的日波动…归一到合计 1…再整体乘以 k」,没有这条回退。本窗口首个调仓点已有约 140 个共同日 ⇒ 未触发,但代码在。
2. **块收益的取法**(块内首观测 → 末观测)与**段边界那一笔的归属**(D 段末与 H 段首之间那一笔不在任何一段)—— 见 (c)。这两条都是判据算式的一部分(RULEBOOK「每个判据的算式写进预注册」),登记与 varies 都该写。
3. **接缝的 60 个重叠日门槛**(:91–92)—— 登记只写了两个比值判据。
4. **① 序列与生产 CORE 不是同一条**(cap_pit24 vs `core_u_replay`)—— 见 (b);它让「LIVE = 生产现状」被读成比实际更强的承诺。
5. **状态为 `None` 的块**:报告里进了一个 `None` 桶,n4 / r4 的聚合里又被滤掉(:218–222 vs :333、:347)—— 本窗口未触发。

**另有一条影响可复核性**:脚本与结果文件**都还没入库**(`docs/research/s940_multi_asset.py`、`s940_results.json` 在主仓库工作区里是未跟踪状态)⇒ CI 的 `HOUSE_RULES` 检查(`tests/test_house_rules.py:89`)扫不到它;而它一旦入库就会被扫(`s940_…` 落在 `s(\d+)_` 且编号 ≥ 929 的范围内)。建议把脚本入库,让 CI 真的盯住它。

---

## 复核边界(声明)

- 本次**没有重跑、没有改脚本、没有评价结果、没有登记情景**;上文只对**规则与算式**,结论以卡上的 acceptance 为准。
- 引用的结果数字只用于**核对实现是否按登记执行**(窗口、区间、块数、状态桶、权重均值、splice 判定),不代表对结果的评价。
- 引用的生产行号取自主仓库工作区当前版本(commit `a4d59542`);脚本 sha256 前 12 位 `53a0a52aec97`。
