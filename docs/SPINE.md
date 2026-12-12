# SPINE.md — 应用通路的结构基准

> **这份文件回答一个问题:一个能力,现在走哪条路?**
> 每个 agent(Seth / Austin / Minimax-A / Minimax-C / 未来的失忆的我)在重组记忆时读它,
> 用它对齐方向。**它不记录"是什么"(那是 ARCHITECTURE.md),不记录"现在几行"(那是
> PROJECT_STATE.md),只记录"哪条是活的、哪条已退役"。**
>
> **§2 的表由 `tests/test_spine_is_current.py` 校验 —— 它不是散文,写错会红。**

---

## §1 为什么需要这份文件

2026-09-16 一次排查,在**五个**地方找到同一个形状:

```
signal_outcomes 7743 行  ←→ signal_journal 290 行     → 早有 signal_outcomes_unified 视图,消费者不读
entities 1 行/decisions 0 ←→ treasury_* 102/893 行     → HNSW 索引着空的那个
market_state_vectors.vec ←→ .vec_full 582 行有值       → HNSW 索引着 NULL 列
similar_market_states()  ←→ regime_match.py            → 两个都对,两个都零调用
```

共同形状:**旧的那条路从来没有被退役,只是被绕过了。**

绕过不留痕迹。于是仪表、索引、注释、和下一个接手的 agent,全都指着已经没有数据的那半边。
**这不是谁不小心,是没有一个地方规定"哪条是活的"** —— 每个 agent 重组记忆时,
从它碰巧读到的那个压缩指针各自重建方向,于是各自建了一条新的、都对的、都没人用的路。

最后一条实例发生在写这份文件的当天:MEMORY.md 里白纸黑字写着
「读 `signal_outcomes_unified`,单读任一表静默丢一半历史」,而我读完之后,
仍然提议新建一个叫 `forward_record` 的视图 —— **同一个东西的第六个名字。**

**所以这份文件的判据不是"写得对",是"能不能挡住这件事再发生一次"。**

---

## §2 主干 —— 六段,每段一条活路

