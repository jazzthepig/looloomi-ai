# T-453 —— S-944(第四条腿:TLT / TIP / SLV 判,EEM / EFA / IWM 只报)的设计复核:只对规则与算式,不重算

- **复核对象**:台账「S-940 – S-943 共用口径」(`REFUTATION_LEDGER.md:36820–36828`)、S-942 预注册(`:36847–36854`)、S-944 预注册(`:36889–36897`)、S-944 结果(`:36899–36911`,标「未复核」)。
- **脚本**:`docs/research/s944_ma_fourth_leg.py`,**106 行,sha256 前 12 位 = `15ab5d2c573d`**(与卡上写的相同 ✓);它复用 `docs/research/s940_multi_asset.py`(**415 行,`53a0a52aec97`**,T-452 已核过同一份)。两个文件在主仓库工作区**仍未跟踪**(`?? docs/research/s944_ma_fourth_leg.py`、`?? docs/research/s944_results.json`),下面按主仓库路径引用;**本轮没有运行、没有改一行**。
- **对的生产件**:`src/data/universe/flex_alloc.py`(BASE_T25 / BOUNDS / rb_weights)、`src/data/market/tradfi_history.py`、`src/data/universe/world50.py`(MULTI_ASSET)、`docs/RULEBOOK.md`。
- **结论**:**(a) ✓ · (b) ✓(逐字相同)· (c) ✓(同一版,行号对照)· (d) ✗(台账表对、机器产物错)· (e) ✓(没漏写)**。

---

## (a) 数据 —— ✓ 六只 ETF 只读 eodhd,没接 yfinance

| 项 | 证据 | 结论 |
|---|---|---|
| 脚本取哪一只 | `s944:59-60`:`for s in JUDGED + REPORT_ONLY: leg = B.ser(j[f"eodhd:{s}"])` —— 六只(`s944:32-33`:TLT / TIP / SLV 判,EEM / EFA / IWM 只报)只经 **`eodhd:` 前缀**这一个键 | ✓ |
| 继承来的 yfinance 接缝路径是死的 | `s944:48` 调 `B.build(j)`;`s940:262-266` 里 `splice()` 只对 `("TLT","TIP","EEM")` 试 yf↔eodhd 接缝,结果落进 `B["extra"]`;而 s944 只取 `S["x1v"] / S["eq"] / S["gold"] / S["y"] / S["core"]`(`:50` `:54` `:64`)—— **从不读 `extra`** ⇒ 即使输入 JSON 里带着 `yf:*` 行,也没有一条臂会碰到它 | ✓ |
| 那份 eodhd 是什么 | `world50.py:155-159`:`MULTI_ASSET` 六只全 `price_source="eodhd"`、代码 `{t}.US`、cls `benchmark`;`tradfi_history.py:71` 把 MULTI_ASSET 放进**每周整段重取**清单;`:24` `START = "2015-01-01"`;`:49-63` 经 `get_eodhd_eod_range` + `eodhd_adjusted_rows`(**复权**)写 `ohlcv_daily`,`source='eodhd'`(`:37-43`) | ✓ 复权、2015 起整段那一份 |
| 库里的实测(只读;每页带 `order=`,`limit=1000` 逐页取) | 六只 eodhd 各 **2994 行,2015-01-02 → 2026-11-27**;窗口 2019-07-22 → 2026-11-27 内各 **1850 行、缺 70 个工作日** —— 六只**完全一样** ⇒ 那 70 天是节假日,不是个别缺行 ⇒ 六条臂同一条本日历,窗口可比 | ✓ |
| 库里还留着的那份 yfinance | TLT / TIP 2015-07-13 → **2026-10-09**,EEM / SLV → **2026-06-18**,**EFA / IWM 一行没有** —— 就是 S-942 说的「yfinance 那份不复权」(`:36882`);S-944 没用它 | ✓ |

