# 验收入口

写给来验收的 agent。先按 `CLAUDE.md` 的顺序读(设计内核 → 决定 → `MEMORY.md` → `PROJECT_STATE.md`),再用这一页。
这一页只回答三件事:**怎么量、我们声称什么与不声称什么、现在已知哪里是红的。** 继承来的结论都是假设 —— 包括这一页。

## 一、三层检查

**第一层 · 不要任何凭证(一条命令):**

```bash
python3 scripts/acceptance_check.py
```

14 项,每项给量到的数;读不到的记 FAIL,不记通过。它只说明**公开面是通的**:线上在答且两条入口同一个构建、正式分是最近的日线、
信号用语只有五档、前向记录的锚在走、NAV 链没有断点、资产向量与状态向量的形状与声明一致、读库入口不认匿名。
判断是纯函数(`tests/test_acceptance_check.py`:每坏一处,正好是管那一处的那一项 FAIL)。

**第二层 · 要 Supabase 只读(系统自己的记录说不说真话):**

**一次调用(12-11 起):** `select public.system_health();` —— 一份 jsonb:每条循环最近一次的结果(非 ok 的带原因)、三个价源最后一天与那天的标的数、产品记录的最新日期、前向结算(到期未结的人工 / 机器命题、7 天内结算条数、资产流预测的结算)、推送、从没有值的列、读库入口 24 小时的读。只给服务端(匿名与登录用户都调不了),Supabase MCP 可以直接调。下面三条 SQL 是它的拆开版,留着对照。

```sql
-- 每条循环最近一次的结果:ok / refused / error 各是谁、为什么
with last as (select distinct on (loop_name) loop_name, outcome, at, left(coalesce(reason,''),160) reason
              from loop_attempt where at > now() - interval '3 days' order by loop_name, at desc)
select outcome, count(*) n, string_agg(loop_name || coalesce(' — ' || nullif(reason,''), ''), ' | ' order by loop_name) from last group by outcome;

-- 价格源:每个源最后一天、那天有多少个标的(只看 max(trade_date) 会被骗)
select source, max(trade_date) last_d,
       count(distinct symbol) filter (where trade_date = (select max(trade_date) from ohlcv_daily o2 where o2.source = o.source)) n_last
from ohlcv_daily o where trade_date >= current_date - 30 group by source;

-- 产品记录(事件时钟)与前向台账
select 'cis_official_daily' t, max(d)::text v from cis_official_daily
union all select 'forward_anchor_daily', max(d)::text from forward_anchor_daily
union all select 'allocation_nav_daily', max(d)::text from allocation_nav_daily
union all select 'market_state_vectors', max(d)::text from market_state_vectors
union all select 'exposure_decision_daily (posted)', max(d) filter (where posted_at is not null)::text from exposure_decision_daily
union all select 'scenario_ledger authors', count(distinct author)::text from scenario_ledger
union all select 'data_access_log rows', count(*)::text from data_access_log;
```

**refused 不等于坏**:它是一条循环在正确地拒绝写坏数据,原因写在 `reason` 里。error 才是出错。

**一个不看代码的问法(S-1005 就是这样找到的):** 库里哪些列从来没有过一个值 ——

```sql
select s.tablename, s.attname, c.reltuples::bigint n from pg_stats s join pg_class c on c.relname = s.tablename and c.relkind = 'r'
where s.schemaname = 'public' and s.null_frac = 1 and c.reltuples >= 30 order by n desc;
```

**第三层 · 仓库里(说了的能不能复算):**
- 门:`bash scripts/preflight.sh`(唯一的生产闸;只动状态文档走 `python3 scripts/docs_gate.py --run`)。
- 部署:`python3 scripts/deploy_switch.py --last` —— 每次切换自己量丢了几个请求。
- 研究结论:台账 `REFUTATION_LEDGER.md`(私有,只追加;**grep,别整本读**)。任取一条带数字的结论,找它的脚本重跑。
  例:`python3 docs/research/s1003_readout.py --selftest`,再 `--fetch /tmp/s1003 && --run /tmp/s1003`,与 `docs/research/s1003_results.json` 对。

## 二、声称什么,不声称什么

**声称(都应当能被上面三层推翻):**
- 每天的记录是当天的、按时点的:正式分一天一个;前向记录的锚冻结后不改;NAV 链逐日相接。
- 循环的记录说真话:做成了是 ok,拒绝是 refused 并带原因,出错是 error。
- 一次部署不丢请求;同一个提交构建出同一套依赖。
- 对外的信号用语只有五档,没有买卖用语。

**不声称:**
- 没有任何一条策略被声称「能赚钱」。每条结论有罪推定,前向记录在攒。
- 状态向量与融合场的近邻**没有可测的方向信息**,波动信息少于一条尾随波动的回归(S-1001 / S-1003 / T-488);每日贴文 12-11 起不再印近邻基率。
- CIS 的五个分项**没有一个**过了预注册的挑选力判据(T-483;判语口径的返工在 T-487)。
- 真钱记录从 2026-11-30 起算,此前是试运行,不计。

## 三、现在已知是红的或开着的(2026-12-12 更新)

