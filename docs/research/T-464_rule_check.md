# T-464 复核 —— S-956(R-v2 单票的 200 日线换角色,3 × 2 格,全历史、扣资金费、账户口径)

**复核对象**:台账 `REFUTATION_LEDGER.md` 的「S-956 — 整体升级……预注册」(L37451-37473)与「S-956 结果(未复核)」(L37480-37502);
脚本 `docs/research/s956_rv2_cycle.py`;结果 `docs/research/s956_results.json`;取数原文私有
`~/Projects/looloomi-private/research_data/s956_candidates.sql` + `.json`;单票核 `docs/research/s954_rv2_no200.py`;
尺 `src/data/evaluation/{house_rules,cycle_report}.py`;生产内核 `migrations/2026-11-05_r_tickets_validated_universe.sql`。

**没做的事(按卡)**:不重算、不改脚本、不登记情景。没有重新生成任何结果数字 —— 本文所有数字都取自已存在的
`s956_results.json` / 私有 `.json` / 台账原文 / 脚本与 SQL 原文。跑过的只有两件**只读自检**:
`python3 docs/research/s956_rv2_cycle.py --selftest`(→ `selftest ok`)与 `python3 -m pytest tests/test_house_rules.py -q`(→ 9 passed)。

**结论**:(a) ✓ · (b) ✓ · (c) △ · (d) ✓ · (e) △ —— 数字全部对得上,判语(U 不过)成立;要改的是**读法的措辞**与**限制清单**,
不是数字。详见 §5。

---

## 0. 一句话的问题 0

这件落在 ⓪/pod 层的一个 pod 的新版本上(名册里的真钱 pod:R-v2 多头单票),不另开账;它读的是**反射**(币 60 日收益 vs 大币指数 60 日收益,
两个都是价格的回看),200 日线只做「在线下就不开」的挡;它**没有**配 ≤ 60 天的因(稳定币 30 日 / 资金费 7 日)—— 台账 L37453 的 0b 说
「能读因的地方配一个 ≤ 60 天的因」,这件没配,资金费只当成本扣、不进门。0c:只登记一个升级版(U),3 × 2 格只报不判 ✓。

---

## 1. (a) 标准 —— ✓

### 1.1 问题 0 与 rulings

| 项 | 位置 | 原文 / 对照 | 判定 |
|---|---|---|---|
| 0a 落点 | `s956_rv2_cycle.py:35` | `"layer": "pod:R-v2 多头单票(L3 名册里的真钱 pod);大币 200 日线 = 红旗挡,前向由 ⓪ 管"` | ✓ 与台账 L37453「每一件都是名册里某个 pod 或 ③ 层的一个新版本,不另开账」一致 |
| 0b 反射的角色 | `:42` `varies.单币挡` | `"S-956:c > sma200 → 币 60 日收益 > 大币指数 60 日收益(Jazz 12-01:机会回看 ≤ 60 天)"` | ✓ 角色换对了(200 日线只许挡);**△ 没配 ≤ 60 天的因**(见 §0) |
| 0c 只登记一件 | `:43` `varies.诊断格` | `"S-956:单币挡 {200 日线, 60 日相对强弱, 无} × 大币红旗 {有, 无},只报不判"` | ✓ 与 L37466「另报 3 × 2 格作诊断,门只判 U 对 P」同 |
| 研究前三问第 3 问 | `:38-41` `rulings` | 四条全答:「① 只做多现货」「条件 = 盯不是单」「空单是票、要 ⓪ 签名」「不提前止盈」 | ✓ CI `tests/test_house_rules.py:128-133` 要求 s948+ 逐条答;本脚本在扫描范围内且通过 |
| 尺 | `:36` | `"cycle_report 成绩单(全窗口 / 2023 起当下周期 / S-951 事件段;对生产版与对持有的 ln 超额、回本时间、配对块自助)+ 单票 R 表"` | ✓ 与 L37458 同式;实际用的就是 `CR.report`(`:173`) |

### 1.2 lookbacks 申报是否如实 —— ✓(逐个窗口对照 SQL 的窗口帧)

脚本 `:44-47` 申报 10 个窗口。逐个对 SQL 的窗口帧(`s956_candidates.sql` 括号内):

