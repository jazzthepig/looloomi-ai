# PROJECT_STATE.md — the living single source of truth

**Last updated:** 2026-12-12 18:05 UTC (Seth · 高维线 —— **Railway 的存活探针生效了;顺着这次部署的线上日志读出六个断口,这一批全修(台账 S-989 补注 1、S-990 – S-995)。** **12-11:周末验收(Jazz)。** 今天的清单(按先后):每日贴文恢复并且不再静默(S-1004)→ 验收体检单(循环 / 记录 / 前向臂 / 公开面,每项给量出来的数)→ 关匿名读(等看到 lane 的读走新入口)→ T-487 / T-485 复核 → 这份文件瘦身。**12-10 那十三处修复的原文在 PROJECT_STATE_LOG「2026-12-10 头部 ①–⑬」。** ⑯ **12-11 早上量到的:**循环 26 小时内 132 ok / 14 refused / 0 error(refused = 9 条冻结账 + AI 简报不合规退模板 + 4 条在等 12-10 的收盘);对照臂第一天按登记写出(四个作者各 6 条,S-1001 补注 2);lane token 生效(四个读者各读通一次,之后还没有 lane 的真实读);T-488 已合并(融合场与 24 维表同一幅图:波动有、方向测不出)。**③ 的每日贴文与新闻推送已恢复(S-1004):**12-11 Jazz 在群里发 /start 后,12:56 UTC 补发了 12-10 的决定,13:07 新闻推送恢复(12-02 之后第一条);群的 id 在缓存里、每次用到续期;找群失败现在记 error 并写明看到了什么(`25dd4515`)。12-02 → 12-09 八条没补发(Jazz 定)。**Railway 日志里有过 bot token**(12-10 07:11 之前的 httpx 请求日志)—— 建议找时间换 token,不急。 ⑰ **验收入口(周末由别的 agent 验):**`docs/ACCEPTANCE.md` + `python3 scripts/acceptance_check.py`(只问公开接口,13 项,12-11 07:5x 全过)。三层:公开面 / 系统自己的记录(SQL)/ 仓库里能不能复算;声称什么、不声称什么、已知红项与在谁手里都在那一页。 ⑱ **通观一遍(S-1005):**不看代码、只问「库里哪些列从来没有过值」—— 25 个,分在 17 张表。其中一个是今天才到期就坏的:**资产流预测的结算**(第一批 35 行今天满 31 天,结果都在,结算 0;只带主键去 upsert 被非空约束整批拒,循环记 ok)—— 已修上线 `3e11a620`。其余 24 列待逐条定(向量历史的 `vec`、因快照里的 CIS 三列、十来个声明了没人写的)。结算线上已验:11-09 那一周 35 / 35 已结。**看板已清点:**in_review 0、claimed 0;blocked 4 张各写明等谁(T-456 等 lane-a 实测,已叫醒;T-426 / T-370 / T-094 等 Jazz);T-458 结给 lane-c,欠的四条更正立成 T-489(Seth)。**下一件:**那 24 个空列逐条定;T-489。 ⑲ **Jazz 12-11 定的四件,都落了:**① T-426 兜底**要** —— 卡放回 open 给 lane-b(v2;开关默认关,先量两源差)。② T-370 **开** —— 只差 Jazz 在执行主机上把 `EXECUTOR_SHORT_MODE` 改成 live(真钱开关,只能他做)。③ 资金费两维**进**状态向量 —— 线上 `f77961e1`:最新一行 21 维、2,343 行有资金费;旧近邻臂的尺钉住不动,M / R 带上并换了 `code_ref`;T-094 结卡。注意:资金费离散的 z 最大 13.84,`vec` 里没截尾。④ 贴文不再印近邻基率两句(`60d1386d`),各臂照算照记。 ⑳ **Jazz 外出期间(12-11 10:3x):**T-456 结卡(lane-a 被叫醒 20 分钟交了那个数:读 + 算 40.9 秒);T-485 第二版复核完:三条判据我从结果 JSON 逐段重算、与 lane-a 报的逐位相同(J1 不成立 / J2 成立 / J3 0.75;夹具改动是对的),判 CHANGES 两处小的(J1 中位其实是 7 段;有一段未到期却进了 J2),已叫醒 lane-a,11:23 UTC 还没回 —— **回来后合并**;24 个空列粗分完(台账 S-1005 补注 2),其中「因」的快照里 CIS 三列修了(`3cdf30a7`:两个调用点从来没传参;今天 25 / 25 有值);未平仓那一维在重算之间的变动定了 —— 是末位,不是改历史(S-1000 补注 8)。**T-370:**Jazz 说回来自己改开关。 ㉑ **12-11 下午「补全 + 挖掘」(Jazz:错误当试错,往前走):**补全 —— 叙事快照的 regime(调用点没传,2,664 行全空;`d800c550`)、T-489 四条更正(S-948 / S-949,`1dd4eb9b`;可得日对齐核不了,结果继续标未复核)。挖掘 —— **资产流预测(S-774 R 臂)第一批结算:**11-09 那一周 35 个币,Spearman +0.40,上三分之一 30 天超额 +2.16%、下三分之一 −6.09%;但那一周是 11-26 补写的,不算前向。**前向判据已登记(S-1006):**只数准点周(11-30 起),攒满 12 周(约 2027-02-22)判 IC 均值 > 0 且 NW t ≥ 2、胜动量基线、最低三分之一为负。这是全系统第一个方向对的前向读数,也是 ② 第一个有「因」的候选。门里有一条读真实库的测试会自己抖(S-1005 补注 5),记下没改。 ㉒ **复盘链补了两处断口(12-11 傍晚):**① 人工命题的结算 —— 路 11-12 就修好了(`docs/research/scenarios/settlements/*.json`),但一个结算文件都没有,87 条到期没结;新 skill `scenario-settlement` + 每天的交叉复核顺带结别的 lane 的到期命题(每轮 ≤ 10 条,只交观测值 + 证据;`031e73ec`)。② 周信接上调度者(`37a0a0cd`):每周一 01:00 UTC 后自动生成上一周那封,只存不发;坟场段写「还没补」;不再印近邻基率。**下一步:**体检工具(MCP `get_system_health`,赶周末验收)→ ⓪ 签名入口(Jazz 12-11:在 Claude 里,或 Mac app / 前端都行 —— 建议 Claude 里准备、门户里一个只给 Jazz 的页面上签,见对话)。 ㉓ **长任务(12-11 夜 → 12-12 晨,Jazz 外出):**① **体检一次调用** `select public.system_health();`(只给服务端;验收第二层,`bae242b2`)。② **⓪ 台** `python3 scripts/zero_desk.py`:本机页面,看现行判断与 ⓪ 读数、改草稿、手打状态词确认才签;签法与 `regime_call.py` 相同;Claude 只写草稿 `.zero_desk/draft.json`(skill `zero-desk`;`949707e4`)。③ 三条机器到期未结:BOND 改读 cg_pro 收盘、两条变量不存在的作废。④ 「等上游」在 loop_attempt 里不再记 ok(`72de6d60`)。⑤ **第一封周信已自动生成**(12-06 那周)。🟡 **lane-a 三轮「Prompt is too long」,T-485 卡住**(SYNC §IN-FLIGHT)。 ㉔ **T-370 真单开关已开(12-12 07:37 UTC,Jazz 在东京主机上做的):**心跳读到 `short_mode: live`、未停、代码 069a590b。**还没开出任何空单** —— 12-06 签的 short(BTC / ETH、档位 2、12-20 03:28 UTC 到期)以来空票 0 张:触发要收盘破 20 日收盘低且 7 日资金费 > 0,12-11 收盘两个都在低点上方 9%。第 ③ 步(空跑出票)因此没发生过,第一张真单就是这段下单代码第一次对 HL 下单。卡仍 blocked,等第一张票;触发后核发件箱与止损单再结卡。判活:`select count(*) from j_tickets where side='short'`。 ㉕ **验收前清点(12-12 10:xx,Jazz「加速」;台账 S-1007 ①–⑥):**验收第一层 12/13 → **13/13**(状态向量 12-11 那行缺两维:循环早于两个源落库、要等 24 小时 ⇒ 最后一天源没到就先不写、1 小时后再算,`ada1f699`)。同一轮找出五处「记录说是、事实不是」:① 87 条「场馆取不到」异常全是假的(一小时内的缓存被标成沿用);② 体检的空列靠过期统计(21 → 实查 18,逐列分好、没有一列是该有而断了);③ 「Mac 上两个用 publishable key 读库的非 lane 进程」= 我们自己的门(两条真实数据测试 + 一条路由守卫,只在 preflight 时出现)—— 前者改成读一次落本机;④ 部署切换「掉请求」5 / 20 里 3 次在切换之前、与部署无关;⑤ **26 条人工是非题登记成 between 0 1,不管发生什么都记命中** —— 作废,登记时从此拒绝。另:第一份人工结算(Seth 8 条)+ 2 条登记与文字不符作废 ⇒ 人工到期未结 100 → 约 79。**T-485 合并、卡 done**(`48b4b009`;lane-a 换成「定位命令、大文件只抽字段」的窄任务后两轮收口,上三轮都死在上下文超长)。结算与作废 10:39 入账:到期未结 100 → **79**;循环 134 ok / 13 refused / 0 error;验收第一层 13/13。 ㉖ **夜间收尾(12-12 17:xx → ,Jazz「好的 关掉」「全力收尾」;台账 S-1008):**① **匿名读库关了** —— 125 条匿名读策略删、表 / 视图 / 物化视图 / 83 个函数对 anon / authenticated 的权限全收(只删策略关不住:15 个视图以属主身份读、3 个物化视图没有 RLS、9 个 definer 函数);体检多两节:`anon_exposure`(应为 0/0/0)与 `canonical`(S-361 的后果检查改由这里量,门经新的 `/internal/system-health` 读)。关门后门自己红了两次(门里两处拿 publishable key 读生产库),都修了,`b6e1053b` 上线;验收 13/13。② **库里最大的一块时间**(09-24 起 41%:CIS 重建整读 v_funding_daily 的 OFFSET 深页,456k 次 × 706 ms)⇒ 只读用到的名字 + 按键翻页(`817ae0a4`)。③ 收盘日表的「停了」多容 1 天(每天早上那条假警报,`bfb68196`)。④ 看板清点结了 4 张做完却挂着的卡(T-016 / T-221 / T-231 / T-380,各附读数)。 ⑤ **T1 占位查询把 `+00:00` 拼进查询串**:每小时 400,S-180 的守卫一直在「问不了」分支(`a5676c84`)。⑥ **/chain(Jazz「调研 + 升级、领先市场、要有艺术感」)**:同行(BlackRock BUIDL 经 Chronicle、Neuberger 经 RedStone)的 NAV 透明度靠**第三方签名**;我们每天的前向记录已经进比特币(OpenTimestamps),现在任何访客的浏览器都能自己逐天重算哈希 —— 一天一颗光珠,65 / 65 亮(`dd347a98`,新读口 `/anchors/{d}/canonical` 给被哈希的原样字节、长缓存);站点导航加 Chain;验收第一层加第 14 项(14/14)。 ⑭ **向量库够不够:量了两轮(S-1001 / S-1003,脚本与结果在 `docs/research/s1003_*`;前向臂在线 7a6cc681):**状态向量(24 维那张表)经近邻读出来,**有波动信息、没有可测的方向信息**。309 个互不重叠的周决定日:7 天方向上三把尺(旧尺 / 掩码 / 七组)对基率的 Brier、CRPS 全部跨 0,邻居均值与实际收益的相关 +0.01 / −0.06 / −0.07(±0.13),而埋进去的 0.26 看得见;波动上相关 0.29 / 0.20 / 0.16,都低于一条尾随波动的回归(0.39)。**修尺是减分**(次序 旧尺 > 掩码 > 七组)—— 我原先的第一条建议不成立。没测的:融合场 53 键(下一个,仪器已定标)。新增三个只记不动的台账作者与 7 天命题,第一天已核(⑯)。 ⑮ **T-483 的判语口径跑不出来(S-1002):**lane-a 交叉复核成立 —— 我指定的序列互换本底只在我的一次 SQL 里;判语不变(仓库里两条独立证据都说无一臂过),返工开成 T-487(lane-b)。 **看到了没动:**`get_signals` 12 段共用一个出口,一段抛错整个 500(要隔开);某条循环每轮用 `select=*` 把 `cis_signal_attribution` 整表翻一遍(3 万多行);构建器是 Railpack,`nixpacks.toml` 是死配置;Railway 的配置文件方式 2027-01-01 停用;状态向量的 CIS 五维读的是日内表 `cis_scores` 每天最后一条,不是正式日线;`_market_state_loop` 每次部署都整段重算一遍(7 天 71 次);风格配平的随机组合同意开卡、未开(等风格两张表进读库名单 + token)。 **等 Jazz(12-10 对话里逐条写成了要做什么;新增两件:F 社交分里已经没有数据源的新闻那四成 —— 留着 / 去掉重摊 / 换成自己的新闻库;G 资金费两维进不进状态向量(进的话极端值截不截、近邻臂前向记录从哪天另算);`stability_OS` 接源还是从契约拿掉;H 每日贴文里「近邻基率(跌 / 平 / 涨)」那句 —— 拿掉 / 留着并注明「回放里方向上没有超出基率」/ 换成一句说波动区间的(12-11 已定:拿掉)):**动手两件 —— 跑 `scripts/lane_tokens.py` 并贴值;Supabase 的 SMTP 页粘 Resend API key 点 Save。回一个字五件 —— A `core.hooksPath` 指回 `scripts/githooks` / 留着;B 公开准确率改成读正式序列、对面板量 / 不改;C「C 级 + STRONG OUTPERFORM」页面上加一句解释 / 不加;D T-370 先空跑 / 开;E `HL_SPEC_ADDRESS` 给地址 / 不用。 **更早:** 见 PROJECT_STATE_LOG「2026-12-10 05:50 头部」条。)

