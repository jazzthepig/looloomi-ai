#!/usr/bin/env bash
# Preflight — the MANDATORY pre-push gate. The app must IMPORT and BOOT, not just
# compile. `py_compile` only checks syntax; it MISSES import-time NameErrors (e.g. a
# name used in a function annotation that isn't imported) — exactly the class that
# 502'd production on 2026-07-13 (`Response` unimported in main.py, py_compile passed).
#
# Run this before EVERY push. It is the same check CI runs, but locally, before the
# broken commit ever reaches Railway (which auto-deploys on push regardless of CI).
#
#   bash scripts/preflight.sh   &&   git push origin main
set -euo pipefail

# ── S-280:每次运行先报解释器。**「通过」必须带上它在哪通过的。** ──────────
# 2026-09-02:test_deep_walk 用 asyncio.get_event_loop(),在沙箱的 3.10 上通过、
# 在 Mac 的 3.14.3 上 RuntimeError。我报了「PREFLIGHT PASSED」而那句话没有声明
# 适用环境 —— 与「一个不带窗口的分位数」是同一种东西(S-274)。
echo "  · preflight 运行于 $(python3 -V 2>&1) @ $(uname -s)-$(uname -m)"
cd "$(dirname "$0")/.."

# ── S-984:门自己记每条命令从第几秒开始 ─────────────────────────────────────
# 12-09 之前没有人知道这 2,300 行里时间花在哪;量一次要专门写脚本、找一台空闲的机器跑二十分钟。
# DEBUG trap 在每条命令开始前往 _reports/preflight_steps.tsv 记一行「时刻<TAB>行号<TAB>命令原文(前 160 字)」;EXIT 记收尾。
# 记原文而不是只记行号:macOS 自带的 bash 3.2 在 `bash -c` 下报的行号比实际小 1(第一版因此把时间记到了注释行上)。
# 那个 bash 也没有 EPOCHREALTIME,时刻退回整数秒 —— 单条命令不到一秒的读出来是 0 或 1,合计是对的。
# 读:python3 scripts/preflight_profile.py --steps。只追加一个不进仓的文件;写不进去也不影响门。
mkdir -p _reports 2>/dev/null || true
{ : > _reports/preflight_steps.tsv; } 2>/dev/null || true
_pf_step() {
  local c=${BASH_COMMAND//$'\n'/ }
  { printf '%s\t%s\t%s\n' "${EPOCHREALTIME:-$SECONDS}" "$1" "${c:0:160}" >> _reports/preflight_steps.tsv; } 2>/dev/null || true
}
trap '_pf_step "$LINENO"' DEBUG
trap '{ printf "%s\t0\t(exit)\n" "${EPOCHREALTIME:-$SECONDS}" >> _reports/preflight_steps.tsv; } 2>/dev/null || true' EXIT

# The boot probe must not run the app's daily work (S-161). Booting the app fires
# 30 background loops into Moralis, CoinGecko Pro, Binance and the paper books —
# instant with no network egress, a full daily cycle on a laptop with internet,
# which is why preflight stalled with [HEARTBEAT] as its last line. Suppression
# lives in scripts/smoke_test.py and filters by coroutine name: the 30 *_loop
# tasks are skipped, the MCP session manager (_run) is not, because the startup
# path awaits it and skipping it deadlocks the boot. src/api/main.py is untouched.
# ── THE GATE RUNS WITHOUT PRODUCTION CREDENTIALS (S-163, 2026-08-13) ─────────
#
# Jazz asked: "他们一定需要在吗? Railway 有了不就可以了吗?" — and the question
# inverted the diagnosis. The night's story had been "Seth's sandbox lacks
# credentials, so his green is unrepresentative". Measured, the causality runs
# the other way:
#
#   .env has SUPABASE_KEY empty  → every loop fails on its first DB call → 48s
#   a machine that HAS the key   → loops connect, proceed to Moralis /
#                                  CoinGecko / Binance → full daily cycle → hang
#
# **Having the credentials is what made the gate slow and machine-dependent.**
# Lacking them was not a deficiency, it was the correct state for a gate.
#
# Measured with every production credential stripped: exit 0, 49s, ZERO outbound
# HTTP requests, and no test file reads SUPABASE_KEY from the environment. The
# suites check code — imports, invariants, AST, pure functions. Nothing here
# needs a live database, and anything that did would be testing the deployment,
# not the change.
#
# So the gate now strips them itself. Same result on every machine, whatever is
# in .env or exported in the shell. Deployment verification belongs AFTER the
# push, against the deployed URL — that is a different question with a different
# instrument.
#
# ⚠ THE HAZARD THIS INTRODUCES, stated so it is not discovered later: a suite
# that silently no-ops without credentials would now pass vacuously. That is the
# same shape as a column displayed and never written. If a check ever genuinely
# needs a live backend, it does not belong in preflight — it belongs in the
# post-deploy verifier, where its absence is visible.
_PF_STRIP_CREDS=(SUPABASE_KEY SUPABASE_SERVICE_KEY UPSTASH_REDIS_REST_URL
                 UPSTASH_REDIS_REST_TOKEN TELEGRAM_BOT_TOKEN TELEGRAM_ALERT_CHAT_ID
                 GITHUB_TOKEN MORALIS_API_KEY COINGECKO_API_KEY ETHERSCAN_API_KEY
                 HELIUS_API_KEY)
for _v in "${_PF_STRIP_CREDS[@]}"; do unset "$_v"; done
echo "  ⓘ gate runs credential-free (${#_PF_STRIP_CREDS[@]} production vars stripped)"

export DISABLE_BACKGROUND_LOOPS=1
# S-987:门里哪个测试在往外打,由 tests/__init__.py 记到这个文件(只记不拦);每次开跑先清空。
rm -f _reports/preflight_network_attempts.jsonl
rm -f _reports/preflight_doc_reads.jsonl

echo "→ [0/3] test-runner dependencies ..."
# `set -e` means the FIRST failure aborts, so a missing dependency midway through
# silently skips every check after it. On 2026-08-09 test_venue_consolidation (one of
# 3 files using pytest while the other 20 are stdlib self-runners) aborted the run and
# 5 suites plus the contract echo never executed — with no indication that they had
# not run. Fail here, loudly, with the remedy, instead of there, ambiguously.
python3 -c "import pytest" 2>/dev/null || {
  echo "  ✗ pytest missing — tests/{conftest,test_cis,test_factory,test_venue_consolidation}.py need it"
  echo "    fix: pip3 install pytest --break-system-packages"
  exit 1
}
echo "  ✓ pytest present"

echo "→ [1/2] byte-compile all src ..."
python3 -m py_compile $(git ls-files 'src/**/*.py') && echo "  ✓ syntax OK"

echo "→ [2/3] import + boot smoke (the real gate py_compile can't do) ..."
INTERNAL_TOKEN=preflight ENVIRONMENT=ci python3 scripts/smoke_test.py

echo "→ [3/3] discipline + schema-drift guard (philosophy compiled to CI, 2026-07-27) ..."
# 3a. strategy discipline — cause/OOS/paper/regime evidence floor on every SHIP record
python3 -m tests.test_the_boot_probe_does_not_run_the_app
python3 -m tests.test_strategy_discipline
# 3a.1 — lag-discipline regression guard (M-114, 2026-08-31). M-95c book Sharpe +8.2
#         was a same-bar look-ahead (`m95c_book_assembly.py:134-147` selected on p[d]
#         then earned day d). M-112 found that 13 rounds (M-95c..M-111) shipped with
#         the leak because every diagnostic (DSR / walk-forward / stress / cost models)
#         accepts a leaked book. M-114 codifies the right test: a sleeve whose Sharpe
#         decays >50% when shifted from lag-0 to lag-1 fails automatically. Synthetic
#         data, sandbox-safe, no DB / network / secrets. Gold-standard test asserts the
#         guard catches the M-95c retention 0.072 (well below 0.5 floor).
python3 -m src.research.validation.tests.test_m114_lag_discipline_smoke || {
  echo "  ✗ M-114 lag-discipline guard FAILED — do not push"; exit 1; }
echo "  ✓ M-114 lag-discipline regression guard"
# 3a-bis. resilience — the 2026-07-29 P0 (Supabase saturation → 33s hangs → retry storm,
#         while /health lied "healthy"). Guards: no retry on timeout, breaker opens, fails
#         fast, RECOVERS after cooldown, 4xx doesn't trip it, health reflects reality.
python3 -m tests.test_supabase_breaker
python3 -m tests.test_cis_universe_lock
# 3a-bis-2. T2 fan-out bounds (2026-08-07, S-104). The lock test above bounds the
#           CALLER; this bounds the CALLEE. `/cis/universe` returned 200 for 56 min
#           while serving a payload frozen at 01:03 — the build never completed
#           because one 24h-cadence decoration branch (cg_dev: 25 coins, sem 4,
#           15s each) overran the budget and cancelled the nine branches that had
#           already succeeded. Guards: per-branch timeout, degradation reported not
#           swallowed, failures negative-cached so a down provider costs once.
python3 -m tests.test_t2_fanout_bounds
# 3a-ter. cold-start contract — the amnesia path (docs/AMNESIA_PROTOCOL.md). Every agent starts
#         every session at zero; a lesson that lives only in a 5,672-line ledger changes nothing.
python3 -m tests.test_cold_start_contract
# 3a-ter-bis. S-421 协作机制:任务卡合法、看板最新、「完成」只能由合并者验证;
#             结论(REFUTED/SHIP)必须带着它的问题(基准、regime、判据)。
python3 -m tests.test_task_cards
python3 -m tests.test_verdicts_carry_their_question
# 3a-ter-ter. S-500 lane 分支改动范围 = 任务卡 allowed_paths(CI 与 Mac 侧执行器同一个函数)。
# 11-19:`-m` 跑法只跑 `__main__` 块里**已经定义**的测试 —— 定义在块之后的永远跑不到。
# 这四个文件里就有 24 条这样的测试(其中 11 条要 pytest fixture)⇒ 改用 pytest,让 pytest 收集全部。
python3 -m pytest tests/test_pr_scope.py -q
# S-500 Mac 侧执行器(替 Jazz 粘贴交接块,推的是生产):只收显式路径、只合 lane 分支、不执行任意命令。
python3 -m pytest tests/test_seth_bot.py -q
# S-903(2026-11-23):带着 GIT_DIR / GIT_WORK_TREE 跑测试 ⇒ 测试里在临时目录起的 git 全打在真仓库上
# (那天 test_deploy_paths 在本地 main 上落了一个 99 个文件的提交,.git/config 被写了 core.worktree)。
# 这条钉:危险是真的、清理之后靶子回到临时目录、每个起临时仓库的测试文件都先清环境。
python3 -m pytest tests/test_git_env_is_scrubbed.py -q || {
    echo "✗ preflight stage: S-903 —— 测试进程带着会把 git 指到别处的环境变量,或有起临时仓库的测试没清环境" >&2
    exit 1
}
# S-501 仓库是 public:台账 / 策略手册 / DECISIONS 不许被 git 跟踪(看索引,不看忽略规则)。
python3 -m tests.test_private_docs_untracked
# S-502 被跟踪的文件里不许有任何 key(HEAD 上曾有一把 CoinGecko key 当默认值,公开五个月)。只报路径与类型。
python3 -m tests.test_no_secrets_in_tracked_files
# S-503 lane_bot 的缰绳:醒的条件、白名单(无删除、只推 lane 分支)、不拼 shell、lane 不编辑 SYNC、改不了自己的缰绳。
python3 -m pytest tests/test_lane_bot.py -q
# S-893 lane_bot 的派卡盲区:返工分支(T-308-null)看不见 + 已合并分支永远挡路 ⇒ 三条 lane 全部 0 张可动。
python3 -m pytest tests/test_lane_bot_dispatch.py -q || {
  echo "  ✗ lane_bot 派卡:分支枚举 / 已合并判定 / 最新分支优先 — do not push"; exit 1; }
# 3a-quater. undefined names on the serving path — a NameError on a rarely-taken branch is
#            invisible to py_compile AND to production when the caller logs a warning. That
#            combination silently killed the T2 universe fallback (2026-08-06).
python3 -m tests.test_no_undefined_names
# 3a-quinquies-bis. schema-drift 的措辞按来源分开 (2026-09-22, S-399).
#               drift 端点曾对 `nav_panel_*` 报「the code writes to ... every write
#               returns False and is swallowed」—— 而 src/ 里没有任何调用点写它们。
#               **那句话描述的是一批不存在的吞掉的写入**,实测代价:一条 lane 被派去
#               修一个不存在的 writer。与 S-354 同一处伤口的另一支(RPC 支修了,表支没修)。
#               这条守的是**措辞**:declared_only 那一支不许借用另一支的结论,
#               且必须明写「写入者在不在,从这里看不出来」(六张 declared_only 表里
#               四张实测是活的 —— 看不到调用点 ≠ 没有写入者)。
python3 -m tests.test_drift_separates_declared_from_written
# 3a-quinquies-ter. scripts/ 不许新增直连 Supabase 写入 (2026-09-22, S-404).
#               实测:.env 只有 anon key,而 anon 对 **0 张表**有 INSERT/UPDATE/DELETE。
#               所以直连写在这台机器上一个字节都写不进去 —— **不是数据被写乱,
#               是写进虚空然后把 401/403 吞掉**,表永远空而看起来有人管(S-201)。
#               合法写入只有两条:Railway `/internal/*`(持 service_role)或 Supabase MCP。
#               棘轮:当前 9 个冻结在 FROZEN(各带理由 + 解除条件),**这条拦的是第 10 个**。
#               读不在范围内 —— anon 读 80 张表是 by design,禁读是把作用域扩到不需要的地方。
python3 -m tests.test_no_direct_supabase_writes
# 3a-quinquies-quater. 日期一律 UTC,不用机器本地时区 (2026-09-22, S-406).
#               实测:DB 是 UTC、`recorded_at` 是 timestamptz(自带时区不会错),
#               而 `mark_date`/`trade_date` 是**裸 date**,吃的是写入方算出来的日期。
#               **Mac 在 JST,每天 15:00 UTC 之后 JST 已经是第二天** —— 那之后写入
#               就会打上明天的日期,而且静默(错一天的 NAV 行和正确的行长得一样)。
#               ① 的起跑时刻正逐日后漂(01:38 → 05:43),漂过 15:00 UTC 就会发生。
#               已付两次学费:S-195(BTC 记 +0.30% 实际 +7.15%)· S-368(gap 22 vs 23)。
#               ⚠️ 修法不是「统一到日本时间」——那会让裸 date 列更糟。是统一到 UTC,
#               JST 只出现在显示层。棘轮:基线只许降;① 那个文件必须恒为 0。
python3 -m tests.test_dates_are_utc_not_machine_local
# 3a-quinquies-ter. safeFormat.fmtScore null-safe (2026-09-22, S-397 P1 A5/C6).
#               CISLeaderboard used `item.total_score ?? 0` which collapsed
#               "no score" to a misleading "0.0" (S-262 family #12). The new
#               helper renders "—" for null/undefined/NaN/non-number, and the
#               score is also rendered through scoreTone() so the color branch
#               (green ≥85 / blue ≥70 / amber / muted for missing) follows the
#               same contract. The static guard catches the literal `?? 0`
#               pattern if anyone reverts the call sites.
python3 -m tests.test_safe_format_score
# 3a-quinque. S-397 P1/P2 audit backlog (2026-09-23) — 8 sites of the
#               S-262 family pattern "missing rendered as plausible number":
#               A2 BTC 7D color branch / A6 DiagnoseHome radius NaN /
#               A8 AssetRadar fmtVol $1e3 divisor on mcap /
#               A9 AssetRadar sort `|| 0` collapses missing /
#               C2 IntelligencePage fmt.amount falsy-zero /
#               C3 CISWidget pillar `?? 0` color + composite recalc /
#               C4 PortfolioDiagnosis `cis:25` fallback /
#               C7 QuantMonitor median_return falsy-zero.
#               A7 VaultPage verified NOT broken (setLoading(false) IS in finally).
#               All fixes use isMissing from safeFormat.js — runtime smoke +
#               per-site grep guards prevent regressions.
python3 -m tests.test_s397_p1p2_audit_backlog
# 3a-ter. A-408-2 / S-408-2 (2026-09-23) — per-iteration record for async loops.
#              `_beat()` is a Redis hash, last-write-wins, 3-day TTL — it
#              cannot answer a COUNT. The audit gate is
#              `select count(*) from loop_attempt where loop_name='_cg_panel_loop'
#               and at::date = current_date` ≥ 100, which is a COUNT.
#              The smoke covers: helper typing / never-raises / not-configured /
#              payload-shape for ok and error outcomes / reason truncation /
#              build field / table constant / S-244 family call-site guard
#              (main.py contains `_record_loop_attempt("_cg_panel_loop"` ≥ 3
#              times — drop one and the audit gate silently disappears) /
#              parallel-with-beat pattern / idempotent / 4-branch replay.
python3 -m src.research.validation.tests.test_a_408_2_loop_attempt_smoke
# 3a-ter-bis. A-408-3 / S-408-3 (2026-09-23) — write_log coverage of ohlcv_daily
#                writers. Of 4 audit-named sites, 1 was real (ohlcv.py direct
#                httpx bypassed the @log_write_attempt decorator), 1 was a
#                transitive route (admin → collect_ohlcv → _upsert_ohlcv,
#                covered by the ohlcv.py refactor), 2 were false positives
#                (deep_panel_collector already uses the helper; price_route.py
#                doesn't write to ohlcv_daily at all). The audit gate
#                (`select count(distinct writer) from write_log
#                where table_name='ohlcv_daily'` ≥ 4) accumulates from
#                cg_pro_backfill + ohlcv._upsert_ohlcv (this PR) +
#                deep_panel_collector (after S-415) + admin transitively.
#                Smoke covers: refactor chunks at 500 / uses helper / partial
#                success / S-244 family regression guard on direct POST /
#                deep_panel_collector call site / price_route false-positive
#                lock / writer attribution / cumulative writer inventory.
python3 -m src.research.validation.tests.test_a_408_3_write_log_coverage_smoke
# 3a-quater-A. A-408-4 (2026-10-03) — 4 data-collection loops
#               (`_forward_record_loop` / `_deep_panel_loop` /
#               `_hyperliquid_loop` / `_market_state_loop`) wired to
#               `_record_loop_attempt`. These are S-405 28 zero-row
#               root cause: silent failures had `_beat()` heartbeat
#               but NO per-iteration record. Structural guards pin
#               site count + outcome enum + reason preservation.
#               _hyperliquid_loop explicitly NO refused (S-294 design
#               intent: failure is always a fault, never by-rules).
#               _deep_panel_loop SourcePolicyError is refused (design
#               intent per S-323i/l, not failing). _market_state_loop
#               uses StoreResult typed object.
python3 -m src.research.validation.tests.test_a_408_4_data_collection_loops_smoke
# 3a-quater-B. A-408-5 (2026-10-03) — 8 paper_trading + 1 strategy loop
#               wired to `_record_loop_attempt`. Class A (7 loops) share
#               `_mark_within_valuation_window` shape; Class B
#               `_factor_tilt_loop` uses `_classify(res)`; Class C
#               `_treasury_decisions_loop` is S-292 independent. All 9
#               loops get 2 sites each (success/refused + exception).
#               `_beta_core_loop` carries FoF benchmark fields (nav,
#               benchmark_nav, excess_pct, regime) since it IS the
#               benchmark every other book measures against.
#               `_treasury_decisions_loop` has NO refused (S-292: failure
#               is always a fault, never "by-rules refused").
python3 -m src.research.validation.tests.test_a_408_5_strategy_loops_smoke
# A-408-6 (2026-10-04, lane A, ported by Seth): outcome tracker / pod aggregator / track record /
#   beta_plus loops record every iteration; track_record keeps None (RPC failed) apart from 0 (no pairs).
python3 -m src.research.validation.tests.test_a_408_6_final_loops_smoke
# T-044a (lane A): cross-source agreement algorithm — 1-day shift, 3%x5d drift, frozen binance rows.
python3 -m src.research.validation.tests.test_t_044_price_source_agreement_smoke
# 3a-quater. S-410 (2026-09-23) — `_cg_panel_loop` failed 366× with "too many
#               values to unpack (expected 2)" because S-378b-C1 added a 3rd
#               return value (`latest_hint`) to `deep_panel_symbols_detailed()`
#               but the caller in `main.py:_cg_panel_loop` still did a 2-tuple
#               unpack. The AST static guard pins that the call site has
#               exactly 3 targets; the runtime smoke + bug-shape tests pin the
#               exact ValueError string that the heartbeat was recording.
python3 -m tests.test_cg_panel_loop_unpacks_three_tuple
# 3a-quinquies. neutralisation (2026-08-07, S-103). `neutralize()` was cited in 71
#               files and defined in none, so no claim of alpha had ever been
#               separated from exposure. Guards both directions: pure beta must
#               neutralise to zero, and real alpha must survive — a neutraliser
#               that strips everything would refute every strategy including a
#               working one.
python3 -m tests.test_neutralize
# 3a-sexies. strategy-library durability (2026-08-07, S-105). The record library —
#            the graveyard CLAUDE.md calls the asset — spent 12 days in a 24h-TTL
#            Redis key because its Postgres migration (written 2026-07-26) was
#            never applied, so every write hit the fallback and logged a warning
#            that fired every time and therefore carried no information.
#            Guards: the fallback is COUNTED not just logged, and one failure is
#            already degraded — there is no acceptable rate of losing research.
python3 -m tests.test_strategy_durability
# 3a-septies. L0 data architecture (2026-08-07). asset_class lived on OBSERVATION rows,
#             where it actually recorded the SOURCE - 24 symbols carried conflicting
#             labels, and source determines candle convention (>1% open gaps: Crypto
#             31.3% vs DeFi 83.5%). So `where asset_class=...` was a source filter in a
#             class filter's clothing, which is how S-106 read a splice between two bar
#             conventions as market structure. Class now lives only in `assets`.
python3 -m tests.test_data_architecture
# 3a-octies-2. ① beta-core book (2026-08-07, oversight review). All five books accruing
#              a forward record were long/short market-neutral - the ④ construction that
#              produced the R76-R94 graveyard - while layer ①, the FoF core AND the
#              benchmark for every other book, had ZERO forward days. Guards the product
#              book's invariants: long only, exposure in [0,1.3], the vol scalar may
#              de-lever freely but never lever past the ceiling, unmeasured inputs resolve
#              to NEUTRAL rather than to large, and the benchmark leg is structural so
#              excess is arithmetic rather than a benchmark chosen at analysis time.
python3 -m tests.test_beta_core_book
# 3a-nonies. effective breadth (2026-08-08, S-115). Three ledger entries quoted
#            N/(1+(N-1)rho) as "independent bets". It is not: that formula is the
#            exact answer for equal-weight VARIANCE REDUCTION (long-only book), while
#            breadth in IR = IC*sqrt(breadth) is the correlation matrix's SPECTRUM
#            (neutral book). They diverge even when equicorrelation HOLDS - 2.99 vs
#            7.38 at rho=0.3 - so the error was never arithmetic, it was quoting a
#            breadth number without saying which book it constrains.
python3 -m tests.test_effective_breadth
# 3a-decies. storage hygiene (2026-08-08). Supabase hit 90% of its tier and the
#            obvious move was archiving rows. Measurement said otherwise: ~84 MB of
#            dead indexes plus ~128 MB of bloat from a same-day bulk UPDATE that
#            populated asset_id - autovacuum had already cleared the dead tuples, so
#            the waste was invisible to the usual check while the pages stayed fat.
#            449 -> 237 MB with zero rows archived. Guards the generalisable parts:
#            a bulk UPDATE on a large table must declare its storage cost, index
#            scan counts are evidence only when the stats are old enough, and the
#            archive order is set by REFETCHABILITY rather than by size.
python3 -m tests.test_storage_hygiene
# 3a-undecies. state persistence (2026-08-08, S-117/S-118). A layer-③ sleeve was
#              being built on `macro_regime`, whose median run is 3 DAYS with 51%
#              of runs ≤3d — more than half its "transitions" were label chatter.
#              A causal 5-day dwell filter takes the median to 19d and makes the
#              trigger legitimate, but drops EASING↔RISK_OFF from 8/8 to 3/3.
#              Guards: the filter is CAUSAL (a centred one would leak the future and
#              become the edge), and it reports BOTH costs — sample destroyed and
#              latency added — because reporting only the smoother chart is a pitch.
python3 -m tests.test_state_persistence
# 3a-duodecies. strategy intake (2026-08-08). Minimax-A asked for the service_role
#               key to write beta-strategy records. Declined; this endpoint replaces
#               it and is better on two counts. Blast radius: service_role bypasses
#               RLS on every table while a scoped token appends records and rotates
#               freely (Lesson #72 - a forged JWT passed every local check). And the
#               gate becomes unbypassable: with a raw DB key a SHIP record failing
#               the discipline floor can be written anyway, because the floor lives
#               in CI and CI is not in the write path. Here validate() runs BEFORE
#               the insert - a gate the writer can route around is a suggestion.
python3 -m tests.test_strategy_intake
# 3a-terdecies. regime write path (2026-08-09). Chasing a discrepancy flagged twice
#               and left unchased - the table said Tightening while the ① book had
#               read NEUTRAL - produced two bugs in one query. The daily snapshot
#               passed a MISSING regime through the lenient canonical_regime(), which
#               returns "NEUTRAL", and wrote it for all 58 symbols in one batch, once
#               a day. And the push receiver stored the Mac engine's label RAW, so the
#               table holds `Tightening` and `TIGHTENING` as if they were two regimes.
#               Live cost: the ① book sizes off this label (TIGHTENING 0.5, NEUTRAL
#               1.0) and ran FULL SIZE on day one of its forward record. A normaliser
#               that turns unknown into a legitimate value belongs on the READ side
#               only; on write, unmeasured is NULL (I1).
python3 -m tests.test_regime_write_path
# 3a-quaterdecies. degraded-value guard (2026-08-09, S-122). S-121 was the FIFTH
#                  instance in one day of an unmeasurable value being replaced by a
#                  plausible one and then stored, where no consumer can tell the
#                  substitute from a reading. Four of the five were found only after
#                  they had written data, and three only because the substitute
#                  happened to look wrong - which is luck that runs out exactly where
#                  the damage is worst: a default equal to the MAJORITY value is
#                  undetectable forever. trade_results.side defaulted to "LONG" while
#                  82% of rows are LONG, and shorts average -2.28% against longs'
#                  +0.26%, so the failure moved the worst trades into the long side of
#                  the record. Scans dict-value fallbacks inside functions that
#                  persist (transitively, so factoring the row builder out of the
#                  writer does not launder it), and unwraps .upper()/round() so a
#                  normalisation call cannot hide one. Read-side rendering is out of
#                  scope by construction - globally the same pattern returns 296 hits
#                  and a guard nobody can run is a guard nobody runs.
python3 -m tests.test_degraded_value_guard
# 3a-sexdecies. compliance language (2026-08-09). Hard rule 1 — no SFC Type 4/9
#               licence, so user-facing surfaces carry POSITIONING language only —
#               had never been enforced by anything. The full code check found NINE
#               live violations across five files. Every one was HEDGING prose
#               ("Avoid chasing parabolic moves", "not a buy list"): written to sound
#               prudent, which is exactly why they passed human review. The words
#               that read as caution to a colleague read as advice to a regulator,
#               so the check has to be mechanical. Scoped to routers + dashboard +
#               static HTML; research, tests and logs are explicitly out of scope per
#               the skill, and the methodology page may still RENDER the banned list.
python3 -m tests.test_compliance_language
# 3a-septdecies. SQL privilege idiom (2026-08-09). Four SECURITY DEFINER functions
#                that fetch over HTTP and write unbounded rows were callable by anon
#                — public by construction — with a caller-controlled batch count.
#                The scripts ALREADY revoked them, and had all along: `revoke ... from
#                anon` cannot remove a grant held by PUBLIC, which anon merely
#                inherits. It succeeds, returns nothing, and changes nothing. The
#                correct idiom (`from public`) already existed once in this repo, on
#                the one function that was actually locked. Same failure family as
#                S-105/S-116/S-122: an operation that reports success while doing
#                nothing. This guard reads scripts, so it proves the IDIOM, never the
#                database — the live check belongs to a scheduled probe.
python3 -m tests.test_sql_privilege_idiom
# 3a-duodevicesimo. embedding dimensions (2026-08-09, S-127). Measured on the live
#                   table: all 58 stored vectors had their FIVE CIS PILLAR dims set
#                   to exactly zero — identical for every asset — so the vector space
#                   ARCHITECTURE calls the geometric substrate carried no information
#                   from the thing the product is built on. `generate_embedding`
#                   inlined its own two-shape pillar lookup while the canonical
#                   four-shape extractor sat 150 lines above it in the SAME FILE, and
#                   `or 0` turned "shape not matched" into "scored zero". A
#                   zero-variance dim is worse than an absent one: it still inflates
#                   the norm, dragging every pairwise cosine toward 1 (measured median
#                   0.846, 29.9% of pairs above the 0.95 the MCP tool calls
#                   "near-identical"). Also pins that the two pillar resolvers —
#                   embedder._pillars_of and main._pillar_of — agree on all five
#                   shapes; each previously missed one the other handled.
python3 -m tests.test_embedding_dims_carry_information
# 3a-quaterdecies-bis. value added in DOLLARS (2026-08-10, S-132). Every sleeve we
#                have ever measured was denominated in percent. Berk & Green (JPE
#                2004) and Berk & van Binsbergen (JFE 2015): percentage alpha is
#                competed away by inflows and does not predict itself, while gross
#                alpha × assets DOES, out to ~10 years. The unit matters most in
#                crypto, where the characteristic deception is a large percentage on
#                a notional that could never be deployed — 40 %/yr on a $150k book
#                bounded by a $3m/day order book passes every percentage threshold we
#                own, because 40 is greater than all of them. So a SHIP verdict now
#                requires deployable_notional_usd + value_added_usd_yr + a stated
#                notional_basis ("assumed AUM" is the S-122 degraded-value pattern
#                wearing a dollar sign), with a $1m capacity floor single-sourced from
#                the schema. Also pins capacity(): it used to `continue` past names
#                whose ADV lookup failed, and since book capacity is a MINIMUM over
#                names, dropping one can only RAISE the answer — and the ones that
#                fail to resolve are the thin names that would have bound.
python3 -m tests.test_value_added_dollars
# 3a-quaterdecies-ter. HAR-RV study specification (2026-08-11, S-134). Guards a
#                STUDY rather than a production path, which earns its place here
#                because the study produced THREE verdicts on synthetic data where
#                the answer is known by construction, and only the third was right:
#                (1) exp(Xβ) predicts the MEDIAN, so QLIKE — asymmetric, punishes
#                under-prediction — declared the incumbent the winner; (2) the
#                textbook exp(Xβ+σ²/2) made it WORSE, because the LHS is a single
#                squared return, so log(r²) carries log-χ²₁ noise (var ≈4.93) and
#                the fitted σ² measures PROXY NOISE — σ²/2≈2.5 inflated every
#                forecast ~13x, and both losses then agreed on the wrong answer;
#                (3) Duan's smearing (JASA 1983) is nonparametric and lands ≈3.6.
#                Plus the structural point: QLIKE identifies the conditional MEAN
#                and MSE-on-log the MEDIAN, so "must win on both proper losses" is
#                incoherent unless each is scored against the functional it
#                identifies. A refutation from a mis-specified study is worse than
#                no study, because it goes in the ledger and stops the question
#                being asked again. Positive control: HAR must win on 5 synthetic
#                GARCH seeds where vol is persistent by construction.
python3 -m tests.test_har_rv_study_is_specified_correctly
# 3a-quindecies. written columns vs declared schema (2026-08-11, S-138). /api/v1/keys
#                POSTed a column named `intended_use`; the live table has `notes` and
#                never had the other. PostgREST 400s on an unknown column, _sb_post
#                collapsed every failure into "Key storage failed", and the endpoint
#                returned that same opaque 500 from the day it shipped — ZERO keys ever
#                issued. supabase_all_tables.sql declared intended_use too, so the file
#                and the table agreed with each other about being wrong.
#                The typo is not the lesson. The lesson is that ONE WORD survived THREE
#                confident diagnoses (anon lacks INSERT — it does not; SUPABASE_SERVICE_KEY
#                missing — not the cause; id has no sequence — id is GENERATED ALWAYS AS
#                IDENTITY, and information_schema reports column_default=null for identity
#                columns, which is exactly what a missing default looks like). Each was
#                invented to fill the space the error message left empty. A generic failure
#                message does not merely fail to help, it FUNDS wrong answers, and each one
#                costs a round trip through the one person with console access.
#                Guards both halves: written columns must be declared, and the endpoint
#                must pass PostgREST's own message through.
python3 -m tests.test_table_columns_match_the_code
# 3a-sexdecies. hard rule #8 — no implementation on investor-facing surfaces
#               (2026-08-11, S-139). The rule existed and was violated in TEN
#               rendered strings, including two the rule names directly: strategy.html
#               shipped "Execution → Freqtrade + CEX APIs", and the PAID TIER list
#               offered "Dedicated Mac Mini scoring lane" + "Historical score data
#               (Supabase)". A pricing page describing our hardware tells a competitor
#               what to clone and tells an allocator that a $500M target runs on a
#               desktop. Every asset footer read "Mac Mini local engine / Railway
#               estimation"; an error toast read "Railway may be starting up".
#               A rule that lives only in prose is re-broken by every author who did
#               not have it in mind that morning — the same argument that produced
#               test_compliance_language. That one governs what we CLAIM; this one
#               governs what we REVEAL. Replacements state the CAPABILITY
#               ("full-model score"), so the tier and its meaning stay visible and
#               only the part a competitor benefits from goes away.
python3 -m tests.test_no_stack_leakage_on_user_surfaces
# 3a-septdecies. usage metering can support an invoice (2026-08-11, S-140). Usage
#                lived ONLY in Redis under a 24h TTL and api_keys.request_count was
#                incremented by NOTHING — a column shown on the analytics page that
#                had read 0 since creation. There was no substrate to bill from: not
#                "billing is unbuilt", the usage itself did not survive a day. S-105's
#                shape (strategy library in a 24h-TTL Redis key) moved onto revenue,
#                and worse — research can be re-derived, a month of metered usage
#                cannot. Also S-131's shape: "made no calls" and "we failed to meter"
#                rendered identically.
#                Guards the property that makes it billable: the flush is MONOTONE
#                (requests = GREATEST(existing, incoming)) and that guarantee lives in
#                the database function, not the caller — so a replay cannot
#                double-count, a missed flush is recovered by the next, and a Redis
#                reset leaves the high-water mark. We under-count on a lost counter
#                and never over-count: a bill we can defend is a conversation, an
#                over-bill is a refund and a reputation. Also pins Postgres OFF the
#                request path (the 2026-07-29 saturation P0) and that the audit write
#                REPORTS whether it landed.
python3 -m tests.test_metering_is_billable
# 3a-octodecies. the research intake accepts evidence, never conclusions (2026-08-15,
#                S-164). Measured against the live DB: strategy_records and
#                asset_embeddings have RLS on with ZERO policies, experiment_runs has
#                SELECT only. Every key except service_role is refused — correctly.
#                Minimax-C was asked to land 172 mined artefacts down a path that was
#                closed, and found out by collision, because nothing said it was
#                closed. The service_role key is deliberately not shared with the
#                mining lanes, so /internal/research-intake opens the write path the
#                same way /internal/cis-scores already works: one credential boundary,
#                one normalizer, one schema echo.
#                WHAT THIS GUARDS is the asymmetry that makes that safe: a lane may
#                submit evidence of any strength and may NOT submit the conclusion.
#                SHIP is what test_strategy_discipline earns over the committed record
#                — documented cause, oos_survival=True, >=60d paper trade,
#                regime-conditional reporting. An intake that accepted a pre-declared
#                verdict would be a route around the only gate we have, and a bar that
#                can be asserted past is not a bar. Behavioural, not frozen: it asserts
#                that NOTHING submitted authorises deployment, over spellings nobody
#                has written yet — a frozen alias list would pass the day somebody adds
#                the 16th, which is exactly how the C3 table passed while transposed.
#                Also pins the upsert (retries must not duplicate — duplicates in
#                experiment_runs corrupt every base rate we make decisions with) and
#                that a declined write never reports accepted rows (the 80-day dead
#                signal_outcomes pipeline, rebuilt on purpose here so it cannot recur).
python3 -m tests.test_intake_cannot_declare_its_own_verdict
# 3a-undevicies. every table the code writes to must exist (2026-08-15, S-166).
#                Measured against the live DB: ELEVEN did not — both C2 and C3
#                sleeve NAV tables, strategy_params, the execution log, the fusion
#                paper book, crowd_clock_log. PROJECT_STATE read "C2 ⓠ + C3 size
#                complete; 79/79 smoke green" while neither sleeve had anywhere to
#                write a row. Every such write returns False and is swallowed,
#                which is indistinguishable from "no data yet" — the same shape as
#                the 80-day dead signal_outcomes pipeline and the strategy library
#                in a 24h-TTL Redis key. The system's way of failing looks exactly
#                like its way of being early.
#                AND IT WAS ALREADY WRITTEN DOWN. OPEN RISK #3(a), since
#                2026-07-26: "A table that was never created ... POSTed to a
#                nonexistent table, caught the exception, logged one WARNING,
#                returned False." That got fixed for ONE table; nothing compared
#                the SET the code writes against the SET that exists, so it
#                recurred eleven times.
#                This is the OFFLINE half — the manifest matches what the source
#                actually does, extracted by AST rather than hand-maintained.
#                The online half is GET /internal/schema-drift, called by the
#                deploy-verifier, because preflight is offline by contract (S-163)
#                and a check needing credentials belongs where they already are.
#                Neither half can pass vacuously: a stale manifest fails here, a
#                missing table fails there, deleting the manifest fails both.
python3 -m tests.test_every_written_table_exists
# 3a-online-schema-drift. A-28: the ONLINE half of "every table the code
#                    writes to exists". The OFFLINE stage above verifies
#                    manifest matches source AST; this verifies manifest
#                    matches the LIVE database. Together they catch the
#                    fusion_paper_state drift (manifest says X exists,
#                    DB says X doesn't) that the offline AST test cannot.
#
#                    Endpoint: GET /internal/schema-drift (S-166 / S-286).
#                    Skipped, not failed, when INTERNAL_TOKEN is absent —
#                    offline test is still authoritative, this is additive.
#                    Local Mac sources .env; CI populates the secret.
# 10-08:改成显式开启。lane worktree 的 .env 是软链、shell 里还可能带一个过期的 INTERNAL_TOKEN ——
# 线上检查对 lane 永远是 401 红,而且 source .env 会把凭证带回这个「无凭证关卡」的后半段。
# seth_bot 在主目录跑 preflight 时设 PREFLIGHT_ONLINE=1:线上那一半只在合并 / 提交这道真正的门上跑。
if [ "${PREFLIGHT_ONLINE:-}" = "1" ]; then
    if [ -z "${INTERNAL_TOKEN:-}" ] && [ -f .env ]; then
        set -a; source .env; set +a
    fi
    python3 scripts/schema_drift_check.py || exit 1
else
    echo "  ⓘ online schema-drift skipped (PREFLIGHT_ONLINE≠1 —— seth_bot 合并 / 提交时会跑)"
fi
# 3a-undevicesima. S-342: AST-derived _WRITE_FUNCS predicate, replacing the
#                    hand-maintained writer list (S-330/S-334 root cause).
#                    Three legs — POSITIVE: every shipping writer matches;
#                    NEGATIVE: helpers + getters do NOT match; MUTATION:
#                    the predicate is a structural suffix, not enumeration.
#                    A drift between the legacy _WRITE_FUNCS snapshot and
#                    the predicate is captured here — S-244 made watching
#                    the watcher costly, so the watcher watches itself.
python3 -m pytest tests/test_s342_ast_writer_walker.py -q || {
    echo "✗ preflight stage: S-342 AST writer walker red" >&2
    exit 1
}
# 3a-undevicesima-bis. S-343: lesson reachability walker — keeps the
#                    unenforced-lesson gap from growing (S-223 baseline).
#                    Two caps: UNREACHABLE count must stay ≤ EXEMPT size;
#                    BASELINE_REACHABLE count must not shrink (test/STATE
#                    citations are the cold-start reminder, not noise).
#                    test_lessons.py self-excludes from the tests/ scan to
#                    avoid letting the walker count its own EXEMPT
#                    citations as enforcement (see _tests_blob docstring).
python3 -m pytest tests/test_lessons.py -q || {
    echo "✗ preflight stage: S-343 lesson walker red" >&2
    exit 1
}
# 3a-undevicesima-ter. S-345: paper_books/daily_runner.py uses direct
#                    imports (importlib.import_module + mod.main()), NOT
#                    subprocess. The pre-S-345 shape (subprocess.run with
#                    capture_output) hid tracebacks behind the stdout pipe,
#                    depended on the on-disk path layout, and blocked unit
#                    tests. Five static + runtime guards: no subprocess
#                    AST call/import, importlib dispatch present, every
#                    sleeve + nav_ledger has main(), CLAUDE.md acknowledges
#                    paper_books as older prototype, orchestrator imports
#                    cleanly. OPEN RISK 0c resolved by the plan-evaluation
#                    option-(a) bridge.
python3 -m pytest tests/test_paper_books_uses_direct_imports.py -q || {
    echo "✗ preflight stage: S-345 paper_books bridge red" >&2
    exit 1
}
# 3a-undevicesima-quater. Task #113 (§S-RATE-DAILY): the 14-day post-plan
#                    rate-decline metric, NOT optional. The script
#                    (`scripts/s_rate_daily.py`) parses REFUTATION_LEDGER.md
#                    with 4 strategies (trailing parens / author trailer /
#                    body `**日期**` / heading fallback) + sub-ID expansion
#                    (S-323j/k/l → 3 entries). Tests cover each strategy via
#                    fixture + a live-ledger regression guard. Without this,
#                    the post-plan "rate dropped from 6/day to <2/day"
#                    verification claim has no read-side discipline — and
#                    the metric would silently under-count, the same family
#                    of bug as S-244 (silent regression of the watcher).
python3 -m pytest tests/test_s_rate_daily.py -q || {
    echo "✗ preflight stage: s-rate-daily counter red" >&2
    exit 1
}
# 3a-undevicesima-quinquies. S-341a (Change 1 Stage 1): StoreResult[T] envelope
#                    skeleton. The dataclass shape (`ok`/`why`/`value`,
#                    frozen, `__bool__` migration aid, `fail(why='')` guard)
#                    is the structural fix for S-180/S-329/S-334 — three
#                    failures this week where bare-bool returns collapsed
#                    success/refusal/unreachable into one bit. Live-regression
#                    guard verifies `redis_set` and `redis_set_key` return
#                    types are actually `StoreResult[bool]` (catches a
#                    "rename it back to bool" refactor before it ships).
#                    Stage 2 (S-341b) migrates remaining writers + call sites;
#                    Stage 3 (S-341c) wires mypy --strict on the two-file scope.
python3 -m pytest tests/test_store_result.py -q || {
    echo "✗ preflight stage: S-341a StoreResult envelope red" >&2
    exit 1
}
# 3a-undevicesima-septies. S-892:四处烧额度的调用改成「读库优先 / 合并取数」——
#                    三份新测试文件。S-244 家族:**测试文件存在 ≠ 会被运行** ——
#                    preflight 是手写枚举的,漏掉一个没有任何征兆(而且这类文件的
#                    缺席永远是静默的:少跑一份 = 少一道 push 前的门)。
#                    注册它们,让三条判据在 push 前就红:
#                      ① positioning 库里有数时**一次 API 都不打**(口径两条路逐位相同)
#                      ② watchlist 九个标的**只打一次** /coins/markets
#                      ③ mmi 一轮**只取一次** /market_chart
python3 -m pytest tests/test_positioning_db_first.py tests/test_watchlist_batch.py tests/test_mmi_single_fetch.py -q || {
    echo "✗ preflight stage: S-892 额度修复三份新测试红" >&2
    exit 1
}
# 3a-undevicesima-octies. S-894:CoinGecko 超额计费打开之后,闸门(预算 + 熔断 +
#                     计数)是唯一能让钱停下来的东西;CMC 兜底层是闸门关上之后
#                     唯一还能拿数的第二家。**两份新测试文件同样要注册** ——
#                     S-244 家族:测试文件存在 ≠ 会被运行,而「额度闸门没跑」
#                     的缺席永远是静默的(闸门形同不存在 = 继续烧钱)。
#                     判据:预算用完一条都不发 / 429 开闸 / CMC 撞额度今天停用 /
#                     兜底结果必须标来源。
python3 -m pytest tests/test_cg_guard.py tests/test_cmc_provider.py -q || {
    echo "✗ preflight stage: S-894 额度闸门 / CMC 兜底两份新测试红" >&2
    exit 1
}
# 3a-vicesima-bis. S-895 阶段 0:闸门**只数它自己放行的请求** ⇒ 裸 client 打出去
#                     的调用一概不进账,「今天花了多少」从第一天起就是残缺的。
#                     阶段 0 把闸门外的消耗也记进同一张表(unbudgeted_today /
#                     unbudgeted_endpoints),这一份测试守的是**形状**:闸门外
#                     每个调用点都必须记账,登记表里的例外必须都还活着(收口
#                     之后要删登记),端点登记必须跟代码对得上。
#                     S-244 家族:测试文件存在 ≠ 会被运行 —— 而「额度度量没跑」
#                     的缺席是静默的(读数照样看起来正常,只是不全)。
python3 -m pytest tests/test_cg_call_sites.py -q || {
    echo "✗ preflight stage: S-895 阶段 0 —— CG 调用面形状守卫红" >&2
    exit 1
}
# 3a-vicesima-ter. S-895 阶段 1:交易路由原来写的是
#                     `price = prices.get(sym, pos["entry_price"])` ⇒ 拿不到标记价
#                     就用开仓价 ⇒ **PnL 精确等于 0** ⇒ 与「仓位真的平了」同形;
#                     止损位常常就落在开仓价之内 ⇒ 一个「价格取不到」的仓位会被
#                     **假止损**平掉 ⇒ 写进 trade_results 的已实现盈亏是编出来的。
#                     闸门一开始真的会拒绝之后,这条路径的语义必须先修。
#                     判据:合成 503 / 真 503 ⇒ current_price is None(**不是**
#                     entry_price)、unrealized_pnl is None、price_source 合法、
#                     **SL/TP 不触发**;同一批 symbol 连打两次只发一次外部请求;
#                     前端 null ⇒「—」而真的 0 仍然「+0.00」。
#                     S-244 家族:测试文件存在 ≠ 会被运行。
python3 -m pytest tests/test_trading_price_degradation.py -q || {
    echo "✗ preflight stage: S-895 阶段 1 —— 交易路由降级语义红" >&2
    exit 1
}
# 3a-vicesima-quater. S-895 阶段 2:`/global` 收口前仓库里有**四个**实现
#                     (get_cg_global / get_macro_pulse 内嵌 / cis_provider
#                     .fetch_cg_global / global_history.fetch_today)⇒ 四个额度池、
#                     四种降级语义、四个缓存键 ⇒「今天 /global 打了几次」没人
#                     答得上来。判据是 SPINE:188-191「不能给出不同答案 ⇒ 是重复」。
#                     这一份守的是**单一活路**:打 `/global` 的文件数 = 1;
#                     `fetch_cg_global` 返回值**带 source**(收口前没有 ——
#                     DATA_ARCHITECTURE.md:70 的现存违例);加 source 必须先复制
#                     (共享缓存对象原地改 ⇒ 污染跨进程传下去);拿不到就说
#                     没拿到(不塌成 {} 或 0)。
#                     S-244 家族:测试文件存在 ≠ 会被运行。
python3 -m pytest tests/test_cg_global_single_path.py -q || {
    echo "✗ preflight stage: S-895 阶段 2 —— /global 单一活路守卫红" >&2
    exit 1
}
# 3a-vicesima-quinque. S-895 阶段 3:面板回填原来每 6 小时把同一批标的的同一个
#                     60 天窗口**重打一遍**,不问「库里已经有什么」⇒ 4 轮 × 59 ≈
#                     236 次/天,失败时 10 分钟一轮 ⇒ ≈ 8,500 次/天 —— 超支的
#                     部分**全花在重复的数据上**。
#                     这一份守的是**覆盖差驱动**:库里已够新 ⇒ **0 次
#                     /ohlc/range**;洞在谁身上只补谁;读覆盖失败 ⇒ 照旧全量
#                     回填(**读不到 ≠ 没有数据**,S-180 —— 少补是静默的);
#                     判据是**逐日集合**而不是 `max(trade_date)`(洞在前沿上
#                     完全不可见,S-190);窗口左端按**并集最早的那一天**裁
#                     (「它那时候存在吗」),读不到就**不裁**;失败退避必须
#                     指数增长且封顶在成功间隔上(10 分钟一轮 = 用 36 倍的额度
#                     问同一个不会变的问题)。
#                     S-244 家族:测试文件存在 ≠ 会被运行。
python3 -m pytest tests/test_backfill_skips_up_to_date.py -q || {
    echo "✗ preflight stage: S-895 阶段 3 —— 覆盖差驱动 + 失败退避红" >&2
    exit 1
}
# 3a-vicesima-sextes. S-895 阶段 4:预热循环原来每 4 分钟把 25 条面板路径各请求
#                     一遍,其中 13 条**会穿透外网**(CoinGecko / DeFiLlama / EODHD /
#                     场所 API / RSS)。预热是**缓存维护职责,不是采集职责**
#                     (SPINE.md:184-213)—— 预热顺手把采集做了 = 有了第二条活路,
#                     而那条活路不在任何 loop_attempt 的记账里 ⇒「今天打了多少」
#                     永远少一块。判据:预热循环遍历的**构造**必须是
#                     `_WARM_PATHS_LOCAL`;两张表互不相交且并集 = 冻结的 25 条;
#                     每条 EXTERNAL 必须写清楚它打到哪一家、代码在哪一行;
#                     EXTERNAL 的调用链里必须真的有一跳碰到网络入口,而 LOCAL
#                     的调用链里一跳都不许有(否则它就该挪进 EXTERNAL)。
#                     S-244 家族:测试文件存在 ≠ 会被运行。
python3 -m pytest tests/test_cache_warm_does_not_call_external.py -q || {
    echo "✗ preflight stage: S-895 阶段 4 —— 预热只热本地缓存(不打外网)红" >&2
    exit 1
}
# 3a-vicesima-octes. S-895 阶段 5:剩下的重复取数。`/coins/{id}` 曾有 4 条活路
#                     (开发者数据 / 分类 / VC 组合 / 社区数据),`/search/trending`
#                     曾有 2 条(前端 trending 栏 / CIS trending map),
#                     `/coins/categories/list` 曾有 2 条 —— 同一个端点、同一组
#                     参数、两个额度池、两种新鲜度口径。
#                     这一份守的是**调用点级**的单一活路(前一份只管文件级,
#                     看不见「同一个文件里写了两遍同一个形状」):每个端点要么
#                     只有 1 个文件 1 个调用点,要么在例外表里写清**为什么**
#                     它问的不是同一个问题;登记与代码必须双向对得上
#                     (登记了却没了 ⇒ 撤;出现了却没登记 ⇒ 红);
#                     `social_collector` 必须是**纯消费者**(它自己再打一次
#                     `/coins/{id}` = 第二条活路)。
#                     S-244 家族:测试文件存在 ≠ 会被运行。
python3 -m pytest tests/test_cg_single_live_path.py -q || {
    echo "✗ preflight stage: S-895 阶段 5 —— CG 调用点级单一活路守卫红" >&2
    exit 1
}
# 3a-vicesima-decies. T-422:CG-less 兜底(默认关)。Jazz 2026-11-21 停了 CoinGecko
#                     订阅 ⇒ `asset_mcap_daily`(CG 源)从 11-20 起 0 行 ⇒ 官方日收盘
#                     卡在 11-19,12-01 也不会自己续(滞回要前一天的正式档)。
#                     这条守的是**兜底默认关时一个字节都不改**:开关关 ⇒ `load_inputs`
#                     的输出与 `score_day` 的输出逐字节相同;开关开 ⇒ 只在「CG 那条路
#                     取不到」的那一维接管,缺的就如实标缺(max_supply / macro.total_mcap
#                     **不许补 0**)。变异测试红 ⇒ 兜底不是装饰品。
#                     S-244 家族:测试文件存在 ≠ 会被运行。
python3 -m pytest tests/test_cis_cg_less_fallback.py -q || {
    echo "✗ preflight stage: T-422 —— CG-less 兜底(默认关/接管/变异测试)红" >&2
    exit 1
}
# 3a-vicesima-bis. T-422 补:兜底接管时**来源要标在行里**。
#                     `cis_official_daily` 只追加 + 不可改(触发器拒 UPDATE/DELETE)
#                     ⇒ 发出去的档事后补不了标记 ⇒ 标记必须在发布之前就在行里。
#                     而口径差是真的(成交额差 6.5–34 倍、M 支柱低 ~24 分、14/23 等级会变)
#                     ⇒ 不标出来,下游会把口径断读成真实变动。
python3 -m pytest tests/test_cis_cg_less_fallback_provenance.py -q || {
    echo "✗ preflight stage: T-422 补 —— 兜底接管的来源标记(口径断点)红" >&2
    exit 1
}
# 3a-vicesima-ter. S-900(2026-11-23):CG 停供期间正式 CIS 恢复按日发布。
#                     兜底在登记的停供窗内默认开(原来「默认关、要有人去配变量」⇒ 装上两天没人开,正式档停了四天);
#                     只接停供起的日子(否则开关一开就拿 Binance 去补历史上 CG 缺的日子 = 改写历史);
#                     成交量按币校准并把来源与比值写进行里;没有兜底价的名字照样补总量
#                     (CG live 一空,重建档 1,419 天的 F 支柱被写低约 30 分,循环一直报 ok)。
python3 -m pytest tests/test_cis_cg_less_outage_default.py -q || {
    echo "✗ preflight stage: S-900 —— CG 停供窗内的兜底(默认开 / 不改历史 / 成交量校准 / 总量)红" >&2
    exit 1
}
# 3a-vicesima-quater. 2026-11-23:MCP 的宏观脉搏在上游缺值时对所有 agent 报 TypeError(None 进了格式化)。缺就写 n/a。
python3 -m pytest tests/test_mcp_macro_pulse_missing_inputs.py -q || {
    echo "✗ preflight stage: MCP 宏观脉搏 —— 上游缺值时报错或把缺写成 0" >&2
    exit 1
}
# 3a-vicesima-quinquies. S-906(2026-11-23):盘中引擎在 CoinGecko 取不到时把市值编成「成交额 × 20」,
#                     公开接口上挂了四天(ETH「市值」77 亿;每个名字的量 / 市值恰好都是 5%)。硬规则 9:宁缺勿造。
#                     现在 = 价 × 本库最近一份流通量;没有快照 ⇒ 0(= 缺)。这条钉住那个函数里不再有从成交额推市值的路。
python3 -m pytest tests/test_t2_market_cap_is_not_invented.py -q || {
    echo "✗ preflight stage: S-906 —— 盘中引擎又在从成交额推市值,或「价 × 流通量」那条路坏了" >&2
    exit 1
}
# 3a-vicesima-sexies. S-908(2026-11-23,Jazz「读取后是否落表」):全宇宙行情的即时值(价 / 市值 / 量 / 流通 / 总量 / 上限 /
#                     BTC 占比)此前只进缓存,取完就没了;CMC 的回包一份都没落过。现在每 30 分钟落一份 `market_snapshot`,
#                     请求路径先读表。CMC 按代码查币会查错 ⇒ 身份对不上的不落、点名。
python3 -m pytest tests/test_market_snapshot.py -q || {
    echo "✗ preflight stage: S-908 —— 行情快照(落表 / 身份核对 / 请求路径先读表 / CMC 日预算)红" >&2
    exit 1
}
# 3a-vicesima-septies. S-908(Jazz「研究时候是否直接走了 api 而不是走我们数据库」):研究 / 脚本区直接写 CoinGecko 主机名的
#                     文件 24 个(不过闸门、不记账)。名单只许变短;信号结算「先读库、库里没有才回落」的顺序一并钉住。
python3 -m pytest tests/test_research_reads_the_db.py -q || {
    echo "✗ preflight stage: S-908 —— 有新脚本直接打 CoinGecko(读库,或走 data_layer 过闸门);或名单里的文件已清、没从名单拿掉" >&2
    exit 1
}
# 3a-vicesima-octies. S-909 / T-432(2026-11-23):正式 CIS 的第二层兜底 —— 行情快照的收盘批次,只补库里没有任何场所价的名字
#                     (HYPE / SKY 停供期间在正式档里一行都没有)。钉的是边界:已有来源的名字逐字节不动;门不过不补;来源写进行里;
#                     回看价走旁路不塞日子;**BTC 占比与供给上限没接**(两家口径差正好跨过状态判定的门槛 / 会给 BNB、INJ 凭空加分)。
python3 -m pytest tests/test_cis_snapshot_layer.py -q || {
    echo "✗ preflight stage: S-909 —— 正式 CIS 第二层(收盘快照补缺)的边界红:动了已有来源的名字 / 门没拦住 / 来源没写进行 / 占比或上限被接上了" >&2
    exit 1
}
# 3a-vicesima-nonies. S-913 / T-434(2026-11-25,Jazz「各行各业各地区的龙头」「公开免费的就够」):龙头网格的研究宇宙进周度
#                     整段重取、SEC 原始财报事实进同一循环。钉的是:不和 World50 撞代码、不猜代码(EODHD 404 的交易所不许出现)、
#                     名单与研究产物一致、财报事实按预注册的规则存(时点值 / 年初至今 / 最早报送)、只对 SEC 代码表里的公司发请求。
python3 -m pytest tests/test_leaders_grid.py -q || {
    echo "✗ preflight stage: S-913 —— 龙头网格研究宇宙 / SEC 财报事实红:撞了候选池代码 / 名单与 grid_v2.json 不一致 / 事实的存法改了" >&2
    exit 1
}
# 3a-vicesima. S-360: docs/SPINE.md 必须描述现在的代码。SPINE 是 agent 重组
#                    记忆时对齐方向的基准 —— 一份过期的方向基准比没有更坏。
#                    实测动机:10 个文件 12 行注释断言 signal_outcomes 死了
#                    122 天,每条写下时都真,今天全假,当天误导了一次排查。
#                    本检查要的是「文档与代码说同一件事」,不是「代码已干净」——
#                    一个要求世界完美的门会被关掉,一个要求文档诚实的门不会。
python3 tests/test_spine_is_current.py || {
    echo "✗ preflight stage: S-360 SPINE 与代码漂移" >&2
    exit 1
}
# 3a-vicesima-prima. S-361 P0:ohlcv_daily_canonical 落后基表 39 天而无人知 ——
#                    asset_id 自 08-06 全 NULL,被视图的 INNER JOIN 整批丢掉。
#                    视图照常返回 485k 行,只是旧的,所以没有消费者报错。
#                    已修 LEFT JOIN + coalesce + 写入触发器,但那些都是**机制**;
#                    这条查的是**后果**,机制被谁改掉都拦得住。
#                    无凭据时打印 NOT CHECKED 并放行(Mac 侧 preflight 才有凭据)。
python3 tests/test_canonical_keeps_up_with_base.py || {
    echo "✗ preflight stage: S-361 canonical 落后基表" >&2
    exit 1
}
# 3a-undevicesima-sexies. S-341c (Change 1 Stage 3): mypy --strict on the
#                    two-file scope (store.py + store_result.py ONLY). The
#                    discipline is the locked-in envelope contract: any future
#                    writer MUST return StoreResult[T], not bare bool — the
#                    50-error pile-up that lived in store.py was fixed in this
#                    commit (cast() for cache lookups, explicit -> None on
#                    ConnectionManager methods, WebSocketState.CONNECTED instead
#                    of int literal 1). Scope doctrine (per plan evaluation):
#                    --strict on the WHOLE repo would surface ~thousand
#                    unrelated typing errors; the two-file scope is the
#                    contract that's worth the lock-in. Reader-side typing
#                    (supabase_get_*) was deliberately OUT of this commit —
#                    they go in a separate PR when reader-side envelope
#                    migration lands.
mypy --strict src/api/store.py src/api/store_result.py || {
    echo "✗ preflight stage: S-341c mypy --strict (store + store_result) red" >&2
    exit 1
}
# 3a-vicies. no .sql file grants PUBLIC read or write (2026-08-15, S-167).
#            Measured live with `set local role anon`: api_keys readable (1 row),
#            signal_track_record readable (836 rows), experiment_runs readable
#            (43 rows). The last two ARE the product — ARCHITECTURE.md: "the
#            scarce resource is verifiable forward track record; the validation
#            apparatus IS the product." Readable with the key that ships in the
#            browser bundle.
#            WHY THE 2026-07-30 HARDENING MISSED IT: it added `<table>_service_only`
#            policies with USING (false), which READ like denials. Postgres
#            PERMISSIVE policies are OR'd — a permissive policy cannot subtract, so
#            USING(false) OR USING(true) = allowed. Lesson #71 was "a linter's
#            silence is not safety"; this is "a policy that reads like a denial is
#            not a denial", and it is worse, because the false denial made the
#            table look audited and audited things stop being checked.
#            Separately: 33 write grants + 23 read grants to PUBLIC across 8
#            migration files, none of them live. Drift ran FILE-MORE-PERMISSIVE-
#            THAN-PRODUCTION — the dangerous direction, since these files are
#            idempotent, exist to be re-run, and one WAS re-run that same day.
#            Two of this guard's own findings were mine: it first matched the
#            comments it had just written (the SIXTH guard-reads-its-own-prose bug
#            here), and it caught three permissive USING(false) policies I added
#            in the same hour as the ledger entry explaining why they do not work.
python3 -m tests.test_no_sql_file_grants_public_access
# 3a-unvicies. a read-only production must be impossible to miss (2026-08-15,
#              S-168). The live deployment reported `environment: replica`, so
#              S-149's role gate refused EVERY write to the system of record —
#              cis_scores, beta_core_nav and experiment_runs all stop on
#              2026-08-12, three days before anyone noticed. The Mac T1 engine
#              was pushing the entire time (last_cis_push age 38 min, 43 assets,
#              stale=false): the push arrived, returned 200, and was discarded.
#              Arriving-and-discarded looks exactly like arriving-and-stored.
#              ROOT: a belief about another system, written down and never
#              probed. runtime_role.py said "Railway sets ENVIRONMENT=production
#              explicitly, so the mapping preserves the live deployment". It does
#              not. The sentence was emphatic — "deliberate and load-bearing" —
#              and that emphasis is what stopped anyone checking. Confidence in
#              prose is not evidence, and a comment cannot probe an env var.
#              `environment: replica` was on /health the whole time; it names the
#              ROLE, not the CONSEQUENCE. Every failure this week had that shape:
#              the state was visible and the consequence was not. So /health now
#              carries a `writes` block that says "READ-ONLY — nothing is being
#              persisted" in words and names the exact fix.
#              Also pins the gate FAILING CLOSED: unset must stay replica.
#              Defaulting to production would let any laptop write the LP-facing
#              record, which is worse than the outage it would prevent.
python3 -m tests.test_production_can_write
# 3a-duovicies. Mac-lane writes come through Railway, and cannot report a write
#               that did not happen (2026-08-18, S-169 / Mac-A's
#               §NO-DIRECT-SUPABASE step 2). Confirmed 2026-08-16 on the Mac:
#                 [M-WO-D1] built 58 rows ... ERROR SUPABASE_KEY missing ...
#                 [M-WO-D1] push complete
#               Build succeeded, write did not, script said "complete". Measured
#               2026-08-18: asset_embeddings_history 0 rows, risk_meter_history
#               0 rows — that path never landed a single row. Mechanism: the Mac
#               .env holds the ANON key and both RPCs are SECURITY INVOKER, so
#               they run with the caller's privileges and RLS denies the tables.
#               service_role is deliberately in no .env, so the write is routed
#               to the process that already holds it rather than the key handed out.
#               PINS: ok=false always carries rows_written=0 and a NAMED reason
#               (role gate vs Supabase rejection — different owners, different
#               fixes, and collapsing them sent us down the wrong one twice this
#               week); and the write uses supabase_rpc_write, not the ungated
#               supabase_rpc, which predates S-149 and would have put Mac writes
#               OUTSIDE the boundary while supabase_insert_table beside it refuses.
python3 -m tests.test_mac_push_wrappers
# 3a-trevicies. §NO-DIRECT-SUPABASE step 5, INFO-ONLY for now. Sequence is
#               (1) Mac sweep → (2) wrappers → (3) Mac switches callers →
#               (4) backfill → (5) this goes hard-fail. Step 2 landed today;
#               step 3 has not, so failing now would block every push on a
#               violation that is expected, and a gate that fires on known-and-
#               planned state teaches people to use --no-verify.
#               Three-valued: violations / clean / NOT-CHECKED-because-unmounted.
#               The third state is said out loud — this greps a Mac volume absent
#               from the sandbox and CI, and a silent skip would report "clean"
#               from a machine that never looked (the S-163 vacuous-pass hazard).
#               Flip with NO_DIRECT_SUPABASE_STRICT=1 once step 3 lands.
bash scripts/check_no_direct_supabase.sh
# 3a-quattuorvicies. every <Component> used in .jsx is in scope (2026-08-18,
#                    S-171). Clicking "Asset Radar" gave a BLANK page, sidebar
#                    and all: `ReferenceError: AssetRadar is not defined`.
#                    App.jsx:390 rendered it; App.jsx never imported it. The
#                    import was lost in 227edcd (App.jsx 1046 -> 445); the same
#                    split dropped DiagnoseHome, which a human caught in e9c5b4d.
#                    One of the two was noticed. The other shipped.
#                    NOTHING ELSE COULD HAVE CAUGHT IT: the Vite build stayed
#                    green because CISContent.jsx lazy-imports the same component
#                    for its own tab, so the chunk was emitted and no warning
#                    fired — a module referenced somewhere is not a module in
#                    scope here, the same distinction as "declared in a .sql
#                    file" vs "exists in the database" (S-166). The
#                    SectionErrorBoundary could not help: the name resolves while
#                    App itself renders, above every boundary inside App, so the
#                    whole tree unmounted. test_no_undefined_names is PYTHON ONLY
#                    — its founding incident was `market_cap is not defined`
#                    silently killing T2, the identical shape, and the guard's
#                    scope stopped at the language boundary while the code did not.
#                    ESLint 9 IS configured here and `no-undef` does NOT flag it
#                    (measured: exit 0 on a probe). react/jsx-no-undef would;
#                    it needs eslint-plugin-react, which is not installed —
#                    installing it is the correct long-term fix. Until then this
#                    uses a criterion that needs no parser: a name occurring ONLY
#                    as `<Tag` and nowhere else in the file cannot have been
#                    defined. Verified by negative control — removing the restored
#                    import makes it fail on App.jsx again.
python3 -m tests.test_no_undefined_jsx_components
# 3a-undevicesimo-bis. dashboard/dist/ freshness vs dashboard/src/ (B-4, 2026-08-25,
#                       Minimax-B authored). Same shape as the S-171 incident but a
#                       different cause: the build was SKIPPED. `git add src/ ...`
#                       without `cd dashboard && npm run build` and a follow-up
#                       `git add dashboard/dist/` lands a stale bundle on Railway,
#                       which auto-deploys regardless of CI. The guard compares the
#                       newest src mtime to the newest dist mtime; one-way (src
#                       newer → fail). The fix is mechanical and given in the
#                       failure message. Second incident of this shape in 2026-08.
python3 -m tests.test_vite_bundle_freshness
# 3a-undevicesimo-ter. Millennium DD-stop floor (2026-08-25, Minimax-B, §5b-ter).
#                         Every SHIP-verdict StrategyRecord MUST carry
#                         max_dd_stop + capital_action_on_breach +
#                         backtest_included_stop=True. StrategyRecord.validate()
#                         already enforces this at write time (src/data/vector/
#                         strategy_schema.py:305-310) — this test is the backstop
#                         against legacy hand-edited Redis rows and against the
#                         verdict-change-without-revalidate class. Pin the schema
#                         fields exist (a rename without a parallel guard is the
#                         next failure mode). Vacuous-pass logged, not silenced
#                         (S-163 hazard).
python3 -m tests.test_ship_records_have_dd_stop
# 3a-duodevicies. the moat is claimed only where it is measured (2026-08-12, S-141).
#                ARCHITECTURE.md line 164: "A signal we have not run through our own
#                loop is one we must not claim. Claiming it unproven is
#                self-deception, and self-deception cannot teach." Measured live:
#                58/58 assets returned out_of_circle_risk="low" with stage=null and
#                source="market_proxy", and a driver reading "no out-of-circle stress
#                DETECTED" — a negative finding asserted by a test that never ran.
#                The band borrowed the vocabulary of a real holder/attention reading,
#                so a never-firing indicator and a switched-off one rendered
#                identically (S-131's cap_source, on the concept ARCHITECTURE calls
#                the moat). Now: no diffusion input ⇒ band "unmeasured", an explicit
#                diffusion_measured flag, and a driver naming what is missing.
#                This one matters more than the plumbing bugs it resembles because
#                the consumer CANNOT check us — the provenance we hand over IS the
#                product, and provenance that says "measured" when it means "guessed"
#                destroys the proposition rather than one endpoint.
python3 -m tests.test_moat_claims_are_measured
# 3a-undevicies. no route is shadowed by a path parameter (2026-08-12, S-143).
#               FOUR endpoints were deployed and unreachable: /factors/performance,
#               /factors/discovery, /strategy/stats, /ohlcv/coverage. FastAPI matches
#               in REGISTRATION order, and a single-segment /{param} registered first
#               swallows every literal sibling after it.
#               It survived because the 404 is PLAUSIBLE — "Factor 'performance' not
#               found" reads like a missing factor (a data question) rather than a
#               hijacked route (a routing question), so anyone checking concluded the
#               endpoint worked and looked in the wrong place. Same class as S-138's
#               "Key storage failed" and S-141's "low": a believable wrong answer.
#               /factors/discovery was shadowed ACROSS ROUTERS — factors_router's
#               /{factor_id} eating discovery_router's literal — which is invisible
#               when reading either file, so code review cannot catch this class.
#               The guard flattens fastapi.routing._IncludedRouter and asserts the
#               route COUNT: its first version scanned 31 of 197 and printed a clean
#               result, which is the same defect committed inside its own fix.
python3 -m tests.test_no_route_is_shadowed
# 3a-unetvicies. /internal/ rejects anonymous callers — BEHAVIOURALLY (2026-08-30, S-262).
#            Three static scanners answered "how many /internal/ routes lack a token
#            gate" with 13, then 22, and both were wrong: four of the 22 "new" finds
#            (rebalance, sl-tp-exit, research-intake, asset-vectors/rebuild) are gated
#            via helpers named `expected`/`tok`/`_auth()`. A scanner matches SPELLING,
#            not "will this route refuse an unauthenticated caller".
#            In the same hour I gated two endpoints and wrote FOUR consecutive bugs
#            that only fire on the error path (undefined _INTERNAL_TOKEN, unimported
#            HTTPException, `os` shadowed by a later local import). All four passed
#            import, py_compile and the happy path; each returned 500 instead of 401
#            to the exact caller the gate exists to stop.
#            So this guard sends REAL requests, with each route's REAL methods —
#            its own first version only sent GET, read the 404s from 23 POST-only
#            endpoints as "closed", and thereby committed the defect its docstring
#            describes. It found /internal/telegram/webhook accepting anonymous POSTs
#            (`if secret and ...` skipped the whole gate when the secret was unset:
#            absent and correct took the same branch), now fail-closed.
python3 -m tests.test_internal_routes_reject_anonymous
# 3a-vicies. vector schema version is single-sourced (2026-08-12, S-144). Live:
#            asset_embeddings held 72 rows ALL stamped schema_version=2, 18 days
#            stale, with TWO different `dims` (18 and 27) under the same version —
#            and /api/v1/cis/embeddings answered 503.
#            The writer was not dead. embedder.SCHEMA_VERSION went to 3 on
#            2026-08-09 while store.py wrote the LITERAL 2 under a comment claiming
#            it was embedder.SCHEMA_VERSION, and pgvector_store defaulted to 2. So
#            the store stamped a version it was not producing.
#            A version stamp that does not track the thing it versions is WORSE than
#            no stamp: absent, a reader knows they do not know; wrong, they are
#            confident and mistaken. Two dims under one version is the visible
#            symptom of exactly the property a version exists to make impossible.
#            The one test asserting the version asserted ==2 and was never wired
#            into the gate — the check that could have caught the drift was itself
#            holding the stale value, and never ran. Both are fixed and both now run.
python3 -m tests.test_vector_schema_version_is_single_sourced
# 3a-vicies-bis. the stale fallback must survive a COLD process (2026-08-12, S-146).
#              Overnight 08-11→12 every Mac cycle logged "CIS universe build timed out
#              and no cached payload available", and the day's writes died with it:
#              trending_log 0, conviction_verdicts 0, narrative_snapshots 0,
#              cause_snapshots 0, beta_core_nav 0, causal_paper_nav 0 — while
#              cis_scores wrote 116 (it does not depend on that build). ONE SLOW BUILD
#              STARVED EVERY WRITER DOWNSTREAM OF IT FOR A DAY.
#              A stale fallback existed. It read _UNIVERSE_CACHE, a module-level dict,
#              and the scheduler runs each task as a FRESH PROCESS — so the net was
#              empty at the exact moment it was consulted. Present in the code, tested,
#              and unreachable in the one situation it was built for.
#              The fix is not a longer budget (that moves the failure date); it is a
#              cross-process copy, which changes the failure MODE from "no record for a
#              day" to "a record marked stale". Both 503 paths chain to it, and stale
#              is never served silently (S-104).
python3 -m tests.test_stale_fallback_survives_a_cold_process
# 3a-vicies-ter. exactly one process may WRITE the record (2026-08-12, S-149).
#              Running the app locally starts 20+ background loops, a dozen of which
#              write Supabase and share Redis state keys with Railway. Both would
#              have marked beta_core_nav for the same day off different panels — the
#              forward record, the one artefact that cannot be re-derived, becoming a
#              function of which machine woke first. The only thing preventing it was
#              that SUPABASE_KEY happened to be EMPTY locally. Safety by accident.
#              And the default made it worse: ENVIRONMENT defaulted to "production",
#              so an UNSET variable made any laptop a live writer.
#              Boundary is WRITE, not CONNECT — reading prod from a laptop is useful
#              and harmless. Gate sits on the two write functions, not the loops,
#              because loops keep being added and a gate you must remember to apply
#              is one that will be forgotten (same argument as GREATEST living inside
#              api_usage_upsert). Unset ⇒ replica; an unknown role refuses to boot;
#              APP_ROLE=dev is refused until it has a private namespace, because a
#              'dev' writer sharing prod state keys IS the hazard.
python3 -m tests.test_only_one_process_writes_the_record
# 3a-quaterdecies-bis. sizing cannot invert (2026-08-12, S-151). C3's 5x5 conviction
#                table was transposed on BOTH axes: max leverage at max regime
#                unfamiliarity with the weakest signal, and 1.20x gross with no inputs
#                at all. It survived because the table, its smoke test and the hook
#                docstring all agreed with each other — only the module's stated design
#                dissented, so every consistency check passed. A frozen-value check
#                cannot catch this: the table was transposed BEFORE it was frozen, and
#                freezing preserves it. So the guard asserts BEHAVIOUR (monotonicity;
#                no leverage on no information), which holds for every correctly
#                oriented table and fails for every inverted one — including ones not
#                written yet, which is the only guard worth having now that the values
#                live in `strategy_params` and can change without a deploy.
python3 -m tests.test_sizing_cannot_invert
# 3a-quaterdecies-ter. universe membership is recomputed, not inherited (S-153).
#                Measured: universe_membership WHERE universe='investable' had 75 rows,
#                valid_from = 2025-05-03 for EVERY asset including BTC, valid_to NULL on
#                all of them — one birthday, no deaths. Every multi-year backtest that
#                filtered on it was holding, in 2021, a basket selected for surviving to
#                2026. The `coverage` universe carried the truth all along (488 listings
#                back to 2015, 125 recorded delistings); it was never used. The guard is a
#                TRUNCATION test — the answer on the full panel must equal the answer on a
#                panel truncated at as_of — because look-ahead enters through a window
#                boundary or a <= that should be <, and no amount of reading catches that.
python3 -m tests.test_universe_is_point_in_time
# 3a-quaterdecies-quater. capacity tripwire (S-154). R66-C's edge sits in names too
#                small to hold at size: the ten clearing a $5M ADV floor summed to
#                -21.3% of a +154.6% total. At $500M that disqualifies it; at $10k it
#                is irrelevant. Both true, expiring at different times — and the sleeve
#                will never announce that it outgrew its universe, the fills just get
#                worse, and worse fills look exactly like a decaying edge. So the alarm
#                is on SIZE, and the ceiling is RECOMPUTED (COMP measured $1.4M and
#                $0.3M ADV in the same hour, so a stored number is wrong by 4.7x within
#                a session). Also separates the two costs: impact vanishes with size,
#                spread does not and is wider on exactly the thin names carrying the edge.
python3 -m tests.test_aum_tripwire
# 3a-quaterdecies-quinquies. execution log records the MISSES (S-155). The $10k book
#                starting 2026-08-17 exists to measure the one input a backtest cannot
#                have: what we actually pay to trade. R66-C assumed 10bps and showed
#                break-even at 150bps, but that ladder priced FEES — the entire VIP0→VIP9
#                ladder is ~3.3bps while crossing a $1-2M ADV alt perp spread is 25-50bps,
#                which at ~28 rebalances/yr is 56%/yr against a realised ~96%/yr.
#                Posted orders fill through ADVERSE SELECTION, so a fills-only log measures
#                execution as excellent and deletes the tracking error — survivorship moved
#                to the execution layer, and easier to commit here than anywhere else
#                because an unfilled order leaves no trace in the account, the P&L or the
#                exchange statement. An intent is written before the order exists and
#                resolved exactly once, to a fill OR an expiry.
python3 -m tests.test_fill_log_records_the_misses
python3 -m src.data.signals.tests.test_beta_core_size_smoke
python3 -m src.data.signals.tests.test_beta_core_size_hook_smoke
python3 -m src.data.vector.tests.test_embedder_v2_smoke
# 3a-quindecies. inception identity (2026-08-09, S-123). The ① book was re-inceptioned
#                after its v1 run was found to have sized off a 23-day-stale regime.
#                The integrity property this pins is the product's: a forward track
#                record whose NAV can be quietly reset proves nothing, because the
#                reader cannot distinguish sixty days of survival from the sixtieth
#                attempt. So `_INCEPTION_ID` must be a CODE constant — re-inception
#                costs a commit and is therefore dated, attributed and permanent in
#                git log — never an env var, which would move the decision somewhere
#                with no history. All three read paths (state recovery, continuity,
#                published curve) are scoped to the live incarnation and exclude
#                voided rows: unscoped recovery would resurrect the voided NAV on the
#                next cache eviction while logging a healthy recovery, and an unscoped
#                curve would splice a void segment onto a live one and read as
#                continuous. Superseded runs are voided in place, never deleted.
#                (Enforced by test_beta_core_book, already invoked at 3a-octies-2 —
#                 one invocation, so there is no second copy to drift.)
# 3a-quater. venue consolidation — the wrong-ASSET class (2026-08-01). cis_provider
#            mapped HYPE to Binance spot HYPERUSDT, which is Hyperlane: $0.0558 vs
#            Hyperliquid's $52.32, a 937x error that scored the asset D/UNDERWEIGHT
#            through a +256% run while every completeness check stayed green. A
#            populated wrong number is invisible to "is the field set?" and obvious
#            to "do independent venues agree?". Offline/deterministic — the LIVE
#            cross-venue probe belongs in loop_health SENSE, not in a code gate.
python3 -m tests.test_venue_consolidation
# 3a-quinquies. CIS drift detector (the HYPE case, 2026-07-30): pure detection
#              logic must regress-safe; live supabase probe lives in scheduled cron,
#              not in a code gate (offline/deterministic only here).
python3 -m tests.test_cis_drift_detector
# 3a-sexies. ⓠ REGIME OVERRIDE enforcer (2026-08-06, first cut): wraps research-side
#             m_wo_q_o1_stablecoin_gate.assign_band_hysteresis into production-shape
#             API (apply_regime_override, apply_regime_override_series). PIT-safe,
#             allows only the v1 allowed-cap set {0.0, 0.5, 1.0, 1.3}.
python3 -m tests.test_regime_override_enforcer
# 3a-septies. ⓠ REGIME OVERRIDE paper track (2026-08-06, parallel paper NAV under
#              enforcer). Tests pure backtest/aggregation logic; live paper runner
#              is wired into daily_runner.py post-validation (60d forward paper).
python3 -m tests.test_fusion_paper_regime_track
# 3a-octies. build_l1_observations.py smoke (2026-08-07, Lesson #72 follow-up): the
#             script's --diagnose probe verifies the live Supabase key against the
#             server (the 2026-08-02 forged-key class). It cannot run inside the
#             offline gate; this test pins the script shape (imports, constants,
#             resolve_panel_source('none'), compute_panel_series, diagnose()
#             contract) so a structural regression can't reach Railway. The actual
#             network probe belongs in the scheduled cron path.
python3 -m tests.test_build_l1_observations_smoke
# 3b. contract schema echo — the drift class preflight previously couldn't see (Mac push schema
#     changed, Railway didn't follow). Prints the canonical SCHEMA_VERSION so it's in every log,
#     and fails loudly if the contract module stops importing.
python3 - <<'PY'
from src.api.contracts.cis_push import SCHEMA_VERSION
from src.data.vector.embedder import SCHEMA_VERSION as VEC_SCHEMA, ASSET_DIMS_V2
print(f"  ✓ cis_push contract SCHEMA_VERSION={SCHEMA_VERSION} · vector schema v{VEC_SCHEMA} ({ASSET_DIMS_V2}-dim)")
PY

# 3a-quinvicies. the two forward records actually record (2026-08-18, S-173).
#                S-172 measured -1.85% 20d excess (t=-5.23) for depth-up/price-flat
#                IN SAMPLE; depth_divergence_log tests it forward, inception
#                2026-08-18, gate 2026-10-17. holder_concentration_history is the
#                timeseries holder_provider.py has been deferring since inception
#                — its own code reads `"chuquan": False,  # Phase 2 (needs
#                timeseries)` and every refresh wrote concentration into a TTL'd
#                Redis map and let yesterday expire. A velocity cannot be computed
#                from one snapshot, so the entire holder-cohort direction was
#                gated behind a table nobody created.
#                GUARDS TWO PROPERTIES, both learned the hard way this week:
#                (1) a row records how much of the panel it saw. The FIRST call to
#                refresh_depth_divergence() wrote 25 rows against a 262-symbol
#                panel — the Crypto feed is 10 days stale while the other classes
#                are current. Unrecorded, the log fills with 25 rows a day and
#                looks healthy.
#                (2) an outcome column is never written at creation time, and a
#                failed persist is REPORTED. Six incidents this week were all the
#                same shape — computed and discarded, healthy from outside:
#                activation_z (no write path), the strategy library in a 24h Redis
#                key, signal_outcomes dead 104 days, eleven missing tables, a
#                read-only production, asset_embeddings_history at 0 rows.
#                Also pins compliance (#1): the emitted vocabulary is
#                UNDERWEIGHT/NEUTRAL only — a negative conditional in a long-only
#                book is a WEIGHT decision, never a direction.
python3 -m tests.test_forward_records_actually_record

# 3a-sesvicies. the page's two curves must size a position the same way
#               (2026-08-19, S-176). The Signal Performance page showed
#               "CUMULATIVE ALPHA −97.45%" on the chart and "MAX DRAWDOWN −37.31%"
#               in the stat strip — same book, one page, 60 points apart.
#               _compute_metrics builds THREE compounding loops. The POSITION_FRAC
#               correction (whose own comment names "the -94% artifact") had landed
#               on the one feeding max_drawdown and CAGR, and on NEITHER of the two
#               dated series the chart renders. **The fix reached the statistics
#               and missed the picture.** Instance, not class — the same shape as
#               eleven tables made one at a time, a probe that checked reads only,
#               and a schema_version defaulted in one writer and not its twin.
#               The third loop was found only because this guard sweeps EVERY
#               compounding loop rather than the one that prompted it.
#               ⚠️ It protects the arithmetic, not the strategy: alpha win rate is
#               26.6% and average 30d alpha −4.09%. Removing an artifact that sat
#               on top of a real problem is not fixing the problem.
python3 -m tests.test_both_equity_curves_agree_on_position_size

# 3a-septvicies. one definition of "how honest is this vector" (2026-08-19, S-178).
#                asset_embeddings_history has two writers: backfill_embedding_history.py
#                computed measured_dims / source_completeness inline and dropped thin
#                rows; the Mac daily push wrote neither and dropped nothing. One table,
#                one honest writer and one not — S-169's shape, and the daily path
#                would have filled it with vectors nobody could tell from complete ones.
#                THE NUMBER WAS ALMOST WRONG: Minimax-A's plan proposed
#                MIN_MEASURED_DIMS = 4, having read MIN_SHARED_DIMS = 4 — a different
#                quantity (cosine's refusal threshold). The write floor is 10 of 27.
#                Acked as written, the two writers would have run two thresholds, which
#                is exactly the hole the shared helpers were closing. He asked for it to
#                be confirmed from source rather than trusting his own reading; that
#                request is what caught it.
#                Pins: one owner for the floor · writers import SCHEMA_VERSION and never
#                assign it · pgvector column stays NULL so unmeasured never becomes
#                measured-zero (I1) · no always-True honesty flag (S-105 in column form)
#                · the receiver ECHOES what arrived and does not reject on mismatch,
#                because a receiver cannot know which of two deployments is right.
python3 -m tests.test_one_definition_of_honesty

# ── S-180/S-181: the T1↔T2 boundary ──────────────────────────────────────────
# A Redis read failure was indistinguishable from "the Mac has not pushed", so
# one dropped request demoted all 58 assets to T2 at once — a ~13-point score
# shift that crosses the grade AND positioning boundaries — and the hourly loop
# wrote those rows into cis_scores as the permanent record. 8 of 266 hours
# affected (3.0%), 473 rows, most recently inside the 08-19 rally window.
# Pins: the read reports WHY it is empty · the tier decision uses that status ·
# the T2 writer checks the table before shadowing a live T1 · not-knowing blocks
# the write · two views of one number refresh on one clock · no UI box promises
# an indicator no endpoint produces · no SWR window outlives what it caches.
# Each assertion verified to FAIL under a reintroduction of its bug.
python3 -m pytest tests/test_tier_integrity.py -q || {
  echo "  ✗ tier-integrity suite FAILED — do not push"; exit 1; }
echo "  ✓ tier integrity (S-180/S-181)"

# ── S-185: PostgREST filter columns must exist ───────────────────────────────
# The S-180 occupancy guard filtered cis_scores on `created_at`, which has never
# existed (it is `recorded_at`). PostgREST 400s → the helper says "could not ask"
# → the fail-closed writer declines → the hourly T2 snapshot silently wrote
# nothing for two cycles, with no error raised anywhere. A fail-closed guard
# converts a typo into a SILENT outage, so the guard needs a guard.
# Authority is schema/public_columns.json (live information_schema), NOT
# scripts/*.sql — those have drifted, and validating against them produced three
# false positives and zero true ones.
python3 -m pytest tests/test_postgrest_columns_exist.py -q || {
  echo "  ✗ a PostgREST filter names a column that does not exist — do not push"; exit 1; }
echo "  ✓ postgrest columns exist (S-185)"

# ── S-186/S-187: the macro brief ─────────────────────────────────────────────
# Pins: ONE prompt in the repo (a second one had zero callers for six weeks and
# was the file an "upgrade the prompt" request landed on first) · compliance
# rules ENFORCED not merely requested, because a P0 asked politely of a 9B local
# model is not a P0 · the receiver rejects before publishing · unmeasured inputs
# named absent, never narrated (I1 in prose) · the CDN window derived from the
# poll interval so the cache cannot silently become the freshness ceiling.
# 12 mutations, 12 caught.
# T-017: the Railway template fallback carried advice ("Accumulation zones",
# "Allocate across grades") and never went through validate_brief; the 24h
# change was read from a key macro-pulse does not have, so both paths said
# "flat" on a -6.4% day. S-425 rides the same gate: a date-only _parse_dt was
# naive, so 4 of 5 prediction sources never wrote one outcome since mid-August.
python3 -m pytest tests/test_macro_brief_contract.py tests/test_macro_template_brief.py tests/test_prediction_resolver_sources.py -q || {
  echo "  ✗ macro-brief contract FAILED — do not push"; exit 1; }
echo "  ✓ macro brief contract (S-186/S-187)"

# ── S-189: the search discount ───────────────────────────────────────────────
# `experiment_runs.dsr` existed from the day the table was created and was never
# populated once, while R70's best-of-grid Sharpe sat on an investor page with no
# multiple-testing correction. Computed: DSR 0.27 at the honest N of 216 against
# a 0.95 bar, and the observed 1.58 is BELOW the 2.38 that chance alone is
# expected to produce as the best of 216 draws. Pins: the page reports what the
# module computes · no forward promise on an investor surface · the finding
# itself, so a future re-run that "passes" stops the push instead of shipping.
python3 -m pytest tests/test_deflated_sharpe.py -q || {
  echo "  ✗ deflated-Sharpe suite FAILED — do not push"; exit 1; }
echo "  ✓ search discount (S-189)"

# ── S-191/S-192: the price source ────────────────────────────────────────────
# Asked whether the book caught the 08-19 rally, our stored CoinGecko bars said
# BTC +0.30% and Hyperliquid said +7.15%. Ours were right about the number and
# wrong about the DAY: `trade_date=2026-08-19` holds HL's 08-18 close, because
# the CoinGecko writer stamps rows with the WRITE date rather than the bar date.
# Hyperliquid ships the epoch with the candle, is not geo-blocked (Binance is,
# from Railway US — 1 of 262 panel symbols had a bar), and is the venue we will
# execute on. Pins: the date comes from the bar not the clock · a separate
# source label so two bar conventions never splice · the coverage floor blocks
# the write · the loop is actually registered.
python3 -m pytest tests/test_hyperliquid_source.py -q || {
  echo "  ✗ hyperliquid source suite FAILED — do not push"; exit 1; }
echo "  ✓ price source integrity (S-191/S-192)"

# ── S-193: ONE pinned price route ────────────────────────────────────────────
# Jazz: 交易和读取的 route 都要写死啊,不可以乱来啊 — "不然就是回测好看,实盘根本
# 没办法用,就算给你接 TradingView 和 Hyperliquid 就是浪费钱."
# The read path resolved a fallback chain while the trade path is one venue; the
# two disagreed about ETH on 08-19 by seventeen points. Pinned: tradeable symbols
# price from the venue or REFUSE — never a substitute. And the ① book may only
# hold what the venue lists (88 of the 262-name panel), because a NAV for an
# unholdable portfolio is exactly the backtest-good/live-impossible failure.
python3 -m pytest tests/test_price_route.py -q || {
  echo "  ✗ price-route suite FAILED — do not push"; exit 1; }
echo "  ✓ pinned price route (S-193)"

# ── S-323r: the valuation window is 30 min wide; we were using one second ────
# §3 gives an INTERVAL — 00:05 UTC, tolerance ±30 min, refused rather than
# marked late. All eight book loops were "wake, try once, fail, sleep 24h", so
# 29 of those 30 minutes were never used. On 2026-09-09 the venue listing
# blipped at 00:05:39 and cost ① an unrepeatable day of the forward record.
# The boundary is untouched: past tolerance it still refuses and never marks
# late. What is guarded here is that all seven loops share the retry, and that
# outside the window it still attempts exactly once.
python3 -m pytest tests/test_mark_retries_inside_the_valuation_window.py -q || {
  echo "  ✗ valuation-window retry suite FAILED — do not push"; exit 1; }
echo "  ✓ book loops retry inside the valuation window (S-323r)"

# ── S-323s: a refusal with no expiry is how a guard becomes an outage ────────
# S-296: 「一个只拦不导的守卫,会把违规变成缺口」. Every outage in the S-323
# chain was a CORRECT refusal that then never cleared, and for a product made of
# a continuous daily record a refusal that persists is outcome-identical to a
# crash. The console therefore requires every refusal it calls "correct" to
# declare clears_when / owner / stale_after_days, and to become an alarm again
# when it overruns. Guards the classifier, not the display.
# ── S-323u/v: bulk prices come from PAID sources, never a free venue ────────
# JAZZ, repeatedly: 「不可以那么多资产打向免费 api。多资产重复调取要走付费 api。
# binance 和 hyperliquid 这些是进入交易之后才调取。」
# Measured 2026-09-09: EIGHT paper books looped their universe against
# fapi.binance.com; pod_aggregator twice per symbol. source_policy documented
# the rule and named the first violator, in the same repo, for weeks — and the
# violator never called it. A rule in prose gets re-broken; this one fails here.
# ── S-327: a book must ask the TABLE, not its own cache ─────────────────────
# Measured 2026-09-11: five book loops reported ok with zero failures for two
# days while their NAV tables had not grown since 09-09. `already_marked` is in
# PROGRESS_STATUS, and six books returned it on cached state alone, so one
# failed write made every later run a silent success.
# S-321 fixed exactly the two books then under investigation, by copy-pasting a
# private helper into each. The scope of a lesson has to be the class.
# ── S-332: pandas 3 removed APIs — a helper can kill a book's daily mark ────
# 2026-09-12 via book-dryrun: pod_aggregator died on
#   TypeError: NDFrame.fillna() got an unexpected keyword argument 'method'
# from ONE line in w5_forensics_external.py, imported by pod_aggregator, r62 and
# r63 alike. The sandbox runs pandas 2.x where it is merely deprecated;
# production runs 3.x where it is gone — passing locally was not passing.
python3 -m pytest tests/test_pandas3_removed_apis.py -q || {
  echo "  ✗ a live module uses an API pandas 3 removed — do not push"; exit 1; }
echo "  ✓ no pandas-3-removed APIs on a live path (S-332)"

python3 -m pytest tests/test_a_book_asks_the_table_not_the_cache.py -q || {
  echo "  ✗ a book trusts its cache over the record — do not push"; exit 1; }
echo "  ✓ books verify the NAV row exists before skipping (S-327)"

# ── S-334: a failed write may not be reported as a mark ──────────────────────
# S-327 made the books stop trusting their cache about whether they had written.
# It did NOT make them look at whether the write they then performed SUCCEEDED.
# Measured live 2026-09-12: six books reported marked/ok for three days with
# `breaker OPEN` and their NAV tables frozen at 09-09, because every one of them
# discarded the return value of its own insert — and `supabase_insert_table`
# reports failure by RETURNING False, so the surrounding try/except never fired.
python3 -m tests.test_a_failed_write_cannot_report_marked || {
  echo "  ✗ a book can report a mark it never persisted — do not push"; exit 1; }
echo "  ✓ a failed write cannot report marked (S-334)"

# ── S-335: the failure path S-334 added must actually execute ────────────────
# /internal/book-dryrun returned six clean `marked` results minutes after S-334
# landed, and `dry_run=True` skips the entire `if not dry_run:` branch — which is
# everything S-334 changed. Six green results, zero lines of the new code run.
# This drives each writer with a FAILING insert, the branch no other check reaches.
python3 -m tests.test_the_write_failure_path_actually_runs || {
  echo "  ✗ a book cannot report its own write failure — do not push"; exit 1; }
echo "  ✓ the write failure path actually runs (S-335)"

# ── S-336: a curve that never moves is not a track record ────────────────────
# fusion_paper_nav, live 2026-09-12: 26 marks, ONE distinct value in every column
# that constitutes a record. nav 0.9995 every day, daily_return exactly -cost,
# NAV never compounding. w_held came back empty, the P&L loop never executed, and
# an empty accumulation was written as a flat day — S-194, in the one book that
# never called weighted_mark. `validated` flips true at 60 days; at mark 60 this
# would have certified sixty identical rows.
python3 -m tests.test_a_curve_that_never_moves_is_not_a_record || {
  echo "  ✗ a book records a curve it cannot have observed — do not push"; exit 1; }
echo "  ✓ a curve that never moves is not a record (S-336)"

python3 -m pytest tests/test_books_do_not_fan_out_to_free_venue_apis.py -q || {
  echo "  ✗ a book is pricing its universe off a FREE venue API — do not push"; exit 1; }
echo "  ✓ bulk prices on paid sources; venue reads are post-trade (S-323u/v)"

python3 -m pytest tests/test_ops_console_classifies_by_remedy.py -q || {
  echo "  ✗ ops-console classifier FAILED — do not push"; exit 1; }
echo "  ✓ console sorts by remedy; refusals carry an expiry (S-323s)"

# ── 2026-09-18: CI Smoke gate must cover scripts/ + tests/ ────────────────────
# Without this, a syntax error in scripts/ops_console.py bypassed the gate
# (ci-smoke.yml paths scope was src-only). S-371 (`import json as _json`
# missing in three try/except branches) is the canonical regression: local
# console rendered as upstream error, gate didn't see it. The test pins the
# paths: scope + the compileall step so a future refactor can't quietly
# narrow it back.
python3 -m pytest tests/test_ci_smoke_paths.py -q || {
  echo "  ✗ CI Smoke paths coverage regressed — do not push"; exit 1; }
echo "  ✓ CI Smoke gate covers scripts/ + tests/ paths"

# ── 2026-09-18: dashboard hosts in FRONTEND_ORIGINS default ───────────────────
# 429 regression: web-production-0cdf76.up.railway.app was missing from the
# default, so anyone opening the dashboard on the Railway auto-URL hit the
# anon bucket (120 rpm / 2000 rpd). Six-component CIS fetch burst tripped it,
# Asset Radar then showed "Data unavailable". The test pins the literal
# default so a future rename / new host doesn't silently drop a host.
python3 -m pytest tests/test_frontend_origins_default.py -q || {
  echo "  ✗ FRONTEND_ORIGINS default regressed — do not push"; exit 1; }
echo "  ✓ every shipped dashboard host is in FRONTEND_ORIGINS default"

# ── S-194: a dead feed is not a flat day ─────────────────────────────────────
# All five paper books computed daily return as `pnl = 0.0` then a conditional
# accumulate, so "could not price" and "did not move" were the same number.
# Measured while the panel ran +23.99% over five sessions: two_layer 6/6 marks
# at 0.00%, beta_core/causal 3/6, combined+scalable stopped entirely. Nothing
# caught it because realized_vol kept rising correctly off the same data.
# One shared guard, weighted by held notional, refusing below 80%.
python3 -m pytest tests/test_mark_coverage.py -q || {
  echo "  ✗ mark-coverage suite FAILED — do not push"; exit 1; }
echo "  ✓ books refuse to mark unpriceable holdings (S-194)"

# ── S-199/S-200: the gate must finish, and T2 must not run behind a request ──
# The direct-write sweep was an unbounded recursive grep over a MOUNTED external
# volume — 0.002s in the sandbox where the volume is absent, minutes on the Mac
# where it is not. It hung a deploy. Now scoped, excluded and hard-bounded, and
# a sweep that cannot finish reports NOT-CHECKED rather than clean.
#
# T2: railway_t2_ms measured 110,390 against a 12,000 budget. Only a COMPLETED
# build writes the cache, so a build that always overruns means the cache never
# fills and every request rebuilds and is cancelled — a deadlock that served 43
# T1-only assets with macro_regime=None. T2 now precomputes off the request path
# with a real budget, exactly as T1 has for months.
python3 -m pytest tests/test_t2_off_request_path.py -q || {
  echo "  ✗ T2-off-request-path suite FAILED — do not push"; exit 1; }
echo "  ✓ T2 precomputed off the request path (S-200)"

# ── S-202: the IC-weight chain must be honest about being empty ──────────────
# `trigger_regime_fitness` returned ok=True with rows=0 for four months while
# cis_regime_fitness stayed empty, the IC multiplier could not load, and CIS
# scored every asset on NEUTRAL weights. Nothing said so — the log line read
# like a normal run. Backfilling realized_return_7d then showed the samples span
# SIX days (and one day for RISK_ON, whose five pillar ICs came out identical at
# -0.017 — a collapsed cross-section). The old floor passed on five pairs from
# one day. Pins: empty is degraded not ok · the floor counts DAYS · a skip says
# why · neutral weights announce themselves.
python3 -m pytest tests/test_ic_weight_chain.py -q || {
  echo "  ✗ IC-weight-chain suite FAILED — do not push"; exit 1; }
echo "  ✓ IC weight chain honest when empty (S-202)"

# ── S-205: bulk fan-out belongs on a paid source ─────────────────────────────
# Jazz had said this before and it was violated twice in one week: 262 symbols
# against Binance's free mirror (panel dead for days), then 232 against a free
# DEX endpoint at ~53 req/s (429 on 57 including BTC, write refused two days).
# Both were "fixed" at the symptom — a floor that blocks, a gentler pace —
# neither touched the rule. A reminder given and violated twice has to become
# something that fails a build.
# And the real lesson was cheaper than either fix: metaAndAssetCtxs returns
# mark/oracle/funding/OI for ALL 232 perps in ONE request. The 232-call loop
# existed because nobody looked for a bulk endpoint.
python3 -m pytest tests/test_source_policy.py -q || {
  echo "  ✗ source-policy suite FAILED — do not push"; exit 1; }
echo "  ✓ bulk fan-out on paid sources only (S-205)"

# ── T-058: MCP tool docstrings must not claim fields absent from responses ────
# T-055 drill_structural surfaced 8 (tool, key) ABSENT-class hallucinations:
# descriptions named fields the actual API response did not expose. Agents
# relying on the description would build schemas that 404 in production.
# Walk the T-055 snapshots recursively; if a description-only token
# (case-insensitive, word-boundary — so `tvl` does NOT match `tvl_usd`
# and `market_cap` does NOT match `market_cap_percentage`) appears in a
# tool's docstring AND the response has zero occurrences of that key,
# the test fails. Six pre-fix docstrings tripped this. Post-fix: 0.
python3 -m pytest tests/test_mcp_descriptions_match_responses.py -q || {
  echo "  ✗ mcp-description-vs-response suite FAILED — do not push"; exit 1; }
echo "  ✓ MCP docstrings match response shape (T-058)"

# ── S-197: pod aggregator guards (Strategy 3) ────────────────────────────────
# The aggregator wraps three cross-sectional legs (R46/R62/R76) inside a single
# book with three safety properties: (1) cross-pod correlation gate drops the
# LOWEST-Sharpe pod on breach (lesson #42, max |corr| < 0.30) so a structural
# surprise that turns two pods into one factor is detected as one, not three;
# (2) vol targeting at 12% ann, with the unit-test bound at 13% so the test
# itself cannot drift the target; (3) per-pod DD circuit breaker at -15% PERMANENTLY
# zeros a pod's contribution, monotonic — recovery is impossible by construction
# because a breached pod is an opinion about regime that has now been falsified.
# Pure-Python + synthetic-data smoke — sandbox-safe and offline.
python3 -m src.research.validation.tests.test_pod_aggregator_smoke || {
  echo "  ✗ pod-aggregator smoke FAILED — do not push"; exit 1; }
echo "  ✓ pod aggregator guards (S-197)"

# ── S-198: cross-asset factor tilt guards (Strategy 4) ────────────────────────
# The long-only tilt is built from three pillars (quality + momentum + low-vol)
# that share three hard properties: (1) tilt_weights NEVER produces a negative
# weight, and the bottom quartile by RANK gets exactly 1/N each so a long-only
# claim is auditable from one DataFrame; (2) PIT-safe z-score — z(t) uses only
# data through t-lag, so a target-day observation cannot influence its own rank
# and the entire claim to "no look-ahead" reduces to one assertion; (3) H3.2
# conviction sizing is hard-clipped to [0.5, 1.75], so the worst-case notional
# exposure is bounded regardless of conviction input.
# Pure-Python + synthetic-data smoke — sandbox-safe and offline.
python3 -m src.research.validation.tests.test_factor_tilt_smoke || {
  echo "  ✗ factor-tilt smoke FAILED — do not push"; exit 1; }
echo "  ✓ cross-asset factor tilt guards (S-198)"

# ── S-205: R76 strategy-2 paper-book guards (Strategy 2) ─────────────────────
# R76 is the only survivor of the cross-sectional funding-residual family
# (LEVEL=✓ / IVOL=PARTIAL / MOMENTUM=PARTIAL). Three hard properties the
# 770-day-panel verdict (gross_t=+2.06, OOS_t=+2.47, 5/6 windows positive)
# depends on: (1) the score is cross-sectionally demeaned (mean-zero per
# time) so the long/short legs balance to zero gross; (2) the target
# weights split into 3 terciles with gross=2/3 (R76 standard); (3) the
# cell constants are frozen at the validated best cell
# (5d/0bps/k=3/high_fund_long on 28-asset strict universe) so live
# execution cannot drift from the verdict.
python3 -m src.research.validation.tests.test_r76_strategy2_smoke || {
  echo "  ✗ r76-strategy-2 smoke FAILED — do not push"; exit 1; }
echo "  ✓ R76 strategy-2 paper-book guards (S-205)"

# ── S-217: simulate-paper-trade harness guards (§SIMULATION-60D, Seth 2026-08-24)
# Per user directive "继续模拟两个赚钱的策略的运行 不用60day真实记录", the 60d
# forward-clock gate on §STRATEGY-DISCIPLINE is WAIVED in favor of SIMULATED
# marks produced by simulate_paper_trade.py. This harness re-uses the same
# frozen cells as R77 (fusion) and R76 (standalone) and runs the actual L/S
# engine on real historical data. Five hard properties the simulation
# depends on: (1) score_r76 is mean-zero per time; (2) _cadence_ls_sim
# returns a Series aligned to rets.index; (3) R76 frozen cell matches
# the backtest (5d/0bps/k=3/high_fund_long on 28 assets); (4) R77 frozen
# weights match the backtest (w_R46=0.25/w_R62=0.75/w_R76=0.30); (5) the
# output directory exists.
python3 -m src.research.validation.tests.test_simulate_paper_trade_smoke || {
  echo "  ✗ simulate-paper-trade smoke FAILED — do not push"; exit 1; }
echo "  ✓ simulate-paper-trade harness guards (S-217)"

# ── S-206: a citation must point at something ────────────────────────────────
# Measured 2026-08-24: 30 S-numbers were cited in code and in this file's own
# stage banners with NO ledger entry anywhere — including nine written the same
# week. The banner above says "(S-197)"; there is no S-197. A citation nobody can
# follow is a justification that exists only inside the head of whoever wrote it.
bash scripts/check_ledger_citations.sh || {
  echo "  ✗ dangling ledger citation — do not push"; exit 1; }

# ── S-237: 规则 #8 —— 投资人可见的前端不出现实现细节 ─────────────────────────
# CLAUDE.md 硬规则 #8 写了几个月,从来没有任何东西检查它。实测 2026-08-25:
# QuantMonitor.jsx 两处上屏文本带模型名,而 App.jsx 把它渲染在主面板首屏。
# 守卫先剥注释再匹配 —— 否则一条"此处禁止模型名"的注释自己就会命中。
python3 -m tests.test_no_investor_facing_internals || {
  echo "  ✗ 规则 #8 违规 — do not push"; exit 1; }

# ── S-236: src/research 必须真的能 import ────────────────────────────────────
# py_compile 只查语法,app boot smoke 不碰 research —— 于是一个 import 就炸的模块
# 可以躺任意久。实测 2026-08-25:11 个模块 import 失败,其中 8 个是因为我在
# S-189 整份重写 deflated_sharpe 时删掉了 8 个模块依赖的名字(含 signal_factory)。
# 三值:ok / missing(已声明依赖本环境没装)/ broken(真错)。只有 broken 让构建失败。
python3 -m tests.test_research_imports || {
  echo "  ✗ src/research import 失败 — do not push"; exit 1; }

# ── S-244: 存在的测试必须真的被运行,而且调用方式要对 ────────────────────────
# S-243 的台账写着「回归测试:tests/test_one_regime_one_spelling.py(13 passed)」。
# 文件在,13 条断言全绿 —— 而 preflight 里没有一行提到它,所以它从写完那天起
# 一次也没跑过。实测 2026-08-27:tests/ 75 个文件里 9 个从未被引用,
# 合计 74 条绿断言守护空气,外加 test_factory 的 9 条红断言无声地烂着。
#
# 这条守卫的分类器我连错两次(先"有 def test_ 就算 pytest 式",再"__main__ 里
# 必须有 sys.exit"),两次都刷出几十条假阳性 —— 所以它自带合成样本负控制,
# 分类器坏了先响,不报结论。
python3 -m tests.test_every_test_is_registered || {
  echo "  ✗ 有测试文件从不被运行,或调用方式执行不到断言 — do not push"; exit 1; }

# 下面九条是 S-244 补注册的。它们此前全部存在、全部有断言、全部从不运行。
python3 -m pytest tests/test_one_regime_one_spelling.py -q || {          # S-243 回归
  echo "  ✗ 一份响应里出现了两个 regime — do not push"; exit 1; }
python3 -m pytest tests/test_regime_reaches_the_signal_feed.py -q || {
  echo "  ✗ regime 没有走到 signal feed — do not push"; exit 1; }
python3 -m pytest tests/test_outcome_canonical.py -q || {
  echo "  ✗ outcome 规范化 — do not push"; exit 1; }
python3 -m pytest tests/test_cis.py -q || {
  echo "  ✗ CIS 核心 — do not push"; exit 1; }
python3 -m tests.test_pit_replay || {                                    # S-207 自跑式
  echo "  ✗ PIT 重放守卫 — do not push"; exit 1; }
# S-500:_data/strategy_records.json 是 gitignored 的生成物,生成时还要读仓库外的 REPORT.md sidecar。
# 实测 10-07:干净机器上现生成一份,这条测试 14 项红 —— Mac 上能过,靠的是 07-21 生成的旧文件。
# 所以它测的是「这台机器上的旧产物」,不是代码。干净机器上明说跳过,Mac 上照旧跑。
if [ -f _data/strategy_records.json ]; then
  python3 -m tests.test_strategy_vector_smoke || {
    echo "  ✗ strategy vector — do not push"; exit 1; }
else
  echo "  ⚠ strategy vector 跳过:本机没有 _data/strategy_records.json(只在 Mac 侧 preflight 生效,S-500)"
fi
python3 -m tests.test_two_layer_paper_smoke || {
  echo "  ✗ two-layer paper book — do not push"; exit 1; }
python3 -m tests.test_spa_deep_links_resolve || {
  echo "  ✗ SPA 深链 — do not push"; exit 1; }

# ── S-378b C+D: 4 个 dashboard/loop 守卫(S-244 补注册) ──────────────────
# 这些测试在 src/ 修复之后才写,但它们是回归守卫:
# 不在这里跑,下次有人改回原来的旧路径不会被任何东西看见。
python3 -m tests.test_deep_panel_uses_fast_rpc_first || {
  echo "  ✗ deep_panel fast-RPC-first — do not push"; exit 1; }
python3 -m tests.test_deep_panel_floor_counts_reachable || {
  echo "  ✗ S-415 deep_panel 地板分母只数能回答的符号 — do not push"; exit 1; }
python3 -m tests.test_fetch_panel_reads_past_the_server_cap || {
  echo "  ✗ S-416 fetch_panel 必须读过 PostgREST 1000 行上限 — do not push"; exit 1; }
python3 -m tests.test_forward_record_uses_shared_retry || {
  echo "  ✗ forward_record shared Supabase retry — do not push"; exit 1; }
python3 -m tests.test_hyperliquid_venue_marks_handle_field_drift || {
  echo "  ✗ hyperliquid funding field-drift — do not push"; exit 1; }
python3 -m tests.test_hyperliquid_open_interest_persistence || {
  echo "  ✗ T-012 HL OI persistence — do not push"; exit 1; }
python3 -m tests.test_rate_limit_page_html_429 || {
  echo "  ✗ T-013 rate-limit page 429 → HTML 200 — do not push"; exit 1; }
python3 -m tests.test_mobileapp_pct24h || {
  echo "  ✗ T-022 MobileApp pct24h (24h) 后缀 + RECENT SIGNALS 文案守卫 — do not push"; exit 1; }
python3 -m tests.test_cis_narrative_phrasing || {
  echo "  ✗ T-033 后端 CIS narrative 短语措辞修订 — do not push"; exit 1; }
# T-021 (2026-09-26 audit): 6 个死链 .html 301 → /app.html,4 个 dead API
# 在 main.py 留 doc 注释(catch-all _api_prefixes → 404)。S-244 family:
# "test 存在 ≠ test 跑" —— 必须在 preflight 阶段 3 实际执行,否则回归悄无声息。
python3 -m pytest -q tests/test_snapshot_never_writes_t1.py tests/test_backfill_deep_panel_route.py || {
  echo "  ✗ T-024 快照不写 T1 / T-030 补洞端点 — do not push"; exit 1; }
python3 -m pytest tests/test_pages_redirects.py -q || {
  echo "  ✗ T-021 Pages _redirects 与 FastAPI 死链表不一致 — do not push"; exit 1; }
python3 -m tests.test_t021_dead_routes || {
  echo "  ✗ T-021 死链 301 + dead API doc 注释守卫 — do not push"; exit 1; }
python3 -m tests.test_watch_census_dark_lists_visible || {
  echo "  ✗ watch_census dark_tables 暴露 — do not push"; exit 1; }
# S-390 / `/internal/loops` 后端守卫(build_report + to_dict 纯函数部分)。
# 之前存在但未注册 — preflight 报"1 处未运行"(S-244 同款漏洞)。
python3 -m tests.test_loops_envelopes || {
  echo "  ✗ loops envelopes 守卫 — do not push"; exit 1; }
# S-389 FIX-A: fusion_paper_nav mark_date upsert — same-day retry 409 不再发生。
# URL `?on_conflict=mark_date` + Prefer `resolution=merge-duplicates` 由
# insert_with_detail 在 on_conflict kwarg 存在时设置,9 本其它书不动。
python3 -m tests.test_fusion_paper_mark_date_upsert || {
  echo "  ✗ S-389 FIX-A mark_date upsert — do not push"; exit 1; }
# C-13 P4(nav_panel_* 的 manifest 声明)10-30 撤销:Mac 侧 nav_writer 从未 ship,① 的 cap 加权在 Railway 的
# core_cap_daily 上(S-472 / S-473)。声明先于写入端 24 天(OPEN RISK #0c 的到期日 10-06),按它自己写的兜底撤掉。

# ── S-245: 几何基底的写者 —— 单源 · 定盘 · 写前地板 ──────────────────────────
# 实测 2026-08-27:`market_state_vectors` 的 582 行里 **568 行(97.6%)混了价源**
# (229 行含 yfinance,568 行含 coingecko,两者都被 S-195/S-230 禁用于收益序列),
# 而 2025-01 之后 ohlcv_daily 有 17,876 个 symbol-day 存在 ≥2 个源,平均差 190.6bps。
# 入口是 build_l1_observations.fetch_panel() 里一句没有 source 过滤的查询 ——
# 同一天同一标的,后到的源静默覆盖先到的。
# 五个变异全部被打回,其中"地板"那条第一版是 AST 版,被 `if False:` 打穿(第九次
# 「匹配构造存在,而非可达」),改成行为验 + upsert 探针。
python3 -m tests.test_market_state_writer || {
  echo "  ✗ 几何基底写者守卫 — do not push"; exit 1; }

# ── S-247: 异常原文不得进入 HTTP 响应 ────────────────────────────────────────
# 仓库里已有 tests/test_no_stack_leakage_on_user_surfaces.py,名字写着"不泄漏栈信息",
# preflight 每次都跑、每次都绿 —— 实测它的 5 条断言【全部】在扫 dashboard/src 里的
# 厂商名,Python API 不在扫描范围内。于是 src/api/ 里 21 处把异常原文塞进
# HTTPException(detail=...) 从来没被任何东西看过(auth.py 钱包路由是无截断 str(e))。
# 名字宣称了一个属性,而没有任何东西检查它 —— S-244 的形状,落在安全面上。
# 键用"路径::表达式"而非行号:变异 A 证明行号键会因无关插行而误报,
# 而误报会训练人盲刷基线,连真新增一起吞掉。
python3 -m tests.test_exception_text_never_reaches_the_client || {
  echo "  ✗ 异常原文进入了 HTTP 响应 — do not push"; exit 1; }

# ── S-248: 战绩面板 —— 一次只用一种度量,拒绝比数字更有信息 ──────────────────
# Jazz 2026-08-27:「我们不是有几个赚钱的吗?」有,而且指对了地方。实测四条叠加:
#   ① 面板标题写「CUMULATIVE ALPHA VS BTC/SPY」,而 _compute_metrics 复利的是
#      return_pct(绝对收益,不含基准)—— 标签与数据不是一回事
#   ② 曲线用 8 天退出价,胜率用固定 30 天窗口;23 个 WIN 行里 12 个两者符号相反
#   ③ 出口价源 83/95 被禁(coingecko market_chart S-195 / yfinance 已死 S-230),
#      可信子集只有 12 行,而它的 ret30 是 +1.64% vs coingecko 的 −13.38%(差 15pp)
#   ④ regime 分组不规范化,EASING/Easing 与 RISK_ON/Risk-On 各拆成两行(差 12pp,
#      符号相反),而拼写切换发生在 2025-06-17 —— 那是时代边界,不是 regime 边界
# 变异⑤曾存活:改 payload 抑制逻辑而测试不红,因为该分支里那个值本来就是 None。
# 已补"即使算出了数也不得放出"的直接断言。
python3 -m tests.test_track_record_measures || {
  echo "  ✗ 战绩度量守卫 — do not push"; exit 1; }

# ── S-284 O fix: display_score 默认 dp 常量守住 (2026-09-04) ────────────────
# 把 dp=1 从签名默认值提到模块级 DISPLAY_SCORE_DP 常量;契约 = 默认值与常量
# 必须一致,且显示值不跨 grade band (S-252 74.97 → 74.9 不跨 75)。
python3 -m tests.test_display_score_dp || {
  echo "  ✗ display_score dp 常量守卫 — do not push"; exit 1; }

# ── S-251: 价源判活按【覆盖标的数】,不按 max(trade_date) ─────────────────────
# supabase_ohlcv_daily_freshness() 的全部查询是 `order=trade_date.desc limit 1`
# —— 全表一行,不分源不分标的。实测 2026-08-27:binance_hist 自 08-09 起每天
# 只写 BCH 一个标的,连写 19 天,于是全表 max 天天前进,而 260 个标的已经死了;
# /internal/data-freshness 照报 verdict="fresh", age_days=0.5。
# 那个探针的 docstring 写着自己是为 silent pipeline death 建的,并列了三次前科。
# 加密侧当前三个源:binance_hist DEAD · hyperliquid DEAD · coingecko 在写但被
# S-195 禁用于收益 ⇒ **没有可用价源**,而任何全局判决都会说 ok(eodhd 活着)。
# 窗口按域给:加密 3 天,TradFi 6 天 —— main.py 那段"周末会狼来了"的警告
# 正对着这个模块,我第一版全局 3 天就会在周二早上把 eodhd 报成 DEAD。
python3 -m tests.test_source_freshness || {
  echo "  ✗ 价源判活守卫 — do not push"; exit 1; }

# ── S-283: NAV 估值政策即 CI(docs/NAV_POLICY.md)─────────────────────────────
# 三个 P0 同时存在于 ① 这本"产品账本"上,而它是所有其他账本的 benchmark:
#   ① _STATE_KEY 未按 _INCEPTION_ID 分版本。Postgres 侧的 inception 过滤是对的,
#     漏的是它前面那层缓存 —— v3→v4 切换时 Redis 里旧 state 还在,
#     `state.get("weights")` 为真,受保护的 recovery 分支根本没跑。v4 第一行因此
#     从 v3 的 NAV 1.047005 起算,并对着 v3 停在 08-20 的 mark_prices 求收益,
#     把 3 天压成一个 +20.187% 的"日"收益。**守住了持久层、漏掉了先应答的那层。**
#   ② get_curve 用 last/first 而非从单位 NAV 起算。仓库里其余每一本账都写
#     `(navs[-1] - 1)`,只有 ① 用浮动基数 —— 于是发布的 −0.177% 是 12 天窗口
#     收益冒充账本收益,并且正好把被污染的第一行排除在标题之外。两个缺陷互相
#     抵消比任何一个单独存在更糟:读者看到一个像样的小数字,没有理由去看。
#   ③ 没有 elected valuation point。`sleep(24*3600)` 锚在进程启动上,Railway
#     每次 push 都重锚一次,实测 12 个 mark 间隔 10.6h–35.9h(3.38 倍)。这些行
#     标着 daily,喂给 realized_vol_30d → vol_target_scalar → gross。
#     **未选定的估值时点不是报表瑕疵,它一路走到了仓位大小。**
# 加密没有收盘,所以估值时点必须"选",不选不等于没有 —— 等于让调度器替你选。
python3 -m pytest tests/test_nav_policy.py -q || {
  echo "  ✗ NAV 估值政策守卫 — do not push"; exit 1; }

# ── S-289: 摄入只有一条 lane —— 规则 3b 不能只活在散文里 ─────────────────────
# M-118 是在规则写下之后、完全待在 minimax 自己的路径里、又建了第三个 fetcher,
# 去抓我们已经有的数据(S-276:PENDLE 820 天被重抓)。判据是**写**不是**抓**:
# 抓价格的地方很多而且大多对的(研究面板、请求路径取行情),真正的危险是持久化 ——
# **两个摄入器 = 两条看起来是同一个量、实际不是的序列**,S-273/274/275 同日三发。
# 本守卫看不见 Mac 侧,已在文件里写明作用域边界(第七次「作用域差一格」的预防)。
python3 -m tests.test_cg_universe || {
  echo "🔴 coin_id 解析守卫 — do not push"
  exit 1
}

python3 -m tests.test_sense_entrypoints || {
  echo "🔴 Sense 入口预算越界 — do not push"
  exit 1
}

python3 -m tests.test_one_ingestion_lane || {
  echo "  ✗ 摄入 lane 守卫 — do not push"; exit 1; }

# ── S-289: 交接块必须能直接粘贴 ────────────────────────────────────────────
# Jazz 说过几次:git add/commit/push 行后面不能跟注释,终端认不到。反复发生的原因
# 不是没人记住,是 **CLAUDE.md 的模板自己带着注释** —— 规则在模板下面,而被复制的
# 是模板。守卫的对象因此是 CLAUDE.md 自己:散文管不住散文,测试可以。
python3 -m tests.test_handoff_commands_are_runnable || {
  echo "  ✗ 交接命令守卫 — do not push"; exit 1; }

# ── S-263: regime 标签要看【几票通过】,不只看它多新 ──────────────────────────
# S-251 上面那段修的是价源:标的数从 261 掉到 1 而探针报 fresh。同一个形状在
# regime 上又来一次,而这次连修法都是现成的却没人用:`daily_macro_regime` 这个
# VIEW 每天算出 n_obs 与 n_sources,**两个消费者都只 select d,regime**
# (beta_core_paper._regime_history / market_state_writer),把票数直接扔了。
# 实测 2026-09-01 的 Supabase:08-17/08-21/08-22 的 n_sources=1,标签自 07-27
# 起 36 天没翻过,而 _regime_history 的新鲜度检查全绿 —— 新鲜度证明的是
# "这行是今天写的",不是"这行今天被想过"。一致性由减员产生,不是由共识产生。
#
# 这条守卫里最容易写错的两处,都不是阈值:
#   · 当天那行还在填(09-01 上午 n_obs=86 vs 基线 1450 = 6%),按它判会每天
#     早上误报一次 COLLAPSED。区分"写完了"和"塌了"的不是行数,是日期。
#   · 基线必须排除近端,否则慢速塌陷把自己的基线一起拖下去,判据永不触发。
#     实测:近端 20 天中位信源数 = 1,排除近端 = 3。差别来自窗口,不来自数值。
python3 -m tests.test_regime_quorum || {
  echo "  ✗ regime 配额守卫 — do not push"; exit 1; }

# ── S-264: 我们买了什么、用了多少、哪些买了没用 ──────────────────────────────
# 2026-09-01 我告诉 Jazz「我们测不了流,没有任何持久化的流量序列」。他的回答是
# 「coingecko pro 应该是有的 …… 这点已经说过好多次了,我买了 139 刀每月的 pro api」。
# 他是对的,而且**这件事本来就写在 src/data/market/source_policy.py 里** ——
# S-205 的正文明写着 CG Pro 给 "market caps, dominance, categories, trending,
# breadth across ~17,000 assets. We pay monthly for exactly this and were using
# the free-shaped endpoints"。我没读自己 lane 的模块就断言了缺失,与 2026-08-19
# 那次(CLAUDE.md 为它加了「说不存在之前先 grep」一整段)是同一个动作。
# 实测:Analyst 档 500,000 次/月,已用 2,074 = **0.4%**。整个 session 我在为
# Supabase 免费版的 500MB 做取舍,而旁边这个付费额度几乎全新。
# 守卫测两件可机械化的事:① 付费源必须登记 entitlement + VERIFY;
# ② **摄取状态三值** —— unwired / ephemeral(调了就扔)/ persisted。
# 第三个值是实测逼出来的:/coins/categories 有调用点,但只取 16 家 VC 组合、
# 10 分钟 TTL、从不落库。「有调用点」和「有历史」是两回事,而二值把它们合并了。
python3 -m tests.test_paid_capability_is_known || {
  echo "  ✗ 付费能力登记守卫 — do not push"; exit 1; }

# ── S-265: 兜底不得抹掉自己的报警;服务层级必须可见 ──────────────────────────
# 2026-09-01 部署后 health 报 `macro_brief: missing`,而 /api/v1/macro/brief 正常
# 返回内容。两件事同时为真,因为服务的是【兜底】:Mac 生成器暗着,Railway 用
# macro-pulse 现算一份模板顶上 —— 而它生成后 `redis_set_key(_REDIS_KEY, ...)`
# **写回了 health 判活读的那把钥匙**。
#     Mac 死 → health 报 missing → 兜底跑一次 → 把自己写进 macro:brief
#            → health 变绿,而 Mac 仍然是死的
# 那次之所以看得见 missing,只是因为兜底那份 15 分钟 TTL 刚好过期。
# **一个会把自己的报警清掉的兜底,比没有兜底更危险** —— 没有它时故障是可见的,
# 有它时故障是可见的一小会儿。
# 另两处同源:四条返回路径用四种 `source` 写法(mac_mini/auto/回落/none)外加一条
# `model:"template"`,下游没有任何字段可以问「这是第几层」;而 "mac_mini" 直接出现在
# 面向用户的 /api/v1/ 响应里(规则 #8 的守卫只扫 dashboard/*.jsx —— S-262 在
# /internal/ 上发现过同一个盲区,这是它在公开 API 上的第二例)。
python3 -m tests.test_serving_tier || {
  echo "  ✗ 服务层级守卫 — do not push"; exit 1; }

# ── S-266: 代币化 RWA 面板 —— 高维对象在前,标量在后 ─────────────────────────
# Jazz 2026-09-01:「多重判断来决定股票和 etf 全市场持仓量」→「**往高维度走**」。
# HIGH_DIM_ONTOLOGY §5 的空间表里 Entity/Decision 一行写着「待定义 · frontier ·
# **内核的缺失层;从 holder/flow/治理事件起步**」——  发行方 = Entity,
# 把一只传统资产搬上链 = 它的 Decision,那只代币的链上市值 = 这个决策吸到的 flow。
# CG Pro 的 /rwas/* 正好按这个形状给数据(且明说 tokenized_market_data 反映的是
# 链上代币化市场,**不是标的的现货市场** —— 那正是「相对不影响那边」的可观测形式)。
#
# 守卫盯两件事,都不是聚合算得对不对:
#   ① **market_cap: null 不得塌成 0。** 市场数据嵌在 tokenized_market_data 里,
#      顶层没有 market_cap;取错层会拿到 250 个 null,而 sum(null→0) 会给出一个
#      「$0 全市场持仓量」并且不报错 —— 一个静默的 0 会一路流进图表。(I1)
#   ② **标量必须带着裁决一起走。** 公开来源几周内给过 $2.3B/$2.4B/$2.6B/「破 $3B」
#      四个说法,成因是口径边界、重复计暴露、背书模型、时点。一个不带成色的
#      「持仓量」是在假装这个分歧不存在。裁决 agree/dispersed/single_source/no_data。
# 五条变异全部杀死(含「未测当已测」「离散超限仍判 AGREE」「外部锚掺进计算」)。
python3 -m tests.test_rwa_panel || {
  echo "  ✗ RWA 面板守卫 — do not push"; exit 1; }

# ── S-267: 渗透率 —— 唯一跨越两个世界的比值 ──────────────────────────────────
# Jazz 2026-09-01 更正:「**链上的换手只是映射**,多少比例和资产的发行占总流通盘
# 才更重要。现在链上资产发行方其实只是相当于一个中小型券商和做市商。」
# S-266 我把 turnover 写成「流的强度」—— 错的:代币化 NVDA 换手一百次,
# NVDA 那边一股没动。换手度量的是映射层内部的活跃度,对标的完全沉默。
#
# 渗透率 = 代币化发行量 / 标的总流通盘,分子在链上、分母在传统世界。
# 实测量级 1.5–4.6 bp ⇒ 「中小型券商」的定量形式;它的**变化率**比水平有信息量。
#
# 守卫盯的是分母:data_layer.py:2951 在取不到真实市值时用 price×volume×30 兜底
# (对 F 支柱合理 —— 宁可粗糙也别把 mcap 饿成 0)。**但拿它做渗透率的分母,
# 分子精确到美元、分母是 30 倍 ADV 的猜测,得到的比例看起来完全正常而毫无意义。**
# 所以分母来源走【白名单】:新增来源必须显式获批,不是「不在黑名单就放行」。
# 判别性断言:两次调用输入数值完全相同,只有来源标签不同 → 裁决必须不同。
python3 -m tests.test_rwa_penetration || {
  echo "  ✗ 渗透率守卫 — do not push"; exit 1; }

# ── S-268: 主导率的【轨迹】,以及两条序列对齐 ────────────────────────────────
# HIGH_DIM_ONTOLOGY §5b-bis 把 ⓪ 层(流动性周期判断)称作「我们最该建的能力」,
# 判据是「在崩塌里是否把回撤削掉」。一个只知道此刻主导率 59% 的系统,
# 回答不了它任何问题 —— **拐点是轨迹的性质,不是水平的性质。**
# 而 /global 在 data_layer 里是 ephemeral:读了给页面从不落库,所以主导率
# 一天历史都没有,不是拿不到(/global/market_cap_chart 是 Analyst 档独有,
# 我们付着钱一次没调过)。
#
# 守卫盯的是【对齐】:分子(BTC 市值)与分母(全局市值)来自两个端点,
# 采样时刻不保证一致。**静默的外连接会产生一条形状对、数值错的曲线** ——
# 每隔几天用错一次分母,而主导率仍落在 50–60% 这个看起来正常的区间。肉眼查不出来。
# 这是「两个东西一个表示」的时间维版本:两条不同节奏的序列被当成一条。
python3 -m tests.test_global_history || {
  echo "  ✗ 主导率轨迹守卫 — do not push"; exit 1; }

# ── S-269: 往回走到每个标的自己的起点,不是走到一个全局的 2013 ────────────────
# Analyst 档给日线 from 2013(Basic 只给 2 年),这是深盘面板的解药 ——
# binance_hist 死了、market_state_writer 只拿到 343 天,而这里有 4,700 天。
# 但从 2013 对每个标的全量走是错的:一个 2024 上线的代币前 11 年全是空块。
#
# 守卫盯的是**何时停**,而那是这层唯一真正的判断:
#   一个空块可能是「这个标的还没上线」(该停),也可能是「数据源有洞」(不该停)。
#   **两者在一个空块上完全同形。** 以第一个空块为终止条件,遇到缺口就会把它
#   之前的全部历史静默丢掉 —— 结果是一个天数更少、但看起来完全正常的面板。
#   所以判据是【连续】MAX_EMPTY_CHUNKS 个空块;孤立的洞跨不过这个门槛。
#   变异验证:门槛改成 1 → 2 条断言立刻变红。
#
# 另一条:**要求多深与实际多深是两个字段**(S-260 同一课 —— 那次要 2022-01-01、
# 实际只拿到 343 天,而差额在任何日志里都看不见,直到有人去数行数)。
# 面板层报 p10 与最短,不只报中位数:**横截面窗口由最短的那批决定。**
python3 -m tests.test_deep_walk || {
  echo "  ✗ 深度回溯守卫 — do not push"; exit 1; }

# ── S-270: regime 的日内颗粒度 —— 标签之外还有它有多确定 ─────────────────────
# 实测 2026-09-02:cis_scores 每天写约 22.6 个小时槽,而 daily_macro_regime
# 把它压成每天一个众数。压掉的是:13/59 天(22%)日内出现 >1 种 regime,
# 其中 4 天(7%)众数占比 < 80%,最低的一天只有 62.5%。
# cis_scores 有 pillar_f/m/o/s/a、confidence、score_zscore —— **没有任何一列
# 是 regime 的置信度或边界距离**。一个 51/49 的判断和一个 95/5 的判断,
# 在下游是同一个字符串,而 ⓪ 层的拐点恰恰发生在一致度塌下去的时候。
#
# 守卫盯两条:
#   ① **一致度必须与观测数一起给。** 2/2 的「100% 一致」不是共识,是只有一个
#      投票人 —— S-263 的 n_sources 塌陷同一个陷阱:分母消失时比例假装健康。
#   ② **缺测不是一个标签。** 把 None 计进类别数会把停机说成分歧,
#      而且是往「看起来更有信息」的方向虚增。
python3 -m tests.test_regime_granularity || {
  echo "  ✗ regime 颗粒度守卫 — do not push"; exit 1; }

# ── S-271: 加密圈自己的宏观 —— 与美元宏观分层,不合并 ─────────────────────────
# Jazz 2026-09-02:「现在的 macro regime 主要判断全球、以美元资金主导的宏观,
# 需要分层细化出加密圈的宏观,这是新的边际增长。crypto 是 ai native 的 money。」
# 这解释了今天那次 GOLDILOCKS/TIGHTENING 混乱:data_layer:2410 的分类器吃的是
# CPI/GDP/利率 —— 纯美元宏观,而同期 BTC +24.6%。**两件事从来不矛盾,
# 它们是两个货币体系上的两个 regime,而我们只有一个标签描述它们两个。**
#
# 守卫盯的第一条是**这一层不发标签**,而且「不发标签」被做成可测的性质:
# 断言 label is None + 模块里不得出现加密 regime 枚举常量。发一个枚举需要
# 因 + 基础率 + OOS 存活,三样都没有 —— R76–R94 那 15 次连败正是
# 「先发明分类器、后找证据」。从五个连续量塌成六值枚举,是这条链上最贵的降维。
#
# 第二条:**「没读数」不等于「平静」。** 五维里今天只有 funding_rate 与
# btc_dominance 落了库(完备度 0.4 < 门槛 0.6),而缺的 stablecoin_supply
# 是这套框架的货币基数 —— 没有它,「加密宏观」这个词不成立。
python3 -m tests.test_crypto_macro || {
  echo "  ✗ 加密宏观守卫 — do not push"; exit 1; }

# ── S-274: 一个分位数不带窗口就不许发出去 ──────────────────────────────────
# Jazz 2026-09-02:「可以寻找各种大类资产和相对估值和相关性,还有相应历史估值分位。」
#
# 实测当天:GLD/UUP 在 1 年窗口是 **43 分位**、在 11 年窗口是 **95 分位** ——
# 同一个价格,**52 个百分点的差纯粹来自窗口选择**。一个不带窗口的「历史分位」
# 因此不是一个市场读数,是一个我们自己选出来的数。
#
# 第二条,也是更重要的一条:**spread 大不一定是数据脏,也可能是切点没找对。**
# Jazz 指出 2019 是新周期起点后,同一批数据 spread 从 0.52 掉到 0.033(robust)。
# 三个黄金比价对 2019 **之前**的分位是 100.0% —— 高于那段的每一个交易日,
# 所以那 875 天对「今天在哪」零信息量。**把它平均进来只会稀释结论**,
# 所以 `percentile_since` 把它单列而不是并入。
python3 -m tests.test_cross_asset || {
  echo "  ✗ 跨资产分位守卫 — do not push"; exit 1; }

# ── S-275: ETF 是产品,不是资产 ────────────────────────────────────────────
# Jazz 2026-09-02:「要找对资产的指数先,etf 是产品,所以你现在的逻辑不对的,
# 价格也不会对。」
#
# 实测:TradFi 面板 14 个 symbol 全部是 ETF,规范对象 0 个。TLT 按月付息 ——
# 票息是债券回报的主体,而它不在价格里;USO 是期货 ETF,展期拖累可达 −30%/年。
#
# 但「ETF 不能用」太粗:泄漏可量化,所以约束是**这个代理最多撑多长的窗口**
# (容差 2%)。GLD 撑 1260 天、TLT 126 天、USO 16 天。S-274 用了 1926/2801 天,
# 差一个数量级 —— 该条已挂 ERRATUM。
#
# 守卫里最重要的一条是我自己犯的:第一版只比 convention,GLD/TLT 判 True,
# 因为两者都是 price_return —— **而泄漏 40 vs 400,差十倍**。
# 一个标签装着两个差异巨大的状态,正是这个模块要修的形状。
python3 -m tests.test_asset_index || {
  echo "  ✗ 资产/产品守卫 — do not push"; exit 1; }

# ── S-276: 回填的基线是跨源并集,不是任一个源 ──────────────────────────────
# M-118(minimax-c)拿 binance_hist(PENDLE 2023-07-03)当基线,把 Supabase
# 已有的 coingecko(PENDLE **2021-04-28**,起始日一模一样)报成「+820 天大赢家」。
# 判别性测试证明陷阱可复现:只看 binance 会算出 +796 天。
#
# 根因不是粗心,是他读不到 Supabase。修法是给基线,不是要求更小心 ——
# /internal/data-coverage + ohlcv_symbol_coverage RPC。
python3 -m tests.test_coverage || {
  echo "  ✗ 跨 lane 覆盖基线守卫 — do not push"; exit 1; }

# ── S-283: 未知列必须拒绝,不能静默丢弃 ────────────────────────────────────
# Mac 侧 4 个 daily writer 等我开代理端点等了 18 天(risk_meter_history 自 08-15)。
# 「不许直写 Supabase」的原则是对的,但只立原则不开口子等于把对方逼回直写。
#
# 守卫的那一条:先做「挑出已知列」的过滤,一个拼错的字段(regime vs macro_regime)
# 会被悄悄丢掉 → 写进一行看起来正常、实际缺列的数据,两边都以为成功了。
# 而 risk_meter_history 用 `regime`、asset_embeddings_history 用 `macro_regime` ——
# **这正是会写错的地方**。列名取自 information_schema 实查,不抄 Mac 侧代码。
python3 -m tests.test_mac_writes || {
  echo "  ✗ Mac 代理写入守卫 — do not push"; exit 1; }

# ── S-278: 未来日期不是新鲜,是污染 ────────────────────────────────────────
# data-freshness 原本只看 ohlcv_daily 的【数据源】,而静默死亡这个失败类
# (它自己的 docstring:「已经代价三次」)大多发生在【生产者表】上。
#
# 实测 2026-09-02 三个活的故障:signal_outcomes 停 122 天(docstring 里记着
# 它曾死 80 天)· market_state_vectors 停 27 天 · risk_meter_history 有一行
# d=2099-12-31 —— **一个未来日期让 max() 判活永远报新鲜,表死了也没人知道**。
# 判活器最坏的失败不是漏报,是被它监视的数据本身关掉。
#
# 第二条:写时钟(写入者活着吗)与事件时钟(内容当期吗)必须分开 ——
# 「写入者活着但在写陈旧内容」是最阴的一种,单一个数字会把它报成健康。
python3 -m tests.test_producer_freshness || {
  echo "  ✗ 生产者判活守卫 — do not push"; exit 1; }

# ── S-279: 「没有颜色」比「是红色」更危险 ──────────────────────────────────
# Jazz 2026-09-02:「怎么都说健康,都说没问题,但就是没有做完?总发现有东西停了?」
#
# 查下来端点没撒谎 —— 它们此刻正在报 degraded/stale。真正的机制是**覆盖缺口**:
# 它们回答的是一个比「系统健康吗」小得多的问题,而名字承诺了全景。
# 实测:库里 67 张表,S-278 只看 10 张;**9 张 NAV 表只有 1 张在被判活** ——
# 而产品就是可验证的前向记录,NAV 表就是那个记录本身。
#
# 本层产出 `n_not_covered`:一个**能收敛到零的整数**(守卫数量不会收敛)。
# 清册现查 information_schema,所以明天新建的表明天就在缺口里,不靠人记得。
#
# 而覆盖不全**不把裁决压红** —— 覆盖不全会持续数周,一盏常亮的红灯和一盏
# 坏掉的灯在行为上是同一个东西,那正是这个模块要修的病。改为给裁决加范围声明。
python3 -m tests.test_watch_census || {
  echo "  ✗ 覆盖清册守卫 — do not push"; exit 1; }

# ── S-280: 跨 Python 版本的地雷 ────────────────────────────────────────────
# 沙箱 3.10.12 / Mac 3.14.3,差四个小版本,而 **preflight 是在 Mac 把门的**。
# asyncio.get_event_loop() 在 3.12 是 DeprecationWarning、3.14 是硬错 ——
# 于是一个测试在我这里绿、在把门的地方红。
#
# 硬错零容忍;datetime.utcnow()(3.12 弃用,3.14 仍可跑)走**只减不增预算**,
# 不逼一次大改,但不许新增 —— 一个不能变大的数比一句「以后要改」有用。
python3 -m tests.test_python_version_landmines || {
  echo "  ✗ Python 版本地雷守卫 — do not push"; exit 1; }

# ── S-282: 一个只进 stdout 的失败等于没有发生 ──────────────────────────────
# 查 signal_outcomes 为什么死 123 天,答案是四行代码:
#     except Exception as _e:
#         print(f"[OUTCOME] ⚠️  daily run failed: {_e}")   ← 只进 stdout
#     await _asyncio.sleep(_OUTCOME_INTERVAL_S)             ← 然后继续睡
# 循环活着、每天准时跑、每天失败,而没有任何监控知道。
#
# 实测 39 个真实循环、28 个是这个形状(第一次报 67/64 是把 _start_* 包装
# 函数也数进去了 —— 夸大动机数字,当天第二次)。已接 11 个,覆盖全部 9 张
# NAV 表的写入者;其余走**只减不增预算**。
#
# 三个状态不是一个 bool:never_ran(可能根本没被调度,market_state_vectors
# 就是)/ ok / failing(带连续次数)。**两者在 max() 上同形而修法完全不同。**
python3 -m tests.test_loop_beat || {
  echo "  ✗ 循环心跳守卫 — do not push"; exit 1; }

# ── S-323: 「拿到了一页」和「拿到了全部」是两个状态,200 对两者的回答一样 ──
# PostgREST 服务端 db-max-rows(默认 1000)会把 limit=100000 静默截到 1000,
# 不报错不加警告。实测:深盘 universe 262 → 读出 2,而下游拿着 2 个报 ok;
# forward coverage 的分子分母被同一次截断同时改写,比值永远看着合理。
# 这条教训 S-130 就写在 beta_core_paper 的 docstring 里,两个新站点照犯 ——
# **知道一件事和把它编码进去是两个动作,只有第二个能活下来。**
python3 -m tests.test_a_truncated_page_is_not_the_whole_set || {
  echo "  ✗ 截断守卫 — do not push"; exit 1; }

# ── S-288: 宁可空且标记,不可编造(规则 #9 那条 audit standing 终于清了) ────
# src/data/vc/deal_flow.py 有三个 _get_mock_*(),在 10 个返回点上把失败替换成
# 假数据。最坏的不是 402 那条,是:
#     return rounds if rounds else self._get_mock_funding_rounds()
# **一个成功但为空的响应会被替换成虚构的融资** —— 真实的「没有」变成虚构的
# 「有」。而那些假数据署了真实机构的名(Paradigm/a16z/Sony):
# 一般的假数据是噪声,**署名的假数据是关于真实公司的虚构事实**。
#
# 守卫用 tests/_source.py:code_only 剥注释与 docstring —— 说明文字里就写着
# 那些模式名,不剥会被自己的解释绊倒(当天第五次)。
python3 -m tests.test_no_fabricated_data || {
  echo "  ✗ 编造数据守卫 — do not push"; exit 1; }

# ── S-290: 未披露的成本不是零成本 ──────────────────────────────────────────
# Jazz 问「CG Analyst 有没有 VC 融资」。答:**任何档都没有**;DeFiLlama 的
# /raises 与 /emissions 实测 HTTP 402(对照组 /protocols 200/8179 证明不是网络)。
# 但 /companies/public_treasury 免费可用,而且它比 VC 轮次更适合 Entity/Decision:
# **有披露义务背书**,不是自我披露的新闻稿。
#
# 实测 BTC 180 家持 6.15% 供应,**88 家没披露成本**。把 entry_value=0 当成
# 零成本,current/entry 会变成 +∞,而那个数会一路走进「抛压强度」的排序。
# I1:未测 ≠ 0 —— 所以浮盈是 Optional,且披露率与它永远一起给
# (ETH 侧 47% 披露 ⇒ 判 thin,守卫在活数据上验证过)。
python3 -m tests.test_treasury || {
  echo "  ✗ 企业持币守卫 — do not push"; exit 1; }

# ── S-291: 付费能力必须真的被调用,否则那是白付的钱 ────────────────────────
# Jazz 2026-09-04:「我们有 coingecko analyst 是 139 刀一个月的。。。你又把他
# 忽略了?**这件事已经被失忆了很多次**,你害我浪费多少钱了!」他是对的:
# S-264 我自己写下那 14 项能力清单,此后 Entity 那批**零调用**;S-290 我还用
# 免费端点建了快照层并写下「历史买不来,今天开始攒」—— 而付费档直接给到
# 2020-08-11。我判「不可用」的依据是一次 HTTP 403,那是 **Cloudflare 1010
# 客户端指纹拦截**(裸 urllib),不是权限。换 httpx 立刻 200。
# **「我探测失败」和「我们没有这个能力」是两个状态。**
#
# 台账、注释、CLAUDE.md 都已经存在过而失忆照样发生 —— 因为那些要人主动去读。
# 这个守卫不需要谁记得它:每项付费能力要么有真实调用点,要么显式登记未接并
# 带理由,未接数只减不增。
python3 -m tests.test_paid_capability_is_used || {
  echo "  ✗ 付费能力使用守卫 — do not push"; exit 1; }

# ── S-291: 覆盖率两个口径 + 未解析不静默丢 ─────────────────────────────────
# entity_id 推导不出来(microstrategy 404 / strategy 200 —— 改名了)。
# 按家数 57%、**按持仓 88.9%** —— 差 32 个百分点,回答的是不同的问题。
# 未解析的 13 家显式列出(MARA 35,303 枚…)—— **未解析 ≠ 没有数据**。
python3 -m tests.test_treasury_decisions || {
  echo "  ✗ 决策流守卫 — do not push"; exit 1; }

# ── S-292: 一块没连线的卡,和没买这块卡是一样的 ────────────────────────────
# Jazz:「我们建了那么多东西,必须要连通呀,现在就像买了显卡、存储、网卡,
# 但是服务器不是连通的。」所以这个循环必须同时插进四个面:
#   心跳 (S-282) · 判活 (S-278) · 覆盖清册 (S-279) · Supabase 落库
# signal_outcomes 死 123 天 = 循环有了但心跳没接;market_state_vectors 停 27 天
# = 写了一次但从没上日程。**两个前车都在这张表的隔壁。**
#
# 实跑发现:BTC 按家数 19.4% / 按持仓 87.0%;ETH 按家数 61.8% / **按持仓 22.9%**
# —— 最大的 BitMine 解析不出 id。只报一个口径,这个洞看不见。
python3 -m tests.test_treasury_writer || {
  echo "  ✗ 决策流落库守卫 — do not push"; exit 1; }

# ── S-272: 判活响应必须在【顶层】给一个裁决 ─────────────────────────────────
# 2026-09-02 Jazz 问「系统检测说 ohlcv 又停了,是否如此」。查下来:
# **没有任何东西是新停的** —— coingecko 完整日连续 12 天 25/25、eodhd 33/33;
# hyperliquid(10d)与 binance_hist(13d)从 08-23/08-20 就停了,当天只是又老一天。
#
# 但 /internal/data-freshness 有**两个嵌套裁决而顶层一个都没有**:
#     by_source.verdict    "domain_without_usable_source"   ← 权威
#     ohlcv_daily.verdict  "fresh"                          ← 更浅、词更眼熟
# **两个裁决都没说错**,错的是没有字段回答「所以我该担心吗」——
# 于是告警只能在两者里挑一个,而 "fresh" 更像整体健康判断。
#
# ⚠️ 我先前把这件事说成「旧那块是 S-251 要替掉却还留着的」。**错的** ——
# 代码注释明写它是有意保留的第二个维度。没读注释就断言动机,今天不是第一次。
# 修法因此比我原说的窄:两块都留,各自声明 answers,顶层补一个权威裁决
# (与 S-265 的 tier 同一个做法:一个字段、封闭取值、放在消费者真正读的层级)。
python3 -m tests.test_freshness_has_one_top_verdict || {
  echo "  ✗ 判活顶层裁决守卫 — do not push"; exit 1; }

# ── S-252: 显示的分数不得落进比它评级更高的带 ────────────────────────────────
# 实测 2026-08-27 排行榜首屏:Aave 75.7 = A,Uniswap 75.0 = B+。
# UNI 的 raw 是 74.97 —— get_grade 给 B+ 是【对的】,而 round(74.97,1)=75.0
# 四舍五入跨过了 grade 自己遵守的那条线。数字在 A 档,徽章在 B+ 档,就在产品首屏。
# 修的方向是把【数字让下去】(74.97→74.9),不是让 grade 按显示值算 ——
# 后者等于让呈现层决定评级,四舍五入变成升级机制。
# 守卫用【穷举】0.00–100.00 每 0.01:我的第一版查错了边界,手挑的例子全过,
# 穷举当场显示 34 处矛盾、一个都没修。边界 bug 只在边界上,抽样碰不到。
python3 -m tests.test_score_never_contradicts_grade || {
  echo "  ✗ 分数与评级矛盾 — do not push"; exit 1; }

# ── S-254: paper-trade 执行器 —— 拒绝比成交更有信息 ──────────────────────────
# M-86-SHIP 的签核栏写着「Seth/Austin (execution): PENDING」,而 paper_trading/
# 目录根本不存在。三个 OOS 验证过的 spec(M-86 ④ / M-87 ② +19.94% SR+2.27 /
# M-88 ③ +29.90% SR+1.91)ship 到 Mac 侧后没有执行路径。
# 关键行为:M-86 的价源是 binance_hist,而它最近 3 天 0/212 标的(S-251)——
# 照 spec 跑会用 7 天前的价开仓,产生一条看起来正常、不可分辨的污染记录。
# 所以 panel 超龄 → BLOCKED。三值:ENTERED / SKIPPED(规则)/ BLOCKED(算不了)。
# 守卫本身是四值:第四态 NOT CHECKED —— Shadow 未挂载时不得静默报绿(S-163)。
python3 -m tests.test_spec_runner || {
  echo "  ✗ paper-trade 执行器守卫 — do not push"; exit 1; }

# ── S-284/S-288 A fix: 多 sleeve book 6-branch 守卫 (M-115 验证缺口, 2026-09-04) ──
# decide_survivors_book 是 M-113 V3 / M-115 Book B 的执行入口 —— ① regime-gated
# BTC long + ④ cross-section L/S 两条 sleeve 合一。覆盖 4 BLOCKED + 5 SKIPPED +
# 3 ENTERED = 12 分支;每条配 mutation 测试(改一个参 → 翻转),避免 vacuous pass。
# 同时确认 verdict_kind 三值不互相污染(J fix):消费者按 kind 分桶不能撞。
python3 -m tests.test_decide_survivors_book || {
  echo "  ✗ 多 sleeve book 守卫 — do not push"; exit 1; }

# ── M-115 Book B paper runner smoke (2026-09-17) ─────────────────────────
# run_paper_m115.py 是 M-115 Book B 的日循环入口。spec 必须用当前 family 名
# (survivors_only_lag1_book),runner 在无 Supabase 数据时必须 fall back to
# synthetic 并显式标记 (S-122:默认值越接近多数类越查不出),--no-fallback-synthetic
# 必须真 BLOCKED + 退出 1。3 条断言对应 3 个真实失败形状。
python3 -m pytest paper_trading/tests/test_run_paper_m115_smoke.py -q || {
  echo "  ✗ M-115 Book B paper runner 守卫 — do not push"; exit 1; }

# ── A-17 panel_long_only (2026-09-17) — §5b ① panel-wide bench ─────────
# A-17 是 ARCHITECTURE §5b ① 的第一份 spec —— panel-wide long-only equal-weight
# hold,是 M-152 BTT-LEX(单 BTC)的 panel-wide 多资产补集。两份合起来才是完整 ①。
# Spec.load 在 v1 ship 拒绝 cis_weight / market_cap_weight (spec_runner.py:375-379);
# regime_gate 必须空(① benchmark 按设计 regime-blind)。
python3 -m src.research.validation.tests.test_a17_panel_long_only_smoke || {
  echo "  ✗ A-17 panel_long_only family 守卫 — do not push"; exit 1; }

python3 -m pytest paper_trading/tests/test_run_paper_a17_smoke.py -q || {
  echo "  ✗ A-17 panel_long_only paper runner 守卫 — do not push"; exit 1; }

# ── S-427 代币化基础设施倾斜(② β+ 前向记录,无状态重算)──────────────
# fusion 22 天 ret ≡ −0.05%(只扣成本不记价格)那一类在这里被钉死:价格必须进 NAV,读不到必须拒绝。
python3 -m pytest tests/test_dossier_context.py tests/test_same_cell.py tests/test_loop_stall.py tests/test_public_text.py tests/test_swr.py tests/test_public_cache.py tests/test_deploy_paths.py tests/test_read_all_paging.py tests/test_tokenization_tilt.py tests/test_beta_plus_momentum.py tests/test_cg_ohlc_candle_close_date.py tests/test_style_header.py tests/test_interpret_layer.py tests/test_nav_kernel.py tests/test_interpret_validate.py tests/test_cg_channels.py tests/test_one_crypto_daily_writer.py tests/test_allocation_l3.py tests/test_cg_coin_map_manual_is_sticky.py tests/test_core_cap.py tests/test_bar_semantics.py tests/test_book_state_recovery.py tests/test_boot_does_not_stampede.py tests/test_price_agreement_guard.py tests/test_book_mark_dates.py tests/test_rpc_paging.py tests/test_track_record_note_is_data_driven.py tests/test_cis_tilt.py tests/test_proof_surface.py tests/test_state_daily_pit.py tests/test_rr_matrix.py tests/test_cis_data_source.py tests/test_holder_cg_source.py tests/test_multiplier.py tests/test_binance_hf_collector.py tests/test_portfolio_layer.py tests/test_style_pit.py tests/test_stable_lending.py tests/test_strategy4_series.py tests/test_core_variants.py tests/test_anchor.py tests/test_meta_allocator.py tests/test_exploration_ideas.py tests/test_chain_activity.py tests/test_feature_arms.py tests/test_signal_attribution.py tests/test_signal_disclosure.py tests/test_cis_inputs.py tests/test_cis_rebuild.py tests/test_cis_official.py tests/test_migrations.py tests/test_standard_outcomes.py tests/test_portfolio_builder.py tests/test_no_unverified_numbers.py tests/test_ui_fallback_keys_exist.py tests/test_signal_perf_no_short_cagr.py tests/test_mcp_inprocess_not_rate_limited.py tests/test_forward_lock.py tests/test_fusion_state_columns.py tests/test_agent_call_log_flushes.py tests/test_track_record_page.py tests/test_loops_record_attempts.py tests/test_paper_state_columns.py tests/test_lmstudio_bridge.py tests/test_eval_apparatus.py tests/test_world50.py tests/test_world50_data.py tests/test_world50_book.py tests/test_forward_books.py tests/test_state_book.py tests/test_flex_alloc.py tests/test_btc_cycle.py tests/test_cycle_space.py tests/test_other_lines.py tests/test_tom.py tests/test_executor.py tests/test_hl_spot.py tests/test_persisted_panel.py tests/test_executor_dry_run.py tests/test_reconcile.py tests/test_inception_ids_are_allowed_by_the_schema.py tests/test_t126_exit_red.py tests/test_exec_host.py tests/test_binance_panel_451.py tests/test_egress_probe.py tests/test_fed_net_liquidity.py tests/test_binance_vision.py tests/test_exec_host_replay.py tests/test_exec_host_recorder.py tests/test_exec_host_whales.py tests/test_no_secrets_in_tree.py tests/test_r_tickets_paper.py tests/test_narrative_sources.py tests/test_social_ingest.py tests/test_deep_panel_holes.py tests/test_s631_freeze_and_q.py tests/test_binance_vision_funding.py tests/test_daily_bar_completeness.py tests/test_exec_host_tickets.py tests/test_mcp_yield_filters.py tests/test_sim_tickets.py tests/test_book_of_truth.py tests/test_regime_call.py tests/test_battlefield_brief.py tests/test_protocol_revenue.py tests/test_ticket_tags.py tests/test_cis_scores_not_anon_readable.py tests/test_exec_host_verify.py tests/test_cis_v2.py tests/test_cis_v2_shadow.py tests/test_cis_v2_state.py tests/test_cis_v2_view.py tests/test_research_paged_reads_have_order.py tests/test_crash_atlas_common.py tests/test_short_lab_common.py tests/test_t159_nav_short_cost.py tests/test_short_paper.py tests/test_ohlcv_freshness_age.py tests/test_track_record_v3.py tests/test_attribution_export.py tests/test_asset_trader_fields.py tests/test_cg_derivatives_parse.py tests/test_deriv_scoring_scope.py tests/test_intraday_funding_source.py tests/test_perp_mcap_backfill.py tests/test_oi_leverage.py tests/test_oi_live_filter.py tests/test_vc_rounds_store.py tests/test_cis_display_fields.py tests/test_ttl_cache.py tests/test_liveness_frozen.py tests/test_nav_last_row_read.py tests/test_loop_record_serialization.py tests/test_fred_macro_values.py tests/test_portfolio_targets.py tests/test_live_account.py tests/test_spec_account.py tests/test_ticket_account.py tests/test_lane_read.py tests/test_binance_hist_repair.py tests/test_msv_pit_v2.py tests/test_exec_host_legs.py tests/test_exec_quality.py tests/test_core_pit.py tests/test_internal_token_contract.py tests/test_daily_digest.py tests/test_dead_host_guard.py tests/test_venue_depth.py tests/test_forward_record_refresh.py tests/test_exec_host_probe.py tests/test_scenario_ledger.py tests/test_setup_watch.py tests/test_overlays.py tests/test_liq_map.py tests/test_news_feed.py tests/test_events.py tests/test_issuer_fundamentals.py tests/test_exposure_decision.py tests/test_weekly_letter.py tests/test_carry_hl.py tests/test_text_vectors.py tests/test_ai_briefing_reasons.py tests/test_delisting_watch.py tests/test_event_watch.py tests/test_korea_retail.py tests/test_degen_activity.py tests/test_asset_flow.py tests/test_attention_watch.py tests/test_crowding_watch.py tests/test_crowd_map.py tests/test_korea_premium_watch.py tests/test_asset_flow_forecast.py tests/test_house_rules.py tests/test_cycle_report.py tests/test_registry_cycle.py tests/test_state_prob.py tests/test_decision_record.py tests/test_pods.py tests/test_system_account.py tests/test_zero_layer.py tests/test_short_channel.py tests/test_narrative_surge.py tests/test_zero_prompt.py tests/test_desk_follow.py tests/test_coin_mcap_deepen.py tests/test_multi_asset_legs.py tests/test_project_x.py tests/test_cis_default.py tests/test_design_kernel.py tests/test_prediction_markets.py tests/test_options_surface.py tests/test_joint_model.py tests/test_stablecoin_issuers.py tests/test_state_map.py tests/test_cex_reserves.py tests/test_political_intensity.py tests/test_derivatives_market.py tests/test_feature_matrix.py tests/test_exchange_volume.py tests/test_token_holders.py tests/test_cg_supply.py tests/test_joint_forecast.py tests/test_stablecoin_chains.py tests/test_fused_knn.py tests/test_deribit_vol.py tests/test_treatment.py tests/test_treatment_tilt.py tests/test_issuers.py tests/test_cycle_vector.py tests/test_decision_outcomes.py tests/test_book_vectors.py tests/test_rv2_perp_source.py tests/test_window_vectors.py tests/test_entity_vectors.py tests/test_agent_judgment.py tests/test_today_view.py tests/test_agent_surfaces.py tests/test_client_portal.py tests/test_state_shift.py tests/test_selection_null.py tests/test_selection_board.py tests/test_properties_records.py tests/test_properties_state.py tests/test_properties_core.py tests/test_chain_check.py tests/test_preflight_profile.py tests/test_loop_timing.py tests/test_read_posture.py tests/test_boot_gate.py tests/test_lane_tokens.py tests/test_deploy_switch.py tests/test_signals_degraded_sources.py tests/test_log_volume_and_vector_cache.py tests/test_docs_gate.py tests/test_deps_lock.py tests/test_narrative_inputs.py tests/test_msv_context_gate.py tests/test_ruler_knn.py tests/test_feed_post_not_silent.py tests/test_acceptance_check.py tests/test_asset_flow_settlement.py tests/test_cause_snapshot_cis.py tests/test_telegram_chat_discovery.py tests/test_weekly_letter_schedule.py tests/test_zero_desk.py tests/test_scenario_close_sources.py tests/test_iteration_result_skipped.py tests/test_market_state_trailing_gaps.py tests/test_anon_read_stays_closed.py tests/test_forward_record_continuity.py tests/test_query_string_timestamps.py tests/test_proof_anchor_canonical.py -q --junitxml=_reports/preflight_big_pytest.xml || {
  echo "  ✗ S-427/S-429 forward books — do not push"; exit 1; }
echo "  ✓ S-427 tokenization tilt · S-429 β+ momentum books"

# ── T-414:T-388 的三条断言(dev 逐位对拍 / tail2 = B 道口径 / 那一行印格子日)─────
# 这个文件原先只留在 lane-a 的工作树里,没随 lane-a/T-388 进仓 ⇒ preflight 从来没跑过它
# (S-244:「测试存在 ≠ 测试被运行」)。注册行与被注册的文件必须**同一个提交**进仓 ——
# 先提注册会让 main 的 preflight 去跑一个还不存在的文件,preflight 直接红。
python3 -m pytest tests/test_t388_device_names.py -q || {
  echo "  ✗ T-414 T-388 断言守卫 — do not push"; exit 1; }
echo "  ✓ T-414 T-388 断言(dev 逐位对拍 / tail2 口径 / 格子日)"

# ── S-412 hl_book(HL 4 币组合决策内核,回放与每日流程共用)──────────────
# 永不给亏损仓位加仓 · 换手不动带 · Jev 臂的匿名/打乱/解析路径喂机械答案必须 ≡ 机械 Tom。
python3 -m paper_trading.tests.test_hl_book_smoke || {
  echo "  ✗ S-412 hl_book 守卫 — do not push"; exit 1; }
# M-190 / T-034: M-189 两臂回放(固定 / 波动率公式)同一 hl_book 内核、lag-1、无前视。
python3 -m pytest paper_trading/tests/test_m189_replay.py -q || {
  echo "  ✗ M-190 m189_replay 守卫 — do not push"; exit 1; }

# ── S-244:paper_trading/tests/ 也是 CI 面,而注册守卫只扫 tests/ ───────────────
# 实测(2026-11-19):这个目录 14 个测试文件里 preflight 只点了 4 个,其中 2 个
# (`test_run_paper_m115_smoke` / `test_run_paper_a17_smoke`)是**以 `-m` 调用一个
# 没有 `__main__` 运行块的文件** ⇒ 导入成功、零断言执行、退出码 0 ⇒ 永远绿
# (守卫自己的注释写着这个失效模式,但它只看 tests/,看不到这个目录)。
# 那两条已改成 pytest 调用;下面这 10 个**从来没被跑过**的文件在这里补齐
# (150 个测试函数,本机实跑 4.08s 全绿)。
python3 -m pytest paper_trading/tests/test_btt_lex_smoke.py paper_trading/tests/test_compare_three_arms_smoke.py paper_trading/tests/test_factors_smoke.py paper_trading/tests/test_jev_decision_smoke.py paper_trading/tests/test_jev_regime_smoke.py paper_trading/tests/test_ls_state_builder_smoke.py paper_trading/tests/test_pair_decision_assembler_smoke.py paper_trading/tests/test_replay_three_arms_smoke.py paper_trading/tests/test_s397_ls_overlay_smoke.py paper_trading/tests/test_walk_forward_oos_smoke.py -q || {
  echo "  ✗ paper_trading/tests 冒烟守卫 — do not push"; exit 1; }
echo "  ✓ paper_trading/tests 冒烟(10 个从未被跑过的文件)"

# ── S-284/S-288 C fix: regime_quorum 闸 (S-263 redux) ──────────────────────────
# decide_gated 是 decide() 的 wrapper —— quorum=COLLAPSED/frozen/no_baseline/
# no_data → SKIPPED(不是 ENTERED)。一个「全票通过」的 regime 标签如果票数本身
# 已经塌了,它通过 SKIPPED 看起来像「regime 被纪律地跳过」,而真相是「这个标签
# 今天不可信,不该用来定仓位」。五裁决 + 闸先于 BLOCKED 都测。
python3 -m tests.test_regime_quorum_blocks_book || {
  echo "  ✗ regime_quorum 闸守卫 — do not push"; exit 1; }

# ── S-284/S-288 D fix: spec_runner CLI (BOOK_TRADER_DECISION 验证入口) ──────────
# `python3 paper_trading/spec_runner.py --spec X --as-of Y --require-regime=Z --book=b --dry-run`
# 让 BOOK_TRADER_DECISION_2026-09-01.md:119 那条 VERIFY 真正能跑。覆盖 --require-regime
# 五裁决 / 缺必填参 / 非法 verdict / --book 限 a,b / 输出 _meta 标记。
python3 -m tests.test_spec_runner_cli || {
  echo "  ✗ spec_runner CLI 守卫 — do not push"; exit 1; }

# ── S-258: CG Pro 深盘落库 —— 不覆盖旧数据,不伪造成交量 ─────────────────────
# get_cg_ohlc_range() 早就存在且被 /api/v1/ohlcv 调用,而 ohlcv_daily 里
# coingecko_pro_ohlc 是 0 行 —— 能力接通、被读过、从未被持久化(S-214 形状)。
# 现在紧:binance_hist 0/212、hyperliquid 0/177(S-251),加密侧无可用价源;
# 而 M-91 量过 binance_hist 天花板 343 天,M-92 用 CG Pro 拿到 1811 天。
# 最要命的一条:ohlcv_daily 唯一键是 (symbol, trade_date, source),
# on_conflict 少写 source 会让新行覆盖 48,853 行旧数据 —— 不可逆,
# 而那批行本身就是 S-195「用错端点四个月」的证据。
python3 -m tests.test_cg_pro_backfill || {
  echo "  ✗ CG Pro 回填守卫 — do not push"; exit 1; }

# ── S-227: 部署后验证器必须存在,且能分开四个状态 ────────────────────────────
# 这个关卡不跑验证器(preflight 离线),只保证它没被删/没被削掉那四个区分。
# 验证器本体在 push 之后跑:bash scripts/postdeploy_verify.sh
# ── S-220: asset_embeddings 的调度写者 ───────────────────────────────────────
# 缺陷不是 loop 坏了,是【没有 loop】。所以最要紧的一条断言是"这个写者真的被
# 调度了" —— 而它的第一版 mutation 存活:查名字出现分不出【定义】和【调用】,
# 而 31 天停摆正是一个被定义、从没被调用的写者。改成 AST 查
# create_task(_embedding_rebuild_loop())。
python3 -m tests.test_embedding_loop || {
  echo "  ✗ embedding-loop guards FAILED — do not push"; exit 1; }

# ── S-224: A 类教训补关卡 ────────────────────────────────────────────────────
# S-223 量出 26 条教训只是散文。这一批把有明显可执行形式的补上,每条都过了
# mutation 测试(其中两条第一版存活,S-216 那条被我自己的 docstring 满足 —— 
# 同一 session 第七次踩到 tests/_source.py 记录的那个失败)。
python3 -m tests.test_lesson_guards || {
  echo "  ✗ lesson guards FAILED — do not push"; exit 1; }

# ── T-406: 状态敞口前向账的生产纯函数必须与研究面板逐日相同 ──────────────────
# 两条只有研究回测的策略(R6 三态敞口 S-823 / 闸门关时空大盘 S-819)被搬成生产纯函数。
# 搬进生产账的唯一凭据是「同一段历史重算出来的净值逐位相同」—— 参数一旦走样,
# 这条前向账记下来的就不是当时那条策略,而是今天重写的一条。夹具里存的是
# T-392 导出的研究面板,生产核必须重算到 ≤ 1e-9。
python3 -m pytest tests/test_state_arms.py -q || {
  echo "  ✗ 状态敞口前向账与研究面板逐日不一致 — do not push"; exit 1; }
echo "  ✓ 状态敞口前向账与研究面板逐日相同 (T-406)"

# ── T-412: S-642 熊市空头臂的生产纯函数必须与研究族曲线逐日相同 ────────────────
# S-642 只有研究回测(S-642 / S-736 / 闸门空两档),被搬成生产纯函数后纸面账才能
# 在生产数据上整段重算。搬进生产的唯一凭据是「同一段历史重算出来的票与净值逐位
# 相同」—— 成本口径(空头成本必须借记)一旦写反,这条曲线会被抬高。
# 夹具里存的是研究产物导出的一段,生产核必须重算到 ≤ 1e-9。
python3 -m pytest tests/test_s642_short.py -q || {
  echo "  ✗ S-642 空头臂与研究族曲线逐日不一致 — do not push"; exit 1; }
echo "  ✓ S-642 空头臂与研究族曲线逐日相同 (T-412)"

# ── S-892: 少烧 CoinGecko 额度的三处改动各有钉子 ──────────────────────────────
# 三处都是「同一个数据源两个额度池 / 同一个 URL 取两次」的形状,肉眼看不出错,
# 但额度账会先炸:positioning 每 30 分钟打公开端点、watchlist 九个标的九次调用、
# mmi 一轮取两次 /market_chart。三条测试分别钉死:库路径与 API 路径逐位相同、
# 一轮只发一次请求、每轮只取一次 market_chart。
python3 -m pytest tests/test_positioning_db_first.py -q || {
  echo "  ✗ positioning 读库优先口径与 API 路径不一致 — do not push"; exit 1; }
echo "  ✓ positioning 读库优先与 API 路径逐位相同 (S-892)"
python3 -m pytest tests/test_watchlist_batch.py -q || {
  echo "  ✗ watchlist 行情没有合成一次请求 / 缓存按 key 独立 — do not push"; exit 1; }
echo "  ✓ watchlist 行情一次请求取齐 + 每 key 独立缓存 (S-892)"
python3 -m pytest tests/test_mmi_single_fetch.py -q || {
  echo "  ✗ mmi 一轮取了不止一次 /market_chart — do not push"; exit 1; }
echo "  ✓ mmi 一轮只取一次 /market_chart (S-892)"

# ── T-379 / T-419:按键翻页的两条守卫(排序键唯一才上 / 末页核对用本页最后一行)──
# T-421 的裁决:按键翻页按三条护栏开(表在册 / 排序键前缀唯一 / 调用点自带 or= 就不上),
# 不按读的形状开;末页核对的续读谓词必须用**本页最后一行**的键重建(用上一页的旧游标
# ⇒ 永远看到「还有行」⇒ 白发一次请求 + 把每页行数误设成末页行数)。
python3 -m pytest tests/test_read_all_keyset.py -q || {
  echo "  ✗ 按键翻页守卫(唯一性 / 末页游标)—— do not push"; exit 1; }
echo "  ✓ 按键翻页守卫(唯一性 / 末页游标) (T-379 / T-419)"

# ── S-223: 试错价值 = 被强制执行的那一部分 ───────────────────────────────────
# 一条只被写下来的教训,在下一个失忆的 session 里和不存在没有区别。这个关卡把
# "写下 → 强制"的脱节变成一个只能升的数字。今天 76/102。
bash scripts/check_lesson_enforcement.sh || {
  echo "  ✗ lesson enforcement regressed — do not push"; exit 1; }

# ── S-987:这一轮里有没有名单之外的测试往外连 ──────────────────────────────
# 门模式下测试对非本机地址的连接一律被拦(tests/__init__.py),每次尝试都记了下来;这里对名单。新冒出来的 = 红。
python3 scripts/preflight_profile.py --network-check || {
  echo "  ✗ S-987 —— 有测试在往外连而不在名单上(见上)— do not push"; exit 1; }

# ── S-996:读状态文档的测试是不是都在短闸里 ─────────────────────────────────
# 只改状态文档的提交走短闸(scripts/docs_gate.py),它只跑读这些文件的那几条。这一轮里谁读了它们都记了下来;
# 清单之外的读者 = 短闸漏跑的一条 = 红。(12-10 07:40 UTC Mac 上第一份记录:2,740 条、8 个读者,与清单逐个相同,从只报改成拦。)
python3 scripts/docs_gate.py --readers-check --enforce || {
  echo "  ✗ S-996 —— 短闸的读者清单不全(见上)— do not push"; exit 1; }

echo ""
echo "✅ PREFLIGHT PASSED — imports + boots + discipline green. Safe to push."