| 申报 | 实际窗口帧(SQL 行) | 实际作用 | 判定 |
|---|---|---|---|
| `sma200_coin (200, veto)` | `rows between 199 preceding and current row`(SQL:18) | 挡:c > sma200 才开票 | ✓ 200 天 > 60 ⇒ 只能是 veto ✓ |
| `majors_200d_gate (200, veto)` | `avg(lvl) over (order by d rows between 199 preceding and current row)`(SQL:31-32) | 挡:大币指数在 200 日线下 = 红旗 = 不开新多头 | ✓ |
| `r60_vs_m60 (60, enter)` | `c / nullif(lag(c,60) over (...),0) - 1`(SQL:25)与 `lvl / nullif(lag(lvl,60) over (order by d),0) - 1`(SQL:30) | 触发进场的那一道(U) | ✓ 60 天 = 界上(规则限制的是 **> 60 天**),enter 合法 |
| `hh40_breakout (40, enter)` | `max(h) over (... rows between 40 preceding and 1 preceding)`(SQL:22) | 触发:40 天突破 | ✓ |
| `adv40_volume (40, enter)` | `avg(dv) over (... 40 preceding and 1 preceding)`(SQL:21) | 触发的一部分:`dv >= 2*adv40p` | ✓ |
| `adv30_liquidity (30, data_gate)` | `avg(dv) over (... 29 preceding and current row)`(SQL:20) | 筛:`adv30 >= 5e6`(规模门,不触发) | ✓ |
| `dd365_mindd120 (365, data_gate)` | `c / max(c) over (... 365 preceding and current row)` + `min(dd) over (... 120 preceding and current row)`(SQL:24, 28) | 筛:`mindd120 <= 0.5` | ✓ > 60 ⇒ 只许 data_gate ✓ |
| `listed_220 (220, data_gate)` | `rn >= 220`(SQL:38) | 上市时长 / 数据完整度门 | ✓ > 60 ⇒ data_gate ✓ |
| `atr14_stop (14, risk_scale)` | `avg(greatest(h-l, abs(h-coalesce(pc,c)), abs(l-coalesce(pc,c)))) over (... 13 preceding and current row)`(SQL:19) | 止损 = 进 − 2.5×ATR14,兼做风险刻度 | ✓ |
| `sma20_exit (20, exit)` | `avg(c) over (... 19 preceding and current row)`(SQL:17) | 出场触发:收盘破 SMA20 | ✓ |

`house_rules.lookback_problems(HOUSE_RULES["lookbacks"])` 实跑 → **`[]`**(我用本分支的 `src/data/evaluation/house_rules.py` 导入脚本实测)。
CI 同一条(`tests/test_house_rules.py:120-127`)通过 ⇒ **10 个窗口的天数与作用全部如实,没有一个 > 60 天的窗口越界**。

### 1.3 门 —— ✓ 就是 `cycle_report.gate`

台账 L37459 登记的门:「当下周期 ln(升级版) − ln(生产版) ≥ 0 **且** luw_le(升级版, 生产版) ≠ False。全窗口只报不判(裁定是对这个周期的)」。
`src/data/evaluation/cycle_report.py:84-89` 的 `gate()` 逐字同式;脚本 `:175` 用 `CR.gate(rep, "U")`、`:173` 用 `CR.report(arms, base="P", hold="HOLD")`。
实测 `gate_U` = `{cycle_ln_vs_base_ge_0: false, cycle_luw_not_false: true, pass: false, whole_ln_vs_base: −0.5558, cycle_ln_vs_hold: −0.4834}` ⇒ **U 不过** ✓。

### 1.4 (a) 小结

✓ 唯一一条「不太行」是 0b 的「没配 ≤ 60 天的因」—— 不是违规,是**结论的射程**:这件只测了「反射角色换挡」,没测「因侧」。

---

## 2. (b) 取数 —— ✓

### 2.1 指纹

| 项 | 值 | 登记 | 判定 |
|---|---|---|---|
| `s956_candidates.sql` sha256 | 重算 = `4a0addb0e067f7daa95cb02ddb8f4e9e5bacb4588db9c3c8ab21ae547d05f184`(前 12 位 `4a0addb0e067`) | L37480 与 `s956_results.json.data_sql_sha12` 与私有 `.json.sql_sha12` 三处都是 `4a0addb0e067` | ✓ |
| `s956_rv2_cycle.py` sha256 | 重算 = `2d71ba80f04d…` | L37480 登记 `2d71ba80f04d` | ✓ |

