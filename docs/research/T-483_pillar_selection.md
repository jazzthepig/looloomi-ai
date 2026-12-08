# T-483 —— CIS 五个分项(F / M / O / S / A)各自对面板的挑选力

> **状态:2026-12-09 第二轮部分交付 —— 方法与数据已定稿并实测,①-⑤ 的逐条数字尚未跑出**
> (本轮上下文 78k 被钩子限行,`--run` 被拦;数据已缓存,下一轮一条命令出结果。)
> 下面的「数字」一节留空是**故意的**:宁可空,不要编。

## 0. 问题 0(先于任何研究)

| 问 | 答 |
|---|---|
| 0a 落在一个组合的哪一层? | ② 面板内倾斜 —— CIS 的活就在这一层。这张卡是**分项解剖**,不新增 sleeve、不新增敞口;层 ① 的 beta、③ 的敞口、④ 的 pure-alpha 都没碰。 |
| 0b 读的是因还是反射? | 读**反射**(CIS 分项分数、30 天超额都是价格走完之后的波前)。所以它的产出最多是 ② 的执行细节 —— 哪一根分项在挑 —— 不是新的来源。 |
| 0c 是不是传统资管的老路? | 不是。没有资产类别分桶、没有风险平价、没有门控加杠杆、没有「回测挑规则机器」:量法是写死的单一口径,判据写死,只有一条组合臂(F + O),不调权重不搜参数。 |

## 1. 量法(跑之前写死,跑完不改)

- 截面:每个信号日 d,加密宇宙里 outcome 已到期的名字(有 d→d+30 收益)。
- 分数:当日分项分(pillar_f/m/o/s/a,综合分)。
- 组:按分数排序,顶 1/3 与底 1/3(等权组)。
- 超额:`excess = a_ret − panel_fwd_30d`(a_ret = 该名 d→d+30 收益;panel_fwd_30d = 同日**加密等权面板** 30 天收益)。
- 每日统计量:`mean(顶组 excess) − mean(底组 excess)`(百分点)。
- 全段统计量:每日统计量的等权平均。
- 重建段另按**不重叠的 30 天窗**取样(窗值 = 窗内每日统计量均值)→ 均值 / Newey–West t / 正窗占比。
- regime 分段:`regime_daily` 当日标签(不是打分表自带的 regime 字段);每 regime ≥ 6 个有效窗才报。
- 本底(零分布):**每天在名字之间打乱该臂的分数**(保留当日分布),≥ 500 次;分位走 `apparatus.percentile_of`,零分布走 `apparatus.null_distribution`,打乱走 `apparatus.shuffle_within`。
- **预注册判据**:某臂「全段分位 ≥ 0.95」且「至少两个 regime 里实际值与全段同号」⇒ 这一项有挑的信息。综合分同一判据。
- **镜像判据(另报,标明是镜像)**:分位 ≤ 0.05 且同号 ⇒ 「反向有挑的信息」。预注册判据本身没动;加这一栏的理由写在这里 —— 卡上 prior_value 已经预告了负向读数(S-977:综合 −2.36、M −4.57、S −6.65、A −8.41),只报正向那一栏会把「倒挂」本身藏起来。

## 2. 两段,分开写

| 段 | 分数来源 | 区间 | 证据力 |
|---|---|---|---|
| 已发布段 | `cis_official_daily`(code_ref `cis-standard-v1.2`) | 2026-10-10 → 2026-11-07(29 天;outcome 要 d+30 ≤ 12-07 最新收盘) | 强:发布出去的那一份 |
| 重建段 | `cis_rebuild_daily`(code_ref `cis-standard-v1.3`) | 2023-01-01 → 2026-10-09 | 弱:按当前标准回算,**含设计时看过的数据** |

两段不重叠(官方段起点 = 重建段终点 + 1 天)。判语以全段 + 分 regime 为准,但两段分别写。

`composite` 的列口径:已发布段取 `cis_official_daily.cis_score`,重建段取 `cis_rebuild_daily.raw_score` —— 两者同为「未经 regime 调整的综合分」(`cis_rebuild_daily.score` ≡ 官方 `regime_adjusted_score`,不用)。重叠 10 个 (symbol, d) 里 7 个逐位相等(其余 3 个是 v1.2 → v1.3 的口径差)。

