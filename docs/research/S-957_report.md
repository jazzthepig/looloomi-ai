# S-957 报告 —— X1V(Tom)的 200 日线换角色(T-461 / lane-a)

> **状态:未复核;数字未出。** 本轮(lane-a 自动轮次)上下文预算在跑数之前耗尽 —— 报告先落**口径、数据出处、两个必须写清的决定**,
> **表与判由下一轮脚本跑出来后填**。下面的每个数都能在仓库里核到出处;没有数的地方一律写「未出」,不写估计值。

## 0. 问题 0(先于研究)

- **0a 落在哪一层**:③ 层的一条加密腿的**规则版本**(pod:X1V),不另开账 —— X1V 就是真钱 T25 / `flex_x1v` 的加密腿,
  生产核在 `src/data/universe/forward_books.py` 的 `TOM_ARMS["CORE_X1V"]`。
- **0b 读因还是反射**:200 日均线是**反射**(人人看得见的价格指标)。S-957 把它从「机会线」降级成「红旗线」(只许挡/减/提示),
  机会那一侧换成 ≤ 60 天的窗口(60 日收益)。这是 Jazz 12-01「200 日线是红旗线,不是机会线 …… 最长就看 60 日」的直接落法。
- **0c 是不是传统资管的老路**:不是 —— 没有资产类别分桶、没有风险平价、没有门控加杠杆、没有回测挑规则机器:
  **只跑登记的那一个升级版**(外加下面 §2 写明的登记文本对照,只报不判),不搜窗口、不调参数。

## 1. 口径(与 S-956 预注册同式)

| | 生产 P | 升级版 U(登记的唯一一版) |
|---|---|---|
| 作用对象 | ① 的净值(`multiplier_daily` / `core_u_replay`) | 同 P,同一段、同一输入 |
| 进场挡 | `收盘 > 200 日线` **且** 破 20 日高 | **60 日收益 > 0**(x / x[t−60] − 1 > 0)**且** 破 20 日高 |
| 200 日线 | 进场的门 | **红旗**:线下敞口上限 0.5(只减不加) |
| 出场 | 破 20 日低即平 | 同生产 |
| 加仓 | 55 日新高 +0.1、每 +10% +0.1、上限 1.3 | 同生产 |
| 波动率缩放 | 730 日中位数 ÷ 20 日实现波动(risk_scale) | 同生产 |
| 资金费 / 成本 | BTC 永续按天求和 × 365(年化,生产 `tom_inputs` 口径);\|Δ敞口\| × 10bp | 同生产 |

- **HOLD** = 持有 ①(同一段净值,不择时)。
- **窗口** = ① 有数据起(`core_u_replay` 首行 **2023-01-02**)到最新(**2026-11-30**);P 与 U 同段同输入。
- **尺**:只走 `src/data/evaluation/cycle_report.report(arms, base="P", hold="HOLD")` 与 `cycle_report.gate(rep, "U")`;
  回本时间只经它内部的 `house_rules.underwater` + `luw_le`;配对块自助只经 `apparatus.ab_test`(**没有另写尺**)。
- **门(S-956 预注册同式)**:当下周期 ln(U) − ln(P) ≥ 0 **且** 回本时间比较不是 False。全窗口只报不判。
- **回看窗口申报**(`HOUSE_RULES["lookbacks"]`,CI `tests/test_house_rules.py` 查):
  `ma200_red_flag` (200, reduce)· `ma200_entry_gate` (200, veto,P 里 200 日线挡在进场前=挡不是机会)·
  `mom60_entry` (60, enter)· `h20_entry` (20, enter)· `h55_add` (55, add)· `l20_exit` (20, exit)·
  `l10_rally_stop` (10, exit)· `vol20` (20, risk_scale)· `vol730_median` (730, risk_scale)· `warm200` (200, data_gate)。
  > 60 天的窗口只做 CYCLE_LONG_OK 里的事(减 / 挡 / 提示 / 风险尺度 / 数据门 / 描述),不触发进场。

## 2. 两个必须写清的决定(本轮定,下一轮照做)

**(a) 生产版的 bear 到底是 rally 还是 flat —— 登记文本与生产代码不一致。**
S-957 补正写「生产 X1V = `trade_path(bear="flat", exit_mode="l20", vol=True)`(`forward_books.TOM_ARMS["CORE_X1V"]`)」,
而代码里 `TOM_ARMS["CORE_X1V"] = ("CORE", "rally", 0.0, "l20", True)`(`git log -L 38,46:src/data/universe/forward_books.py`:这一行**从加进来那天就是 rally**)。
`bear` 不是小数点差别:`rally` 多一条「平仓后价格重回 20 日高 ⇒ 半仓(0.5)做反弹」的路(`flat` 没有)。
⇒ **门判生产那一档(rally)**(「生产版」按跑着的代码算);**登记文本那一档(flat)只报不判**,连同它的 U 一起在结果 JSON 里对照。

**(b) 红旗上限 0.5 与波动率缩放的先后。** 登记没写。本卡实现为**先封顶再乘缩放**(最终敞口 = min(策略敞口, 0.5) × vol_scale ≤ 0.5);
另一种读法(先乘缩放再封顶)更松(0.5 vs 0.4)。**两种都出,只报不判**(结果 JSON 的 `sensitivity_cap_after_vol`)。