**一条要记的(不是错)**:S-942 的接缝门槛(TLT / TIP / EEM「接缝不过 ⇒ 数据不可用,没跑」,`:36882`)现在**已经过时** —— 那三条的 2015 起复权价已经在 eodhd 里,S-944 直接用 eodhd 跑,不再走接缝。旧接缝路径仍在 `s940:262-266`,若以后再有人复用,它会拿**不复权的 yfinance** 对**复权的 eodhd** 比中位(约 0.91 – 0.96)⇒ 仍判「不可用」。这条路现在是死路。

---

## (b) 结构与 S-942 的 DUR4 逐字相同 —— ✓

`s944` 不重写核,直接调 `s940` 的函数;逐行对照:

| 项 | S-942(DUR4,`s940`) | S-944(`s944`) | 结论 |
|---|---|---|---|
| 三条腿 | `:274` `legs3 = {"crypto": S["x1v"], "equity": S["eq"], "gold": S["gold"]}` | `:50` 同 | ✓ 逐字 |
| 底 / 边界 | `:273` `base3, bounds3 = dict(FA.BASE_T25), dict(FA.BOUNDS)` | `:49` 同 | ✓ 逐字 |
| 四条腿的底 | `:293` `base4 = {**base3, "dur": 0.20}` | `:56` 同 | ✓ 30 / 30 / 20 / **20** |
| 四条腿的边界 | `:294` `bounds4 = {**bounds3, "dur": (0.10, 0.30)}` | `:57` 同 | ✓ 逐字 |
| 核 / 权重函数 | `:295` `run_rb({**legs3, "dur": B["agg"]}, base4, bounds4, cash_ret=y, start=j0)` | `:61` `nav, log = B.run_rb({**legs3, "dur": leg}, base4, bounds4, cash_ret=y, start=j0)` | ✓ 同一函数、同一参数位 |
| 核里是什么 | `:123-125` `run_rb` → `FA.dynamic_mix_nav(legs, lambda h, d: FA.rb_weights(h, base), reb=REB, cost=COST, start=start, cash_ret=cash_ret)`;`REB = 21` / `COST = 20/1e4`(`:52`) | 经 `B.run_rb` 同一路 | ✓ 生产核 + 生产权重函数,没改 |
| 现金按 y | `:278` `y = B["y"]` → `:295` `cash_ret=y`;`y = max(0, fed funds − 0.30pp)/100/365`,日历日(`:67-71`) | `:54`、`:55`、`:61` 同 | ✓ |
| 共同日 / J0 / 终点 | `:275-277` `common = pd.concat(legs3, axis=1).dropna().index`;`j0 = common[common >= J0_FROM][0]`;`end = common[common <= END][-1]` | `:51-53` 同(`B.J0_FROM` = 2019-07-22,`B.END` = 2026-11-27) | ✓ 同一窗口 |
| 状态 / 报告 | `:323` `state_at = states(B["core"], B["eq"])`;`:327` `report(..., "LIVE_Y", state_at, j0, SPLIT, end)` | `:64-65` 同 | ✓ |
| 参照臂 | `:290` `arms["LIVE_Y"] = run_rb(legs3, base3, bounds3, cash_ret=y, start=j0)` | `:55` `B.run_rb(legs3, base3, bounds3, cash_ret=y, start=j0)` | ✓ 同一条 |

`FA.BASE_T25 = {"crypto": 0.30, "equity": 0.30, "gold": 0.20}`、`FA.BOUNDS = {"crypto": (0.20, 0.40), "equity": (0.20, 0.40), "gold": (0.10, 0.30)}`(`flex_alloc.py:29` `:32`)⇒ 加一条腿后是 **30 / 30 / 20 / 20**、第四条腿边界 **(0.10, 0.30)**、其余三条腿边界原样保留 —— 与登记 `:36850` 逐字对上 ✓。

---

## (c) n1 – n4 就是 S-942 那一版 —— ✓(行号对照)