## OPEN RISKS  (≤7 · cold-start first screen · every item ships a VERIFY command)

*Why this block is first: measured on 2026-07-30, a cold agent following CLAUDE.md exactly could
not reach S-92 or the still-open security hole — the header was dated older than the incident and
the lessons lived only in a 5,672-line ledger. **Don't transmit memory, transmit verification.**
Contract + failure-path walkthrough: `docs/AMNESIA_PROTOCOL.md`; enforced by
`tests/test_cold_start_contract.py`.*

*2026-10-30 17:20 UTC 整块重写(Seth):旧块 390 行、11 条,逐条按它自己的 VERIFY 核过 —— #0a 面板断线三条判据全过(writer 4 / 当日 210 名 / loop_attempt 1,968 行/天)、
#0c nav_panel 声明按 10-06 兜底撤掉、#0d Supabase key 已收尾、#0b INTERNAL_TOKEN 收敛已落地(d0bdf7ab)、8 月的 0–5 号全部早已关闭或被取代。
原文整块移到 `PROJECT_STATE_LOG.md` `[OPEN RISKS archived 2026-10-30]`,一行没删。下面只有活的。*

1. **🔴 Railway 10-21 入侵后的变量轮换没做完,而真钱已经在跑(10-30 15:44 起)。**
   已换:`GITHUB_TOKEN`(10-22)、Supabase secret(10-22)、CoinGecko key(10-29 脚本)。**没换或不确定:** `INTERNAL_TOKEN`(Mac 推 CIS / ⓪ 开关 / 一键停 —— 收敛 d0bdf7ab 之后轮换**现在是原子的**,
   改 Railway 的值所有端点同一时刻切;同一时刻改 Mac 引擎 env 与仓库根 `.env`)、`EXECUTOR_TOKEN`(主机 10-29 重建时 write_env 问过一次 —— 填的是新值还是旧值只有 Jazz 知道;泄露的后果是能读计划、能伪造执行记录,不能下单)、
   `UPSTASH_REDIS_REST_TOKEN` / `EODHD` / `TELEGRAM_BOT_TOKEN` / 其余(`docs/RAILWAY_ROTATION_RUNBOOK.md` §4 表)。runbook 第 1–4 步一次改完再部署,第 5 步 Seth 验。
   VERIFY: Supabase → Logs 里旧 secret 前缀 0 次;`curl -s https://web-production-0cdf76.up.railway.app/internal/build-state | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d["git_sha_short"], d["last_cis_push"]["age_seconds"])'` 换 INTERNAL_TOKEN 后 30 分钟内 age < 1800;主机 `install.sh` 自检 `plan_http: 200`。
   OWNER: **Jazz(密钥只经他的手)** · Seth(每步之后的验证命令与日志核对)