### 2.2 窗口函数逐项同(机械 diff,不是眼观)

生产 `migrations/2026-11-05_r_tickets_validated_universe.sql:59-66` ↔ 私有 SQL:17-24,八行窗口子句**逐字同**:
`sma20`(19 preceding/current)、`sma200`(199/current)、`atr14`(13/current,`greatest(h-l,|h-pc|,|l-pc|)`)、`adv30`(29/current)、
`adv40p`(40 preceding…1 preceding)、`hh40`、`ll40`(同 adv40p 帧)、`dd = c / max(c) over (365 preceding and current row)`。
大币闸门的三个子句也同:`avg(lvl) over (199 preceding and current row)`、`count(*) over (199 preceding and current row)`、
`exp(sum(ln(1+ret)) over (order by d))`。
研究 SQL 多出的两个子句(`r60`、`m60`)生产没有 —— 它们是本件要测的 60 日相对强弱,不是抄错。

### 2.3 宇宙与候选条件

| 项 | 生产 | 私有 SQL | 判定 |
|---|---|---|---|
| 宇宙 `uni` | `migrations/…:43-45`:`kind='coin' or (kind is null and dead_from is not null)` ∩ `ohlcv_daily.source='binance_hist'` | SQL:6-8 同 | ✓ |
| 排除 + 价格有效性 | `not in ('USDC','BTCDOM','DEFI')` 且 `c > 0`(:54) | SQL:13 同 | ✓ |
| 序列 | `perp_bv_daily`(:53) | SQL:12 同 | ✓ |
| `rn` 基准 | `row_number() over w + coalesce(p.n_before,0)`(:52)+ `pre` 计数窗口外行数(:47-49) | 全历史直接 `row_number() over w`(SQL:11) | ✓ 同一行号(生产只是把窗口外的行补回去)。**△ 唯一的偏口**:生产把 `c <= 0` 的行也计入 `rn`,研究 SQL 先滤掉 `c > 0` 再编号 ⇒ 若 `perp_bv_daily` 有 `c<=0` 的行,两边窗口起点差几行。未核(本轮 MCP 无查库权限);量级可忽略 |
| 候选条件 | `rn>=220 ∧ adv30>=5e6 ∧ mindd120<=0.5 ∧ (hh40-ll40)/hh40<=0.40 ∧ c>hh40 ∧ c>sma200 ∧ dv>=2*adv40p`(:72-73) | SQL:38-39 同,但 `c>sma200` 拆成单列 `a200`(= `f2.c > f2.sma200`,SQL:36) | ✓ 基础形态逐字同,趋势挡拆出来当被测变量 |
| `atr14 > 0` | 插入时(`:148`) | `cand` 里(SQL:38) | ✓ |
| 大币闸门 | `gate_open = (n < 200 or lvl > sma)`(:80-84) | SQL:31-32 同 | ✓ |

**未来函数检查**:研究 SQL 的 `maj` 没有生产那句 `d <= p_to`,但 `lvl` 是按 `d` 的累积和、两处滚动窗都只看 ≤ 当天 ⇒ 不构成未来函数 ✓。
`cand` 限 `d <= '2026-11-29'`、`fwd` 只取 `b.d > signal_d` ⇒ 无泄漏 ✓。

### 2.4 r60 与大币 m60 的算式 —— ✓

两者是**同一个算式**:`当期 ÷ 60 根前 − 1`。币:`c / nullif(lag(c,60) over (partition by symbol order by rn),0) - 1`(SQL:25);
大币:`lvl / nullif(lag(lvl,60) over (order by d),0) - 1`(SQL:30)。60 天 ≤ 60 天上限 ✓。
(注意:60 是**日线根数**,不是日历天。)

### 2.5 截断规则不会截掉出场那根 —— ✓(三条规则逐条推)

私有 SQL:47-50 `cut`:`kmax = least(min(k) filter (l <= stop), min(k) filter (c < sma20) + 1, 121)`。

