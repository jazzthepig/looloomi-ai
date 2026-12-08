# T-484 — S-640 两个读数打架:资金费拥挤倾斜在 S-975 回放里 0.965 分位,放到等权面板这把尺上重建史 −3.35 点

**卡**:T-484(lane-c · Seth 12-08 派活)· **12-25 之前交** · 只解释,不判 S-640。
**本版状态(2026-12-09)**:量法已写死、脚本已就绪、自检 14/14 通过;**长跑未完成 —— 本轮上下文用尽,--run 未启动,页内没有任何读数**。
产物路径 `/Volumes/CometCloudAI/cometcloud-local/research/t484/`(`run.log` / `t484_run.json`),最终 JSON 由 `--merge` 落到本目录。

---

## 1. 问题 0(先于任何读数)

- **0a 落在哪一层**:② —— 面板内倾斜。名册里 S-640 的 fund_a1_u 是「② 的候选」,账还没进名册;本卡不加仓、不改任何生产表,只加一把对齐用的尺。
- **0b 读因还是反射**:资金费拥挤是**因**(杠杆多空的边际成本、每 8 小时的持仓代价);价格与资金费水平是它的反射。这里量的是「拥挤能不能挑」,不是「价格会不会涨」。
- **0c 是不是传统资管的老路**:不是。没有资产类别分桶、没有风险平价、没有门控加杠杆、没有回测挑规则机器。八格是一张固定的读数表,判据写死在跑之前,跑完不改。

## 2. 两个读数到底在量什么

| | S-975(台账结果段,12-08 02:25) | S-977 补注 3(12-08 22:15) |
|---|---|---|
| 量 | fund_a1_u 回放对 ① 的**总收益差** | −7 日均资金费**三分位顶 − 底**对同日等权面板的 30 天超额 |
| 读数 | +15.50%,对随机倾斜 **0.965 分位**(p50 −4.69% / p95 +10.80%) | 重建史 46 窗 **−3.35 点**(正的窗 43%) |
| 周期 | 周调仓(206 个再平衡日) | 每 30 天一个截面(46 窗) |
| 宇宙 | cap_a1_u 名单(24 名) | CIS 加密 25 名 |
| 权重 | cap 底 × exp(0.5·z) 倾斜,BTC/ETH 钉住,run_nav 计 10bps 成本 | 等权三分位,对面板量 |
| 尺 | 时间序列组合 vs ① | 截面排序差 vs 等权面板 |

两者的**信号方向其实一致**(都指向「资金费高 / 拥挤的那一档跑输」);打架的是**参照物与形状**:一个是组合的时间序列超额(带底仓 beta、带成本),一个是截面的排序差(等权、无 beta)。符号相反不必等于经济结论相反 —— 但在判读之前必须用同一把尺逐个开关验一遍。

## 3. 三开关 × 八格(写死在跑任何一次之前)

- **周期 P**:`7`(周一截面,看 7 天前向) | `30`(每 30 天一个不重叠截面,看 30 天前向)
- **宇宙 U**:`cap_a1_u`(24 名,`core_cap.panel_universe`) | `cis25`(S-977 的 25 名,`cis_standard_outcomes` 加密重建名,探查实测)
- **权重 W**:`tilt`(cap 底上 exp(0.5·z) 倾斜 + BTC/ETH 钉住,生产 S-640 口径) | `tercile`(等权三分位顶 − 底,S-977 口径)

八格用**同一段数据(2023-01 → 2026-11)同一把尺**(`ohlcv_daily_canonical` 收盘)逐格给:超额均值(点)、正的期数占比、**固定置换本底分位(200 次)**。
固定置换 = 每次抽样给每个名字一个随机键,同一组键用在所有截面日上(保留信号的持续性,只切断「信号 ↔ 自己的收益」)—— 这是 S-975 补注里说的 v2 修法;S-975 的 v1(逐日打乱)只用于端点复现。

## 4. 两个端点(各自原口径复现;对不上先查为什么,不往下做)

- **端点 A(S-975)**:生产 `cis_tilt.random_tilt_null`(mode="fund",binance_hist 面板 + ① 底 + run_nav 成本),2023-01-02 → 2026-12-07,种子 976,n=200 ⇒ 期望 `pct_vs_random` ≈ **0.965**、`actual_excess` ≈ **+0.155**。
- **端点 B(S-977)**:S-977 那把尺(cis_standard_outcomes 加密 reconstructed 行,x = `a_ret − panel_fwd_30d`,连续分 ⇒ 三分位顶 − 底,MIN_NAMES=9),每 30 天一个截面 ⇒ 期望 **46 窗、均值 ≈ −3.35 点、正的窗 ≈ 43%**。

端点 B 的量法抄自 Seth 本地**尚未入库**的 `src/data/evaluation/selection_board.py`(12-08;连带 `migrations/2026-12-08_selection_board.sql`、`tests/test_selection_board.py` 都还是 `??`),常数一致(MIN_NAMES=9 / N_NULL=200 / SEED=977)。它进 main 后,本脚本应改成 import,而不是留两份。

## 5. 不许重写的部分(已守住)

- 资金费只经生产 `src/data/signals/cis_tilt.py`:`fund_means` / `funding_z` / `pinned_tilt` / `random_tilt_null`,一个函数都没重写。
- 分位只用 `src/data/evaluation/apparatus.py` 的 `percentile_of`(中秩);零分布是自己按「固定置换」抽的,没有另起炉灶写零分布/盈亏。
- 底仓用生产 `core_cap.capped_weights`;市值用生产 `core_cap._mcap_prev`(d−1 市值、ffill 2 天、shift 1)。
- 不写任何生产表;不改 `src/`。

## 6. 自检(`--selftest`,14/14)

section_days 的三种口径(7 天 = 起点 + 周一;30 天间隔 30 天;只在有价的日子上取)· 三分位顶 − 底与手算一致 · `funding_z` 取负且与 `cis_z` 同标准差 · `pinned_tilt` 钉住 BTC/ETH、总和不变、高 z 多配 · `cap_base` 与 `capped_weights` 同值 · `cell_series` 产出一格 · `percentile_of` 中秩 · 固定置换保持多重集合。

## 7. 下一轮要跑的(脚本已就绪)

```
python3 docs/research/t484_fund_tilt_reconcile.py --run     # 读库 → 八格 + 两端点;落 /Volumes/.../research/t484/t484_run.json
python3 docs/research/t484_fund_tilt_reconcile.py --merge   # → docs/research/T-484_fund_tilt_reconcile_results.json
```

跑完要补的:① 端点 A 的 `pct_vs_random` 与端点 B 的均值/正占比(对不上先查原因,不往下做)② 八格表 + 逐格分 regime(2025-05 前 `cis_rebuild_daily.regime`,之后 `regime_daily.regime_db`)③ 「只翻一个开关,谁翻了符号」的那一格 ④ 一句话结论:12-25 判 S-640 时该看哪一格、为什么。

## 8. 前向预期(写在跑之前)

`docs/research/scenarios/lane-c-T-484.json` 四条:12-25 主尺用哪把(0.70)· S-640 前向段方向(0.55)· 大盘 200 日分位(0.55)· 结算地基(0.99)。