2. **🟡 真钱第一周:三条新记账线都只有一两行,每条都要在第一个完整日核一次。** **10-31 00:19 UTC 第一天核过:** `live_account_daily` 10-30 行 equity 629.49(USDC 338.11 + SPYX 175.04 + XAUT0 116.34)、nav 0.99817、ret −0.18%、mode unifiedAccount,note 写明两条腿按心跳中间价估;00:08 UTC 第二天的 T25 轮:两条腿偏离 0.8% / 0.6% ≤ 5%、不是再平衡日 ⇒ 0 单(按设计);X1V 0 单;10-31 目标表 gold / equity `executable = true`。
   ① `live_account_daily` 10-30 这行应把 XAUT0 / SPYX 按主机心跳市值计入(`spot_usd` 两个键,`note` 含「HL 中间价」);② `execution_quality_daily` since_inception:t25_legs_live 2 笔、fill_rate 1、滑点 +3.5 bps、费 7 bps(HL 现货 taker 0.07%);
   ③ `portfolio_targets_daily` 10-31 起 gold / equity `executable = true`。11-01 起资本 = 最近快照净值(5da2bfca,P5 已定),加钱当天再平衡;11-02 起最近一天的快照先与 HL 公开余额独立核对(对不上 ⇒ note + Telegram)。记着:HL 现货买单手续费扣基础币 ⇒ 持仓 0.029979 不是 0.03,整仓卖出会留 0.0099 零头(≈ $39)——当前规则不会整仓卖。
   VERIFY: `select d, equity_usd, spot_usd, nav, note from live_account_daily order by d desc limit 2`(note 不该含「对不上」)· `select d, sleeve, capital_usd from portfolio_targets_daily order by d desc limit 4`(capital_usd 应是快照净值,不是 600)· `select sleeve, n_intents, fill_rate, mean_slippage_bps, implementation_shortfall_bps from execution_quality_daily where span = 'since_inception'` · `select d, sleeve, executable from portfolio_targets_daily where d = current_date`。
   OWNER: Seth

3. **🟡 IC 乘数这一层留不留(S-702)。** 更正 10-30 的说法:CIS 的 IC 乘数读 Redis `cis:factor_performance`(纸面平仓喂,372 样本,**活着**),等于 1 是因为没有一个因子过 |r| > 0.10;`cis_regime_fitness` 是一张 0 行、没有读者的表,`_regime_fitness_loop` 每天往里写 0 行(有写入端没消费者)。**11-13 新事实:13:36 UTC 这条循环第一次算出了行(过了 20 个独立日的门槛),写库时 400 —— 它带的 `return_source` 这一列表里没有(`scripts/data_landing_migration.sql` 里有、线上那张表没有)。没修:补上这一列,这张没有读者的表就开始有行;删掉这条循环也行 —— 留不留是同一个决定。**同一批数据:90 天窗口 M / O 的 IC 是负的(18 个独立日,噪声),365 天全是 +0.03~0.12(185 个独立日,t≈1.6);套上去对今天排名的影响:前 10 名 9 个不变、名次相关 0.976。**要 Jazz 定:** 留(365 天 + 门槛 + 显著性)还是关(停循环、删表,CIS v2 本来不靠这层)。
   VERIFY: `select count(*) from cis_regime_fitness`(0);`curl -s .../api/v1/factors/performance | python3 -c 'import sys,json;d=json.load(sys.stdin)["report"];print(len(d["active"]), len(d["candidate_removal"]))'` → 0 活跃。
   OWNER: Jazz(方法论)· Seth(执行)

4. **🟡 `INTERNAL_TOKEN` 的 Mac 副本仍在 `cometcloud-local/.env`(lane 能读到的位置)。** #0d 的尾巴:Mac 引擎的 secret 应搬到 `~/.cometcloud/engine.env`(SYNC #31),搬完再做第 1 条的轮换才不会漏一处(S-371 的「漏改第三份」09-28 发生过)。
   VERIFY: Mac 上 `grep -c INTERNAL_TOKEN /Volumes/CometCloudAI/cometcloud-local/.env` → 0,`test -s ~/.cometcloud/engine.env`。
   OWNER: Minimax(搬)· Jazz(值)· Seth(核)
5. **🟡 ① 的执行场所装不下 $30M(T-082 ④,11-08)。** 全市场成交口径 core_cap 能装 $8.84B;在我们真下单的 Hyperliquid 上:一次扫 ±2% 薄边 $5.8M、
   5 天 10% 参与 $21.5M —— 卡在 BTC(HL 现货 24h ≈ $31M,全市场的 1/869)。24 名里 7 名 HL 无深度,其余除 BTC / ETH 只有永续,而 ① 只持现货(08-23)。
   量级可信(20 个深度快照 / 4 个成交快照),小数点不可信。**不是策略问题,是场所问题**:同一个式子换成 Binance 现货 USDT 对 ⇒ ① 能装 ≈ $7.4 亿(卡在 BTC)。**Jazz 11-08:AUM 起来再扩;BP 写清路线图**(已写,分阶段、按门槛)。
   VERIFY: `curl -s https://web-production-0cdf76.up.railway.app/api/v1/fund/capacity | python3 -c 'import sys,json;b={x["book"]:x for x in json.load(sys.stdin)["books"]}["core_cap"];print(round(b["capacity_aum_usd"]/1e6), round(b["venue_capacity_aum_usd"]/1e6,1), round(b["venue_flow_capacity_aum_usd"]/1e6,1))'`
   OWNER: Jazz(何时扩、选哪个场所)· Seth(接新场所的深度 / 成交进同一接口)

6. **🟡 收益层级 ② 在 ① 真实持有方式上只剩一个候选,而且族内不显著(S-803,11-10;Jazz「keep open」)。** 等权面板上的 ② 结论大半是规模效应:S-428 对等权 +3.6%/年,叠在 ① 的市值加权底上 −1.06%/年(p 0.60);P 在 ① 里也输(S-802)。市值底上过了回测的只有 **S-640**(BTC / ETH 钉住、山寨里少配资金费拥挤的名字;全程 +22.7pp、留出 +0.8pp,族内第 4 次 ⇒ 不显著),**前向 10-26 起,最早 12-25 判**。β+ 两本账的基准已改成 ① 本身(11-10)。S-804(韩国溢价,原因类)在市值底上 ❌(留出 −0.58pp、打乱分位 0.755)⇒ **原因类是必要条件、不是充分条件**。
   VERIFY: `grep -n "^### S-803 结果\|^### S-640 结果" REFUTATION_LEDGER.md`;S-640 前向:`select max(d), count(*) from cis_tilt_daily where arm = 'fund_a1_u'`(10-26 起;对照 `cis_a1_u` / ①)。
   OWNER: Seth(② 候选一律在市值底、S-640 同一框架上测)· Jazz(11-10:② keep open)