| 判据 | S-942(`s940:332-340`) | S-944(`s944:37-44`) | 结论 |
|---|---|---|---|
| n4 取块 | `:333` `[bl["ex"] for tag in ("D","H") for bl in rep[arm][tag]["_blocks"] if bl["state"] and bl["state"].endswith("e↓")]` | `:39` 同(只把 `rep942["DUR4"]` 换成 `X`) | ✓ ACWI 在 200 日线下的块,D + H 合起来 |
| n1 | `:338` `luw_le(Dd["H"]["luw"], L["H"]["luw"])` | `:41` `B.luw_le(X["H"]["luw"], L["H"]["luw"])` | ✓ 同一函数(`s940:179-183`:同高点日截断 ⇒ `None` 不可评) |
| n2 | `:338` `bool(Dd["H"]["ln"] >= L["H"]["ln"] - 0.02)` | `:41` `bool(X["H"]["ln"] >= L["H"]["ln"] - 0.02)` | ✓ 门槛 −0.02、参照 LIVE_Y |
| n3 | `:339` `bool(Dd["D"]["max_dd"] >= L["D"]["max_dd"])` | `:42` `bool(X["D"]["max_dd"] >= L["D"]["max_dd"])` | ✓ D 段,不深于 |
| n4 | `:339` `(None if m4 is None else bool(m4 >= 0))` | `:42` 同 | ✓ |
| 合取 | `:340` `tri_and([...])` | `:43` `B.tri_and([...])` | ✓ 同一函数(`s940:241-246`:任一假 ⇒ 假;无假而有 `None` ⇒ 不可判;否则真)—— 三值语义与登记 `:36827` 一致 |

差异只在**打包方式**:S-942 把 n1–n4 写在 `run()` 里(`s940:336-340`),S-944 抽成 `judge(rep, arm)`(`s944:37-44`)后复用 —— 算式、方向、门槛、参照全同。`m4` 的取整也一样(两边都 `round(..., 5)`)。

---

## (d) 「SLV 看过近亲」「EEM / EFA / IWM 只报」有没有被写成判定 —— ✗(台账表对,机器产物错)

**台账结果段对**(`:36899-36911`):

- SLV 那一行的行标就是 **「SLV(看过近亲)」**,近亲这个标记留在行标上 ✓;预注册 `:36892` 也写了「照样判,但结论标『看过近亲』」✓。
- 只报三条的 **判定列是「—」**(`:36907-36909`:EEM / EFA / IWM 行末),没有断言「不过」✓。

**机器产物错**:

- `s944:67` `only = {s: judge(rep, s) for s in REPORT_ONLY}` —— 复用同一个 `judge()`,而 `judge()` **一定会写 `pass`**(`s944:43`)。于是 `docs/research/s944_results.json` 的 `"report_only_same_ruler"` 段里,EEM / EFA / IWM 各带 **n1 – n4 四条判定 + `pass`**;实测 EEM:`n1 false, n2 true, n3 false, n4 true, pass false` ⇒ **产物里「只报」的三只被写成了「不过」这个判定**(只报三条在登记里是「不判、不挑」,`:36894`)。
- 脚本 stdout 同样打印(`s944:104` `print("ONLY", json.dumps(out["report_only_same_ruler"]))`)⇒ 控制台输出也带 `pass`。
- 「只报」这两个字**只存在于键名**(`report_only_same_ruler`)与台账正文里,产物本身没有「这条不判」的字段;反过来,**SLV 的「近亲」标记在产物里完全没有**(全文件搜不到「近亲 / 污染」类字段)⇒ 产物里 SLV 与 TLT / TIP 一视同仁,读产物的人拿不到「这一条看过近亲」这个前提。
- 台账结果段的**读法**(`:36911`)把只报三条一起写进了家族的结论句(「风险资产类腿(白银、非美股票、小盘)收益接近或略高,但回撤都更深」)—— 描述可以,但那一族的结论句现在混着只报臂。

**一句话**:台账表把两个标记守住了(行标 + 「—」),**产物没守住** —— 只报臂被写成判定、近亲标记整个丢失。要补的话:产物里给「只报」臂去掉 `pass` / `n1-n4`(或加 `"judged": false` 字段),给 SLV 加一个 `"contaminated": "见过近亲 XAGUSD(S-942 只报)"` 字段。这是**产物的字段问题**,不改算式。

---

## (e) HOUSE_RULES 的 varies 有没有漏写 —— ✓

`s944:25-31` 的声明:

