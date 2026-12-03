"""T-471 专用:按路径加载生产内核 `src/data/state/state_prob.py`,并记下它的 sha256。

S-962 的产物(生产内核 + 研究脚本 + 结果 + 卡)在 Seth 的主工作区里**还是未提交状态**
(`git status` 里是 `??`),所以 origin/main 上没有这个文件;本卡不能把它拷进 `src/`
(forbidden_paths)。办法:按**文件路径**加载它(importlib),其余 `src.*` 依赖仍从本
worktree 的 root 解析(已核对 fused_knn.py / header.py 两边逐字节相同),
并把加载到的文件的 sha256 写进产物 —— 复核的每一个数都能追到具体那一份代码。
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import sys

DEFAULT_SP = os.path.expanduser("~/Projects/looloomi-ai/src/data/state/state_prob.py")


def load_sp(path: str | None = None) -> tuple[object, str]:
    p = os.path.abspath(os.path.expanduser(path or os.environ.get("T471_SP_PATH") or DEFAULT_SP))
    if not os.path.exists(p):
        raise SystemExit(f"找不到生产内核 state_prob.py:{p}")
    root = os.path.dirname(os.path.dirname(os.path.dirname(p)))     # .../src/data/state → repo root
    if root not in sys.path:
        sys.path.insert(0, root)
    sha = hashlib.sha256(open(p, "rb").read()).hexdigest()
    spec = importlib.util.spec_from_file_location("t471_state_prob_prod", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["t471_state_prob_prod"] = mod
    spec.loader.exec_module(mod)
    return mod, sha