1. **止损触及**:止损在第 k 根触发 ⇒ 出场就在第 k 根 ⇒ `kmax >= k` ⇒ 第 k 根留着 ✓。
2. **立旗后下一根**:第 k 根收盘破 SMA20 ⇒ 生产是**下一根开盘出**(生产:98-103,`exit_flag` 后次日按 `b.o` 平)⇒ 出场根 = k+1 ⇒ `kmax` 取 `k+1` ⇒ 留着 ✓。
3. **121 根**:生产满 120 根按收盘出(生产:125-129,`bars_held >= 120`)⇒ 最多活到第 121 根(第 120 根收盘立旗 ⇒ 第 121 根开盘出);
   `kmax` 的 121 封顶正好覆盖 ✓。生产里票**活不到第 121 根**,除非第 120 根收盘立旗 —— 那时 `kmax = 121` 恰好留到出场根 ✓。

`s954_rv2_no200.py:218-225` 的 selftest 直接断言了这两个边界(120 根 + 第 120 根立旗 ⇒ `sma20` 出场在第 121 根);
`ticket_path` 的顺序(先 no_data → 再 flag → 再 stop → 再 sma → 最后 time,`:62-75`)与生产逐日顺序同 ⇒ 我跑 `--selftest` → `selftest ok` ✓。

**再查一遍数据侧**:私有 `.json` 里逐行查「被 `signal_d + 200` 日历窗截掉、而该币之后仍在打印」的票 ⇒ **0 张** ✓
(`ds[-1]` 从不等于窗边界)。行内保留根数 < 121 是因为票在到达 121 根之前就出场了,不是被截 ✓。

### 2.6 资金费 = binance_perp 8h 平均 × 次数 —— ✓

`v_funding_daily` 现在指到 `funding_daily` 表(`migrations/2026-11-14_funding_daily.sql:109-110`),该表由
`funding_daily_recompute`(:41-63)与回填(:102-106)生成:`venue='binance_perp'`、`(funding_time at time zone 'UTC')::date`、
`avg(funding_rate)`、`count(*)`。所以 **`funding_rate` = 当日各期费率的平均、`n` = 当日期数** ⇒ 私有 SQL 的
`funding_rate * n`(= `SQL:52`)**就是当日各期费率之和** = 「8h 平均 × 次数」✓(Binance 永续每天 3 期,`n` 通常 = 3)。
多头付正费率 ✓(脚本 `:130`/`:135` 是 `pnl -= units * c * fu[i]`)。

---

## 3. (c) 账户 —— △(口径全对,两处未声明的小不一致 + 一条已写明的替身)

逐行对 `account()`(`s956_rv2_cycle.py:95-144`)与台账 L37484/37472 登记的口径:

| 登记口径 | 代码 | 判定 |
|---|---|---|
| 10 个槽位,纸面先到先得 | `SLOTS = RV2["slots"] = 10`(`house_rules.py:25`);按 `(signal_d, symbol)` 排序入场,满槽 → `skipped`(`:100-110`) | ✓ |
| 每票风险 = 进场日权益 × 0.75% | `RISK = RV2["risk_per_ticket"] = 0.0075`(`house_rules.py:27`);`units = RISK * eq0 / (entry_px - stop_px)`(`:111`) | ✓ |
| 总名义 ≤ 80% 权益 | `CAP = RV2["notional_cap"] = 0.80`;`room = 0.8*eq0 − Σ units×mark`(按收盘 mark,`:112`);放不下就缩到放得下(`:113-117`) | ✓ |
| 进出各 0.2%(来回 0.4%) | `HALF_COST = 0.002`;进场 `pnl -= units*entry_px*0.002`(`:118`)、出场 `pnl -= units*exit_px*0.002`(`:128`)⇒ 与单票 R 的 `COST = 0.004`(`s954_rv2_no200.py:46,88`)一致 | ✓ |
| 逐日按收盘记账 | `:132-136`:`pnl += units*(close − 上日 mark)`,mark 推进到当日收盘 | ✓ |
| 资金费只扣持有到收盘的那几根 | `with_funding:66`:`held = 0..出场根`,**只有「按收盘出场」(time / no_data)含出场根**;止损 / 破 SMA20 的出场根不持有到收盘 ⇒ 不扣 ✓ 与 docstring `:10-11` 一致 | ✓ |
| HOLD 用大币指数替身 | 脚本 docstring `:12` 明写「持有基准 HOLD = 大币 PIT 市值指数(① 的回放只从 2023 起;全窗口用它当替身)」;台账 L37502 也写了 | ✓ 已写明(**但替身 = 闸门用的同一条序列**,见 §6 L3) |