| 项 | 状态 | 在谁手里 |
|---|---|---|
| ③ 每日贴文与新闻推送 12-02 起没发出去(S-1004) | **已恢复**:12-11 群认回来,12:56 UTC 补发了 12-10 的决定,13:07 新闻推送恢复;找群失败现在记 error 并写明看到了什么 | — |
| 12-02 → 12-09 没发的八条决定 | 不补发,除非 Jazz 定 | Jazz |
| 匿名读库 | **已关**(12-12 17:2x UTC,Jazz 定;台账 S-1008):策略、表 / 视图 / 物化视图权限、函数执行权全部收回。验:`select public.system_health()->'anon_exposure'` 应当 0 / 0 / 0;`set local role anon; select 1 from ohlcv_daily` 应当 permission denied;`read_posture` 循环每天对一次 | — |
| 状态向量:12-11 那行稳定币与未平仓两维是空的(12-12 验收第一层唯一的 FAIL)| 成因:循环开机后跑一次、之后隔 24 小时,那一轮早于两个源落库。修复:最后一天的源没到就先不写那天、1 小时后再算(`trailing_gaps`);部署后重算即补上 | Seth |
| 状态向量:资金费两维 12-11 起进表(Jazz 定);`stability_OS` 仍按住(没有源) | 最新一行 21 维;资金费离散的 z 最大 13.84,表里**没截尾**;历史行在两轮重算之间只在未平仓那一维的末位上变(5 位小数的指纹不变,台账 S-1000 补注 8) | Seth |
| 日内 regime 两个出处不一致,每周期一条 ERROR | 已提给引擎一侧(SYNC §Seth-1210c) | Minimax |
| T-487 / T-426 / T-425(lane-b)、T-482(lane-a) | 开着 | lane |
| T-485(lane-a) | **已合并、卡 done**(12-12 `48b4b009`):数 12-11 SQL 独立重算一致,七处报告更正逐条在;分支上 12-09 写的情景没入账(现在入账会带着旧概率登记在几乎已成立的价位上) | — |
| T-370 实盘开关 | **已开**(12-12 07:37 UTC,心跳 `short_mode: live`)。还没有空票:12-06 签的 short 到 12-20 到期,BTC / ETH 收盘在 20 日低点上方 9%,未触发;第一张触发后核发件箱与止损单再结卡 | Seth(核) |
| 客户门户的登录邮件 | 缺 SMTP key | Jazz |
| 10-21 Railway 入侵后的变量轮换没做完(OPEN RISKS 第 1 条)—— `TELEGRAM_BOT_TOKEN` 也在其中,且 12-10 之前出现在 Railway 日志里 | 按 `docs/RAILWAY_ROTATION_RUNBOOK.md` 一次换完;密钥只经 Jazz | Jazz(换)· Seth(验) |
| 看板(12-11 清点后):in_review 0、claimed 0;blocked 4 张各写明等谁(T-456 等 lane-a 的实测、T-426 / T-370 / T-094 等 Jazz);T-489 是 Seth 欠 S-948 / S-949 的四条更正 | 清点前有 4 张「在评审」等了 11 – 19 天而没有人在评审、8 张 claimed 26 – 65 天没动(台账 S-1005) | 见各卡 |
| **18 个从来没有过值的列**(12-12 起实查:统计只挑候选,每列再 `exists` 查一次 —— 之前只看 pg_stats,统计过期时把已经有值的列也算进去,例如资产流预测已结算 35 行的 x30) | 逐列分好了:**按设计为空 3**(`hl_book_daily.jev_error` 只在出错时写 —— 空 = 没出过错;`entities.lead_score` 维度未定义,写者显式记「未测」;`conviction_verdicts_daily.season` 等 Minimax 第二阶段)· **写者传了空 4**(`asset_embeddings_history.vec`、`decision_pods_daily.cycle`、`execution_quality_daily.mean_opportunity_bps`、`rr_matrix_daily.turnover` —— 换手要持仓历史,调用点没传)· **源不给 / 已停 2**(`sharpe_mindshare_snap.delta7d` 源不给这个字段、Sharpe 12-09 已停;`trending_log.twitter_followers`)· **归引擎一侧 3**(`trade_results.data_tier`、`signal_journal` 两列)· **旧结构 6**(`treasury_entities` 五列:写者只带 id / 名字,国家与代码在当日快照表里;`nav_exceptions.symbol` 只在单币例外时写,73 行都是整本的例外)。没有一列是「该有、断了」 | Seth;删列等 Jazz |
| ① 每天往 `nav_exceptions` 记一条「场馆取不到、沿用挂牌」(12-03 起每天一条,共 87 条) | 是假的:一小时内取到的挂牌被标成和「取不到」同一个词。已修:那种叫 `cache`,只有真取不到才记 | — |
| 人工命题到期未结 100 条 | 12-12 清点:**26 条是非题登记成 between 0 1,不管发生什么都记命中**(0 条已结,进校准前拦下)—— 全部作废,登记时从此拒绝;2 条文字「不少于 649」登记成 > 649,作废;Seth 交了第一份结算(8 条,只交库里点时读出的观测值 + SQL)。12-12 10:39 入账(第一次跑通结算 + 作废两条路):8 条结了(6 中 2 不中)、28 行作废标记 ⇒ **到期未结 79**;其余由三条 lane 的交叉复核每轮各结 ≤ 10 条 | lane |
| 公开记录能不能**不经我们**核 | 能:`/chain` 在访问者自己的浏览器里逐天取原样字节、重算 SHA-256(12-12 实测 65 / 65 天对上);第一层第 14 项对最新一天做同一件事;时间对比特币核用 `ots verify` | — |
| 资产流预测到期不结算(S-1005) | 修复已上线 `3e11a620`:整行写回、写不进去记 error | — |
| `_ai_briefing_loop` refused | 模型输出不合规时退回模板 —— 是设计 | — |
| 9 条冻结账 refused | 2026-10-20 冻结,历史保留 —— 是设计 | — |

## 四、怎么判

第一层全 PASS 只是入场。要验的是第二层的记录与事实是否一致、第三层说过的数能否复算。
**发现一处「记录说是、事实不是」,就够记一条台账** —— 12-10 / 12-11 两天里我们自己找到五处这种形状(S-1000 / S-1002 / S-1004 / S-1005 与 T-483 的判语),
系统里多半还有。找到它们,就是这次验收的产出。