7. **🟢 CoinGecko 恢复收口(11-30)。** 停用期(11-20 → 11-29)仓库侧被自家 `cg_guard` 拒(`cg:quota:breaker` 401 授权闸 + `cg:quota:budget=200`)、`coingecko_pro_ohlc` 另被 Railway 变量 `DISABLE_CG_PANEL_LOOP` 停着(11-20 起)。11-30:01:28Z Seth 经 Jazz 授权删两个 Redis 键 + 重启;Jazz 03:2xZ 删 `DISABLE_CG_PANEL_LOOP`。**04:27Z 实测全部回到 11-29**:`asset_mcap_daily`、`core_cap` / `core_u_replay`、tom_trader / state_arms、`coingecko_pro_ohlc`(`_cg_panel_loop` 03:37Z 一轮 231 次请求、写 2,183 行;19 个标的照旧被稀疏 / 映射守卫挡下,停用前就是这样)。今日预算临时 60,000(Redis EXAT 2026-12-01 00:00Z,之后回默认 16,000)。`_coin_mcap_deepen_loop` 35 分钟跑完:860 个币,49 个补深、811 个 CoinGecko 没有更早的数据(多是 2025 – 26 上线的代币化股票 / RWA,正确)、0 个接缝不过,+33,663 行;tether 2015-02-24、usd-coin 2018-10-03、chainlink 2017-11-08 ⇒ ⓪ 稳定币一维有 2018 了。**仍开**:Mac 侧 `cg_news_listener` 的旧 key(Minimax)。
   VERIFY: `curl -s https://web-production-0cdf76.up.railway.app/internal/cg-quota -H "X-Internal-Token: $INTERNAL_TOKEN" | python3 -m json.tool` ⇒ `breaker_open=false`、`daily_budget=16000`、`used_today` 在涨;SQL:`select max(d) from asset_mcap_daily`(应回到昨天)、`select book, arm, max(d) from forward_book_nav group by 1,2`(缺口补上,且补上的行是按规则重算的,不是手填)。
   OWNER: Jazz(两个键 + 重启)· Seth(回补核对、前向账本缺口核对)· Minimax(Mac 侧 `cg_news_listener` 旧 key、`data_fetcher` 裸请求自查)。旧条目全文移到 PROJECT_STATE_LOG(11-30)。

   **11-22 08:50Z 更正与新增(Seth):** ① **仓库侧其实从 11-20 起就没再出网**(Seth 11-21 读 `/internal/cg-quota`:`daily_budget=200`、`used_today`(11-20)=**7,915**、`remaining=0`、请求被预算挡在出网前)⇒ **漏掉的钱就是 11-20 那 7,915 条**;我 11-21 推的 401 长闸**今天是睡着的**,它的价值在 **12-01**(订阅若没真恢复 ⇒ 第一条 401 就开 6 小时闸 ⇒ ~4 次/天,不是 16,000)。② **官方档已卡在 11-19**(缺 11-20 / 11-21 两批;下一次发布尝试 11-23 06:00Z)⇒ **兜底开不开是 Jazz 的口径决定,但顺序是死的:先有来源标记再开** —— `cis_official_daily` 只追加 + 触发器拒 UPDATE/DELETE ⇒ 发出去的档事后补不了标记(**标记今天已在仓库侧补上并推**)。③ **价腿活着**:`/api/v1/ohlcv/BTC` 的 `binance_hist` 已到 **11-21**(Railway 侧写)⇒ 停 Mac 侧**取数**不会断它,停**写端**才会。

   **11-14 → 11-21 的十六段「更早:」头部快照**(CoinGecko 额度收敛 S-892 / S-894 / S-895 各阶段、策略按状态重打分、公众号两篇、部署停顿等,46,475 字符)原来堆在这一条下面 —— 是历史不是风险;2026-12-11 14:46 UTC 移到 PROJECT_STATE_LOG「2026-11 头部快照(从 OPEN RISKS 第 7 条移出)」。

> **本项目的主导缺陷类:「拿不到」被渲染成一个合理的数字,而不是被渲染成「拿不到」。**
> 十一次实例(S-180…S-243)+ 三条课 + 守卫自己失败七轮的记录 →
> **见本文件 §一个形状,十次(在 OPEN RISKS 之后)。**
> 那一段移出第一屏不是降级:**第一屏按 `test_project_state_opens_with_open_risks` 只装活的危险,
> 历史教训排在危险后面** —— 2026-09-22 我把方向段插在 OPEN RISKS 之前,当场被这条判据抓到。

## 现在能跑的 / 不能跑的

```
(2026-10-30 17:20 UTC 实测,Supabase 直查;上一版是 10-20)
✅ 价格源       binance_hist 现货口径贯通(S-698 10-30;永续 bar 存 source = binance_um_hist)· coingecko_pro_ohlc 210 · eodhd 193(World50 扩池后)
✅ 循环         loop_attempt 3 天内 78 个:69 最近一次 ok · 6 本 ④ 冻结记 refused(causal / scalable / combined / dingge / fusion / two_layer,S-631)
                · _hl_book_loop refused「当天已记录」· _meta_allocator_loop refused「策略库只到前天」· _cis_inputs_loop error(macro.global_recent 单项)
✅ 正式 CIS     cis_official_daily 每天一批、只追加,最新 = 昨天
✅ 前向记录     S-560 起 d ≤ 今天 − 2 冻结;① cap_a1_u / ③ tom_pd13 / R-v2 票(r_tickets_state)都到昨天;ⓠ 两臂 10-22 起出前向行
✅ 部署        Railway 16:56 → 20:40 UTC 卡了约 4 小时(02fc20c0 的部署记录建了没动,之后的推送没有部署记录),20:40 自己恢复(89dff45b、6761340c 上线);原因未查 —— 再出现就去 Railway 看部署队列
🟢 执行器       东京主机 **live**(X1V / R-v2 10-29 起、T25 腿 10-30 15:44 起);真钱第一批成交 SPYX 0.23 @ 762.23、XAUT0 0.03 @ 3907.5;每小时心跳
                 select at, outcome, detail->>'book', detail->>'mode', left(reason,80) from loop_attempt where loop_name = 'executor_host' order by at desc limit 6;
✅ 真钱记账     live_account_daily(每日快照,锚定)· execution_quality_daily(10-30 起:成交对决策中间价,锚定,证据面 execution 段)· portfolio_targets_daily
⚪ agent_call_log 0 行 = 没有外部 agent 流量(写入任务 S-562 已修;watch_census 标「量随流量,不判活」)
✅ lane 数据通路 lanes 只拿 publishable key(10-20 轮换后),读权限按表开 lane_read;写只经 seth_bot
```

## 一个形状,十次(历史教训 —— 排在危险之后)

> **S-283 最需要记住的一条:三个 P0 里有两个不是「没有控制」,是「控制的作用域差一格」。**
> inception 身份护住了 Postgres、漏了先应答的 Redis;`test_table_columns_match_the_code`
> 只覆盖 `api_keys`,于是新增一列本可静默杀死 ① 账。**作用域太窄的控制会把注意力从它漏掉的
> 地方引开 —— 因为它看起来「已经有守卫了」。** 与 MEMORY.md 那条(只给 MEMORY 加上限,成本
> 搬到 PROJECT_STATE)是同一个形状。

## 本轮一句话:**一个形状,十次**