**△ 两处口径小不一致(不影响结论,建议写进限制)**:

- **L5 资金费的计价基准两套**:单票表的 `fund_r = f * entry_px / risk`(以**进场价**折 R,`:71`),
  账户按**当日收盘**折(`units * c * fu[i]`,`:130`/`:135`)⇒ 台账「资金费 R/票」那一列与账户里的资金费支出**不是同一个数**(二阶差)。
- **L6 `c <= 0` 行的 rn 基准**(见 §2.3):生产计入、研究 SQL 先滤,未查库核实。

**一处可核的强项**:账户逐日收益与账本完全对得上 —— `account.s200_on` = `taken 309 / skipped 470 / scaled_to_cap 2 / end_equity 3.2224`,
`rs60_on` = `285 / 208 / 0 / 1.8484`,`none_on` = `347 / 632 / 1 / 3.3002` ⇒ 与成绩单的 `total`(+2.2224 / +0.8484 / +2.3002)一致 ✓
(1 + 3.2224 = 4.2224 = 1 + 2.2224 ✓)。

---

## 4. (d) 报数 —— ✓(台账表每一格与 JSON 逐项一致)

台账 L37486-37494 的结果表 **8 列 × 6 格 + HOLD 行**,逐项对 `s956_results.json`:

| 格 | 票(全/周期) | 净平均 R(周期) | 资金费 R/票 | 账户 ln 全/周期 | 对生产 ln(周期) | 最大回撤 |
|---|---|---|---|---|---|---|
| P 生产(200 日线 × 有) | 778 / 718 ✓ | +0.38 ✓ | 0.03 ✓ | +1.17 / +0.83 ✓ | — | −27% ✓ |
| U(60 日相对强弱 × 有) | 493 / 479 ✓ | +0.16 ✓ | 0.01 ✓ | +0.61 / +0.59 ✓ | −0.24 ✓ | −33% ✓ |
| 无单币挡 × 有红旗 | 978 / 910 ✓ | +0.46 ✓ | 0.03 ✓ | +1.19 / +0.83 ✓ | −0.003 ✓ | −30% ✓ |
| 200 日线 × 无红旗 | 870 / 779 ✓ | +0.36 ✓ | 0.02 ✓ | +1.09 / +0.88 ✓ | +0.05 ✓ | −28% ✓ |
| 60 日相对强弱 × 无红旗 | 765 / 639 ✓ | +0.06 ✓ | −0.01 ✓ | +0.20 / +0.34 ✓ | −0.49 ✓ | −34% ✓ |
| 无 × 无 | 1308 / 1104 ✓ | +0.34 ✓ | 0.02 ✓ | +0.69 / +0.51 ✓ | −0.32 ✓ | −33% ✓ |
| 持有大币指数(替身) | | | | +1.57 / +1.07 ✓ | +0.24 ✓ | −77% ✓ |

(核对源:`report.whole/cycle` 的 `ln`/`ln_vs_base`/`max_dd`,`tickets[k].whole/cycle` 的 `n`/`mean_r_net`/`fund_r_mean`。
最大回撤在两个窗口里相同,故该列无歧义。)

判语也逐条对得上:

- 「**U 不过**」✓ ⇒ `gate_U.pass = false`(周期 ln 超额 −0.2424 < 0;回本时间不可评 ≠ False)。
- 「账户 ln 对生产 **−0.24**」✓(`ln_vs_base = −0.2424`);「配对块自助分不开,**p(U ≥ P) = 0.16**」✓
  (`ab_cycle_vs_base.U`: `verdict "分不开"`、`p_b_ge_a = 0.1565`、`ci95_log_diff = [−0.744, +0.201]`、`underpowered = true`)。
