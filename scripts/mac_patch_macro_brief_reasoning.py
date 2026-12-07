#!/usr/bin/env python3
"""给 Mac 上的宏观简报循环打一个补丁(12-07,Seth;Jazz 在 Mac 上跑这一个文件,Minimax 的目录他来改)。

现象:循环 12-07 恢复后每一轮都失败 —— `ReadTimeout`(180 秒)或「response too short (0 chars)」。
原因:`macro_brief_push._call_lm_studio` 走 OpenAI 兼容接口 `/v1/chat/completions`,用 `extra_body` 关思考 ——
`extra_body` 是 OpenAI SDK 的参数,原样 POST 会被 LM Studio 忽略;qwen/qwen3.8-27b 现在默认 reasoning = xhigh,
于是要么想到超时,要么 2,500 个 token 全花在思考上、正文 0 字。
修法:改走 LM Studio 原生 REST `/api/v1/chat` 的文档化开关 `reasoning: "off"`(仓库 MCP 桥 `src/mcp/lmstudio_bridge.js`
同一条路;12-07 实测 qwen3.8-27b 关思考 12.5 秒出正文)。校验、重试、推送都不动。

**第二处(12-07 18:41 JST 补上)**:补丁之后生成好了,推送却 401 —— `.env` 用 `os.environ.setdefault` 读,launchd 的 plist
如果自带 INTERNAL_TOKEN(11-05 轮换前的旧值),旧值就赢了;同一个 `.env` 的令牌在 CIS 推送里是好的。⇒ INTERNAL_TOKEN 以 `.env` 为准。

用法(Mac 终端):
    python3 ~/Projects/looloomi-ai/scripts/mac_patch_macro_brief_reasoning.py
    launchctl kickstart -k gui/$(id -u)/com.cometcloud.macro_brief.loop
幂等:已经打过就什么都不做。原文件先备份到 `_logs/macro_brief_push.py.pre-reasoning-<时间>`。
"""
from __future__ import annotations

import datetime as dt
import shutil
import sys
from pathlib import Path

TARGET = Path("/Volumes/CometCloudAI/cometcloud-local/macro_brief_push.py")
MARKER = "# 12-07(Seth):LM Studio 现在的版本里"
OLD_START = "    # API-level thinking-off for Qwen3"
OLD_END = '    tool_calls = msg.get("tool_calls")\n'
NEW = '''    # 12-07(Seth):LM Studio 现在的版本里,OpenAI 兼容接口不认 extra_body(那是 SDK 的参数,原样 POST 会被忽略),
    # 也不保证认 /no_think —— qwen3.8-27b 默认 reasoning = xhigh,于是要么 180 秒超时、要么正文 0 字(12-07 恢复后的日志)。
    # 改走 LM Studio 原生 REST(/api/v1/chat)的文档化开关 reasoning = "off"(MCP 桥同一条路,实测 12.5 秒出正文)。
    base = LM_STUDIO_URL.rstrip("/")
    base = base[:-3] if base.endswith("/v1") else base
    body = {"model": model, "system_prompt": MACRO_SYSTEM, "input": prompt,
            "temperature": payload["temperature"], "max_output_tokens": payload["max_tokens"], "reasoning": "off"}
    r = httpx.post(f"{base}/api/v1/chat", json=body, timeout=180)
    r.raise_for_status()
    out = r.json().get("output") or []
    content = "".join(o.get("content") or "" for o in out if o.get("type") == "message").strip()
    tool_calls = [o for o in out if o.get("type") == "tool_call"]
'''


TOKEN_MARKER = "# 12-07(Seth):INTERNAL_TOKEN 以 .env 为准"
TOKEN_OLD = "                os.environ.setdefault(k.strip(), v.strip())\n"
TOKEN_NEW = ("                os.environ.setdefault(k.strip(), v.strip())\n"
             "                if k.strip() == \"INTERNAL_TOKEN\":   # 12-07(Seth):INTERNAL_TOKEN 以 .env 为准(plist 里的旧值会让推送 401)\n"
             "                    os.environ[\"INTERNAL_TOKEN\"] = v.strip()\n")


def patch(src: str) -> tuple[str, str]:
    """纯函数。→ (新源码, 说明)。两处补丁各自幂等:打过的不再打。找不到要换的那一段 ⇒ 抛错,不猜。"""
    done = []
    if MARKER not in src:
        i = src.find(OLD_START)
        j = src.find(OLD_END, i)
        if i < 0 or j < 0:
            raise SystemExit("找不到 _call_lm_studio 里要换的那一段 —— 文件不是 12-07 恢复的那一版,停下,把这句发给 Seth")
        src = src[:i] + NEW + src[j + len(OLD_END):]
        done.append("_call_lm_studio 改走 /api/v1/chat(reasoning off)")
    if TOKEN_MARKER not in src:
        if src.count(TOKEN_OLD) != 1:
            raise SystemExit("找不到(或不止一处).env 读取那一行 —— 停下,把这句发给 Seth")
        src = src.replace(TOKEN_OLD, TOKEN_NEW, 1)
        done.append("INTERNAL_TOKEN 以 .env 为准")
    return src, ("已打:" + "、".join(done)) if done else "两处补丁都已经打过,不动"


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else TARGET
    src = path.read_text(encoding="utf-8")
    new, why = patch(src)
    if new == src:
        print(why)
        return 0
    compile(new, str(path), "exec")                       # 语法不对就不写
    bak = path.parent / "_logs" / f"{path.name}.pre-reasoning-{dt.datetime.now():%m%d-%H%M}"
    bak.parent.mkdir(exist_ok=True)
    shutil.copy2(path, bak)
    path.write_text(new, encoding="utf-8")
    print(f"{why};备份在 {bak}")
    print("下一步:launchctl kickstart -k gui/$(id -u)/com.cometcloud.macro_brief.loop")
    return 0


if __name__ == "__main__":
    sys.exit(main())
