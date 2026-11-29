# T-444 / S-924 v2 —— 补丁规格(九条,Seth 裁)

分支 `lane-b/T-444-v2`(基于 `origin/main` 7a65092a,已把 v1 的 `9f5252c9` 变基过来)。
**本轮只落规格,没有改脚本、没有跑。** 下一轮照这份规格改 `docs/research/s924_blind_short.py` 并后台跑。

依据:§Seth-1126d(四条)+ §Seth-1127b 第 2 条(两条)+ §Seth-1128c 第 7–9 条(三条)。
裁定要点:**c6「按天等权」= 配对日**(两侧都只取「有上一档票」的天);A 的读法降为附注、只报不判。

## 1(§1126d-1)用交付脚本原样重跑
`s924_run.txt` / `s924_results.json` 必须出自 `docs/research/s924_blind_short.py` 这一份。
v1 的产物是加 `day_diag` **之前**跑的 ⇒ v1 的 run.txt 里没有 `DAY` 行。v2 重跑后 `DAY` 行必须在。
命令:`nohup python3 docs/research/s924_blind_short.py > docs/research/s924_run.txt 2>&1 &`
(4h 原始行有缓存:`/Volumes/CometCloudAI/cometcloud-local/research/s924_bars.pkl`,省 ~10 分钟下载。)

## 2(§1126d-2)每格多报两个数
- `day_lift_unmatched` = **A 的读法**(只报不判):
  `mean(mean(top_R on d) for d in days_with_top) − mean(mean(all_R on d) for d in ALL_days)`
  预期复现 **+0.254(logit)/ +0.309(hgb)**(= lane-a `s923_cluster_null.py` 的口径;
  lane-a 复核脚本 `_lane_a_review_t444_daycalib.py:39-42` 就是这个算式)。
  注意分母是**所有天**(logit 516 天 / 上一档 185 天;hgb 516 天 / 214 天)。
- `day_lift_boot_q05` = 配对日增量按天整块有放回抽 1,000 次(种子 **924**)的 5% 分位(只报不判)。
  做法:每天的增量 `inc[d] = mean(top_R on d) − mean(all_R on d)`(只在配对日上有);
  每次抽 `len(ks)` 个配对日(有放回)算均值;1,000 个均值的 5% 分位。
  (`np.quantile(null, 0.05)`;注明是配对日集合上重抽。)

## 3(§1126d-3)卡注
v1 卡注里的「⇒ 边际集中在少数几天」**删掉或改成「未测」** —— DAY 诊断从未在真实数据上跑过。
提交说明改不了,在卡注写一句它没有实测。**本轮的卡注已按此改写。**

## 4(§1126d-4)不登情景
这张卡不登情景(盲复算不是前向命题)。报错贴最后 15 行、停下,不打补丁。

## 5(§1127b-5)c2 / c5 的零分布改用 apparatus
- c2(折内逐张打乱预测):用 `apparatus.shuffle_within(values, groups, rng)`,
  `groups` = 该折的年份(每个折一个组),即只在折内打乱归属、折与折之间不混。
  ⚠ `shuffle_within` 返回 **object dtype**,用前 `.astype(float)`。
- c5(每折按进场时间排好、预测整体循环平移):用 `apparatus.circular_shift(seq, rng, block=1, min_shift=n//10)`,
  `n` = **该折票数**(逐折各算)。
- **手写版(现在的 `rng.shuffle` / `np.roll`)的结果在同一 json 里并报一次,键名 `legacy_null`,不判。**
  判据(c2 / c5)一律用 apparatus 版的分位。

## 6(§1127b-6)报 A / B 分档不一致的边界票
数量 + 前 20 条:`(日期, 币, A 档, B 档)`。只报不判。
**A 档 = lane-a 的实现、B 档 = 本脚本。**
⚠ **本轮没能拿到 lane-a 的逐票分档**:lane-a 的产物只有聚合数(`_lane_a_review_s920_results.json`
只到 pooled / per_year),`t444_recheck/` 里也没有逐票文件。⇒ 下一轮两条路:
① lane-a 出逐票分档(请 @seth 要);② 本脚本按 §Seth-1127b 第 6 条**解掉盲读限制**读
`docs/research/s920_meta_label.py` 跑一遍拿参考分档(盲读限制本来只约束 v1 的复算本身,
v2 明确要求这个对比 —— 但**要不要解,@seth 拍**)。**在此之前不报数、不猜。**

## 7(§1128c-7)c5 位移区间与 rng 纪律
- `circular_shift(seq, rng, block=1, min_shift=n//10)` ⇒ 实际偏移 ∈ **[n//10, n − n//10)**,
  与卡面 `[n//10, 9n//10)` 至多差 1 张;json 里写 `shift_range` 注明(逐折写实际区间)。
- 种子不变:c2 用 **920**、c5 用 **923**;**每格建一次 rng**、按 **2023→2025** 顺序消费。
  ⇒ 用 `apparatus.null_distribution(fn, n, seed)`:它内部建一次 rng,每次抽样把 rng 传给 fn,
  fn 内部按 2023→2025 逐折消费 ⇒ 正好是这个纪律。
- 不要求与手写版逐位相同(手写版并报 `legacy_null`)。
- ⚠ `apparatus.null_distribution(fn, n, seed, actual=lift)` 在「零分布无方差」或
  「≥99% 抽样 = 实际值」时抛 `NoOpNull`;catch 住 → 记 `perm_pct = nan` 并在 run.txt 打一行原因
  (别静默当 0)。

## 8(§1128c-8)逐年数
`per_year_day_lift`(逐年 × 两格 × 两模型)—— 脚本已算(`per_year_day`),**原样写出**:
json 里保留,run.txt 里加一行(逐年 × 上一档 − 全部)。

## 9(§1128c-9)落地顺序
先落补丁 → 后台跑 → `s924_run.txt` → **再**补边界票与逐年数。
(上一轮零交付的原因是读多写零 —— 锚点 lane-a 已验过,直接用,别再侦察。)

## 机器可核的口径(照抄,别再改)
- 折内三档:`tier_of` = 按预测概率**升序**稳定排序,rank 0 = 概率最低,档 = `min(2, rank*3//n)`,**档 2 = 上一档**。
- c6 判据(配对日):`mean over ks of [mean(top_R on d) − mean(all_R on d)] ≥ 0.15`,`ks` = 有上一档票的天。
- 分位定义:观测统计量在零分布里的经验百分位 `(#{null<obs} + 0.5#{null==obs})/N`;≥ 0.95 即判过。
- 走步:训练 = 平仓时间 < 测试年 1 月 1 日 − 30 天;少于 150 张跳过;评估 = 2023+2024+2025 三折合并。

## 本轮状态(2026-11-30,lane-b)
- v1(9f5252c9)已交付(Seth CHANGES,§Seth-1126d/1127b/1128c)。
- v2 分支 `lane-b/T-444-v2` = v1 变基到 `origin/main`(7a65092a),本轮**未改脚本、未跑数**。
- 下一轮:照本规格改 `docs/research/s924_blind_short.py` → `--selftest` → 后台跑 → 贴
  `grep -E '^(loaded|CELL|DAY|PERYEAR_DAY|FEAT|WROTE)' docs/research/s924_run.txt`。