- 「回本时间不可评(**两边 2026-10-11 起都在水下**)」✓(P 与 U 的 cycle 段 `underwater.censored_from` 都是 `2026-10-11`,`luw_le_base = None`)。
- 「10 槽位在 P 里挡掉 **470 / 779** 张」✓(`taken 309 + skipped_slots_or_cap 470 = 779` = 778 张已平 + 1 张未平)。
- 读法 1 的「**118 张 +0.54R** / **403 张 +0.74R**」✓(`u_vs_p_diff`: only_in_U n=118 mean +0.5377;only_in_P n=403 mean +0.7431)。
- 读法 4 的「大币 **−50%**(ln −0.70),R-v2 **+0.26**」✓(段 `2025-10-10 → 2026-02-05`: HOLD ln −0.697 ⇒ −50.2%;P ln +0.255)。

---

## 5. (e) 读法 1–5 —— △(数字全对;1 与 3 的措辞比数据能支撑的更硬,2 与 5 成立)

### 读法 1「60 日相对强弱是错的挡 …… 反而更差」—— △

数字对(118 / +0.54、403 / +0.74)。**但这两句摘要是被一张票撑起来的**:
`only_in_U` 的 118 张里,ZEC(信号 2025-09-07)**一张就 +72.92R**,占该子集合计(+63.44)的 115% ⇒ 去掉 ZEC 剩 117 张 **−0.08R**;
`only_in_P` 的 403 张里 ZEC 有 4 张共 +70.63R ⇒ 去掉后 399 张 **+0.57R**。
⇒ 方向其实**比台账写的更狠**(U 独有票 −0.08 对 P 独有票 +0.57,差 0.65R;台账用 0.54 对 0.74 只差 0.20R),
但**引用的那两个数本身是单票事件**;而且脚本对这两个子集差**没做任何检验**(账户层同一张成绩单判「分不开」,p=0.16,CI 跨 0)。
⇒ 决策上「不用 U」站得住;**措辞「是错的挡」应改成「测不出好处(账户层分不开),票层独有子集更差(单票主导)」**。

### 读法 2「单币自己的 200 日线几乎没有边际价值」—— ✓

数字全对:票更多(978 vs 778,+26%)、单票更好(+0.4553 对 +0.3763,周期)、账户全窗口 +0.0239、周期 −0.0030。
账户层 Δ 的**统计口径**也在成绩单里:`none_on` 的配对块自助 `p_b_ge_a = 0.516`、CI `[−0.318, +0.339]`、`verdict "分不开"`
⇒ 「边际效用不高」成立(Jazz 原话)。
要补一句:**票数 +26% 不是价值**,10 槽位会把这多出来的 200 张差填进去(none_on taken 347 / skipped 632 对 P taken 309 / skipped 470)——
真正可比的是账户 ln,而账户说是平手。

### 读法 3「值钱的是大币指数的 200 日线红旗」—— △

数字全对(去掉红旗:周期 −0.3207、全窗口 −0.4791),机制也对(红旗 = 大币指数在 200 日线下就不开新多头)。
**但同一张成绩单对 none_off 的判语是「分不开」**:`p_b_ge_a = 0.109`、CI `[−0.771, +0.164]`、`underpowered = true`。
⇒ 数据支持的是「**去掉它没测出好处**」,而不是「**它值钱**」。这个措辞差别会误导下一个读的人去动那条闸门。

### 读法 4「2025-10-10 → 2026-02-05 那段 …… 几乎全是 ZEC 一张」—— ✓

可核:该段内**平仓**的票只有 **11 张**,其中 ZEC(2025-09-07 进、2025-11-22 出)**+73.52R** 一张独大(其余最大 +2.65,
其余 9 张合计约 −4 R)⇒ 「几乎全是 ZEC 一张」✓。
**但要说清**:这条只在**票层**成立 —— 账户层拿到的未必是同一批票(10 槽位会挤掉别的),而 `s956_results.json` 的账户摘要只存
`taken/skipped/scaled_to_cap/end_equity`,**没有逐票入场记录** ⇒ 账户层的任何「几乎全是某一张」都不可核(见 §6 L4)。

### 读法 5「『无单币挡 × 有红旗』不是登记的 U,不能直接用」—— ✓(成立且必要)

