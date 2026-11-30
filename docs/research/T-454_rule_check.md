# T-454 复核:Project X 两条臂(PX_T25_X1 / PX_Z0)的实现 = 登记的那一版?

**范围**:只对规则与算式,不重算;不重跑生产、不改代码与测试、不评价这张票的方向。
**基线**:`origin/main` @ `508f410f`("feat(forward): Project X adds two arms")。
**登记原文**(逐条引用):
- 台账「Project X 加两条臂」`REFUTATION_LEDGER.md:36965–36970`
- 台账「Project X ⓪ 票的参数由 Jazz 确认」`REFUTATION_LEDGER.md:36973–36974`
- `docs/RULEBOOK.md:50–62`「Project X(放开波动的那一套,Jazz 11-30)」
- `docs/SPINE.md:59, 590`
**被核代码**:`src/data/universe/project_x.py`(226 行)、`src/data/universe/forward_books.py`、`src/data/universe/flex_alloc.py`、`src/data/signals/multiplier.py`、`docs/research/s945_semis_rebound.py`、`tests/test_project_x.py`、`scripts/supabase_forward_books.sql`。

---

## (a) PX_Z0(⓪ 票臂)—— 逐条

| 登记原文 | 实现(行号) | 判定 |
|---|---|---|
| 「**进场 = 2026-11-30 收盘**」 | `ticket_path`:`after = idx[idx.index >= Timestamp(entry)]`;`e = after.index[0]`;`base = after.iloc[0]` —— 进场日当天或之后**第一个有收盘**的日子(`project_x.py:61–65`) | ✓ |
| 「**认错线 = 篮子收盘 ≤ 进场 × 0.92**」 | `cum = after.iloc[1:]/base − 1`;判 `c <= t["stop"]`(`:66`, `:69`) | ✓ |
| 「**目标 = 收盘 ≥ 进场 × 1.20**」 | 判 `c >= t["target"]`(`:71`) | ✓ |
| 「**期限 = 10 个交易日**(…到 12-14 收盘)」 | `elif k >= t["horizon"]`,k 从 1 数**进场之后**的收盘(`:73`) | ✓ |
| 「**先到哪条就在那天收盘平**」 | 顺序判 stop → target → horizon,命中即 break(`:68–76`) | ✓ |
| 「风险预算 = 账户的 5% ⇒ **名义 = 5% ÷ 8% = 62.5%**(上限 2 倍名义)」 | `notional_fraction = min(risk/|stop|, 2.0)`;`notional = p["f"] * n0`,n0 = **进场前**净值(`:53–54`, `:90–92`) | ✓ |
| 「**进出各 10bp**」 | `Z0_COST = 0.001`;进场日扣 1 份,平仓日再扣 1 份,持有期**不重复扣**(`:31`, `:94`, `:101–103`) | ✓ |
| 「平仓后不再触发重取」 | 只有 `p is None or p["exit_d"] is None` 才去补最新收盘(`:196–198`) | ✓ |
| 「Project X 账户净值(**没有票的日子现金收益 0**)」 | nav 初值 1.0;没有持仓的日子 pnl = 0(`:85`, `:104`) | ✓ |
| 「另记『**是否碰到 +20%**』」 | `touched_target = held.max() >= target`(`:79`),只放进 `run_extra` 返回值 ⇒ 落 ③ 的 `loop_attempt` detail(`:206`, `:222`),**没有写进 forward_book_* 表** | ◐ 落点在 detail(每轮覆盖),不是表里的历史行 —— 登记未指定落点 |

**实测(a)**(登记参数下跑纯函数):
- `notional_fraction = 0.625`(5% ÷ 8%),cap = 2.0
- 止损场景(篮子 +2% → −9%):`exit_d = 2026-12-02`, reason=`stop`,nav `0.9425` = 1 + 0.625×(−0.09) − 2×0.001×0.625
- 达标场景(+10% → +21%):`exit_d = 2026-12-02`, reason=`target`,`touched_target=True`,nav `1.13` = 1 + 0.625×0.21 − 2×0.001×0.625
- 期限场景:`exit_d = 2026-12-14`(与登记「到 12-14 收盘」一致),reason=`horizon`,nav `1.001875`
- 平仓后冻结:止损场景 12-03 / 12-04 = 0.9425 = 12-02 ✓;期限场景 12-14 之后不变 ✓

**登记空白 1 —— 同一根收盘同时满足两条时的先后**:登记只写「先到哪条就在那天收盘平」,**没写两条同时满足怎么办**。代码是 stop → target → horizon(`:69–74`)。但 stop(≤ −8%)与 target(≥ +20%)在同一量纲上**互斥**,不可能同一根同时满足;与 horizon 同日时**平仓日与盈亏完全相同**,只有 reason 字段不同 ⇒ 无数值影响。

**登记空白 2 —— 期限的「交易日」口径**:代码按**篮子共同交易日**计数(`cum` 的条目),不是全部股票的交易日。13 只数据齐全时实测落在 2026-12-14 ✓;若某只在窗口内缺收盘,10 个篮子日会跨过 12-14。