> **S-262/S-263(2026-08-30→09-01)。** `/internal/` 40 条路由全部行为验过:12 条有意公开 ·
> 27 条已收口 · 1 条已知坏 · 匿名可用的敏感端点 **0**。详见台账。**危险项已进 OPEN RISKS。**

每一次都是**「拿不到」被渲染成一个合理的数字**,而不是被渲染成「拿不到」。
一个 0 在合法区间内、看起来正常、是空累加的天然产物 —— 所以九次都没人发现。

| # | 哪里 | 缺失变成了什么 |
|---|---|---|
| S-180 | `redis_get_key` miss=error | 一次丢包 → 58 资产 T1→T2,评级写进永久记录 |
| S-184 | quant / crowd_clock / 日快照 | 交易历史被覆盖 · 重复行 · 影子行 |
| S-185 | 占用查询用了不存在的列 | fail-closed 拒写 → **静默停机 115 分钟,`/health` 全绿** |
| S-190 | 深度面板覆盖率下限只标注不拦截 | 1/262 的运行照写,`max(trade_date)` 显示当天 |
| S-194 | 五本账本 `pnl = 0.0` + 条件累加 | **面板 +23.99% 期间账本记 0.00%** |
| S-195 | CoinGecko 用错端点四个月 | 小时点塌缩成"日收盘",08-19 BTC 记 +0.30%(实际 +7.15%) |
| S-200 | T2 构建 110s / 预算 12s | 缓存永远填不上 → 永久降级,`regime=None` |
| S-201 | `NAV_TABLE` 声明了没写入者 | 表存在、永远空、看起来这项有人管 |
| S-202 | `{"ok": True, "rows": 0}` | **CIS 四个月用中性权重打分,日志每天说正常** |
| S-242 | 接收端漏写顶层 `macro_regime` | HIGH 级 regime 信号**从 feed 里消失**(守卫是 `if regime:`);CIS gate 落到 58 默认值而非 TIGHTENING 的 52 → **27 个过闸报成 20 个** |
| S-243 | 每资产 regime 从没和顶层对过账 | 同一份响应顶层 `Tightening` / 每资产 `RISK_ON`(58/58)→ 配置面板对投资人显示 **"Risk appetite elevated. Full allocation eligible."** |

**S-242/243 三课**(细节见 ledger,别在这里展开):① **沉默也是一种渲染** —— 前九次是「拿不到」
渲染成一个合理的数字,这次渲染成**什么都没有**,一条缺席的 HIGH 信号和「没这个状况」在输出上
一样;所以 `cis_regime_unmeasured` 那条 pillar 全 0 的信号不是装饰,**未测量必须占一个位置**。
② **读对 key 还不够** —— 引擎发 `Tightening`,所有表是 UPPER_SNAKE,miss 的表现是默认值不是报错。
③ **「两处写法不一致」要当缺陷查,不是当风格容忍** —— S-243 正是问「要不要统一大小写」问出来的,
表层不一致底下压着一个不一致的**事实**。四条出口(含最易烂的 degraded/LKG)统一走 `_unify_regime()`,
矛盾一律 `_logger.error`,**不静默调和**(引擎侧归 Minimax lane)。

⚠️ 守卫失败第七轮,同一类(匹配名字而非构造):S-243 前端守卫初版按 `if "regime" in line` 过滤,
而出问题的 key 所在行**恰好没有这个词** —— **在真实的坏文件上通过**。已改成跟踪代码块 +
补「用 fixture 重新引入 bug 确认守卫会响」的测试;旧版 CISWidget 实测 7 处全捕获。

⚠️ **守卫自己失败了六轮**,两类:匹配名字而非构造(**解释 bug 的注释废掉了抓这个 bug 的测试**,已抽成 `tests/_source.py`);测试样本过度确定。每个守卫现在都用重新引入 bug 验证过。

## 方向(不放 MINIMAX_SYNC —— 那个文件会按体积轮转)

### 2026-11 铺排(Jazz 11-01「往前铺排」;Seth 11-01 15:20 UTC 写,按先后排)

- **⏰ 11-22(S-818):开三张情景交叉结算卡**(A 结 B 的 manual 命题、B 结 C 的、C 结 A 与 Seth 的)。先查 `scenario_ledger` 里 `variable = 'manual' and horizon_d < current_date` 且未结的;格式与纪律见 `docs/research/scenarios/settlements/README.md`。第一条 `code_ref` 含 manual 的 `scenario_scores` 行落地之前,S-818 不算完。
真钱已经在跑(T25,600 USDC,10-30 起),地基三件(现货口径 / 按时点 ① / 执行质量)都落了。接下来两周的主线只有一条:**把「可验证的前向记录」从 JSON 变成 LP 和 agent 看得见的东西,同时把真钱账本的第一个月跑干净。**

| 期限 | 事 | 谁 | 判据 |
|---|---|---|---|
| 11-01 | **Track Record 页展示真钱**:`other_lines`(真钱 t25_live、World50、灵活组合)+ `execution` 段(成交对决策中间价)—— 页面现在只画纸面 books,标题还写「paper book」 | Seth | 页面三段齐;静态测试守合规词;dist 已构建 |
| 11-02 | **每日 00:30 UTC Telegram 简报**:真钱 equity / nav / 当日、三本执行账昨夜的轮次、执行质量累计、不 ok 的循环、OPEN RISKS 条数 —— 让 Jazz 每天一眼 | Seth | `loop_attempt` 里 `_daily_digest_loop` 每天一行,Telegram 收到 |
| 11-09 | **CIS v2 加密切换**:11-01 中期读数(S-704)① ② 11 / 11 天过;11-09 照 `docs/research/cis_v2_switch_check.sql` 原样再跑,不掉就按 Jazz 10-22 的裁定切(S-668) | Seth 跑 → 切 | `/api/v1/cis/v2` shadow.crypto_consecutive_days ≥ 20 且 SQL 两段都过 |
| ✅ 11-01 | ~~P5 再平衡日资本~~:= 最近一次真钱快照,加钱当天再平衡(5da2bfca);USDY 收益腿仍未建 | — | `select d, sleeve, capital_usd from portfolio_targets_daily order by d desc limit 4` |
| 11-04 起 | **情景台账第一批结算**(E53–E56,11-03 的值);之后每份周复盘的预期表同一轮写进台账(WEEKLY_REVIEW.md 开头已写);lane-a T-218 的前向命题审后入账 | Seth | `select s.id, s.outcome, s.brier from scenario_scores s` |
| 主机拉代码后 | **强平地图每小时一批**(T-221);一周后给 lane-a 开回放卡:历史上地图显示「冲击 × 深度」高的时候,之后有没有踩踏 | Seth → lane-a | `select ts, count(*) from hl_liq_map_hourly group by 1 order by 1 desc limit 3` |
| 11-08 | **容量第一份 7 天报告**:`venue_depth_snapshots` 满 7 天(21 批)后按名字 / 按账写「场所口径 vs 全市场口径差几倍」进台账(T-082 验收 ④)。管子已在跑(Railway 直接读 HL 公开盘口;主机录的逐 10 秒盘口留在主机上做日内研究) | Seth | `select count(distinct fetched_utc) from venue_depth_snapshots` ≥ 21 |
| ✅ 11-02 | **规模 / 冗余定了(DECISIONS 11-02)**:主机死了只报警(HL 不收现货触发单、不开对冲空单);**第一笔外部钱或 T25 > $5 万** ⇒ 独立 HL 账户 + key + 第二台待命主机;**股票 / 黄金腿限 HL 现货容量内**(现 ≈ $13–20 万基金),超出走券商或更深场所。简报每天看这两条线,每月 1 号提醒重跑探针 | Seth(到线时执行) | 简报里出现 ⚑ 行 |
| 待 Jazz | **① 本身的场所计划**:HL 现货 BTC ±2% 只有 $3.8M ⇒ ① 一次吃进 ≈ $5.3M;上 $30M 前要定 ① 在哪些场所持现货(OSL / CEX 现货 / 链上 DEX)或接受多天建仓 | Jazz 定 → Seth 接 | DECISIONS 一行 |
| 待 Jazz | IC 乘数这层留不留(S-702);密钥轮换(runbook 就位);World50 EW×Mom 有链上形式后股票腿换掉 SPYX 替身 | Jazz | DECISIONS 一行 |
| lanes | Mac 引擎 secret 搬家(SYNC §IN-FLIGHT 第 43 行);S-690 / S-695 在现货面板上复核(S-701 之后研究与前向同口径了) | Minimax | SYNC 回执;台账 M- 条目 |

