#!/usr/bin/env bash
# T-477 —— 「自检通过才 --run」的链条(§Seth-1208e 第 4 条)。
# 1) 等 --selftest 跑完(它已经在后台跑着);
# 2) 读它的输出:all_ok 必须是 true(真信号 ≥ 0.95 + 噪声判据原样通过 + 换手对齐 ≤ 20%);
# 3) 只有通过才起 --run(回放 200 / 前向 500);不通过就写下原因,不起跑。
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ST="$HERE/t477_selftest_out.txt"
RUNLOG="$HERE/t477_run.log"
while pgrep -f "t477_selection_null.py --selftest" >/dev/null 2>&1; do sleep 10; done
if [ ! -s "$ST" ]; then
  echo "[chain] $(date -u +%FT%TZ) selftest 没有输出 —— 不起 --run" > "$RUNLOG"
  exit 1
fi
if ! grep -q '"all_ok": true' "$ST"; then
  echo "[chain] $(date -u +%FT%TZ) selftest all_ok 不是 true —— 不起 --run;详见 $ST" > "$RUNLOG"
  grep -E '"all_ok"|"signal_pct"|"noise_median"|"noise_mean"|"noise_n_ge_095"|"turnover_gap"|"turnover_ok"|"noise_ok"|"signal_ok"' "$ST" | tail -40 >> "$RUNLOG"
  exit 2
fi
echo "[chain] $(date -u +%FT%TZ) selftest 通过 → 起 --run" >> "$RUNLOG"
nohup python3 "$HERE/t477_selection_null.py" --run --out "$HERE/T-477_selection_null_results.json" >> "$RUNLOG" 2>&1 &
echo "[chain] $(date -u +%FT%TZ) --run pid $!" >> "$RUNLOG"