## (b) SEMI13 篮子 —— 逐条

| 登记原文 | 实现(行号) | 判定 |
|---|---|---|
| 「战场 = S-945 的 SEMI13(13 只美股半导体,**eodhd 复权收盘,等权、每日再平衡**)」 | `basket_index`:`DataFrame(closes).dropna().sort_index()` → `pct_change().iloc[1:].mean(axis=1)` → `concat([Series([1.0], idx[0]]), (1+r).cumprod()])`(`project_x.py:43–50`) —— 与 S-945 `basket()`(`s945_semis_rebound.py:38–42`)**逐字同一算法** | ✓ |
| eodhd 复权收盘 | `_basket_closes` 读 `ohlcv_daily?source=eq.eodhd`(`project_x.py:140`) | ✓ |
| **缺任何一只时是等、还是用剩下的算** | **登记没写**。S-945 = `dropna` 共同交易日(缺收盘的那天整个篮子不算,不是用剩下的算);代码同 dropna(`project_x.py:46`)。代码**多一层**:整只完全没数据 ⇒ 整票「等数据」,不拿 12 只算(`:189–190`) —— 安全方向 | ◐ 登记空白,实现取的是 S-945 那一种 |
| 篮子能刷新到 11-30 | 13 只**全部命中** eodhd 取数清单(`default_todo()` 310 条,13/13)⇒ `_basket_closes` 的 `refresh_one` 刷得到(`:146–153`) | ✓ |

**实测(b)**:13 只共同交易日 41 天(2026-10-01 → 11-27);`basket_index` 与手工重算**最大偏差 0.0**;篮子 11-27 相对 11-20 = +9.59%。库现状:SEMI13 13 只最新收盘 **2026-11-27**,ACWI 2026-11-27,XAUUSD 2026-11-30 ⇒ 11-30 的美股收盘尚未进库,**票的进场价要等今晚 eodhd 刷新**。

## (c) PX_T25_X1(组合臂)—— 逐条

| 登记原文 | 实现(行号) | 判定 |
|---|---|---|
| 「核 = 生产 `flex_alloc.dynamic_mix_nav`」 | `flex_nav` 直接调 `fa.dynamic_mix_nav`(`project_x.py:112`) | ✓ |
| 「**固定配比** T25(加密 30 / 股票 ACWI 30 / 黄金 XAUUSD 20,余 20% 现金收益 0)」 | `lambda h, d: dict(fa.BASE_T25)`;`BASE_T25 = {crypto .30, equity .30, gold .20}`(`project_x.py:112`;`flex_alloc.py:29`) | ✓ |
| 「**不按波动倒数配**」 | 同上,weights_fn 是常数,不调 `rb_weights` | ✓ |
| 「余 20% 现金收益 0」 | 不给 `cash_ret` ⇒ 现金腿 0(`flex_alloc.py:145`) | ✓ |
| 「与生产 flex_x1v **同腿**」 | `_flex_tradfi_legs(cutoff)` —— 与生产同一函数(`project_x.py:175`;`forward_books.py:273–300`;`FLEX_TRADFI = ACWI/XAUUSD`,`:261`) | ✓ |
| 「**同成本(20bp × 换手)**」 | `cost = fb.COST_CRYPTO = 20/1e4 = 0.002`(= 20bp)(`project_x.py:180`;`forward_books.py:29`) | ✓ |
| 「**同 21 个共同日调仓**」 | `reb = fb.FLEX_REB_DAYS = 21`(`project_x.py:180`;`forward_books.py:49`) | ✓ |
| 「加密腿 = Project X 的 **PX_CORE_X1** 净值(不是生产的 CORE_X1V)」 | 读 `forward_book_nav?book=eq.project_x` 且 `arm == "PX_CORE_X1"`(`project_x.py:165`, `:169`) | ✓ |
| 「从 **PX_START**(11-30)起」 | `start = pd.Timestamp(fb.PX_START)`(`project_x.py:180`);`PX_START = "2026-11-30"`(`forward_books.py:91`) | ✓ |
| 对照:生产的 RB_T25 / T25_K | 生产 T25_K 走**同一个核** `dynamic_mix_nav` + `BASE_T25` + 同 reb/cost(`forward_books.py:381`, `:405`) ⇒ 对照口径一致(差只在加密腿与起点) | ✓ |

**核的记账差(探索性)**:`dynamic_mix_nav` 在调仓日**先算当日收益(用漂移后的旧权重)再扣换手成本**(`flex_alloc.py:145–152`);生产的 `mix_nav` 是**先扣换手成本(用旧权重)再用新权重算当日收益**(`forward_books.py:249–253`)。两条臂各自内部自洽,但同一核下 PX_T25_X1 与生产 T25_K 的净值**不会逐点相等**(差在调仓日那半天)。登记只要求「同腿、同成本、同周期」,没要求逐点相等 ⇒ 不判错。