**不做的:** 不加新数据源;不开新策略臂;不碰 ④。真钱第一个月的全部注意力在「账对不对、显示对不对、停得住不住」。

> **2026-09-22 定规(S-398):** 09-21 一次按体积的轮转把 SYNC 从 69,725 砍到 21,602,
> **「自证率 / 棘轮 / S-380」在活文件里的提及变成 0 次。**
> 设计来防止「三天没人发现六个价格源死了」的那个机制,自己被归档掉了。
> **方向从此住在这里**(有上限,但是被策展的,不整体轮转)。**A/B/C 冷启动读这一段。**

### 产品边界(Jazz 2026-09-22 裁定 —— 这条决定什么需要机构级严谨)

> **「jev 的模块是用来做测试的,不是最终的;
> 交易模块不应该属于 looloomi.ai 的产品,是我们自己用数据 dashboard 的应用,现在还在测试。」**

**和 ARCHITECTURE 那句不矛盾,是把它切细了:**

    产品        = **可验证的前向记录 + 它的归因与 provenance**
    内部工具    = 执行/交易管道、Jev 实验、ops console、回测脚手架

「验证装置就是产品」仍然成立 —— **我们卖的是证据,不是交易机器人。**

**这条的直接后果(不是口号,是判据):**
1. **实验模块不许被生产 runner 在 import 期硬依赖。**
   实测 S-402:`spec_runner.py` 顶层 import 三个 Jev 模块,脚本路径下 import 先炸,
   症状伪装成「`--book=c` 退出码不对」。**S-403 已改惰性导入,缺失 ⇒ BLOCKED 而非跳过。**
2. **投资人可见面 vs 内部工具,合规口径不同。** 规则 1(只用 STRONG OUTPERFORM…
   那套枚举)守的是**投资人可见面**;内部执行工具里说「order」是可以的,
   **但它一旦出现在任何对外表面就适用规则 1 和规则 8。**
3. **严谨度分级**:前向记录、归因、provenance 要机构级(60 天、OOS、β-matched 基准);
   内部工具「够用 + 失败要响」即可。CLAUDE.md 那句「Internals can be rough;
   interfaces cannot」在这里第一次有了明确的分界线。
4. **所以 S-397 Jev overlay 不是「§5b ④ ship-ready 的产品内核」** ——
   它是一次**评测**(M-176 的对象)。任何把它当产品腿来排期的说法都要改。

### 目标:装置自证率,棘轮式,只能升,**没有到期日**

> **每天都要能回答:这套装置今天说的话,有几成是量出来的。而这个比例只许上升。**

两个比值,全部取自装置已经在报的数,**不新建指标**:

    ① 覆盖率     = coverage.n_covered / n_total    (2026-09-18 基线 **14 / 81**)
    ② 可证成功率 = 有 last_ok_at 的循环 / 全部循环  (2026-09-18 基线 **3 / 23**)

机制与 `scripts/lesson_enforcement_baseline.txt` 同源:基线落盘,
**preflight 拒绝任何让这两个比值下降的推送。**

**为什么是它而不是「60 天前向记录」**(前一版目标,Jazz 当场否掉):
日历门控的目标会把工作变成等待;**而且等不到** —— 实测 41 天里五次 inception,
平均每段活 8 天(S-384),每一次重置都是**一个部件没有停下来、产出了一个貌似合理的数**:
历史被截断 / vol 三分位没接上用了冻结默认值 / 面板动了账本记 0.00% / inception 经未加作用域的 key 继承。

    装置分不清「量到了」和「没量到」
      → 部件产出貌似合理的数 → 账本照记 → 几天后才发现
      → 整段作废 → 记录重置 → 永远到不了 60 天

**所以棘轮不是那个目标的代理,它是因果路径。** 自证率 ↑ ⇒ 缺陷当天可见 ⇒
inception 不必重置 ⇒ 记录才可能长到 60 天。**这条链是量出来的,不是论证的。**

### 打平时的破局方向:从反射层走向因果层

ARCHITECTURE:最深的对象是 **Entity/Decision**,CIS 与动量是它的反射。
实测(S-383,43 天截面):`pillar_m` 动量 Q4−Q1 **+0.941pp/天 t=2.43**,
而复合 CIS **+0.747 t=2.23** —— **复合分弱于它自己的动量支柱**;
`pillar_o` 链上 **+0.059 t=0.20**(C 已证其离散度正常,是前向信号真的弱)。
**反射层有效,因果层贡献≈0,而 `decisions` 至今 0 行。**
两件活对棘轮贡献相近时,**选离因果更近的那个**。

### 三条 lane 的分母归属

**A**(统筹):循环的 `last_ok_at` 地基 · 面板宽度(cg_pro ≥20 标的 ≥415 天,现 6 / 中位 73)· 入库存活
**B**:把这两个比值做成脚本 + 棘轮进 preflight(**现在是手算的,手算的指标下周就没人算**)· 判据审计
**C**:ⓠ 阈值重标定(458 天 0 次触发)· 分级中段倒挂 · ② 的规格题

### 我保留、不下放的四件

换源 / 换口径(`PANEL_SOURCE` 由 Seth 执行,S-245)· 降地板(默认否)·
策略自由参数(阈值窗口权重 → C 出方法 + Jazz 拍)· 花钱 · key 真值(只经 Jazz)

---

## §S-RATE-DAILY · task #113 (2026-09-14,Seth lane)

**Why this section exists.** Minimax-C's「高海拔系统重设计」plan's success metric is **rate decline**: pre-plan baseline ~6 S/day (Pattern A + D cadence),post-plan target **<2 S/day** within 14 days of plan ship (2026-09-14 → 2026-09-28). Headline metrics here,rebuilt weekly by `scripts/s_rate_daily.py`. **Two failure shapes both look like S-rate "levels off"; this section is the read-side discipline that distinguishes them.** Detail: REFUTATION_LEDGER S-342/S-343 sibling note.

### Current snapshot (live,2026-09-14)

```
total dated entries  : 178
dated days           : 32
last 7d mean         : 6.00  S/day
last 14d mean        : 6.36  S/day
all-time mean        : 5.56  S/day
max day              : 2026-08-27  (15 entries)
today (2026-09-14)   : 3 entries  (S-342, S-343, S-345)
```

### Per-day table (last 14d)

```
date          count  s-numbers
--------------------------------------------------
2026-09-01    6      S-263 S-264 S-265 S-266 S-267 S-268
2026-09-02    13     S-269 S-270 S-271 S-272 S-273 S-274 S-275 S-276 S-277 S-278 S-279 S-280 S-340
2026-09-03    2      S-281 S-282
2026-09-04    7      S-288 S-289 S-290 S-291 S-292 S-293 S-294
2026-09-05    14     S-295 S-296 S-297 S-298 S-299 S-300 S-301 S-302 S-304 S-305 S-307 S-308 S-309 S-310
2026-09-06    3      S-311 S-312 S-314
2026-09-07    1      S-315
2026-09-08    11     S-317 S-318 S-319 S-320 S-321 S-322 S-323 S-323b S-323c S-323d S-323e
2026-09-09    15     S-323j S-323k S-323l S-323m S-323n S-323o S-323r S-323s S-323u S-323v S-323x S-323y S-323z S-324 S-325
2026-09-10    1      S-326
2026-09-11    5      S-327 S-328 S-329 S-330 S-331
2026-09-12    6      S-332 S-333 S-334 S-335 S-336 S-337
2026-09-14    3      S-342 S-343 S-345
```