| # | 段 | 唯一活实现 | 消费者 | 状态 |
|---|---|---|---|---|
| 1 | 测量·价格 | `ohlcv_daily`(基表)→ `ohlcv_daily_canonical`(去重+量纲归一)· **S-698(10-30):`binance_hist` 曾是两个约定** —— 209 个标的里 168 个是 U 本位永续的 bar,2026-08-08 起被现货接上;一次性修复(`market/binance_hist_repair`,data.binance.vision 现货月档;循环 10-30 17:35 做完退役)把它统一成现货并往前补到现货上市日,原来的永续 bar 原样存进 `binance_um_hist`(不进收益序列);32 个没有现货对的仍在原处、08-08 起停更 | 23 处读基表 · `outcome_tracker` 读视图 | 🟢 **S-361 已修**(视图曾停 39 天) |
| 1b | 测量·注意力(外部,研究用)| `social_daily`(Santiment 社交提及 / 情绪,日;**免费档滚动 1 年、不含最近 30 天 ⇒ 只能做历史检验,不是实时信号**)· `sharpe_mindshare_snap`(Sharpe 代币 mindshare 日快照;供应方没有代币历史 ⇒ 前向只靠我们自存;**12-09 起暂停** —— 供应方改会员制、Jazz 定先不买,序列停在 2026-11-20,共 32 张)· `sharpe_narrative_mindshare`(叙事层,2026-03 起)· `santiment_slug_map`(映射规则 = 台账 S-628 预注册) · **散户资金的痕迹(11-07,对手盘族)** `upbit_daily`(Upbit KRW 日线,UTC 切日;Upbit 已下架的市场取不到 ⇒ 幸存者)· `upbit_market_event_daily`(Upbit 自己的 warning + 五个 caution,当天 OR,**只有前向**)· `events` source = upbit(2017-10 起上币 / 下架 / 유의 종목)· `degen_fees_daily`(DeFiLlama:发射台 / Telegram 机器人 / meme 终端前 25 个协议的日手续费)← `_retail_flow_loop`(`market/korea_retail` + `market/degen_activity`,每小时;日线与公告分轮回填) | Railway `_social_ingest_loop` → `social_ingest.run_once`(6 小时一轮,同一 UTC 日不重复取;计划由 `social_ingest_plan()` 一次给出)| 🟡 10-20 起;判活 `select metric, max(d) from social_daily group by metric`(≈ 今天 − 31 天)、`select max(snap_d) from sharpe_mindshare_snap`(暂停中 = 2026-11-20;回执 `detail.sharpe.status = paused`)、`loop_attempt` 里 `_social_ingest_loop`;配额剩余在 detail.quota **读的入口(11-13,S-838):** lane 与外部读者经 `GET /lane/rest/v1/<对象>`(`routers/lane_read.py`;一人一把 token、名单 `lane_read_allowlist.json`、每次读记 `data_access_log`)—— 切换完成之前旧的匿名只读策略仍在 |
| 1c | 测量·行情快照(11-23,S-908) | `market_snapshot`(只追加;一个名字一行 + 全市场一行 `_GLOBAL`:价 / 市值 / 全交易所 24h 量 / 流通 / 总量 / 上限 / BTC 占比)← `_market_snapshot_loop`(`market/market_snapshot`:每 30 分钟 CMC `quotes/latest` 25 个名字一笔 + `global-metrics` 一笔;CMC 按代码查币会查错 ⇒ 名字 + 参考价核对身份,对不上的不落、在 `loop_attempt` 点名)· CoinGecko 恢复后盘中引擎每次取到 `/coins/markets` 顺手落一份(`source = coingecko_markets`,`persist_cg_markets`) | 宏观脉搏 / `/global` 的 CMC 兜底先读这张表(≤ 90 分钟,回包带 `data_as_of`),不新才活取 · 研究直接查表(`lane_read`) | 🟡 11-23 起;判活 `select source, max(ts), count(*) from market_snapshot where ts > now() - interval '2 hours' group by 1`;CoinGecko 那一半 12-01 订阅恢复后才有第一行;**收盘批次**(S-909):UTC 00:00 后第一轮取的那一批带 `close_of` = 前一天(窗 00:00–00:30,一天一批),正式 CIS 的第二层兜底读它(只补 HYPE / SKY;占比与上限量过不接) |
| 1d | 测量·权益研究宇宙(11-25,S-913 / T-434) | **龙头网格**(30 行业 × 10 地区,格内市值第一且 ≥ 100 亿美元,公开榜单编;`docs/research/t434_leaders_grid/grid_v2.json`)里不在 World50 候选池的名字 = `universe/leaders_grid.json`(114 个,带价格线层级 local / us_listed / us_otc)→ 与候选池同一个周度整段重取(`world50_data.run_week` 的 prices 段 → `tradfi_history.run_once`,`ohlcv_daily` source = eodhd);**SEC 原始财报事实** `sec_facts`(利润 / 经营现金流 / 资本开支 / 回购 / 分红 / 权益 / 封面股数,US-GAAP + IFRS,同一期取最早报送)= 同一循环的 facts 段,入口仍是 `get_sec_concept`;**按时点的美国龙头原料** `sec_public_float`(SEC frames 的公众流通市值,一年四页 = 当年所有 10-K 申报公司,含后来退市的)+ `sec_assets`(总资产,研究侧守卫)+ `sec_company`(各年前 400 的 SIC / 代码)= 同一循环的 float 段(`get_sec_frame` / `get_sec_submissions`)。**EODHD 对东京 / 印度 / 沙特 / 新加坡 / 米兰 404**(11-21 实测)⇒ 这些地区只有能确认的场外 ADR,印度本地与海湾本地没有免费价格线 | 研究(不进 World50 / CIS / 任何账) | 🟡 新上:第一轮在部署后那次醒来 |
| 2 | 测量·CIS | **正式** = `cis_official_daily`(统一标准日终,每天一批、只追加,`official.py`;T-080 / S-533)叠加到响应上;**CG 停供期间(11-20 → 12-01,外加 7 天回填)**库内兜底默认开(`cis/cg_less_fallback`,S-900:币安收盘 + 流通量 × 价 + 按币校准的成交量,只接 11-20 起的日子,来源与比值写进行的 `inputs`;总量从 `coin_supply_daily` 补;**第二层(S-909,11-23 收盘起)**:币安没有价的 HYPE / SKY 用 `market_snapshot` 的收盘批次补价与成交额、市值仍是流通量 × 价,先过一道门(同批的价对币安当天收盘),来源写进行;BTC 占比与供给上限量过不接,仍标缺);**盘中预览** = `cis_scores` ← Mac T1 → `cis_push` → Redis → `cis_provider`(响应里的 `intraday` 块;`official=false` 取原样) · **v2 影子**(S-668,`docs/CIS_V2_SPEC.md`):`cis_v2_daily` ← `_cis_v2_shadow_loop` → `cis/v2_shadow`(公式只在 `cis/v2.py`;v1 正式发布之后同一个 d,只追加;加密 25 + 个股 ≈125,宏观 ETF 不打分;**状态层** `cis/v2_state`(S-669:趋势 + 市场情绪标签,动量 / 资金费只给数值);加密带影子档位;对外读 `GET /api/v1/cis/v2`(`cis/v2_view`:公司只给状态与质量事实、不给档位);Jazz 10-22:加密影子满 20 天即切) | `/api/v1/cis/universe` · `/agent/cis` · MCP | 🟡 正式序列首日发布待验;v2 影子等 Railway 恢复部署后起跑,判活 `select max(d) from cis_v2_daily` = 昨天 |
| 3 | 几何·资产 | `asset_embeddings`(27 维,72 行) | `match_asset_embeddings()` | 🟢 |
| 3b | 几何·**按币资金面**(11-07,Asset 空间的「原因维」) | `asset_flow_daily`(物化视图,2022-06 起每个 (币, 日):资金费 / 新开杠杆 / 散户多空 / 大户 − 散户 / 主动买卖 / 相对动量 / 波动 / 成交暴增 / 离高点,截面百分位 → 11 维 `vec` + 到期的 x7 / x30 超额)← `_feature_matrix_loop`(`state/asset_flow.refresh`,上游 metrics 有新一天才刷)· `asset_flow_knn()`(只在结果已到期的行里找近邻) | `/internal/asset-flow`(`asset_flow.analogs`:最极端三维 + 近邻之后的超额分布,只描述)· S-774 / S-775 检验中 | 🟢 |
| 4 | 几何·市场态 | `market_state_vectors.vec_full`(24 维)← `_market_state_loop`(`vector/market_state_writer.recompute_all`,每天全量)· **v2(S-699 / T-094,10-30):按月时点面板**(上月末 30 日成交额前 25,≥ 240 根日线,无前视)+ **扩张窗口 z**(只用 ≤ d)+ 2019 起 + 资金费 / OI / CIS 改服务端聚合(`msv_funding_xs` / `msv_oi_xs` / `msv_cis_xs`)+ fng / oi_mcap / stable_supply_chg 接源;v1 = 定盘 103 个、全史一次 z、2022 起、实测 11 维 | `similar_market_states()` · interpret 层 5a | 🟡 v2 在 `PIT_V2` 开关后;判活 `select extract(year from d) y, count(*), avg(measured_dims) from market_state_vectors group by 1 order by 1` |
| 4b | 状态·L1(v0.2) | `state_daily`(T-048:17 个面板特征,长表;时点由 `features_at` 先截到 ≤ d 结构保证;稳定币一维 `stable_supply_30d` 读 `cg_coin_mcap_daily` 的 tether + usd-coin —— 该表 11-30 起由 `_coin_mcap_deepen_loop`(`market/coin_mcap_deepen`,同源同解析、只写现有第一天之前、接缝 ≤ 2% 才写)往前补到 CoinGecko 的第一天)| 评估层 rr_matrix(T-045)→ L3 按状态分格 | 🟡 新上 |
| 4c | 状态·相似态概率(12-03,S-962,整体交易升级第 2 步)| `state_prob_daily`(一天 × 标的 crypto_core / majors / alts / global_equities / gold 与名册 pod multiplier_c1 / tom_overlay_10 / cis_tilt × 20 / 60 天:近邻 150 个、只取结果已实现的、按独立段向无条件收缩的 P(> 0) / 均值 / 分位,pod 另报对 ① 超额)← `_decision_record_loop` 第一步(`state/state_prob.run_once`;向量 = `feature_matrix_daily` 融合键去掉 dist_200 / mom_200 / vratio_30_180,按时点标准化)| **校准没过(S-962:Brier 技能分全部 ≤ +0.004,大币 / 加密核心 20 天区间整段 < 0;T-471 复核同意)⇒ `calibration = failed`,只作描述,风险台不读**;lane 可读 | 🟡 12-03 起;判活 `select d, count(*) from state_prob_daily group by 1 order by 1 desc limit 3` |
| 4d | 状态·跳档(12-07,S-974;Jazz「回到高维,继续往前做」)| `state_shift_daily`(一天一行:融合场 53 键的 1 / 5 / 20 天速度与分位,全空间 / 因子维 29 / 反射维 24 分开;动得最多的 5 维;当天的换档与过线事件)← `_state_shift_loop`(`state/state_shift.run_once`,每小时看,融合表有新的一天才算,整条序列在线程里算;首轮整段 `basis = replay`,之后每天一行 `forward`、不回头改;最新一天键 < 90% 等到 d + 1 12:00 UTC) | ⓪ 案卷 `movement` 段(`layer0_case`)→ `/api/v1/layer0`、MCP `cometcloud_get_layer0`、决策记录、`/today` 的「场的移动」;`GET /api/v1/state/shifts` | 🟡 新上;地震仪不是预报 —— 不进规则、不动钱;判活 `select d, state, p5, pc5, pr5, basis from state_shift_daily order by d desc limit 3` |
| 5a | 检索·**宏观**相位 | `similar_market_states()`(第 4 段的 `vec`;v2 起是按时点的坐标) | `/api/v1/regime/similar` | 🟡 **S-362 已修 z 化与排邻并接线**;v2 切换后近邻会变(基线 `docs/research/s699_v1_neighbors.json`) |
| 5b | 检索·**微观**相位 | `regime_match`(CIS 支柱 11 维 + 78 天人工判读) | `/api/v1/regime/similar` | 🟢 **S-362 已接线**;底表每日更新 |
| 6 | 判断·ⓠ | `beta_core_q_overlay`(乘数语义)| 信号 `beta_core_nav_q.q_override`(日更;**S-378 起 matcher 在线**:`smoothed_phase_distance` → dwell filter → hook)→ **S-631 起在 ① 上单独记账**:`multiplier_daily` 的 `q_v2` / `q_slow`(同 ③ 的 `apply_multiplier`,0–1.3,10-20 收盘起前向;原表 nav 列抄的是底仓,不是 ⓠ 的 NAV) · **S-961(12-02 整体升级)**:名册里 ⓠ 的候选换成 `q_v2_c1`(同一个 q 封顶 1.0,12-02 收盘起前向,`multiplier.build_rows_q` 第三条臂);q_v2(0 – 1.3)与 q_slow(线上不许减)退为记录(`registry.Book.cycle`) | 🟡 **活的**;`regime_override_enforcer` 是**语义不同的旧实现**,见「已退役」;封顶 1.3x 与设计的 −0.5…3.3x 不符(归 Jazz) |
| 7 | 建仓·① | `core_cap_daily`(产品本体:24 名市值加权;**10-12 收盘起不设单币上限 = `cap_a1_u`**(S-556 / Jazz 10-12),此前单币 ≤ 40% 的 `cap_a1` 照旧记作对照);原 `beta_core_nav`(等权 + 波动率目标)改作 ② 候选,登记保留。**历史(10-02 前)= `core_variants_daily.cap_pit24`(Jazz 10-31 定为锚;此前是 `core_alpha_daily` 今天 24 名的回填 = 幸存者,多报 32%)**;S-700(10-30)按时点的臂 `cap_pit24` ← `_core_pit_loop`(`signals/core_pit`,库函数 `core_pit_members` / `core_pit_daily`:逐月前 24 大市值、含死币、排稳定币 / 包裹凭证 / 代币化债权、选成员那天 volume/mcap ≥ 1%,权重公式同 `core_alpha_daily`,2019 起);数据补齐 `asset_mcap_daily` 2018-12 起 + EOS / LUNA / BSV 等死币 ← `_mcap_deepen_loop`(`market/mcap_deepen`,一次性、核价后才写)。`registry.core_nav` 10-31 起历史段读它;`state_daily` 随之回填到 2019 | L3 `allocation_daily`(其余 book 的证据 = 相对 ① 的超额)· 成绩单 | 🟢;对照臂 🟡 10-30 起,判活 `select min(d), max(d) from core_variants_daily where arm = 'cap_pit24'` |
| 7a | 倾斜·②(CIS;资金费拥挤) | `cis_tilt_daily`(T-051 预注册 / T-052:① 权重 × exp(0.5·z_CIS),单币 ≤ 40%,起点 10-06)—— CIS 的本职第一次进账本;**同表 `fund_a1_u`(S-640:BTC / ETH 钉住,山寨按 −资金费 7 日均值 z 倾斜,起点 2026-10-26)与回放臂 `fund_a1_u_replay`** —— ② 族第一个过了预注册的候选(族内不显著,前向判) | 登记表 → L3(前向 ≥ 60 天 + 任意时刻下界)· 证据面 | 🟡 前向起步 |
| 7b | 组合·gross 预算 | **第一块(10-29,Jazz 拍板):T25 真钱目标表** `portfolio_targets_daily` ← `_portfolio_targets_loop`(`execution/portfolio_targets`:起始 600 USDC,权重 = `forward_books.FLEX_X1V_ARMS['T25']`,黄金 XAUT / 股票 SPYX / 现金 USDC+USDY,R-v2 名义 ≤ 净值 30%,21 交易日或偏离 > 5pp 再平衡;一天一份、写一次不改)。执行器读同一个函数:`/internal/executor/plan` 的 `portfolio`(X1V 记账净值 ≤ 加密腿额度)与 `tickets.gross_cap_frac`。**11-01(Jazz):资本 = 最近一次真钱快照(`plan_fields_live` / `resolve_capital`),带出入金的快照 ⇒ 当天再平衡;加密总敞口 X1V 现货 + R-v2 名义 ≤ 净值 × 0.9(`tickets.crypto_gross_cap_frac`,主机守);腿的偏离带再平衡只在工作日(`legs.leg_orders(today)`)。****黄金 / 股票腿**(Jazz 10-30,同一个 HL 账户)= `portfolio.t25` → 东京主机 `exec_host/legs` + runner(`EXECUTOR_T25_MODE`,默认 dry_run):HL 现货 XAUT0/USDC(@182)、SPYX/USDC(@703),建仓 / 再平衡日回目标 / 其余日子只纠偏离 > 5% × 资本的腿,IOC;**11-23 → 12-31(S-905,Jazz「这个 rule 不可以太死」):这两条腿暂停机械再平衡 —— 计划里不下发腿目标(`portfolio_targets.PASSIVE_HOLD`,主机 0 笔腿订单),到期回到原规则;`T25_PASSIVE_LEGS_REBALANCE=on` 立刻恢复;11-13 的清仓开关与带编号的偏离照旧生效;**sleeve `t25_legs_host_dry` / `t25_legs_live`(回报 `book = t25`)。**第 5 步(12-07 Jazz 签「清单当默认」⇒ 开;`REAL_FOLLOWS_DESK=off` 退回 X1V)**:`execution/desk_follow` —— 发给主机的计划里加密腿目标 = 风险台 ① 敞口(allocation_nav_daily core_weight × exposure,今天的 ⓪ flat / short ⇒ 0、没有生效判断且清单防守 ⇒ 0,截在 [0, 1])× BTC / ETH 市值份额,X1V 的目标留作记录、止损线不变;读不到 ⇒ 不出计划;关着时 X1V 照旧(`host_plan.build_host_plan`)。**系统子账(12-04,Jazz:主账户里他在主动交易,「留在主账户,系统按固定额度下单」)** `system_account_daily` ← 同一轮 `_live_account_loop`(`accounting/system_account`:12-01 分账,系统 = 11-30 的 USDC + 系统袖子的成交 + 系统的现货代币 + 永续盯市,手动 = 账户 − 系统);**12-04 起 `resolve_capital` 与 R-v2 计划(`ticket_plan.scale_to_system`:每票风险 / 名义上限 / 加密总敞口上限 × 系统资本 ÷ 主机净值)都按它,不按账户总额**;决策记录的真钱层 12-01 起读它。**12-05:系统业绩只有一个读法 `system_account.system_rows` / `system_nav_rows`(11-30 及之前 = 账户快照,12-01 起 = 系统子账)**—— 证据面 `t25_live`(一度 +123%)、周信、决策记录、投机仓对照都读它;日报的「开账以来」读系统子账。**同日 Jazz 开了子账户(to-infininity)、实盘搬过去**:主机设 `HL_SUBACCOUNT_ADDRESS`(`scripts/host_set_subaccount.command`)后心跳 `subaccount = true`;`live_account_daily` 记执行账户、换账户那天从 1 起算(`account_fp` 只存地址指纹);`system_account_daily` 从那天起 = 整个子账户(转入算系统搬家,之后子账户的出入金 = 系统资本变化,`flows_usd` / `source`)。**真钱快照** `live_account_daily` ← `_live_account_loop`(`accounting/live_account`:主机心跳 → 当天最后一次、扣外部出入金;进 `forward_anchor_daily`;**11-01 独立核对**:写最近一天前 Railway 自己读 HL 公开 `spotClearinghouseState` 与心跳余额逐币对照,心跳后无单而对不上 ⇒ note + Telegram,快照仍按心跳口径)。**一键停**:`POST /internal/executor/halt`,正常 token 停 / 解,`INTERNAL_TOKEN_HALT` 只能停(`scripts/seth_halt.sh`,值走 `.seth_bot/halt_token`,不经聊天)。**偏离(11-02,Jazz「规则是零假设,打破是实验」)** `overlays` / `overlay_events`(只追加,库定时间,起始日不早于写下那天)← `POST /internal/overlays`(只有主 token)→ `plan_fields_live` 在预算内改额度(X1V × crypto_mult,≤ 净值 × 0.9;金 / 股腿 ±10pp),开始与到期当天 `t25.event` 当再平衡事件 → 主机照常执行;`overlay_daily` 每天记基线 vs 偏离后;读不到偏离 ⇒ 按基线、写明。**仍缺**:相关性状态 → gross(§5 第 7 条) 。**第二块(11-10,S-797,Jazz「没通就打通」):天气 → 策略风格矢量 → 权重** —— 核 `universe/flex_alloc`(`rb_weights` 风险预算 / `style_weights` 风格表 ±10pp / `dynamic_mix_nav` 回放与前向同一个核),灵活组合三条影子臂 `flex_x1v:T25_K` / `RB_T25` / `STYLE_T25`(不动钱;风格表 `forward_books.STYLE_TABLE_FROZEN` 由 T-318 回放冻结)。**第三块(11-10,Jazz「30/30/20 是推荐比例,像保险组合一样在带内灵活」+ S-801 ✅):真钱 T25 每个再平衡日由 RBv2 定权重**(`portfolio_targets.flex_weights`:当天表 → 再平衡日 `forward_books.rb_leg_returns` + `flex_alloc.rb_weights` → 其余日子沿用;加密、股 20–40%,金 10–30%;算不出沿用上一次)。**第四块(11-11,S-815 整合账本):** 内核带现金计息与叠加层(`cash_ret` / `overlay_ret`),前向整合臂 `flex_x1v:RB_T25_Y`(RBv2 + 闲置现金按 `carry_hl_daily` 的 stable_lend 计息);梯子回放 T-342 / T-343 决定现金收益腿与每票风险两个真钱开关 | 证据面 `other_lines` 的 `t25_live`(对纸面 `flex_x1v:T25`,只出收益)| 🟡 10-30 起;判活 `select d, sleeve, target_usd from portfolio_targets_daily order by d desc limit 5`、`select sleeve, symbol, side, target_notional_usd from execution_intents where sleeve like 't25_legs%' order by ts_decision desc limit 4`、`select d, nav, note from live_account_daily order by d desc limit 2` **投机仓(11-12):** 手动交易的 HL 子账户只读记分 —— `accounting/spec_account.run_once`(同一轮 `_live_account_loop`,HL 公开 `portfolio`,只要 `HL_SPEC_ADDRESS`)→ `spec_account_daily`;`GET /internal/spec-account` 给它对核心账户的超额与离高点天数。系统不替它下单 **11-12(S-831):** R-v2 的三个参数改为 名额 10 / 名义 ≤ 净值 80% / 每票风险 0.75%(`ticket_plan.DEFAULT_CAP`、`DEFAULT_RISK_FRAC`、`portfolio_targets.RV2_GROSS_CAP_*`;11-13 起进场的票生效;加密总敞口上限 0.9 不动);本行上文里的 40% / 0.5% 是 11-12 之前的口径 |
| 7c | 前向账本·World50 | `world50_book_holdings` / `world50_book_nav`(`world50_book.run_book`,周更循环的 book 段;调仓只走 `world50.rebalance`,与 S-581 回放共用一个核,测试逐个权重比对)—— 公司 + 黄金 + 加密的另一条产品线,与 ① 分开记 | 证据面 `other_lines`(T-112:各自基准,不进配置层)| 🟡 2026-**10-28 收盘开账**(Jazz 10-29,不等 12-31;09-30 季末权重漂移到开账日,之前一行不写) |
| 7d | 前向账本·山寨龙头腿 / 灵活组合 | `forward_book_holdings` / `forward_book_nav`(`forward_books.run_forward_books`,周更循环 fwd_books 段)—— 龙头腿 = S-589 规则(前 15、稳、不稀释,秩 F + O + 市值 − 波动,前 6 等权)+ S-591 的 FO6 臂(同门只按 F + O);灵活组合 = ① cap_a1_u 35% + World50 EW×Mom 50% + 现金 15% | 证据面 `other_lines`(T-112:各自基准,不进配置层)| 🟡 2026-12-31 起前向;此前只预演 |
| 7e | 敞口·③ Tom 仓位管理 | `multiplier_daily` 的 `tom_pd13_replay` / `tom_pd13`(`multiplier.build_rows_tom`,核 = `signals/tom.tom_gross`,与 S-596 研究脚本逐日一致)—— 只看 ① 自己的 NAV:盈利上才加 0.1(55 日新高、每 +10%)、破 20 日低撤加仓、跌破 200 日线且破 20 日低底仓 0.7;0.7–1.3;**交易层**(S-600,Jazz「跌破就空仓 / 熊市赚了就跑 / 开空」)= `forward_book_nav` book `tom_trader`(`forward_books.run_tom_trader`,核 `tom.trade_path`):BTC / ETH / ① 各记持有、F 空仓、FB 反弹止盈、S50 开空、**X1V**(S-601:破 20 日低即平 + 波动率缩放,回撤在没看过的 12 个币上全部变浅),−0.5 … 1.3 | 登记表 `tom_overlay`(③,paper)→ L3 · 证据面(含 other_lines 的 tom_trader 三行) · **S-961(12-02 整体升级)**:名册里 ③ 的候选换成封顶 1.0 的 `tom_pd10` 与 `mult_v2_c1`(10-24 起前向);tom_pd13 / mult_v2 / mult_v1(1.3 = 门控加杠杆、200 日线上加)退为记录,前向照记 | 🟡 10-16 起前向 |
| 7x | Project X(放开波动,并行前向账)| `forward_book_nav` book = `project_x` ← `forward_books.run_project_x`(与 tom_trader 同一个写法 `_trend_book`,由 ③ 的每小时循环 `multiplier.run_once` 顺带调用);臂 = `PX_ARMS`(PX_CORE_X1 = CORE_X1V 去掉波动率缩放)+ `project_x.run_extra`(PX_T25_X1 = 固定 T25、加密腿 PX_CORE_X1;PX_Z0 = Jazz 的 ⓪ 票按认错线定名义,票写死在 `Z0_TICKETS`),2026-11-30 起;**生产规则不变**(Jazz 11-30)| 对照 tom_trader 的 CORE_X1V、flex_x1v 的 RB_T25;不动钱 | 🟡 新上,判活 `select arm, min(d), max(d) from forward_book_nav where book = 'project_x' group by 1` |
| 7y | ③ 默认(纸面,Jazz 11-30;配比 12-01 改为 RBv2)| `forward_book_nav` / `forward_book_holdings` book = `cis_default` ← `cis_default.run_cis_default`(③ 每小时循环 `multiplier.run_once`,单独 try);**配比 = 生产 RB_T25 的 RBv2**(`rb_nav`);臂:RB_CORE(持有 ①,基准)· RB_CORE_CHK(① + D1 清单,简报的盯盘清单读它)· RB_CIS(CIS select)· RB_CIS_CHK · RB_CIS_Z0(Jazz 的 ⓪,`regime_calls` off / flat ⇒ 现金);每个周日一行清单状态(key = crypto_leg);**12-06 第 5 步纸面孪生 `RB_DESK`**:同一个 RB 账户、加密腿 = 中心风险台纸面 NAV(只用已冻结的行),决策记录每天一行与 RB_CORE / RB_CORE_CHK / 真钱系统并排(`decision_record.step5_twin`) | 与 Jazz 的 ⓪ 判断并排记分;X1V 退为纸面对照;不动钱 | 🟡 新上,判活 `select arm, max(d) from forward_book_nav where book = 'cis_default' group by 1` |
| 7v | 组合·对外基准与归因链(12-04,S-967)| `core_variants_daily` 臂 `ew_pit24`(**对外基准**:按时点前 24、月初等权、月内漂移、不扣成本,库函数 `core_pit_ew_daily`,2019 起,前向自 12-04)与 `cap_btceth`(**可执行核心**:执行器今天只在 HL 现货交易 BTC / ETH ⇒ 两者按前一日市值加权)← `_core_pit_loop`(`signals/core_pit.run_once`,与 `cap_pit24` 同一轮、各自 try)。读法只有 `registry.benchmark_nav` / `exec_core_nav`。决策记录每天写 `decision_day.real_money.benchmark`:基准 → ① → 风险台 → 可执行核心 → 真钱,三个窗口(真钱开账以来 / 30 天 / 1 天)的总收益与逐层的差;真钱窗口里有一天 |日收益| > 50% ⇒ 不比、写明 | 对外的尺,不是配置的来源(风险台证据仍对 ①)| 🟡 12-04 起;判活 `select arm, min(d), max(d) from core_variants_daily where arm in ('ew_pit24','cap_btceth') group by 1` |
| 7w | 组合·中心风险台(L3,l3-v4 自 12-03,S-964)| `allocation_daily` / `allocation_nav_daily` ← `_allocation_loop`(`allocation/allocator.run_once`:INCEPTION 起逐日整条重算、d ≤ 今天 − 2 冻结)。① 默认 100%,其余书按前向超额的任意时刻下界 > 0 与收缩后 ¼ Kelly 拨出、单本 ≤ 40%;**l3-v5(12-07)**:没有生效的 Jazz ⓪ 时清单(D1)当默认,防守 ⇒ 当天 flat(12-08 起,`allocator.zero_default`);**l3-v4**:谁能从 ① 拿钱由 pod 规格定(对照与自身尺的书不拿;`accounting/pods`)、pod `stopped` ⇒ 0 回收资本、`review` ⇒ 减半;生效的 ⓪ `flat` ⇒ 敞口 0,`off` 或大盘红旗(state_daily 面板 dist_200 < 0)⇒ 敞口封顶 1.0、不减仓;**现金袖**:1 − 敞口 那一份放资金费套息(没止损、对借贷前向上界不 < 0;Jazz 12-03「bear market 可以」)否则稳定币借贷(`cash_sleeve` 列);**⓪ 进名册(12-04,S-968)**:`zero_chk`(系统 D1 清单)/ `zero_jazz`(Jazz 的判断)= ① × 在场 / 现金(`cis_default` 同一轮写 book `zero` 的 ZERO_CHK / ZERO_JAZZ,11-30 = 1),pod 角色 zero 永不从 ① 拨钱(动手是 Jazz 的签),尺 = `pods.zero_view`(削掉的回撤、水下天数,对 ①;证据面 `zero_ruler`)| 纸面;真钱不跟(第 5 步 Jazz 签);证据面 `cometcloud_get_proof` 同口径 | 🟡 l3-v4 12-03 起;判活 `select d, exposure, cash_sleeve, core_weight from allocation_nav_daily order by d desc limit 3` + `loop_attempt` 里 `_allocation_loop` |
| 7z | 组合·交易决策记录(12-03,整体交易升级第 1 步)| `decision_day`(一天一行:⓪ 案卷 `layer0_case`(**12-06 加叙事维**:`state/narrative_surge` → `narrative_surge_daily`,同一个 `_decision_record_loop` 先写;风险主题的标题按日计数、份额对此前 21 天的 z,暴增 = z ≥ 3 且 ≥ 5 条,标因 / 反射;只描述,领先性另检 S-970) + Jazz 生效的 ⓪ 判断 + 状态概率 + 真钱目标 + R-v2 / v4 纸面在持票数 + 读不到的项)· `decision_pods_daily`(名册里每本 paper 书 / 每条真钱腿一行:层、周期口径、L3 风险台权重与理由、状态概率、真钱权重与「谁定的」、一句人话;**12-03 第 3 步起**每本书带 pod 规格(`accounting/pods.PODS`:角色 来源 / 执行细节 / 对照、读因还是反射、假设、尺 excess / own、止损与复查线及依据)与当天检查(`role` / `ruler` / `stop_state` / `pod_dd` / `pod_uw_days` / `budget` / `max_dd_stop` / `pod_spec`),S-963)← `_decision_record_loop`(`execution/decision_record.run_once`,每小时看,一天写一份不改;状态概率没到就等到 d + 1 12:00 UTC)→ `GET /internal/decision/today` | 只记录,不下单、不改规则;**真钱腿逐行写明今天仍由规则定(X1V / RBv2 / R-v2),不是风险台** —— 第 5 步切换要 Jazz 签;两张表只给服务端(含 ⓪ 判断);**对外只有 `GET /api/v1/today` 的脱敏视图**(`execution/today_view`,12-07:按状态码拼句、无人名、无金额,页面 `/today`) | 🟡 12-03 起;判活 `select d, computed_at, notes from decision_day order by d desc limit 3` + `loop_attempt` 里 `_decision_record_loop` |
| 7f | 执行·X1V 现货 | Railway 纸面空跑 `_executor_dry_run_loop` → `execution/dry_run.run_dry_cycle`(纸面 3,000 USDC,sleeve `x1v_spot_dry`)· **东京主机执行器** `src/exec_host/runner`(systemd `cometcloud-executor`)← `GET /internal/executor/plan`(`execution/host_plan`:目标 + 止损线 + 一键停,同一个核)→ 主账户真实余额 + HL 现货盘口 → IOC 限价 → `POST /internal/executor/report` → `execution_intents` / `execution_outcomes`(sleeve `x1v_spot_host_dry` / `x1v_spot`) | **每日简报** `_daily_digest_loop`(`ops/daily_digest`,11-01:UTC 01:00 后一条 Telegram(11-02 从 00:30 挪过来:R-v2 那一轮在 00:45) —— 真钱净值 / 当日、三本执行账昨夜轮次、执行质量累计、不 ok 的循环、OPEN RISKS 条数;只读装置已记的表)· **执行质量** `execution_quality_daily` ← `_exec_quality_loop`(`execution/exec_quality`,10-30:每本执行账每天一行 + 累计,滑点对决策时中间价 / 费 / 机会成本 / 实施差额;11-02 加三段延迟中位数:收盘 → 决策、决策 → 回报、交易所往返,诊断列不进锚;空跑账只记意图;进锚;证据面 `execution` 段对外)—— `fill_log.execution_quality` / `reconcile`(T-124)此前没有调用点 · **场所深度**(T-082 B,11-02)`venue_depth_snapshots` ← `_venue_depth_loop`(`market/venue_depth`:UTC 00 / 08 / 16 一批 HL 现货 UBTC / UETH / XAUT0 / SPYX + 永续(CIS 加密 ∩ HL 上市)±1% / ±2% 深度;原始 20 档不够用 nSigFigs=3 聚合档,覆盖不到写下限)→ `/api/v1/fund/capacity` 每个名字 / 每本账的 `venue` 口径(7 天中位 min 边 ÷ 权重,下限),与全市场成交额口径并排 · **强平地图**(T-221,11-02)东京主机 `exec_host/liqmap`:whales(T-130)最近一轮头部账户持仓按强平价离现价的距离分档(不含地址)→ 每小时 `kind = liqmap` 回报 → `hl_liq_map_hourly`;`GET /internal/liq-map` 配永续 ±2% 深度算跌 / 涨 5 / 10 / 15% 时被迫成交是深度的几倍 · **情景台账**(11-02)`scenario_ledger`(只追加:写入时间与 `d` 由库的触发器写、结算日必须晚于写下那天、UPDATE / DELETE 拒绝;进锚)← `POST /internal/scenarios`(作者 = token 的 lane)→ `_scenario_ledger_loop` 每小时结算 `close:` / `state:` / `macro:` 命题进 `scenario_scores`(Brier;读不到不当成假)· `GET /internal/scenarios` 按作者校准 · **主机死了的那一段** `_dead_host_guard_loop`(`execution/dead_host_guard`,11-02):每 10 分钟 Railway 用 HL 公开接口独立看真钱账户 —— 主机沉默 > 2h 且现货穿灾难止损线 ⇒ Telegram;永续仓位没有减仓触发单(主机沉默,或连续两轮)⇒ Telegram;不下单(11-02 探针 `exec_host/probe_spot_trigger` 在真钱账户上验证:**HL 不收现货触发单**,两种都拒;对冲空单 10-21 已排除 ⇒ 只报警,DECISIONS 11-02 定了到 $5 万 / 第一笔外部钱时上第二台主机 + 独立账户 / key;简报每月 1 号提醒重跑探针,并每天看净值 $5 万与股票 / 黄金腿目标对 HL ±2% 深度两条触发线)· **新闻流**(11-02,Jazz「先做成 All Things AI 那样的 feed」)`_news_feed_loop`(`ops/news_feed`):每 20 分钟取 RSS(`backend/macro_events_scraper._RSS_FEEDS` + CoinDesk / Decrypt / 美联储 / SEC)→ `feed_items`(链接 sha1 主键;同一故事多家报标 `dup_of`)→ 点到 CIS 名字 / 轨道公司 / 宏观词的打分 ≥ 3 ⇒ 模型写两三句(`llm_narrator._chat`,买卖词整条丢;没模型用模板)+「CometCloud 视角」(当天 CIS 档位 / 信号)+ 原文链接 → Telegram(chat 按群名自动找;找不到 = 干跑,只入表)· **事件库**(11-02)`events` ← `_events_loop` 每小时:feed_items 点到名字的新闻 + Binance CMS 上 / 下币公告(标题解析代币、Alpha / Margin / Futures 分 scope)+ HL 现货新代币(第一轮只登记)→ `GET /internal/events?symbol=&kind=&days=`;lane 可读 · **轨道公司季度基本面**(11-02)`issuer_fundamentals_quarterly` ← `_issuer_fundamentals_loop`(`market/issuer_fundamentals`:SEC EDGAR companyfacts,收入 / 净利 / 回购 / 分红 / 摊薄股数按 frame 季度 + 披露日,Q4 由年度减三季;每天看、7 天内不重跑;BLSH / FIGR / GEMI 没有 CIK 记「读不到」)· **③ 每日决定**(11-03,S-709)`exposure_decision_daily` ← `_exposure_decision_loop`(`execution/exposure_decision`:X1V 规则的敞口 + 输入(趋势 / 宏观状态 / 资金费 / OI / 广度 / 强平冲击 / 近 7 天事件)+ 基率情景概率(趋势符号 × 主导宏观状态的同桶 30 日 BTC 三档频率,按 n/30 有效样本向无条件收缩)→ 三条命题写 `scenario_ledger`(作者 seth:exposure,d+30 结算)→ 发 feed 群 → 简报首行;规则不改,分歧只标记) · **周信**(11-03)`weekly_letters` ← `POST /internal/weekly-letter {week_end, graveyard, note}`(`ops/weekly_letter`:真钱周收益 vs cap_pit24 · ③ 每日决定一周表 · 记分表按作者(本周结算的命题、命中率、Brier)· 事件计数 · 坟场 · 合规尾注;只产 markdown,发是 Jazz 的手) · **DVOL**(11-03)`deriv_vol_daily` ← `_deribit_vol_loop`(`market/deribit_vol`:Deribit 30 日隐含波动率指数 BTC / ETH 日线,2021-03 起回填、之后每 6 小时补 10 天)→ ③ 每日决定的输入(水平 + 一年分位)· S-710 / T-229 回放它当减仓规则 · **小股东待遇日表**(11-03,Jazz 的 CIS 核心维度)`treatment_daily` ← `_treatment_loop`(`entity/treatment`:CIS 25 名每天的协议收入 / 分给持有人 / 分配率(DeFiLlama 快照按 coingecko id 合并各 slug)、市值 / 供给 / 30 日稀释、年化收入率 / 持有人收益率、当天排名;没有协议收入 = NULL 不是 0;只记账不判)· **② 小股东待遇倾斜前向账**(11-04,S-711)`treatment_tilt_daily` ← `_treatment_tilt_loop`(`signals/treatment_tilt`:面板等权 × 乘数(分利 ≥ 0.5 → 1.5 / 有收入不分 → 0.5 / 无协议收入 → 1.0),乘数取再平衡日前一天的 `treatment_daily`,周一再平衡,10bp,公用内核;基准臂 panel_hold;起点 11-04;90 天后按随机乘数对照判)· **发行方 / 决策层**(11-04,HIGH_DIM_ONTOLOGY §5 的 Entity / Decision)`issuer_entities`(登记表,代码 `entity/issuers.ENTITIES` 是真源,37 家:CIS 25 + 轨道 10 + 稳定币发行方;confidence assumed 待 T-230 核验)+ `issuer_decisions`(只追加:回购 / 分红 / 摊薄稀释 ← 基本面按披露日;上下币 ← events;每周一 payout_class / token_dilution ← treatment_daily)← `_issuer_decisions_loop` 每 6 小时 → `GET /internal/entities?entity=` · **Entity 向量**(11-05)`entity_vectors` ← `_entity_vectors_loop`(`entity/entity_vectors`:每个发行方每季一行 —— treatment_daily 季均值 / issuer_decisions 计数与金额 / decision_outcomes 30 天超额均值;没测到的维不写)→ `GET /internal/entity-vectors?entity=&quarter=` · **决策 → 结果**(11-04)`decision_outcomes` ← `_decision_outcomes_loop`(`entity/decision_outcomes`:每条决策的 7 / 30 / 90 天前向收益减基准(代币 BTC @coingecko_pro_ohlc / 股票 SPY @eodhd),入场 = 决策日后第一根收盘,到期才结、只追加)→ `GET /internal/decision-outcomes?kind=`(每类决策每期限的超额分布,n < 5 标 thin)· **Strategy 空间向量**(11-04)`book_vectors` ← `_book_vectors_loop`(`strategy/book_vectors`:登记表每本前向账本的超额日收益 → 稀疏向量:超额年化 / 波动 / 回撤 / 对 ① 的 β 与相关 / 命中 / 偏度 / 尾比 / 自相关 + 按天气桶(面板 200 日线上下 × vol 比 × ⓪ 相位)的超额;没测到的维不写;≥ 60 天才算)→ `GET /internal/book-vectors?book=`(共享维余弦最近三本 + 没有一本账挣钱的桶)· **时序窗口向量**(11-05)`window_vectors` ← `_window_vectors_loop`(`state/window_vectors`:BTC 最近 60 天路径的 17 维尺度无关形状 —— 12 个五日收益按窗口波动归一 + 回撤深度 / 区间位置 / 60 日收益 / 20·60 波动比 / 自相关;每天整条重算)→ ③ 每日决定第三条描述臂 `probs_window`(近邻 50、排除最近 31 天、按独立段收缩,只报不动钱)· `GET /internal/window-knn?d=`(像历史哪段 + 它们之后 30 天)· **agent 判断臂**(11-05,S-725)`agent_judgment_daily` ← `_agent_judgment_loop`(`execution/agent_judgment`:③ 决定落表后,`LLM_*` 模型读同一份时点档案写 BTC 30 天三档概率,作者 `ai:<模型>`、id 前缀 `A-`,与基率臂 / 近邻臂同台按 Brier 结算;模型不通当天空着不补;不发群、不动钱)→ `GET /internal/agent-judgment` · **⓪ 周期向量**(11-04,S-713)`cycle_vector_daily` ← `_cycle_vector_loop`(`state/cycle_vector`:九个时点分量(稳定币供给 / Fed 净流动性 60 日 / 广度 / 主动买盘 / 60 日动量 + 资金费 / OI / 借贷利率 / vol 比)扩张 z → 带符号恶化分 + 与 90→30 日质心的搬家距离 → turning / normal(≤ −0.5 且搬家 ≥ 75 分位连续 3 天进,> 0 出);每天整条重算;只记不动钱,进 ③ 每日决定文案;T-234 回放)· 改 `EXECUTOR_MODE=live` 是 Jazz 的动作 | 🟡 10-19 主机空跑起;判活 `loop_attempt` 里 `executor_host`(每小时心跳 + 每天一轮)与 `_executor_dry_run_loop` |
| 7g | 交易层 v2·凸性单票(纸面)| `r_tickets_paper` / `r_tickets_state` ← Postgres 函数 `r_tickets_scan`(**一个内核**:回放 = 在回滚事务里从 2020 走一遍,前向 = Railway `_r_tickets_paper_loop` 每小时推进到最后一个已收盘 UTC 日;2024 年与研究 SQL 逐笔一致 266 张 / 267.68R)。规则见 docs/TRADING_LAYER_V2.md:S-610 进场 · majors 200 日线闸门 · 2.5×ATR 止损 · SMA20 / 120 根出场;**价格 / 成交量序列 = `perp_bv_daily`(全部 Binance U 本位永续、从上市起、含死币,data.binance.vision um 档;11-05 起,S-718 / S-719;宇宙 = R-v2 验证过的那批名字(`binance_hist` 面板符号 ∩ coin 永续,257 个 + 1000PEPE;S-730 —— 扩宇宙另立预注册);采集器另补 tbqv 缺口(`perp_bv_tbqv_gaps`)与中间的整天洞(`perp_bv_day_counts`,扫描遇洞会停);回补 BACKFILL_FROM 2019-09-01 由 `_binance_vision_loop` 分轮做,`tbqv` 主动买入额一起存;10-19 → 11-03 那段前向是在 binance_hist 现货量上扫的,0 票;`binance_um_hist` 只是 S-698 的存档,不是序列)** | 票只记 R;**钱曲线 = 只读函数 `r_tickets_nav_paper(0.01, 10)`**(`r_tickets_nav`,与回放同一个函数;f = 1%、最多 10 张,S-638),同一循环每轮经前向锁写进 `r_money_daily`(前天及更早不再改)。资金费未扣(估 0.08–0.15R / 票) · **每张票的稀释标签** `r_ticket_tags`(S-665:90 日流通量增长,开票当时;同一循环在扫描后打,前向对比,不进执行) · **S-690 进场过滤(Jazz 10-27 真钱)**:开票日 d 收盘的规模中性 OI/市值分位 ≥ 2/3 的票计划里不进、不腾位置;截面 = `oi_lev_snapshot_daily` ← `_oi_snapshot_loop`(`signals/oi_leverage.snapshot_once`,d+1 00:05 UTC CoinGecko Pro 一次快照,不碰 Binance API;滞后一天的归档版检验不过);每小时把已落库的归档版逐名核(`p_archive`),对不上自动停用;票级前向 `r_ticket_oi_tags`(p 归档 / p_live 快照) · **执行(Jazz 10-21:HL 永续、真钱、先空跑)**:`/internal/executor/plan` 的 `tickets` 段(`execution/ticket_plan`:账本 → 进 / 持 / 出,同时最多 10 张按纸面先到先得,止损按比例 2.5×ATR14 / close)→ 东京主机 `exec_host/tickets` + runner(`EXECUTOR_TICKETS_MODE`,默认 dry_run):IOC 进场 → 按成交价挂减仓止损触发单 → 不在持有单里的票减仓出场;sleeve `r_v2_host_dry` / `r_v2_live` · **主机复核**(S-666 / S-667,`exec_host/verify`:主机不信上游)进场票在主机上用 HL 公开日线重算(规则 V′,`EXECUTOR_VERIFY` 默认 report,S-667 过了才 enforce),J 票与信心倍数要 Jazz 在 Mac 上的签名(`regime_calls.signed / sig`,密钥只在 Mac 与主机,始终强制),每票风险主机再守 2% · **真相之书**(Trader Tom,doctrine §11)`execution/book_of_truth` ← `GET /internal/executor/book-of-truth`:纸面票 vs 交易所逐票对账、违规、挣来的杠杆上限(建议,不生效);止损触发单有自己的意图,交易所上的平仓按真实成交记 · **Jazz ⓪ 开关**(TRADE_PATH §3e)`execution/regime_call`:`regime_calls` → 计划叠加(off / flat 挡新票、flat 全平、信心 × 风险)+ J 票(`j_tickets`,HL 日线,`run_j_scan` 在 R-v2 扫描之前);**⓪ 提醒(12-07,S-971)**:`execution/zero_prompt`(同一个 `_decision_record_loop`,在决策记录之前)—— D1 清单与生效的 ⓪ 对不上(每周一次)、T-370 触发而 ⓪ 不是 short、读因的叙事暴增、判断 48 小时内到期 ⇒ Telegram 一条带 `scripts/regime_call.py` 命令的提醒,`zero_prompts` 去重留痕,不动钱;**做空通道(12-05,T-370 v1)**:⓪ `short`(Jazz 签名,v1 只收 BTC / ETH,档位 10 / 20 / 30%)⇒ 多头票全平,空票 `JS:`(`j_tickets.side = short`,`regime_call.s_day`,触发 = `house_rules.t370_trigger`)进计划的 `tickets.short` 段 → 主机 `run_short_cycle`(卖出开空、买入减仓止损触发单,`EXECUTOR_SHORT_MODE` 默认空跑,sleeve `jazz_short_host_dry` / `jazz_short_live`)← `POST/GET /internal/regime-call`、`scripts/regime_call.py`;判断的输入 = `execution/battlefield_brief`(`GET /internal/regime-call/brief`,HL 前 N 永续的趋势 / 第二段形态 / 资金费 / **价值捕获比**,只读,筛子不是信号);价值捕获比 ← `protocol_revenue_daily` ← `_protocol_revenue_loop`(`market/protocol_revenue`,DeFiLlama 概览两次请求,每天 01:20 UTC;S-661)  · **S-960 v4 纸面前向**(Jazz 12-01):`r_tickets_scan_v4` → `r_tickets_paper_v4` / `r_tickets_state_v4`,钱曲线 `r_tickets_nav_paper_v4` → `r_money_daily_v4`(`migrations/2026-12-01_r_tickets_v4_paper.sql`:与生产内核只差一处 —— 去掉单币 `c > sma200`,大币 200 日线红旗原样);同一循环在生产那一轮之后、自己的 try(`signals/r_tickets_paper.run_once_v4`,loop_attempt `_r_tickets_v4_scan`);名册 `r_v2` / `r_v4`(`registry.BOOKS`,shape `dnav`)。**不进执行器、不动真钱** | 🟡 10-20 起前向;判活 `select last_d from r_tickets_state` ≥ 前天,`select max(d) from r_money_daily` = last_d,`loop_attempt` 里 `_r_tickets_paper_loop`;执行 `loop_attempt` 里 `executor_host` 且 `detail->>'book' = 'r_v2'`;主机沉默的看门 = `loop_beat` 里 `_executor_host_watch_loop`(2 小时没回报不 ok、3 小时 critical,翻转发 Telegram) |
| 7h | 交易层·做空纸面臂(S-683,Jazz 10-25「开」)| `short_paper_tickets` / `short_paper_state` / `short_paper_money` ← `signals/short_paper.run_once`(**一个内核**:单票语义与研究 `short_lab_common.short_ticket` 逐行相同,`docs/research/s683_kernel_parity.py` 在 2024-01 → 2026-09 上 H 3,751 / L 620 张逐张一致);臂 L 空新币 + 等名义多 BTC,臂 H = S-681 H4 × majors 闸门关(同 `r_tickets_scan` 的闸门);inception 信号日 2026-10-26;**只做加密合约**(`perp_bv_pairs.kind` = 'coin':fapi exchangeInfo 快照种子 + 新合约由 CoinGecko Pro binance_futures 行情的 coin_id 判,没分类的不进;S-683 修订)。输入 = `perp_bv_daily` / `perp_bv_pairs` ← `market/perp_bv_daily.run_once`(Binance Vision U 本位**全部** USDT 永续 1d,含之后下架的,经 `data_layer.get_binance_vision_um_daily` 的 klines / index 参数),两步都在 `_binance_vision_loop` 里(loop_attempt `_perp_bv_daily` / `_short_paper`);资金费 = `funding_history` binance_perp,视图 `funding_vision_plan` 已并入票的合约 | 纸面,只报;不进执行、不进前端 | 🟡 10-26 起前向;判活 `select arm, last_d from short_paper_state` ≥ 前天,`select max(d) from perp_bv_daily` ≥ 前天 |
| 7i | ④ 套息·HL 资金费纸面账(S-733 ✅ ⇒ 开前向臂)| `hl_funding_hourly`(HL `fundingHistory` 已实现小时费率,① 24 名,回填 2023-05 起;**不是** `funding_history` 里 venue = hyperliquid 的不定时快照)← `_hl_funding_hourly_loop` → `market/hl_funding_hourly.run_once` · `carry_hl_daily`(臂 carry_a 常开 / carry_b 7 日费率为正才开、周一换)← `_carry_hl_loop` → `signals/carry_hl.run_once`,读视图 `hl_funding_daily` | 纸面,按名义本金;不进执行 | 🟡 11-05 起;判活 `select coin, last_t from hl_funding_hourly_last order by last_t limit 3`(≤ 2 小时前)· `select arm, max(d) from carry_hl_daily group by 1` = 昨天 |
| 7j | 组合·状态取长处(纸面,S-890 / T-395) | `forward_book_nav` / `forward_book_holdings` book `state_strength_v2` ← ③ 每小时循环里紧跟 `run_flex_x1v` 的 `run_state_book`(`universe/state_book`:名单冻结 2026-11-01 一份、d − 1 收盘的状态、等权平均缩放后收益、对现金的超额;四臂 TxLEAD 趋势 × 谁在领 / TxL 趋势 × 稳定币 / T_ONLY / HOLD_ALL 全拿等风险;拿不到的成员写进 `_state` 持仓行;**S-898(11-23):R6 与闸门空两档已接(`_state_arm_members`,T-406 的纯函数整段重算);已知的外部停供(`SOURCE_OUTAGES`,现在 = CoinGecko 11-19 → 12-01)期间等源、不落「状态缺 / 晚到」,恢复 + 7 天回填后才按原规则;**已写到昨天只查一次、落后的臂同一 cutoff 3 小时内只整段读一次) | 无:只记账,执行层不 import(`tests/test_state_book.py` 语法树钉住) | 🟡 2026-11-15 收盘开账,判读日 2027-02-15;判活 `select arm, min(d), max(d), count(*) from forward_book_nav where book = 'state_strength_v2' group by arm`(max = 昨天或前一两天:成员的源晚到最多等 3 天) |
| 7k | 敞口·状态(R6 三态敞口 + 闸门关时空大盘,纸面) | `forward_book_nav` / `forward_book_holdings` book `state_arms` ← ③ 每小时循环里 `run_state_arms`(`universe/forward_books`;核在 `signals/state_arms.py`,纯函数、参数写死):三臂 —— `R6`(S-823 三态敞口:明显向上 +1.0 / 不明确 +0.3 / 明显向下 −0.3,d 收盘定、d+1 生效,换敞口 10bp,空头收资金费)· `GATE_S15` / `GATE_S30`(S-819:majors 200 日线闸门**关着**时空 BTC/ETH 50/50,规模 s,闸门用前一天的,翻转当天扣 5bp×s,空头收资金费);闸门序列 = `style_index_pit_daily`(eq.majors / eq.cap)按 `majors_gate_from_ret` 复原,与研究 `t310_slots.load_gate` 在 2484 个重叠日**逐日相同**(0 处不一致);整段重算、只写起算日之后还没写的天、写过的不改 | 无:只记账,执行层不 import(`tests/test_state_arms.py` 语法树钉住) | 🟡 2026-11-16 收盘开账;判活 `select arm, min(d), max(d), count(*) from forward_book_nav where book = 'state_arms' group by arm`(max = 昨天);**S-898 / 补二(11-23,Jazz 点头):v1 的 `GATE_S15` / `GATE_S30` 在 11-19 作废 —— 11-20 → 11-22 三行是价缺记成的假零(只有资金费),已进锚,不删不改、不再续写(`GATE_V1_VOIDED`);另开 `GATE_S15_V2` / `GATE_S30_V2`,11-19 收盘 NAV = 1(`GATE_V2_START`),同一个核。价缺不记 0:只写到 BTC、ETH 收盘都有且前一天闸门有值的最后一天 ⇒ CG 停供期间 v2 只有起算那一行、R6 停在 11-19 是对的,不是循环坏了;判活时 v1 两臂的 max 永远停在 11-22** |
| 8 | 反馈 | `signal_outcomes_unified`(视图) | `refresh_signal_edge_map()` | 🟡 **S-365 已接**,双基准并存;journal 段仍薄(91 行有 alpha) |
| 8a | 反馈·形态的前向记分(S-891) | `scenario_ledger`(作者 `seth:setup-watch`)← `_scenario_ledger_loop` 每小时结算之后调 `setup_watch.run_once`(`evaluation/setup_watch`:形态登记表 #1 —— 线下 · 稳定币抽 + 收盘破 20 日低 + 7 日资金费为正,BTC / ETH;触发就写三条命题:碰认错线 / 第 28 天收盘 / 期间 −10%,概率 = 基率两段中点写死;同币同形态一个窗口一组;要的数没到就等) | 情景台账的按作者校准(Brier) | 🟡 11-15 起;没有触发的日子不写行 ⇒ 判活看 `select at, outcome, reason from loop_attempt where loop_name = '_setup_watch' order by at desc limit 3`,有触发时 `select id, written_at from scenario_ledger where author = 'seth:setup-watch' order by written_at desc limit 6` |
| 9 | **实体/决策内核** | `entities` / `decisions`(ARCHITECTURE 的中央对象) | `entity_store.py` 写 · `match_entities()` 读 | 🟡 **C 的 W4 已 ship**:`entities` **103/103 有 vec**;**`decisions` 仍 0 行** |
| 10 | 门外·证据面 | `/api/v1/proof/books` + MCP `cometcloud_get_proof`(T-053,与 L3 同口径、按证据等级,不下结论句;**12-07 起不满 20 天的书不给年化三项**,执行段不出金额;**12-07 起 ② 倾斜书挂 `vs_random`** —— 对同力度、同底、只把当天信号在币之间打乱的随机倾斜的分位,`selection_null_weekly` ← `cis_tilt.run_once` 每周一次(S-975,T-069 第一次接线));**今天的决策回执** `/api/v1/today` + 页面 `/today`(12-07,前端升级 P0:⓪ 读数、风险台敞口与由谁定、真钱四条腿只给权重、归因桥);**真钱记录从 11-30(系统子账基准)起** —— 10-30 → 11-30 是试错盘、不算数(Jazz 12-07):proof 的 t25_live、`/today` 的曲线与归因桥窗口、日报的「系统开账以来」都从这天算;agent 门面 `llms.txt` / `/.well-known/agent-card.json`(与 `agent.json` 三份逐字相同)/ `robots.txt` 由 `tests/test_agent_surfaces.py` 对 MCP 源码守;**每个信号的归因** `/api/v1/cis/attribution` + MCP `cometcloud_get_signal_attribution`(T-078 / S-529:为什么出 + 之后相对同类怎样;口径一处 `contracts/disclosure.py`:根据过往表现展示,不是预测)| 外部 agent / LP | 🟡 新上 |
| 10a | 门外·客户门户(12-07,Jazz「客户登录页 + 客户定制 dashboard」) | `clients`(一行 = 一位受邀客户与他的配置:产品线、模块、语言、基准货币;notes 只给内部)+ `client_events`(邀请 / 发码 / 登录 / 配置改动 / 打开看板 / 绑钱包,只追加)← `routers/client_portal`:登录 = **Supabase Auth 邮箱一次性验证码,由 API 代办**(`clients/gotrue`;要码一律回 `{"ok": true}`,查表与发码在后台,名单不从登录页漏出去),会话 = HttpOnly + Secure + SameSite=Strict Cookie、路径 `/api/v1/client`;看板 = `clients/portal.build_dashboard`(**同一进程里调 `/api/v1/today` 与 `/api/v1/proof/books` 的处理函数**,不另算 —— **按产品线和模块筛,从不按成绩筛**,一条线里退役、冻结的照样列出;资本账户在有份额数据前写「尚未开立」)· 名单与配置:`scripts/client_invite.py` → `/internal/clients*` | 受邀客户(先上潜在客户)· 页面 `/client` | 🟡 新上;**发信要 Jazz 在 Supabase 配自定义 SMTP + Magic Link 模板放 `{{ .Token }}`**,否则默认发件只发给项目成员;判活 `select kind, count(*) from client_events group by 1` |
| 10b | 门内·② 挑选力看板(12-08,S-977;Jazz「执行力 x100」) | `selection_board_daily`(一天一行 × 来源 × 窗口:CIS 综合与五个分项、positioning、−供给压顶、conviction、narrative、−7 日均资金费(S-640 的信号)、60 日动量(β+ 一族的参照)各自对**同日等权加密面板**的 30 天超额 —— 连续分取三分位顶 − 底、方向分取方向 × 超额;`recent` = 最近 20 个已结算日、`all` = 已发布以来;正的天数占比;固定置换本底分位)← `_selection_board_loop`(`evaluation/selection_board.run_once`,每 6 小时重算当天一行,本底在线程里算)← `cis_standard_outcomes`(published,bench = BTC)+ `cis_official_daily` + `cause_snapshots_daily` + `conviction_verdicts_daily` + `narrative_snapshots` + `v_funding_daily`(经 `cis_tilt.fund_means`)+ `ohlcv_daily_canonical` | 门内读(研究、定时评审、lane 的 T-482 / T-483 对照);不对外、不进敞口 | 🟡 新上;判活 `select source, "window", n_days, spread_mean, null_pct from selection_board_daily where d = (select max(d) from selection_board_daily) order by 1, 2` |
| 10c | 门内·账本连续性(12-09,S-979;Jazz「找出所有隐式不变量」) | 库函数 `nav_chain_breaks(p_since, p_tol)`(迁移 `2026-12-09_nav_chain_breaks.sql`):21 本活账逐行验 `nav_t = nav_{t-1} × (1 + ret_t) × (1 − cost_t)`(cost 只有 `beta_core_nav` 有),逐日日历的账另验相邻两行差一天 ← `_nav_chain_loop`(`accounting/chain_check.run_once`,每 6 小时一轮,看最近 7 天;只读,不改任何账) | 门内读:`loop_attempt` 里这一轮是红的 = 有账断了,`detail.breaks` 带断在哪一行;人查 `select * from nav_chain_breaks()` | 🟢 12-09 上线时全部历史 0 处断链(① 9–10 月三次隔日记账在 `interval_hours` 里有记录);判活 `select at, outcome, reason from loop_attempt where loop_name = '_nav_chain_loop' order by at desc limit 3` |
| 10d | 门内·读权限姿态(12-09,S-983) | 库函数 `read_posture()`(迁移 `2026-12-09_read_posture.sql`):公开 schema 每个关系有没有开 RLS、匿名实际读不读得到 ← `_read_posture_loop`(`ops/read_posture.run_once`,每天一轮;只读,不改任何权限)对 `src/api/lane_read_allowlist.json` 与登记的例外 `DB_ONLY` | 门内读:`loop_attempt` 里这一轮是红的 = 有表没开 RLS,或库比清单多开了什么;`detail` 点名 | 🟢 12-09 上线时 268 个关系全部开了 RLS(当天补上 `weekly_letters`),匿名可读 158 个 = 清单 157 + 例外 1;判活 `select at, outcome, reason from loop_attempt where loop_name = '_read_posture_loop' order by at desc limit 3` |
| 10e | 门内·重启的代价(12-09,S-988;只量不改) | `src/api/boot_gate.py`:登记的 12 条循环各自的「代码指纹」(入口模块在 `src/` 内的静态 import 闭包 + `main.py` 里循环体的源码)与节拍 ← `_boot_gate_loop`(开机后一次;只读 `loop_attempt`,不写别的表,**不让任何循环少跑**) | 门内读:`loop_attempt` 里 `_boot_gate_loop` 那一行的 `detail.would_skip`(这次开机哪几条是白跑)与 `saved_s`(合计秒数) | 🟡 12-09 上线,只记录:还没有任何循环据此少跑;判活 `select at, build, reason from loop_attempt where loop_name = '_boot_gate_loop' order by at desc limit 1` |

**2026-09-17 的通路状态 —— 早上只有第 7 段是通的:**

```
1 价格 🟢 → 2 CIS 🟢 → 3 资产 🟢 → 4 市场态 🟡(源断) → 5a 🟡 / 5b 🟢
  → 6 ⓠ 🟡(活的,乘数语义) → 7 建仓 🟢 → 8 反馈 🟡(双基准) → 9 内核 🔴
                                          7b 组合 gross 预算 🔴(缺段)
```

**主链已经连上了。** 剩下两个红都不是断线,是**结构性缺口**:
7b 从来没建(而它是 3.3x 的前提);第 9 段写者活着但 `decisions` 落地 0 行。

⚠️ **这段散文 CI 查不到。** 校验器只解析 §2 的表格 ——
它一度落后两批而全绿,补了反方向检查后才抓住表里的过期 🔴,
**但表格下面这段话仍然只能靠人改**。写下它的时候就知道它会过期,所以:
**更新 §2 表格时,连这段一起改;两者不一致时以表格为准。**

### 已退役 / 不得再被读写

| 退役的 | 由谁取代 | 备注 |
|---|---|---|
| `signal_outcomes`(直读) | `signal_outcomes_unified` | 原表保留,是唯一的一年期真实记录,**但只能经视图读** |
| `signal_journal`(直读) | `signal_outcomes_unified` | 同上 |
| `market_state_vectors.vec` `[DB]` | `.vec_full` | 582 行全 NULL,零读者。⚠️ **`msv_hnsw` 先别删** —— 见下面的 HNSW 更正 |
| `regime_override_enforcer.apply_regime_override` | `beta_core_q_overlay`(乘数语义) | **不是"没人用所以该接上",是语义不同而且会抵消风控** —— 见下 |

> **⛔ 2026-09-17 我把一条单表测量推广成了通则,Minimax-C 用更好的方法推翻了它。**
> 我在 `asset_embeddings`(72 行)上看到 planner 选了 Seq Scan、0.365ms 给精确解,
> 就写下「**我们不是缺向量索引,三个 HNSW 全盖在空东西上**」并建议删掉它们。
>
> C 在 `entities`(102 行)上把**两条计划各跑一次**:
>
> ```
> 自然 planner              Seq Scan    9.283 ms
> set enable_seqscan = off  HNSW        3.551 ms   ← 2.6x 快
> ```
>
> **planner 的 cost model 估错了。** 我量的是「planner 选了什么」,
> 他量的是「两条路各自多快」——**后者才是问题**。
> 结论反过来:**102 行上 HNSW 已经值得,行数只会涨。**
>
> 更正后的规则:**不要用 planner 的选择当证据,用 `enable_seqscan=off` 对比 actual time。**
> 「N 小就不需要索引」是一条**要测的假设,不是可以推广的结论**。
> `msv_hnsw` 同理 —— 在 `vec` 回填并实测两条计划之前,不删。

> **⛔ 2026-09-17 第 6 段第二次判错 —— 而这次差点把一个风控关掉。**
> 我一小时前写「没有任何账本把 ⓠ 的 cap 施加到权重上」,**错了**:
> `beta_core_q_overlay` 第 6 行 `gross_total[t] = beta_capture_gross[t] × q_override[t]`
> —— cap 一直在被施加,`beta_core_nav_q` 26 行日更。**我又一次从 import 数推出了一个系统事实。**
>
> 两个实现对同一组数字的解释不同:
>
> ```
> enforcer  scaled = w * cap; 再归一化  → 最终 gross **等于** cap      ← 目标水平
> overlay   gross_total = baseline_gross × q_override → gross **乘以** cap  ← 乘数
> ```
>
> 只有基线 gross 恰好 1.0 时两者才一致。实测:`beta_core_nav.gross` **33 行里 16 行 ≠ 1.0**,
> 而 `vol_target_scalar` **33/33 行都 ≠ 1.0**(0.87–1.30)。
> 基线 0.5 遇 cap 1.3:enforcer 给 **1.3**,overlay 给 **0.65** —— **两倍暴露差**。
> 更要命的是 cap=1.0 时 enforcer 会把 gross 强行拉回 1.0,**抵消波动率目标,33/33 天**。
>
> CLAUDE.md 写的是「③ **beta multiplier**(time exposure 0.7x–1.3x)」—— 乘数。
> **所以活的那个是对的,enforcer 零导入是好事不是缺陷。**
> 我差一点"把它接上" —— 那会静默关掉一个风控。
> **「没人用」不等于「该接上」;先问它做的是不是同一件事。**

> **⛔ 2026-09-16 撤回一条:`entities` / `decisions` 曾被我列在这张表里,是错的。**
> Minimax-B 查出 `src/data/vector/entity_store.py:83/:104` **正在 POST**
> `/rest/v1/entities` 与 `/rest/v1/decisions` —— 那是**活跃写入端**,不是旧路。
> 我把**领域源**(`treasury_*` = Strategy 等 119 家公司的财库持仓)
> 当成了**内核主存**(`entities`/`decisions` = ARCHITECTURE.md 的中央对象)的替代品。
> 两者字段就不同:`decisions` 有 `direction / magnitude / half_life_d / targets / provenance`
> 这些**抽象出来的决策量**,`treasury_decisions` 只有 `holding_net_change / decision_type / coin_id`
> 这些**事件原貌**。**treasury 是喂给内核的一个源,不是内核的后继。**
> 正确位置见 §2 第 9 段。Minimax-C 的 Phase 0 也独立指出了同一点。
>
> **这条错在这份文件里,比错在别处更贵** —— SPINE 是方向基准,
> 一条错的退役注记会让下一个 agent 去删一个还活着的内核。
> 它能被查出来,是因为 B 的活是「逐处判定」而不是「照着执行」。

### 已知未清偿(`VERIFY:` 登记)

退役是个过程。**下面每一条都是"还在读旧路"的实测事实,登记在此才允许存在。**
CI 校验的是**这张表与代码一致**,不是"代码已经干净" ——
一个要求世界完美的检查会被关掉,一个要求文档诚实的检查不会。

登记一条要写:名字 · 还在读它的位置 · 谁负责 · `VERIFY:` 怎样算清偿。

**状态(B-S360-2 清偿后,2026-09-16):**

| 旧路 | 还在读它的代码 | 负责 | VERIFY | **2026-09-16 状态** |
|---|---|---|---|---|
| `signal_outcomes` | `h3_edge_map_backfill.py`(研究回填,合法) · `producer_freshness.py:302` SQL 监控(合法) · `refresh_signal_edge_map()`(**不合法**) | C / W1 | `refresh_signal_edge_map()` 的 `prosrc` 里出现 `signal_outcomes_unified` | 🟡 **C-S360-1 未结**(unified view 0 reader in src/,需 C 切线) |
| `signal_journal` | `routers/signals.py:716` (`get_signal_journal`) · `producer_freshness.py:304` SQL(合法) · `outcome_tracker.py:49` (**写入端,合法**) · `cis.py:33` · `mac_writes.py:65` (**写入端,合法**) | C / W1 | 读取端全部切视图;写入端不变 | 🟡 **`get_signal_journal` 仍直读基表**(应切 unified) |
| `market_state_vectors.vec` `[DB]` | 无代码读者(`market_state.py:359` 仅注释) | C / W2 | `select count(*) from information_schema.columns where table_name='market_state_vectors' and column_name='vec'` → 0 | 🟡 DB 验证待跑:`select` 列应返 0 行 |
| `entities` / `decisions` | `src/data/vector/entity_store.py:83` POST `/rest/v1/entities` · `:104` POST `/rest/v1/decisions` · `watch_census.py:158` SQL freshness 监控 | **Seth(已裁定)** | ~~退役~~ **撤回** —— B 判对了:`entity_store.py` 是内核的活跃写入端,`treasury_*` 是领域源不是后继。已移出「已退役」,建为 §2 **第 9 段**。新判据不再是"清偿",是 **`select count(*) from decisions` > 0** | ✅ **B-S360-2 结**(2026-09-16 采纳 B 的 (a) 方案)。**余下的是第 9 段本身的断点**:写者活着、`decisions` 落地 0 行 —— 见 §5 第 8 条 |

**`[DB]` 标记的行,CI 不做代码 grep,只要求这一行写明一条可跑的 SQL 判据。**

为什么要这个标记:`market_state_vectors.vec` 是**某张表上的一个列**,
而它的裸名 `vec` 在 `src/` 里是整个向量子系统的通用局部变量名
(`vec = []` / `for sym, vec in ...`,90+ 处)。
用裸名 grep 会**因为错误的理由变绿** —— 看起来在守卫,实际上什么都没查。

这是本次会话里第三次「检查因错误的理由通过」(前两次:S-342 的 grep 命中了测试自己的名字;
`test_production_can_write` 查的是旧契约的拼写而不是行为)。
**一个因错误理由变绿的检查,比红的更坏** —— 红的会被修,绿的会被信任。

**`signal_outcomes_unified`:S-365 起由 `refresh_signal_edge_map()` 读(DB 函数)。**
`src/` 侧仍为 0 —— `get_signal_journal` 还直读基表,见上表。
它曾经「建好了、MEMORY.md 记了、没有一行代码读」,那是本文件存在的直接理由。

---

## §3 两条法则

### 法则一:一个能力只能有一条活路

**先判"是不是同一个能力"** —— 判错了,这条法则就会把有用的角度当重复删掉。

判据:**两个东西能不能合理地给出不同答案,而那个分歧本身携带信息?**

- **能** ⇒ 是两个**角度**,各自成段,各自一条活路。分歧要有合成规则(不能下游随便挑)。
- **不能**(本该一致却不一致)⇒ 是**重复**,分歧只是 bug,按下面三步退役一个。

我 2026-09-16 判错过一次:把第 5a/5b 当成"同一个能力的两个实现",推出"二选一"。
实测同一天、同一方法(z 化 + 排邻 30 天)跑两边:

```
目标 2026-08-05
  宏观(价格 15 维)   2025-08-10 … 08-19   EASING / RISK_ON    0.595–0.641
  微观(CIS  11 维)   2026-06-06 … 07-04   Tightening          0.743–0.929
                      ↑ 零重叠,不同年份,不同 regime
```

**Jazz 的判断是对的,而且近乎正交。** 详见 §4。

新建一条路径**必须**同时做三件事,缺一不可:

1. 把旧的从 §2 移进「已退役」,并写明取代关系
2. 把旧的真正**关掉**(`DROP FUNCTION` / 删文件 / 删列),不是留着不用
3. 把消费者切到新的 —— **切换不完成,就不算新建完成**

**绕行是允许的,不退役不行。** 如果一时不能退役(别的 lane 在用、要等窗口),
在 PROJECT_STATE 的 OPEN RISKS 留一条带 `VERIFY:` 的记录。
**绕行不留痕 = 把故障传给下一个失忆的自己。**

### 法则二:结构变更要先改这份文件,再动代码

§2 的表是**方向**。改方向是 Jazz 的决定,不是执行细节:

- 加一段、删一段、换某段的唯一活实现 → **先在这里提修订,拿到确认再动手**
- 段内怎么实现 → agent 自己决定,不用问

这条是给我自己写的。S-349/S-351 我建了 `regime_daily` + `regime_match.py`,
**没有登记** —— 于是它和 MEMORY.md 指定的那条链
(`market_state_vectors → similar_market_states() → strategy_response`)
并存了三周,两个都对,两个都没人用。**登记的缺失是问题,建它本身不是。**

---

## §4 第 5 段是两个角度,不是两个实现(Jazz 2026-09-16 定)

> 「两个都留着。价格/宏观态和 CIS 支柱微观,是不同 angle。」

**这是方向裁定,已生效。** 第 5 段拆成 5a / 5b,各自一条活路,各自照法则一管。

| | **5a 宏观相位** | **5b 微观相位** |
|---|---|---|
| 问的问题 | 现在的**市场背景**像历史哪段 | 现在的**横截面内部**像历史哪段 |
| 数据 | `market_state_vectors.vec_full` | `regime_daily.features` |
| 维度 | 24 声明 / 15 实测(价格+宏观) | 11(CIS 支柱) |
| 覆盖 | 582 天,**停 42 天** | 474 天,每日更新 |
| z 化 | **有**(S-362 补) | 有(S-351) |
| 排邻 | **有**(S-362 补,30 天) | 有(30 天) |
| 人工判读 | 无 | **78 天冥想正文** |

两边架构本来就一致:jsonb 共享维余弦,不走 pgvector,符合 §4 存储法则(few+sparse)。
5a 曾缺 z 化和排邻 —— **那是 bug,不是角度差异**,S-362 已照 5b 的方式补上。

### 它们近乎正交 —— 实测,不是推断

同一天、同一方法(z 化 + 排邻 30 天),两边跑出来:

```
目标 2026-08-05
  5a 宏观   2025-08-10  2025-08-11  2025-08-14  2025-08-18  2025-08-19
            EASING / RISK_ON                        相似度 0.595–0.641
  5b 微观   2026-06-06  2026-06-07  2026-06-19  2026-06-20  2026-07-04
            Tightening                              相似度 0.743–0.929
```

**零重叠。一个指向一年前的宽松,一个指向两个月前的紧缩。**
如果它们给的是同一批日子,那才该按法则一删掉一个。

### 合成规则(ⓠ 层怎么用两个答案)

下游拿到两个排名,**不能随便挑一个,也不能把相似度平均或相加**。

⚠️ **跨角度的相似度数值不可比** —— 维度数不同(15 vs 11)、语料不同,
0.64 在宏观里是最像的,在微观里排不进前五。
把它们平均,就是 S-351 那个错误升了一维:**不同维度数的余弦不是同一个量。**
合成只能在**排名和一致性**上做,不能在原始数值上做。

所以:

- **两角度指向同一段历史** ⇒ 相位清晰 ⇒ 可以按那段当时跑得好的风格加大暴露
- **两角度分歧**(如上例:宏观说去年宽松、微观说两月前紧缩)⇒ **宏观背景与内部横截面脱钩**
  ⇒ 相位不清晰 ⇒ 这本身是降暴露 / 等待的信号

**分歧是信息,不是噪音。** 丢掉分歧去挑一个,等于把这一段最有价值的输出扔了 ——
而那正是 Jazz 说的「换着法子匹配当时跑得好的风格并做一定预判」里"预判"的来源。

---

## §5 当前断点

按依赖排序。细节在 `docs/VDB_UPGRADE_S360.md`,状态在 PROJECT_STATE。

0. **第 1 段(价格)— 最底层,先看这条。**

   ```
   ohlcv_daily            基表   552,394 行   ← 生产里 23 处直读
   ohlcv_daily_canonical  视图   485,352 行   ← 只有 outcome_tracker 一处读
                          差额    67,042 行
   ```

   视图做的是 `DISTINCT ON (symbol, trade_date)` 按源优先级去重,
   **并且按源归一 volume 单位**(`coingecko → usd_notional`,`eodhd/yfinance → shares`)。

   所以直读基表意味着:**同一个 (symbol, date) 可能出现多次,且 volume 不同量纲。**
   这正是 Rule 3b 警告过的「两条看起来同名、实则不同的序列」,
   而它在**最底层** —— 上面每一段都站在它上面。

   ⚠️ **不要据此断言那 23 处全错。** 写入端本来就该写基表;
   某些读取端可能自带去重。要做的是**逐处判定**并登记,不是一次性替换。
   这条排在最前不是因为最急,是因为**判错了会让上面所有段的结论都不可信**。

   ### ⛔ 2026-09-16 P0:上面这段的方向是反的 —— 视图才是断的那个

   ```
   ohlcv_daily            基表   最新 2026-09-16  ← 今天有数据
   ohlcv_daily_canonical  视图   最新 2026-08-08  ← 停 39 天
   ```

   **视图不会自己陈旧** —— 它在读取时计算。机制查明:
   近 7 天写入的 **1,770 行,`asset_id` 全是 NULL**,而视图
   `join assets a on a.asset_id = o.asset_id` 是 **INNER JOIN**,于是近期行被整批丢掉。

   断点是同时发生的 —— 所有源在同一周停止写 `asset_id`:

   ```
   binance_hist        最后一次带 asset_id  2026-08-08
   coingecko           最后一次带 asset_id  2026-08-07
   eodhd               最后一次带 asset_id  2026-08-06
   coingecko_pro_ohlc  从来没写过           (9,263 行 NULL)
   hyperliquid         从来没写过           (2,655 行 NULL)
   ```

   **所以那 23 处直读基表的代码拿到的是今天的价格,而唯一"守规矩"读视图的
   `outcome_tracker` 拿到的是 39 天前的。** 按本文件原来的建议把 23 处迁到视图,
   等于把生产整体迁到一个停更的源上 —— **一个方向基准把所有人指向了断掉的那一边。**

   Minimax-B 被要求「逐处判定」而不是「照着迁」,所以他在动 `vault/tick.py` 前
   停下来问覆盖 —— **那个停顿是这条 P0 被发现的唯一原因。**

   ### ✅ 2026-09-16 已修(S-361,`scripts/supabase_s361_canonical_p0.sql`)

   三步,顺序不能反:

   1. **回填** 18,310 / 18,460 行 —— canonical 立刻回到 2026-09-16,近 7 天标的数 **0 → 235**
   2. **视图 `LEFT JOIN` + `coalesce(a.class, o.asset_class)`**
      ⚠️ 只改 LEFT JOIN 不够:行回来了但 `asset_class` 变 NULL,而下游普遍写
      `where asset_class='Crypto'` —— **丢失会从 join 移到 filter,同样静默。**
      基表自己就有这一列且 100% 填着,所以连降级都不需要,原来只是没用它。
   3. **写入触发器**解析 `asset_id`(实测 `src/` 里没有任何写入端设过它 ——
      修某一个没用,第六个还会忘)。解析不出来留 NULL,由第 2 步承接:
      **解析不出来的会出现,不会消失。**

   剩 150 行 / 10 个 symbol 在 `assets` 里没条目(Hyperliquid 系,K 前缀是 1000x)。
   它们现在**出现在视图里**而不是消失;是否建 `assets` 条目属于准入,
   不该由一个 JOIN 顺手决定。

   守卫:`tests/test_canonical_keeps_up_with_base.py`(已接 preflight)查的是**后果**
   —— 视图落后基表 >1 天即红,`asset_class` 出现 NULL 即红。
   上面三步都是机制,机制会被下一次重构删掉;**后果查得住,机制换了也拦得住。**

   **现在可以把读取端迁到 canonical 了** —— 但仍照 §5.0.1 逐处判定,不要批量替换。

### §5.0.1 第 1 段 — 23 处直读基表的逐处判定(B-S360-1,Seth, 2026-09-16)

> **判据:** ① 它是不是读收盘价给收益/打标?② 有没有 `source=eq.X` 显式单源过滤?
> ③ 是不是 freshness/coverage/by-source 审计?**写入端写基表是合法的,
> 不在表里**(SPINE §3 法则一)。下面 23 处全部在 `src/` 内,
> grep `ohlcv_daily` 命中,**不含注释/docstring/纯字面量**。

#### A 类 — 写入端(6 处,保持写基表)

| # | 位置 | 写入形态 | 判据 |
|---|---|---|---|
| A1 | `src/api/routers/ohlcv.py:65` | POST upsert `on_conflict=symbol,trade_date,source` | 写基表是必要的,视图无主键可 upsert |
| A2 | `src/api/routers/ohlcv.py:350` | POST upsert(批量回填) | 同 A1 |
| A3 | `src/api/routers/ohlcv.py:386` | POST upsert(每日采集) | 同 A1 |
| A4 | `src/data/market/cg_pro_backfill.py:477` | `supabase_upsert_table("ohlcv_daily", ..., on_conflict=ON_CONFLICT)` | 同 A1 |
| A5 | `src/data/market/hyperliquid_collector.py:390` | `supabase_insert_table("ohlcv_daily", all_rows[i:i+2000])` | 同 A1 |
| A6 | `src/data/market/deep_panel_collector.py:398` | `supabase_insert_table("ohlcv_daily", all_rows[i:i+2000])` | 同 A1 |

#### B 类 — 读收盘价用于收益 / 打标(3 处)

| # | 位置 | 读的是哪个 | 该读哪个 | 判据 |
|---|---|---|---|---|
| B1 | `src/data/signals/outcome_tracker.py:238` | `ohlcv_daily_canonical` ✓ | `ohlcv_daily_canonical` | **唯一合规读者。** 视图像素优先级 = `native venue > aggregator > free`,与 `price_route.EXECUTION_VENUE=hyperliquid` 对齐;entry/exit 双腿同一来源,不触发 `UNMEASURABLE` 分支。**保持现状** |
| B2 | `src/data/vault/tick.py:103` | `ohlcv_daily` 过滤 `source=eq.binance_hist` | **改 `ohlcv_daily_canonical`** | vault 打标走的是 ① 的本子 —— `price_route.py` 已定 tradeable 必须 HL 优先,**binance_hist 是次优**。同一 symbol 在 vault NAV 里用 binance_hist、在 outcome_tracker 里用 canonical,意味着 `signal_outcomes.ret = vault_mark − entry` 这条链的两个端点**用了不同的源**。**判错会让 vault NAV 与信号回路用不同的价格**(S-193 那个洞) |
| B3 | `src/research/validation/s113_revisit_s108_s109_on_687asset.py:132` | `ohlcv_daily` 过滤 `source=eq.binance_hist`,`select=close` | **保持 `ohlcv_daily` + `source=eq.binance_hist`** | 研究员**显式选择** binance_hist 来构建 687-asset survivorship-free panel —— 跨标的同源才能做 N_eff / breadth 的横截面比较。canonical 视图会按优先级切换源,**会破坏面板同源性**。这是研究方法学的选择,不是 bug。判据:`source=eq.X` 是显式单源约束 → 基表 |

#### C 类 — 显式单源约束的读(4 处,保持读基表)

| # | 位置 | 用途 | 判据 |
|---|---|---|---|
| C1 | `src/data/market/coverage.py:178` | `group by symbol, source`,跨源覆盖审计 | 按源分别计数是审计目的,视图会折叠源、审计失真 |
| C2 | `src/data/market/source_freshness.py:287,291,294` | by-source freshness / 覆盖率 | 同 C1 |
| C3 | `src/data/vector/market_state_writer.py:288` | `source=eq.{PANEL_SOURCE}` (binance_hist) 单源 panel | 横截面统计量(breadth / corr / dispersion)在**同一组成员**上才可比 — 显式单源是设计,不是漏判 |
| C4 | `src/data/vector/market_state_writer.py:546` | 候选起点扫描,`source=eq.{source}` | 同 C3 |

#### D 类 — Freshness / 审计探针(2 处,保持读基表)

| # | 位置 | 用途 | 判据 |
|---|---|---|---|
| D1 | `src/api/store.py:922` (`supabase_ohlcv_daily_freshness()`) | `select=trade_date, order=desc, limit=1` 算 `age_seconds` | 这是 §BETA-METRIC-AGG 的 ship gate,**测的是写入者的存活**(`max(trade_date)`)。视图的 DISTINCT ON 会把多源折叠,反而把「这个写入者死了但那个还活」掩盖 —— 与 S-251 的「一个还活的写入者掩护 260 个死掉的」同形。**基表是必要的** |
| D2 | `src/data/signals/forward_record_keeper.py:368` (`check_pit_lag()`) | `select=trade_date, recorded_at, source=eq.coingecko_pro_ohlc` 算 PIT 滞后 | 需要 `recorded_at` 这个写入时间戳,**视图不带它**(视图只挑一行 close,不暴露 `recorded_at`)。基表 |

#### E 类 — 注释 / 字符串字面量 / 文档(8 处,不构成读)

| 位置 | 形式 |
|---|---|
| `src/api/routers/ohlcv.py:4, 197, 273, 415` | docstring 描述库的作用 |
| `src/api/routers/admin.py:5, 44, 271` | docstring / freshness 表清单 |
| `src/api/main.py:352, 1599, 2669, 2675, 2713, 2806, 2916` | docstring / verdict_note 字符串 |
| `src/api/routers/signals.py:1116, 1131, 1166, 1186, 1188` | 端点 docstring / response payload 字段名 |
| `src/api/loop_health.py:128, 143` | freshness 字段名 |
| `src/api/store.py:859, 861, 894, 909, 955` | freshness 函数 docstring + 错误码 |
| `src/api/main.py:2772, 2799` | response payload 字段名 |
| `src/mcp/cometcloud_mcp.py:1022, 1027, 1046` | MCP 工具 docstring |

`src/research/data/ohlcv_local.py` 8 处 + `r95_panel.py` 2 处 + `r96_panel.py` 2 处 + `simulate_paper_trade.py` 1 处 + `test_ohlcv_local_smoke.py` 1 处 = 14 处**全部读本地 SQLite**(`/tmp/cometcloud_data/ohlcv.db`),**不读 Supabase** — 与本表无关,SPINE 的 23 处是 Supabase 端计数。

#### F 类 — 校验/对账读(1 处,保持读基表)

| # | 位置 | 用途 | 判据 |
|---|---|---|---|
| F1 | `src/data/market/cg_pro_backfill.py:370` (`_verify_mapping()`) | 拿库里的 `coingecko` 收盘对照新写入的 `coingecko_pro_ohlc` 行,**同源对照** | 校验语义要求读与写同源,视图不适用 |

#### 总结

| 类型 | 处数 | 处理 |
|---|---|---|
| A 写入端 | 6 | **保持基表**(写必须写基表) |
| B 收益/打标 | 3 | **B1 已合规 · B2 应改 canonical · B3 显式单源,保持** |
| C 显式单源 | 4 | **保持基表**(审计/同源面板的硬约束) |
| D Freshness | 2 | **保持基表**(测写入者存活 + `recorded_at`) |
| E 注释/字面 | 8 | **非读,不处理** |
| F 校验 | 1 | **保持基表**(同源对照) |

**实际待改:1 处 —— `vault/tick.py:103` 由 `ohlcv_daily` 改 `ohlcv_daily_canonical`。**
其余 22 处**不是 bug**,只是它们在用基表 —— 而那些用法对它们的目的来说是对的。

1. **第 8 段(反馈)** — `signal_outcomes_unified` 停在 2026-07-26。
   追踪器是好的(待结算 0 条),断的是**基准**:157 条已结算里 **66 条没有
   `benchmark_symbol`** ⇒ 没有 `benchmark_return_30d` ⇒ 没有 `alpha_30d`
   ⇒ 被视图的 `where alpha is not null` 静默滤掉。
   **而按 MEMORY.md,基准 = 等权持有本 panel;没有基准的 OUTPERFORM 根本不是一个断言。**
   并且 `refresh_signal_edge_map()` 到现在还在直读 `signal_outcomes`,不读视图。

2. **第 4 段(市场态)** — ✅ **S-361 已上日程**(`_market_state_loop`,
   `main.py`,日频,含 `_beat`,已注册 `liveness` 48h)。
   写者 S-245 就存在且能写,**全仓库零个调用者** —— 又一次
   「建了这条 loop 的每一级,一级都没让它流动」。

   心跳**不经 `_classify`**:`RecomputeResult` 已经把「拒绝」(地板没过,没写,
   系统健康)和「失败」(写出错了)分开了,让分类器去猜一个已经分好的东西,
   是把 S-220 那条信息再丢一次。

   **剩余陈旧不在写者,在源。** 实测各源对地板(`MIN_DAYS=400` / `MIN_SYMBOLS=20`
   / `MIN_COVERAGE=0.90`)的能力:

   ```
   binance_hist        1709 天  262 标的  127 达标  停  8 天   ✓ 唯一过地板的
   coingecko           1706 天   25 标的    5 达标  停  0 天   ✗ 标的太少
   yfinance            1119 天   33 标的   33 达标  停 90 天   ✓ 但已死
   eodhd                289 天   33 标的   33 达标  停  1 天   ✗ 天数不够
   coingecko_pro_ohlc    72 天  203 标的  196 达标  停  0 天   ✗ 天数不够(还需约 330 天)
   hyperliquid           15 天  177 标的  177 达标  停 24 天   ✗
   ```

   所以部署后第 4 段会从停 42 天 → 停 8 天,**并在源恢复时自动追上**
   (全量重算是幂等的)。⚠️ `market_state_writer.py:104` 那条
   「binance_hist 天花板 343 天(M-91)」的注释**已过期** —— 实测 1709 天。

3. **binance_hist 停 8 天(2026-09-08 起)** — 现在它是第 4 段唯一的可用源,
   所以这 8 天直接变成第 4 段的陈旧度。`_deep_panel_loop` 已调度(`main.py:443`),
   `deep_panel_collector.py:59` 的注释停在 "262 个符号 (2026-09-08)" ——
   **正是数据停止那天**。心跳在 Redis(`loops:beat`),沙箱读不到,需线上查。
   归 Seth(Sense 段,Rule 3b)。

3. **第 5a 段(宏观相位)** — `similar_market_states()` 零调用者,且缺 z 化与排邻。
   实测未修时返回 0.964–0.970 窄带、五条全落在目标日前四周 ——
   **返回的是时间上的邻居,不是历史上的相位。** 照 5b 已修好的做法补。

4. **第 5b 段(微观相位)** — `regime_match` 零调用者。方法已验证(§4),差的只是接线。

5. **两段的合成规则**(§4 末)要在 ⓠ 层落地:按排名一致性用,**不许平均相似度数值**。

7. **第 7b 段(组合 gross 预算)— 这一段我们根本没有,而它是 3.3x 的前提。**

   Jazz 2026-09-16:「这是策略本位。叠加到策略风格矢量里再应用整个 portfolio
   就完全不一样了,就不是裸跑了。」**台账里所有否定杠杆的结论都是单腿裸跑的测试**
   (R41 的 3× 裸 MR −84.74%、S-87「杠杆只缩放风险」、挖矿成本 OOS IC 归零)。
   R41 自己的判词就写着「headline edge is refuted; **the structural allocation is kept**」。

   实测(三本活账本,51 天重叠):等权组合日波动 0.508% vs 单腿均值 0.729%,
   **比值 0.696** ⇒ 只用三本,同等风险下 gross 已可到 1.44x;① 与三本均**负相关**。
   **3.3x 组合 gross ≈ 2.3 倍单腿波动,与「3x 裸跑」不是同一个风险对象。**

   但按**面板收益**(外生)分段:压力天 ρ 从 0.43 升到 0.68,组合/单腿从 0.725 退到 0.810
   —— **分散在最需要的时候缩水**(n=5,迹象非结论)。

   所以缺的不是一个数字,是一段:**`gross_budget = f(相位, 实测相关性状态)`**,
   相关性收敛时自动收、发散时放开。它的输入正是第 5a/5b 段。
   **这就是为什么 VDB 不是锦上添花 —— 它是 3.3x 这个决定能否成立的前置条件。**

8. **第 9 段(实体/决策内核)** — 写者活着,产出近乎为零。
   `entity_store.py:83/:104` 在 POST `/rest/v1/entities` 和 `/rest/v1/decisions`,
   而 `entities` **1 行**、`decisions` **0 行**。
   **这不是"没建",是"建了、在跑、不落地"** —— S-334 那一类(写者返回 False 被吞)。
   先查写入返回,不要先怀疑数据源。`write_log`(S-352)就是为这个建的,去读它。

   与它相邻的 `treasury_entities` 102 行 / `treasury_decisions` 893 行是**领域源**,
   不是它的后继(见「已退役」表下面那条撤回)。**源是活的,内核是空的** ——
   所以缺的是 `treasury_* → entities/decisions` 的抽象那一跳:
   把 `holding_net_change / decision_type` 提炼成 `direction / magnitude / half_life_d`。

9. **第 6 段(ⓠ 层)** — `regime_override_enforcer` 在 `src/` 里**零个真实导入**。
   **S-366 查清了为什么:没有任何账本把 ⓠ 的 cap 施加到权重上。**
   `assign_band_hysteresis` 负责定档(在 `m_wo_q_o1`),enforcer 负责**施加** ——
   而 ⓠ 每天定出一个 cap、写进 `/tmp/.../regime_track.csv`(docstring 称其
   "authoritative local copy"),**Railway 上每次部署就清空**,一天好几次。
   决定在做,产出没有落脚处。

   **S-366 已接的那一半:** `beta_core_size.regime_band(vdb_distance)` 早就写好,
   而**传真值的调用方只有测试,生产传 None** —— 于是 sizing 每天落在
   「我不知道」那一档,**看起来和正常工作一模一样**(S-122:默认值越接近多数类
   越查不出)。现已把 5b 的相位距离填进 `beta_core_nav_q.vdb_distance`:
   25/26 行,band 分布 1=16 / 2=8 / 3=1(此前 band3×26)。

   **仍未做的两件:**(a) ⓠ 的每日决定要有持久归宿(不能是 `/tmp`);
   (b) ~~新行的 `vdb_distance` 要在写入时自动算,现在只回填了历史。~~
   **✅ S-378 已接线**(2026-09-17):`beta_core_paper` 每次 mark 调
   `smoothed_phase_distance()` → §C2-SHIP-SPEC 的 5 日中位 dwell filter
   (复用 `beta_core_q_overlay.apply_dwell_filter`,**没有第二份实现**)→
   真值传进 hook,`vdb_matcher_live` 默认 True,`VDB_MATCHER_LIVE=0` 可关。
   实测 smoothed=0.1572(5/5 天可用)→ `trigger=one_zone`。
   ⚠️ 同批修掉两个**同名不同物**:
   ① 写入端把 DB 列 `vdb_distance` 写成 **smoothed** 值,而 dataclass 注释写着 raw,
      **S-366 回填的 25 行又是 raw** —— 一列两个口径,数值接近到查询里分不出来。
      已加 `smoothed_distance` 列(迁移 `s378_...`),`vdb_distance` 保持 = 原始,历史不改;
   ② `vdb_matcher_live` 此前在配置和调用点**各写死一次 False**,翻一处不起作用。
      现在配置是唯一定义点。

   唯一一处出现在 `fusion_paper_regime_track.py` 的 docstring 里,是一句描述,不是一次调用。
   **Jazz 说 ⓠ 是四层之上最重要的一层,而它现在没有接到任何东西上。**

   两件事要分开做,不要合成一件:
   - **接线**(C 的活):让 ⓠ 层真的被调用,并把第 5 段的输出登记进 `DECISION_INPUTS`。
   - **改区间**(Jazz 的活):`EXPOSURE_BANDS_V1` 现在封顶 1.3x、禁止做空,
     与设计的 −0.5…3x 差 2.3 倍区间。v1 注释写明 `v2 needs borrow-cost model` ——
     **做空成本模型是 −0.5x 能否成立的前提,不是它的后续。**
     C 交的是让 Jazz 能拍板的证据(见 VDB 方案 W5),**不自己改那个 dict**。
     曝险区间属策略层,maxdd 属组合管理层,不同工序。

9. **B-S360-2 清偿后的 DB 端清理**(代码已清,DB 未清):
   - `entities` / `decisions` 两表行数 = 0 → `DROP TABLE entities CASCADE;` + `DROP TABLE decisions CASCADE;`
     `entities_vec_hnsw` 索引由 `CASCADE` 自动覆盖。
   - `market_state_vectors.vec` 列是否还在:
     `select count(*) from information_schema.columns where table_name='market_state_vectors' and column_name='vec'` → 若 1,`ALTER TABLE market_state_vectors DROP COLUMN vec;`
   - 这两条都不在「已知未清偿」表里(代码不再读),但 DB 端的真清理
     **需要 Supabase console 直跑 SQL**,由 Minimax-C 拍板。
     ⚠️ **DROP 之前先 SELECT 验证两表 0 行 + 1 行无意义**,避免误删有数据的旧表。
     这是 C-W2 + C-W4 的收尾动作,**不归 Seth 做**(Rule 3)。

10. **第 7a 段(② CIS 倾斜)** — 2026-10-06 起前向(T-051 / T-052)。🟡 的原因只是「刚开始」:
    L3(l3-v3,S-514)每天判:≥ 20 天且超额的任意时刻下界 > 0 才配权重;12-01 读数 = 不放(S-950:下界 −15%/年),① 100%。判活:`select max(d) from cis_tilt_daily` = 昨天。

11. **第 10 段(门外·证据面)** — `/api/v1/proof/books` 与 MCP `cometcloud_get_proof` 10-06 上线(T-053)。
    🟡 未完的两件:CIS 信号记录(`/api/v1/signals/track-record`)的 β 调整层自 07-01 一行没算出(S-491)——
    要么算出来,要么从输出里拿掉;其余 MCP 工具描述里写死的数据结论句逐条对数据(edge-map 的分档用法是基于 CIS 分级的方案之一,不是规则,保留)。

12. **第 4b 段(L1 状态层)** — `state_daily` 10-06 上线(T-048,S-494)。🟡:资金费只有 HL 09-05 起、持仓量 09-27 起,
    之前为 None(不拼别的场所);regime 只有 2025-05-03 起。消费者 = 评估层 `rr_matrix_daily`(T-045,10-06 接上,S-496)。
    判活:`select max(d) from state_daily where feature = 'mom_20'` = 昨天。

13. **第 2 段(测量·CIS)** — 10-11 起正式 CIS = 统一标准日终序列(Jazz 批准,T-080 / S-533,`docs/CIS_STANDARD.md` §8)。
    `cis_official_daily` 每天 UTC 收盘后一批、只追加(触发器拒绝改删);`/api/v1/cis/universe`、`/agent/cis`、MCP 默认叠加正式值,
    实时引擎值挪进 `intraday`。🟡 的原因:首日发布待验;以下仍读实时(前向记录从实时起步,换输入 = 换版本,另定):
    `compute_current_band`、`/api/v1/cis/conviction` + `conviction_verdicts_daily`、纸面再平衡、`crowd_clock`、`grade-changes`。
    判活:`select max(d) from cis_official_daily` = 昨天(UTC 06:00 后)。

14. **第 7c 段(World50 前向账本)** — EW 与 EW×Mom 两条臂 **2026-10-28 收盘开账**(Jazz 10-29「不按日期等」;原定 12-31,S-581 / S-583):09-30 季末权重漂移到开账日作开账持仓,之后与回放逐日相同(测试 `test_mid_quarter_open_equals_the_replay_from_the_open_date`)。证据面 `/api/v1/proof/books` 的 `other_lines` 段已接(T-112)。判活(10-31 之后;循环每天醒,waiting 不算已成 —— 10-29 修,之前会拖到 11-02):`select arm, max(d) from world50_book_nav group by arm` 距今 ≤ 9 天;此前:`select detail->'book'->'preview' from loop_attempt where loop_name = '_world50_history_loop' order by at desc limit 1` 有成分数。

15. **第 7d 段(龙头腿 / 灵活组合前向账本)** — 与 World50 账本同日开账(Jazz 10-16)。🟡 只因还没开账:此前 fwd_books 段只在循环 detail 里预演龙头腿的选择。判活(2027-01-02 之后):`select book, arm, max(d) from forward_book_nav group by 1, 2` 距今 ≤ 9 天。

16. **第 7e 段(③ Tom 仓位管理)** — S-596(Jazz 10-16「赢时扩大、错时少伤」):BTC / ETH 2015–2026 回放点估计都高于持有、回撤更浅,ETH 判据全过、BTC 差一点;放到 ① 上前向记。🟡 的原因只是前向刚开始。判活:`select max(d) from multiplier_daily where arm = 'tom_pd13_replay'` = 昨天;前向臂 `tom_pd13` 10-17 起有行。灵活组合按回撤档位(S-604,Jazz 10-18)= book `flex_x1v`:T25(加密 ① X1V 30% / ACWI 30% / 黄金 20% / 现金 20%,执行器跑稳前用这一档)、T35、H_T25 对照,同一循环写。交易层判活:`select arm, max(d) from forward_book_nav where book = 'tom_trader' group by arm` = 昨天(搭 ③ 的每小时循环写,已写到昨天就只查一次;周更循环 fwd_books 段也会补)。

17. **第 7f 段(执行·X1V 现货)** — T-122 / T-015 / TRADE_PATH §5,Jazz 10-18「执行期提前」。10-19 T-015 到位(东京 Vultr 主机 + HL API 钱包,私钥只在主机 `/etc/cometcloud/executor.env`),主机执行器接上:计划在 Railway 算、主机读真实余额自己签名;意图先于订单落盘,每个意图恰好一个结果;盘中灾难止损只用缓存的止损线,Railway 掉线也能止。🟡 的原因:默认 `dry_run`(不读私钥、不下单),要空跑 2 天人工核对订单,再由 Jazz 改 `live` 上 3,000U;X1V 当前在 BTC / ETH 上都是 0,多数日子没有订单。判活:`select at, outcome, detail->>'kind', detail->>'mode' from loop_attempt where loop_name = 'executor_host' order by at desc limit 5`(每小时一条 heartbeat;每天一条 cycle);Railway 纸面空跑仍是 `_executor_dry_run_loop`。
18. **第 7g 段(交易层 v2·凸性单票,纸面)** — Jazz 10-19 / 10-20「大赢小输、抓爆发、不用平庸思维验证」;台账 S-618 → S-627,规格 docs/TRADING_LAYER_V2.md。内核是 Postgres 函数 `r_tickets_scan`,回放与前向同一个(2024 年与研究 SQL 逐笔一致 266 张 / 267.68R)。🟡 的原因:10-20 才开始前向;热度上限与每票风险 f(S-621,B 道 T-141)、被甩下再上车(T-140)、叙事加权(S-626)都还没定;执行:10-21 起东京主机按单票计划在 HL 永续上**空跑**(交易所减仓止损触发单 + 主机后备止损、同时最多 10 张、每票风险 0.5%;TRADE_PATH §3d),第一张票空跑与回放对上之后 Jazz 切 live;资金费记账仍未做。判活:`select last_d, last_run_at from r_tickets_state`(≥ 前天)与 `select at, outcome, reason from loop_attempt where loop_name = '_r_tickets_paper_loop' order by at desc limit 5`。
19. **第 1b 段(测量·注意力,外部)** — Jazz 10-20「找 KOL 的,先做着」,Sharpe / Santiment 的 key 放在 Railway。🟡 的原因:10-20 才开始入库;**Santiment 免费档不含最近 30 天,所以它只能用于历史检验(台账 S-628 K 臂),不能接进任何实时决策**;Sharpe 代币快照没有历史,前向臂(S-629)要等快照攒够 —— **12-09 起这条腿暂停**(供应方改会员制,Jazz 定先不买;`social_ingest.SHARPE_PAUSED`),前向臂停在 11-20 的 32 张快照。两条检验出结果之前,这段数据不进 CIS、不进任何账本。判活:`select metric, max(d) from social_daily group by metric`(≈ 今天 − 31 天)、`select max(snap_d) from sharpe_mindshare_snap`(暂停中 = 2026-11-20)、`select at, outcome, reason from loop_attempt where loop_name = '_social_ingest_loop' order by at desc limit 3`。
20. **第 7i 段(④ 套息·HL 资金费纸面账)** — S-733 ✅(Jazz 11-05「6. ok」):判据过了只意味着开纸面臂。🟡 的原因:`hl_funding_hourly` 11-05 才开始回填(2023-05 起,每轮最多 400 页,约 4 小时补完),回填到昨天之前 `_carry_hl_loop` 会 refused;前向收益从 11-06 起。动钱另立预注册、由 Jazz 定。
21. **第 7j 段(组合·状态取长处,纸面)** — Jazz 11-15「策略不需要全局高效,在特定矢量下 2–3 个月适用跑出超额就可以」→「向前开始了」。研究 S-869 → S-877、盲复算 T-405(1.953 对 1.945);前向规则 S-890 先登记后写代码。🟡 的原因:开账第一周;26 条里 9 条只有研究回测或等 T-406,当天按不可持有记(同研究里不足 60 个观测),主臂开账那天(线下 · 主流领 = 只有 R6)是现金。内核与 `docs/research/s869_strategy_state.py` 的 `walk` 在同一份输入上逐日相同(测试)。
22. **第 8a 段(形态的前向记分)** — Jazz 11-15「很多周期性的机会都没有落实」。形态登记表第六样「前向」之前只有 11-14 手写的一次;机器每天判、触发就记,才是没挑过的样本。🟡 的原因:刚上线;形态 #2 早段只有 5 组、按 S-891 规则不进 v1;形态 #3(风格指数)台账还没有这类变量。
23. **第 7k 段(敞口·状态,R6 三态敞口 + 闸门关时空大盘,纸面)** — T-406(Jazz 11-15「向前建」):两条**只有研究回测**的策略(S-823 三态敞口 R6 / S-819 闸门关时空大盘 s = 0.15 / 0.30)搬成生产纯函数,每天记一行。核 `src/data/signals/state_arms.py`(纯函数、参数写死、不读库),写端 `forward_books.run_state_arms`(整段重算、只写起算日之后还没写的天、写过的不改),挂在 ③ 每小时循环里(`multiplier.build_rows`,与 `run_tom_trader` 同一处、单独 try —— 它失败不影响 ③ 与 tom)。与研究逐日相同:夹具 `tests/fixtures/state_arms_fixture.json` 取 T-392 导出的 `s869_extra_panel_a.csv` 同段(152 天),生产核重算逐日差 ≤ 1e-9;闸门与研究 `t310_slots.load_gate` 在 2484 个重叠日逐日相同(0 处不一致)。🟡 的原因:11-16 收盘才开账 —— 头两行(11-16 的种子行 nav=1.0、11-17 的第一行收益)写在那次 cutoff > 起算日的运行里(11-18 UTC 起);输入(收盘 `asset_mcap_daily` / 资金费 `funding_history` / 闸门 `style_index_pit_daily`)当日齐备,缺哪样就在 detail 的 notes 里点名。判活:`select arm, min(d), max(d), count(*) from forward_book_nav where book = 'state_arms' group by arm`(max = 昨天)。
24. **第 7x 段(Project X,放开波动的并行前向账)** — Jazz 11-30:「我们开发的系统和策略,还有规则不因为我们现在小而改变。但我们可以把我们放开波动的 version 称作 project x」。生产规则一条不改;Project X 是另一本前向账(book = `project_x`),写端 `forward_books.run_project_x` 与 `run_tom_trader` 共用 `_trend_book`(整段重算、只追加起算日之后还没写的天、写过的不改),挂在 ③ 每小时循环 `multiplier.run_once`(单独 try,失败不影响 ③ 与 tom)。臂 PX_CORE_X1 = CORE_X1V 去掉波动率缩放(S-946 按登记不过 ⇒ 这是 ⓪ 的下注,不是检验通过)。Jazz 11-30「按顺序两个都加了」⇒ 同一入口再挂 `project_x.run_extra`(在 `run_project_x` 里单独 try):PX_T25_X1 = 多资产固定 T25、不按波动倒数配,加密腿读本账的 PX_CORE_X1 行,股 / 金腿与生产 flex 同源(`_flex_tradfi_legs`);PX_Z0 = Jazz 的 ⓪ 波段票(`Z0_TICKETS`,第一张 PX-Z0-20261130-SEMI:SEMI13 等权、11-30 收盘进场、认错线 −8%、目标 +20%、10 个交易日、风险 5% ⇒ 名义 62.5%),篮子收盘碰线即平,平仓后不再触发重取。不动钱,真钱要 Jazz 签。🟡 的原因:11-30 收盘才开账(③ 循环的 cutoff = 昨天 ⇒ 第一行 12-02 UTC)。判活:`select arm, min(d), max(d), count(*) from forward_book_nav where book = 'project_x' group by arm`(max = 昨天;对照 tom_trader 的 CORE_X1V 同期)。
25. **第 7y 段(③ 默认,纸面)** — Jazz 11-30:「在我没有主观选择前,按照 cis select,现在 x1v 不满足的话,我们就回去做」「好的」。S-949:X1V 对 11-13 逐条不合格;按标准写的 D1 清单回本 512 对 746 天。写端 `cis_default.run_cis_default`(只追加、写过不改,自 2026-11-30 收盘)。**12-01 第一行写出来之前改了配比**:原写固定 T25,把系统的 RBv2 配比拿掉了(Jazz 12-01「按照我们的系统和矢量配比不可能这么差」;同一条加密腿 2025-01 → 2026-11 固定 T25 比 RBv2 差约 11 个点)⇒ 改成生产 RB_T25 的 `rb_weights`,臂名改为 RB_*,并补 RB_CORE_CHK(S-950:默认的证据指向持有 ①)。清单 = S-928 D1 逐字同式(`tests/test_cis_default.py` 钉住)。🟡 的原因:11-30 收盘才开账;**真钱 T25 的加密腿仍由 X1V 决定在场**,切换要 Jazz 单独签。判活:`select arm, min(d), max(d), count(*) from forward_book_nav where book = 'cis_default' group by arm`;③ 循环 detail 的 `tom_trader.cis_default.checklist`。
26. **第 4c 段(状态·相似态概率)** — 整体交易升级第 2 步(Jazz 12-03)。S-962 预注册的校准没过(10 格没有一格区间下界 > 0;T-471 复核同意),按预注册 `CALIBRATION = failed`:`state_prob_daily` 照写、只作描述,风险台不读;不换键、不调 K 重跑。🟡 的原因:描述在写、但对涨跌方向没有信息(T-471:未收缩的条件频率 10 / 10 格劣于无条件),风险台不读;下一版换问题(对 pod 在场 / 大小有没有用),另行预注册。
27. **第 7z 段(组合·交易决策记录)** — 整体交易升级第 1、3 步(Jazz 12-03)。`decision_day` / `decision_pods_daily` 每天一份、只记录不下单;🟡 的原因:12-03 刚上线;第 3 步的 pod 规格与止损检查从 12-03 那份记录起有值(S-963),**风险台第 4 步才读止损 —— 今天到线只记不动**;18 本 paper 书里只有 4 本读到因(CIS 倾斜、小股东待遇、资金费套息、代币化主题),11 本只读反射 = ① 的执行细节;真钱腿逐行写明仍由 X1V / RBv2 / R-v2 规则定 —— 第 5 步把钱交给风险台要 Jazz 签。
28. **第 7w 段(组合·中心风险台 L3)** — 整体交易升级第 4 步(Jazz 12-03「好的继续开发」;「套息……bear market 我认为是可以的」)。🟡 的原因:l3-v4 12-03 才上;按状态 × 证据分单本预算没做(S-962 状态概率没过校准,能用的状态只有 ⓪ 与红旗,它们管敞口);执行 pod 仍按前向超额准入(回本时间要更长的前向);现金袖只在敞口 < 1 时生效,今天敞口 1.0;真钱仍由规则定,切到风险台是第 5 步、要 Jazz 签。
29. **第 7v 段(组合·对外基准与归因链)** — Jazz 12-04「我们做一个等权指数来做 benchmark 的,实际交易因为有流动性和 infra 限制的问题」。🟡 的原因:12-04 才上;可执行核心今天只有 BTC / ETH(执行器的现货名单),扩场所后另起新臂;真钱是整个多资产账户,对加密等权基准的差里包含配比;真钱 12-03 那天日收益 +202%(当天入金后 USDC 在没有可见持仓的情况下逐小时变动,待 Jazz 核)⇒ 含那天的窗口不比。
30. **第 10a 段(门外·客户门户)** — Jazz 12-07「客户登录页 + 客户定制 dashboard」(三个选择:邮箱验证码 + 可绑钱包 / 先潜在客户 / 我们按委托配置)。🟡 的原因:**代码已通,发信未通** —— Supabase Auth 默认发件只投给项目团队成员;给外部客户发码要 Jazz 在控制台配自定义 SMTP,并把 Magic Link 模板改成只放 `{{ .Token }}`(不放链接:机构邮箱的安全网关会预先打开链接,把码作废)。判活:`client_events` 里出现第一条 `code_sent` 与 `login_ok`;看板本身不另算数,读的是 `/api/v1/today` 与证据面,那两条通它就通。资本账户模块要等有认购 / 份额数据,之前写「尚未开立」。

31. **第 4d 段(状态·跳档)** — 12-06 复盘的对抗视角:三天 −28% 里四个天气标签输出常数,`cycle_vector` 的 shift 为周期拐点设计、结构上慢。这一段补上快的一层(S-974,预注册写于算任何一天之前)。🟡 的原因:12-07 刚上线;登记的设计质量回看(段起点 ±5 天内亮的比例、剧烈天数占比)与 S-974b「因先动」的检验等首轮回填之后按登记跑一次(只是设计数据),2027-06-30 用前向段再判一次才算证据。在那之前它只是 ⓪ 案卷里的一段读数。

32. **第 10b 段(门内·② 挑选力看板)** — S-977 是撞见的:对 BTC 量的命中率跟着「山寨整体对 BTC」涨落(9 月 73%、10 月 30%),拿同日等权面板当尺,CIS 综合分 10–11 月已发布段倒挂。这一段让它每天自己量出来,不再靠撞见。🟡 的原因:12-08 刚上线;已发布的结算日只有 ~29 天、一个 regime,窗口里的天彼此重叠(30 天窗),读数是描述不是判决 —— 判决由预注册(S-977 两臂,2027-03-04 后读)与 lane 的检验(T-482 / T-483)给。转绿的条件:跑满 60 个已结算日,且至少有一次 regime 换档落在窗口里。

33. **第 10e 段(门内·重启的代价)** — S-981 给每轮循环记了耗时之后的第一份读数:一次重启 126 条循环合计 4,282 秒,前 14 条占 75%,12-09 一天部署 17 次。这些活多数是每天 / 每 6 小时一轮的,开机那一轮算的是几个小时前同一批输入。🟡 的原因:**只量不改** —— 「上一次成功晚于该跑的时刻、且代码没变 ⇒ 白跑」里,「代码没变」靠静态 import 闭包判,管不到动态加载与运行时读的数据文件;判错的后果是修了不生效。先攒几天回执(每次开机一行:哪几条白跑、合计多少秒、有没有一次是判错的),再决定要不要让循环真的跳过。

---

## §6 这份文件自己的防腐

**一条描述状态的注释,如果没有任何东西会在状态改变时改它,它就是一颗延时错误。**

实测:仓库里 10 个文件、12 行注释在断言 `signal_outcomes` 死了 80/122/123/125 天。
每一条在写下时都是真的。今天全部是假的。它们今天把我误导到了一个不存在的 P0 上。

所以 §2 的两张表由 `tests/test_spine_is_current.py` 校验:

- 「已退役」栏里的每个名字,在 `src/` 里必须**零命中**(注释和本文件除外)
- 「唯一活实现」栏里的每个名字,在 `src/` 里必须**至少一个消费者**
- 🟢 标记的段,**不允许**零消费者

**这份文件写错会让 preflight 红。** 它因此不能变成散文。