| 键 | 内容 | 结论 |
|---|---|---|
| `layer` | 「组合层(账户):RBv2 的第四条腿换成候选 ETF(链上有代币化版本)」 | ✓ 与 S-942 的组合层一致 |
| `ruler` | 「账户口径,对 LIVE_Y:同 S-942 n1 – n4」 | ✓ 尺与参照都写死 |
| `uses` | `["EXPOSURE", "PORTFOLIO"]` | ✓ 名字都在 `house_rules.RULE_SETS` 里(`house_rules.py:33`),CI 会过 |
| `varies` | 两条:**第四条腿**「S-944:TLT / TIP / SLV 判,EEM / EFA / IWM 只报;底 30/30/20/20、边界 (0.10, 0.30)(同 S-942)」· **现金收益**「S-941:截断后的现金按 fed funds − 0.30pp 计息」 | ✓ 每条都带 S-编号(CI 要求),且**恰好是 S-944 真正改的两条** |

**为什么没有漏**:S-940 的 `varies` 有四条(`s940:39-42`),S-944 只列两条,因为另外两条**在这一族里没有被改**:「多资产的基准 = HOLD」是 S-940 的事(S-944 的参照是 LIVE_Y,没有 HOLD 臂,`s944:55`);「权重算法与组合层杠杆」是 S-943 的事(S-944 用生产 `rb_weights`、无杠杆,`s944:61` 经 `B.run_rb` ⇒ `FA.rb_weights`,`s940:125`)。其余现行规则(① 的 `cap_pit24`、X1V 臂参数 `rally/0.0/l20/True`、③ 敞口 [0,1]、调仓 21 日、换手 20bp)全部原样 —— 生产配置的两条断言在 `s940:44-46`,**在 import 时执行**,S-944 `import s940_multi_asset`(s944:21)时一并跑掉,没被绕过 ✓。

**一条小的(不改判定)**:`ruler` 里的尺引的是「DECISIONS 11-11 / 11-12」,而 S-930 之后尺的现行出处是 `docs/RULEBOOK.md`「尺」节;S-940 同一写法(`s940:37`),一家口径,不单挑这条。

---

## 限制 / 没核到的

- **没有重跑、没有改脚本、没有评价结果的数值**(卡 acceptance ②)。本报告只核规则与算式;`:36902-36909` 那张表的数我没有复算。
- **没有登记情景**(卡 acceptance ② 明写「不登情景」)⇒ 本卡**不附** `docs/research/scenarios/lane-a-T-453.json`。
- 脚本与 `s944_results.json` 仍在主仓库工作区**未跟踪** ⇒ CI 的 HOUSE_RULES 检查(`tests/test_house_rules.py:82-87` 扫 `docs/research/s*.py` 且编号 ≥ 929)扫不到它们;入库后才会被扫。
- (a) 的库内实测只做了**行覆盖与日历一致性**(六只 eodhd 的起止、行数、窗口内缺的工作日);**没有逐行比复权口径**(复权由 `tradfi_history.py:57` 的 `eodhd_adjusted_rows` 保证,是代码路径上的事)。

## 探索性 —— 需另立预注册、在新数据上过零信号对照

1. **六只 ETF 的 yfinance 序列已经陈旧**:TLT / TIP 停在 2026-10-09,EEM / SLV 停在 2026-06-18,EFA / IWM 干脆没有;同时 eodhd 那份是 2015 起整段、每天更新到 2026-11-27。要不要把多资产腿的 yfinance 源**退役**(避免以后有人拿它接缝)是一条独立的清理决定,不在 S-944 的范围里。
2. **S-942 的「接缝不可用」结论现在可以作废**:那三条(TLT / TIP / EEM)当初被判「数据不可用」只是因为没有 2015 起复权价;现在 eodhd 有了。若要复用旧接缝路径,得先把「接缝不可用」的口径改成「复权 eodhd 整段优先」,否则会一直报一条已经解决的问题。
3. **只报臂的字段设计**:产物里给「只报」臂一个 `"judged": false`、给 SLV 一个污染标记,是对「登记的标记要活到产物里」这件事的通用做法 —— 值得在下一族多资产研究开工前先定死,免得每族都重新犯。
