#!/bin/bash
# 双击:东京主机改到子账户上跑实盘(Jazz 12-04「我现在已经开了 sub account 了(to-infininity),可以把实盘策略在那里跑了」)。
# ① 写 HL_SUBACCOUNT_ADDRESS(余额 / 仓位 / 成交都读子账户,下单带 vaultAddress = 子账户;私钥不变,主账户批准的 API 钱包替子账户签名)
# ② 拉最新代码、自检(--check 里会核「这个子账户在不在主账户名下」)、重启三个服务。私钥 / token 不动。
# **先在 HL 网页把系统的钱划进子账户,再双击这个**(划转是你的手,本脚本不划)。你只需要:贴一次子账户地址、输一次 root 密码。
# 要回到主账户:双击,地址那里输 none。
IP="45.32.39.6"
read -r -p "子账户地址(0x 开头 42 位;输 none = 取消子账户、回到主账户): " SUB_IN
SUB="$(echo "$SUB_IN" | tr -d '[:space:]')"
if [ "$SUB" != "none" ]; then
  case "$SUB" in
    0x[0-9a-fA-F]*) ;;
    *) echo "要一个 0x 开头的地址"; read -r -p "回车关闭"; exit 1 ;;
  esac
  [ "${#SUB}" -eq 42 ] || { echo "地址长度应是 42(0x + 40 位),你给的是 ${#SUB}"; read -r -p "回车关闭"; exit 1; }
fi
SOCK="/tmp/cc-sub-$$"
OUT="/tmp/cc-sub-out-$$"
OPTS=(-o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new -o ControlMaster=auto -o "ControlPath=$SOCK" -o ControlPersist=120)

PORT=""
for p in 443 22; do
  echo "── 试端口 $p ──"
  if ssh "${OPTS[@]}" -p "$p" "root@$IP" true; then PORT="$p"; break; fi
  [ "$p" = 443 ] && echo "443 不通 —— 断开 VPN 后回车走 22。" && read -r -p "回车继续 "
done
[ -n "$PORT" ] || { echo "连不上 —— 看 Vultr 上机器是否 Running。"; read -r -p "回车关闭"; exit 1; }

ssh "${OPTS[@]}" -p "$PORT" "root@$IP" "SUB=$SUB bash -s" <<'REMOTE' 2>&1 | tee "$OUT"
set -eu
ENVF=/etc/cometcloud/executor.env
sed -i '/^HL_SUBACCOUNT_ADDRESS=/d' "$ENVF"
if [ "$SUB" != "none" ]; then
  echo "HL_SUBACCOUNT_ADDRESS=$SUB" >> "$ENVF"
fi
echo "── env ──"
grep -E '^HL_SUBACCOUNT_ADDRESS=' "$ENVF" || echo "(没有子账户 —— 整个主账户归执行器)"
bash /opt/cometcloud/repo/deploy/executor/install.sh
REMOTE
ssh "${OPTS[@]}" -O exit -p "$PORT" "root@$IP" >/dev/null 2>&1
echo
echo "── 要看的几行 ──"
grep -E '^HL_SUBACCOUNT_ADDRESS=|^代码:|"trade_account"' "$OUT" | head -4
grep -A 4 '"subaccount": {' "$OUT" | head -5
grep -E "Active:" "$OUT" | head -3
rm -f "$OUT"
echo
echo "应看到:subaccount 段里 \"ok\": true(和子账户名)、trade_account = 子账户地址、三个服务 active。"
echo "\"ok\": false = 地址抄错或不是这个主账户开的 —— 执行器不会启动,把这几行发给 Seth。"
read -r -p "回车关闭"