### ⚠ Undated entries (53 of 231 headings — do not count in the rate)

These are **legacy entries** (S-180…S-241 era) where neither the heading nor the
body has a parseable `YYYY-MM-DD`. They are NOT counted in the rate metric —
an honest "no date" beats a fabricated one. The 4-strategy walker
(`scripts/s_rate_daily.py:_extract_date`) covers trailing-parens /
author-trailer / body `**日期**` / heading-fallback; no strategy matches
these specific headings. Run with `python3 scripts/s_rate_daily.py
--since 2026-08-01` to see them in context (output emits the body excerpt
for each, so reading the first 5 is enough to recover the date for
re-issuance if needed).

These are **legacy entries** (S-180…S-241) where neither the heading nor the
body has a parseable `YYYY-MM-DD`. They are NOT counted in the rate metric —
an honest "no date" beats a fabricated one. The 4-strategy walker
(`scripts/s_rate_daily.py:_extract_date`) covers trailing-parens /
author-trailer / body `**日期**` / heading-fallback; no strategy matches
these specific headings. Read with `python3 scripts/s_rate_daily.py
--since 2026-08-01` to see them in context.

### Verification cadence

- **Weekly:** `python3 scripts/s_rate_daily.py --summary --since 2026-09-01`
- **Per PR:** registered in preflight stage 3a-undevicesima-quater — the
  4-strategy walker + sub-ID expansion are regression-guarded.
- **14-day target:** on or after 2026-09-28, the `last_14d_mean` should
  drop below 2.0 if the structural plan is working. Below 1.0 is the
  stretch goal. **A drop that isn't accompanied by the per-day count
  decreasing is a slow-creep false positive** — same shape as S-244
  (silent regression of the watcher).

---

## 2026-09-05:S-294 / S-295 —— 心跳首日,两个误报一个真故障

心跳(S-282)部署后第一轮抓到 3 个循环 failing。**其中两个是我造成的:**

**① 正确的拒绝被记成故障。** `_deep_panel_loop` 的错误原文是
`Write REFUSED so the gap stays visible` —— 那是 S-245 地板守卫在正确工作。
采集器**自己早就返回 `refused: True`**,是心跳层把它折叠进 `ok=False`。
→ 加第三态 `REFUSED`:不计入失败,自己计连续轮数(连续拒绝 30 轮说明上游没恢复)。

**② 修①时又犯同一形状。** 我给 `beat()` 和调用点都加了 `refused`,
**唯独漏了中间那层薄包装 `main._beat`** —— 线上报 TypeError。
而我为此写的守卫**只检查调用点有没有 `refused=` 这个字符串,从没真的调用过**。
→ 新守卫逐字比对两个签名并**实调一次**。

**③ 真故障。** `_pod_aggregator_loop` 连续 5 轮 `ImportError: R62_Z` ——
那两个常量住在 `r63_fusion_validation`(名字带 R62 而住在 r63),
`pod_aggregator_paper` 是全仓唯一没拆开这两个 import 的调用点。
`pod_aggregator_nav`(一张 NAV 表)因此停写,而心跳上线前无人知晓。

**④ S-295:时间维度上的同一形状。** 循环 24h 一轮、心跳 TTL 3 天 ——
**修复上线后,旧构建记的失败会挂满三天**,而「修了还在失败」和
「还没轮到它跑」完全同形。→ 每条心跳带 `build`,`assess` 给 `stale_build`。

🔴 **沙箱已跑不完 preflight**(>178s 硬上限 + 后台进程随调用结束被杀)——
我只能跑改动到的子集,**完整的门只在 Mac 侧**(与 S-280 同结论)。

## 2026-09-04:S-288…S-292 —— 把已付费的能力接上

**Jazz:**「我们有 coingecko analyst 是 139 刀一个月的,你又把他忽略了?
这件事已经被失忆了很多次。」→ 属实。S-264 我自己写下那 14 项能力清单,
此后 Entity 那批**零调用**;S-290 我还用免费端点建快照层并写下
「历史买不来,今天开始攒」——**而付费档直接给到 2020-08-11**。

我判「不可用」的依据是一次 HTTP 403 —— 那是 **Cloudflare 1010 客户端指纹拦截**
(裸 urllib),不是权限。换 httpx 立刻 200(`plan=Analyst`,剩余 482,574)。
**「我探测失败」和「我们没有这个能力」是两个状态。**

**已接通(S-292):** `transaction_history` → `treasury_decisions`,
同时插进 **心跳 (S-282) · 判活 (S-278) · 覆盖清册 (S-279) · Supabase**
四个面 —— Jazz:「就像买了显卡、存储、网卡,但服务器不是连通的」。
`signal_outcomes` 死 123 天 = 心跳没接;`market_state_vectors` 停 27 天 =
从没上日程。**两个前车都在隔壁。**

**实跑:** 56 实体;写入被 `role=replica` 正确挡住(只有线上可写)。

| | 按家数 | **按持仓** |
|---|---:|---:|
| BTC | 19.4% | **87.0%** |
| ETH | 61.8% | **22.9%** ⚠️ |

**ETH 看家数还行、看持仓很糟** —— BitMine(占企业 ETH 74.6%)解析不出 id。
只报一个口径这个洞看不见。

**防复发做成 CI:** `tests/test_paid_capability_is_used.py` —— 每项付费能力
要么有真实调用点,要么带理由登记未接,未接数只减不增。台账/注释/CLAUDE.md
**都已经存在过而失忆照样发生**,因为那些要人主动读。

## 2026-09-03:S-281 / S-282 —— 根因找到了

**「怎么都说健康,但总有东西停了?」的完整答案是四行代码:**

```python
except Exception as _e:
    print(f"[OUTCOME] ⚠️  daily run failed: {_e}")   # ← 只进 stdout
await _asyncio.sleep(_OUTCOME_INTERVAL_S)             # ← 然后继续睡
```

循环**活着**、启动打了 ✅、每天准时跑、**每天失败一次**,而 `signal_outcomes`
从 2026-05-03 起死了 **123 天**,没有任何监控知道。

    写入者悄悄失败 (S-282) × 表无人判活 (S-279) = 静默死亡

**39 个循环里 28 个是这个形状。** 已接心跳 11 个(覆盖全部 9 张 NAV 表),
其余走只减不增预算。

**两张死表两个诊断:** `market_state_vectors` 每行 computed_at 精确到微秒相同
⇒ **从未被调度**(要加日程);`signal_outcomes` 是跑着天天失败(要查错)。
**两者在 max() 上同形。**

**S-281:** `risk_meter_history` 那行 `d=2099-12-31` 的 interpretation 写着
"[smoke test from D2 swap verification]" —— 一个「用远期日期以免撞车」的合理
直觉,把判活器**静默关了 10 天**。没删数据,改为让 max() 只看已发生的行
(判活器要对污染鲁棒,否则下一个冒烟行会再关一次)。

⚠️ **我当天第二次夸大动机数字**(先报 67/64,真实 39/28;上一次是 27%→22%)。

## 2026-09-02 追加:S-279 —— 「还差多少」终于是一个整数

**Jazz:**「怎么都说健康,但就是有东西停了?」→ 查证:**端点没撒谎**,
它们此刻正在报 degraded / stale / domain_without_usable_source。
病在**覆盖**:health-summary 只查 4 件事,S-278 只看 10 张表,而库里有 67 张。

