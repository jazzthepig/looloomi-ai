#!/usr/bin/env bash
# 等 Railway 上跑的版本 = 本地 HEAD,再做推送后的核对(S-498)。
#
# 为什么:交接块里推送后写的是固定的 `sleep 120`。10-06 那次部署用了约 3 分钟,
# 核对的 curl 打到了旧版本,报 KeyError —— 看起来像修复没生效,其实是还没上线。
# 现在按 /internal/build-state 的 git_sha 判,最多等 15 分钟;超时退出码 1(核对不跑)。
#
# 用法:bash scripts/wait_for_deploy.sh && curl ...
set -u
# 10-13:railway.app 域名连续两次给出旧的 build-state(bf039869 / 92c32f71 都已在 looloomi.ai 上线,脚本却等满 900 秒报失败)。
# 先看对外域名(经 Cloudflare 转发到同一服务),再看 railway.app;任一处等于目标即算上线。
BASES="${COMETCLOUD_BASE:-https://looloomi.ai https://web-production-0cdf76.up.railway.app}"
WANT="${WANT_SHA:-$(git rev-parse HEAD)}"
DEADLINE=$(( $(date +%s) + ${WAIT_SECONDS:-900} ))
# 12-10(S-989):每一次部署自己量切换 —— 换构建的那几秒里有没有请求没人答(scripts/deploy_switch.py)。
# 采样器从这里起在后台每秒问两条入口;本脚本要退出时把原因写进停止文件:目标已上线 ⇒ 它再采 20 秒后收尾,
# 往 _reports/deploy_switch.jsonl 追加一行;不部署 / 超时 ⇒ 它立刻停。它起不来、写不进去,都不改变本脚本的退出码。
SWITCH_STOP="${TMPDIR:-/tmp}/deploy_switch_stop.$$"
SWITCH_OUT="${TMPDIR:-/tmp}/deploy_switch_out.$$"
rm -f "$SWITCH_STOP" "$SWITCH_OUT"
python3 scripts/deploy_switch.py --watch "$WANT" --stop-file "$SWITCH_STOP" --max-seconds "$(( ${WAIT_SECONDS:-900} + 60 ))" > "$SWITCH_OUT" 2>/dev/null &
SWITCH_PID=$!
SWITCH_DONE=0
switch_done() {
  [ "$SWITCH_DONE" = 1 ] && return 0
  SWITCH_DONE=1
  printf '%s\n' "$1" > "$SWITCH_STOP" 2>/dev/null
  wait "$SWITCH_PID" 2>/dev/null
  cat "$SWITCH_OUT" 2>/dev/null
  rm -f "$SWITCH_STOP" "$SWITCH_OUT"
  return 0
}
trap 'switch_done interrupted' EXIT
while [ "$(date +%s)" -lt "$DEADLINE" ]; do
  for BASE in $BASES; do
    LIVE="$(curl -s --max-time 10 "$BASE/internal/build-state?t=$(date +%s)" | python3 -c 'import sys,json
try: print(json.load(sys.stdin).get("git_sha",""))
except Exception: print("")')"
    if [ "$LIVE" = "$WANT" ]; then
      switch_done live
      echo "✅ live = ${WANT:0:8}"
      exit 0
    fi
    # 11-14(S-859):只改了运行时不读的文件(状态、卡片、测试、研究文档)⇒ Railway 不部署、线上的 sha 不会变。
    # 判据改成「线上那一版与目标之间没有运行时路径的差别」,清单在 scripts/deploy_paths.py。
    if [ -n "$LIVE" ] && python3 scripts/deploy_paths.py --is-current "$LIVE" "$WANT" 2>/dev/null; then
      switch_done nodeploy
      echo "✅ live = ${LIVE:0:8} · 与 ${WANT:0:8} 之间没有运行时路径的改动(这次推送不触发部署)"
      exit 0
    fi
  done
  echo "… live=${LIVE:0:8} want=${WANT:0:8}"
  sleep 15
done
switch_done timeout
echo "✗ ${WAIT_SECONDS:-900}s 内没有等到 ${WANT:0:8} 上线 —— 去 Railway 看部署日志" >&2
exit 1