## 3. 数据(只读 lane 可读的表;落点 Mac 数据根,**不进仓库**)

- 文件:`/Volumes/CometCloudAI/cometcloud-local/research/s956_data/s957_data.json`
  · `data_sha12 = 59bc960d7ab7` · 取数时间 `2026-12-01T16:16:46Z` · `core_nav` 1429 行 · `btc_funding` 7580 行。
- 取数脚本:同目录 `fetch_s957.py`(只读;查询原文也写在同目录 `s957_queries.txt`)。
- **查询原文(PostgREST;每页 ≤ 1000 行,带 `order=`,`Prefer: count=exact` 核总行数)**:

```sql
-- 1) ① 的净值(生产 `tom_inputs` 的来路)
SELECT d, nav FROM multiplier_daily WHERE arm = 'core_u_replay' AND d >= '2023-01-01' ORDER BY d;
--   PostgREST: multiplier_daily?select=d,nav&arm=eq.core_u_replay&order=d.asc

-- 2) BTC 永续资金费(按天求和 × 365 = 年化,与生产 tom_inputs 同口径)
SELECT funding_time, funding_rate FROM funding_history
 WHERE venue = 'binance_perp' AND symbol = 'BTC' AND funding_time >= '2023-01-01' ORDER BY funding_time;
--   PostgREST: funding_history?select=funding_time,funding_rate&venue=eq.binance_perp&symbol=eq.BTC&order=funding_time.asc
```

## 4. 脚本与自检(`docs/research/s957_x1v_cycle.py`)

- 核 = 生产 `tom.trade_path` 的**逐行复制**,只多两个开关:`entry ∈ {"ma200","mom60"}`、`redflag_cap`。
  **`entry="ma200"` 且 `redflag_cap=None` 时断言与生产 `tom.trade_path` 逐点相同**(`np.allclose`,脚本内断言;`--selftest` 另用一条
  随机价格序列再验一次 rally / flat 两档)。⇒ 「U 只改两处」是**可核的**,不是口头承诺。
- 数字都在 `docs/research/s957_results.json`(窗口 / 全窗口 / 当下周期 / 事件段 / 门 / 配对块自助 / 逐日诊断 / 3+3 进出场的
  日期+原因+之后 30 天 ① 的走势 / 两个对账)。

**下一轮一步到位**:

```bash
cd ~/Projects/looloomi-ai-lane-a &&
python3 docs/research/s957_x1v_cycle.py --selftest &&
python3 docs/research/s957_x1v_cycle.py --from-json /Volumes/CometCloudAI/cometcloud-local/research/s956_data/s957_data.json
```

然后:把 §5 的表填上 → 写判(`cycle_report.gate` 的 `pass`)→ 表与判写进本报告 → 卡置 `in_review` → 情景文件
(`docs/research/scenarios/lane-a-T-461.json`,阈值要用当日实测价,先登记等于无依据的先验,会污染校准池)→ preflight → 提交推送。

## 5. 结果(全窗口 / 当下周期 / 事件段)—— **未出**

| 格 | ln | 对 P | 对持有 ① | 最大回撤 | 回本时间 | luw vs P |
|---|---|---|---|---|---|---|
| 全窗口 P | 未出 | — | 未出 | 未出 | 未出 | — |
| 全窗口 U | 未出 | 未出 | 未出 | 未出 | 未出 | 未出 |
| 当下周期 P(2023-01-01 起) | 未出 | — | 未出 | 未出 | 未出 | — |
| 当下周期 U | 未出 | 未出 | 未出 | 未出 | 未出 | 未出 |
| 事件段(11 段) | 未出 | 未出 | 未出 | 未出 | 未出 | 未出 |
| 对账:`bear='flat'`(登记文本,只报不判) | 未出 | 未出 | — | — | — | — |
| 敏感:先乘缩放再封顶(只报不判) | 未出 | 未出 | — | — | — | — |

**判:未出。** 门 = `cycle_report.gate(rep, "U")`:当下周期 ln(U) − ln(P) ≥ 0 **且** 回本时间比较不是 False。

## 6. 限制(先写,免得数字出来后被误读)

1. 本轮**没有跑出任何数字** —— 报告里所有数都是「未出」,不是 0、不是「差不多」。
2. 窗口起点 = ① 有数据起(2023-01-02),**比生产的 `TOM_WARM_FROM = 2024-01-01` 更早** ⇒ 前 200 根是核自带的预热(敞口 1.0),
   且 **波动率缩放的 730 日中位数窗口在 2024 年之前比生产算得短**(生产从 2024-01-01 起算)。这条臂是「回放上的生产规则」,
   与生产前向账(`forward_book_nav` / `tom_trader`)在 2024–2025 段**不是同一条曲线**(生产那条不可读:`forward_book_nav` 不在
   lane 只读清单里,没法逐点对账 —— 这是限制,不是「已核对」)。
3. `bear` 的登记文本与代码不一致(§2a):两个都跑,**判用生产那一档**;若复核认为应以登记文本为准,结论就在
   `reconciliation_flat` 里,不用重跑。
4. 事件段的样本小 ⇒ 段级数字只作描述,不作判据。
5. 本卡是**回放**,不是前向:过了门也只是「作为新 pod 版本进名册前向纸面(⓪ 当闸)」,**真钱改规则要 Jazz 签**。

**未复核**(lane-a 交付,等 Seth 复核)。