```
n_total 67 · 已覆盖 11 · 显式排除 18 · 未覆盖 38(track_record 层 17)
```

**9 张 NAV 表只有 `beta_core_nav` 一张在被判活** —— 而产品就是可验证的前向记录。

🔑 **跑实盘要写的 `execution_intents` / `execution_outcomes` 恰好在那 17 张里。**
所以补 track_record 覆盖不是官僚流程,**它就是 1000u 的前置条件**。

设计:清册现查 information_schema(明天新建的表明天就在缺口里)· 按层报不按总数报 ·
排除逐条带理由禁止模式匹配 · **覆盖不全不把裁决压红**(常亮的灯 = 坏灯,
那正是要修的病)而是给裁决加 `covers` / `unqualified`。

## 2026-09-02 追加:S-278 —— 生产者判活,查出三个活故障

任务 #33。data-freshness 只看 ohlcv 的**数据源**,而静默死亡大多发生在**生产者表**上,
且**没有一张在被判活**。实测:

| 表 | 写时钟 | 事件时钟 | |
|---|---|---|---|
| `risk_meter_history` | 09-02 | **2099-12-31** | 未来日期 ⇒ max() 永远报新鲜 |
| `signal_outcomes` | (无) | **2026-05-03** | 停 **122 天** |
| `market_state_vectors` | **2026-08-06** | 08-05 | 停 **27 天**(我自己建的 writer) |

`signal_outcomes` 尤其刺眼:data-freshness 的 docstring 把「它曾死 80 天」
当成建那个端点的理由,而**它现在死了 122 天**。

> **一个判活器最坏的失败不是漏报,是被它监视的数据本身关掉。**

🔴 **看见 ≠ 修好。** 三个故障只是被看见了:2099 行要删、两个 writer 要重启查因。
已上提 §IN-FLIGHT。

## 2026-09-02 追加:S-277 —— 我欠 Minimax 的 18 天

Jazz:「minimax 都在等你修完和下指令」。查 §IN-FLIGHT:**他们不是在等指令,
是在等我。** 四行「等 Seth 开 endpoint」,`risk_meter_history` 自 **08-15**。

> **一条只有禁令没有出口的规则,考验的是对方的耐心,不是系统的正确性。**

已开 `POST /internal/mac-write/{dataset}`(4 张表,逐条裁决,X-Internal-Token)
+ `GET /internal/mac-write/schema`(契约回声)。守卫那一条:**未知列拒绝不丢弃** ——
`risk_meter_history` 用 `regime`、`asset_embeddings_history` 用 `macro_regime`,
写错一字就是一行静默的坏数据。列名取自 information_schema 实查,不抄 Mac 侧代码。

**指令已下** `MINIMAX_SYNC §SETH-DISPATCH-2026-09-02`:A 切四个 writer(一个一个,
先发 1 行试);C 回三个问题 + 跑全panель覆盖表(M-123)、**停止建抓取器**(rule 3b)。

## 2026-09-02 追加:S-276 —— 跨 lane 基线(统筹)

**查实:** M-118 报「PENDLE +820 天大赢家」——Supabase 里 coingecko 源
**1940 行、2021-04-28 起,与他抓到的起始日一模一样**。+933 天里最大那项是重复,
其余是 binance_hist 停更后的近期天数,非历史深度。

**根因不是粗心 —— minimax-c 读不到 Supabase**,只能拿单一个源当基线。
⇒ 已开 `/internal/data-coverage`(无凭证)+ Supabase RPC `ohlcv_symbol_coverage`
(已应用,405 标的/530 组合)。主字段 `deepest_start` = **跨源并集**。

**分工定案(回答 Jazz「让他多承担」):**
抓取/落库归一到 Seth lane 一条路(有守卫/schema/preflight);
minimax-c 多承担的是**用**——挖掘、回测、VDB 维护。
「多承担」若变成「各建各的抓取」,代价就是今天咬了我们两次的那个形状:
两个看起来一样的序列其实不是同一个量。**不要把他的 fetcher 接进 cis_scheduler。**

**待他回:** fetcher 的 retry 耗尽路径返回什么(可能带着 S-269 修掉的缺陷)。

## 2026-09-02 追加:S-275 —— ETF 是产品,不是资产(并作废 S-274 的数字)

**Jazz:**「要找对资产的指数先,etf 是产品,所以你现在的逻辑不对的,价格也不会对。」

实测:`ohlcv_daily` 的 TradFi 面板 **14 个 symbol 全部是 ETF** —— 没有一个指数、
一个现货、一个收益率。TLT 按月付息(票息**是债券回报的主体**,不在价格里),
USO 是期货 ETF(展期拖累可达 −30%/年)。

**约束是窗口不是禁令**(容差 2%):GLD 撑 1260 天 · TLT 126 天 · USO **16 天**。
S-274 用的是 1926/2801 天 ⇒ **差一个数量级,该条已挂 ERRATUM**。
方法层(spread 主产出、pre-anchor 单列、相关报离散)与 2019 切点仍然成立。

**两次自咬:** ① 第一版 `can_ratio` 只比 convention,GLD/TLT 判 True —— 两者
都是 price_return 而泄漏 40 vs 400,**差十倍**(同一个标签装两个状态,
正是这模块要修的形状)。② `abs(400-400)=0 → 上限 3968 年` 是假精确,
**估计值相等不是相等** ⇒ 差值下界 50bp。

**缺口是后缀,不是数据源:** 代码每处硬编码 `.US`,EODHD(已付费)的
`.INDX/.FOREX/.GBOND/.COMM` 从未用过。`scripts/probe_eodhd_index.py`
需 **Mac 侧跑**确认后才谈落库。
**其中 `USDJPY.FOREX` + `US10Y/JP10Y.GBOND` 正是 S-273 结论那份采购单** ——
两条独立的路走到同一个缺口。

## 2026-09-02 追加:S-273 / S-274 —— 一次证伪 + 一层跨资产读数

**S-273(证伪,本日最有价值的一条):** Jazz 的「传统三角套利今年失效」按**跑前写死的判据**
检验 ⇒ **不支持,且双向不支持**。历史窗口三对全不协整(所以谈不上失效),
唯一较强的反而在近期窗口。真正产出是**「测错了层」**:日元套息的收益来自
利率差与 swap points,不是 ETF 价格协整。Jazz 确认「那个层面在 fx 市场」。
⇒ **具体采购清单:美日利率差 / forward points / GOFO。三样一样都没有。**

**S-274(新层):** `src/data/market/cross_asset.py` —— 相对估值 / 相关性 / 历史分位,
核心产出是 `spread`(同一值在多窗口下分位的极差)而不是分位数本身。
实测 GLD/UUP:1y 43% vs 11y 95%,**52pp 的差纯粹来自窗口选择**。
Jazz 指出 2019 是新周期起点后,spread 0.52 → **0.033(robust)** ——
三个黄金比价对 2019 前是 **100.0%**,那段对当下零信息量。
⇒ **spread 大不一定是数据脏,也可能是切点没找对;后者是体制边界,是信息。**

读数(**不是信号**):黄金对债/日元/美元同时贴在体制内 ~93 分位,
债券对日元贴在 11 分位 —— 形状与「拿套息收益换黄金」一致,但无因、无基础率、
无 OOS,只作 S-271 `divergence()` 的输入,不进定仓。

## 历史条目(完整内容 → `PROJECT_STATE_LOG.md`)

S-251/S-259 价源现状 / S-261 Supabase 额度 / S-273-279 / S-288-295 / S-281-282 / S-276 / S-275 / S-274 全部已迁出。

11-04 晚:T-232 复核通过(簇首日 4 个与 state_daily 独立重算一致),合并入队;T-232 报告只报不判(簇<8)。

## 附:被挤出第一屏的旧头部状态(自 2026-11-06 轮次移入)
