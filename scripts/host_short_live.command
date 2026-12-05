#!/bin/bash
# 双击:东京主机把 Jazz 签的空票切成真单(EXECUTOR_SHORT_MODE=live),重启执行器。T-370 v1,12-05 建。
# **先**:host_update.command 拉过新代码、签过一条 short、看过至少一轮空跑(Telegram「空票 … dry_run: 开空 …」)再点这个。
# 切完之后:下一次计划里有空票 ⇒ HL 永续 IOC 卖出开空,按成交价挂买入方向的减仓止损触发单;合计 ≤ 净值 30%、单张 ≤ 15%。
# 只改这一行;私钥 / token 不动。要退回空跑:双击后在提示里输 dry_run。紧急停:一键停(halt)照旧管空票。
IP="45.32.39.6"
read -r -p "切成 live 还是 dry_run?(输 live 或 dry_run): " MODE
case "$MODE" in live|dry_run|off) ;; *) echo "只收 live / dry_run / off"; read -r -p "回车关闭"; exit 1 ;; esac
if [ "$MODE" = "live" ]; then
  echo "这会让东京执行器在 HL 永续上开真的空单(按你签的档位,合计 ≤ 系统资本 30%)。"
  read -r -p "确认就输入 yes 回车:" OKAY
  [ "$OKAY" = "yes" ] || { echo "没切。"; read -r -p "回车关闭"; exit 0; }
fi
SOCK="/tmp/cc-short-$$"
OPTS=(-o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new -o ControlMaster=auto -o "ControlPath=$SOCK" -o ControlPersist=120)
PORT=""
for p in 443 22; do
  echo "── 试端口 $p ──"
  if ssh "${OPTS[@]}" -p "$p" "root@$IP" true; then PORT="$p"; break; fi
  [ "$p" = 443 ] && echo "443 不通 —— 断开 VPN 后回车走 22。" && read -r -p "回车继续 "
done
[ -n "$PORT" ] || { echo "连不上 —— 看 Vultr 上机器是否 Running。"; read -r -p "回车关闭"; exit 1; }
ssh "${OPTS[@]}" -p "$PORT" "root@$IP" "MODE=$MODE bash -s" <<'REMOTE'
set -eu
ENVF=/etc/cometcloud/executor.env
if grep -q '^EXECUTOR_SHORT_MODE=' "$ENVF"; then
  sed -i "s/^EXECUTOR_SHORT_MODE=.*/EXECUTOR_SHORT_MODE=$MODE/" "$ENVF"
else
  echo "EXECUTOR_SHORT_MODE=$MODE" >> "$ENVF"
fi
echo "── env ──"; grep '^EXECUTOR_SHORT_MODE=' "$ENVF"
systemctl restart cometcloud-executor
sleep 45
echo "── 执行器 ──"
systemctl is-active cometcloud-executor
journalctl -u cometcloud-executor --since "-1 min" --no-pager | grep -E "short cycle|executor up|ERROR|Traceback" || true
REMOTE
ssh "${OPTS[@]}" -O exit -p "$PORT" "root@$IP" >/dev/null 2>&1
echo
echo "应看到 EXECUTOR_SHORT_MODE=$MODE、active。下一次有空票的计划时 Telegram 会收到「空票 … $MODE」那条。把这几行发给 Seth。"
read -r -p "回车关闭"
