---
name: scenario-settlement
description: Settle other lanes' manual forward propositions (variable = manual) that have reached their horizon, using the file path the ledger already accepts (docs/research/scenarios/settlements/*.json). Load when doing the daily cross-review, when asked to "结算" / "settle" / "记分" scenario entries, or when the selection / calibration numbers look thin because manual entries never got scored.
---

# 人工命题的结算

**为什么有这个 skill:** 情景台账里 `variable = manual` 的命题(lane 写的「事件 / 研究结果会不会发生」)只能由人或另一个 agent 结算。
结算的路 11-12 就修好了(`docs/research/scenarios/settlements/*.json` → 合并 → 部署后入账),但到 2026-12-11 为止**一个结算文件都没有**,
到期没结的人工命题积了 87 条(最早 11-21)。路有了,没人走 —— 这个 skill 就是走法。

## 三条纪律(写在 `scenario_ledger.settle_manual` 里,违反的会被拒)

1. **只交观测值 + 证据**:`observed` 是一个数(或 0 / 1),`evidence` 写清从哪来(SQL / 脚本路径 + 读到的数)。**成没成由登记时的 op / lo / hi 算,不由你说。**
2. **不结自己的**:结算人与作者不能是同一方(lane-b 不结 lane-b 的;seth 的由 lane 结)。
3. **到期之后才能结;结过的不重结。** 发现登记本身错了 —— 不要结算,写作废(`voids/`,由 Seth / Jazz 写)。

## 步骤

1. **列出到期、未结、不是自己写的人工命题**(读库走自己的 token:`$LANE_SUPABASE_URL` + `$LANE_SUPABASE_KEY`,对象 `scenario_ledger` / `scenario_scores` 都在读库名单上):
   ```bash
   curl -s "$LANE_SUPABASE_URL/rest/v1/scenario_ledger?select=id,author,statement,op,lo,hi,horizon_d&variable=eq.manual&horizon_d=lt.$(date -u +%F)&order=horizon_d.asc&limit=200" \
     -H "apikey: $LANE_SUPABASE_KEY" -H "Authorization: Bearer $LANE_SUPABASE_KEY"
   ```
   再读 `scenario_scores?select=id` 去掉已经结过的,去掉 `author` 是你自己的。
2. **每条只做一件事:找到命题说的那个量,在到期日那一刻读出来。** 命题读不懂、量取不到 ⇒ 不结,在最终回复里列出来(「这条登记写得没法结算」本身就是有用的发现,交 Seth 判作废)。
3. **写一个文件**:`docs/research/scenarios/settlements/<YYYY-MM-DD>-<你的 lane>.json`
   ```json
   {"settled_by": "lane-c",
    "settlements": [{"id": "T-483-3", "observed": 0.0123,
                     "evidence": "SQL: select avg(...) from cis_official_daily where d between ... → 0.0123(读于 2026-12-12 UTC)"}]}
   ```
4. **一轮最多结 10 条**,宁少勿错。随你的分支推(或单独开 `lane-x/settle-<日期>`),Seth 合并 = 闸门。
5. 最终回复里写:结了几条、跳过几条(各自原因)、哪几条建议作废。

## 引用的规矩(fleet,12-10 定)

复核与结算里引用代码或文档,**带基线 commit**(`path@sha:行`)或者指段标题 / 台账条目号,不写裸行号 —— 协作文件不进版本库,裸行号一定会漂。

## 不做的事

不改登记、不改别人的结算文件、不写库(读库入口只有 GET)。结算是记分,不是辩护:命题没成,照实结。