预注册 L37466 写死「每件只登记**一个**事先写死的升级版 …… 另报 3 × 2 格(…… )作诊断,门只判 U 对 P」;
脚本 `:43` 也写着「只报不判」⇒ 读法 5 与登记完全一致 ✓。**这条把读法 2/3 的诱惑封住了** —— 最好的那一格不是登记的 U,
按登记不能从这次回放里拿来用;要走就另登记、进名册纸面前向(⓪ 当闸),由 Jazz 定。复核结论:**读法 5 必须保留在台账里**。

---

## 6. 漏掉的限制(台账 L37502 只写了三条:槽位排序依赖、HOLD 替身、分不开 ≠ 相等)

| # | 漏掉的限制 | 证据 |
|---|---|---|
| **L1** | **单票集中度**:ZEC 一张 +73.52R = P 周期合计(+270.1R)的 **27%**(全窗口 23%),`top1_share = 0.105`。去掉 ZEC,P 周期净平均 R 从 +0.38 掉到 **+0.27**(none_on 去掉 ZEC 仍有 +0.375 ⇒ 读法 2 不翻,但集中度这件事本身没写) | `tickets.*.sum_r_net` / `mean_r_net` / `top1_share` |
| **L2** | **资金费缺口静默**:私有 SQL 算了 `n_nofund`(没有资金费行的根),脚本从头到尾**没用它** —— TLM(2022-04-01)6 根全缺、LOKA(2025-07-10)121 根里缺 110 根,合计 **116 / 27,881 根(0.4%)按 0 扣**。总量小,但「哪几根没扣」没报 | 私有 `.json` 的 `n_nofund`;脚本全文无 `n_nofund` |
| **L3** | **闸门与基准同序列**:HOLD 替身 = `style_index_pit_daily` style='majors' weighting='cap'(私有 `.json` 的 `majors_sql`),**大币闸门用的也是同一条序列** ⇒ P / 无 相对 HOLD 的优势有一部分是同义反复(闸门躲开的正是基准自己跌的那段)。台账只写了「用替身」,没写「替身 = 闸门那条序列」 | 私有 `.json.majors_sql` 与 SQL:29-34 |
| **L4** | **账户结果不可逐票拆**:`account` 摘要只有 taken/skipped/scaled/end_equity,没有逐票入场 ⇒ 读法 4 的归因只在票层可核 | 脚本 `:144` |
| **L5** | **资金费计价基准两套**:单票表 `fund_r` 用进场价折 R,账户按当日收盘折 ⇒ 「资金费 R/票」与账户的资金费支出不是同一个数 | 脚本 `:71` 对 `:130`/`:135` |
| **L6** | **`c <= 0` 行的 rn 基准**:生产把这类行计入 `rn`,研究 SQL 先滤掉 ⇒ 两边窗口起点可能差几行(未查库核实,本轮 MCP 无权限) | 生产 `:47-52` 对 SQL:11-13 |

---

## 7. 需要 @seth 做的 / 回答的

1. **抄进台账的两条**:L1(单票集中度:一张 ZEC = 周期合计 27%)与 L3(基准 = 闸门同一条序列)建议并进 S-956 的限制;
   读法 1、3 的措辞按 §5 改软(「分不开」而不是「是错的挡」/「值钱」)。**这两处是判语,不动数字**。
2. **要不要为 none_on 那一格另立预注册**:读法 5 说不能直接用;若要往下走,需要「另登记 + 进名册纸面前向(⓪ 当闸)」——
   这是 Jazz 的领域(策略取舍),我不动。
3. **需查库一件小事**:`perp_bv_daily` 里 `c <= 0` 的行数(⇒ L6 生产与研究的 rn 基准是否逐行相同)。本轮 MCP `execute_sql` 没权限,没查。
4. **没缺函数**:零分布 / 配对块自助都走的 `cycle_report → apparatus.ab_test` ✓,没有另起炉灶;也没手写零分布或盈亏。

---

## 8. 我做了什么 / 交付在哪 / 卡的状态

- **交付**:本文件 `docs/research/T-464_rule_check.md`(分支 `lane-a/T-464`)。
- **没有**:没有重算、没有改脚本、没有登记情景(卡 acceptance ②)。
- **卡**:T-464 → `in_review`,notes 写测得的值。
