---
name: zero-desk
description: Prepare a ⓪ (zero) judgment draft for Jazz to review and sign on his Mac's local ⓪ desk page. Load when Jazz asks Claude to "准备 ⓪ / prepare a zero call / 帮我拟一个开关判断", or when a ⓪ prompt arrives and he wants a draft. Claude prepares only; signing is always Jazz's own action on the local page.
---

# ⓪ 台:Claude 准备,Jazz 签

**分工(Jazz 12-11 定):** Claude(或任何 agent)只写**草稿**;签名只在 Jazz 的 Mac 上、由他本人在本机页面上手打确认完成。
签名密钥只在他的 Mac 和东京主机上(S-666:主机不信上游),所以线上任何地方都签不了 —— 这是设计,不是缺功能。

## 绝对不做

- **不运行** `scripts/regime_call.py on|off|flat|short …` —— 那条命令本身就会提交(有密钥时还会签名)。准备 ≠ 提交。
- 不读、不打印 `~/.cometcloud/regime_call.key`;不碰 `INTERNAL_TOKEN`。
- 不替他打开页面点「签名」—— 浏览器里的那一下是他的。

## 准备一份草稿

1. 读系统的 ⓪ 读数:`curl -s https://looloomi.ai/api/v1/today | python3 -c "import sys,json;print(json.dumps(json.load(sys.stdin)['zero'],ensure_ascii=False,indent=1))"`(公开,不用凭证)。
2. 写 `.zero_desk/draft.json`(仓库根目录;已被 .gitignore 忽略,不会提交):
   ```json
   {"state": "off", "conviction": 1, "battlefield": [], "close": [], "days": 14,
    "note": "进记分卡的那句理由(他会改)",
    "why": "给他看的依据:读数里哪几项、为什么是这个状态",
    "prepared_by": "claude", "prepared_at": "2026-12-12T04:00:00Z"}
   ```
   `state` 只能是 on / off / flat / short;`conviction` 1–3;`days` 1–30;币名大写。**short 是空单状态**:写清依据,开不开是他的判断。
3. 告诉他:在 Mac 上跑 `python3 scripts/zero_desk.py`,页面会把草稿填进表单;他看、改,手打一遍状态词确认,才签。签完草稿自动归档。

## 用语

对外的东西(贴文、周信)不出现买卖用语;⓪ 的状态词 on / off / flat / short 是系统内部的开关名,只在这个页面和他自己的命令里用。