## (d) 写入 —— 逐条

| 要求 | 实现(行号) | 判定 |
|---|---|---|
| 只写 book = `project_x` | nav / holdings 行都用 `fb.PX_BOOK`(`project_x.py:181`, `:212`, `:216`) | ✓ |
| nav 只追加 done_last 之后、≤ cutoff 的天 | `append_rows`:`ds <= cutoff and not (done_last and ds <= done_last)`(`:121`) | ✓ |
| 写过的天不改 | 同上;`done_last` 取自库里每臂最大 d(`:165–168`) | ✓ |
| holdings 的键与 on_conflict 对上唯一约束 | `on_conflict = "book,arm,as_of,key"` = 表主键 `(book, arm, as_of, key)`(`:217`;`scripts/supabase_forward_books.sql:6`) | ✓ |
| nav 的 on_conflict | `"book,arm,d"` = 主键 `(book, arm, d)`(`:217`;sql:9) | ✓ |
| 失败隔离:`run_project_x` 的 try | `try: extra = await _px_extra(cutoff) except Exception` ⇒ 另两条臂写不进去**不拖垮趋势臂**(`forward_books.py:432–435`) | ✓ |
| 失败隔离:③ 循环里的 try | `multiplier.py:509–513` 单独 try ⇒ project_x 写不进去**不影响 ③ 与 tom** | ✓ |
| cutoff 的日期语义(③ 用昨天 UTC) | `target = pd.Timestamp.now(tz="UTC").tz_localize(None).normalize() − Timedelta(days=1)`(`multiplier.py:473`)⇒ 昨天 UTC 自然日,与 CLAUDE.md 5c 一致 | ✓ |
| 第一行什么时候写出来 | `cutoff <= PX_START` ⇒ 等;故 11-30 那行在 **12-02 UTC**(cutoff=12-01)才写(`project_x.py:163`;`forward_books.py:449`)⇒ 与 SPINE「第一行 12-02 UTC」一致 | ✓ |

**登记空白 3 —— cutoff 是自然日,不是「美股收盘的 trade_date」**:周末 cutoff 落在周末,靠 `ds <= cutoff` 过滤 ⇒ 实际最后一行是最后一个有数的日子 ✓ 等价。但 `_basket_closes` 的 `want = last_weekday(cutoff)` 只回退周末、**不管节假日** ⇒ 美国假日那天 stale 判定恒真 ⇒ 每轮都触发 13 只 eodhd 整段重取(性能,非正确性)。

## (e) 测试钉住 / 没钉住

`python3 -m pytest tests/test_project_x.py` → **7 passed**。

**钉住了**:票的登记参数(id / quote / entry / stop / target / horizon / risk / 13 只篮子);名义 = 风险 ÷ |认错线| 与 2 倍上限;先到先平四态 + 数据未到 ⇒ 等;账户净值(进场只付进场成本、平仓日进出两次成本、平仓后冻结);组合臂 = 生产核且权重恒 BASE_T25(逐点相等);只追加(cutoff 之后不写、写过的不改);只写 project_x 的行;平仓后不再重取、还开着才去补。

**没钉住**(登记里的规则,测试没有断言 —— 只指出,不改测试):
1. **篮子算法**:没有把 `basket_index` 与 S-945 `basket()` 对照的测试;等权 / 每日再平衡 / 共同交易日三个特征都没有独立断言。
2. **缺一只时怎么办**:没有测试。
3. **20bp / 21 日**:测试用的是 `fb.FLEX_REB_DAYS` / `fb.COST_CRYPTO` **常量本身** ⇒ 常量被改,测试跟着改,不会报警。
4. **加密腿读本账 PX_CORE_X1 行**:只有「notes 里出现 PX_CORE_X1」这一条间接断言;没断言读的是 `book=project_x` / `arm=PX_CORE_X1`。
5. **失败隔离**:run_project_x 的 try、③ 的 try,都没有测试。
6. **holdings 的键**:只断言 `as_of` 列表;没断言 `key` = 票 id、`weight` = f,也没断言 on_conflict 与表主键一致。
7. **cutoff 语义**(昨天 UTC):没有测试。
8. **「没有票的日子现金收益 0」**:没有单独断言(平仓后冻结间接覆盖)。
9. **名义 × 进场前净值**:只有一张票的测试;「多票时第二张票用第一张票之后的净值」没钉。
10. **「另记是否碰到 +20%」**:touched_target 有断言,但记到哪里(detail,不是表)没钉。

## 结论

(a) ✓(两处登记空白,无数值影响)· (b) ✓(缺一只的口径登记空白,实现取 S-945 那一种)· (c) ✓(核记账差属登记未要求项)· (d) ✓(cutoff 自然日与假日重取为登记空白/性能项)· (e) ✗ 十条登记规则没有测试钉住。
**没有发现实现与登记相抵触的地方**;阻断第一行的不是规则,而是数据:SEMI13 13 只最新收盘 2026-11-27,11-30 的美股收盘尚未进库。