## 3. 实测:数据与 bug(本轮已核,数字原样)

拉数(只读 anon PostgREST,每张表都核过服务端 count 与实取行数):

| 表 | 取法 | 行数 | 覆盖 |
|---|---|---|---|
| `cis_standard_outcomes` | `grp=eq.crypto`,分页 1000/页,带 `order=symbol.asc,d.asc` | 33,180 | d ∈ [2023-01-01, 2026-11-07] |
| `cis_official_daily` | 全表 | 3,303 | d ∈ [2026-10-10, 2026-12-07] |
| `cis_rebuild_daily` | 按加密 symbol 分片,d ∈ [2023-01-01, 2026-10-09] | 124,798 | — |
| `regime_daily` | 全表 | 555 | d ∈ [2025-05-03, 2026-12-07] |

`regime_daily` 标签两套大小写(`RISK_OFF`/`Risk-Off`、`TIGHTENING`/`Tightening`、`NEUTRAL`/`Neutral`),已归一化;`None`/`"None"` 当缺失。归一化后标签:RISK_OFF 180 · TIGHTENING 175 · EASING 132 · RISK_ON 54 · STAGFLATION 6 · NEUTRAL 5。

**regime 维度的硬约束**:`regime_daily` 只从 2025-05-03 开始 ⇒ 重建段的 regime 拆分只覆盖 2025-05-03 → 2026-10-09(约 527 天 ≈ 17 个不重叠 30 天窗);再按每个 regime ≥ 6 个有效窗筛,多数 regime 会**不够 6 窗 ⇒ 不报**。这是数据覆盖决定的,不是选择。

**脚本里修掉的三个真 bug**(不修就会给出错的答案):

1. **重建段过滤写反**:`if d > REBUILT_TO or d < PUBLISHED_FROM: continue` —— 后半句把 2023-01-01 → 2026-10-09 全部砍掉,重建段原本恒为空(会静默产出「没有窗」的结果)。
2. **分页读没有重试**:上一轮后台跑就挂在分页超时上(TimeoutError)。现在每页 4 次重试 + 退避,且取回行数与服务端 count 不一致就退出。
3. **`float(t)` 在 `newey_west_t` 返回 None 时崩**:窗数 < lags+2 时它返回 `(None, None, None)` —— 那是「算不出」,不是 0。上一轮后台跑的最后一行 traceback 就在这。

**零分布的算力**:整列一次 `shuffle_within` 在重建段规模上要 194 ms/次(900 个组 × object dtype 的组内比较),8 臂 × 500 抽 × 2 段 ≈ 不可跑;改成**逐日块**调用同一个 apparatus 函数(块内均匀置换)只要 4 ms/次 ⇒ 全部零分布约 3-5 分钟。统计量完全一样。

## 4. 数字(待跑 —— 下一轮填)

跑完填:① 已发布段复算(对 Seth 的 29 天数:综合 −2.36 / F +4.13 / M −4.57 / O +6.07 / S −6.65 / A −8.41)② 重建段逐分项 + 综合分的均值 / t / 正窗占比 ③ 分 regime ④ 随机标签本底分位与预注册判据(外加镜像判据)⑤ F + O 等权组合臂(只这一条)。

产物:`docs/research/T-483_pillar_selection_results.json`(由 `--merge` 写)与 Mac 数据根 `/Volumes/CometCloudAI/cometcloud-local/research/t483/summary.json`、逐日统计量 `daily_stats.json`。

## 5. 前向预期(跑之前写的,不动)

`docs/research/scenarios/lane-b-T-483.json` —— 5 条:2 条自动 state:(pillar_S 构成 taker_buy_share_30d 仍在 0.40–0.60;breadth_above_ma50 仍 > 0),3 条 manual 绑官方段新样本(outcome 到期后 pillar_O 仍正 / pillar_A 仍负 / 综合分仍负),到期 2026-12-31 与 2027-01-08,按 Brier 结算。
